"""通用小工具：JSON 读写、ID、哈希与时间。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

SKILL_ROOT = Path(__file__).resolve().parent.parent
_MISSING = object()
_STABLE_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class SecretFormatError(ValueError):
    """外置凭据配置形态不合法（绝不回显原始值）。"""


def unwrap_secret_value(raw: Any, *, key: Optional[str] = None) -> Optional[str]:
    """解析外置凭据配置值：兼容标量字符串与 {"value": "..."} 对象，拒绝非法形态。"""
    if raw is None:
        return None
    if isinstance(raw, dict):
        if "value" not in raw or not isinstance(raw["value"], str):
            label = f" {key}" if key else ""
            raise SecretFormatError(f"外置凭据{label} 配置形态不合法（对象形式须包含字符串字段 value）")
        val = raw["value"]
        return val if val else None
    if isinstance(raw, str):
        return raw if raw else None
    label = f" {key}" if key else ""
    raise SecretFormatError(
        f"外置凭据{label} 配置形态不合法（须为字符串或 {{\"value\": \"...\"}} 对象，收到 {type(raw).__name__}）"
    )


def resolve_secret_value(secrets_cfg: Optional[dict], key: str) -> Optional[str]:
    """统一读取单个外置凭据：优先 VPD_SECRET_<key> 环境变量，其次 secrets[key]。"""
    env_val = os.environ.get(f"VPD_SECRET_{key}")
    if env_val:
        return env_val
    raw = (secrets_cfg or {}).get(key)
    return unwrap_secret_value(raw, key=key)


def extract_secret_strings(secrets_cfg: Optional[dict]) -> list[str]:
    """安全提取 secrets 配置中所有可用于脱敏/分类的字符串值（兼容 {"value": "..."} 形态）。"""
    out: list[str] = []
    for raw in (secrets_cfg or {}).values():
        try:
            val = unwrap_secret_value(raw)
        except SecretFormatError:
            val = None
        if val:
            out.append(val)
    return out


def validate_stable_id(value: str, *, error_message: str = "ID 不能是路径，须为字母/数字开头的稳定 ID") -> None:
    """跨平台稳定文件名 ID 契约：拒绝对路径/遍历、尾随点或空格、超长及 Windows 保留设备名。"""
    if (not isinstance(value, str) or not value or len(value) > 128
            or not _STABLE_ID_RE.fullmatch(value)
            or value.endswith(".")
            or value.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES):
        raise ValueError(error_message)


@contextmanager
def session_lock(lock_dir: Path, timeout_s: float = 30):
    """跨进程互斥目录操作；进程退出由 OS 释放，锁文件无需删除或猜测陈旧性。"""
    lock_dir.mkdir(parents=True, exist_ok=True)
    with (lock_dir / ".session.lock").open("a+b") as handle:
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("同一会话正在执行另一个操作，等待会话锁超时")
                time.sleep(0.05)
        try:
            # Windows can lock byte 0 beyond EOF; POSIX flock does not need
            # any file content. Initialize the legacy marker only under that
            # lock, or a first-use contender may be denied while flushing it.
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    return f"{prefix}-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"


def read_json(path, default: Any = _MISSING):
    p = Path(path)
    if not p.exists():
        if default is not _MISSING:
            return default
        raise FileNotFoundError(f"文件不存在: {p}")
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data: Any, exclusive: bool = False) -> Path:
    """exclusive=True 用于证据文件：目标已存在即报错，保证原始证据不会被覆盖。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    if exclusive:
        with p.open("x", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return p
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    # Windows can briefly deny replacement while another process holds the file.
    # Retry the same atomic operation, never truncate/fallback; persistent denial still raises
    # and preserves the staged .tmp file as forensic evidence (see test_atomic_json.py).
    for attempt in range(5):
        try:
            os.replace(tmp, p)
            break
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33) or attempt == 4:
                raise
            time.sleep(0.05 * (attempt + 1))
    return p


def append_jsonl(path, record: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(record, ensure_ascii=False, default=str).encode("utf-8") + b"\n"
    with p.open("ab+") as f:
        prefix = b""
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) not in (b"\n", b"\r"):
                prefix = b"\n"  # Preserve a complete final record without a line terminator.
        f.write(prefix + data)


def read_jsonl(path) -> list:
    p = Path(path)
    if not p.exists():
        return []
    with p.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_jsonl_recoverable(path) -> tuple:
    """读取 JSONL，只容忍**末行在写入途中被截断**（进程被杀）：丢弃末行并返回 (records, dropped)。
    dropped 为 None 表示没有截断，否则是 {"tail": "<被丢弃内容的取证前缀>"}，由调用方留证。

    先按 CR/LF 字节划分物理记录（CRLF 的空段忽略），再逐条解码；字符串内的 Unicode
    行分隔字符不是记录边界。无终止符的最后一条 JSON 非法时，沿用尾行截断留证；UTF-8
    只容忍 EOF 处未写完的多字节序列，整条尾记录丢弃，合法前缀仅用于留证，不接受为事件。
    有终止符或中间记录的损坏，以及其他 UTF-8 错误仍抛异常，不自动修复原文件。"""
    p = Path(path)
    if not p.exists():
        return [], None
    lines = re.split(br"[\r\n]", p.read_bytes())
    out, dropped = [], None
    for i, raw in enumerate(lines):
        if not raw.strip():
            continue
        tail = i == len(lines) - 1  # 仅最后一段没有 CR/LF 终止符
        try:
            line = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            if not (tail and e.reason == "unexpected end of data" and e.end == len(raw)):
                raise
            prefix = raw[:e.start].decode("utf-8")
            dropped = {"tail": (prefix[:104] + f"<utf8:{len(raw) - e.start}B>" + "…")[:120]}
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            if tail:
                dropped = {"tail": line[:104] + "…"}
            else:
                raise
    return out, dropped


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def sha256_obj(obj: Any) -> str:
    return sha256_bytes(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8"))


def short_hash(obj: Any, n: int = 12) -> str:
    return sha256_obj(obj)[:n]


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)
