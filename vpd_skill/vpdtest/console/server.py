"""控制台 HTTP 服务（标准库 ThreadingHTTPServer）。

安全边界：只允许绑定回环地址；每次启动生成随机 token（只出现在启动时打印的 URL 里，不写入日志与事件）；
校验 Host 头（防 DNS rebinding）；POST 还要求 X-VPD-Token 请求头、JSON 类型与同源 Origin（防跨站请求）。
没有用户体系：拿到 URL 的本机用户都能看屏幕、操作手机，URL 不要外传。
"""
from __future__ import annotations

import hmac
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse

from .. import human_handoff
from ..keep_awake import ensure_keep_awake, restore_keep_awake, validate_keep_awake_min
from . import progress
from .control import Control
from .frames import FrameHub, SnapshotSource, build_frame_source

PAGE = Path(__file__).with_name("page.html")
MAX_BODY = 4096
BOUNDARY = "vpdframe"
INPUT_MAX_FRAME_AGE = 2.0  # 坐标操作要求画面不超过此秒数：帧流 ~12fps、snapshot ~1.6fps，正常都远小于此
GEOMETRY_SETTLE_S = 3.0    # 画面尺寸变了、显示参数没变：持续这么久才认定是帧源自己改了缩放比，而不是显示参数滞后
_HANDOFF_ACTION_RE = re.compile(r"^/api/handoffs/([^/]+)/(claim|resolve)$")


