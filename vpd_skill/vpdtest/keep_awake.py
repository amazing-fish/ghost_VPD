"""测试执行期息屏时间保活（默认将手机熄屏时间提升至 >10min，防止长用例/套件中途熄屏锁屏）。

安全边界：
- 仅调用设备层 power-shell timeout -o / -r，不解锁、不发输入、不消耗动作预算。
- 必须在设备已亮屏解锁后再调用（锁屏态 HarmonyOS 会临时设置 10000ms 覆盖值）。
- 设备不支持或命令失败时仅记录状态与原因，不掩盖或中断主测试流程。
"""
from __future__ import annotations

import math
from typing import Optional

DEFAULT_KEEP_AWAKE_MIN: float = 15.0
MIN_REQUIRED_SCREEN_OFF_MS: int = 10 * 60 * 1000  # 10 min; default 15 min strictly exceeds 10 min
LOCKSCREEN_DEFAULT_OVERRIDE_MS: int = 10_000


def validate_keep_awake_min(minutes: Optional[float]) -> Optional[float]:
    """Validate optional CLI/API keep-awake minutes (0 disables; >0 must be finite and <= 240)."""
    if minutes is None:
        return DEFAULT_KEEP_AWAKE_MIN
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not math.isfinite(minutes):
        raise ValueError(f"--keep-awake 必须为有限数字（分钟），收到 {minutes!r}")
    if minutes < 0:
        raise ValueError(f"--keep-awake 不能为负数，收到 {minutes!r}")
    if minutes > 240:
        raise ValueError(f"--keep-awake 上限为 240 分钟，收到 {minutes!r}")
    return float(minutes)


def ensure_keep_awake(
    device,
    store=None,
    *,
    min_minutes: Optional[float] = DEFAULT_KEEP_AWAKE_MIN,
    source: str = "run",
    require_unlocked: bool = False,
) -> dict:
    """Ensure the device's screen-off timeout exceeds 10 minutes (default 15 min = 900000ms).

    When require_unlocked=True (for interactive observe/act commands that do not run preflight
    unlock first), skip writing unless device.screen_locked() explicitly reports False.
    Returns a JSON-serializable audit record. Never raises on device command failure.
    """
    minutes = validate_keep_awake_min(min_minutes)
    if minutes == 0:
        rec = {
            "status": "disabled",
            "source": source,
            "requested_min": 0.0,
            "target_ms": None,
            "previous_override_ms": None,
            "applied": False,
        }
        if store is not None:
            store.event("keep_awake", **rec)
        return rec

    target_ms = int(round(minutes * 60 * 1000))
    if not (hasattr(device, "set_screen_off") and callable(device.set_screen_off)):
        rec = {
            "status": "unsupported",
            "source": source,
            "requested_min": minutes,
            "target_ms": target_ms,
            "previous_override_ms": None,
            "applied": False,
            "reason": "当前设备后端未提供 set_screen_off 能力",
        }
        if store is not None:
            store.event("keep_awake", **rec)
        return rec

    if require_unlocked:
        if not (hasattr(device, "screen_locked") and callable(device.screen_locked)):
            locked = None
            lock_err = "当前设备后端未提供 screen_locked 能力"
        else:
            try:
                locked = device.screen_locked()
            except Exception as exc:  # pragma: no cover - defensive degrade
                locked = None
                lock_err = f"{type(exc).__name__}: {exc}"
            else:
                lock_err = None
        if locked is not False:
            rec = {
                "status": "skipped_locked",
                "source": source,
                "requested_min": minutes,
                "target_ms": target_ms,
                "previous_override_ms": None,
                "exceeds_10min": False,
                "applied": False,
                "reason": "设备当前处于锁屏/熄屏态或锁屏状态未知，跳过息屏保活写入",
            }
            if lock_err:
                rec["query_warning"] = lock_err
            if store is not None:
                store.event("keep_awake", **rec)
            return rec

    prev = None
    if hasattr(device, "screen_off_override") and callable(device.screen_off_override):
        try:
            prev = device.screen_off_override()
        except Exception as exc:  # pragma: no cover - defensive degrade
            prev = None
            rec_err = f"读取原熄屏覆盖值失败：{type(exc).__name__}: {exc}"
        else:
            rec_err = None
    else:
        rec_err = None

    if isinstance(prev, int) and prev >= target_ms and prev > MIN_REQUIRED_SCREEN_OFF_MS:
        rec = {
            "status": "already_sufficient",
            "source": source,
            "requested_min": minutes,
            "target_ms": target_ms,
            "previous_override_ms": prev,
            "effective_ms": prev,
            "exceeds_10min": True,
            "applied": False,
        }
        if store is not None:
            store.event("keep_awake", **rec)
        return rec

    try:
        res = device.set_screen_off(target_ms)
    except Exception as exc:
        rec = {
            "status": "error",
            "source": source,
            "requested_min": minutes,
            "target_ms": target_ms,
            "previous_override_ms": prev,
            "exceeds_10min": False,
            "applied": False,
            "error_class": type(exc).__name__,
            "error": str(exc),
        }
        if store is not None:
            store.event("keep_awake", **rec)
        return rec

    ok = bool(getattr(res, "ok", False))
    rec = {
        "status": "applied" if ok else "failed",
        "source": source,
        "requested_min": minutes,
        "target_ms": target_ms,
        "previous_override_ms": prev,
        "effective_ms": target_ms if ok else prev,
        "exceeds_10min": bool(ok and target_ms > MIN_REQUIRED_SCREEN_OFF_MS),
        "applied": ok,
    }
    if rec_err:
        rec["query_warning"] = rec_err
    if not ok:
        rec["error_class"] = getattr(res, "error_class", None) or "command_failed"
        rec["error"] = getattr(res, "error", None) or getattr(res, "raw", None)
    if store is not None:
        store.event("keep_awake", **rec)
    return rec


def restore_keep_awake(
    device,
    store=None,
    record: Optional[dict] = None,
    *,
    source: str = "run",
) -> dict:
    """Optionally restore screen-off override if ensure_keep_awake modified it.

    Guards against restoring HarmonyOS's transient 10000ms lockscreen override back onto an unlocked device.
    """
    if not record or not record.get("applied"):
        return {"status": "not_needed", "source": source, "restored": False}
    if not (hasattr(device, "set_screen_off") and callable(device.set_screen_off)):
        return {"status": "unsupported", "source": source, "restored": False}

    prev = record.get("previous_override_ms")
    restore_target = None if prev in (None, LOCKSCREEN_DEFAULT_OVERRIDE_MS) else int(prev)
    try:
        res = device.set_screen_off(restore_target)
    except Exception as exc:
        out = {
            "status": "error",
            "source": source,
            "restore_target_ms": restore_target,
            "restored": False,
            "error_class": type(exc).__name__,
            "error": str(exc),
        }
    else:
        ok = bool(getattr(res, "ok", False))
        out = {
            "status": "restored" if ok else "failed",
            "source": source,
            "restore_target_ms": restore_target,
            "restored": ok,
        }
        if not ok:
            out["error_class"] = getattr(res, "error_class", None) or "command_failed"
            out["error"] = getattr(res, "error", None) or getattr(res, "raw", None)
    if store is not None:
        store.event("keep_awake_restore", **out)
    return out
