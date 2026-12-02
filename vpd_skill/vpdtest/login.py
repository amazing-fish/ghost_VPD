"""可复用的快速原子登录能力（支持 qiankun_hm / motor_hm）。

将多步手动 act 登录收敛为单次受控命令（理解界面后目标 <=10s 完成）：
- 所有物理动作经 Dispatcher 下发，保留锁屏/前台复核、遮挡校验、policy 门禁与事件审计；
- 凭据仅接受环境变量/本地配置键名（默认 QIANKUN_PHONE / QIANKUN_PASSWORD 或 MOTOR_PHONE / MOTOR_PASSWORD），
  兼容标量与 {"value": "..."} 形态，严禁明文入参或落盘；已登录态零凭据读取；
- 中间表单流转跳过截图（screenshot=False）以压缩 HDC I/O，仅在终态或人工接管时采证；
- 遇密码保险箱「手动输入」优先关闭再输入（避免清空已填账号），遇 SelectOverlay / SheetWrapper 遮挡
  受控 back 一次重试；仅在存在输入法或提交按钮被遮挡时发 back 收起键盘，避免误关华为账号 Sheet；
- 命中短信验证码、安全码、异常弹窗或状态不确定时立即原地停下返回 action_required=True，绝不 stop_app 清现场。
"""
from __future__ import annotations

import time
from typing import Optional

from .capability_runtime import (
    CapabilityRuntime,
    classify_motor_screen,
    classify_qiankun_screen,
    hit_node,
    needs_human,
    resolve_secret,
    resolve_target,
    validate_secret_key,
    validate_timeout,
    visible_texts,
)
from .observe import RunStore
from .util import SecretFormatError
from .workspace import RunContext

_DISMISSIBLE_INPUT_OVERLAY_TYPES = frozenset({"SelectOverlay", "SheetWrapper"})
_IME_BUNDLE_HINTS = ("inputmethod", "keyboard", "celia.input")

_LOGIN_PROFILES = {
    "qiankun_hm": {
        "account_secret": "QIANKUN_PHONE",
        "password_secret": "QIANKUN_PASSWORD",
        "classify": classify_qiankun_screen,
        "tab_my": None,
        "login_register": "qk_login_register",
        "account_select_other": None,
        "other_method": "qk_login_other_method",
        "pwd_login": "qk_pwd_login",
        "number_input": "qk_number_input",
        "pwd_input": "qk_pwd_input",
        "manual_btn": "qk_manual_btn",
        "protocol_unchecked": "qk_protocol_unchecked",
        "login_btn": "qk_login_btn",
    },
    "motor_hm": {
        "account_secret": "MOTOR_PHONE",
        "password_secret": "MOTOR_PASSWORD",
        "classify": classify_motor_screen,
        "tab_my": "tab_my",
        "login_register": "motor_login_register",
        "account_select_other": "motor_account_select_other",
        "other_method": "motor_login_other_method",
        "pwd_login": "motor_pwd_login",
        "number_input": "motor_account_input",
        "pwd_input": "motor_pwd_input",
        "manual_btn": "motor_manual_btn",
        "protocol_unchecked": "motor_protocol_unchecked",
        "login_btn": "motor_login_btn",
    },
}

_visible_texts = visible_texts
_resolve_target = resolve_target
_hit_node = hit_node
_classify_screen = classify_qiankun_screen


def _has_select_overlay(app, tree, obs) -> bool:
    if tree is None or tree.status != "ok":
        return False
    if "qk_login_system_selection_here" in app.targets:
        _, _, loc = _resolve_target(app, "qk_login_system_selection_here", tree, obs)
        if loc.get("status") == "found":
            return True
    return any(n.type == "SelectOverlay" and tree.visible_rect(n) and tree.visible_lineage(n) for n in tree.nodes)


