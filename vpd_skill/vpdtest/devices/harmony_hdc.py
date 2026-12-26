"""Harmony 真机适配器：直接调用 hdc / uitest / aa / bm。

复用：命令词汇与 app/utils/hdc_util.py、hmdriver2 1.4.3 一致（dumpLayout、uiInput、aa start、
bm dump、hidumper）。适配：参数用列表传递（不拼 shell 字符串）、每条命令有超时、hdc 退出码
恒为 0 时按输出内容判失败、dumpLayout 限定 -b <bundle> 避免采集其他 APP 窗口内容。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Optional

from ..outcomes import LAUNCHER, DeviceResult

KEYS = {"back": "Back", "home": "Home", "enter": "2054", "move_end": "2082", "delete": "2055"}
_FAIL_MARKERS = ("[fail]", "error:", "error code:")
_LOCKED_MARKERS = ("10106102", "screen is locked")
# 2026-09-29 真机运行中出现：hdc 通道重建期间所有命令都返回该错误，几秒后自行恢复
_TRANSPORT_MARKERS = ("e000004", "communication channel is being established")
_INFO_PROPS = (
    ("model", "const.product.model"),
    ("name", "const.product.name"),
    ("os", "const.ohos.fullname"),
    ("software", "const.product.software.version"),
)
_SAFE_SHELL_TOKEN = re.compile(r"^[A-Za-z0-9_.:/-]+$")
_OFFLINE_CLASSES = ("device_offline", "tool_missing")
_PREFLIGHT_OFFLINE_CLASSES = ("device_offline", "transport_unavailable", "tool_missing",
                              "tool_execution_error", "timeout")


def _valid_part(token) -> bool:
    """Validate a single Harmony bundle/module/ability identifier token (fail closed on flags or shell syntax)."""
    return bool(isinstance(token, str) and token and not token.startswith("-")
                and ":" not in token and "/" not in token
                and _SAFE_SHELL_TOKEN.fullmatch(token))


def _uses_native_shell(device) -> bool:
    """仅当未 monkeypatch _shell/_run 且为真实 HdcDevice 时启用单 shell 合并采集，保持所有单元测试桩语义不变。"""
    return (isinstance(device, HdcDevice)
            and type(device)._shell is HdcDevice._shell and "_shell" not in device.__dict__
            and type(device)._run is HdcDevice._run and "_run" not in device.__dict__)


def _parse_batch_sections(raw: str, sep: str, labels: tuple[str, ...]) -> Optional[dict[str, tuple[str, int]]]:
    out = {}
    last_end = 0
    for label in labels:
        m = re.search(rf"{re.escape(sep)}:BEGIN:{re.escape(label)}\r*\n(.*?)\r*\n{re.escape(sep)}:END:{re.escape(label)}:(-?\d+)",
                      raw or "", re.S)
        if not m:
            return None
        out[label] = (m.group(1), int(m.group(2)))
        last_end = max(last_end, m.end())
    # 若 hdc 自身在末尾 stderr 报告传输/离线/执行错误，拒绝按正常段结果消费。
    if classify_output((raw or "")[last_end:]):
        return None
    return out


def _parse_param_result(errors: dict, prop: str, raw: str, ok: bool,
                        error_class: Optional[str], error: Optional[str]) -> Optional[str]:
    errors.pop(prop, None)
    # 参数不存在是该查询的有效结果，不能与命令执行失败合并为同一个 None。
    absent = bool(re.fullmatch(r"Get parameter\s+.+?\s+fail!", (raw or "").strip(), re.IGNORECASE))
    if not ok and not (error_class == "command_failed" and absent):
        errors[prop] = {"error_class": error_class, "error": error, "raw": raw, "query": prop}
    v = (raw or "").strip() if ok else ""
    return None if (not v or "fail" in v.lower()) else v  # 不存在的参数输出 "Get parameter ... fail!"


def classify_output(text: str) -> Optional[str]:
    """hdc 在失败时常常仍返回 0，必须看输出。返回错误类别或 None。"""
    low = (text or "").lower()
    if any(m in low for m in _LOCKED_MARKERS):
        return "screen_locked"
    if any(m in low for m in _TRANSPORT_MARKERS):
        return "transport_unavailable"
    if ("not match target" in low or "connect-key" in low
            or re.search(r"\[fail\]\s*\[e001005\]\s*device not found or connected\b", low)):
        return "device_offline"
    if any(m in low for m in _FAIL_MARKERS):
        return "command_failed"
    return None


def list_hdc_targets(hdc: str = "hdc", timeout_s: float = 5.0) -> Optional[list[str]]:
    """Return online HDC target serials, or None when discovery itself fails/hdc is unavailable."""
    try:
        r = subprocess.run(
            [hdc, "list", "targets"],
            capture_output=True,
            timeout=timeout_s,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            env={k: v for k, v in os.environ.items() if not k.upper().startswith("VPD_SECRET_")},
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None
    out = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
    if r.returncode != 0 or classify_output(out):
        return None
    seen: list[str] = []
    for raw in (r.stdout or b"").decode("utf-8", "replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if "empty" in low or "offline" in low:
            continue
        token = line.split()[0]
        if token and token not in seen:
            seen.append(token)
    return seen


def parse_foreground(dump: str) -> Optional[str]:
    """解析 `aa dump -l`：返回 state #FOREGROUND 的 mission 对应的 bundle name。"""
    bundle = None
    for line in (dump or "").splitlines():
        s = line.strip()
        m = re.match(r"bundle name \[(.*?)\]", s)
        if m:
            bundle = m.group(1)
        elif re.match(r"state #FOREGROUND\b", s) and bundle:
            return bundle
        elif s.startswith("Mission ID"):
            bundle = None
    return None


def foreground_from_evidence(aa_dump: str, windows: Optional[list]) -> Optional[str]:
    """前台判定：aa dump 的 #FOREGROUND 任务为准；OpenHarmony 6.x（Mate 80 6.1.1.120 实测）
    桌面前台时任务列表里没有 #FOREGROUND——用窗口表兜底：正在显示的窗口全部属于 SCB*
    （sceneboard：桌面/壁纸/状态栏/导航条）时判为桌面前台（LAUNCHER）。
    窗口表里有非 SCB 窗口却对不上任何 FOREGROUND 任务、或窗口表查不到 → None（不猜）。"""
    fg = parse_foreground(aa_dump)
    if fg is None and windows and all(w.startswith("SCB") for w in windows):
        return LAUNCHER
    return fg


def parse_kv(dump: str, key: str) -> Optional[str]:
    m = re.search(rf"\b{re.escape(key)}\s*:?\s+(\w+)", dump or "")
    return m.group(1) if m else None


