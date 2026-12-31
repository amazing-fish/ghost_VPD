"""CLI 子命令实现。每个函数返回可 JSON 序列化的 dict，由 cli.py 输出到 stdout。"""
from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path
from typing import Optional

from . import (
    __version__,
    cases as case_mod,
    human_handoff as human_handoff_mod,
    runtime_data,
    scope_inspection as scope_inspection_mod,
    search as search_mod,
    unlock as unlock_mod,
)
from .capability_runtime import validate_vin_tail
from .case_readiness import readiness
from .case_templates import build_case
from .devices import list_online_devices
from .evidence import collect_session_evidence
from .execute import Executor
from .experience import ExperienceStore
from .explore import explore
from .keep_awake import ensure_keep_awake, restore_keep_awake, validate_keep_awake_min
from .knowledge import KnowledgeStore, import_repo_selectors
from .login import login_app
from .observe import RunStore, observation_number
from .outcomes import DEFAULT_CONSECUTIVE_ERROR_LIMIT, PASSED, classify_suite_halt, is_non_product_failure
from .params import Params
from .report import render_session, render_suite
from .report_html import render_session_html, render_suite_html
from .review_routing import route
from .runner import build_case_spec_dict, run_case
from .session import (IDENTITY_KEYS, SessionMismatch, append_blocker, dispatched, effect_unknown, from_session, next_seq,
                      parse_select, relative_scope_target, relative_swipe_options, session_lock, step_options,
                      summarize, swipe_options_error, swipe_scope_definition_error, trail)
from .sysdialog import diagnose_cover, load_dialogs, resolve_screen_cover
from .templates import crop
from .transient import options_error as transient_options_error
from .util import (SecretFormatError, append_jsonl, extract_secret_strings, now_iso, read_json, read_jsonl,
                   unwrap_secret_value, write_json)
from .verdict import project_assertions
from .vpd_nav import enter_vpd_app, search_spot_app, start_plan_app, switch_vehicle_app
from .workspace import RunContext, Workspace


def _parse_data_args(raw) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in raw or []:
        if not isinstance(item, str) or "=" not in item:
            raise ValueError(f"--data 需要 key=value，收到 {item!r}")
        key, value = item.split("=", 1)
        if not key or key != key.strip():
            raise ValueError(f"--data 字段名不能为空或含首尾空白：{key!r}")
        if key in parsed:
            raise ValueError(f"--data 不允许重复字段：{key}")
        parsed[key] = value
    return parsed


def _session(ws: Workspace, name: str) -> RunStore:
    return RunStore(ws.runs_dir, f"session-{name}", kind="session", resume=True)


def _attach_device_switch(out: dict, device, store=None) -> dict:
    sw = getattr(device, "device_switch", None)
    if isinstance(sw, dict):
        if store is not None:
            store.event("device_auto_switched", **sw)
        out["device_switch"] = sw
    return out


def cmd_doctor(ws: Workspace, a) -> dict:
    out = {"skill_version": __version__, "workspace": str(ws.root), "runs_dir": str(ws.runs_dir),
           "hdc": shutil.which("hdc"), "checks": {}}
    for mod in ("lxml", "cv2", "numpy"):
        try:
            __import__(mod)
            out["checks"][mod] = "ok"
        except ImportError:
            out["checks"][mod] = "missing" + ("（模板定位与回放截图不可用）" if mod in ("cv2", "numpy") else "（必需）")
    dev = None
    if a.device or ws.config.get("device"):
        dev = ws.device(a.device)
    else:
        online = list_online_devices("hdc")
        if online is not None and len(online) == 1:
            dev = ws.device(None)
    if dev is not None:
        app = ws.app(a.app or ws.config.get("app", "motor_hm"))
        out["device"] = dev.spec
        out["preflight"] = dev.preflight(app.bundle)
        _attach_device_switch(out, dev)
    return out


def _resolve_unlock_device_spec(ws: Workspace, spec: Optional[str]) -> str:
    resolved = ws.config.get("device") if spec is None else spec
    if not isinstance(resolved, str) or not resolved.strip():
        raise ValueError("未指定设备：--device hdc:<serial> 或 replay:<world.json>")
    kind, sep, arg = resolved.partition(":")
    if sep != ":" or kind not in ("hdc", "replay"):
        raise ValueError(f"不支持的设备描述: {resolved}（v0.1 支持 hdc:<serial> / replay:<world.json>）")
    if kind == "replay":
        if not arg.strip():
            raise ValueError("未指定回放世界：replay:<world.json>")
        return "replay:" + str(ws.resolve_world(arg))
    if not arg.strip():
        raise ValueError("查看或清除 unlock guard 时须指定完整设备标识（如 hdc:<serial>），不会自动探测在线设备")
    return resolved


def cmd_unlock(ws: Workspace, a) -> dict:
    status_only = bool(getattr(a, "status", False))
    clear_guard = bool(getattr(a, "clear_guard", False))
    if status_only and clear_guard:
        raise ValueError("--status 与 --clear-guard 不能同时使用")
    if status_only or clear_guard:
        if getattr(a, "lock_secret", None):
            raise ValueError("--lock-secret 不能与 --status 或 --clear-guard 同时使用")
        device_spec = _resolve_unlock_device_spec(ws, getattr(a, "device", None))
        if status_only:
            return unlock_mod.inspect_unlock_guard(ws.runs_dir, device_spec)
        return unlock_mod.clear_unlock_guard(ws.runs_dir, device_spec)
    store = RunStore(ws.runs_dir, kind="unlock")
    dev = ws.device(a.device)
    return _attach_device_switch({"run": store.run_id, **unlock_mod.unlock_device(ws, dev, store, getattr(a, "lock_secret", None))}, dev, store)


def cmd_login(ws: Workspace, a) -> dict:
    app = ws.app(a.app)
    store = RunStore(ws.runs_dir, kind="login")
    dev = ws.device(a.device)
    return _attach_device_switch(login_app(
        ws, app, dev,
        authorize=getattr(a, "authorize", None),
        account_secret=getattr(a, "account_secret", None),
        password_secret=getattr(a, "password_secret", None),
        timeout_s=getattr(a, "timeout", 15.0),
        store=store,
    ), dev, store)


def cmd_switch_vehicle(ws: Workspace, a) -> dict:
    vin_tail = validate_vin_tail(a.vin_tail)
    app = ws.app(a.app)
    store = RunStore(ws.runs_dir, kind="switch_vehicle")
    dev = ws.device(a.device)
    return _attach_device_switch(switch_vehicle_app(
        ws, app, dev,
        vin_tail=vin_tail,
        authorize=getattr(a, "authorize", None),
        timeout_s=getattr(a, "timeout", 15.0),
        store=store,
    ), dev, store)


def cmd_enter_vpd(ws: Workspace, a) -> dict:
    raw_vin = getattr(a, "vin_tail", None)
    vin_tail = validate_vin_tail(raw_vin) if raw_vin is not None else None
    app = ws.app(a.app)
    store = RunStore(ws.runs_dir, kind="enter_vpd")
    dev = ws.device(a.device)
    return _attach_device_switch(enter_vpd_app(
        ws, app, dev,
        authorize=getattr(a, "authorize", None),
        vin_tail=vin_tail,
        account_secret=getattr(a, "account_secret", None),
        password_secret=getattr(a, "password_secret", None),
        ensure_home=bool(getattr(a, "ensure_home", False)),
        cold_start=bool(getattr(a, "cold_start", False)),
        timeout_s=getattr(a, "timeout", 25.0),
        store=store,
    ), dev, store)


def cmd_search_spot(ws: Workspace, a) -> dict:
    raw_vin = getattr(a, "vin_tail", None)
    vin_tail = validate_vin_tail(raw_vin) if raw_vin is not None else None
    app = ws.app(a.app)
    store = RunStore(ws.runs_dir, kind="search_spot")
    dev = ws.device(a.device)
    return _attach_device_switch(search_spot_app(
        ws, app, dev,
        query=a.query,
        mode=getattr(a, "mode", "name"),
        expect_park=getattr(a, "expect_park", None),
        vin_tail=vin_tail,
        authorize=getattr(a, "authorize", None),
        timeout_s=getattr(a, "timeout", 15.0),
        store=store,
    ), dev, store)


def cmd_start_plan(ws: Workspace, a) -> dict:
    raw_vin = getattr(a, "vin_tail", None)
    vin_tail = validate_vin_tail(raw_vin) if raw_vin is not None else None
    app = ws.app(a.app)
    store = RunStore(ws.runs_dir, kind="start_plan")
    dev = ws.device(a.device)
    return _attach_device_switch(start_plan_app(
        ws, app, dev,
        mode=getattr(a, "mode", "default_spot"),
        query=getattr(a, "query", None),
        vin_tail=vin_tail,
        authorize=getattr(a, "authorize", None),
        timeout_s=getattr(a, "timeout", 25.0),
        store=store,
    ), dev, store)