def _blocking_input_overlay(app, tree, obs, target_ref: Optional[str] = None) -> Optional[str]:
    """检测已知可单次 back 解除的输入覆盖物（SelectOverlay / SheetWrapper），不绕过触摸归属检查。"""
    if tree is None or tree.status != "ok":
        return None
    if _has_select_overlay(app, tree, obs):
        return "SelectOverlay"
    if target_ref and target_ref in app.targets:
        _, _, loc = _resolve_target(app, target_ref, tree, obs)
        if loc.get("status") == "found":
            node = _hit_node(tree, loc)
            if node is not None:
                touch = tree.touch_check(*loc["point"], node)
                receiver = touch.get("receiver") or {}
                if not touch.get("allowed") and receiver.get("type") in _DISMISSIBLE_INPUT_OVERLAY_TYPES:
                    return receiver["type"]
    return None


def _has_ime_window(tree) -> bool:
    if tree is None or tree.status != "ok":
        return False
    for n in tree.nodes:
        bundle = (n.attrs.get("bundleName") or "").strip().lower()
        if bundle and any(h in bundle for h in _IME_BUNDLE_HINTS) and tree.visible_rect(n) and tree.visible_lineage(n):
            return True
    return False


def _target_clear_to_tap(app, target_ref: str, tree, obs) -> bool:
    if tree is None or tree.status != "ok" or target_ref not in app.targets:
        return False
    _, _, loc = _resolve_target(app, target_ref, tree, obs)
    if loc.get("status") != "found":
        return False
    node = _hit_node(tree, loc)
    return node is not None and bool(tree.touch_check(*loc["point"], node).get("allowed"))