def _parse_bundle_version(dump: str, bundle: Optional[str] = None) -> tuple[Optional[str], Optional[str]]:
    """Prefer the BundleInfo root; nested versionName values belong to other objects."""
    raw = (dump or "").strip()
    header = re.match(r"^([^\s:{}]+):\s*(?=[\{\[])", raw)
    if header:
        if bundle and header.group(1) != bundle:
            return None, "app_version_bundle_mismatch"
        raw = raw[header.end():]
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        if raw.startswith("{"):
            return None, "app_version_unavailable"
        obj = None
    if isinstance(obj, dict):
        name = obj.get("name")
        if bundle and name and name != bundle:
            return None, "app_version_bundle_mismatch"
        version = obj.get("versionName")
        if isinstance(version, str) and version:
            return version, None
        return None, "app_version_unavailable"
    if obj is not None:
        # A valid JSON array or scalar is not a BundleInfo object.
        return None, "app_version_unavailable"
    # Legacy partial output is accepted only when it names one distinct version.
    versions = {v for v in re.findall(r'"versionName"\s*:\s*"([^\"]*)"', raw) if v}
    if len(versions) == 1 and not header:
        return next(iter(versions)), None
    if len(versions) > 1:
        return None, "app_version_ambiguous"
    return None, "app_version_unavailable"


def parse_version(dump: str) -> Optional[str]:
    return _parse_bundle_version(dump)[0]


_WIN_ROW_RE = re.compile(r"^(\S+)\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+(-?\d+)\s+\d+\s+\[\s*-?\d+\s+-?\d+\s+(\d+)\s+(\d+)\s*\]")


def parse_windows(dump: str) -> Optional[list]:
    """解析 `hidumper -s WindowManagerService -a -a` 的窗口表，返回正在显示的窗口名（ZOrd≠-1 且有面积）。

    名称被截断到 20 个字符（如 SCBBannerNotificatio）。认不出表头时返回 None：格式不明不能当成"没有弹层"。
    """
    if "WindowName" not in (dump or ""):
        return None
    shown = []
    for line in dump.splitlines():
        m = _WIN_ROW_RE.match(line.strip())
        if m and m.group(2) != "-1" and int(m.group(3)) > 0 and int(m.group(4)) > 0:
            shown.append(m.group(1))
    return shown