def cmd_sysdiag(ws: Workspace, a) -> dict:
    """只读整屏诊断：窗口表 + 整屏布局树 + 截图（APP 白名单） + 已登记系统弹窗比对。
    用途：登记新系统弹窗时取证；排查"preflight 全绿但屏幕被盖住"的现场。
    --dismiss 时对命中且已评审（class=benign, review=reviewed）的弹窗执行原子能力关闭。"""
    app = ws.app(a.app)
    store = RunStore(ws.runs_dir, kind="sysdiag")
    dev = ws.device(a.device)
    store.event("sysdiag_start", device=dev.spec)
    oid, d = store.next_obs_dir()
    diag = diagnose_cover(dev, store, d, load_dialogs(ws.root), app_id=app.id)
    out = {"run": store.run_id, "device": dev.spec, "obs": oid,
           **{k: v for k, v in diag.items() if not k.startswith("_")}}
    policy = ws.policy()
    fg = dev.foreground()
    fg_after = fg
    if not policy.screenshot_allowed(fg):
        out["screenshot"] = {"status": "withheld", "reason": f"前台 {fg} 不在截图 APP 白名单中"}
    else:
        r = dev.screenshot(d / "screen.png")
        fg_after = dev.foreground()
        if r.ok and (d / "screen.png").exists():
            if not policy.screenshot_allowed(fg_after):
                (d / "screen.png").unlink()
                out["screenshot"] = {"status": "withheld", "reason": f"末查前台 {fg_after} 不在 APP 白名单中，已删除截图"}
            else:
                out["screenshot"] = {"status": "ok", "path": store.rel(d / "screen.png")}
        else:
            out["screenshot"] = {"status": "error", "error_class": r.error_class, "error": r.error}
    out.update(foreground=fg, foreground_after=fg_after)
    if a.dismiss and diag.get("matched"):
        out["dismiss"] = resolve_screen_cover(ws, dev, store, app_id=app.id)
        if out["dismiss"].get("action_required"):
            out.update(action_required=True, effect_unknown=True)
    write_json(d / "observation.json", {k: v for k, v in out.items() if not k.startswith("_")})
    _attach_device_switch(out, dev, store)
    store.event("sysdiag_end", matched=diag.get("matched"), screenshot=out["screenshot"]["status"])
    return out


# 会话头：第一次 observe/act 时写入并固定；之后每次都与它比较，APP 或设备不同就拒绝
SESSION_SCHEMA = 2
# act_request 只记这些字段（白名单）：新加的命令行参数默认不落盘，输入文字只记长度
REQUEST_FIELDS = ("action", "select", "within", "target", "point", "basis", "side_effect", "allow_input", "text_len", "clear",
                  "expect", "expect_text", "timeout", "duration", "interval", "watch", "direction", "authorize",
                  "supervisor", "start", "end", "speed", "capture_transient")


def _session_dir(ws, name: str) -> Path:
    """Resolve a portable, direct-child session identity before any session I/O."""
    if (not name or any(c in '/\\:*?"<>|' or ord(c) < 32 or 127 <= ord(c) <= 159 for c in name)
            or name.endswith((".", " "))):
        raise ValueError("session 名称须为非空单层目录名，不含路径分隔符、控制字符、Windows 保留符号或尾随点/空格")
    path = ws.runs_dir / f"session-{name}"
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError("session 目录不能是符号链接或 junction；请使用原始会话名称")
    if path.resolve().parent != ws.runs_dir.resolve():
        raise ValueError("session 目录必须直接位于配置的 runs 目录下")
    if path.exists() and not path.is_dir():
        raise ValueError("session 路径已存在且不是目录")
    return path


def _session_app(ws, a):
    """Resolve the established session/default app without creating a session or device."""
    identity = trail(_session_dir(ws, a.session))["identity"] or {}
    return ws.app(a.app if a.app is not None else identity.get("app") or "motor_hm")


def _open_session(ws, a):
    """observe/act 的共同入口：取会话、设备、上下文，写入或核对会话头，加载参数。"""
    # 只从既有会话头补 APP 默认值；显式选择仍须通过下面的完整身份核对。
    app = _session_app(ws, a)
    store = _session(ws, a.session)
    dev = ws.device(a.device, state_path=store.dir / "replay_state.json")
    ident = {"app": app.id, "bundle": app.bundle, "device": dev.spec,
             "validation_level": "offline_replay" if dev.kind == "replay" else "real_device"}
    # 会话只从 trail() 读：身份核对（旧格式按第一条 session_facts）、没有会话头的旧会话拒绝续写都在里面
    try:
        tr = trail(store.dir, expect={k: ident[k] for k in IDENTITY_KEYS})
    except SessionMismatch as e:
        store.event("session_mismatch_rejected", diff=e.diff)
        if a.device is None and "device" in e.diff:
            raise SessionMismatch(
                f"{e}（本次未传 --device，当前设备解析自 config.local.json 默认配置 {dev.spec}）",
                e.diff,
            ) from e
        raise
    ctx = RunContext(ws, app, dev, store, ExperienceStore(ws.root, app.id, runs_dir=ws.runs_dir).overlay(), mode="agent")
    _session_params(ws, ctx, store)
    # 动作预算按会话累计：否则每条 act 从 0 计数，max_actions_per_run 永远拦不住
    ctx.actions = tr["actions"]
    if tr["identity"] is None:
        disp = dev.display_info() if hasattr(dev, "display_info") else {}
        store.event("session_open", schema=SESSION_SCHEMA, identity=ident,
                    facts={**ident, "app_version": dev.app_version(app.bundle),
                           "device_form": (disp or {}).get("device_form")})
    return app, store, dev, ctx


def _secret_names(ws) -> set:
    names = {k[len("VPD_SECRET_"):] for k, v in os.environ.items() if k.startswith("VPD_SECRET_") and v}
    for k, raw in (ws.config.get("secrets") or {}).items():
        try:
            if unwrap_secret_value(raw, key=k):
                names.add(k)
        except SecretFormatError:
            continue
    return names


def _session_params(ws, ctx, store) -> None:
    """加载外置密钥引用，仅用于参数和可复用输入分类；不修改或扣留现场证据。"""
    names = _secret_names(ws)
    if names:
        p = Params({n: {"secret": n} for n in names}, ws.config.get("secrets"), store.run_id)
        # 同名环境值与配置值都参与可复用输入分类，避免将外置参数硬编码进生成用例
        p.add_secret_values([v for k, v in os.environ.items() if k.startswith("VPD_SECRET_") and v]
                            + extract_secret_strings(ws.config.get("secrets")))
        ctx.params = p


def cmd_observe(ws: Workspace, a) -> dict:
    validate_keep_awake_min(getattr(a, "keep_awake", None))
    sdir = _session_dir(ws, a.session)
    with session_lock(sdir):
        blocked = append_blocker(trail(sdir))
        if blocked:
            return blocked
        return _cmd_observe(ws, a)


def _cmd_observe(ws: Workspace, a) -> dict:
    keep_awake_min = validate_keep_awake_min(getattr(a, "keep_awake", None))
    app, store, dev, ctx = _open_session(ws, a)
    obs, tree = ctx.observe(a.label or "observe")
    store.event("agent_observe", obs_id=obs["obs_id"], label=a.label or "observe", state=obs["page"]["state"])
    ka = ensure_keep_awake(dev, store, min_minutes=keep_awake_min, source="observe", require_unlocked=True)
    clickable = []
    if tree is not None and tree.status == "ok":
        for n in tree.nodes:
            vis = tree.visibility(n) if (n.visible and n.clickable) else None
            if vis and vis["center"]:  # 中心取可见部分；被列表裁掉的条目不列出
                texts = tree.subtree_texts(n)
                pol = ctx.policy.check_tap(
                    tree, vis["center"], "tree", None, app.states.deny_for_page(obs["page"]),
                    ctx.authorized,
                    confirmation_sources=app.states.confirmation_sources(
                        tree, None, None, obs["page"], obs.get("layout")),
                    layout=obs.get("layout"), foreground=obs.get("foreground"),
                )
                clickable.append({"label": (texts[0] if texts else "")[:30], "type": n.type, "id": n.id or None,
                                  "center": list(vis["center"]),
                                  "visible_fraction": vis["fraction"], "allowed": pol["allowed"], "why": pol["reason"]})
    return _attach_device_switch({"session": store.run_id, "obs_dir": str(store.dir / "obs" / obs["obs_id"]), "observation": obs,
            "ui_alerts": obs.get("ui_alerts"), "clickable": clickable[:40], "keep_awake": ka}, dev, store)


def _last_window(store) -> Optional[list]:
    candidates = [(observation_number(d.name), d) for d in (store.dir / "obs").iterdir()
                  if observation_number(d.name) is not None and not d.is_symlink()
                  and not getattr(d, "is_junction", lambda: False)() and d.is_dir()]
    for _, d in sorted(candidates, reverse=True):
        obs = read_json(d / "observation.json", {})
        win = (obs.get("layout") or {}).get("window_px")
        if win:
            return win
    return None


