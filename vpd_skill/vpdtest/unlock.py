"""可复用的设备解锁能力；设备到 secret 名由本地配置指定。"""
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
from typing import Optional

from .dispatch import Dispatcher
from .devices.harmony_hdc import unlock_swipe_points
from .util import SecretFormatError, now_iso, resolve_secret_value, sha256_obj, write_json
from .outcomes import error_attribution


def _is_link(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def unlock_guard_path(runs_dir: Path, device_spec: str) -> Path:
    if not isinstance(device_spec, str) or not device_spec.strip():
        raise ValueError("device_spec 必须为非空设备标识")
    return Path(runs_dir) / f"unlock-guard-{sha256_obj(device_spec)[:12]}.json"


def _check_guard_path_safe(runs_dir: Path, guard: Path) -> None:
    runs_path = Path(runs_dir)
    if _is_link(runs_path):
        raise ValueError(f"runs 目录不能是符号链接或 junction：{runs_path}")
    if _is_link(guard):
        raise ValueError(f"unlock guard 路径不能是符号链接或 junction：{guard}")
    if guard.exists() and not guard.is_file():
        raise ValueError(f"unlock guard 路径不是普通文件：{guard}")
    if guard.parent.resolve() != runs_path.resolve():
        raise ValueError(f"unlock guard 路径越出 runs 目录：{guard}")


def _read_guard_file(guard: Path) -> tuple[str, Optional[dict], Optional[str]]:
    try:
        raw = json.loads(guard.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "missing", None, None
    except (OSError, ValueError) as exc:
        return "corrupt", None, type(exc).__name__
    if not isinstance(raw, dict):
        return "corrupt", None, "ValueError"
    return "ok", raw, None


def _pin_fingerprint(pin: str, salt: Optional[str] = None) -> tuple[str, str]:
    """Compute a per-guard salted SHA-256 fingerprint without storing plaintext PIN."""
    use_salt = salt if salt is not None else secrets.token_hex(16)
    digest = hashlib.sha256(f"{use_salt}:{pin}".encode("utf-8")).hexdigest()[:32]
    return use_salt, digest


def _safe_unlink_guard(runs_dir: Path, guard: Path) -> bool:
    """Validate path safety before unlinking an unlock-guard file."""
    _check_guard_path_safe(runs_dir, guard)
    try:
        guard.unlink()
        return True
    except FileNotFoundError:
        return False


def inspect_unlock_guard(runs_dir: Path, device_spec: str) -> dict:
    """只读检查指定设备的 unlock-guard 状态，绝不连接或操作设备。"""
    guard = unlock_guard_path(runs_dir, device_spec)
    _check_guard_path_safe(runs_dir, guard)
    if not guard.exists():
        return {
            "status": "clear",
            "device": device_spec,
            "guard_path": str(guard),
            "exists": False,
            "guard": None,
            "cleared": False,
        }
    state, data, err_cls = _read_guard_file(guard)
    if state == "missing":
        return {
            "status": "clear",
            "device": device_spec,
            "guard_path": str(guard),
            "exists": False,
            "guard": None,
            "cleared": False,
        }
    if state == "corrupt":
        return {
            "status": "corrupt",
            "device": device_spec,
            "guard_path": str(guard),
            "exists": True,
            "guard": None,
            "corrupt": True,
            "error_class": err_cls,
            "cleared": False,
        }
    return {
        "status": "guarded",
        "device": device_spec,
        "guard_path": str(guard),
        "exists": True,
        "guard": data,
        "cleared": False,
    }


def clear_unlock_guard(runs_dir: Path, device_spec: str) -> dict:
    """人工核对后显式移除指定设备的 unlock-guard 文件，绝不连接或操作设备。"""
    guard = unlock_guard_path(runs_dir, device_spec)
    _check_guard_path_safe(runs_dir, guard)
    if not guard.exists():
        return {
            "status": "not_found",
            "device": device_spec,
            "guard_path": str(guard),
            "exists": False,
            "guard": None,
            "cleared": False,
        }
    state, previous, err_cls = _read_guard_file(guard)
    if state == "missing":
        return {
            "status": "not_found",
            "device": device_spec,
            "guard_path": str(guard),
            "exists": False,
            "guard": None,
            "cleared": False,
        }
    try:
        guard.unlink()
        removed = True
    except FileNotFoundError:
        removed = False
    return {
        "status": "cleared" if removed else "not_found",
        "device": device_spec,
        "guard_path": str(guard),
        "exists": False,
        "guard": previous if removed else None,
        **({"corrupt": True, "error_class": err_cls} if removed and state == "corrupt" else {}),
        "cleared": removed,
    }


def _query_failure(device, field="screen_query_error", query="screen_locked", stage="unlock_query"):
    error = getattr(device, field, None)
    return ({"execution_error": {**error, "stage": stage, "attribution": error_attribution(error.get("error_class")),
                                 "evidence": {"query": query, "detail": error}}} if error else {})


def _command_failure(r, stage, att=None):
    if (att or {}).get("execution_error"):
        return {"execution_error": att["execution_error"]}
    if r.error_class not in {"timeout", "command_failed", "transport_unavailable", "device_offline", "tool_missing", "tool_execution_error"}:
        return {}
    return {"execution_error": {"stage": stage, "error_class": r.error_class, "error": r.error,
                                "attribution": error_attribution(r.error_class),
                                "evidence": {"sent": r.sent, "executor_ok": r.ok, "raw": r.raw}}}


def wake_unlock(device, pin, dispatcher=None, sleep=None, att=None):
    dispatcher = dispatcher or Dispatcher(device)
    if sleep is None:
        import time
        sleep = time.sleep if device.kind != "replay" else lambda _: None
    evidence, entered, pin_entered, last_action = [], 0, False, {}
    def action(name):
        nonlocal last_action
        last_action = {"action": name, "step_id": "unlock", "_safety": bool((att or {}).get("_safety"))}
        return last_action

    def result(status, **kw):
        return {"status": status, "evidence": evidence, "entered_digits": entered,
                **({"pin_entered": True} if pin_entered else {}), **kw}

    locked = device.screen_locked()
    evidence.append({"stage": "initial", "screen_locked": locked})
    if locked is False:
        return result("unlocked", method="already")
    if locked is None:
        return result("indeterminate", reason="查询不到当前设备和屏幕状态，未继续操作", **_query_failure(device))
    r = dispatcher.send("wake", preconditions={"screen_locked": True}, att=action("wake"))
    if not r.ok:
        return result("indeterminate", error_class=r.error_class, reason=f"唤醒未完成：{r.error_class}", **_command_failure(r, "unlock_wake", last_action))
    sleep(1.0)
    locked = device.screen_locked()
    evidence.append({"stage": "awake", "screen_locked": locked})
    if locked is False:
        return result("unlocked", method="wake")
    if locked is None:
        return result("indeterminate", reason="唤醒后查询不到锁屏状态", **_query_failure(device))
    display = device.display_info()
    swipe = unlock_swipe_points(display)
    if swipe is None:
        error = display.get("execution_error")
        return result("indeterminate", reason="查询不到显示尺寸，未上滑",
                      **({"execution_error": {**error, "stage": "unlock_display",
                                              "attribution": error_attribution(error.get("error_class")),
                                              "evidence": {"query": "display_info", "detail": error}}} if error else {}))
    r = dispatcher.send("swipe", *swipe, 3000, preconditions={"screen_locked": True}, att=action("swipe"))
    if not r.ok:
        return result("indeterminate", error_class=r.error_class, reason=f"上滑未完成：{r.error_class}", **_command_failure(r, "unlock_swipe", last_action))
    sleep(1.5)
    locked = device.screen_locked()
    evidence.append({"stage": "swiped", "screen_locked": locked})
    if locked is False:
        return result("unlocked", method="swipe")
    if locked is None:
        return result("indeterminate", reason="上滑后查询不到锁屏状态", **_query_failure(device))
    if not pin:
        return result("missing_secret", reason="当前设备需要 PIN，未配置对应的 secret 映射或值")
    pad = device.lock_pin_pad()
    source = getattr(device, "pin_pad_source", None)
    if pad is not None and source in {"labels", "configured_geometry"}:
        evidence.append({"stage": "pin_pad", "pad_source": source})
    if pad is None:
        return result("indeterminate", reason="未能识别锁屏数字键盘，未输入",
                      **_query_failure(device, field="pin_pad_query_error", query="lock_pin_pad", stage="unlock_pin_pad"))
    for ch in pin:
        r = dispatcher.send("tap", *pad[ch], preconditions={"screen_locked": True},
                            att=action("pin_digit"))
        # Count only confirmed dispatches; an unknown receipt may still have
        # entered a digit and must retain the per-device reentry guard.
        if r.sent is not False:
            pin_entered = True
        if r.sent is True:
            entered += 1
        if not r.ok:
            return result("indeterminate", error_class=r.error_class,
                          **_command_failure(r, "unlock_input", last_action),
                          reason=f"PIN 输入前锁屏复核或执行器失败，停止输入：{r.error_class}")
        sleep(0.25)
    sleep(1.5)
    locked = device.screen_locked()
    evidence.append({"stage": "pin_complete", "screen_locked": locked})
    if locked is False:
        return result("unlocked", method="pin")
    return result("indeterminate" if locked is None else "pin_rejected", reason="输入一次 PIN 后未确认解锁，不重试",
                  **(_query_failure(device) if locked is None else {}))


def unlock_device(ws, device, store=None, secret_name=None, dispatcher=None, att=None):
    """CLI、回归与动作恢复共用；一次失败/未知的 PIN 尝试阻止自动重入。"""
    mapping = ws.config.get("unlock_secrets") or {}
    key = secret_name or mapping.get(device.spec)
    if key is not None and not re.fullmatch(r"LOCK_PIN(_[A-Z0-9]+)?", str(key)):
        raise ValueError("PIN secret 名只接受 LOCK_PIN 或 LOCK_PIN_<名称>，传入值不回显")
    pin_format_error = None
    pin = None
    if key:
        try:
            pin = resolve_secret_value(ws.config.get("secrets"), key)
        except SecretFormatError as exc:
            pin_format_error = str(exc)
    guard = unlock_guard_path(ws.runs_dir, device.spec)
    if store:
        store.event("capability_start", capability="unlock", device=device.spec)
    auto_cleared_reason = None
    locked = device.screen_locked()
    if locked is False:
        res = {"status": "unlocked", "method": "already", "evidence": [{"screen_locked": False}]}
        if guard.exists() or _is_link(guard):
            _check_guard_path_safe(ws.runs_dir, guard)
            g_state, g_data, _ = _read_guard_file(guard)
            if g_state == "ok" and g_data.get("status") != "in_progress":
                if _safe_unlink_guard(ws.runs_dir, guard):
                    res["guard_auto_cleared"] = "device_unlocked"
    elif locked is None:
        res = {"status": "indeterminate", "reason": "查询不到当前屏幕状态，未继续操作",
               "evidence": [{"screen_locked": None}], **_query_failure(device)}
    elif pin_format_error is not None:
        res = {"status": "missing_secret", "reason": pin_format_error, "evidence": []}
    elif pin is not None and not re.fullmatch(r"[0-9]{4,16}", str(pin)):
        res = {"status": "missing_secret", "reason": "设备 PIN 配置不是 4-16 位数字，未输入", "evidence": []}
    else:
        guard_blocks = False
        if guard.exists() or _is_link(guard):
            _check_guard_path_safe(ws.runs_dir, guard)
            g_state, g_data, _ = _read_guard_file(guard)
            if (g_state == "ok" and g_data.get("status") == "pin_rejected"
                    and pin is not None
                    and isinstance(g_data.get("pin_salt"), str) and g_data["pin_salt"]
                    and isinstance(g_data.get("pin_digest"), str) and g_data["pin_digest"]):
                _, cur_digest = _pin_fingerprint(str(pin), salt=g_data["pin_salt"])
                if not hmac.compare_digest(cur_digest, g_data["pin_digest"]):
                    if _safe_unlink_guard(ws.runs_dir, guard):
                        auto_cleared_reason = "pin_changed"
            if guard.exists() or _is_link(guard):
                guard_blocks = True
        if guard_blocks:
            res = {
                "status": "pin_rejected",
                "reason": "该设备上次自动解锁未通过，已暂停重复输密码以防锁机；手动解锁手机一次或修正锁屏密码后将自动恢复",
                "guard": str(guard),
                "evidence": [{"screen_locked": locked}],
            }
        else:
            guarded, acquired = pin is not None, False
            if guarded:
                try:
                    write_json(guard, {"ts": now_iso(), "device": device.spec, "status": "in_progress"}, exclusive=True)
                    acquired = True
                except FileExistsError:
                    res = {"status": "indeterminate", "reason": "该设备正在解锁或上次尝试未完成", "evidence": []}
            if not guarded or acquired:
                res = wake_unlock(device, str(pin) if pin is not None else None,
                                  dispatcher or Dispatcher(device, store), att=att)
                if acquired:
                    if res["status"] == "unlocked" or not res.get("pin_entered"):
                        _safe_unlink_guard(ws.runs_dir, guard)
                    else:
                        payload = {"ts": now_iso(), "device": device.spec, "status": res["status"]}
                        if res["status"] == "pin_rejected" and pin is not None:
                            salt, digest = _pin_fingerprint(str(pin))
                            payload.update(pin_salt=salt, pin_digest=digest)
                        write_json(guard, payload)
                if auto_cleared_reason:
                    res["guard_auto_cleared"] = auto_cleared_reason
    res = {"device": device.spec, **res, "action_required": res["status"] != "unlocked"}
    if store:
        store.event("capability_result", capability="unlock", **res)
    return res
