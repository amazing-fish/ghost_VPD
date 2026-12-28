"""用例 / 用例集 / 探索进度：只读 runs/<id>/events.jsonl 与 run.json，不改动任何证据。

进度按事件累计（首次整读、之后验证旧字节并增量解析新记录），不因文件变大只看尾部而倒退。
运行中的判断依据是事件：有 run_start/suite_start 而没有对应的结束事件即为进行中；
最后一条事件超过 stale_s 没有更新时标为 stale（进程可能已被中断），不猜测结论。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
import time
from pathlib import Path

from ..evidence import safe_rel_evidence_path
from ..observe import observation_number
from ..report_model import (
    build_diagnostic_model,
    build_exploration_model,
    build_run_model,
    build_session_model,
    build_suite_model,
)
from ..verdict import project_assertions, run_summary

KINDS = {"run": "用例", "suite": "用例集", "explore": "探索", "session": "单步会话", "console": "控制台", "demo": "演示"}
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,120}$")
_EVENT_ID_RE = re.compile(r"^([0-9a-f]{64})\.json$")
_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_SAFE_SUITE_CHILD_DIR_RE = re.compile(r"^[0-9]{2,}_[A-Za-z0-9_.\-]{1,120}$")
_SUITE_SHOT_RE = re.compile(
    r"^(run-[A-Za-z0-9_.\-]+)/obs/(obs-[0-9]{4,})/([A-Za-z0-9_.\-]+\.(?:png|jpe?g|webp))$",
    re.IGNORECASE,
)
_NESTED_SUITE_SHOT_RE = re.compile(
    r"^cases/([0-9]{2,}_[A-Za-z0-9_.\-]{1,120})/obs/(obs-[0-9]{4,})/([A-Za-z0-9_.\-]+\.(?:png|jpe?g|webp))$",
    re.IGNORECASE,
)
_DIAG_REQUIRED_FIELDS = {
    "schema_version", "run_id", "dir", "state", "phase", "step", "error_type", "persisted", "safety",
}
_DIAG_EVIDENCE_FIELDS = {
    "obs_id", "ts", "state", "foreground", "screenshot", "screenshot_status",
    "sha256", "screenshot_reason", "fallback_from_corrupt", "corrupt_observations_skipped",
}
TAIL_KEEP = 60
SCAN_CACHE_LIMIT = 256
_READ_CHUNK = 1 << 20
_ANCHOR_BYTES = 4096
MAX_SCREEN_BYTES = 16 * 1024 * 1024
MAX_REPORT_HTML_BYTES = 64 * 1024 * 1024
MAX_HANDOFF_EVENTS_BYTES = 4 * 1024 * 1024
_SUMMARY_RECORD_KINDS = frozenset({"run", "suite", "explore", "session", "console"})
_NON_CAPABILITY_RUN_EVENTS = frozenset({
    "run_start", "run_end",
    "suite_start", "suite_end",
    "explore_start", "explore_end",
    "console_start", "console_end",
    "session_open",
    "step_start", "step_done",
    "case_start", "case_done",
})



def valid_id(run_id: str) -> bool:
    return bool(run_id and _ID_RE.fullmatch(run_id) and ".." not in run_id)


def _parse_nested_suite_child_id(run_id: str) -> tuple[str, str] | None:
    if not isinstance(run_id, str) or "\\" in run_id:
        return None
    parts = run_id.split("/")
    if len(parts) != 3 or parts[1] != "cases":
        return None
    suite_id, _, child = parts
    if not valid_id(suite_id) or not suite_id.startswith("suite-"):
        return None
    if not _SAFE_SUITE_CHILD_DIR_RE.fullmatch(child) or ".." in child:
        return None
    return suite_id, child


def _kind(run_id: str) -> str:
    if _parse_nested_suite_child_id(run_id) is not None:
        return "run"
    return run_id.split("-", 1)[0]


class _Scan:
    """累计已验证的进度；verify='delta' 校验首尾 4 KiB 锚点，verify='full' 校验全部旧字节。"""

    def __init__(self):
        self.offset, self.pending = 0, b""
        self.digest = None  # 仅在完整覆盖 [0, offset) 校验后才保留全前缀 SHA-256
        self.head_sha256, self.tail_sha256 = None, None
        self.head_bytes, self.tail_bytes = b"", b""
        self.identity, self.mtime_ns, self.invalid_lines = None, None, 0
        self.missing = False
        self.head = None
        self.start_event = None
        self.count = 0
        self.steps_done, self.last_step_event, self.last_outcome = 0, None, None
        self.cases_done, self.verdicts, self.current_case = 0, {}, None
        self.motion, self.last_obs_state, self.ended = None, None, {}
        self.tail: list = []

    def copy(self) -> _Scan:
        candidate = _Scan()
        candidate.__dict__.update(self.__dict__)
        # 解析只替换事件引用；共享只读事件，复制会被追加或更新的容器。
        candidate.tail = self.tail.copy()
        candidate.verdicts = self.verdicts.copy()
        candidate.ended = self.ended.copy()
        return candidate

    def consume(self, chunk: bytes) -> None:
        self.offset += len(chunk)
        data = self.pending + chunk
        # 先按物理 CR/LF 分行再解码；CRLF 即使跨块/轮询，空段也可忽略。
        lines = re.split(br"[\r\n]", data)
        self.pending = lines.pop()  # 最后一段可能是正在写入的半行
        for line in lines:
            if not line.strip():
                continue
            try:
                event = _load_record(line.decode("utf-8"))
            except (ValueError, RecursionError):
                self.invalid_lines += 1
                continue
            if _valid_event(event):
                self.feed(event)
            else:
                self.invalid_lines += 1

    def feed(self, e: dict) -> None:
        ev = e.get("event") or ""
        self.count += 1
        if self.head is None:
            self.head = e
        if self.start_event is None and ev in ("run_start", "suite_start", "explore_start", "console_start", "session_open"):
            self.start_event = e
        if ev in ("step_start", "step_done"):
            self.last_step_event = e
            if ev == "step_done":
                self.steps_done += 1
                self.last_outcome = e.get("outcome")
        elif ev == "case_start":
            self.current_case = e
        elif ev == "case_done":
            self.cases_done += 1
            self.verdicts[e.get("verdict")] = self.verdicts.get(e.get("verdict"), 0) + 1
        elif ev == "observe":
            self.last_obs_state = e.get("state")
        elif ev.startswith("motion_"):
            self.motion = ev
        if ev in ("run_end", "suite_end", "explore_end", "console_end"):
            self.ended[ev] = e
        self.tail.append(e)
        if len(self.tail) > TAIL_KEEP:
            del self.tail[0]


_SCANS: dict = {}
_SCANS_LOCK = threading.Lock()


def _remember_scan(key: str, scan: _Scan) -> None:
    """调用方持有锁；字典插入顺序用于保留最近读取的有限记录。"""
    _SCANS.pop(key, None)
    _SCANS[key] = scan
    if len(_SCANS) > SCAN_CACHE_LIMIT:
        del _SCANS[next(iter(_SCANS))]


def _load_record(raw) -> object:
    record = json.loads(raw)
    # Python 默认接受 NaN/Infinity 和孤立代理码；浏览器 JSON / UTF-8 不接受。
    # 在单条证据的读取边界检查，避免一个坏值破坏整个 HTTP 应答。
    json.dumps(record, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return record


def _valid_event(e) -> bool:
    if not isinstance(e, dict) or not isinstance(e.get("event"), str) or not e["event"]:
        return False
    if not _text_fields(e, ("case", "title", "step", "outcome", "verdict", "state", "suite", "device")):
        return False
    if (e["event"] == "run_start" and e.get("steps") is not None
            and (not isinstance(e["steps"], list) or not all(isinstance(s, (str, dict)) for s in e["steps"]))):
        return False
    return not (e["event"] == "suite_start" and e.get("total") is not None
                and (type(e["total"]) is not int or e["total"] < 0))


def _signature(info) -> tuple:
    # atime 会因只读扫描改变，不参与稳定性检查；ctime 仅作辅助，不用于跳过内容验证。
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read_chunks(stream, remaining: int):
    """只读取打开时的长度，不追逐持续追加的 EOF；提前 EOF 不是完整快照。"""
    while remaining:
        chunk = stream.read(min(_READ_CHUNK, remaining))
        if not chunk:
            raise OSError("events changed during read")
        remaining -= len(chunk)
        yield chunk


def _update_anchors(head_buf: bytearray, tail_buf: bytearray, chunk: bytes) -> None:
    if not chunk:
        return
    need = _ANCHOR_BYTES - len(head_buf)
    if need > 0:
        head_buf.extend(chunk[:need])
    if len(chunk) >= _ANCHOR_BYTES:
        tail_buf[:] = chunk[-_ANCHOR_BYTES:]
    else:
        tail_buf.extend(chunk)
        extra = len(tail_buf) - _ANCHOR_BYTES
        if extra > 0:
            del tail_buf[:extra]


def _read_range_bytes(stream, length: int) -> bytearray:
    buf = bytearray()
    for chunk in _read_chunks(stream, length):
        buf.extend(chunk)
    return buf


def _verify_cached_prefix(stream, cached: _Scan, verify: str):
    """Verify cached prefix bytes; return (reusable, full_digest_hasher_or_None)."""
    if verify == "full":
        if cached.digest is None:
            return False, None
        digest = hashlib.sha256()
        for chunk in _read_chunks(stream, cached.offset):
            digest.update(chunk)
        got = digest.digest()
        return (True, digest) if got == cached.digest else (False, None)
    if cached.head_sha256 is None or cached.tail_sha256 is None:
        return False, None
    if cached.offset == 0:
        return True, hashlib.sha256()
    if cached.offset <= 2 * _ANCHOR_BYTES:
        head = _read_range_bytes(stream, min(cached.offset, _ANCHOR_BYTES))
        head_digest = hashlib.sha256(head).digest()
        if head_digest != cached.head_sha256:
            return False, None
        digest = hashlib.sha256(head)
        if cached.offset <= _ANCHOR_BYTES:
            return (head_digest == cached.tail_sha256), digest
        rest = _read_range_bytes(stream, cached.offset - _ANCHOR_BYTES)
        digest.update(rest)
        tail = (head + rest)[-_ANCHOR_BYTES:]
        if hashlib.sha256(tail).digest() == cached.tail_sha256:
            return True, digest
        return False, None
    head = _read_range_bytes(stream, _ANCHOR_BYTES)
    if hashlib.sha256(head).digest() != cached.head_sha256:
        return False, None
    stream.seek(cached.offset - _ANCHOR_BYTES)
    tail = _read_range_bytes(stream, _ANCHOR_BYTES)
    if hashlib.sha256(tail).digest() != cached.tail_sha256:
        return False, None
    # 中间 [4096, cached.offset - 4096) 未重读：诚实清空 full digest，后续 verify='full' 会强制全扫。
    return True, None


def _scan(path: Path, *, detached: bool = False, verify: str = "delta") -> _Scan:
    if verify not in ("delta", "full"):
        raise ValueError(f"unsupported verify mode: {verify!r}")
    key = str(path.absolute())  # 不解析证据文件的符号链接；I/O 异常由调用方隔离。
    with _SCANS_LOCK:  # 控制台是多线程服务：同一文件的校验与增量解析串行进行
        cached = _SCANS.get(key)
        try:
            # 预检稳定的非普通文件，避免无写端 FIFO 的阻塞；不把路径 stat 当内容身份。
            if not stat.S_ISREG(path.stat().st_mode):
                raise OSError("events must be a regular file")
            stream = path.open("rb")
        except FileNotFoundError:
            sc = _Scan()
            sc.missing = True
            _remember_scan(key, sc)
            return sc.copy() if detached else sc
        with stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode):
                raise OSError("events must be a regular file")
            initial = _signature(opened)
            path_initial = path.stat()
            # Windows CPython 3.12: path ctime 是创建时间，fd ctime 是变更时间。
            # 跨 API 仅核对文件身份和大小；时间戳各自与同一 API 的前值比较。
            if not os.path.samestat(opened, path_initial) or opened.st_size != path_initial.st_size:
                raise OSError("events changed during read")
            identity, size = initial[:2], initial[2]
            digest = None
            reuse = False
            if cached is not None and cached.identity == identity and size >= cached.offset:
                reuse, digest = _verify_cached_prefix(stream, cached, verify)
            if reuse:
                sc = cached.copy()
                head_buf, tail_buf = bytearray(sc.head_bytes), bytearray(sc.tail_bytes)
            else:
                stream.seek(0)
                digest = hashlib.sha256()
                sc = _Scan()
                head_buf, tail_buf = bytearray(), bytearray()
            for chunk in _read_chunks(stream, size - sc.offset):
                if digest is not None:
                    digest.update(chunk)
                _update_anchors(head_buf, tail_buf, chunk)
                sc.consume(chunk)
            # 同一描述符负责定长读取与校验；路径替换、截断、追加等可见变化一律报未知。
            if (_signature(os.fstat(stream.fileno())) != initial
                    or _signature(path.stat()) != _signature(path_initial)):
                raise OSError("events changed during read")
        sc.identity, sc.mtime_ns = identity, initial[3]
        sc.digest = digest.digest() if digest is not None else None
        sc.head_bytes, sc.tail_bytes = bytes(head_buf), bytes(tail_buf)
        sc.head_sha256 = hashlib.sha256(sc.head_bytes).digest()
        sc.tail_sha256 = hashlib.sha256(sc.tail_bytes).digest()
        if reuse:
            # 失败时仅丢弃候选，保留上次已验证进度；成功追加保留既有 _Scan 对象身份。
            cached.__dict__ = sc.__dict__
            sc = cached
        _remember_scan(key, sc)
        # 响应在锁内取副本；后续请求可更新缓存，但不能改变本次响应的事件观察。
        return sc.copy() if detached else sc


def _read_run(path: Path) -> dict:
    """只验证本读取器要消费的形状，不升级历史证据或替执行器判定。"""
    run = _load_record(path.read_text(encoding="utf-8"))
    if not isinstance(run, dict):
        raise TypeError("run record must be an object")
    for key in ("verdict", "asset_review"):
        if run.get(key) is not None and not isinstance(run[key], dict):
            raise ValueError("run metadata must be an object")
    for key in ("steps", "cleanup", "assertions"):
        rows = run.get(key, [])
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("run rows must be objects")
    verdict = run.get("verdict") or {}
    if (not _text_fields(run, ("validation_level",))
            or not _text_fields(verdict, ("verdict", "label", "attribution", "attribution_label"))
            or not _text_fields(run.get("asset_review") or {}, ("state",))):
        raise ValueError("display labels must be text")
    if verdict.get("coverage") is not None and not isinstance(verdict["coverage"], dict):
        raise ValueError("coverage must be an object")
    for key in ("verified", "not_applicable", "unverified"):
        rows = (verdict.get("coverage") or {}).get(key)
        if rows is not None and not isinstance(rows, list):
            raise ValueError("coverage rows must be lists")
    # 校验操作行的递归形状，避免某个坏 cleanup 隐藏整份运行。
    for row in run.get("steps", []) + run.get("cleanup", []):
        _step_detail(row)
    for assertion in run.get("assertions", []):
        if not _text_fields(assertion, ("id", "result", "reason")):
            raise ValueError("assertion labels must be text")
        _check_condition(assertion.get("guard"))
    return run


def _validate_diag_last_evidence(run_dir: Path, ev) -> None:
    if not isinstance(ev, dict) or not (set(ev) <= _DIAG_EVIDENCE_FIELDS):
        raise ValueError("invalid diagnostic last_evidence")
    if "obs_id" in ev and ev["obs_id"] is not None:
        if not isinstance(ev["obs_id"], str) or observation_number(ev["obs_id"]) is None:
            raise ValueError("invalid diagnostic last_evidence obs_id")
    if "screenshot" in ev and ev["screenshot"] is not None:
        shot = ev["screenshot"]
        if not isinstance(shot, str):
            raise ValueError("invalid diagnostic last_evidence screenshot")
        safe_rel_evidence_path(run_dir, shot)
    if "screenshot_status" in ev and not isinstance(ev["screenshot_status"], str):
        raise ValueError("invalid diagnostic last_evidence screenshot_status")
    if not _text_fields(ev, ("ts", "state", "foreground", "sha256", "screenshot_reason")):
        raise ValueError("invalid diagnostic last_evidence text field")
    if "fallback_from_corrupt" in ev and type(ev["fallback_from_corrupt"]) is not bool:
        raise ValueError("invalid diagnostic last_evidence fallback_from_corrupt")
    if "corrupt_observations_skipped" in ev:
        skipped = ev["corrupt_observations_skipped"]
        if (not isinstance(skipped, list)
                or not all(isinstance(item, str) and observation_number(item) is not None for item in skipped)):
            raise ValueError("invalid diagnostic last_evidence corrupt_observations_skipped")


def _read_diagnostic(path: Path, run_id: str) -> dict:
    record = _load_record(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict):
        raise ValueError("invalid diagnostic fields")
    keys = set(record)
    if not (_DIAG_REQUIRED_FIELDS <= keys <= (_DIAG_REQUIRED_FIELDS | {"last_evidence"})):
        raise ValueError("invalid diagnostic fields")
    if (type(record["schema_version"]) is not int or record["schema_version"] != 1
            or record["run_id"] != run_id or record["persisted"] is not True
            or record["state"] not in ("interrupted", "tool_error")):
        raise ValueError("invalid diagnostic identity or state")
    if any(not isinstance(record[k], str) or not record[k] for k in ("dir", "phase", "error_type")):
        raise ValueError("invalid diagnostic labels")
    if record["step"] is not None and not isinstance(record["step"], str):
        raise ValueError("invalid diagnostic step")
    safety = record["safety"]
    if (not isinstance(safety, dict) or set(safety) != {"motion_armed", "motion_timeout", "safety_hold"}
            or any(value is not None and type(value) is not bool for value in safety.values())):
        raise ValueError("invalid diagnostic safety summary")
    if "last_evidence" in record:
        _validate_diag_last_evidence(path.parent, record["last_evidence"])
    return record


def _text_fields(record, keys) -> bool:
    return all(record.get(key) is None or isinstance(record[key], str) for key in keys)


def _exists(path: Path) -> bool:
    # Python 3.14 Path.exists() 会吞掉全部 OSError；这里仅把真正缺失当作可选文件缺省。
    try:
        path.stat()
    except FileNotFoundError:
        return False
    return True


def _check_condition(record) -> None:
    if record is None:
        return
    if not isinstance(record, dict):
        raise TypeError("condition must be an object")
    rows = record.get("records")
    if rows is not None and (not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows)):
        raise ValueError("condition records must be objects")
    if not _text_fields(record, ("status",)):
        raise ValueError("condition status must be text")
    for row in rows if rows is not None else [record]:
        if not _text_fields(row, ("condition", "reason", "source", "obs", "ts")):
            raise ValueError("condition labels must be text")


def _read_problem(out: dict, source: str, reason: str, count: int | None = None) -> None:
    problem = {"source": source, "reason": reason}
    if count is not None:
        problem["count"] = count
    if problem not in out.setdefault("read_errors", []):
        out["read_errors"].append(problem)
    out.update(state=(out.get("run_diagnostic") or {}).get("state", "unknown"), progress_reliable=False)


def summarize(run_dir: Path, now: float | None = None, stale_s: float = 120.0,
              *, verify: str = "delta") -> dict:
    return _collect(run_dir, now, stale_s, verify=verify)


def _collect(run_dir: Path, now: float | None = None, stale_s: float = 120.0,
             *, include_detail: bool = False, tail: int = 60, verify: str = "delta") -> dict:
    """每个来源只取一次观察供摘要和详情共用；不承诺跨文件原子性。"""
    if (run_dir.parent.name == "cases"
            and valid_id(run_dir.parent.parent.name)
            and run_dir.parent.parent.name.startswith("suite-")):
        run_id = f"{run_dir.parent.parent.name}/cases/{run_dir.name}"
    else:
        run_id = run_dir.name
    unreadable = False
    ev_path: Path | None = None
    try:
        ev_path = safe_rel_evidence_path(run_dir, "events.jsonl")
    except (OSError, ValueError):
        unreadable, sc = True, _Scan()
    else:
        try:
            sc = _scan(ev_path, detached=True, verify=verify)
        except OSError:
            unreadable, sc = True, _Scan()
    head = sc.head or {}
    kind = _kind(run_id)
    if not unreadable and not sc.missing:
        mtime = sc.mtime_ns / 1_000_000_000
    else:
        # 缺失/失败沿用路径或目录时间兜底；它不把失败观察变成有效进度。
        try:
            mtime = (ev_path.stat().st_mtime
                     if ev_path is not None and _exists(ev_path)
                     else run_dir.stat().st_mtime)
        except OSError:
            mtime = None
    out = {"run_id": run_id, "kind": kind, "kind_label": KINDS.get(kind, kind), "updated": mtime,
           "events": sc.count, "last_event": sc.tail[-1].get("event") if sc.tail else None}
    if kind == "suite":
        start = sc.start_event if (sc.start_event and sc.start_event.get("event") == "suite_start") else (head if head.get("event") == "suite_start" else {})
        cur = sc.current_case
        out.update(title=start.get("suite"), total=start.get("total"), done=sc.cases_done, verdicts=dict(sc.verdicts),
                   current=cur and {"case": cur.get("case"), "device": cur.get("device"), "index": cur.get("index")},
                   finished="suite_end" in sc.ended)
    elif kind == "run":
        start = sc.start_event if (sc.start_event and sc.start_event.get("event") == "run_start") else (head if head.get("event") == "run_start" else {})
        plan = start.get("steps") or []
        last, end = sc.last_step_event, sc.ended.get("run_end")
        out.update(title=start.get("case"), case_title=start.get("title"), total=len(plan) or None,
                   done=sc.steps_done, current=last.get("step") if last and last.get("event") == "step_start" else None,
                   last_outcome=sc.last_outcome, finished=end is not None, verdict=end and end.get("verdict"),
                   motion=sc.motion)
    else:
        out.update(title=None, last_state=sc.last_obs_state,
                   finished=any(k in sc.ended for k in ("explore_end", "console_end")))
    run_error = None
    diagnostic_error = None
    diagnostic = None
    try:
        if kind == "run":
            diagnostic_path = safe_rel_evidence_path(run_dir, "run_diagnostic.json")
            if _exists(diagnostic_path):
                diagnostic = _read_diagnostic(diagnostic_path, run_id)
                out["run_diagnostic"] = diagnostic
    except (ValueError, TypeError, RecursionError):
        diagnostic_error = "invalid_record"
    except OSError:
        diagnostic_error = "unreadable"
    summary_result = kind == "run" and (out.get("finished") or diagnostic is not None)
    if include_detail or summary_result:
        try:
            run_json = safe_rel_evidence_path(run_dir, "run.json")
            if _exists(run_json):
                run = _read_run(run_json)
                if summary_result:
                    out.update(run_summary(run))
                if include_detail:
                    out["steps"] = [_step_detail(s) for s in run.get("steps", [])]
                    out["cleanup"] = [_step_detail(s) for s in run.get("cleanup", [])]
                    out["assertions"] = project_assertions(run.get("assertions", []))
                    out["verdict_detail"] = run.get("verdict")
                    out["coverage"] = (run.get("verdict") or {}).get("coverage")
        except (ValueError, TypeError, RecursionError):
            run_error = "invalid_record"
        except OSError:
            run_error = "unreadable"
    now = time.time() if now is None else now
    old = mtime is None or now - mtime > stale_s
    if not out.get("finished"):
        out["state"] = "stale" if old and kind in ("run", "suite", "explore") else "running"
    else:
        out["state"] = "finished"
    if kind == "session" or (kind == "console" and not out.get("finished")):
        # 单步会话没有结束事件；控制台被强杀时也写不出 console_end：按最近更新时间区分
        out["state"] = "idle" if old else "active"
    if diagnostic:
        out["state"] = diagnostic["state"]
    if diagnostic_error:
        _read_problem(out, "run_diagnostic.json", diagnostic_error)
    if unreadable or sc.missing:
        _read_problem(out, "events.jsonl", "unreadable" if unreadable else "missing")
    if sc.invalid_lines:
        _read_problem(out, "events.jsonl", "invalid_record", sc.invalid_lines)
    if run_error:
        _read_problem(out, "run.json", run_error)
    if include_detail:
        out["tail"] = sc.tail[-tail:]
        try:
            rp = safe_rel_evidence_path(run_dir, "report.md")
            out["report"] = str(rp) if _exists(rp) else None
        except (OSError, ValueError):
            out["report"] = None
            _read_problem(out, "report.md", "unreadable")
    return out


def list_runs(runs_dir: Path, limit: int | None = 40, *, verify: str = "delta") -> list:
    """最近记录；limit=None 为显式历史读取，不承诺目录扫描期间的原子快照。"""
    runs_dir = Path(runs_dir)
    if not _exists(runs_dir):
        return []
    dirs = []
    for d in runs_dir.iterdir():
        if valid_id(d.name) and _kind(d.name) in KINDS:
            safe_d = _safe_run_dir(runs_dir, d.name, allow_stat_error=True)
            if safe_d is None:
                continue
            try:
                ev = safe_rel_evidence_path(safe_d, "events.jsonl")
                stamp = ev.stat().st_mtime if _exists(ev) else safe_d.stat().st_mtime
            except ValueError:
                try:
                    stamp = safe_d.stat().st_mtime
                except OSError:
                    stamp = 0.0
            except OSError:
                stamp = 0.0
            dirs.append((stamp, safe_d))
    dirs.sort(key=lambda x: (x[0], x[1].name), reverse=True)
    # 先读旧记录，让全历史读取后仍能缓存最新运行供实时监控复用。
    rows = [summarize(d, verify=verify) for _, d in reversed(dirs[:limit])]
    return list(reversed(rows))


def detail(runs_dir: Path, run_id: str, tail: int = 60, *, verify: str = "delta") -> dict | None:
    d = _safe_run_dir(runs_dir, run_id, allow_stat_error=True)
    if d is None:
        return None
    return _collect(d, include_detail=True, tail=tail, verify=verify)


def _step_detail(step: dict) -> dict:
    if not isinstance(step, dict):
        raise TypeError("step must be an object")
    attempts, sub_steps = step.get("attempts") or [], step.get("sub_steps") or []
    if not isinstance(attempts, list) or not all(isinstance(a, dict) for a in attempts):
        raise ValueError("attempts must be objects")
    if not isinstance(sub_steps, list):
        raise ValueError("sub_steps must be a list")
    if not _text_fields(step, ("step_id", "action", "outcome")):
        raise ValueError("step labels must be text")
    _check_condition(step.get("condition"))
    row = {"step_id": step.get("step_id"), "action": step.get("action"), "outcome": step.get("outcome"),
           "critical": step.get("critical"), "attempts": len(step.get("attempts") or []),
           "last_status": ((step.get("attempts") or [{}])[-1]).get("status")}
    for key in ("condition", "reason", "final_obs"):
        if key in step:
            row[key] = step[key]
    if step.get("sub_steps"):
        row["sub_steps"] = [_step_detail(s) for s in step["sub_steps"]]
    return row


def _safe_run_dir(runs_dir: Path, run_id: str, *, allow_stat_error: bool = False) -> Path | None:
    if not valid_id(run_id) and _parse_nested_suite_child_id(run_id) is None:
        return None
    try:
        run_dir = safe_rel_evidence_path(Path(runs_dir), run_id)
    except (OSError, ValueError):
        return None
    try:
        if not stat.S_ISDIR(run_dir.stat().st_mode):
            return None
    except FileNotFoundError:
        return None
    except OSError:
        return run_dir if allow_stat_error else None
    return run_dir


def _safe_regular_file(root: Path, filename: str) -> Path | None:
    try:
        target = safe_rel_evidence_path(root, filename)
        if not stat.S_ISREG(target.stat().st_mode):
            return None
    except (OSError, ValueError):
        return None
    return target


def _read_json_safe(root: Path, filename: str) -> tuple[dict | None, str | None]:
    """Return (dict_or_None, error_reason_or_None) without following symlinks inside root."""
    try:
        target = safe_rel_evidence_path(root, filename)
        if not _exists(target):
            return None, None
        if not stat.S_ISREG(target.stat().st_mode):
            return None, "invalid_path"
        obj = _load_record(target.read_text(encoding="utf-8"))
    except ValueError:
        return None, "invalid_record"
    except RecursionError:
        return None, "invalid_record"
    except OSError:
        return None, "unreadable"
    if not isinstance(obj, dict):
        return None, "invalid_record"
    return obj, None


def _read_regular_bytes(target: Path, max_bytes: int) -> tuple[int, bytes | None, str]:
    try:
        if not stat.S_ISREG(target.stat().st_mode):
            return 404, None, "目标不是普通文件"
        with target.open("rb") as fh:
            info = os.fstat(fh.fileno())
            if not stat.S_ISREG(info.st_mode):
                return 404, None, "目标不是普通文件"
            if info.st_size <= 0:
                return 404, None, "文件为空"
            if info.st_size > max_bytes:
                return 413, None, "文件超过大小上限"
            data = fh.read(max_bytes + 1)
    except FileNotFoundError:
        return 404, None, "文件不存在"
    except OSError:
        return 500, None, "读取文件失败"
    if len(data) > max_bytes:
        return 413, None, "文件超过大小上限"
    return 200, data, ""


def view(runs_dir: Path, run_id: str, *, verify: str = "delta") -> dict | None:
    """Return read-only report_model projection + summary metadata for /api/runs/<id>/view."""
    run_dir = _safe_run_dir(runs_dir, run_id)
    if run_dir is None:
        return None
    summary = _collect(run_dir, include_detail=True, tail=TAIL_KEEP, verify=verify)
    kind = summary["kind"]
    errors: list[dict] = list(summary.get("read_errors") or [])

    def add_err(source: str, reason: str) -> None:
        prob = {"source": source, "reason": reason}
        if prob not in errors:
            errors.append(prob)

    model = None
    model_kind = None
    diagnostic_model = None
    if kind == "run":
        doc, err = _read_json_safe(run_dir, "run.json")
        if err:
            add_err("run.json", err)
        elif doc is not None:
            try:
                model = build_run_model(doc).to_dict()
                model_kind = "run"
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                add_err("run.json", "invalid_record")
        if isinstance(summary.get("run_diagnostic"), dict):
            try:
                diagnostic_model = build_diagnostic_model(summary["run_diagnostic"])
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                add_err("run_diagnostic.json", "invalid_record")
            else:
                if model is None:
                    model = diagnostic_model
                    model_kind = "diagnostic"
    elif kind == "explore":
        doc, err = _read_json_safe(run_dir, "exploration.json")
        if err:
            add_err("exploration.json", err)
        elif doc is not None:
            try:
                model = build_exploration_model(doc)
                model_kind = "explore"
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                add_err("exploration.json", "invalid_record")
    elif kind == "suite":
        doc, err = _read_json_safe(run_dir, "suite_summary.json")
        if err:
            add_err("suite_summary.json", err)
        elif doc is not None:
            try:
                model = build_suite_model(doc)
                model_kind = "suite"
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                add_err("suite_summary.json", "invalid_record")
    elif kind == "session":
        doc, err = _read_json_safe(run_dir, "session_report.json")
        if err:
            add_err("session_report.json", err)
        elif doc is not None:
            try:
                model = build_session_model(doc)
                model_kind = "session"
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                add_err("session_report.json", "invalid_record")

    out = {
        "run_id": run_id,
        "kind": kind,
        "model_kind": model_kind,
        "verify": verify,
        "model": model,
        "summary": summary,
        "has_report_html": _safe_regular_file(run_dir, "report.html") is not None,
        "has_diagnostic_report_html": _safe_regular_file(run_dir, "diagnostic_report.html") is not None,
    }
    if diagnostic_model is not None:
        out["diagnostic_model"] = diagnostic_model
    if errors:
        out["read_errors"] = errors
    return out


def _list_dicts(value) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _keypoint_entries(run_dir: Path, kind: str) -> list[dict]:
    entries: list[dict] = []
    if kind == "run":
        doc, err = _read_json_safe(run_dir, "run.json")
        if doc and not err:
            entries.extend(_list_dicts(doc.get("verdict_evidence")))
        try:
            diag_path = safe_rel_evidence_path(run_dir, "run_diagnostic.json")
            if _exists(diag_path):
                diag = _read_diagnostic(diag_path, run_dir.name)
                last_ev = diag.get("last_evidence")
                if isinstance(last_ev, dict):
                    entries.append(last_ev)
        except (OSError, ValueError, TypeError, RecursionError):
            pass
    elif kind == "explore":
        doc, err = _read_json_safe(run_dir, "exploration.json")
        if doc and not err:
            entries.extend(_list_dicts(doc.get("verdict_evidence")))
    elif kind == "session":
        doc, err = _read_json_safe(run_dir, "session_report.json")
        if doc and not err:
            entries.extend(_list_dicts(doc.get("verdict_evidence")))
    elif kind == "suite":
        doc, err = _read_json_safe(run_dir, "suite_summary.json")
        if doc and not err:
            entries.extend(_list_dicts(doc.get("verdict_evidence")))
            for row in _list_dicts(doc.get("results")):
                entries.extend(_list_dicts(row.get("verdict_evidence")))
    return entries


def read_keypoint_screen(runs_dir: Path, run_id: str, obs_id: str,
                         *, child_run_id: str | None = None) -> tuple[int, bytes | None, str]:
    """Serve only key-point verdict_evidence / diagnostic last_evidence screenshots with strict path guards."""
    if (not valid_id(run_id) and _parse_nested_suite_child_id(run_id) is None) or observation_number(obs_id) is None:
        return 404, None, "无效的运行或观测标识"
    if child_run_id is not None:
        valid_legacy = valid_id(child_run_id) and child_run_id.startswith("run-")
        valid_nested = bool(_SAFE_SUITE_CHILD_DIR_RE.fullmatch(child_run_id)) and ".." not in child_run_id
        if not (valid_legacy or valid_nested):
            return 400, None, "无效的 child 参数"
    runs_dir = Path(runs_dir)
    run_dir = _safe_run_dir(runs_dir, run_id)
    if run_dir is None:
        return 404, None, "没有这个运行"
    kind = _kind(run_id)
    candidates = [e for e in _keypoint_entries(run_dir, kind) if e.get("obs_id") == obs_id]
    if not candidates:
        return 403, None, "仅允许访问关键点结论依据截图"
    saw_ok = False
    last_err = (403, None, "截图路径未通过安全校验")
    for entry in candidates:
        if entry.get("screenshot_status") != "ok":
            continue
        raw = entry.get("screenshot")
        if not isinstance(raw, str) or not raw:
            continue
        saw_ok = True
        norm = raw.replace("\\", "/")
        try:
            if kind == "suite" and norm.startswith("../run-"):
                raw_inner = raw[3:]
                norm_inner = norm[3:]
                match = _SUITE_SHOT_RE.fullmatch(norm_inner)
                if not match:
                    continue
                child_id, path_obs, filename = match.groups()
                if not valid_id(child_id) or path_obs != obs_id:
                    continue
                if child_run_id is not None and child_id != child_run_id:
                    continue
                mime = _IMAGE_MIME.get(Path(filename).suffix.lower())
                if not mime:
                    continue
                target = safe_rel_evidence_path(runs_dir, raw_inner)
            elif kind == "suite" and norm.startswith("cases/"):
                match = _NESTED_SUITE_SHOT_RE.fullmatch(norm)
                if not match:
                    continue
                child_id, path_obs, filename = match.groups()
                if ".." in child_id or path_obs != obs_id:
                    continue
                if child_run_id is not None and child_id != child_run_id:
                    continue
                mime = _IMAGE_MIME.get(Path(filename).suffix.lower())
                if not mime:
                    continue
                target = safe_rel_evidence_path(run_dir, norm)
            else:
                if child_run_id is not None:
                    continue
                parts = norm.split("/")
                if len(parts) != 3 or parts[0] != "obs" or parts[1] != obs_id:
                    continue
                mime = _IMAGE_MIME.get(Path(parts[2]).suffix.lower())
                if not mime:
                    continue
                target = safe_rel_evidence_path(run_dir, raw)
        except (OSError, ValueError):
            continue
        code, data, msg = _read_regular_bytes(target, MAX_SCREEN_BYTES)
        if code == 200:
            return 200, data, mime
        last_err = (code, None, msg)
    if not saw_ok:
        return 404, None, "该关键点没有可用截图"
    return last_err


def read_report_html(runs_dir: Path, run_id: str, kind: str = "report") -> tuple[int, bytes | None, str]:
    """Read local report.html or diagnostic_report.html strictly under runs_dir/<run_id> without following links."""
    if kind == "report":
        filename = "report.html"
    elif kind == "diagnostic":
        filename = "diagnostic_report.html"
    else:
        return 400, None, "kind 仅支持 report 或 diagnostic"
    run_dir = _safe_run_dir(runs_dir, run_id)
    if run_dir is None:
        return 404, None, "没有这个运行"
    try:
        target = safe_rel_evidence_path(run_dir, filename)
    except (OSError, ValueError):
        return 403, None, "报告路径未通过安全校验"
    return _read_regular_bytes(target, MAX_REPORT_HTML_BYTES)


def _extract_handoff_title(doc: dict) -> str | None:
    case = doc.get("case")
    if isinstance(case, dict):
        cid = case.get("id").strip() if isinstance(case.get("id"), str) and case.get("id").strip() else None
        ctitle = case.get("title").strip() if isinstance(case.get("title"), str) and case.get("title").strip() else None
        if cid and ctitle and ctitle != cid:
            return f"{cid} {ctitle}"
        return cid or ctitle
    for candidate in (case, doc.get("suite"), doc.get("goal")):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


def _extract_action_required(doc: dict, verdict) -> str | None:
    suite_ar = doc.get("suite_action_required") if isinstance(doc.get("suite_action_required"), dict) else None
    candidates = [doc.get("action_required")]
    if isinstance(verdict, dict):
        candidates.append(verdict.get("action_required"))
    if suite_ar is not None:
        candidates.append(suite_ar.get("summary"))
    saw_bool_true = False
    for raw in candidates:
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
        if raw is True:
            saw_bool_true = True
    if saw_bool_true:
        for reason in (
            doc.get("reason"),
            verdict.get("reason") if isinstance(verdict, dict) else None,
            suite_ar.get("summary") if suite_ar is not None else None,
            suite_ar.get("reason_code") if suite_ar is not None else None,
        ):
            if isinstance(reason, str) and reason.strip():
                return reason.strip()
        return "需要人工介入（源记录仅标记 action_required=true）"
    return None


def _non_empty_str(val) -> str | None:
    return val.strip() if isinstance(val, str) and val.strip() else None


def _read_handoff_events_source(rec_dir: Path) -> dict | None:
    """Safely inspect atomic capability events.jsonl without following links or exceeding MAX_HANDOFF_EVENTS_BYTES."""
    ev_path = _safe_regular_file(rec_dir, "events.jsonl")
    if ev_path is None:
        return None
    code, data, _ = _read_regular_bytes(ev_path, MAX_HANDOFF_EVENTS_BYTES)
    if code != 200 or not data:
        return None
    first_start: dict | None = None
    last_start: dict | None = None
    starts_by_cap: dict[str, dict] = {}
    last_end: dict | None = None
    for raw_line in re.split(br"[\r\n]", data):
        if not raw_line.strip():
            continue
        try:
            ev = _load_record(raw_line.decode("utf-8"))
        except (ValueError, RecursionError):
            continue
        if not isinstance(ev, dict):
            continue
        ev_name = ev.get("event")
        if not isinstance(ev_name, str) or not ev_name:
            continue
        if ev_name in _NON_CAPABILITY_RUN_EVENTS:
            return None
        if ev_name == "capability_start":
            if first_start is None:
                first_start = ev
            last_start = ev
            cap_s = _non_empty_str(ev.get("capability"))
            if cap_s:
                starts_by_cap[cap_s] = ev
        elif ev_name in ("capability_end", "capability_result"):
            last_end = ev
    if last_end is None:
        return None
    cap = _non_empty_str(last_end.get("capability"))
    if cap is None:
        cap = _non_empty_str((last_start or first_start or {}).get("capability"))
    start_ev = starts_by_cap.get(cap) if cap else (last_start or first_start)
    app_id = _non_empty_str(last_end.get("app")) or _non_empty_str((start_ev or {}).get("app"))
    title = f"{cap} ({app_id})" if (cap and app_id) else cap
    verdict_val = _non_empty_str(last_end.get("status"))
    ar = _extract_action_required(last_end, None)
    return {
        "action_required": ar,
        "source_missing": False,
        "display_message": ar or "源记录未包含 action_required 文本",
        "source_file": "events.jsonl",
        "title": title,
        "verdict": verdict_val,
    }


def _lookup_handoff_source(runs_dir: Path, source: dict) -> dict:
    rec_id = source.get("record")
    fallback = {"action_required": None, "source_missing": True,
                "display_message": "源记录已缺失，请核对运行目录"}
    if not isinstance(rec_id, str):
        return fallback
    rec_dir = _safe_run_dir(runs_dir, rec_id)
    if rec_dir is None:
        return fallback
    saw_summary_error = False
    for name in ("run.json", "suite_summary.json", "exploration.json", "session_report.json"):
        doc, err = _read_json_safe(rec_dir, name)
        if err:
            saw_summary_error = True
            continue
        if doc is None:
            continue
        verdict = doc.get("verdict")
        verdict_val = verdict.get("verdict") if isinstance(verdict, dict) else (verdict if isinstance(verdict, str) else None)
        title = _extract_handoff_title(doc)
        ar = _extract_action_required(doc, verdict)
        if ar is not None:
            return {"action_required": ar, "source_missing": False, "display_message": ar,
                    "source_file": name, "title": title, "verdict": verdict_val}
        return {"action_required": None, "source_missing": False,
                "display_message": "源记录未包含 action_required 文本",
                "source_file": name, "title": title, "verdict": verdict_val}
    if not saw_summary_error and _kind(rec_id) not in _SUMMARY_RECORD_KINDS:
        ev_info = _read_handoff_events_source(rec_dir)
        if ev_info is not None:
            return ev_info
    return fallback


def list_handoffs(runs_dir: Path) -> dict:
    """Read-only view of runs_dir/.human-handoffs/ preserving human_handoff.py invariants."""
    runs_dir = Path(runs_dir)
    out = {"runs_dir": str(runs_dir), "handoffs": [], "pending_count": 0}
    errors: list[dict] = []
    try:
        handoff_dir = safe_rel_evidence_path(runs_dir, ".human-handoffs")
    except (OSError, ValueError):
        out["read_errors"] = [{"source": ".human-handoffs", "reason": "invalid_path"}]
        return out
    try:
        if not handoff_dir.is_dir():
            return out
        entries = list(handoff_dir.iterdir())
    except FileNotFoundError:
        return out
    except OSError:
        out["read_errors"] = [{"source": ".human-handoffs", "reason": "unreadable"}]
        return out

    items = []
    notify_prefix_map: dict[str, list[dict]] = {}
    for entry in entries:
        m = re.fullmatch(r"([0-9a-f]{64})\.notify\.([A-Za-z0-9_\-]+)\.json", entry.name)
        if not m:
            continue
        ev_id, channel = m.groups()
        doc, err = _read_json_safe(handoff_dir, entry.name)
        if err or doc is None:
            continue
        notify_prefix_map.setdefault(ev_id, []).append({
            "channel": channel,
            "status": doc.get("status") if isinstance(doc.get("status"), str) else None,
            "ts": doc.get("ts") if isinstance(doc.get("ts"), str) else None,
        })

    for entry in entries:
        m = _EVENT_ID_RE.fullmatch(entry.name)
        if not m:
            continue
        event_id = m.group(1)
        doc, err = _read_json_safe(handoff_dir, entry.name)
        if err or doc is None:
            errors.append({"source": entry.name, "reason": err or "invalid_record"})
            continue
        source = doc.get("source")
        if (doc.get("event_id") != event_id or not isinstance(source, dict)
                or not isinstance(source.get("record"), str) or not source["record"]):
            errors.append({"source": entry.name, "reason": "invalid_record"})
            continue
        try:
            marker = safe_rel_evidence_path(handoff_dir, f"{event_id}.claimed")
            if marker.is_dir():
                claim = "claimed"
            elif _exists(marker):
                claim = "invalid"
                errors.append({"source": f"{event_id}.claimed", "reason": "invalid_record"})
            else:
                claim = "unclaimed"
        except (OSError, ValueError):
            claim = "invalid"
            errors.append({"source": f"{event_id}.claimed", "reason": "invalid_path"})

        resolved, res_err = _read_json_safe(handoff_dir, f"{event_id}.resolved.json")
        if res_err:
            errors.append({"source": f"{event_id}.resolved.json", "reason": res_err})
            resolved = None

        try:
            updated = entry.stat().st_mtime
        except OSError:
            updated = None

        src_info = _lookup_handoff_source(runs_dir, source)
        item = {
            "event_id": event_id,
            "source": source,
            "claim": claim,
            "resolved": resolved,
            "updated": updated,
            **src_info,
        }
        if event_id in notify_prefix_map:
            item["notifications"] = sorted(notify_prefix_map[event_id], key=lambda x: x["channel"])
        items.append(item)

    items.sort(key=lambda x: (x["updated"] or 0.0, x["event_id"]), reverse=True)
    out["handoffs"] = items
    out["pending_count"] = sum(1 for item in items if item["claim"] == "unclaimed" and item["resolved"] is None)
    if errors:
        out["read_errors"] = errors
    return out