def _budget_status(ctx, result: dict) -> dict:
    """Project the existing physical-action count; never reset or exempt it."""
    used, maximum = ctx.actions, ctx.policy.max_actions_per_run
    out = {
        "budget": {"used": used, "max": maximum, "remaining": max(0, maximum - used)},
        "budget_meta": {
            "scope": "session",
            "session": ctx.store.run_id,
            "reset_hint": "会话动作预算按 --session 累计单步物理动作；更换新 --session <名称> 或使用 `vpdtest run` 执行独立回归用例可获得独立预算",
        },
    }
    if used >= maximum:
        out["budget_warning"] = f"会话动作预算已用尽（{used}/{maximum}）；本步执行结果见 result"
        out["hint"] = ("先核对当前现场、未完成副作用及人工交接；确认可继续后使用新的 --session <名称> 获得新会话预算。"
                       "上调上限须人工修改 policy；新预算不授予动作权限，也不能解除安全暂停。")
        if result.get("final_status") == "budget_exhausted":
            out["reason"] = "会话动作预算已用尽，后续物理动作已停止；此前已执行部分见 result 与原始事件"
    elif used * 5 >= maximum * 4:
        out["budget_warning"] = f"会话动作预算已使用至少 80%（{used}/{maximum}），剩余 {maximum - used} 个物理动作"
    return out


def _capture_request(a):
    post = getattr(a, "capture_transient", None)
    ready = getattr(a, "capture_ready_timeout", None)
    if post is None:
        if ready is not None:
            raise ValueError("--capture-ready-timeout 须配合 --capture-transient")
        return None
    options = {"post_s": post}
    if ready is not None:
        options["ready_timeout_s"] = ready
        error = transient_options_error({"action": a.action, "capture_transient": options})
        if error:
            raise ValueError(error)
    return options


def cmd_act(ws: Workspace, a) -> dict:
    validate_keep_awake_min(getattr(a, "keep_awake", None))
    sdir = _session_dir(ws, a.session)
    error = swipe_options_error(vars(a))
    if error is None and relative_scope_target(vars(a)) is not None:
        error = swipe_scope_definition_error(vars(a), _session_app(ws, a))
    if error:
        raise ValueError(error)
    _capture_request(a)  # Validate shape/range before opening a device or creating a session.
    with session_lock(sdir):
        blocked = append_blocker(trail(sdir))
        if blocked:
            return blocked
        return _cmd_act(ws, a)


def _cmd_act(ws: Workspace, a) -> dict:
    keep_awake_min = validate_keep_awake_min(getattr(a, "keep_awake", None))
    app, store, dev, ctx = _open_session(ws, a)
    capture = _capture_request(a)
    seq = next_seq(store)
    step_id = a.step_id or f"A{seq}"
    # 先记请求再执行：进程中途被杀时，会话里仍能看到"请求了什么、没有结果"
    # 输入文字不进请求事件（policy 还没检查，可能是误输入的密码），连摘要也不记：只记长度。
    # 允许输入、目标非敏感、且不等于任何已配置密钥时，才在执行记录里保留原文（供复测）
    raw = {"action": a.action, "select": a.select, "within": a.within, "target": a.target, "point": a.point,
           "basis": a.basis, "side_effect": a.side_effect, "allow_input": a.allow_input,
           "text_len": len(a.text) if a.text is not None else None, "clear": a.clear, "expect": a.expect,
           "expect_text": a.expect_text, "timeout": a.timeout, "duration": a.duration,
           "interval": a.interval if a.action == "monitor" else None,
           "watch": dict(kv.split("=", 1) for kv in a.watch or []) if a.action == "monitor" else None,
           "direction": getattr(a, "direction", None), "authorize": sorted(set(a.authorize or [])),
           "start": getattr(a, "start", None), "end": getattr(a, "end", None), "speed": getattr(a, "speed", None),
           "supervisor": bool(a.supervisor),
           "capture_transient": capture}
    request = {k: raw[k] for k in REQUEST_FIELDS if raw.get(k) not in (None, [], False)}
    store.event("act_request", seq=seq, step_id=step_id, request=request)
    try:
        step = _act_step(ctx, store, a, step_id)
        if capture is not None:
            step["capture_transient"] = dict(capture)
    except (ValueError, PermissionError) as e:
        store.event("act_rejected", seq=seq, reason=str(e))
        raise
    try:
        res = Executor(ctx).run_step(step, "session")
    except Exception as e:  # 工具缺陷：保留在会话里，现场状态未知
        store.event("act_error", seq=seq, reason=f"{type(e).__name__}: {e}")
        raise
    first, last = (res.get("attempts") or [{}])[0], (res.get("attempts") or [{}])[-1]
    keep = _input_value_keepable(ctx, step, res)
    rec = {"seq": seq, "ts": now_iso(), "step": _scrub_step(step), "result": _scrub_input(res)}
    append_jsonl(store.dir / "steps.jsonl", {**rec, **({"input_value": a.text} if keep else {})})
    store.event("act_result", seq=seq, outcome=res["outcome"], effect_unknown=effect_unknown(res),
                dispatched=dispatched(res), obs_before=first.get("obs_before"),
                obs_after=res.get("final_obs") or last.get("obs_after"))
    ka = ensure_keep_awake(dev, store, min_minutes=keep_awake_min, source="act", require_unlocked=True)
    diag = diagnose(res)
    # cli 只看顶层 action_required 决定退出码 2：诊断里要求人工接管的，提到顶层
    return _attach_device_switch({"session": store.run_id, "seq": seq, "step_id": step_id, "result": _scrub_input(res),
            "action_status": res.get("final_status") or last.get("status"),
            "dispatched": dispatched(res), "effect_unknown": effect_unknown(res),
            "input_value_recorded": keep if step.get("action") == "input" else None, "diagnosis": diag,
            "keep_awake": ka,
            **_budget_status(ctx, res),
            **({"action_required": (diag or {}).get("action_required") or res["action_required"]}
               if res.get("action_required") or (diag or {}).get("action_required") else {})}, dev, store)


def _act_step(ctx, store, a, step_id: str) -> dict:
    error = swipe_options_error(vars(a)) or swipe_scope_definition_error(vars(a), ctx.app)
    if error:
        raise ValueError(error)
    # task 类沿用任务策略；其他单步授权由人给出，supervised 类仍必须写明在场监护人。
    # act 是一次性进程，没有跨步骤的运动看门狗，停车由监护人或下一条 act（safe_stop 目标）完成
    granted = set(a.authorize or [])
    auth = ctx.policy.check_authorizations(sorted(granted), granted, a.supervisor, {"safe_stop": ["human"]})
    if auth["not_grantable"]:
        raise ValueError(f"不可授权：{auth['not_grantable']}（policy 硬禁止）")
    if auth["missing_supervisor"]:
        raise ValueError(f"{auth['missing_supervisor']} 需要在场监护人：加 --supervisor <姓名/工号>")
    ctx.authorized, ctx.supervisor = ctx.policy.effective_grants(granted), a.supervisor
    store.event("authorization", requested=sorted(granted), granted=sorted(ctx.authorized),
                grant_sources=ctx.policy.grant_sources(ctx.authorized), supervisor=bool(a.supervisor))
    step = {"id": step_id, "action": a.action, "retry": 0, "timeout_s": a.timeout,
            **step_options(a.action, {"expect": a.expect, "expect_text": a.expect_text,
                                     "duration": a.duration, "interval": a.interval,
                                     "watch": dict(kv.split("=", 1) for kv in a.watch or [])})}
    if getattr(a, "direction", None):
        step["direction"] = a.direction
    if a.action == "swipe" and a.within:
        # 在指定容器里滑：弹出的下拉/面板和背后页面都是可滚动容器时，默认会滑到面积最大的那个
        k, _, v = a.within.partition("=")
        step["within"] = {k: v}
    if a.action == "swipe" and getattr(a, "start", None) is not None:
        step.update(relative_swipe_options(vars(a)))
    if a.action == "monitor":
        step["stop_on"] = []
    if a.action in ("tap", "input"):
        given = [x for x in (a.select, a.target, a.point) if x]
        if len(given) != 1:
            raise ValueError("tap/input 需要且只能给一种目标：--select（现场选择器）/ --target（targets.json）/ --point")
        if a.select:
            step["target"] = parse_select(a.select, a.within, a.side_effect, a.allow_input)
            step["revalidate"] = True  # 下发前复核：页面在观察与下发之间变了就不下发
        elif a.point:
            if not a.basis:
                raise ValueError("--point 必须同时给出 --basis（依据，例如截图中看到的文字/图标）")
            win = _last_window(store)
            if not win:
                raise ValueError("--point 需要先在同一 session 内 observe：坐标只对观测时的窗口尺寸有效")
            parts = a.point.split(",")
            if len(parts) != 2 or any(not re.fullmatch(r"[0-9]+", v.strip()) for v in parts):
                raise ValueError("--point 必须是两个非负整数像素 x,y（px，不是比例或vp）")
            step["point"] = [int(v) for v in parts]
            if any(value >= limit for value, limit in zip(step["point"], win)):
                raise ValueError(f"--point {step['point']} 超出观测窗口 {win}（px）；请重新 observe 后定位")
            step["point_window"] = win  # 执行前窗口尺寸若已变化（旋转/折叠/分屏），执行器会丢弃该坐标
            step["target"] = {"label": f"agent:{a.basis}", "strategies": [], "side_effect": a.side_effect}
            if a.allow_input:
                step["target"]["allow_input"] = True
            store.event("agent_proposal", point=step["point"], basis=a.basis, window=win, side_effect=a.side_effect)
        else:
            step["target"] = a.target
        step["text"] = a.text
        if a.clear:
            step["clear"] = True
    return step