def login_app(ws, app, device, *, authorize=None, account_secret: Optional[str] = None,
              password_secret: Optional[str] = None, timeout_s: float = 15.0,
              store: Optional[RunStore] = None, sleep=None, _ctx: Optional[RunContext] = None) -> dict:
    """原子密码登录能力（支持 qiankun_hm / motor_hm）。返回结构化结果，不含明文凭据。"""
    t0 = time.monotonic()
    if app.id not in _LOGIN_PROFILES:
        raise ValueError(f"当前原子登录能力仅支持 {sorted(_LOGIN_PROFILES)}，收到 {app.id}")
    prof = _LOGIN_PROFILES[app.id]
    acc_key = validate_secret_key(account_secret, prof["account_secret"], "--account-secret")
    pwd_key = validate_secret_key(password_secret, prof["password_secret"], "--password-secret")
    cls_fn = _classify_screen if app.id == "qiankun_hm" else prof["classify"]
    timeout_s = validate_timeout(timeout_s, max_s=60.0)

    granted = set(authorize or [])
    if "account_state" not in granted:
        return {
            "app": app.id,
            "device": device.spec,
            "status": "authorization_required",
            "reason": "登录属于 account_state 副作用，须显式传入 --authorize account_state",
            "action_required": False,
            "actions": 0,
            "elapsed_s": round(time.monotonic() - t0, 2),
            "steps": [],
        }

    rt = CapabilityRuntime.open(
        ws, app, device,
        kind="login", capability="login", prefix="login", granted=granted,
        store=store, sleep=sleep, _ctx=_ctx,
        extra_start={"account_secret_key": acc_key, "password_secret_key": pwd_key},
        classify=lambda a, o, t: cls_fn(a, o, t),
        t0=t0,
    )

    def finish(status: str, *, method: Optional[str] = None, reason: Optional[str] = None,
               action_required: bool = False, final_shot: bool = False, extra: Optional[dict] = None) -> dict:
        fields = {"method": method} if method else None
        return rt.finish(
            status, reason=reason, action_required=action_required,
            final_shot=final_shot, fields=fields, event_fields={"method": method}, extra=extra,
        )

    creds: dict[str, Optional[str]] = {"acc": None, "pwd": None}

    def ensure_credentials() -> Optional[dict]:
        """仅在确认进入未登录流转或密码表单时惰性加载并校验外置凭据，避免已登录态误报凭据缺失/形态错。"""
        if creds["acc"] is not None and creds["pwd"] is not None:
            return None
        try:
            acc_val = resolve_secret(ws, acc_key)
            pwd_val = resolve_secret(ws, pwd_key)
        except SecretFormatError as exc:
            return finish("invalid_secret", reason=str(exc), action_required=True)
        missing = [k for k, v in ((acc_key, acc_val), (pwd_key, pwd_val)) if not v]
        if missing:
            return finish("missing_secret", reason=f"未配置登录外置凭据键：{', '.join(missing)}",
                          action_required=True, extra={"missing_secrets": missing})
        if any(ch.isspace() for ch in acc_val) or any(ch.isspace() for ch in pwd_val):
            return finish("invalid_secret", reason="登录凭据包含空白字符，真机 input 不支持空白", action_required=False)
        creds["acc"], creds["pwd"] = acc_val, pwd_val
        return None

    def send_secret_input(step_name: str, target_ref: str, secret_val: str, tree, obs) -> tuple[bool, dict, dict, object]:
        """输入敏感凭据（绝不记录原文）；若遇 SelectOverlay/SheetWrapper 等遮挡则受控 back 一次并重试一次。"""
        for attempt in range(2):
            tid, target, loc = _resolve_target(app, target_ref, tree, obs)
            if loc.get("status") != "found":
                rec = {"step": step_name, "target": tid, "status": loc.get("status"),
                       "attempt": attempt + 1, "action_required": False}
                rt.steps.append(rec)
                return False, rec, obs, tree
            node = _hit_node(tree, loc)
            hint = (node.attrs.get("hint") or "") if node else ""
            existing = (node.text or "") if node else ""
            if existing and existing != hint:
                c_att = {"action": "input", "step_id": f"login_{step_name}_clear"}
                c_tap = {"tree": tree, "loc": loc, "target": target, "target_ref": target_ref,
                         "page": obs.get("page"), "layout": obs.get("layout"),
                         "observed_action_epoch": rt.last_obs_epoch}
                c_res = rt.dispatcher.send("clear_text", *loc["point"], len(existing) + 4,
                                           preconditions=rt.dispatcher.app_conditions("input"), att=c_att, tap=c_tap)
                if not c_res.ok:
                    status = c_att.get("status") or c_res.error_class or "clear_failed"
                    if status == "target_obscured" and attempt == 0:
                        rt.send_back(f"{step_name}_dismiss_overlay")
                        rt.sleep(0.25)
                        obs, tree = rt.observe_fast(f"login_{step_name}_after_back")
                        continue
                    rec = {"step": step_name, "target": tid, "status": status, "stage": "clear",
                           "attempt": attempt + 1, "action_required": bool(c_att.get("action_required"))}
                    if c_att.get("execution_error"):
                        rec["execution_error"] = c_att["execution_error"]
                    rt.steps.append(rec)
                    return False, rec, obs, tree
                rt.sleep(0.15)
                obs, tree = rt.observe_fast(f"login_{step_name}_after_clear")
                tid, target, loc = _resolve_target(app, target_ref, tree, obs)
                if loc.get("status") != "found":
                    rec = {"step": step_name, "target": tid, "status": loc.get("status"),
                           "attempt": attempt + 1, "action_required": False}
                    rt.steps.append(rec)
                    return False, rec, obs, tree

            att = {"action": "input", "step_id": f"login_{step_name}",
                   "dispatch_coordinates": {"system": "px", "point": loc["point"]}}
            tap = {"tree": tree, "loc": loc, "target": target, "target_ref": target_ref,
                   "page": obs.get("page"), "layout": obs.get("layout")}
            res = rt.dispatcher.send("input_text", *loc["point"], secret_val,
                                     preconditions=rt.dispatcher.app_conditions("input"), att=att, tap=tap)
            if res.ok:
                rec = {"step": step_name, "target": tid, "status": "ok", "redacted": True,
                       "attempt": attempt + 1, "action_required": False}
                rt.steps.append(rec)
                return True, rec, obs, tree
            status = att.get("status") or res.error_class or "failed"
            if status == "target_obscured" and attempt == 0:
                rt.send_back(f"{step_name}_dismiss_overlay")
                rt.sleep(0.25)
                obs, tree = rt.observe_fast(f"login_{step_name}_retry")
                continue
            rec = {"step": step_name, "target": tid, "status": status, "attempt": attempt + 1,
                   "action_required": bool(att.get("action_required"))}
            if att.get("execution_error"):
                rec["execution_error"] = att["execution_error"]
            rt.steps.append(rec)
            return False, rec, obs, tree
        return False, {"step": step_name, "status": "failed", "action_required": False}, obs, tree

    def fill_credential_field(prefix: str, target_ref: str, secret_val: str, focus_err: str,
                              manual_err: str, input_err: str, tree, obs) -> tuple[bool, Optional[dict], dict, object]:
        # 聚焦前若已有 SelectOverlay / SheetWrapper 盖住输入框，先受控 back 一次解除遮挡
        pre_overlay = _blocking_input_overlay(app, tree, obs, target_ref)
        if pre_overlay:
            rt.send_back(f"{prefix}_dismiss_{pre_overlay.lower()}")
            rt.sleep(0.25)
            obs, tree = rt.observe_fast(f"login_after_{prefix}_pre_overlay")
            halted = rt.check_challenge(obs, tree)
            if halted is not None:
                return False, halted, obs, tree

        ok, rec = False, {"status": "failed", "action_required": False}
        for focus_attempt in range(2):
            ok, rec = rt.send_tap(f"focus_{prefix}", target_ref, tree, obs)
            if ok:
                break
            blocker_type = (rec.get("blocker") or {}).get("type")
            if (rec.get("status") == "target_obscured"
                    and blocker_type in _DISMISSIBLE_INPUT_OVERLAY_TYPES
                    and focus_attempt == 0 and not pre_overlay):
                rt.send_back(f"{prefix}_dismiss_{blocker_type.lower()}")
                rt.sleep(0.25)
                obs, tree = rt.observe_fast(f"login_after_{prefix}_focus_overlay")
                halted = rt.check_challenge(obs, tree)
                if halted is not None:
                    return False, halted, obs, tree
                continue
            break
        if not ok:
            return False, finish("blocked", reason=f"{focus_err}：{rec['status']}",
                                 action_required=needs_human(rec), final_shot=True), obs, tree
        rt.sleep(0.25)
        obs, tree = rt.observe_fast(f"login_after_focus_{prefix}")
        halted = rt.check_challenge(obs, tree)
        if halted is not None:
            return False, halted, obs, tree
        if "手动输入" in _visible_texts(tree):
            ok, rec = rt.send_tap(f"{prefix}_manual_btn", prof["manual_btn"], tree, obs)
            if not ok:
                return False, finish("blocked", reason=f"{manual_err}：{rec['status']}",
                                     action_required=needs_human(rec), final_shot=True), obs, tree
            rt.sleep(0.25)
            obs, tree = rt.observe_fast(f"login_after_{prefix}_manual")
            halted = rt.check_challenge(obs, tree)
            if halted is not None:
                return False, halted, obs, tree
        post_overlay = _blocking_input_overlay(app, tree, obs, target_ref)
        if post_overlay:
            rt.send_back(f"{prefix}_dismiss_{post_overlay.lower()}")
            rt.sleep(0.25)
            obs, tree = rt.observe_fast(f"login_after_{prefix}_overlay")
            halted = rt.check_challenge(obs, tree)
            if halted is not None:
                return False, halted, obs, tree
        ok, rec, obs, tree = send_secret_input(f"input_{prefix}", target_ref, secret_val, tree, obs)
        if not ok:
            return False, finish("blocked", reason=f"{input_err}：{rec['status']}",
                                 action_required=needs_human(rec), final_shot=True), obs, tree
        return True, None, obs, tree

    # 1-2. 自动解锁 + 初始观察；不在前台时拉起被测 APP
    obs, tree, halted = rt.unlock_and_bring_to_foreground(
        timeout_s, query_error_reason="查询不到锁屏状态，未下发登录动作", replay_launch_polls=5,
    )
    if halted is not None:
        return halted

    kind, detail = cls_fn(app, obs, tree)
    if kind == "logged_in":
        return finish("logged_in", method="already", final_shot=False)
    halted = rt.check_challenge(obs, tree)
    if halted is not None:
        return halted
    if kind == "anomaly_dialog" and detail:
        return finish("blocked", reason=f"命中异常弹窗 {detail['name']}（{detail.get('desc', '')}），已停止等待人工核查",
                      action_required=True, final_shot=True)
    if kind == "kick_confirm" and "motor_kick_confirm_btn" in app.targets:
        ok, rec = rt.send_tap("confirm_kick_initial", "motor_kick_confirm_btn", tree, obs)
        if not ok:
            return finish("blocked", reason=f"跨设备顶号弹窗确认失败：{rec['status']}",
                          action_required=needs_human(rec), final_shot=True)
        rt.sleep(0.35)
        obs, tree = rt.observe_fast("login_after_initial_kick")
        halted = rt.check_challenge(obs, tree)
        if halted is not None:
            return halted
        kind, detail = cls_fn(app, obs, tree)
        if kind == "logged_in":
            return finish("logged_in", method="already", final_shot=True)

    # 3-4. 快速导航到密码表单页（最多 7 跳，处理良性弹窗 / 顶号弹窗 / 发现等落地页切我的 /
    #      登录注册 / 华为账号选择页 / 一键登录 / 密码登录；遇过渡期 unknown 给予有界渲染等待，
    #      避免 WebView 尚未画完时立刻误判失败；凭据仅在确认需登录时惰性校验）
    navigated_from_landing = False
    max_nav_hops = 7
    max_consecutive_unknown = 4
    max_total_unknown = 6
    max_nav_cover_probes = 2
    nav_hops = 0
    consecutive_unknown = 0
    total_unknown = 0
    nav_cover_probes = 0
    nav_deadline = rt.t0 + timeout_s
    while True:
        if kind == "password_form":
            cred_err = ensure_credentials()
            if cred_err is not None:
                return cred_err
            break
        if kind == "logged_in":
            return finish("logged_in", method="already", final_shot=(nav_hops > 0))
        halted = rt.check_challenge(obs, tree)
        if halted is not None:
            return halted
        if kind == "anomaly_dialog" and detail:
            return finish("blocked", reason=f"命中异常弹窗 {detail['name']}（{detail.get('desc', '')}），已停止等待人工核查",
                          action_required=True, final_shot=True)
        if kind == "unobservable" and nav_cover_probes < max_nav_cover_probes:
            nav_cover_probes += 1
            dismissed, halted = rt.probe_unobservable_cover()
            if halted is not None:
                return halted
            if dismissed:
                obs, tree = rt.observe_fast(f"login_after_sysdialog_{nav_cover_probes}")
                halted = rt.check_challenge(obs, tree)
                if halted is not None:
                    return halted
                kind, detail = cls_fn(app, obs, tree)
                continue
        if kind == "unknown":
            remaining = nav_deadline - time.monotonic()
            if (consecutive_unknown < max_consecutive_unknown
                    and total_unknown < max_total_unknown
                    and remaining > 0):
                consecutive_unknown += 1
                total_unknown += 1
                rt.sleep(min(0.6, remaining))
                obs, tree = rt.observe_fast(f"login_unknown_wait_{total_unknown}")
                halted = rt.check_challenge(obs, tree)
                if halted is not None:
                    return halted
                kind, detail = cls_fn(app, obs, tree)
                continue
            return finish(
                "blocked",
                reason=f"当前页面经 {consecutive_unknown} 次渲染等待仍无法识别为登录入口或密码表单（{kind}）",
                action_required=False,
                final_shot=True,
            )
        consecutive_unknown = 0
        if nav_hops >= max_nav_hops:
            break
        if kind == "benign_dialog" and detail:
            ok, rec = rt.dismiss_benign_dialog(f"dismiss_{detail['name']}", detail, tree, obs)
            if not ok:
                return finish("blocked", reason=f"良性弹窗 {detail['name']} 关闭失败：{rec['status']}",
                              action_required=needs_human(rec), final_shot=True)
        elif kind == "kick_confirm" and "motor_kick_confirm_btn" in app.targets:
            ok, rec = rt.send_tap("confirm_kick_nav", "motor_kick_confirm_btn", tree, obs)
            if not ok:
                return finish("blocked", reason=f"跨设备顶号弹窗确认失败：{rec['status']}",
                              action_required=needs_human(rec), final_shot=True)
        elif kind == "landing_tab" and prof.get("tab_my") and not navigated_from_landing:
            navigated_from_landing = True
            ok, rec = rt.send_tap("tap_my_tab", prof["tab_my"], tree, obs)
            if not ok:
                return finish("blocked", reason=f"从落地页切换至「我的」页失败：{rec['status']}",
                              action_required=needs_human(rec), final_shot=True)
        elif kind in ("logged_out_my", "account_select", "one_click", "method_select"):
            cred_err = ensure_credentials()
            if cred_err is not None:
                return cred_err
            if kind == "logged_out_my":
                ok, rec = rt.send_tap("tap_login_register", prof["login_register"], tree, obs)
                if not ok:
                    return finish("blocked", reason=f"点击登录/注册失败：{rec['status']}", action_required=needs_human(rec))
            elif kind == "account_select":
                target_ref = prof.get("account_select_other")
                if not target_ref or target_ref not in app.targets:
                    return finish("blocked", reason="当前页面为账号选择页，但未登记使用其他账号入口目标",
                                  action_required=False, final_shot=True)
                ok, rec = rt.send_tap("tap_account_select_other", target_ref, tree, obs,
                                      allow_fallback_text="使用其他华为账号")
                if not ok:
                    return finish("blocked", reason=f"点击「使用其他华为账号」失败：{rec['status']}",
                                  action_required=needs_human(rec), final_shot=True)
            elif kind == "one_click":
                ok, rec = rt.send_tap("tap_other_method", prof["other_method"], tree, obs, allow_fallback_text="其他登录方式")
                if not ok:
                    return finish("blocked", reason=f"点击其他登录方式失败：{rec['status']}", action_required=needs_human(rec))
            elif kind == "method_select":
                ok, rec = rt.send_tap("tap_pwd_login", prof["pwd_login"], tree, obs, allow_fallback_text="密码登录")
                if not ok:
                    return finish("blocked", reason=f"点击密码登录失败：{rec['status']}", action_required=needs_human(rec))
        else:
            clue = f"；系统弹窗线索：{rt.last_cover_clue}" if (kind == "unobservable" and rt.last_cover_clue) else ""
            return finish("blocked", reason=f"当前页面无法识别为登录入口或密码表单（{kind}{clue}）",
                          action_required=False, final_shot=True)
        nav_hops += 1
        rt.sleep(0.35)
        obs, tree = rt.observe_fast(f"login_nav_{nav_hops}")
        halted = rt.check_challenge(obs, tree)
        if halted is not None:
            return halted
        kind, detail = cls_fn(app, obs, tree)

    if kind != "password_form":
        if kind == "logged_in":
            return finish("logged_in", method="already", final_shot=True)
        if kind == "anomaly_dialog" and detail:
            return finish("blocked", reason=f"命中异常弹窗 {detail['name']}（{detail.get('desc', '')}），已停止等待人工核查",
                          action_required=True, final_shot=True)
        return finish("blocked", reason=f"未能进入密码登录表单（当前：{kind}）", action_required=False, final_shot=True)

    cred_err = ensure_credentials()
    if cred_err is not None:
        return cred_err
    acc_val, pwd_val = creds["acc"], creds["pwd"]

    # 5. 账号输入：先解除前置遮挡 -> 点输入框 -> 遇密码保险箱先点「手动输入」（防清空账号）-> 遇覆盖物 back -> 输入账号
    ok, halted, obs, tree = fill_credential_field(
        "phone", prof["number_input"], acc_val,
        "聚焦手机号/账号输入框失败", "关闭密码保险箱「手动输入」失败", "输入手机号/账号失败",
        tree, obs,
    )
    if not ok:
        return halted

    # 6. 密码输入：聚焦 -> 处理密码保险箱/SelectOverlay/SheetWrapper -> 输入密码
    rt.sleep(0.15)
    obs, tree = rt.observe_fast("login_before_pwd")
    ok, halted, obs, tree = fill_credential_field(
        "pwd", prof["pwd_input"], pwd_val,
        "聚焦密码输入框失败", "关闭密码区「手动输入」失败", "输入密码失败",
        tree, obs,
    )
    if not ok:
        return halted

    # 7. 仅当存在可见输入法窗口或登录/协议按钮被遮挡/不可见时发一次 back 收起键盘（避免误关华为账号 Sheet）
    obs, tree = rt.observe_fast("login_before_submit")
    _, _, proto_loc = _resolve_target(app, prof["protocol_unchecked"], tree, obs)
    proto_needs_clear = (
        proto_loc.get("status") == "found"
        and not _target_clear_to_tap(app, prof["protocol_unchecked"], tree, obs)
    )
    if _has_ime_window(tree) or proto_needs_clear or not _target_clear_to_tap(app, prof["login_btn"], tree, obs):
        rt.send_back("dismiss_ime")
        rt.sleep(0.25)
        obs, tree = rt.observe_fast("login_after_dismiss_ime")
        _, _, proto_loc = _resolve_target(app, prof["protocol_unchecked"], tree, obs)
    protocol_unverified = False
    if proto_loc.get("status") == "found":
        ok, rec = rt.send_tap("check_protocol", prof["protocol_unchecked"], tree, obs)
        if not ok:
            return finish("blocked", reason=f"勾选用户协议失败：{rec['status']}",
                          action_required=needs_human(rec), final_shot=True)
        rt.sleep(0.15)
        obs, tree = rt.observe_fast("login_after_protocol")
        _, _, proto_after = _resolve_target(app, prof["protocol_unchecked"], tree, obs)
        proto_verified = proto_after.get("status") != "found"
        rec["checked_verified"] = proto_verified
        if not proto_verified:
            rec["status"] = "unchecked_after_tap"
            protocol_unverified = True
    ok, rec = rt.send_tap("submit_login", prof["login_btn"], tree, obs)
    if not ok:
        return finish("blocked", reason=f"点击登录按钮失败：{rec['status']}",
                      action_required=needs_human(rec), final_shot=True)

    # 8. 快速轮询登录结果（不固定长 sleep，命中即返回）
    def _eval_login_poll(o, t, k, d, pn):
        if k == "logged_in":
            return finish("logged_in", method="password", final_shot=True)
        if k == "anomaly_dialog" and d:
            return finish("blocked", reason=f"登录后命中异常弹窗 {d['name']}（{d.get('desc', '')}），已停止等待人工核查",
                          action_required=True, final_shot=True)
        if k == "kick_confirm" and "motor_kick_confirm_btn" in app.targets:
            ok_k, rec_k = rt.send_tap("confirm_kick", "motor_kick_confirm_btn", t, o)
            if not ok_k:
                return finish("blocked", reason=f"跨设备顶号弹窗确认失败：{rec_k['status']}",
                              action_required=needs_human(rec_k), final_shot=True)
            return None
        return None

    def _on_login_timeout(o, t, k, d):
        clue = ""
        if k == "unobservable" and rt.last_cover_clue:
            clue = f"；最后系统弹窗线索：{rt.last_cover_clue}"
        elif k == "password_form" and protocol_unverified:
            clue = "；协议复选框点击后仍未勾选且未弹出隐私同意弹窗"
        return finish("timeout", reason=f"提交登录后 {timeout_s}s 内未确认进入已登录页（当前：{k}{clue}）",
                      action_required=True, final_shot=True)

    return rt.poll_until(
        "login_poll", timeout_s, 0.45,
        _eval_login_poll,
        replay_max_polls=4,
        handle_benign_dialogs=True,
        dismiss_prefix="post_dismiss",
        challenge_stage="提交密码",
        on_timeout=_on_login_timeout,
    )