def find_pin_pad(tree_raw: dict) -> Optional[dict]:
    """锁屏数字键盘：0-9 各恰好一个可点击容器，且 1-9 排成 3 列 × 3 行、0 在 8 的正下方。认不准 → None（不猜着点）。
    数字取 text，text 为空时取 originalText：Pura X Max（OpenHarmony 6.1.1.135）锁屏键盘的 text 全空、数字只在
    originalText 里（2026-10-01 真机 dumpLayout）；Mate 80 上 text 就是数字。"""
    from ..tree import UiTree
    t = UiTree(tree_raw)
    keys = {}
    for n in t.nodes:
        digit = n.text or str(n.attrs.get("originalText", "") or "")
        if len(digit) == 1 and digit in "0123456789" and t.shown(n):
            h = t.clickable_container(n)
            if not h.clickable:
                continue
            if digit in keys and keys[digit].bounds != h.bounds:
                return None  # 同一数字出现两个可点击位置（比如通知里的数字按钮）：不认
            keys[digit] = h
    if sorted(keys) != list("0123456789"):
        return None
    cx = {d: (keys[d].bounds[0] + keys[d].bounds[2]) // 2 for d in keys}
    cy = {d: (keys[d].bounds[1] + keys[d].bounds[3]) // 2 for d in keys}
    tol = max(8, (keys["1"].bounds[2] - keys["1"].bounds[0]) // 4)
    rows, cols = ("123", "456", "789"), ("147", "258", "369")
    grid_ok = all(abs(cy[r[0]] - cy[d]) <= tol for r in rows for d in r) \
        and all(abs(cx[c[0]] - cx[d]) <= tol for c in cols for d in c) \
        and abs(cx["0"] - cx["8"]) <= tol and cy["0"] > cy["8"] and cy["4"] > cy["1"] and cx["2"] > cx["1"]
    return {d: (cx[d], cy[d]) for d in keys} if grid_ok else None


BLANK_PIN_LAYOUT = "standard_3x4_blank"


def find_blank_pin_pad(tree_raw: dict) -> Optional[dict]:
    """仅供逐设备显式配置使用：完整无标签 3×4 等大格；不从部分标签推断数字。"""
    from ..tree import UiTree
    t = UiTree(tree_raw)
    cells = [n for n in t.nodes if n.clickable]
    # 不过滤坏格后挑选 12 个，也不把重叠/嵌套按钮按 bounds 去重。
    if len(cells) != 12 or not t.nodes or t.nodes[0].bounds != t.window_rect():
        return None
    # 标签路径没形成完整键盘，不代表当前界面无标签；独立数字也可能属于另一套布局。
    for node in t.nodes:
        if t.shown(node) and any(re.fullmatch(r"[0-9]", str(node.attrs.get(field, "")).strip())
                                 for field in ("text", "originalText")):
            return None
    for cell in cells:
        current = cell
        while current is not None:
            if not current.visible or not current.enabled:
                return None
            current = t.nodes[current.parent] if current.parent is not None else None
        if cell.bounds[0] < 0 or cell.bounds[1] < 0 or t.visible_rect(cell) != cell.bounds:
            return None  # 越界、裁剪或模态遮挡均不得按完整格处理。
        pending = [cell.idx]
        while pending:
            node = t.nodes[pending.pop()]
            values = (node.attrs.get(field) for field in ("text", "originalText", "description", "id"))
            if any(value is not None and (not isinstance(value, str) or value.strip()) for value in values):
                return None
            pending.extend(node.children)
        receiver = t.touch_target(*cell.center)
        if receiver is None or not t.is_within(receiver, cell):
            return None
    boxes = [n.bounds for n in cells]
    sizes = {(b[2] - b[0], b[3] - b[1]) for b in boxes}
    xs, ys = sorted({b[0] for b in boxes}), sorted({b[1] for b in boxes})
    if len(sizes) != 1 or len(xs) != 3 or len(ys) != 4:
        return None
    width, height = next(iter(sizes))
    if xs[1] - xs[0] != xs[2] - xs[1] or xs[1] - xs[0] < width \
            or len({ys[i + 1] - ys[i] for i in range(3)}) != 1 or ys[1] - ys[0] < height:
        return None
    positions = {(n.bounds[0], n.bounds[1]): n for n in cells}
    if len(positions) != 12 or set(positions) != {(x, y) for x in xs for y in ys}:
        return None
    ordered = [positions[(x, y)].center for y in ys[:3] for x in xs]
    return {**dict(zip("123456789", ordered)), "0": positions[(xs[1], ys[3])].center}


_SECTION_RE = re.compile(r"^-+\s*(Screen|Display) ID:\s*(\d+)\s*-+$")
_KV_RE = re.compile(r"^([A-Za-z][\w<>, ]*?):?\s{2,}(.+?)\s*,?\s*$")
_FOLD_MAP = {"EXPAND": "expanded", "FOLDED": "folded", "HALF_FOLD": "half_folded", "UNKNOWN": "unknown"}


def parse_display(dump: str) -> dict:
    """解析 `hidumper -s DisplayManagerService -a -a`，只读 Screen ID / Display ID 段（该输出的其他段含
    后台进程列表，不读取、不保存）。字段按 2026-09-29 Mate 80 Pro Max（直板）真机输出校准；
    折叠屏上的多屏与折叠状态字段未经真机验证。"""
    sections, cur = {}, None
    for raw in (dump or "").splitlines():
        line = raw.strip()
        m = _SECTION_RE.match(line)
        if m:
            cur = sections.setdefault(f"{m.group(1).lower()}:{m.group(2)}", {})
            continue
        if line.startswith("-----"):  # 其他分隔行结束当前段
            cur = None
            continue
        if cur is None:
            continue
        kv = _KV_RE.match(line)
        if kv and kv.group(1) not in cur:  # 同段内重复的键取第一次出现
            cur[kv.group(1).strip()] = kv.group(2).strip()
    disp = sections.get("display:0", {})
    screens = [v for k, v in sections.items() if k.startswith("screen:")]
    screen = next((s for s in screens if disp.get("Width") and
                   (s.get("Bounds<L,T,W,H>") or "").replace(" ", "").split(",")[2:4] == [disp["Width"], disp.get("Height")]),
                  screens[0] if screens else {})

    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    w = num(disp.get("Width")) or num(screen.get("Width"))
    h = num(disp.get("Height")) or num(screen.get("Height"))
    density = num(screen.get("VirtualPixelRatio")) or num(screen.get("Density"))
    fold_raw = screen.get("DisplayFoldStatus") or screen.get("PhysicalFoldStatus")
    return {"width_px": int(w) if w else None, "height_px": int(h) if h else None, "density": density,
            "rotation": screen.get("Rotation"), "fold_status": _FOLD_MAP.get(fold_raw, fold_raw.lower() if fold_raw else None),
            "fold_status_raw": fold_raw, "screens": len(screens)}


def unlock_swipe_points(disp: dict) -> Optional[tuple]:
    """锁屏上滑起止点按当前显示尺寸比例算（直板/折叠展开/横屏都适用）：水平居中，从 84% 高滑到 32% 高。
    比例取自 Mate 80（1320×2848）上验证过的 660,2400→660,900。尺寸拿不到 → None，由调用方停下。"""
    w, h = (disp or {}).get("width_px"), (disp or {}).get("height_px")
    if not w or not h:
        return None
    return int(w * 0.5), int(h * 0.843), int(w * 0.5), int(h * 0.316)


def infer_device_form(fold_param: Optional[str], fold_status: Optional[str]) -> tuple:
    """直板/折叠是设备属性，只用于记录与分组；布局判断看窗口 vp 宽度。"""
    if fold_param or fold_status in ("expanded", "folded", "half_folded"):
        return "foldable", "const.window.foldscreen.type 存在或折叠状态为已知值"
    if fold_status == "unknown":
        return "bar", "无 const.window.foldscreen.type 且折叠状态 UNKNOWN（直板机真机观测）"
    return None, "无法判断"


class HdcDevice:
    kind = "hdc"

    def __init__(self, serial: Optional[str] = None, hdc: str = "hdc", timeout_s: float = 20.0,
                 pin_pad_layout: Optional[str] = None):
        self.hdc, self.timeout_s = hdc, timeout_s
        # 自动发现首设备不能继承显式设备的几何配置。
        explicit_serial = bool(serial and serial.strip() and serial == serial.strip()
                               and not any(ch in serial for ch in "*?[]"))
        self.pin_pad_layout = pin_pad_layout if explicit_serial and pin_pad_layout == BLANK_PIN_LAYOUT else None
        self.pin_pad_source = None
        self.target_discovery_error = None
        self.serial = serial or self._first_target()
        self.poll_interval = 1.0
        self.spec = f"hdc:{self.serial}"
        self.last_query_error = None

    # ---- 基础执行 ----
    def _run(self, args: list, op: str, timeout: Optional[float] = None, with_target: bool = True,
             *, raw_payload_marker: Optional[str] = None) -> DeviceResult:
        cmd = [self.hdc] + (["-t", self.serial] if with_target and self.serial else []) + args
        t0 = time.monotonic()
        try:
            # Host secrets (PINs, passwords, phones, SMS codes) never belong in HDC subprocesses.
            r = subprocess.run(cmd, capture_output=True, timeout=timeout or self.timeout_s,
                               creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                               env={k: v for k, v in os.environ.items()
                                    if not k.upper().startswith("VPD_SECRET_")})
        except FileNotFoundError:
            return DeviceResult(op, False, False, "tool_missing", f"找不到 {self.hdc}，请确认已加入 PATH")
        except subprocess.TimeoutExpired as e:
            raw = "".join(v.decode("utf-8", "replace") if isinstance(v, bytes) else (v or "")
                          for v in (e.stdout, e.stderr))
            return DeviceResult(op, True, False, "timeout", f"{op} 超过 {e.timeout}s 未返回",
                                raw=raw, duration_ms=int((time.monotonic() - t0) * 1000))
        except OSError as e:
            return DeviceResult(op, None, False, "tool_execution_error", str(e),
                                duration_ms=int((time.monotonic() - t0) * 1000))
        out = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
        ms = int((time.monotonic() - t0) * 1000)
        # 含数据载荷（例如 UI 树 JSON）的命令只按哨兵之前的控制头判错，避免页面文案里的 "error:" 触发误判。
        header = out.split(raw_payload_marker, 1)[0] if (raw_payload_marker and raw_payload_marker in out) else out
        err = classify_output(header) or ("command_failed" if r.returncode != 0 else None)
        return DeviceResult(op, True, err is None, err, header.strip()[:300] if err else None, out, ms)

    def _shell(self, *args, op: str, timeout: Optional[float] = None) -> DeviceResult:
        return self._run(["shell", *[str(a) for a in args]], op, timeout)

    def _first_target(self) -> Optional[str]:
        r = self._run(["list", "targets"], "list_targets", with_target=False)
        self.target_discovery_error = (None if r.ok else {
            "stage": "device_discovery", "op": r.op, "sent": r.sent, "executor_ok": r.ok,
            "error_class": r.error_class or "device_discovery_error", "error": r.error,
            "raw": r.raw, "duration_ms": r.duration_ms})
        lines = [ln.strip() for ln in r.raw.splitlines() if ln.strip() and "Empty" not in ln]
        return lines[0] if r.ok and lines else None

    # ---- 状态采集 ----
    def _param(self, prop: str) -> Optional[str]:
        r = self._shell("param", "get", prop, op="param_get")
        errors = getattr(self, "param_query_errors", {})
        val = _parse_param_result(errors, prop, r.raw, r.ok, r.error_class, r.error)
        self.param_query_errors = errors
        return val

    def info(self) -> dict:
        out = {"serial": self.serial, "kind": self.kind}
        errors = {}
        if _uses_native_shell(self):
            sep = f"__VPD_INFO_{uuid.uuid4().hex[:10]}__"
            parts = [f"echo {sep}:BEGIN:{key}; param get {prop} 2>&1; _rc=$?; echo ''; echo {sep}:END:{key}:$_rc"
                     for key, prop in _INFO_PROPS]
            r = self._run(["shell", "; ".join(parts) + "; true"], "param_get_batch",
                          raw_payload_marker=f"{sep}:BEGIN:")
            parsed = _parse_batch_sections(r.raw, sep, tuple(k for k, _ in _INFO_PROPS)) if r.ok else None
            param_errors = getattr(self, "param_query_errors", {})
            if parsed is not None:
                for key, prop in _INFO_PROPS:
                    sec_raw, sec_rc = parsed[key]
                    sec_err = classify_output(sec_raw) or ("command_failed" if sec_rc != 0 else None)
                    out[key] = _parse_param_result(
                        param_errors, prop, sec_raw, sec_err is None, sec_err,
                        sec_raw.strip()[:300] if sec_err else None)
                    if prop in param_errors:
                        errors[prop] = param_errors[prop]
            else:
                err_cls = r.error_class or classify_output(r.raw) or "command_failed"
                err_msg = r.error or r.raw.strip()[:300]
                for key, prop in _INFO_PROPS:
                    out[key] = None
                    param_errors[prop] = errors[prop] = {
                        "error_class": err_cls, "error": err_msg, "raw": r.raw, "query": prop}
            self.param_query_errors = param_errors
        else:
            for key, prop in _INFO_PROPS:
                out[key] = self._param(prop)
                error = getattr(self, "param_query_errors", {}).get(prop)
                if error:
                    errors[prop] = error
        if errors:
            out["query_errors"] = errors  # 身份补充元数据失败留证，不改变独立的产品/动作判定。
        return out

    def display_info(self) -> dict:
        fold_prop = "const.window.foldscreen.type"
        if _uses_native_shell(self):
            sep = f"__VPD_DISP_{uuid.uuid4().hex[:10]}__"
            script = (f"echo {sep}:BEGIN:DISP; hidumper -s DisplayManagerService -a -a 2>&1; _rc=$?; echo ''; echo {sep}:END:DISP:$_rc; "
                      f"echo {sep}:BEGIN:FOLD; param get {fold_prop} 2>&1; _rc=$?; echo ''; echo {sep}:END:FOLD:$_rc; true")
            r = self._run(["shell", script], "display_dump_batch", raw_payload_marker=f"{sep}:BEGIN:")
            parsed = _parse_batch_sections(r.raw, sep, ("DISP", "FOLD")) if r.ok else None
            if parsed is None:
                err_cls = r.error_class or classify_output(r.raw) or "command_failed"
                err_msg = r.error or r.raw.strip()[:300]
                return {"source": "hidumper DisplayManagerService", "error_class": err_cls, "error": err_msg,
                        "raw": r.raw, "density": None,
                        "execution_error": {"error_class": err_cls, "error": err_msg, "raw": r.raw,
                                            "query": "display_dump"}}
            disp_raw, disp_rc = parsed["DISP"]
            disp_err = classify_output(disp_raw) or ("command_failed" if disp_rc != 0 else None)
            if disp_err:
                err_msg = disp_raw.strip()[:300]
                return {"source": "hidumper DisplayManagerService", "error_class": disp_err, "error": err_msg,
                        "raw": disp_raw, "density": None,
                        "execution_error": {"error_class": disp_err, "error": err_msg, "raw": disp_raw,
                                            "query": "display_dump"}}
            d = parse_display(disp_raw)
            fold_raw, fold_rc = parsed["FOLD"]
            fold_err = classify_output(fold_raw) or ("command_failed" if fold_rc != 0 else None)
            param_errors = getattr(self, "param_query_errors", {})
            fold_param = _parse_param_result(
                param_errors, fold_prop, fold_raw, fold_err is None, fold_err,
                fold_raw.strip()[:300] if fold_err else None)
            self.param_query_errors = param_errors
            error = param_errors.get(fold_prop)
        else:
            r = self._shell("hidumper", "-s", "DisplayManagerService", "-a", "-a", op="display_dump")
            if not r.ok:
                return {"source": "hidumper DisplayManagerService", "error_class": r.error_class, "error": r.error,
                        "raw": r.raw, "density": None,
                        "execution_error": {"error_class": r.error_class, "error": r.error, "raw": r.raw,
                                            "query": "display_dump"}}
            d = parse_display(r.raw)
            fold_param = self._param(fold_prop)
            error = getattr(self, "param_query_errors", {}).get(fold_prop)
        d["device_form"], d["device_form_basis"] = infer_device_form(fold_param, d.get("fold_status"))
        if error:
            d["execution_error"] = error
            if d.get("fold_status") not in ("expanded", "folded", "half_folded"):
                d["device_form"], d["device_form_basis"] = None, "折叠属性查询失败，无独立证据确认设备形态"
        d.update(foldscreen_type=fold_param, source="hidumper DisplayManagerService")
        return d

    def app_version(self, bundle: str) -> Optional[str]:
        if not _valid_part(bundle):
            self.version_query_error = {"error_class": "invalid_step",
                                        "error": f"非法 bundle 标识：{bundle!r}", "raw": ""}
            return None
        r = self._shell("bm", "dump", "-n", bundle, op="bm_dump")
        # bm 的通用空结果错误同时覆盖缺包、权限及服务失败，不能凭这条文案证明 APP 不存在。
        # 保留查询错误；独立缺包证据与官方返回来源见 tests/test_result_app_query_ambiguity.py。
        self.version_query_error = None if r.ok else {"error_class": r.error_class, "error": r.error, "raw": r.raw}
        if not r.ok:
            return None
        version, reason = _parse_bundle_version(r.raw, bundle)
        if reason:
            self.version_query_error = {"error_class": reason,
                                        "error": "bm dump 无法确认目标应用的版本和包身份",
                                        "raw": r.raw}
        return version

    def preflight(self, bundle: str) -> dict:
        checks = []
        if not self.serial:
            error = self.target_discovery_error
            checks.append({"check": "device_online", "ok": False,
                           "error_class": error["error_class"] if error else "device_offline",
                           "detail": (error.get("error") or "hdc list targets 执行失败，设备列表未知") if error else "hdc list targets 没有设备",
                           **({"execution_error": error} if error else {})})
            return {"ok": False, "checks": checks, "device": {"serial": None}}
        power = self._shell("hidumper", "-s", "3301", "-a", "-a", op="power_state")
        online_ok = power.error_class not in _PREFLIGHT_OFFLINE_CLASSES
        checks.append({"check": "device_online", "ok": online_ok,
                       "error_class": None if online_ok else power.error_class,
                       "detail": (power.error or "")[:120]})
        state = parse_kv(power.raw, "Current State")
        power_err = {"error_class": power.error_class, "error": power.error, "raw": power.raw} if not power.ok else None
        if power.error_class in _OFFLINE_CLASSES:
            # 设备离线或缺少 hdc 工具时立即短路，保留根因 error_class，不将未执行项误报为熄屏/锁屏/缺应用。
            checks.append({"check": "screen_awake", "ok": False, "value": None,
                           "error_class": power.error_class, "execution_error": dict(power_err)})
            checks.append({"check": "screen_unlocked", "ok": False, "value": None,
                           "error_class": power.error_class, "execution_error": dict(power_err)})
            checks.append({"check": "app_installed", "ok": False, "value": None,
                           "error_class": power.error_class, "execution_error": dict(power_err)})
            disp_err = {**power_err, "query": "display_dump"}
            checks.append({"check": "display_info", "ok": False,
                           "error_class": power.error_class, "execution_error": disp_err})
            info = {"serial": self.serial, "kind": self.kind,
                    **{key: None for key, _ in _INFO_PROPS},
                    "query_errors": {prop: {**power_err, "query": prop} for _, prop in _INFO_PROPS}}
            display = {"source": "hidumper DisplayManagerService", "error_class": power.error_class,
                       "error": power.error, "raw": power.raw, "density": None, "execution_error": disp_err}
            return {"ok": False, "checks": checks, "device": info, "app_version": None, "display": display}
        checks.append({"check": "screen_awake", "ok": power.ok and state == "AWAKE", "value": state,
                       "error_class": None if state == "AWAKE" else "screen_off",
                       **({"execution_error": dict(power_err)} if power_err else {})})
        lock = self._shell("hidumper", "-s", "ScreenlockService", "-a", "-all", op="lock_state")
        locked = parse_kv(lock.raw, "screenLocked")
        checks.append({"check": "screen_unlocked", "ok": lock.ok and locked == "false", "value": locked,
                       "error_class": None if locked == "false" else "screen_locked",
                       **({"execution_error": {"error_class": lock.error_class, "error": lock.error, "raw": lock.raw}}
                          if not lock.ok else {})})
        ver = self.app_version(bundle)
        checks.append({"check": "app_installed", "ok": ver is not None, "value": ver,
                       "error_class": (self.version_query_error["error_class"]
                                       if self.version_query_error and self.version_query_error.get("error_class", "").startswith("app_version_")
                                       else None if ver else "app_missing"),
                       **({"execution_error": self.version_query_error} if self.version_query_error else {})})
        info, display = self.info(), self.display_info()
        display_error = display.get("execution_error")
        checks.append({"check": "display_info", "ok": not display_error,
                       "error_class": display_error.get("error_class") if display_error else None,
                       **({"execution_error": display_error} if display_error else {})})
        return {"ok": all(c["ok"] for c in checks), "checks": checks, "device": info, "app_version": ver,
                "display": display}

    def foreground(self) -> Optional[str]:
        """查询失败时返回 None 并在 last_query_error 记录原因，避免把"查不到"当成"不在 APP 内"。"""
        r = self._shell("aa", "dump", "-l", op="aa_dump")
        self.last_query_error = None if r.ok else (r.error_class or "command_failed")
        self.last_query_error_detail = None if r.ok else {"error": r.error, "raw": r.raw}
        if not r.ok:
            return None
        foreground = parse_foreground(r.raw)
        if foreground is not None:
            return foreground
        windows = self.shown_windows()
        error = getattr(self, "window_query_error", None)
        if windows is None and error:
            self.last_query_error = error["error_class"]
            self.last_query_error_detail = error
        return foreground_from_evidence(r.raw, windows)

    def process_alive(self, bundle: str) -> Optional[bool]:
        if not _valid_part(bundle):
            self.process_query_error = {"error_class": "invalid_step",
                                        "error": f"非法 bundle 标识：{bundle!r}", "raw": ""}
            return None
        r = self._shell("pidof", bundle, op="pidof")
        # pidof 未命中可以非零退出且无输出；显式错误输出不能冒充 PID 或进程已退出。
        queried = r.sent and (r.error_class is None or (r.error_class == "command_failed" and not r.raw.strip()))
        self.process_query_error = (None if queried else
                                    {"error_class": r.error_class, "error": r.error, "raw": r.raw})
        return bool(r.raw.strip()) if queried else None

    def foreground_and_alive(self, bundle: str) -> tuple[Optional[str], Optional[bool]]:
        """合并观测首步的 aa dump -l 与 pidof <bundle> 为单次 shell 调用；被测试桩替换时回退原双调路径。"""
        if not _valid_part(bundle):
            err = f"非法 bundle 标识：{bundle!r}"
            self.last_query_error = "invalid_step"
            self.last_query_error_detail = {"error": err, "raw": ""}
            self.process_query_error = {"error_class": "invalid_step", "error": err, "raw": ""}
            return None, None
        if not (_uses_native_shell(self)
                and type(self).foreground is HdcDevice.foreground and "foreground" not in self.__dict__
                and type(self).process_alive is HdcDevice.process_alive and "process_alive" not in self.__dict__):
            return self.foreground(), self.process_alive(bundle)
        sep = f"__VPD_FA_{uuid.uuid4().hex[:10]}__"
        script = (f"echo {sep}:BEGIN:AA; aa dump -l 2>&1; _rc=$?; echo ''; echo {sep}:END:AA:$_rc; "
                  f"echo {sep}:BEGIN:PID; pidof {bundle} 2>&1; _rc=$?; echo ''; echo {sep}:END:PID:$_rc; true")
        r = self._run(["shell", script], "foreground_and_alive", raw_payload_marker=f"{sep}:BEGIN:")
        if not r.ok:
            err = r.error_class or "command_failed"
            self.last_query_error = err
            self.last_query_error_detail = {"error": r.error, "raw": r.raw}
            self.process_query_error = {"error_class": r.error_class, "error": r.error, "raw": r.raw}
            return None, None
        parsed = _parse_batch_sections(r.raw, sep, ("AA", "PID"))
        if parsed is None:
            err = classify_output(r.raw) or "command_failed"
            msg = r.raw.strip()[:300]
            self.last_query_error = err
            self.last_query_error_detail = {"error": msg, "raw": r.raw}
            self.process_query_error = {"error_class": err, "error": msg, "raw": r.raw}
            return None, None
        aa_raw, aa_rc = parsed["AA"]
        pid_raw, pid_rc = parsed["PID"]
        aa_err = classify_output(aa_raw) or ("command_failed" if aa_rc != 0 else None)
        self.last_query_error = aa_err
        self.last_query_error_detail = ({"error": aa_raw.strip()[:300], "raw": aa_raw} if aa_err else None)
        if aa_err:
            fg = None
        else:
            fg = parse_foreground(aa_raw)
            if fg is None:
                windows = self.shown_windows()
                error = getattr(self, "window_query_error", None)
                if windows is None and error:
                    self.last_query_error = error["error_class"]
                    self.last_query_error_detail = error
                fg = foreground_from_evidence(aa_raw, windows)
        pid_err = classify_output(pid_raw) or ("command_failed" if pid_rc != 0 else None)
        # pidof 未命中时退出码为 1 且无输出；其他非零退出码（如 127 命令不存在）或非空 stderr 不能当作进程已退出。
        queried = pid_err is None or (pid_err == "command_failed" and pid_rc == 1 and not pid_raw.strip())
        self.process_query_error = (None if queried else
                                    {"error_class": pid_err, "error": pid_raw.strip()[:300] or f"pidof exited {pid_rc}",
                                     "raw": pid_raw})
        return fg, (bool(pid_raw.strip()) if queried else None)

    def _pull(self, remote: str, local: Path, op: str) -> DeviceResult:
        r = self._run(["file", "recv", remote, str(local)], op)
        self._shell("rm", "-f", remote, op="cleanup")
        if r.ok and not local.exists():
            r.ok, r.error_class, r.error = False, "transfer_failed", "file recv 未生成本地文件"
        return r

    def dump_tree(self, bundle: str, local_path) -> DeviceResult:
        """拉取布局树并解析。原生 HDC 路径在单次 shell 内完成 dump+cat+rm 减少往返，解析结果只放
        DeviceResult.data["tree"]，不写 local_path：最终路径由调用方按原文落盘。"""
        if not _valid_part(bundle):
            return DeviceResult("dump_tree", False, False, "invalid_step", f"非法 bundle 标识：{bundle!r}")
        remote = f"/data/local/tmp/vpd_{uuid.uuid4().hex[:8]}.json"
        if _uses_native_shell(self):
            marker = f"__VPD_TREE_{uuid.uuid4().hex[:10]}__"
            script = (f"uitest dumpLayout -b {bundle} -p {remote} 2>&1"
                      f" && echo {marker} && cat {remote} 2>&1; _rc=$?; rm -f {remote}; exit $_rc")
            r = self._run(["shell", script], "dump_tree", timeout=30, raw_payload_marker=marker)
            if not r.ok:
                return r
            if marker not in r.raw:
                r.ok, r.error_class, r.error = False, "command_failed", r.raw.strip()[:300] or "dumpLayout 未返回树内容"
                return r
            payload = r.raw.split(marker, 1)[1].lstrip("\r\n")
            try:
                r.data["tree"] = json.loads(payload)
            except (ValueError, OSError) as e:
                r.ok, r.error_class, r.error = False, "tree_parse_error", str(e)
            return r
        r = self._shell("uitest", "dumpLayout", "-b", bundle, "-p", remote, op="dump_tree", timeout=30)
        if not r.ok:
            return r
        tmp_dir = Path(tempfile.mkdtemp(prefix="vpd_tree_"))
        try:
            p = self._pull(remote, tmp_dir / "tree.json", "dump_tree_pull")
            if not p.ok:
                return p
            try:
                r.data["tree"] = json.loads((tmp_dir / "tree.json").read_text(encoding="utf-8"))
            except (ValueError, OSError) as e:
                r.ok, r.error_class, r.error = False, "tree_parse_error", str(e)
            return r
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def dump_screen(self, local_path) -> DeviceResult:
        """非 bundle 作用域的整屏布局树（同锁屏键盘的 lock_dump 采集方式）。
        只用于系统弹层诊断：前台报为被测 APP 但按 bundle 取的树只有空根时，
        用它确认盖在屏幕上的到底是什么窗口。树文件落在观测目录里作证据，
        与 bundle 树一样保留采集原文，由调用方写盘。"""
        remote = f"/data/local/tmp/vpd_{uuid.uuid4().hex[:8]}.json"
        local = Path(local_path)
        r = self._shell("uitest", "dumpLayout", "-p", remote, op="screen_dump", timeout=30)
        if not r.ok:
            return r
        p = self._pull(remote, local, "screen_dump_pull")
        if not p.ok:
            return p
        try:
            p.data["tree"] = json.loads(local.read_text(encoding="utf-8"))
        except (ValueError, OSError) as e:
            p.ok, p.error_class, p.error = False, "tree_parse_error", str(e)
        return p

    def screenshot(self, local_path) -> DeviceResult:
        remote = f"/data/local/tmp/vpd_{uuid.uuid4().hex[:8]}.png"
        r = self._shell("uitest", "screenCap", "-p", remote, op="screenshot", timeout=30)
        if r.ok and "saved" not in r.raw.lower():
            # 2026-09-29 真机：投屏帧流（uitest Captures）运行期间 screenCap 输出
            # "ScreenCap failed: Failed to get display pixelMap"，不含上面的成功标记
            r.ok, r.error_class, r.error = False, "command_failed", r.raw.strip()[:300]
        if r.ok:
            return self._pull(remote, Path(local_path), "screenshot_pull")
        if r.error_class in ("screen_locked", "device_offline", "transport_unavailable", "tool_missing"):
            return r  # 设备侧前提不满足，换一种截图方式也一样失败，保留原始错误类别
        # 回退 snapshot_display（同为整屏截图，帧流运行期间真机实测可用），并记下回退原因
        s = self.snapshot(local_path, fmt="png")
        s.data["fallback_from"] = {"op": "uitest screenCap", "error": r.error}
        return s

    def snapshot(self, local_path, fmt: str = "jpeg") -> DeviceResult:
        """snapshot_display 整屏截图（jpeg 约 70KB，png 约 1.7MB，1320×2848 真机实测）。
        控制台投屏的 snapshot_display 回退帧源用；执行器判定仍走 screenshot（uitest screenCap）。"""
        remote = f"/data/local/tmp/vpd_{uuid.uuid4().hex[:8]}.{fmt}"
        r = self._shell("snapshot_display", "-f", remote, "-t", fmt, op="snapshot", timeout=30)
        if r.ok and "success" not in r.raw.lower():
            r.ok, r.error_class, r.error = False, "command_failed", r.raw.strip()[:300]
        return self._pull(remote, Path(local_path), "snapshot_pull") if r.ok else r

    # ---- 动作 ----
    def tap(self, x: int, y: int) -> DeviceResult:
        return self._shell("uitest", "uiInput", "click", int(x), int(y), op="tap")

    def swipe(self, x1: int, y1: int, x2: int, y2: int, speed: int = 2000) -> DeviceResult:
        if type(speed) is not int or not 200 <= speed <= 40000:
            return DeviceResult("swipe", False, False, "invalid_step", "swipe速度须为200..40000整数px/s")
        if (int(x1), int(y1)) == (int(x2), int(y2)):
            return DeviceResult("swipe", False, False, "invalid_step", "swipe起止点相同，未下发")
        return self._shell("uitest", "uiInput", "swipe", int(x1), int(y1), int(x2), int(y2), int(speed), op="swipe")

    def input_text(self, x: int, y: int, text: str) -> DeviceResult:
        if re.search(r"\s", text):
            return DeviceResult("input_text", False, False, "unsupported", "v0.1 的 uiInput inputText 不支持含空白的文本")
        if not re.fullmatch(r"[A-Za-z0-9_.@+\-一-鿿]*", text):
            # hdc shell 的参数会经过设备端 shell：含 $ ; & | ' " 等字符的文本（例如密码）用单引号包起来，
            # 避免被当成 shell 语法。设备端 shell 的转义行为未在真机上逐字符验证
            text = "'" + text.replace("'", "'\\''") + "'"
        return self._shell("uitest", "uiInput", "inputText", int(x), int(y), text, op="input_text")

    def long_press(self, x: int, y: int) -> DeviceResult:
        """控制台人工长按（uiInput longClick）；Agent 的动作不走这里。"""
        return self._shell("uitest", "uiInput", "longClick", int(x), int(y), op="long_press")

    def type_focused(self, text: str) -> DeviceResult:
        """向当前已聚焦的输入框输入（uiInput text），不先点击坐标。控制台人工输入用。
        转义规则与 input_text 一致：含空白不支持；含 shell 元字符时单引号包裹。"""
        if re.search(r"\s", text):
            return DeviceResult("type_focused", False, False, "unsupported", "v0.1 的 uiInput 文本输入不支持含空白的文本")
        if not re.fullmatch(r"[A-Za-z0-9_.@+\-一-鿿]*", text):
            text = "'" + text.replace("'", "'\\''") + "'"
        return self._shell("uitest", "uiInput", "text", text, op="type_focused")

    def key(self, name: str) -> DeviceResult:
        if name not in KEYS:
            return DeviceResult("key", False, False, "unsupported", f"不支持的按键 {name}")
        return self._shell("uitest", "uiInput", "keyEvent", KEYS[name], op=f"key_{name}")

    def screen_locked(self, tries: int = 3) -> Optional[bool]:
        """三态：锁屏/熄屏 → True；亮屏且已解锁 → False；查询失败或输出认不出 → None。
        锁屏时 aa dump 里没有 FOREGROUND mission，不能据此当成桌面。
        查询是只读的：hidumper 偶发空输出（2026-10-01 真机运行中出现，单独连查 20 次复现不了），
        间隔 0.5s 重查，连续 tries 次都认不出才返回 None；设备离线/缺少 hdc 时立即停止重试。"""
        error = None
        self.screen_query_error = None
        for i in range(max(1, tries)):
            v = self._screen_locked_once()
            if v is not None:
                self.screen_query_error = None
                return v
            error = self.screen_query_error or error
            if (error or {}).get("error_class") in _OFFLINE_CLASSES:
                break
            if i + 1 < tries:
                time.sleep(0.5)
        self.screen_query_error = error
        return None

    def _screen_locked_once(self) -> Optional[bool]:
        if _uses_native_shell(self):
            sep = f"__VPD_LK_{uuid.uuid4().hex[:10]}__"
            script = (f"echo {sep}:BEGIN:POWER; hidumper -s 3301 -a -a 2>&1; _rc=$?; echo ''; echo {sep}:END:POWER:$_rc; "
                      f"echo {sep}:BEGIN:LOCK; hidumper -s ScreenlockService -a -all 2>&1; _rc=$?; echo ''; echo {sep}:END:LOCK:$_rc; true")
            r = self._run(["shell", script], "screen_locked_batch", raw_payload_marker=f"{sep}:BEGIN:")
            if not r.ok:
                self.screen_query_error = {"error_class": r.error_class, "error": r.error, "raw": r.raw}
                return None
            parsed = _parse_batch_sections(r.raw, sep, ("POWER", "LOCK"))
            if parsed is None:
                err = classify_output(r.raw) or "command_failed"
                self.screen_query_error = {"error_class": err, "error": r.raw.strip()[:300], "raw": r.raw}
                return None
            power_raw, power_rc = parsed["POWER"]
            power_err = classify_output(power_raw) or ("command_failed" if power_rc != 0 else None)
            if power_err:
                self.screen_query_error = {"error_class": power_err, "error": power_raw.strip()[:300], "raw": power_raw}
                return None
            state = parse_kv(power_raw, "Current State")
            if state is None:
                self.screen_query_error = None
                return None
            if state != "AWAKE":
                self.screen_query_error = None
                return True
            lock_raw, lock_rc = parsed["LOCK"]
            lock_err = classify_output(lock_raw) or ("command_failed" if lock_rc != 0 else None)
            if lock_err:
                self.screen_query_error = {"error_class": lock_err, "error": lock_raw.strip()[:300], "raw": lock_raw}
                return None
            self.screen_query_error = None
            return {"true": True, "false": False}.get(parse_kv(lock_raw, "screenLocked"))
        power = self._shell("hidumper", "-s", "3301", "-a", "-a", op="power_state")
        self.screen_query_error = None if power.ok else {"error_class": power.error_class, "error": power.error, "raw": power.raw}
        state = parse_kv(power.raw, "Current State") if power.ok else None
        if state is None:
            return None
        if state != "AWAKE":
            return True
        lock = self._shell("hidumper", "-s", "ScreenlockService", "-a", "-all", op="lock_state")
        self.screen_query_error = None if lock.ok else {"error_class": lock.error_class, "error": lock.error, "raw": lock.raw}
        return {"true": True, "false": False}.get(parse_kv(lock.raw, "screenLocked") if lock.ok else None)

    def screen_and_foreground(self) -> tuple[Optional[bool], Optional[str]]:
        """合并锁屏状态与前台应用查询为单次 shell 调用；被测试桩替换时回退原双调路径。"""
        if not (_uses_native_shell(self)
                and type(self).screen_locked is HdcDevice.screen_locked and "screen_locked" not in self.__dict__
                and type(self).foreground is HdcDevice.foreground and "foreground" not in self.__dict__):
            return self.screen_locked(), self.foreground()
        sep = f"__VPD_SF_{uuid.uuid4().hex[:10]}__"
        script = (f"echo {sep}:BEGIN:POWER; hidumper -s 3301 -a -a 2>&1; _rc=$?; echo ''; echo {sep}:END:POWER:$_rc; "
                  f"echo {sep}:BEGIN:LOCK; hidumper -s ScreenlockService -a -all 2>&1; _rc=$?; echo ''; echo {sep}:END:LOCK:$_rc; "
                  f"echo {sep}:BEGIN:AA; aa dump -l 2>&1; _rc=$?; echo ''; echo {sep}:END:AA:$_rc; true")
        r = self._run(["shell", script], "screen_and_foreground", raw_payload_marker=f"{sep}:BEGIN:")
        if not r.ok:
            err = r.error_class or "command_failed"
            self.screen_query_error = {"error_class": err, "error": r.error, "raw": r.raw}
            self.last_query_error = err
            self.last_query_error_detail = {"error": r.error, "raw": r.raw}
            return None, None
        parsed = _parse_batch_sections(r.raw, sep, ("POWER", "LOCK", "AA"))
        if parsed is None:
            err = classify_output(r.raw) or "command_failed"
            msg = r.raw.strip()[:300]
            self.screen_query_error = {"error_class": err, "error": msg, "raw": r.raw}
            self.last_query_error = err
            self.last_query_error_detail = {"error": msg, "raw": r.raw}
            return None, None
        power_raw, power_rc = parsed["POWER"]
        power_err = classify_output(power_raw) or ("command_failed" if power_rc != 0 else None)
        locked: Optional[bool]
        if power_err:
            self.screen_query_error = {"error_class": power_err, "error": power_raw.strip()[:300], "raw": power_raw}
            locked = None
        else:
            state = parse_kv(power_raw, "Current State")
            if state is None:
                self.screen_query_error = None
                locked = None
            elif state != "AWAKE":
                self.screen_query_error = None
                locked = True
            else:
                lock_raw, lock_rc = parsed["LOCK"]
                lock_err = classify_output(lock_raw) or ("command_failed" if lock_rc != 0 else None)
                if lock_err:
                    self.screen_query_error = {"error_class": lock_err, "error": lock_raw.strip()[:300], "raw": lock_raw}
                    locked = None
                else:
                    self.screen_query_error = None
                    locked = {"true": True, "false": False}.get(parse_kv(lock_raw, "screenLocked"))
        if locked is None and (self.screen_query_error or {}).get("error_class") not in _OFFLINE_CLASSES:
            locked = self.screen_locked(tries=2)
            # 锁屏查询重试期间前台可能已切换，重查一次前台并保留其错误状态。
            return locked, self.foreground()
        aa_raw, aa_rc = parsed["AA"]
        aa_err = classify_output(aa_raw) or ("command_failed" if aa_rc != 0 else None)
        self.last_query_error = aa_err
        self.last_query_error_detail = ({"error": aa_raw.strip()[:300], "raw": aa_raw} if aa_err else None)
        if aa_err:
            fg = None
        else:
            fg = parse_foreground(aa_raw)
            if fg is None:
                windows = self.shown_windows()
                error = getattr(self, "window_query_error", None)
                if windows is None and error:
                    self.last_query_error = error["error_class"]
                    self.last_query_error_detail = error
                fg = foreground_from_evidence(aa_raw, windows)
        return locked, fg

    def wake(self) -> DeviceResult:
        return self._shell("power-shell", "wakeup", op="wakeup")

    def screen_off_override(self) -> Optional[int]:
        """当前的熄屏时间覆盖值（ms）。锁屏状态下系统自己会设 10000ms（2026-09-29 真机观测），没有覆盖时为 None。
        控制台 --keep-awake 用：进入时记录原值，退出时恢复。"""
        r = self._shell("hidumper", "-s", "3301", "-a", "-a", op="power_state")
        m = re.search(r"OverrideTimeout=(\d+)ms", r.raw) if r.ok else None
        return int(m.group(1)) if m else None

    def set_screen_off(self, ms: Optional[int]) -> DeviceResult:
        """覆盖熄屏时间；ms 为 None 时撤销覆盖（power-shell timeout -o / -r）。不解锁。"""
        if ms is None:
            return self._shell("power-shell", "timeout", "-r", op="screen_off_restore")
        return self._shell("power-shell", "timeout", "-o", int(ms), op="screen_off_override")

    def lock_pin_pad(self):
        remote = f"/data/local/tmp/vpd_{uuid.uuid4().hex[:8]}.json"
        self.pin_pad_query_error = None
        self.pin_pad_source = None
        if _uses_native_shell(self):
            marker = f"__VPD_LOCK_{uuid.uuid4().hex[:10]}__"
            script = (f"uitest dumpLayout -p {remote} 2>&1"
                      f" && echo {marker} && cat {remote} 2>&1; _rc=$?; rm -f {remote}; exit $_rc")
            r = self._run(["shell", script], "lock_dump", timeout=30, raw_payload_marker=marker)
            raw_json = r.raw.split(marker, 1)[1].lstrip("\r\n") if (r.ok and marker in r.raw) else ""
            if r.ok and marker not in r.raw:
                r.ok, r.error_class, r.error = False, "command_failed", r.raw.strip()[:300] or "lock dump 未返回树内容"
        else:
            r = self._shell("uitest", "dumpLayout", "-p", remote, op="lock_dump", timeout=30)
            if r.ok:
                r = self._shell("cat", remote, op="lock_dump_read")
            self._shell("rm", "-f", remote, op="cleanup")
            raw_json = r.raw
        if not r.ok:
            self.pin_pad_query_error = {"op": r.op, "error_class": r.error_class or "command_failed",
                                        "error": r.error, "raw": r.raw}
            return None
        try:
            tree = json.loads(raw_json)
        except ValueError as error:
            self.pin_pad_query_error = {"op": r.op, "error_class": "tree_parse_error",
                                        "error": str(error), "raw": raw_json}
            return None
        pad = find_pin_pad(tree)
        if pad is not None:
            self.pin_pad_source = "labels"
        elif self.pin_pad_layout == BLANK_PIN_LAYOUT:
            pad = find_blank_pin_pad(tree)
            if pad is not None:
                self.pin_pad_source = "configured_geometry"
        return pad

    def shown_windows(self) -> Optional[list]:
        """当前显示的窗口名；查询失败或格式认不出 → None。只取窗口名与层级，不取窗口内容。"""
        r = self._shell("hidumper", "-s", "WindowManagerService", "-a", "-a", op="window_list")
        self.window_query_error = (None if r.ok else {"op": r.op, "error_class": r.error_class or "command_failed",
                                                     "error": r.error, "raw": r.raw})
        return parse_windows(r.raw) if r.ok else None

    def launch(self, bundle: str, ability: str) -> DeviceResult:
        if not _valid_part(bundle):
            return DeviceResult("launch", False, False, "invalid_step", f"非法 bundle 标识：{bundle!r}")
        if isinstance(ability, str) and ":" in ability:
            module, ability_name = ability.split(":", 1)
            valid = _valid_part(module) and _valid_part(ability_name)
            args = ("aa", "start", "-b", bundle, "-m", module, "-a", ability_name)
        else:
            valid = isinstance(ability, str) and _valid_part(ability)
            args = ("aa", "start", "-a", ability, "-b", bundle)
        if not valid:
            return DeviceResult("launch", False, False, "invalid_step",
                                f"非法 ability 格式：{ability}（期望 <ability> 或 <module>:<ability>）")
        r = self._shell(*args, op="launch")
        if r.ok and "success" not in r.raw.lower():
            r.ok, r.error_class, r.error = False, "command_failed", r.raw.strip()[:300]
        return r

    def stop(self, bundle: str) -> DeviceResult:
        if not _valid_part(bundle):
            return DeviceResult("stop", False, False, "invalid_step", f"非法 bundle 标识：{bundle!r}")
        return self._shell("aa", "force-stop", bundle, op="stop")

    def env_facts(self) -> dict:
        return {}