def _input_value_keepable(ctx, step: dict, res: dict) -> bool:
    if step.get("action") != "input" or not step.get("text"):
        return False
    _, target = ctx.app.target(step["target"])
    allowed = any((a.get("policy") or {}).get("allowed") for a in res.get("attempts", []))
    # 生成资产时外置参数仍需重新绑定；原文树与事件取证不受此分类影响
    return allowed and not target.get("secret") and not (ctx.params and ctx.params.is_sensitive(step["text"]))


def _scrub_step(step: dict) -> dict:
    return {**step, "text": None, "text_len": len(step["text"])} if step.get("text") else step


def _scrub_input(res: dict) -> dict:
    """执行记录里的 input.ref 是原文（act 没有 ${var:x} 引用）：换成长度。"""
    atts = []
    for a in res.get("attempts", []):
        if (a.get("input") or {}).get("ref") is not None:
            a = {**a, "input": {**a["input"], "ref": None}}
        atts.append(a)
    return {**res, "attempts": atts}


def diagnose(res: dict) -> Optional[dict]:
    """定位/复核失败时给 Agent 的诊断：多匹配的候选、不可见/被裁剪的数量、复核前后的节点。"""
    if res.get("outcome") in PASSED:
        return None
    last = (res.get("attempts") or [{}])[-1]
    st = res.get("final_status") or last.get("status")
    if st in (None, "ok"):
        return None
    out = {"status": st}
    recovery = next((rec for rec in reversed(res.get("recoveries") or [])
                     if rec.get("after_attempt") is not None and rec.get("after_attempt") == last.get("n")
                     and res.get("final_obs")
                     and (rec.get("post") or {}).get("status") == st
                     and (rec.get("post") or {}).get("obs_id") == res.get("final_obs")), None)
    if recovery is not None:
        out.update(post=recovery["post"], obs_id=res["final_obs"],
                   recovery={"action": recovery.get("action"), "after_attempt": recovery["after_attempt"]})
    loc = last.get("locate") or {}
    tries = loc.get("attempts") or []
    if st == "target_ambiguous":
        out["candidates"] = next((t.get("candidates") for t in tries if t.get("status") == "ambiguous"), [])
        out["hint"] = "匹配到多个节点，执行器不挑：用 --within 限定容器/分栏，或改用 id=/xpath= 选择器"
    elif st == "target_partially_visible":
        t = next((t for t in tries if t.get("status") == "partially_visible"), {})
        out.update(visible_fraction=t.get("visible_fraction"), bounds=t.get("bounds"), visible=t.get("visible"),
                   hint="目标只露出一部分（被列表裁剪/遮挡）：先滑动让它完整出现，不点边缘")
    elif st == "target_unresolved":
        out["offscreen"] = sum(t.get("offscreen", 0) for t in tries)
        out["tree_status"] = loc.get("tree_status")
        out["state_before"] = last.get("state_before")
        if last.get("state_before") == "out_of_app" or all(t.get("status") == "skipped_no_tree" for t in tries):
            out["hint"] = "没有被测 APP 的 UI 树（APP 不在前台/被系统弹层遮住）：先 observe 确认前台，必要时 act launch"
        elif out["offscreen"]:
            out["clipped_candidates"] = [c for t in tries for c in t.get("clipped_candidates", [])][:5]
            out["hint"] = "目标被当前窗口/祖先裁剪：先核对同帧截图与裁剪链，确认属于可滚动内容后再滑动，不据此放宽可见性"
        else:
            out["hint"] = ("当前 UI 树里没有：看截图确认文字；地图等自绘区域（XComponent）不在 UI 树里，选择器无法覆盖；"
                           "通知横幅盖住的部分也会从树里消失，几秒后重新 observe 再试。若怀疑资产文字漂移，"
                           "按 references/asset-drift.md 核对稳定身份与父链，再经现有 act 续行并告知测试人；"
                           "不能仅按近似名称替换目标")
    elif st == "target_stale":
        out["revalidate"] = last.get("revalidate")
        out["hint"] = "观察与下发之间页面变了：重新 observe 后再决定"
    elif st == "target_obscured":
        tap = ((last.get("dispatch_recheck") or {}).get("checks") or {}).get("tap") or {}
        out.update(blocker=tap.get("blocker"), expected=tap.get("expected"),
                   obs_id=(last.get("resolved") or {}).get("obs") or res.get("final_obs")
                   or last.get("obs_after") or last.get("obs_before"),
                   hint="当前触摸被覆盖物拦截，未下发：先 observe 核对遮挡节点；仅按已登记流程处理，不穿透覆盖物或盲点")
    elif st == "foreground_changed":
        out["foreground"] = last.get("foreground_check")
        out["hint"] = "当前触摸/输入未下发；可经受控 launch/resume 拉起被测 APP，重新观察后再操作"
    elif st == "policy_denied":
        tap = ((last.get("dispatch_recheck") or {}).get("checks") or {}).get("tap") or {}
        out["policy"] = tap.get("policy") if tap.get("status") == st else (
            last.get("policy") or last.get("policy_context"))
        if ((out["policy"] or {}).get("deny") or {}).get("class") == "no_receiver_at_point":
            out["hint"] = "未找到具体接收节点：核对本次观测的落点、被裁候选与窗口证据；不要改副作用声明或盲点绕过"
        else:
            out["hint"] = ("策略拒发不代表点击成功；查看 policy.reason/deny。无文本的设置控件须用限定当前页面的已登记目标，"
                           "按其副作用授权；不要改用 raw HDC 绕过。")
    elif st == "postcondition_not_met":
        if (last.get("post") or {}).get("status") == st:
            out.setdefault("post", last["post"])
        out["hint"] = "当前可靠观测未达到原业务后置：核对判据和当前现场，不以首次覆盖异常替代最终业务结论"
    elif st in ("state_indeterminate", "screen_locked"):
        gate = (last.get("locate") or {}).get("gate") or last
        out.update(state_check=gate.get("state_check"), foreground_check=gate.get("foreground_check"),
                   action_required=True,
                   hint="本步骤已有或可能有部分下发，后续动作被状态门禁拒绝；请先核对现场再重新 observe"
                   if dispatched(res) else (
                       "查不到锁屏/前台状态，没有发任何手势：先人工确认手机状态（必要时 vpdtest unlock），再重新 observe"
                       if st == "state_indeterminate" else "手机锁屏/熄屏，没有下发：vpdtest unlock 后重新 observe"))
    return out


def cmd_run(ws: Workspace, a) -> dict:
    overlay = ExperienceStore(ws.root, ws.load_case(a.case)["app"], runs_dir=ws.runs_dir).overlay(trial=a.trial) if a.trial else None
    env = dict(kv.split("=", 1) for kv in a.env or [])
    runtime_values = _parse_data_args(getattr(a, "data", None))
    run = run_case(ws, a.case, device_spec=a.device, overlay=overlay, env=env,
                   propose=bool(getattr(a, "propose", False)), authorize=a.authorize,
                   supervisor=a.supervisor, runtime_values=runtime_values,
                   keep_awake_min=getattr(a, "keep_awake", None),
                   restore_screen_off=bool(getattr(a, "restore_keep_awake", True)),
                   dry_run_before_motion=bool(getattr(a, "dry_run_before_motion", False)))
    if a.record_replay:
        case_mod.record_replay(ws, a.case, run)
    return _run_brief(run)


def _suite_child_dir_name(seq: int, cid: str, dev_idx: int, multi_device: bool, scenario: str = "") -> str:
    safe_cid = re.sub(r"[^A-Za-z0-9._-]+", "_", cid).strip("_.") or "case"
    base = f"{seq:02d}_{safe_cid}"
    if scenario:
        safe_sc = re.sub(r"[^A-Za-z0-9._-]+", "_", scenario).strip("_.")
        if safe_sc:
            base = f"{base}__{safe_sc}"
    return f"{base}_d{dev_idx}" if multi_device else base


def _extract_measurements(steps: list) -> list[dict]:
    out: list[dict] = []
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        meas = step.get("measurement")
        if isinstance(meas, dict):
            out.append({
                "step": step.get("step_id") or "",
                "measure": meas.get("name") or meas.get("measure") or "",
                "value": meas.get("value"),
                "raw": meas.get("raw"),
            })
        sub = step.get("sub_steps")
        if isinstance(sub, list) and sub:
            out.extend(_extract_measurements(sub))
    return out