ALLOWED_HOSTS = ("127.0.0.1", "localhost")
SANDBOX_REPORT_CSP = (
    "sandbox allow-scripts; default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class _Server(ThreadingHTTPServer):
    # Windows 上 SO_REUSEADDR 允许两个进程绑同一端口（请求会随机落到任一进程）：关掉，端口被占用时直接报错
    allow_reuse_address = False


def is_loopback(host: str) -> bool:
    """只接受 127.0.0.1 与 localhost：与 Host 头校验的白名单一致（127.0.0.2 等虽是回环，但请求会被 421 拒绝）。"""
    return host in ALLOWED_HOSTS


class Console:
    """设备侧状态：帧源、手动操作、熄屏覆盖。device 为 None 时只提供进度面板。

    生命周期：构造不产生副作用；start() 获取资源（帧源线程、熄屏覆盖）；close() 是唯一的释放点，
    幂等，且与帧流回退互斥——关闭之后不会再起新的帧源。serve() 负责保证 start 之后一定 close。"""

    def __init__(self, device, store, runs_dir: Path, source: str = "auto", allow_input: bool = True,
                 max_fps: float = 12.0, keep_awake_min: Optional[float] = None):
        requested_min = 0.0 if keep_awake_min is None else validate_keep_awake_min(keep_awake_min)
        self.device, self.store, self.runs_dir = device, store, Path(runs_dir)
        self.hub = FrameHub()
        self.max_fps = max_fps
        self.source_pref = source
        self.allow_input = allow_input and device is not None
        self.display = None
        self.src = None
        self.fast = None
        self.fallback_reason = None
        self.control = None
        self._lock = threading.Lock()   # 串行化手动操作
        self._life = threading.Lock()   # 串行化 start / 回退 / close
        self._started = self._closed = False
        self._geom = None          # 上次通过校验的 {frame, source, size, scale}
        self._geom_pending = None  # (frame, source, 首次发现时刻)：缩放比突变、等待显示参数跟上
        self.keep_awake = {
            "status": "disabled",
            "source": "console",
            "requested_min": requested_min,
            "target_ms": None,
            "previous_override_ms": None,
            "applied": False,
        }

    def start(self) -> "Console":
        with self._life:
            if self._started or self._closed:
                return self
            self._started = True
            if self.device is None:
                self.hub.set_status("no_device")
                return self
            self.display = self.device.display_info()
            size = (self.display.get("width_px"), self.display.get("height_px"))
            self.control = Control(self.device, self.store, size=size if all(size) else None)
            self._start_source(self.source_pref)
            if self.keep_awake["requested_min"] > 0:
                self.keep_awake = ensure_keep_awake(
                    self.device,
                    self.store,
                    min_minutes=self.keep_awake["requested_min"],
                    source="console",
                    require_unlocked=True,
                )
        return self

    def _start_source(self, source: str) -> None:
        self.src, fast, self.fallback_reason = build_frame_source(
            self.device, self.hub, self.store.dir / "tmp", source=source, on_give_up=self._fallback
        )
        self.fast = self.control.fast = fast
        self.src.start()
        extra = {} if fast is not None else {"reason": self.fallback_reason}
        self.store.event("console_source", source=self.src.name, **extra)

    def _fallback(self, reason: str) -> None:
        """由帧流线程调用：连续失败，或出过帧后持续静止（静止画面不出帧、无法支撑交互）。
        已关闭（或正在关闭）时什么都不做。"""
        with self._life:
            if self._closed:
                return
            self.fallback_reason = f"帧流已停用，改用 snapshot_display 轮询：{reason}"
            self.fast = self.control.fast = None
            self.src = SnapshotSource(self.device, self.hub, self.store.dir / "tmp")
            self.src.start()
        self.store.event("console_source", source=self.src.name, reason=self.fallback_reason)

    def status(self) -> dict:
        d = self.display or {}
        return {"device": getattr(self.device, "spec", None), "frames": self.hub.stats(),
                "fallback_reason": self.fallback_reason, "input": self.allow_input,
                "display": {k: d.get(k) for k in ("width_px", "height_px", "density", "device_form", "fold_status")},
                "keep_awake": self.keep_awake, "console_run": self.store.run_id,
                "runs_dir": str(self.runs_dir)}

    @staticmethod
    def _aspect_mismatch(frame_size, size) -> bool:
        """画面与换算用尺寸的宽高比差 5% 以上（旋转、折叠/展开后）。帧流是半分辨率，所以比较比例而不是像素。"""
        if not frame_size or not size or not all(frame_size) or not all(size):
            return False
        a, b = frame_size[0] / frame_size[1], size[0] / size[1]
        return abs(a - b) / b > 0.05

    def _check_geometry(self) -> Optional[str]:
        """坐标类操作前确认换算尺寸与当前画面一致：画面尺寸或帧源变化（旋转、折叠、切分辨率、帧流回退）、
        或尺寸未知时重读显示参数，对不上就拒绝，不按旧尺寸猜。
        帧流是半分辨率，所以比较宽高比；同一帧源下画面与设备像素的缩放比也应不变：画面变了、
        显示参数没变、缩放比却变了，多半是显示参数还没跟上分辨率切换，先拒绝，持续 GEOMETRY_SETTLE_S 才放行。"""
        frame, src, size = self.hub.size, self.hub.frame_source, self.control.size
        g = self._geom
        if size and g and (g["frame"], g["source"], g["size"]) == (frame, src, size):
            return None
        d = self.device.display_info() or {}
        new = (d.get("width_px"), d.get("height_px"))
        if all(new):  # 读取失败时保留上次的显示参数
            self.display, self.control.size = d, tuple(new)
        size = self.control.size
        if not size:
            return "未取得设备屏幕尺寸（显示参数读取失败），已拒绝，稍后重试"
        if not frame or not all(frame):
            return None  # 画面尺寸未知（帧头解析不到）：只能信显示参数，也不缓存，下次继续重读
        if self._aspect_mismatch(frame, size):
            return f"画面 {frame[0]}×{frame[1]} 与设备尺寸 {size} 的方向/比例不一致（旋转或折叠中），已拒绝，稍后重试"
        scale = frame[0] / size[0]
        if g and g["source"] == src and g["size"] == size and abs(scale - g["scale"]) / g["scale"] > 0.05:
            now, pend = time.monotonic(), self._geom_pending
            if not pend or pend[:2] != (frame, src):
                self._geom_pending = pend = (frame, src, now)
            if now - pend[2] < GEOMETRY_SETTLE_S:
                return (f"画面变为 {frame[0]}×{frame[1]}，设备尺寸仍为 {size[0]}×{size[1]}"
                        "（切换分辨率后显示参数尚未更新），已拒绝，稍后重试")
        self._geom_pending = None
        if g is None or (g["frame"], g["size"]) != (frame, size):
            self.store.event("console_display_refresh", size=list(size), frame=list(frame), source=src)
        self._geom = {"frame": frame, "source": src, "size": size, "scale": scale}
        return None

    def _check_frame_fresh(self) -> Optional[str]:
        """坐标/文本操作前确认画面是最近的实时帧：帧流 stalled/error（熄屏、断流）时旧帧还在，
        但设备 UI 或聚焦目标可能已经变化，照旧帧下发会点到看不见的界面、把文本输进别的控件，
        车控与凭据输入尤其危险。"""
        st = self.hub.stats()
        if st["status"] != "live":
            return f"画面未在实时更新（{st['status']}），已拒绝操作，等画面恢复后重试"
        age = st["frame_age_s"]
        if age is None or age > INPUT_MAX_FRAME_AGE:
            return f"画面已有 {age}s 未更新（超过 {INPUT_MAX_FRAME_AGE:.0f}s），已拒绝操作，等画面恢复后重试"
        return None

    def input(self, cmd: dict) -> dict:
        op = cmd.get("op")
        with self._lock:  # 串行执行，避免两次操作交错
            # text 不走坐标，但聚焦目标同样会因画面停摆而失真——凭据输错控件比误点更敏感，
            # 所以 text 和坐标类都要先确认画面是实时帧；只有坐标类另需几何换算校验。
            if op in ("tap", "long_press", "swipe", "text"):
                why = self._check_frame_fresh()
                if why:
                    rec = {"op": op, "ok": False, "error_class": "frame_stale", "error": why}
                    self.store.event("console_input", **rec)
                    return rec
            if op in ("tap", "long_press", "swipe"):
                why = self._check_geometry()
                if why:
                    rec = {"op": op, "ok": False, "error_class": "display_mismatch", "error": why}
                    self.store.event("console_input", **rec)
                    return rec
            return self.control.handle(cmd)

    def close(self) -> None:
        with self._life:  # 置位之后 _fallback 不会再起新帧源
            if self._closed:
                return
            self._closed = True
            src = self.src
        # 停帧源不能持锁：帧流线程可能正卡在 _fallback 等这把锁，持锁 join 会死锁
        stopped = set()
        while src is not None and id(src) not in stopped:
            src.stop()
            stopped.add(id(src))
            with self._life:
                src = self.src  # 关闭前一刻刚回退出的新帧源也要停掉
        if self.keep_awake.get("applied"):
            restore_keep_awake(self.device, self.store, self.keep_awake, source="console")


def make_handler(console: Console, token: str, port_ref: dict):
    page_tpl = PAGE.read_text(encoding="utf-8")

    class Handler(BaseHTTPRequestHandler):
        server_version = "vpdtest-console"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # 默认日志会带出含 token 的查询串
            return

        # ---- 校验 ----
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").strip()
            return host in {f"{h}:{port_ref['port']}" for h in ALLOWED_HOSTS}

        def _token_ok(self, allow_query: bool) -> bool:
            got = self.headers.get("X-VPD-Token") or ""
            if not got and allow_query:
                got = (parse_qs(urlparse(self.path).query).get("token") or [""])[0]
            return bool(got) and hmac.compare_digest(got.encode(), token.encode())

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if origin is None:
                return True  # 非浏览器客户端（curl 等）不带 Origin；token 请求头仍是必需的
            return origin in {f"http://{h}:{port_ref['port']}" for h in ALLOWED_HOSTS}

        def _sec_fetch_ok(self) -> bool:
            sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            return not sfs or sfs == "same-origin"

        def _read_json_object(self, *, allow_empty: bool = False) -> tuple[Optional[dict], Optional[tuple[int, str]]]:
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return None, (415, "需要 application/json")
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return None, (400, "Content-Length 必须为整数")
            if n == 0 and allow_empty:
                return {}, None
            if n <= 0 or n > MAX_BODY:
                return None, (413, "请求体为空或过大")
            try:
                obj = json.loads(self.rfile.read(n).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return None, (400, "请求体不是 JSON")
            if not isinstance(obj, dict):
                return None, (400, "请求体须为对象")
            return obj, None

        @staticmethod
        def _single_query(qs: dict, name: str, allowed: tuple[str, ...], default: str):
            values = qs.get(name, [default])
            if len(values) != 1 or values[0] not in allowed:
                return None, f"{name} 只能提供一次，值为 {' 或 '.join(allowed)}"
            return values[0], None

        # ---- 输出 ----
        def _headers(self, code: int, ctype: str, length: Optional[int] = None,
                     nonce: Optional[str] = None, csp: Optional[str] = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            if csp is None:
                csp = "default-src 'none'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
                if nonce:
                    csp += f"; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'"
            self.send_header("Content-Security-Policy", csp)
            self.end_headers()

        def _json(self, code: int, obj) -> None:
            body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
            self._headers(code, "application/json; charset=utf-8", len(body))
            self.wfile.write(body)

        def _deny(self, code: int, msg: str) -> None:
            self._json(code, {"error": msg})

        # ---- 路由 ----
        def do_GET(self):
            if not self._host_ok():
                return self._deny(421, "Host 不被允许")
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query, keep_blank_values=True)
            if not self._token_ok(allow_query=True):
                return self._deny(401, "缺少或错误的 token（使用启动时打印的 URL）")
            if path == "/":
                nonce = secrets.token_urlsafe(12)
                body = page_tpl.replace("{{NONCE}}", nonce).encode("utf-8")
                self._headers(200, "text/html; charset=utf-8", len(body), nonce=nonce)
                return self.wfile.write(body)
            if path == "/api/status":
                return self._json(200, console.status())
            if path == "/api/handoffs":
                if not self._token_ok(allow_query=False):
                    return self._deny(401, "缺少或错误的 X-VPD-Token 请求头")
                return self._json(200, progress.list_handoffs(console.runs_dir))
            if path == "/api/runs":
                scope, err = self._single_query(qs, "scope", ("recent", "all"), "recent")
                if err:
                    return self._deny(400, err)
                verify, err = self._single_query(qs, "verify", ("delta", "full"), "delta")
                if err:
                    return self._deny(400, err)
                limit = None if scope == "all" else 40
                return self._json(200, {"runs": progress.list_runs(console.runs_dir, limit=limit, verify=verify)})
            if path.startswith("/api/runs/"):
                parts = path[len("/api/runs/"):].split("/")
                if len(parts) == 1:
                    verify, err = self._single_query(qs, "verify", ("delta", "full"), "delta")
                    if err:
                        return self._deny(400, err)
                    d = progress.detail(console.runs_dir, parts[0], verify=verify)
                    return self._json(200, d) if d else self._deny(404, "没有这个运行")
                if len(parts) == 2 and parts[1] == "view":
                    if not self._token_ok(allow_query=False):
                        return self._deny(401, "缺少或错误的 X-VPD-Token 请求头")
                    verify, err = self._single_query(qs, "verify", ("delta", "full"), "delta")
                    if err:
                        return self._deny(400, err)
                    v = progress.view(console.runs_dir, parts[0], verify=verify)
                    return self._json(200, v) if v else self._deny(404, "没有这个运行")
                if len(parts) == 4 and parts[1] == "obs" and parts[3] == "screen":
                    child_vals = qs.get("child")
                    if child_vals is not None and len(child_vals) != 1:
                        return self._deny(400, "child 只能提供一次")
                    child_id = child_vals[0] if child_vals else None
                    code, data, mime_or_err = progress.read_keypoint_screen(
                        console.runs_dir, parts[0], parts[2], child_run_id=child_id
                    )
                    if code != 200:
                        return self._deny(code, mime_or_err)
                    self._headers(200, mime_or_err, len(data))
                    return self.wfile.write(data)
                return self._deny(404, "未知路径")
            if path.startswith("/runs/"):
                parts = path[len("/runs/"):].split("/")
                if len(parts) == 2 and parts[1] == "report.html":
                    kind, err = self._single_query(qs, "kind", ("report", "diagnostic"), "report")
                    if err:
                        return self._deny(400, err)
                    code, data, msg = progress.read_report_html(console.runs_dir, parts[0], kind=kind)
                    if code != 200:
                        return self._deny(code, msg)
                    self._headers(200, "text/html; charset=utf-8", len(data), csp=SANDBOX_REPORT_CSP)
                    return self.wfile.write(data)
                return self._deny(404, "未知路径")
            if path == "/frame.jpg":
                seq, frame = console.hub.latest()
                if not frame:
                    return self._deny(503, "还没有画面")
                self._headers(200, "image/jpeg", len(frame))
                return self.wfile.write(frame)
            if path == "/stream":
                return self._stream()
            return self._deny(404, "未知路径")

        def do_POST(self):
            if not self._host_ok():
                return self._deny(421, "Host 不被允许")
            if not self._token_ok(allow_query=False) or not self._origin_ok() or not self._sec_fetch_ok():
                return self._deny(403, "POST 需要 X-VPD-Token 请求头且同源")
            path = urlparse(self.path).path
            m = _HANDOFF_ACTION_RE.match(path)
            if m is not None:
                event_id, action = m.group(1), m.group(2)
                if action == "claim":
                    _, err = self._read_json_object(allow_empty=True)
                    if err is not None:
                        return self._deny(*err)
                    try:
                        res = human_handoff.claim_handoff(console.runs_dir, event_id)
                    except FileNotFoundError:
                        return self._deny(404, "没有这个人工交接事件")
                    except ValueError as e:
                        return self._deny(400, str(e))
                    except OSError:
                        return self._deny(500, "人工交接领取失败")
                    console.store.event("handoff_claim", event_id=event_id, claim=res["claim"])
                    return self._json(200, {"ok": True, **res})
                body, err = self._read_json_object(allow_empty=False)
                if err is not None:
                    return self._deny(*err)
                resolution = body.get("resolution")
                resolved_by = body.get("resolved_by") if body.get("resolved_by") is not None else "console"
                note = body.get("note") if body.get("note") is not None else ""
                try:
                    res = human_handoff.resolve_handoff(
                        console.runs_dir, event_id,
                        resolved_by=resolved_by, resolution=resolution, note=note,
                    )
                except FileNotFoundError:
                    return self._deny(404, "没有这个人工交接事件")
                except ValueError as e:
                    return self._deny(400, str(e))
                except OSError:
                    return self._deny(500, "人工交接标记失败")
                console.store.event(
                    "handoff_resolve",
                    event_id=event_id,
                    resolution=res["resolved"]["resolution"],
                    has_note=bool(res["resolved"]["note"]),
                )
                return self._json(200, {"ok": True, **res})
            if path != "/api/input":
                return self._deny(404, "未知路径")
            if not console.allow_input:
                return self._deny(403, "控制台以只看模式启动（--view-only）或未连接设备")
            cmd, err = self._read_json_object(allow_empty=False)
            if err is not None:
                return self._deny(*err)
            res = console.input(cmd)
            code = 200 if res.get("ok") else {"bad_request": 400, "display_mismatch": 409}.get(res.get("error_class"), 502)
            return self._json(code, res)

        def _stream(self):
            self.send_response(200)
            self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            seq, gap = -1, 1.0 / max(console.max_fps, 0.5)
            try:
                while not port_ref["stopping"].is_set():
                    seq, frame = console.hub.wait(seq, timeout=5.0)
                    if not frame:
                        continue
                    self.wfile.write(f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n"
                                     .encode("ascii") + frame + b"\r\n")
                    self.wfile.flush()
                    time.sleep(gap)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return

    return Handler


def serve(console: Console, host: str = "127.0.0.1", port: int = 8765, duration: Optional[float] = None,
          on_ready=None, stop: Optional[threading.Event] = None) -> dict:
    """阻塞到 Ctrl+C、duration 秒或 stop 被置位。on_ready(url, port) 在开始监听后调用。"""
    if not is_loopback(host):
        raise ValueError(f"控制台只允许绑定 127.0.0.1 或 localhost，拒绝 {host}：没有用户鉴权，不能暴露到网络")
    token = secrets.token_urlsafe(24)
    stop = stop or threading.Event()
    port_ref = {"port": port, "stopping": stop}
    httpd, served, t0 = None, False, time.monotonic()
    # 从 start() 到退出只有这一个 try/finally：绑定失败、on_ready 抛异常（例如 stdout 管道已关）、
    # Ctrl+C 都走同一条收尾路径（停 HTTP、停帧源、恢复熄屏覆盖）
    try:
        console.start()
        httpd = _Server((host, port), make_handler(console, token, port_ref))
        httpd.daemon_threads = True
        port_ref["port"] = httpd.server_address[1]
        url = f"http://{host}:{port_ref['port']}/?token={token}"
        console.store.event("console_start", host=host, port=port_ref["port"],
                            device=getattr(console.device, "spec", None), input=console.allow_input)
        threading.Thread(target=httpd.serve_forever, name="console-http", daemon=True).start()
        served = True
        if on_ready:
            on_ready(url, port_ref["port"])
        t0 = time.monotonic()
        while not stop.wait(0.5):  # 短间隔等待：Windows 上 Ctrl+C 才能及时打断
            if duration is not None and time.monotonic() - t0 >= duration:
                break
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if httpd is not None:
            if served:
                httpd.shutdown()
            httpd.server_close()
        console.close()
        console.store.event("console_end", uptime_s=round(time.monotonic() - t0, 1), frames=console.hub.seq)
    return {"console_run": console.store.run_id, "uptime_s": round(time.monotonic() - t0, 1),
            "frames": console.hub.seq, "source": console.hub.source, "fallback_reason": console.fallback_reason}