def _run_brief(run: dict) -> dict:
    v = run["verdict"]
    followup = _host_followup(run)
    case_meta = run.get("case") or {}
    measurements = _extract_measurements(run.get("steps") or [])
    return {"run_id": run["run_id"], "case": case_meta["id"], "verdict": v["verdict"], "label": v["label"],
            **({"case_title": case_meta["title"]} if case_meta.get("title") else {}),
            **({"case_spec": case_meta["spec"]} if isinstance(case_meta.get("spec"), dict) else {}),
            **({"measurements": measurements} if measurements else {}),
            **({"host_followup": followup} if followup else {}),
            **({"runtime_data": run["runtime_data"]} if (run.get("runtime_data") or {}).get("values") else {}),
            "action_required": v.get("action_required"), "product_failed": v.get("product_failed"),
            "product_verdict": v.get("product_verdict"), "execution": v.get("execution"),
            "coverage": v.get("coverage"),
            "assertions": project_assertions(run.get("assertions", [])),
            "operation_conditions": _operation_conditions(run.get("steps", []))
                                    + _operation_conditions(run.get("cleanup", []), phase="cleanup"),
            "not_verified": [x["id"] for x in v.get("not_verified") or []], "known_issue": v.get("known_issue"),
            "attribution": v["attribution"], "recovered": v["recovered"], "adapted": v["adapted"],
            "first_anomaly": v["first_anomaly"] and {k: v["first_anomaly"].get(k) for k in ("step", "attempt", "status")},
            # detail 是阻塞条件的结构化清单（env_requirement/preflight）：Agent 按它补参数，不必解析 reason 原文
            "findings": [{k: f.get(k) for k in ("result", "step", "id", "reason", "attribution")}
                         | {k: f[k] for k in ("stage", "error_class", "error", "evidence") if k in f}
                         | ({"detail": f["detail"]} if f.get("detail") else {}) for f in v["findings"]],
            "experience_candidates": run.get("experience_candidates", []),
            **({"experience_error": run["experience_error"]} if run.get("experience_error") else {}),
            "validation_level": run["validation_level"],
            **({"device_switch": run["device_switch"]} if isinstance(run.get("device_switch"), dict) else {}),
            "report": str(Path(run["dir"]) / "report.md"),
            "report_html": str(Path(run["dir"]) / "report.html"),
            **({"verdict_evidence": run["verdict_evidence"]} if run.get("verdict_evidence") else {}),
            **({"keep_awake": run["keep_awake"]} if run.get("keep_awake") is not None else {}),
            **({"metrics": run["metrics"]} if run.get("metrics") else {}),
            "informal": run.get("informal", case_meta.get("status") != "regression"),
            "asset_review": run.get("asset_review")}


def _assertion_followups(run: dict) -> list:
    """Unresolved final-frame text evidence, not a diagnosis or a new oracle."""
    if (run.get("verdict") or {}).get("verdict") != "pending":
        return []
    observations = {s["step_id"]: s["final_obs"] for s in run.get("steps", [])
                    if s.get("step_id") and s.get("outcome") in PASSED and s.get("final_obs")}
    rows = []
    for assertion in run.get("assertions", []):
        at = assertion.get("at")
        evidence = assertion.get("evidence") or {}
        obs = observations.get(at)
        if (assertion.get("applicable") is not True or assertion.get("advisory")
                or not assertion.get("id") or not obs or evidence.get("obs") != obs):
            continue
        kind = assertion.get("type")
        if kind == "target_text_equals":
            if evidence.get("unique_target_text") is not True or assertion.get("result") != "pending":
                continue
        elif kind not in ("text_present", "text_absent", "text_present_any"):
            continue
        if assertion.get("result") == "pending" and assertion.get("observed_holds") is False:
            status = "observation_mismatch"
        elif assertion.get("result") == "undeterminable" and evidence.get("within"):
            status = "scope_undetermined"
        else:
            continue
        rows.append({"id": assertion["id"], "step": at, "status": status, "final_obs": obs})
    return rows


def _host_followup(run: dict) -> Optional[dict]:
    """Read-only host routing, never an action grant or an alternative verdict.

    Bind step failures to their own attempts and assertions to their evaluated frames.
    Composite/recovered/unbound evidence is intentionally not guessed here.
    """
    rows = []
    for step in run.get("steps", []):
        if step.get("outcome") not in ("blocked", "pending", "error", "fail_candidate"):
            continue
        status, obs = step.get("final_status"), step.get("final_obs")
        if status not in ("target_unresolved", "postcondition_not_met") or not obs:
            continue
        last = (step.get("attempts") or [{}])[-1]
        if not last.get("n") or last.get("status") != status or step.get("sub_steps"):
            continue
        # A performed/unknown recovery can own different facts. A proven no-op
        # recovery without a new attempt/post keeps the last attempt binding.
        if any(r.get("after_attempt") == last["n"] and
               (r.get("performed") is not False or r.get("post") or r.get("attempt"))
               for r in step.get("recoveries", [])):
            continue
        source_obs = ((last.get("post") or {}).get("obs_id")
                      if status == "postcondition_not_met" else last.get("obs_before"))
        if source_obs != obs or not step.get("step_id"):
            continue
        rows.append({"step": step["step_id"], "attempt": last["n"], "status": status,
                     "final_obs": obs})
    assertions = _assertion_followups(run)
    if not rows and not assertions:
        return None

    def risk(steps):
        return any(s.get("action_required") or s.get("effect_unknown") or
                   risk(s.get("sub_steps", [])) for s in steps)

    human = bool((run.get("verdict") or {}).get("action_required") or run.get("safety_hold") or
                 risk(run.get("steps", []) + run.get("cleanup", [])))
    return {"run_id": run["run_id"], "steps": rows,
            **({"assertions": assertions} if assertions else {}),
            "next": "inspect" if human else "observe_only", "requires_human": human,
            "guide": "references/asset-drift.md", "read_only": True,
            "action_authorized": False, "run_budget_inherited": False,
            "notification_destination": "existing_authorized_task_channel",
            "note": "先检查完整运行与当前现场；原结论不变。工作机只通过 Issue 必要文字交接。"
                    "新 session 不继承原 run 预算；未核清累计动作与未解风险时不得物理续行。"}


def _operation_conditions(steps: list, phase: str = "steps") -> list:
    """只读投影操作选支证据；不从结果反推条件或重新判定适用性。"""
    rows = []
    for step in steps:
        if step.get("condition") is not None:
            rows.append({"step": step.get("step_id"), "phase": phase, "outcome": step.get("outcome"),
                         "condition": step["condition"]})
        rows.extend(_operation_conditions(step.get("sub_steps", []), phase=phase))
    return rows


def _suite_counts(rows: list, not_run: list) -> dict:
    counts = {"passed": 0, "failed": 0, "error": 0, "blocked": 0, "pending": 0, "not_applicable": 0, "not_run": len(not_run)}
    for r in rows:
        v = r.get("verdict")
        if v in counts:
            counts[v] += 1
        else:
            counts["pending"] += 1
    return counts


def _suite_evidence(rows: list) -> list[dict]:
    out = []
    for r in rows:
        rid = r.get("run_id") or ""
        run_rel = r.get("run_rel") or ""
        cid = r.get("case") or ""
        ev_list = r.get("verdict_evidence") or []
        lead = next((e for e in ev_list if e.get("screenshot_status") == "ok" and e.get("screenshot")),
                    ev_list[0] if ev_list else None)
        if not lead:
            continue
        item = dict(lead)
        item["role"] = f"{cid} ({r.get('verdict')})"
        item["result"] = r.get("verdict") or lead.get("result")
        if item.get("screenshot"):
            if isinstance(run_rel, str) and run_rel.startswith("cases/"):
                item["screenshot"] = f"{run_rel}/{item['screenshot']}"
            elif rid:
                item["screenshot"] = f"../{rid}/{item['screenshot']}"
        out.append(item)
    return out


def _write_suite_reports(sstore: RunStore, summary: dict) -> dict:
    summary_path = sstore.dir / "suite_summary.json"
    md_path = sstore.dir / "report.md"
    html_path = sstore.dir / "report.html"
    write_json(summary_path, summary)
    md_path.write_text(render_suite(summary), encoding="utf-8")
    html_path.write_text(render_suite_html(summary, sstore.dir), encoding="utf-8")
    return {
        "summary_json": str(summary_path),
        "report": str(md_path),
        "report_html": str(html_path),
    }


def cmd_suite(ws: Workspace, a) -> dict:
    keep_awake_min = validate_keep_awake_min(getattr(a, "keep_awake", None))
    restore_ka = bool(getattr(a, "restore_keep_awake", True))
    suite_data = _parse_data_args(getattr(a, "data", None))
    suite = ws.load_suite(a.suite)
    raw_devices = a.device or [None]
    devices: list[str] = []
    device_switches: list[dict] = []
    for raw_dev in raw_devices:
        resolved_dev, dev_sw = ws.resolve_device_spec(raw_dev)
        devices.append(resolved_dev)
        if isinstance(dev_sw, dict):
            device_switches.append(dev_sw)
    case_ids = [e["id"] if isinstance(e, dict) else e for e in suite["cases"]]
    case_mod.preflight_batch(ws, case_ids)  # 全成员先过闸，不能前几条已执行后才拒绝
    loaded_cases = [ws.load_case(cid) for cid in dict.fromkeys(case_ids)]
    loaded_by_id = {c["id"]: c for c in loaded_cases}
    union_declared: set[str] = set()
    for cdef in loaded_cases:
        union_declared.update(runtime_data.declarations(cdef).keys())
    unknown_suite = sorted(set(suite_data) - union_declared)
    if unknown_suite:
        raise ValueError(f"套件 {a.suite} 中没有任何用例声明运行参数：{', '.join(unknown_suite)}")
    entry_plans: list[tuple[str, str, dict, Optional[dict], Optional[str]]] = []
    required_slots = 0
    missing_required_slots = 0
    for entry in suite["cases"]:
        cid = entry["id"] if isinstance(entry, dict) else entry
        scenario = entry.get("scenario", "") if isinstance(entry, dict) else ""
        if not isinstance(scenario, str):
            raise ValueError(f"用例 {cid} 的 scenario 须为字符串")
        scenario = scenario.strip()
        env = entry.get("env", {}) if isinstance(entry, dict) else {}
        entry_data = entry.get("data") if isinstance(entry, dict) else None
        cdef = loaded_by_id[cid]
        has_req = bool(set(runtime_data.declarations(cdef)) - set(runtime_data.defaults(cdef)))
        if has_req:
            required_slots += 1
        try:
            resolved_data, miss_msg = runtime_data.prepare_suite_entry(cdef, suite_data, entry_data)
        except ValueError as exc:
            raise ValueError(f"用例 {cid} 运行参数无效：{exc}") from exc
        if has_req and miss_msg is not None:
            missing_required_slots += 1
        entry_plans.append((cid, scenario, env, resolved_data, miss_msg))
    if required_slots > 0 and missing_required_slots == required_slots:
        first_cid, _, _, _, first_miss = next(x for x in entry_plans if x[4] is not None)
        raise ValueError(f"用例 {first_cid} 运行参数无效：{first_miss}（套件中所有需参用例均缺参数，请通过 --data 提供）")
    # 用例集进度写在自己的 events.jsonl（runs/suite-*），每条子用例集中归档在 runs/suite-*/cases/<01_CID>/
    t_suite_start = time.monotonic()
    started = now_iso()
    sstore = RunStore(ws.runs_dir, kind="suite")
    suite_cases_dir = sstore.dir / "cases"
    sstore.event("suite_start", suite=a.suite, total=len(entry_plans) * len(devices),
                 cases=case_ids, devices=devices)
    if device_switches:
        sstore.event("device_auto_switched", switches=device_switches)
    rows = []
    multi_device = len(devices) > 1
    plan = [(dev_idx, dev, item) for dev_idx, dev in enumerate(devices, 1) for item in entry_plans]
    applied_ka: dict[str, tuple[Optional[str], dict]] = {}
    suite_ka: Optional[dict] = None
    halted_action_required = None
    halted_suite_info: Optional[dict] = None
    halted_devices: dict[str, dict] = {}
    deferred_handovers: list[dict] = []
    device_streak: dict[str, int] = {}
    global_tool_streak = 0
    global_tool_devices: set[str] = set()
    not_run: list = []

    def _dev_key(d: Optional[str]) -> str:
        return d or ws.config.get("device") or "default"

    try:
        for index, (dev_idx, dev, (cid, scenario, env, resolved_data, miss_msg)) in enumerate(plan):
            device_key = _dev_key(dev)
            if device_key in halted_devices:
                not_run.append({"case": cid, "device": dev, **({"scenario": scenario} if scenario else {})})
                continue
            if miss_msg is not None:
                cdef = loaded_by_id.get(cid) or {}
                sstore.event("case_start", case=cid, device=dev, index=len(rows) + 1,
                             **({"scenario": scenario} if scenario else {}))
                row = {
                    "case": cid,
                    **({"scenario": scenario} if scenario else {}),
                    "case_title": cdef.get("title") or "",
                    "case_spec": build_case_spec_dict(cdef) if cdef else None,
                    "run_id": None,
                    "run_rel": None,
                    "device": dev or ws.config.get("device"),
                    "verdict": "blocked",
                    "product_verdict": "pending",
                    "product_failed": False,
                    "attribution": "environment",
                    "reason": miss_msg,
                    "action_required": None,
                    "verdict_evidence": [],
                }
                sstore.event("case_done", case=cid, device=dev, run_id=None, verdict="blocked",
                             **({"scenario": scenario} if scenario else {}))
                rows.append(row)
                continue
            seq = len(rows) + 1
            child_dir_name = _suite_child_dir_name(seq, cid, dev_idx, multi_device, scenario)
            sstore.event("case_start", case=cid, device=dev, index=seq,
                         **({"scenario": scenario} if scenario else {}))
            # 授权与 run 同一语义：run_case 只授予用例自己申请的部分，监护人缺失时该用例阻塞
            raw_run = run_case(ws, cid, device_spec=dev, env=env,
                               run_id=child_dir_name, runs_dir=suite_cases_dir,
                               propose=bool(getattr(a, "propose", False)), authorize=a.authorize,
                               supervisor=a.supervisor, require_asset_review=True,
                               runtime_values=resolved_data or {},
                               keep_awake_min=keep_awake_min, restore_screen_off=False)
            raw_verdict = raw_run.get("verdict") if isinstance(raw_run.get("verdict"), dict) else {}
            halt = classify_suite_halt(
                raw_verdict,
                safety_hold=bool(raw_run.get("safety_hold")),
                safety_active=bool(raw_run.get("safety_hold") or raw_run.get("safety_stops")),
            )
            row = _run_brief(raw_run)
            if scenario:
                row["scenario"] = scenario
            row["run_rel"] = f"cases/{child_dir_name}"
            row["run_id"] = f"{sstore.run_id}/cases/{child_dir_name}"
            row["device"] = dev or ws.config.get("device")
            ka = row.get("keep_awake")
            if isinstance(ka, dict):
                if suite_ka is None or (len(applied_ka) == 0 and ka.get("applied")):
                    suite_ka = dict(ka)
                if ka.get("applied") and device_key not in applied_ka:
                    applied_ka[device_key] = (dev, ka)
            sstore.event("case_done", case=cid, device=dev, run_id=row["run_id"], verdict=row["verdict"],
                         **({"scenario": scenario} if scenario else {}))
            rows.append(row)

            scope = halt["halt_scope"]
            if scope == "fatal_suite":
                halted_action_required = row.get("action_required") or halt.get("action_required") or (
                    f"套件因 {halt['reason_code']} 提前暂停，需人工接管"
                )
                halted_suite_info = {
                    "status": "halted_suite",
                    "halt_scope": "fatal_suite",
                    "reason_code": halt["reason_code"],
                    "trigger_run_id": row["run_id"],
                    "trigger_case": cid,
                    "trigger_device": row["device"],
                    "summary": halted_action_required,
                }
                not_run.extend({"case": p_cid, "device": d, **({"scenario": p_sc} if p_sc else {})}
                               for _, d, (p_cid, p_sc, _, _, _) in plan[index + 1:] if _dev_key(d) not in halted_devices)
                break

            if scope == "fatal_device":
                dev_msg = row.get("action_required") or halt.get("action_required") or (
                    f"设备 {device_key} 发生 {halt['reason_code']}，已熔断该设备后续用例"
                )
                halted_devices[device_key] = {
                    "device": row["device"] or device_key,
                    "reason_code": halt["reason_code"],
                    "trigger_run_id": row["run_id"],
                    "trigger_case": cid,
                    "action_required": dev_msg,
                }
                if halted_action_required is None:
                    halted_action_required = dev_msg
                if raw_verdict.get("attribution") != "tool":
                    global_tool_streak = 0
                    global_tool_devices.clear()
                continue

            if scope == "case_isolated":
                deferred_handovers.append({
                    "case": cid,
                    "device": row["device"],
                    "run_id": row["run_id"],
                    "run_rel": row["run_rel"],
                    "verdict": row["verdict"],
                    "halt_scope": "case_isolated",
                    "reason_code": halt["reason_code"],
                    "alert_kind": halt.get("alert_kind"),
                    "error_class": halt.get("error_class"),
                    "source_step": halt.get("source_step"),
                    "action_required": row.get("action_required") or halt.get("action_required"),
                })

            if is_non_product_failure(raw_verdict, halt):
                device_streak[device_key] = device_streak.get(device_key, 0) + 1
                if raw_verdict.get("attribution") == "tool":
                    global_tool_streak += 1
                    global_tool_devices.add(device_key)
                else:
                    global_tool_streak = 0
                    global_tool_devices.clear()

                if global_tool_streak >= DEFAULT_CONSECUTIVE_ERROR_LIMIT and len(global_tool_devices) >= 2:
                    halted_action_required = row.get("action_required") or (
                        f"跨设备连续 {global_tool_streak} 条用例发生工具故障，已熔断后续套件用例"
                    )
                    halted_suite_info = {
                        "status": "halted_suite",
                        "halt_scope": "fatal_suite",
                        "reason_code": "consecutive_tool_failures",
                        "trigger_run_id": row["run_id"],
                        "trigger_case": cid,
                        "trigger_device": row["device"],
                        "summary": halted_action_required,
                    }
                    not_run.extend({"case": p_cid, "device": d, **({"scenario": p_sc} if p_sc else {})}
                                   for _, d, (p_cid, p_sc, _, _, _) in plan[index + 1:] if _dev_key(d) not in halted_devices)
                    break

                if device_streak[device_key] >= DEFAULT_CONSECUTIVE_ERROR_LIMIT:
                    dev_msg = row.get("action_required") or (
                        f"设备 {device_key} 连续 {device_streak[device_key]} 条用例发生非产品故障，已熔断该设备后续用例"
                    )
                    halted_devices[device_key] = {
                        "device": row["device"] or device_key,
                        "reason_code": "consecutive_non_product_failures",
                        "trigger_run_id": row["run_id"],
                        "trigger_case": cid,
                        "action_required": dev_msg,
                    }
                    if halted_action_required is None:
                        halted_action_required = dev_msg
            else:
                device_streak[device_key] = 0
                global_tool_streak = 0
                global_tool_devices.clear()
    finally:
        if isinstance(suite_ka, dict) and len(applied_ka) > 1:
            suite_ka["applied_by_device"] = {k: rec for k, (_, rec) in applied_ka.items()}
        if restore_ka and applied_ka:
            restores = {}
            for device_key, (raw_dev, rec) in applied_ka.items():
                try:
                    restores[device_key] = restore_keep_awake(ws.device(raw_dev), sstore, rec, source="suite")
                except Exception as exc:
                    restores[device_key] = {"status": "error", "restored": False, "error": str(exc)}
            if isinstance(suite_ka, dict):
                suite_ka["restore"] = restores

    halted_devices_list = list(halted_devices.values())
    suite_action_required: Optional[dict] = None
    if halted_suite_info is not None:
        suite_action_required = halted_suite_info
    elif halted_devices_list:
        lead_dev = halted_devices_list[0]
        suite_action_required = {
            "status": "halted_device",
            "halt_scope": "fatal_device",
            "reason_code": lead_dev["reason_code"],
            "trigger_run_id": lead_dev["trigger_run_id"],
            "trigger_case": lead_dev["trigger_case"],
            "trigger_device": lead_dev["device"],
            "halted_count": len(halted_devices_list),
            "summary": halted_action_required,
        }
    elif deferred_handovers:
        suite_action_required = {
            "status": "deferred",
            "halt_scope": "case_isolated",
            "reason_code": "deferred_handovers",
            "count": len(deferred_handovers),
            "summary": f"共 {len(deferred_handovers)} 条独立用例记录人工核对项，其余独立用例已继续执行",
        }

    completed = halted_suite_info is None and not halted_devices_list
    counts = _suite_counts(rows, not_run)
    suite_ev = _suite_evidence(rows)
    total_ms = int(round((time.monotonic() - t_suite_start) * 1000.0))
    metrics = {
        "schema_version": 1,
        "total_ms": total_ms,
        "cases_total": len(plan),
        "cases_executed": len(rows),
        "cases_not_run": len(not_run),
        "verdict_evidence_count": len(suite_ev),
        "verdict_screenshots_ok": sum(1 for e in suite_ev if e.get("screenshot_status") == "ok"),
    }
    extra_fields = {
        **({"keep_awake": suite_ka} if suite_ka is not None else {}),
        **({"device_switches": device_switches} if device_switches else {}),
        **({"action_required": halted_action_required} if halted_action_required else {}),
        **({"deferred_handovers": deferred_handovers} if deferred_handovers else {}),
        **({"halted_devices": halted_devices_list} if halted_devices_list else {}),
        **({"suite_action_required": suite_action_required} if suite_action_required is not None else {}),
    }
    summary = {
        "suite": a.suite,
        "suite_run": sstore.run_id,
        "started": started,
        "finished": now_iso(),
        "completed": completed,
        "counts": counts,
        "results": rows,
        "not_run": not_run,
        "verdict_evidence": suite_ev,
        "metrics": metrics,
        **extra_fields,
    }
    handoffs = human_handoff_mod.register_handoffs(ws.runs_dir, "suite", summary, [summary, *rows])
    if handoffs:
        summary["human_handoffs"] = handoffs
    paths = _write_suite_reports(sstore, summary)
    sstore.event(
        "suite_end",
        verdicts=[r["verdict"] for r in rows],
        completed=completed,
        not_run=not_run,
        **({"action_required": halted_action_required} if halted_action_required else {}),
        **({"halt_scope": suite_action_required["halt_scope"], "reason_code": suite_action_required["reason_code"]}
           if suite_action_required is not None else {}),
        **({"deferred_handovers": [{k: d[k] for k in ("case", "device", "run_id", "reason_code")} for d in deferred_handovers]}
           if deferred_handovers else {}),
        **({"halted_devices": halted_devices_list} if halted_devices_list else {}),
    )
    out = {
        "suite": a.suite,
        "suite_run": sstore.run_id,
        "results": rows,
        "completed": completed,
        "not_run": not_run,
        "counts": counts,
        "metrics": metrics,
        **paths,
        **extra_fields,
        **({"human_handoffs": handoffs} if handoffs else {}),
    }
    return out


def cmd_explore(ws: Workspace, a) -> dict:
    exp = explore(ws, a.app, a.start, a.device, a.budget, a.goal or "", a.prefer,
                  keep_awake_min=getattr(a, "keep_awake", None),
                  restore_screen_off=bool(getattr(a, "restore_keep_awake", True)))
    return {"run_id": exp["run_id"], "verdict": (exp.get("verdict") or {}).get("verdict"),
            "label": (exp.get("verdict") or {}).get("label"),
            "exit": exp["exit"], "coverage": exp["coverage"],
            **({"action_required": exp["action_required"]} if exp.get("action_required") else {}),
            "transitions": [{k: t[k] for k in ("id", "from", "label", "to", "to_declared")} for t in exp["transitions"]],
            "skipped": len(exp["skipped"]), "anomalies": exp["anomalies"],
            "verdict_evidence": exp.get("verdict_evidence") or [],
            **({"keep_awake": exp["keep_awake"]} if exp.get("keep_awake") is not None else {}),
            **({"metrics": exp["metrics"]} if exp.get("metrics") else {}),
            "report": str(Path(exp["dir"]) / "report.md"),
            "report_html": str(Path(exp["dir"]) / "report.html")}


def cmd_case(ws: Workspace, a) -> dict:
    if a.case_cmd in ("from-session", "from-exploration"):
        # Reject unusable identities before loading dependencies, sources or taking locks.
        case_mod.validate_case_id(a.new_id)
    if a.case_cmd == "inspect-scope":
        return scope_inspection_mod.inspect_saved_scope(
            ws.app("qiankun_hm"), scope_inspection_mod.read_scope_input(a.input), a.evidence_dir, a.obs_id
        )
    if a.case_cmd == "instantiate":
        app = ws.app("qiankun_hm")
        case = build_case(app, read_json(a.input))
        knowledge, policy = KnowledgeStore(ws.root), ws.policy()
        issues = case_mod.lint(case, app, knowledge, policy, runs_dir=ws.runs_dir)
        review = case_mod.review_status(ws, case, knowledge, app, policy)
        result = {"mode": "preview", "case": case,
                  "hash": case_mod.content_hash(case),
                  "deps": case_mod.dependency_hash(case, app, knowledge),
                  "issues": issues,
                  "asset_review": {k: review[k] for k in ("required", "valid", "state", "current")},
                  "note": "来源登记不认证外部真值；生成不确认 Oracle、不审批、不晋级，也不运行设备"}
        if a.write:
            if issues:
                raise ValueError(f"冻结实例 lint 未通过，未创建用例：{issues}")
            path = ws.case_path(case["id"])
            write_json(path, case, exclusive=True)
            result.update(mode="created", path=str(path))
        return result
    if a.case_cmd == "revoke-review":
        case = case_mod.revoke_review(ws, a.case, a.reviewer, a.basis)
        return {"case": a.case, "status": case.get("status"),
                "asset_review": {"required": True, "valid": False, "state": "revoked",
                                 "revocation": case["asset_review"]["revocation"]}}
    if a.case_cmd == "readiness":
        return readiness(ws, a.cases, to=a.to, reviewer=a.reviewer,
                         allow_offline=a.allow_offline, known_issue=a.known_issue,
                         role=a.role)
    kn = KnowledgeStore(ws.root)
    if a.case_cmd == "review":
        case = ws.load_case(a.case)
        return {"case": a.case, "status": case.get("status"), "asset_review": case_mod.review_status(ws, case, kn)}
    if a.case_cmd == "review-route":
        case = ws.load_case(a.case)
        return {"case": a.case, **route(ws, case, kn.snapshot(), ws.app(case["app"]), ws.policy(), a.evidence_run)}
    if a.case_cmd == "approve":
        case = case_mod.approve(ws, a.case, kn, a.reviewer, a.basis, review_kind=a.review_kind,
                                evidence_run=a.evidence_run, independent_ref=a.independent_ref)
        return {"case": a.case, "status": case.get("status"), "asset_review": case_mod.review_status(ws, case, kn)}
    if a.case_cmd == "lint":
        case = ws.load_case(a.case)
        return {"case": a.case, "status": case.get("status"), "hash": case_mod.content_hash(case),
                "issues": case_mod.lint(case, ws.app(case["app"]), kn, ws.policy(), runs_dir=ws.runs_dir),
                "asset_review": case_mod.review_status(ws, case, kn)}
    if a.case_cmd == "from-exploration":
        exp = case_mod.load_exploration(ws, a.run)
        case = case_mod.from_exploration(exp, a.transitions, a.new_id, exp["app"])
        if ws.case_path(a.new_id).exists():
            raise FileExistsError(f"用例 {a.new_id} 已存在")
        write_json(ws.case_path(a.new_id), case, exclusive=True)
        return {"case": a.new_id, "path": str(ws.case_path(a.new_id)),
                "issues": case_mod.lint(case, ws.app(case["app"]), kn, ws.policy(), runs_dir=ws.runs_dir)}
    if a.case_cmd == "from-session":
        sdir = _session_dir(ws, a.session)
        if not (sdir / "events.jsonl").exists():
            raise FileNotFoundError(f"没有会话 {sdir}")
        if ws.case_path(a.new_id).exists():
            raise FileExistsError(f"用例 {a.new_id} 已存在")
        # 读会话记录要持会话锁：会话进行中生成用例不能读到写了一半的记录（与 observe/act 同一互斥）
        with session_lock(sdir):
            case = from_session(sdir, a.new_id, ws.app(a.app), a.goal, a.drop, a.title, knowledge=kn)
        write_json(ws.case_path(a.new_id), case, exclusive=True)
        src = case["sources"][0]
        return {"case": a.new_id, "path": str(ws.case_path(a.new_id)), "steps": len(case["steps"]),
                "excluded": src["excluded"], "rejected": len(src["rejected"]), "incomplete": src["incomplete"],
                "issues": case_mod.lint(case, ws.app(case["app"]), kn, ws.policy(), runs_dir=ws.runs_dir),
                "next": "补齐 purpose / preconditions / assertions（oracle_refs 须独立于本会话）/ cleanup / knowledge_used 后 case lint"}
    if a.case_cmd == "promote":
        case = case_mod.promote(
            ws, a.case, a.to, kn, a.reviewer, a.allow_offline, a.known_issue,
            human_verified=bool(getattr(a, "human_verified", False)),
            basis=getattr(a, "basis", None),
        )
        return {"case": a.case, "status": case["status"], "product_status": case.get("product_status"),
                "history": case["history"][-1]}
    if a.case_cmd == "recover-known-failure":
        case = case_mod.recover_known_failure(
            ws, a.case, kn, reviewer=a.reviewer, basis=a.basis, allow_offline=a.allow_offline,
        )
        return {"case": a.case, "status": case["status"], "product_status": case.get("product_status"),
                "history": case["history"][-1]}
    raise ValueError(a.case_cmd)


def cmd_session(ws: Workspace, a) -> dict:
    sdir = _session_dir(ws, a.session)
    if not (sdir / "events.jsonl").exists():
        raise FileNotFoundError(f"没有会话 {sdir}")
    tr = trail(sdir)
    base = summarize(tr)
    facts = next((it.get("facts") for it in tr.get("items") or [] if it.get("kind") == "facts" and isinstance(it.get("facts"), dict)), None)
    if facts is None and isinstance(base.get("identity"), dict):
        facts = {"app": base["identity"].get("app")}
    kn = KnowledgeStore(ws.root, facts=facts).snapshot()
    goal = getattr(a, "goal", None)
    ev = collect_session_evidence(tr, sdir, knowledge=kn, goal=goal or "")
    out = {
        **base,
        "verdict": ev["verdict"],
        "label": ev["label"],
        "product_verdict": ev["product_verdict"],
        "product_failed": ev["product_failed"],
        "attribution": ev["attribution"],
        "counts": ev["counts"],
        "trail": ev["trail"],
        "ui_alerts": ev["ui_alerts"],
        "invariant_violations": ev["invariant_violations"],
        "verdict_evidence": ev["verdict_evidence"],
        "metrics": ev["metrics"],
    }
    if goal:
        out["goal"] = goal
    # 截断尾行会话保持只读核验，避免破坏现场；健康会话默认产出双态探索报告
    if not tr.get("truncated_tail") and not getattr(a, "no_report", False):
        md_path = sdir / "report.md"
        html_path = sdir / "report.html"
        json_path = sdir / "session_report.json"
        write_json(json_path, out)
        md_path.write_text(render_session(out), encoding="utf-8")
        html_path.write_text(render_session_html(out, sdir), encoding="utf-8")
        out["report"] = str(md_path)
        out["report_html"] = str(html_path)
    return out


def cmd_knowledge(ws: Workspace, a) -> dict:
    kn = KnowledgeStore(ws.root)
    if a.k_cmd == "search":
        facts = dict(kv.split("=", 1) for kv in a.env or [])
        for k in ("app_version", "device_form"):
            if getattr(a, k, None):
                facts[k] = getattr(a, k)
        if a.device:  # 只读查询：版本与屏幕形态，不发任何输入；实测值优先于声明
            app = ws.app(a.app)
            dev = ws.device(a.device)
            measured = {"app_version": dev.app_version(app.bundle),
                        "device_form": (dev.display_info() or {}).get("device_form")}
            facts.update({k: v for k, v in measured.items() if v})
        return search_mod.search(ws, " ".join(a.query), a.app, a.role, facts, a.limit)
    if a.k_cmd == "list":
        return {"items": [{k: i.get(k) for k in ("id", "kind", "subject", "status", "statement")} for i in kn.items()],
                "conflicts": kn.conflicts()}
    if a.k_cmd == "show":
        return kn.get(a.id) or {"error": f"没有 {a.id}"}
    if a.k_cmd == "add":
        return kn.add(read_json(a.file))
    if a.k_cmd == "confirm":
        references = case_mod.knowledge_references(ws, a.id)
        return {**kn.confirm(a.id, a.reviewer, a.basis), "references": references}
    if a.k_cmd == "resolve":
        return kn.resolve(a.subject, a.keep, a.reviewer, a.reason)
    if a.k_cmd == "import-repo":
        repo = Path(a.repo).resolve()
        out = ws.root / "knowledge" / "repo_selectors" / f"{a.var}.json"
        return import_repo_selectors(repo / a.file, a.var, out, repo)
    raise ValueError(a.k_cmd)


def cmd_experience(ws: Workspace, a) -> dict:
    xs = ExperienceStore(ws.root, a.app, runs_dir=ws.runs_dir)
    if a.x_cmd == "list":
        return {"active": xs.active(), "items": [{k: i.get(k) for k in ("id", "kind", "status", "description", "change")}
                                                 for i in xs.items()]}
    if a.x_cmd == "validate":
        cases = a.cases or [c if isinstance(c, str) else c["id"] for c in ws.load_suite(a.suite)["cases"]]

        case_mod.preflight_batch(ws, cases)

        def one(cid, dev, overlay):
            return run_case(ws, cid, device_spec=dev, overlay=overlay, propose=False, require_asset_review=True)
        return xs.validate(a.id, cases, a.device, one)
    if a.x_cmd == "adopt":
        return xs.adopt(a.id, a.reviewer)
    if a.x_cmd == "rollback":
        return xs.rollback(a.to_version, a.reason)
    if a.x_cmd == "ledger":
        return {"ledger": xs.ledger()}
    raise ValueError(a.x_cmd)


def cmd_console(ws: Workspace, a) -> dict:
    """阻塞运行；启动后先打印一行 {"console": url}，退出时再输出汇总。

    控制台的手动操作是人工旁路，不经过 Dispatcher / policy / 授权 / 证据链（见 console/control.py）。
    它写独立的 kind="console" 运行目录，console_input 事件不与 Agent 的 act 判定混在同一条用例里。
    Agent 的设备动作只能走 act/run/explore。"""
    import json as _json
    import sys

    from .console.server import Console, is_loopback, serve
    if not is_loopback(a.host):  # 先校验，避免连上设备、起了帧流才报错
        raise ValueError(f"控制台只允许绑定 127.0.0.1 或 localhost，拒绝 {a.host}")
    raw_spec = None if a.no_device else (a.device or ws.config.get("device"))
    if raw_spec and raw_spec.startswith("replay:"):
        raise ValueError("控制台不支持回放设备 replay:<world>；回放 world 请用 run/observe")
    store = RunStore(ws.runs_dir, kind="console")
    device = None
    if not a.no_device:
        if raw_spec is not None:
            device = ws.device(a.device if hasattr(ws, "resolve_device_spec") else raw_spec)
        elif hasattr(ws, "resolve_device_spec"):
            online = list_online_devices("hdc")
            if online is not None and len(online) == 1:
                device = ws.device(None)
    resolved_spec = getattr(device, "spec", None) if device is not None else None
    device_switch = getattr(device, "device_switch", None) if device is not None else None
    if isinstance(device_switch, dict):
        store.event("device_auto_switched", **device_switch)
    if device is not None and not callable(getattr(device, "snapshot", None)):
        raise ValueError(f"设备后端 {getattr(device, 'kind', resolved_spec or raw_spec)} 未提供 snapshot 能力，无法接入控制台")
    if device is not None and not getattr(device, "serial", None):
        raise ValueError(f"设备后端 {getattr(device, 'kind', resolved_spec or raw_spec)} 未检测到在线设备")
    console = Console(device, store, ws.runs_dir, source=a.source, allow_input=not a.view_only,
                      max_fps=a.max_fps, keep_awake_min=a.keep_awake)

    def ready(url, port):
        print(_json.dumps({"console": url, "port": port, "device": resolved_spec, "input": console.allow_input,
                           **({"device_switch": device_switch} if isinstance(device_switch, dict) else {}),
                           "note": "URL 含访问 token，只在本机浏览器打开，不要外传"}, ensure_ascii=False), flush=True)
        sys.stdout.flush()

    return serve(console, a.host, a.port, a.duration, on_ready=ready)


def cmd_template_crop(ws: Workspace, a) -> dict:
    obs_dir = Path(a.obs_dir)
    shot = obs_dir / "screen.png"
    out = ws.app(a.app).dir / "templates" / f"{a.name}.png"
    crop(shot, [int(v) for v in a.bounds.split(",")], out)
    return {"template": str(out), "source": str(shot), "bounds": a.bounds,
            "next": "在 targets.json 中为目标追加 {kind: template, file: templates/<name>.png, source: <obs>} 并评审"}
