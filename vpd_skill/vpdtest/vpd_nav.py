"""可复用的快速原子导航能力（switch-vehicle / enter-vpd，配置由各 APP 的 app.json capabilities.vpd_nav 声明）。

将多步手动 act 选车与进 VPD 收敛为单次受控能力调用，并列于 unlock 与 login：
- 所有物理动作经 Dispatcher 下发，保留锁屏/前台复核、遮挡校验、policy 门禁与事件审计；
- switch-vehicle 涉及 vehicle_selection 副作用，强制校验 --authorize vehicle_selection；
- enter-vpd 所属 vpd_entry 随任务策略许可，无需逐次询问（仅当显式传入 --vin-tail 时要求 vehicle_selection）；
- 链式调用 login / switch-vehicle 时共享顶层 RunContext 动作计数，受同一 max_actions_per_run 预算约束；
- 中间页跳转跳过截图（screenshot=False）以压缩 HDC I/O，仅在终态或人工接管时采证。
"""
from __future__ import annotations

import copy
import time
from typing import Optional

from .capability_runtime import (
    LOGGED_OUT_KINDS,
    CapabilityRuntime,
    handoff_extra,
    hit_node,
    needs_human,
    read_target_text,
    resolve_target,
    row_card_texts,
    validate_timeout,
    validate_vin_tail,
    visible_texts,
)
from .login import _classify_screen, login_app
from .observe import RunStore
from .outcomes import error_attribution
from .workspace import RunContext


_VEHICLE_LIST_MAX_SWIPES = 10


def _vpd_nav_cfg(app) -> dict:
    return (app.meta.get("capabilities") or {}).get("vpd_nav") or {}


def _require_vpd_nav(app, cap: str) -> dict:
    caps = app.meta.get("capabilities") or {}
    nav = caps.get("vpd_nav")
    if cap not in (caps.get("supported") or ()) or not isinstance(nav, dict):
        raise ValueError(f"当前原子能力 {cap} 不支持 APP {app.id}")
    return nav


def _build_vin_target(app, vin_tail: str) -> tuple[str, dict]:
    target_id = _vpd_nav_cfg(app)["car_by_vin_target"]
    raw = copy.deepcopy(app.targets[target_id])
    for st in raw.get("strategies") or []:
        if isinstance(st.get("value"), str):
            st["value"] = st["value"].replace("${param:vin_tail}", vin_tail)
    return target_id, raw


def _ensure_car_tab(rt: CapabilityRuntime, obs, tree, timeout_s: float) -> tuple[dict, object, Optional[dict]]:
    """从任意已登录页快速收敛至爱车页或车辆入口；超时必回传最新观测并终止。"""
    app = rt.app
    nav = _vpd_nav_cfg(app)
    car_tab_state = nav["car_tab_state"]
    car_select_target = nav["car_select_target"]
    tab_car_target = nav["tab_car_target"]
    deadline = time.monotonic() + min(timeout_s, 10.0)

    def _halt_out_of_app(cur_obs: dict) -> dict:
        fg = cur_obs.get("foreground")
        if not isinstance(fg, str) or not fg.strip():
            fg_err = cur_obs.get("foreground_error")
            fg_detail = cur_obs.get("foreground_error_detail")
            err_cls = fg_err or "foreground_unknown"
            extra: dict = {"error_class": err_cls, "trigger_status": "state_indeterminate"}
            if fg_err or fg_detail:
                detail_dict = fg_detail if isinstance(fg_detail, dict) else {}
                extra["execution_error"] = {
                    "stage": f"{rt.prefix}_car_nav_foreground",
                    "error_class": err_cls,
                    "error": detail_dict.get("error") if detail_dict else (str(fg_detail) if fg_detail else None),
                    "attribution": error_attribution(err_cls),
                    **({"evidence": {"query": "foreground", "detail": fg_detail}} if fg_detail is not None else {}),
                }
            return rt.finish(
                "indeterminate",
                reason="返回爱车页过程中查询不到前台应用状态，未继续返回",
                action_required=True,
                final_shot=True,
                extra=extra,
            )
        return rt.finish(
            "blocked",
            reason="返回爱车页过程中已退至被测应用外（可能处于未登录或无爱车入口形态），未继续返回",
            action_required=False,
            final_shot=True,
        )

    for hop in range(6):
        halted = rt.check_challenge(obs, tree, check_logged_out=True, logged_out_reason="当前处于未登录状态，需要登录后再继续")
        if halted is not None:
            return obs, tree, halted
        kind, detail = rt.classify(app, obs, tree)
        if kind == "out_of_app":
            return obs, tree, _halt_out_of_app(obs)
        if kind == "landing_tab":
            return obs, tree, rt.finish(
                "blocked",
                reason="当前停留在无「爱车」入口的落地页（可能处于未登录或账号未绑车状态），未继续返回",
                action_required=True,
                final_shot=True,
            )
        if kind == "benign_dialog" and detail:
            ok, rec = rt.dismiss_benign_dialog(f"dismiss_{detail['name']}", detail, tree, obs)
            if not ok:
                return obs, tree, rt.finish("blocked", reason=f"良性弹窗 {detail['name']} 关闭失败：{rec['status']}",
                                            action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))
        else:
            page = obs.get("page") or {}
            if app.states.is_state(page, car_tab_state):
                return obs, tree, None
            _, _, car_sel_loc = resolve_target(app, car_select_target, tree, obs)
            if car_sel_loc.get("status") == "found":
                return obs, tree, None
            _, _, tab_loc = resolve_target(app, tab_car_target, tree, obs)
            if tab_loc.get("status") == "found":
                ok, rec = rt.send_tap(f"tap_car_tab_{hop + 1}", tab_car_target, tree, obs)
                if not ok:
                    return obs, tree, rt.finish("blocked", reason=f"切换爱车页失败：{rec['status']}",
                                                action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))
            else:
                ok, rec = rt.send_back(f"back_to_car_{hop + 1}")
                if not ok:
                    return obs, tree, rt.finish("blocked", reason=f"返回上一页失败：{rec['status']}",
                                                action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))
        rt.sleep(0.35)
        obs, tree = rt.observe_fast(f"{rt.prefix}_car_nav_{hop + 1}")
        halted = rt.check_challenge(obs, tree, check_logged_out=True, logged_out_reason="当前处于未登录状态,需要登录后再继续")
        if halted is not None:
            return obs, tree, halted
        post_kind, _ = rt.classify(app, obs, tree)
        if post_kind == "out_of_app":
            return obs, tree, _halt_out_of_app(obs)
        if post_kind == "landing_tab":
            return obs, tree, rt.finish(
                "blocked",
                reason="当前停留在无「爱车」入口的落地页（可能处于未登录或账号未绑车状态），未继续返回",
                action_required=True,
                final_shot=True,
            )
        if post_kind != "benign_dialog":
            page = obs.get("page") or {}
            if app.states.is_state(page, car_tab_state):
                return obs, tree, None
            _, _, car_sel_loc = resolve_target(app, car_select_target, tree, obs)
            if car_sel_loc.get("status") == "found":
                return obs, tree, None
        if time.monotonic() >= deadline:
            return obs, tree, rt.finish("timeout", reason="切换至爱车页超时", action_required=True, final_shot=True)
    return obs, tree, rt.finish("timeout", reason="未能切换至爱车页", action_required=True, final_shot=True)


_VPD_ENTRY_TEXTS = ("泊车代驾", "搜索车位号设为目的地", "搜索车位号设为起点", "搜车位号、电梯设为终点")
_NETWORK_ERROR_MARKERS = ("网络异常", "网络不可用", "网络连接失败", "无网络连接", "请检查网络")
_SERVICE_ERROR_MARKERS = ("服务异常", "加载失败", "请求失败", "系统繁忙")


def _has_loading_marker(tree, markers: tuple[str, ...] = ("正在加载", "加载中")) -> bool:
    """#352/#344：同时检查可见节点的 text 与 description，避免纯 description 加载态触发退化误判。"""
    if tree is None or tree.status != "ok":
        return False
    for n in tree.nodes:
        if not (tree.visible_rect(n) and tree.visible_lineage(n)):
            continue
        for raw in (n.text, n.description):
            s = (raw or "").strip()
            if s and any(m in s for m in markers):
                return True
    return False


def _card_vin_labels(texts) -> tuple[str, ...]:
    return tuple(t.strip() for t in texts if isinstance(t, str) and "车架号" in t and t.strip())


def _collect_list_cards(tree) -> list[tuple[int, tuple[str, ...]]]:
    """按视口 top_y 收集当前列表页中的车辆卡片文本元组。"""
    if tree is None or tree.status != "ok":
        return []
    seen_holders: set[int] = set()
    cards: list[tuple[int, tuple[str, ...]]] = []
    for n in tree.nodes:
        txt = (n.text or "").strip()
        if "车架号" not in txt or not (tree.visible_rect(n) and tree.visible_lineage(n)):
            continue
        anc = [n, *tree.ancestors(n)]
        holder = next((a for a in anc if a.type == "ListItem"), None)
        if holder is None:
            for idx, a in enumerate(anc):
                if a.type in ("List", "Grid", "Scroll", "Swiper", "WaterFlow"):
                    holder = anc[idx - 1] if idx > 0 else n
                    break
                if a.clickable and a.parent is not None:
                    holder = a
                    break
        holder = holder or n
        if holder.idx in seen_holders:
            continue
        seen_holders.add(holder.idx)
        rect = tree.visible_rect(holder) or tree.visible_rect(n) or (0, 0, 0, 0)
        cards.append((rect[1], row_card_texts(tree, n)))
    cards.sort(key=lambda item: item[0])
    return cards


def _vpd_error_page(app, obs, texts: set[str]) -> Optional[tuple[str, str, bool]]:
    """识别非加载、非爱车页、非首页/已注册子页上的网络异常与服务/加载异常页。"""
    if not texts or any(m in texts for m in _VPD_ENTRY_TEXTS):
        return None
    nav = _vpd_nav_cfg(app)
    page = obs.get("page") or {}
    if page.get("state"):
        protected = [nav.get("vpd_home_state"), nav.get("car_tab_state"), *(nav.get("subpage_states") or ())]
        if any(s and app.states.is_state(page, s) for s in protected):
            return None
    ordered = sorted(texts)
    net_hit = next((t for t in ordered if any(k in t for k in _NETWORK_ERROR_MARKERS)), None)
    if net_hit:
        return "network_error", f"当前 ADS/VPD 页面提示网络异常（{net_hit}），未能加载泊车代驾首页", False
    svc_hit = next((t for t in ordered if any(k in t for k in _SERVICE_ERROR_MARKERS)), None)
    if svc_hit:
        return "load_failed", f"当前 ADS/VPD 页面提示加载/服务异常（{svc_hit}），未能进入泊车代驾首页", False
    return None


def _vpd_degraded_feature(app, obs, texts: set[str]) -> Optional[str]:
    """#344：按容器结构判定非加载、非首页、非已注册 VPD 子页且缺失泊车代驾入口的退化态。"""
    if not texts or any(m in texts for m in _VPD_ENTRY_TEXTS):
        return None
    nav = _vpd_nav_cfg(app)
    page = obs.get("page") or {}
    if page.get("state") and (app.states.is_state(page, nav["vpd_home_state"])
                              or any(app.states.is_state(page, s) for s in nav["subpage_states"])):
        return None
    if any(k in t for t in texts for k in ("充电服务", "充电站", "扫码充电", "即插即充")):
        return "充电站/充电服务卡片"
    if "搜索" in texts and "收藏及常去" in texts:
        return "园区卡骨架（无泊车代驾/停泊位置入口）"
    return "无泊车代驾入口的退化视图"


def _vpd_subpage_state(app, obs, tree) -> Optional[str]:
    """#322/#344：仅在主视图命中已注册 VPD 子页或搜索页且非退化页时识别子页身份。"""
    if tree is None or tree.status != "ok":
        return None
    nav = _vpd_nav_cfg(app)
    page = obs.get("page") or {}
    search_page_id = nav["search_page_id"]
    home_view_id = nav["home_view_id"]
    matched = next((s for s in nav["subpage_states"] if page.get("state") and app.states.is_state(page, s)), None)
    if any(n.id == search_page_id and tree.visible_rect(n) and tree.visible_lineage(n) for n in tree.nodes):
        return matched or search_page_id
    if matched and any(n.id == home_view_id and tree.visible_rect(n) and tree.visible_lineage(n) for n in tree.nodes):
        return matched
    return None


def _vpd_blocker(app, obs, tree, *, allow_charging_only: bool) -> Optional[tuple[str, str, bool]]:
    texts = visible_texts(tree)
    kind, _ = _classify_screen(app, obs, tree)
    if kind == "safe_code":
        return "safe_code_required", "命中安全码输入页，已原地保留现场等待人工接管", True
    if kind == "login_authorize":
        return "login_authorize_required", "命中华为账号设备登录授权弹窗，已原地保留现场等待人工接管", True
    if kind == "code_confirm":
        return "verification_code_required", "命中华为账号验证码确认页，已原地保留现场等待人工接管", True
    if kind == "sms_verify":
        return "sms_required", "命中短信验证码页，已原地保留现场等待人工接管", True
    if "停车场信息加载失败" in texts:
        return "load_failed", "VPD 页面显示「停车场信息加载失败」", False
    if not _has_loading_marker(tree):
        env_blocks = app.states.environment_blocks(tree, obs.get("page"))
        if env_blocks:
            return "vpd_unavailable", env_blocks[0]["desc"], False
    if allow_charging_only and not _has_loading_marker(tree):
        err_blk = _vpd_error_page(app, obs, texts)
        if err_blk is not None:
            return err_blk
    home_view_id = _vpd_nav_cfg(app).get("home_view_id")
    if home_view_id and tree is not None and tree.status == "ok" and not _has_loading_marker(tree):
        vpd_views = [n for n in tree.nodes if n.id == home_view_id and tree.visible_rect(n) and tree.visible_lineage(n)]
        if vpd_views:
            if "定位权限未开启" in texts:
                return "location_permission_required", "ADS/VPD 页面提示「定位权限未开启」，无法加载泊车代驾首页", True
            scoped = {(n.text or "").strip() for n in tree.nodes
                      if (n.text or "").strip() and tree.visible_rect(n) and tree.visible_lineage(n) and tree.in_scope(n, vpd_views)}
            feature = _vpd_degraded_feature(app, obs, scoped) if allow_charging_only else None
            if feature:
                return "vpd_unavailable", f"当前 ADS 页面未呈现泊车代驾入口（检测到：{feature}）", False
    return None


def switch_vehicle_app(ws, app, device, *, vin_tail: str, authorize=None,
                       timeout_s: float = 15.0, store: Optional[RunStore] = None,
                       sleep=None, _ctx: Optional[RunContext] = None,
                       verify_unique: bool = False) -> dict:
    """原子按 VIN 尾号切车能力（默认假定尾号唯一、命中即点选；verify_unique=True 时全列表查重）。"""
    t0 = time.monotonic()
    nav = _require_vpd_nav(app, "vehicle_vin")
    vin = validate_vin_tail(vin_tail)
    timeout = validate_timeout(timeout_s, max_s=60.0)

    granted = set(authorize or [])
    if "vehicle_selection" not in granted:
        return {
            "app": app.id,
            "device": device.spec,
            "status": "authorization_required",
            "reason": "切车属于 vehicle_selection 副作用，须显式传入 --authorize vehicle_selection",
            "vin_tail": vin,
            "action_required": False,
            "actions": 0,
            "elapsed_s": round(time.monotonic() - t0, 2),
            "steps": [],
        }

    rt = CapabilityRuntime.open(
        ws, app, device,
        kind="switch_vehicle", capability="switch_vehicle", prefix="sv", granted=granted,
        store=store, sleep=sleep, _ctx=_ctx, extra_start={"vin_tail": vin},
        classify=lambda a, o, t: _classify_screen(a, o, t), t0=t0,
    )

    base_finish = rt.finish

    def finish(status: str, *, reason: Optional[str] = None, current_vehicle: Optional[str] = None,
               action_required: bool = False, final_shot: bool = False, extra: Optional[dict] = None) -> dict:
        fields = {"vin_tail": vin, **({"current_vehicle": current_vehicle} if current_vehicle else {})}
        return base_finish(
            status, reason=reason, action_required=action_required, final_shot=final_shot,
            fields=fields, event_fields={"vin_tail": vin, "current_vehicle": current_vehicle}, extra=extra,
        )

    # Override rt.finish so shared runtime helpers produce switch_vehicle schema (vin_tail + current_vehicle)
    rt.finish = finish  # type: ignore[method-assign]

    obs, tree, halted = rt.unlock_and_bring_to_foreground(
        timeout, query_error_reason="查询不到锁屏状态，未下发导航动作", replay_launch_polls=4,
    )
    if halted is not None:
        return halted

    halted = rt.check_challenge(obs, tree, check_logged_out=True, logged_out_reason="当前处于未登录状态，无法切换车辆")
    if halted is not None:
        return halted

    obs, tree, halted = rt.clear_benign_dialogs(
        obs, tree, prefix="pre_dismiss",
        check_logged_out=True, logged_out_reason="当前处于未登录状态，无法切换车辆",
    )
    if halted is not None:
        return halted

    def _vin_sig(t) -> set[str]:
        all_t = visible_texts(t)
        vins = {x for x in all_t if "车架号" in x}
        return vins if vins else all_t

    # 默认假定 VIN 尾号唯一：当前页或下滑命中即选；仅 verify_unique=True 时回滚顶部并全列表查重。
    _, vin_target = _build_vin_target(app, vin)
    scan_state = {"matched_card": None, "matched_y": None, "matched_clipped": False,
                  "match_missing_between": False, "swipes_past_match": 0, "prev_swipe": -1,
                  "vin_to_names": {}}

    def _card_edge_clipped(t, hit) -> bool:
        if t is None or hit is None:
            return False
        anc = [hit, *t.ancestors(hit)]
        item = next((n for n in anc if n.type == "ListItem"), hit)
        cont = next((n for n in anc if n.type in ("List", "Grid", "Scroll", "Swiper", "WaterFlow")), None)
        crect = t.visible_rect(cont) if cont is not None else t.window_rect()
        irect = t.visible_rect(item)
        return bool(crect and irect and (irect[1] <= crect[1] + 60 or irect[3] >= crect[3] - 60))

    def _same_vehicle_card(a: tuple[str, ...], b: tuple[str, ...], *, edge_clipped: bool = False) -> bool:
        va = [t for t in a if "车架号" in t]
        vb = [t for t in b if "车架号" in t]
        if len(va) != 1 or va != vb:
            return False
        sa, sb = set(a), set(b)
        return sa == sb or (edge_clipped and (sa < sb or sb < sa))

    def _scan_page(o, t, swipe_i):
        for _, ctexts in _collect_list_cards(t):
            cvins = _card_vin_labels(ctexts)
            if len(cvins) == 1:
                scan_state["vin_to_names"].setdefault(cvins[0], set()).update(
                    x.strip() for x in ctexts if "车架号" not in x and x.strip()
                )
        _, _, loc = resolve_target(app, vin_target, t, o)
        st = loc.get("status")
        known_matches = max((int(a.get("known_tree_matches") or 0) for a in (loc.get("attempts") or ())), default=0)
        if st == "ambiguous" or known_matches > 1:
            return finish(
                "ambiguous",
                reason=f"车架号尾号 {vin} 在当前车辆列表树中命中多个候选项（known_tree_matches={known_matches}，含屏外/裁剪卡片），无法唯一确定车辆",
                action_required=False, final_shot=True,
            )
        if st == "partially_visible" and scan_state["matched_card"] is not None and scan_state["match_missing_between"] and known_matches >= 1:
            return finish(
                "ambiguous",
                reason=f"车辆列表不同页均命中尾号 {vin}（前={list(scan_state['matched_card'])[:4]}，后为边缘裁剪候选项），无法唯一确定车辆",
                action_required=False, final_shot=True,
            )
        if st == "found":
            hit = hit_node(t, loc)
            card = row_card_texts(t, hit)
            card_vins = _card_vin_labels(card)
            if len(card_vins) > 1:
                return finish(
                    "ambiguous",
                    reason=f"车辆卡片同时包含多个车架号 {list(card_vins)[:4]}，无法唯一定位尾号 {vin}",
                    action_required=False, final_shot=True,
                )
            cur_y = (t.visible_rect(hit) or (0, 0, 0, 0))[1] if hit else 0
            cur_clipped = _card_edge_clipped(t, hit)
            if not verify_unique:
                scan_state["matched_card"] = card
                scan_state["matched_clipped"] = cur_clipped
                scan_state["matched_y"] = cur_y
                scan_state["swipes_past_match"] = 0
                scan_state["prev_swipe"] = swipe_i
                return {"_matched_early": True, "obs": o, "tree": t}
            prev = scan_state["matched_card"]
            if prev is not None:
                prev_y = scan_state["matched_y"]
                shorter_clipped = (cur_clipped if len(card) < len(prev) else scan_state["matched_clipped"])
                moved_up = prev_y is None or cur_y <= prev_y + 20
                if (not moved_up
                        or not _same_vehicle_card(prev, card, edge_clipped=shorter_clipped)
                        or scan_state["match_missing_between"]):
                    return finish(
                        "ambiguous",
                        reason=f"车辆列表不同页均命中尾号 {vin}（前={list(prev)[:4]}@y={prev_y}，后={list(card)[:4]}@y={cur_y}），无法唯一确定车辆",
                        action_required=False, final_shot=True,
                    )
            if prev is None or len(card) >= len(prev):
                scan_state["matched_card"] = card
                scan_state["matched_clipped"] = cur_clipped
            scan_state["matched_y"] = cur_y
            scan_state["swipes_past_match"] = 0
        elif scan_state["matched_card"] is not None:
            scan_state["match_missing_between"] = True
        if scan_state["matched_card"] is not None and swipe_i > scan_state["prev_swipe"] and st != "found":
            scan_state["swipes_past_match"] += 1
        scan_state["prev_swipe"] = swipe_i
        return None

    early_match = None
    if app.states.is_state(obs.get("page"), "qk_vehicle_list"):
        if not verify_unique:
            cur_res = _scan_page(obs, tree, 0)
            if cur_res is not None:
                if not cur_res.get("_matched_early"):
                    return cur_res
                early_match = cur_res
        if early_match is None:
            hit_top, obs, tree, halted = rt.scroll_to_edge(
                "down", step_prefix="scroll_top", obs_prefix="sv_scroll_top",
                max_swipes=_VEHICLE_LIST_MAX_SWIPES, settle_unchanged=2, interval_s=0.35, sig_fn=_vin_sig,
                stage="回滚车辆列表顶部", obs=obs, tree=tree,
            )
            if halted is not None:
                return halted
            if not hit_top:
                return finish("blocked", reason="车辆列表未能回到顶部,无法保证全列表扫描",
                              action_required=True, final_shot=True)
    else:
        obs, tree, halted = _ensure_car_tab(rt, obs, tree, timeout)
        if halted is not None:
            return halted
        if not app.states.is_state(obs.get("page"), "qk_vehicle_list"):
            ok, rec = rt.send_tap("open_vehicle_list", nav["car_select_target"], tree, obs)
            if not ok and ("sent" not in rec or rec.get("sent") is False):
                chk_obs, chk_tree = rt.observe_fast("sv_open_blocked_check")
                if rt.classify(app, chk_obs, chk_tree)[0] == "benign_dialog":
                    obs, tree, halted = rt.clear_benign_dialogs(
                        chk_obs, chk_tree, prefix="open_dismiss",
                        check_logged_out=True, logged_out_reason="当前处于未登录状态，无法切换车辆",
                    )
                    if halted is not None:
                        return halted
                    if not app.states.is_state(obs.get("page"), "qk_vehicle_list"):
                        ok, rec = rt.send_tap("open_vehicle_list_retry", nav["car_select_target"], tree, obs)
                    else:
                        ok = True
            if not ok:
                return finish("blocked", reason=f"打开车辆列表失败: {rec['status']}",
                              action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))
            if not app.states.is_state(obs.get("page"), "qk_vehicle_list"):
                opened = [None, None, None]

                def _wait_list(o, t, k, d, pn):
                    if app.states.is_state(o.get("page"), "qk_vehicle_list"):
                        opened[0], opened[1] = o, t
                        return {"_opened": True}
                    return None

                res_open = rt.poll_until(
                    "sv_wait_list", min(8.0, timeout), 0.35, _wait_list,
                    replay_max_polls=3, handle_benign_dialogs=True, dismiss_prefix="list_dismiss",
                    challenge_stage="打开车辆列表",
                    on_timeout=lambda o, t, k, d: finish("blocked", reason="未能打开车辆列表页面",
                                                         action_required=False, final_shot=True),
                )
                if not res_open.get("_opened"):
                    return res_open
                obs, tree = opened[0], opened[1]

    if early_match is not None:
        obs, tree = early_match["obs"], early_match["tree"]
    else:
        hit_bottom, obs, tree, scan_halted = rt.bounded_scroll_scan(
            "up", step_prefix="scroll_vin", obs_prefix="sv_after_scroll",
            on_page=_scan_page, obs=obs, tree=tree, max_swipes=_VEHICLE_LIST_MAX_SWIPES, settle_unchanged=2,
            interval_s=0.35, sig_fn=_vin_sig, stage="滚动扫描车辆列表",
        )
        if scan_halted is not None:
            if scan_halted.get("_matched_early"):
                early_match = scan_halted
                obs, tree = scan_halted["obs"], scan_halted["tree"]
            else:
                return scan_halted
        if early_match is None and not hit_bottom:
            miss_reason = (
                f"车辆列表扫描 {_VEHICLE_LIST_MAX_SWIPES} 页仍未确认触底,无法确认尾号 {vin} 唯一性"
                if verify_unique
                else f"车辆列表扫描 {_VEHICLE_LIST_MAX_SWIPES} 页仍未确认触底，未找到尾号 {vin}"
            )
            return finish("inconclusive", reason=miss_reason, action_required=True, final_shot=True)
    matched_card = scan_state["matched_card"]
    if matched_card is None:
        return finish("not_found", reason=f"车辆列表中未唯一找到尾号 {vin} [not_found]",
                      action_required=False, final_shot=True)

    # 若唯一定位的行不在当前视口，向下回滚直至再次可见且卡片一致
    _, _, loc = resolve_target(app, vin_target, tree, obs)
    if loc.get("status") != "found":
        for back_i in range(max(scan_state["swipes_past_match"], 1) + 2):
            ok, rec = rt.send_swipe(f"scroll_back_{back_i + 1}", tree, direction="down")
            if not ok:
                return finish("blocked", reason=f"回滚定位车辆失败: {rec['status']}",
                              action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))
            rt.sleep(0.35)
            obs, tree = rt.observe_fast(f"sv_scroll_back_{back_i + 1}")
            halted = rt.check_challenge(obs, tree, stage="回滚定位车辆")
            if halted is not None:
                return halted
            _, _, loc = resolve_target(app, vin_target, tree, obs)
            if loc.get("status") == "ambiguous":
                return finish("ambiguous", reason=f"车架号尾号 {vin} 命中多个候选项",
                              action_required=False, final_shot=True)
            if loc.get("status") == "found":
                hit = hit_node(tree, loc)
                card = row_card_texts(tree, hit)
                shorter_clipped = _card_edge_clipped(tree, hit) if len(card) < len(matched_card) else scan_state["matched_clipped"]
                if not _same_vehicle_card(matched_card, card, edge_clipped=shorter_clipped):
                    return finish("ambiguous",
                                  reason=f"回滚后车架号尾号 {vin} 对应的车辆行已变化（原={list(matched_card)[:4]}，现={list(card)[:4]}）,无法唯一确定车辆",
                                  action_required=False, final_shot=True)
                if len(card) > len(matched_card):
                    matched_card = card
                break

    if loc.get("status") != "found":
        return finish("not_found", reason=f"回滚后未能重新定位尾号 {vin}", action_required=False, final_shot=True)

    hit = hit_node(tree, loc)
    card_now = row_card_texts(tree, hit)
    card_vins = _card_vin_labels(card_now)
    if len(card_vins) != 1 or vin not in card_vins[0]:
        return finish(
            "ambiguous",
            reason=f"目标车辆卡片车架号集合异常 {list(card_vins)[:4]}，拒绝下发点击以避免误选邻近车辆",
            action_required=False, final_shot=True,
        )
    pt = loc.get("point")
    if pt and tree is not None and tree.status == "ok":
        receiver = tree.touch_target(pt[0], pt[1])
        if receiver is not None:
            recv_vins = _card_vin_labels(tree.subtree_texts(receiver))
            if len(recv_vins) > 1 or (len(recv_vins) == 1 and vin not in recv_vins[0]):
                return finish(
                    "ambiguous",
                    reason=f"点击坐标 {pt} 对应的可点击接收容器（{receiver.type}）包含多个或非目标车架号 {list(recv_vins)[:4]}，拒绝点击以避免误选邻近车辆",
                    action_required=False, final_shot=True,
                )
    matched_vin_label = card_vins[0]

    selected_names = [t.strip() for t in matched_card if "车架号" not in t and vin not in t and t.strip()]
    ok, rec = rt.send_tap("select_vin", vin_target, tree, obs)
    if not ok:
        return finish("blocked", reason=f"点选车辆 {vin} 失败: {rec['status']}",
                      action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))

    def _confirm_car(o, t, k, d, pn):
        if app.states.is_state(o.get("page"), nav["car_tab_state"]):
            cur = read_target_text(app, nav["car_select_target"], t, o)
            if bool(cur) and bool(selected_names) and cur.strip() in selected_names:
                cur_s = cur.strip()
                duplicate_model = any(
                    ov != matched_vin_label and cur_s in names
                    for ov, names in scan_state["vin_to_names"].items()
                )
                if not duplicate_model:
                    return finish("switched", current_vehicle=cur, final_shot=True)
                return {"_needs_vin_verify": True, "cur": cur, "obs": o, "tree": t}
            if not (cur and cur.strip()) and not _has_loading_marker(t):
                _, _, sel_loc = resolve_target(app, nav["car_select_target"], t, o)
                if sel_loc.get("status") == "found":
                    return {"_needs_vin_verify": True, "cur": None, "obs": o, "tree": t}
        return None

    def _confirm_timeout(o, t, k, d):
        if app.states.is_state(o.get("page"), nav["car_tab_state"]):
            cur = read_target_text(app, nav["car_select_target"], t, o)
            return finish(
                "unconfirmed", current_vehicle=cur,
                reason=f"已回到爱车页但当前车辆回读 [{cur or '空'}] 与所选车辆 {selected_names or vin} 不一致",
                action_required=True, final_shot=True,
            )
        return finish("timeout", reason=f"点选车辆 {vin} 后 {timeout}s 内未回到爱车页",
                      action_required=True, final_shot=True)

    res = rt.poll_until(
        "sv_confirm", timeout, 0.35, _confirm_car,
        replay_max_polls=3, handle_benign_dialogs=True, dismiss_prefix="post_dismiss",
        challenge_stage="切换车辆", on_timeout=_confirm_timeout,
    )
    if not res.get("_needs_vin_verify"):
        return res

    obs, tree, cur = res["obs"], res["tree"], res["cur"]
    verify_label = f"同名车型 [{cur}] 存在多辆不同车架号，" if cur else f"纯图片车标车型（尾号 {vin}）无文本可回读，"
    verify_short = f"同名车型 [{cur}]" if cur else f"纯图片车标车型（尾号 {vin}）"
    verify_stage = "同名车型 VIN 回读核验" if cur else "纯图片车标 VIN 回读核验"
    verify_back_stage = "同名车型 VIN 回读后返回爱车页" if cur else "纯图片车标 VIN 回读后返回爱车页"
    ok_re, rec_re = rt.send_tap("reopen_vehicle_list", nav["car_select_target"], tree, obs)
    if not ok_re:
        return finish(
            "unconfirmed", current_vehicle=cur,
            reason=f"{verify_label}重开车辆列表核验失败: {rec_re['status']}",
            action_required=True, final_shot=True, extra={"vin_reverified": False},
        )

    def _wait_reverify(o, t, k, d, pn):
        if app.states.is_state(o.get("page"), "qk_vehicle_list"):
            cards = _collect_list_cards(t)
            if cards:
                return {"_reverify_cards": cards, "obs": o, "tree": t}
        return None

    rv = rt.poll_until(
        "sv_reverify_list", min(8.0, timeout), 0.35, _wait_reverify,
        replay_max_polls=3, handle_benign_dialogs=True, dismiss_prefix="reverify_dismiss",
        challenge_stage=verify_stage,
        on_timeout=lambda o, t, k, d: finish(
            "unconfirmed", current_vehicle=cur,
            reason=f"{verify_short} 重开车辆列表超时，未能回读确认尾号 {vin}",
            action_required=True, final_shot=True, extra={"vin_reverified": False},
        ),
    )
    if not rv.get("_reverify_cards"):
        return rv
    top_card = rv["_reverify_cards"][0][1]
    top_vins = _card_vin_labels(top_card)
    if len(top_vins) == 1 and vin in top_vins[0]:
        top_names = [t.strip() for t in top_card if "车架号" not in t and vin not in t and t.strip()]
        verified_vehicle = cur or (top_names[0] if top_names else None) or (selected_names[0] if selected_names else None)
        ok_b, rec_b = rt.send_back("reverify_back")
        if not ok_b:
            return finish(
                "blocked",
                reason=f"{verify_short} VIN 回读确认后返回爱车页失败: {rec_b['status']}",
                action_required=needs_human(rec_b), final_shot=True, extra=handoff_extra(rec_b),
            )

        def _wait_back(o, t, k, d, pn):
            if app.states.is_state(o.get("page"), nav["car_tab_state"]):
                return finish(
                    "switched", current_vehicle=verified_vehicle, final_shot=True,
                    extra={"vin_reverified": True, "reverified_top_vin": top_vins[0]},
                )
            return None

        return rt.poll_until(
            "sv_reverify_back", min(6.0, timeout), 0.35, _wait_back,
            replay_max_polls=3, handle_benign_dialogs=True, dismiss_prefix="reverify_back_dismiss",
            challenge_stage=verify_back_stage,
            on_timeout=lambda o, t, k, d: finish(
                "blocked", current_vehicle=verified_vehicle,
                reason=f"{verify_short} VIN 尾号 {vin} 已确认，但返回爱车页超时",
                action_required=True, final_shot=True,
                extra={"vin_reverified": True, "reverified_top_vin": top_vins[0]},
            ),
        )
    return finish(
        "unconfirmed", current_vehicle=cur,
        reason=(f"{verify_short} 重开车辆列表核验失败：顶部当前车辆为 "
                f"{list(top_vins) or list(top_card)[:3]}，而非目标尾号 {vin}"),
        action_required=True, final_shot=True,
        extra={"vin_reverified": False, "reverified_top_vin": top_vins[0] if top_vins else None},
    )


def _dismiss_vpd_subpage_to_home(rt: CapabilityRuntime, app, obs, tree) -> tuple[dict, object, bool, Optional[dict]]:
    """#377: 从搜索页或 VPD 子页确定性退回 VPD 首页（SearchPoiPage 优先点击返回箭头而非系统 Back）。"""
    nav = _vpd_nav_cfg(app)
    home_state = nav["vpd_home_state"]
    search_back = nav.get("search_back_target")
    for hop in range(3):
        halted = rt.check_challenge(obs, tree, stage="退回 VPD 首页")
        if halted is not None:
            return obs, tree, False, halted
        kind, detail = rt.classify(app, obs, tree)
        if kind == "benign_dialog" and detail:
            ok, rec = rt.dismiss_benign_dialog(f"home_dismiss_{detail['name']}", detail, tree, obs)
            if not ok:
                return obs, tree, False, rt.finish(
                    "blocked", reason=f"关闭弹窗 {detail['name']} 失败：{rec['status']}",
                    action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec),
                )
        else:
            blk = _vpd_blocker(app, obs, tree, allow_charging_only=True)
            if blk is not None:
                st, rsn, req = blk
                return obs, tree, False, rt.finish(st, reason=rsn, action_required=req, final_shot=True)
            texts = visible_texts(tree)
            if app.states.is_state(obs.get("page"), home_state) and "停车场信息加载失败" not in texts and not _has_loading_marker(tree):
                return obs, tree, True, None
            use_search_back = bool(
                search_back and search_back in app.targets
                and resolve_target(app, search_back, tree, obs)[2].get("status") == "found"
            )
            if use_search_back:
                ok, rec = rt.send_tap(f"exit_search_{hop + 1}", search_back, tree, obs)
            else:
                ok, rec = rt.send_back(f"back_to_home_{hop + 1}")
            if not ok:
                return obs, tree, False, rt.finish(
                    "blocked", reason=f"退回 VPD 首页失败：{rec['status']}",
                    action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec),
                )
        rt.sleep(0.35)
        obs, tree = rt.observe_fast(f"{rt.prefix}_return_home_{hop + 1}")
    halted = rt.check_challenge(obs, tree, stage="退回 VPD 首页")
    if halted is not None:
        return obs, tree, False, halted
    blk = _vpd_blocker(app, obs, tree, allow_charging_only=True)
    if blk is not None:
        st, rsn, req = blk
        return obs, tree, False, rt.finish(st, reason=rsn, action_required=req, final_shot=True)
    texts = visible_texts(tree)
    if app.states.is_state(obs.get("page"), home_state) and "停车场信息加载失败" not in texts and not _has_loading_marker(tree):
        return obs, tree, True, None
    return obs, tree, False, None


def enter_vpd_app(ws, app, device, *, authorize=None, vin_tail: Optional[str] = None,
                  account_secret: Optional[str] = None, password_secret: Optional[str] = None,
                  ensure_home: bool = False, cold_start: bool = False, auto_login: bool = True,
                  timeout_s: float = 25.0, store: Optional[RunStore] = None, sleep=None,
                  _ctx: Optional[RunContext] = None) -> dict:
    """原子进入 VPD 首页能力（配置由 app.json capabilities.vpd_nav 声明；默认遇未登录自动登录，可选顺带按 --vin-tail 切车或 --cold-start 冷启重拉）。"""
    t0 = time.monotonic()
    nav = _require_vpd_nav(app, "vpd_ready")
    home_state = nav["vpd_home_state"]
    timeout = validate_timeout(timeout_s, max_s=120.0)
    vin = validate_vin_tail(vin_tail) if vin_tail is not None else None

    granted = set(authorize or [])
    if vin is not None and "vehicle_selection" not in granted:
        return {
            "app": app.id,
            "device": device.spec,
            "status": "authorization_required",
            "reason": "传入 --vin-tail 切车属于 vehicle_selection 副作用，须显式传入 --authorize vehicle_selection",
            "vin_tail": vin,
            "action_required": False,
            "actions": 0,
            "elapsed_s": round(time.monotonic() - t0, 2),
            "steps": [],
        }

    extra_start = {}
    if vin is not None:
        extra_start["vin_tail"] = vin
    if cold_start:
        extra_start["cold_start"] = True

    rt = CapabilityRuntime.open(
        ws, app, device,
        kind="enter_vpd", capability="enter_vpd", prefix="ev", granted=granted,
        store=store, sleep=sleep, _ctx=_ctx,
        extra_start=(extra_start or None),
        classify=lambda a, o, t: _classify_screen(a, o, t), t0=t0,
    )

    base_finish = rt.finish

    def finish(status: str, *, method: Optional[str] = None, reason: Optional[str] = None,
               park_name: Optional[str] = None, action_required: bool = False,
               final_shot: bool = False, extra: Optional[dict] = None) -> dict:
        fields = {
            **({"method": method} if method else {}),
            **({"park_name": park_name} if park_name else {}),
            **({"vin_tail": vin} if vin else {}),
        }
        return base_finish(
            status, reason=reason, action_required=action_required, final_shot=final_shot,
            fields=fields, event_fields={"method": method, "park_name": park_name}, extra=extra,
        )

    rt.finish = finish  # type: ignore[method-assign]

    obs, tree, halted = rt.unlock_and_bring_to_foreground(
        timeout, query_error_reason="查询不到锁屏状态，未下发导航动作", replay_launch_polls=4,
        cold_start=cold_start,
    )
    if halted is not None:
        return halted

    # 先清理良性弹窗与未登录态（含弹窗关闭后才暴露登录页或无「爱车」落地页的场景，共享同一 ctx 预算）
    login_attempted = False
    for _ in range(3):
        halted = rt.check_challenge(obs, tree)
        if halted is not None:
            return halted
        kind, detail = _classify_screen(app, obs, tree)
        if kind == "benign_dialog" and detail:
            ok_d, rec_d = rt.dismiss_benign_dialog(f"pre_dismiss_{detail['name']}", detail, tree, obs)
            if not ok_d:
                return finish("blocked", reason=f"关闭弹窗 {detail['name']} 失败：{rec_d['status']}",
                              action_required=needs_human(rec_d), final_shot=True, extra=handoff_extra(rec_d))
            rt.sleep(0.35)
            obs, tree = rt.observe_fast("ev_after_pre_dismiss")
            continue
        if kind in LOGGED_OUT_KINDS or kind == "landing_tab":
            if kind == "landing_tab" and login_attempted:
                return finish(
                    "blocked",
                    reason="已完成登录检查但仍停留在无「爱车」入口的落地页（当前账号可能未绑定车辆）",
                    action_required=True,
                    final_shot=True,
                )
            if not auto_login or "account_state" not in rt.ctx.authorized:
                if kind == "landing_tab":
                    why_login = (
                        "当前停留在无「爱车」入口的落地页（可能未登录），且本次显式禁用了自动登录，需先登录"
                        if not auto_login
                        else "当前停留在无「爱车」入口的落地页（可能未登录），需先登录（或传入 --authorize account_state）"
                    )
                else:
                    why_login = (
                        "当前处于未登录状态，且本次显式禁用了自动登录，需先登录"
                        if not auto_login
                        else "当前处于未登录状态，需先登录（或传入 --authorize account_state）"
                    )
                return finish("login_required", reason=why_login,
                              action_required=True, final_shot=True)
            login_attempted = True
            login_res = login_app(
                ws, app, device, authorize=rt.ctx.authorized,
                account_secret=account_secret, password_secret=password_secret,
                timeout_s=min(15.0, timeout), store=rt.store, sleep=rt.sleep, _ctx=rt.ctx,
            )
            rt.steps.append({"step": "login", "status": login_res["status"], "method": login_res.get("method"),
                             "actions": login_res.get("actions", 0)})
            if login_res["status"] != "logged_in":
                login_extra = handoff_extra(login_res) or {}
                if (login_res.get("action_required") and login_res.get("status") in ("timeout", "blocked")
                        and not login_extra.get("handoff_code")):
                    login_extra["handoff_code"] = "account_login_uncertain"
                return finish(
                    login_res["status"],
                    reason=login_res.get("reason", "自动登录未完成"),
                    action_required=bool(login_res.get("action_required")),
                    final_shot=False,
                    extra={"login": login_res, **login_extra},
                )
            obs, tree = rt.observe_fast("ev_after_login")
            continue
        break

    # 若未指定切车且已在 ADS/VPD 视图上：直接检查可用 / 已可见阻塞态；若指定 --vin-tail 则先切车再核对目标车辆可用性
    if vin is None:
        pre_blk = _vpd_blocker(app, obs, tree, allow_charging_only=True)
        if pre_blk is not None:
            st, rsn, req = pre_blk
            return finish(st, reason=rsn, action_required=req, final_shot=True)
        texts = visible_texts(tree)
        if app.states.is_state(obs.get("page"), home_state) and "停车场信息加载失败" not in texts and not _has_loading_marker(tree):
            return finish("ready", method="already", park_name=read_target_text(app, "qk_home_park_name", tree, obs),
                          final_shot=False)
        subpage = _vpd_subpage_state(app, obs, tree)
        if subpage and "停车场信息加载失败" not in texts and not _has_loading_marker(tree):
            if not ensure_home:
                return finish("ready", method="already_subpage",
                              park_name=read_target_text(app, "qk_home_park_name", tree, obs),
                              final_shot=False, extra={"subpage": subpage})
            obs, tree, reached_home, ret_halted = _dismiss_vpd_subpage_to_home(rt, app, obs, tree)
            if ret_halted is not None:
                return ret_halted
            if reached_home:
                return finish("ready", method="returned_home",
                              park_name=read_target_text(app, "qk_home_park_name", tree, obs),
                              final_shot=False)

    # 如需按 --vin-tail 切车，先执行切车原子能力（共享同一 ctx 预算）
    if vin is not None:
        sw = switch_vehicle_app(ws, app, device, vin_tail=vin, authorize=granted,
                                timeout_s=min(15.0, timeout), store=rt.store, sleep=rt.sleep, _ctx=rt.ctx)
        rt.steps.append({"step": "switch_vehicle", "status": sw["status"], "vin_tail": vin,
                         "current_vehicle": sw.get("current_vehicle")})
        if sw["status"] != "switched":
            return finish(sw["status"], reason=sw.get("reason", "切换目标车辆未完成"),
                          action_required=bool(sw.get("action_required")), final_shot=False,
                          extra={"switch_vehicle": sw, **(handoff_extra(sw) or {})})
        obs, tree = rt.observe_fast("ev_after_switch")

    # 导航至爱车页并定位 ADS 入口（找不到时受控上滑最多 3 次）
    obs, tree, halted = _ensure_car_tab(rt, obs, tree, timeout)
    if halted is not None:
        return halted

    ads_loc = None
    for scroll_i in range(4):
        _, _, ads_loc = resolve_target(app, "qk_ads", tree, obs)
        if ads_loc.get("status") == "found":
            break
        if scroll_i == 3:
            break
        ok, rec = rt.send_swipe(f"scroll_ads_{scroll_i + 1}", tree, direction="up")
        if not ok:
            return finish("blocked", reason=f"上滑查找 ADS 入口失败：{rec['status']}",
                          action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))
        rt.sleep(0.35)
        obs, tree = rt.observe_fast(f"ev_scroll_ads_{scroll_i + 1}")
        halted = rt.check_challenge(obs, tree, stage="上滑查找 ADS 入口")
        if halted is not None:
            return halted
        obs, tree, halted = rt.clear_benign_dialogs(obs, tree, prefix="ads_dismiss", stage="上滑查找 ADS 入口")
        if halted is not None:
            return halted

    if not ads_loc or ads_loc.get("status") != "found":
        return finish("blocked", reason="爱车页未找到 ADS 入口（qk_ads）", action_required=False, final_shot=True)

    ok, rec = rt.send_tap("tap_ads", "qk_ads", tree, obs)
    if not ok and ("sent" not in rec or rec.get("sent") is False):
        chk_obs, chk_tree = rt.observe_fast("ev_tap_ads_blocked_check")
        if rt.classify(app, chk_obs, chk_tree)[0] == "benign_dialog":
            obs, tree, halted = rt.clear_benign_dialogs(chk_obs, chk_tree, prefix="tap_ads_dismiss", stage="点击 ADS")
            if halted is not None:
                return halted
            ok, rec = rt.send_tap("tap_ads_retry", "qk_ads", tree, obs)
    if not ok:
        return finish("blocked", reason=f"点击 ADS 失败：{rec['status']}",
                      action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))

    # 快速轮询进入 VPD 首页或明确阻塞状态（安全码 / 停车场信息加载失败 / 良性弹窗 / 定位权限未开启 / 仅充电服务）
    home_no_park_hits = [0]
    subpage_dismiss_attempted = [False]

    def _check_vpd(o, t, k, d, pn):
        blk = _vpd_blocker(app, o, t, allow_charging_only=(pn >= 3))
        if blk is not None:
            st, rsn, req = blk
            return finish(st, reason=rsn, action_required=req, final_shot=True)
        if app.states.is_state(o.get("page"), home_state):
            if "停车场信息加载失败" in visible_texts(t) or _has_loading_marker(t):
                home_no_park_hits[0] = 0
                return None
            park = read_target_text(app, "qk_home_park_name", t, o)
            if park:
                return finish("ready", method="entered", park_name=park, final_shot=True)
            home_no_park_hits[0] += 1
            if home_no_park_hits[0] >= 2:
                return finish("ready", method="entered", park_name=None, final_shot=True)
            return None
        subpage = _vpd_subpage_state(app, o, t)
        if subpage and "停车场信息加载失败" not in visible_texts(t) and not _has_loading_marker(t):
            home_no_park_hits[0] = 0
            if not ensure_home:
                return finish("ready", method="entered_subpage",
                              park_name=read_target_text(app, "qk_home_park_name", t, o),
                              final_shot=True, extra={"subpage": subpage})
            if not subpage_dismiss_attempted[0]:
                subpage_dismiss_attempted[0] = True
                o2, t2, reached_home, ret_halted = _dismiss_vpd_subpage_to_home(rt, app, o, t)
                if ret_halted is not None:
                    return ret_halted
                if reached_home:
                    return finish("ready", method="returned_home",
                                  park_name=read_target_text(app, "qk_home_park_name", t2, o2),
                                  final_shot=True)
            return finish(
                "blocked",
                reason=f"点击 ADS 后停留在 VPD 子页（{subpage}），尝试退回 VPD 首页未成功",
                action_required=True,
                final_shot=True,
                extra={"subpage": subpage},
            )
        home_no_park_hits[0] = 0
        return None

    return rt.poll_until(
        "ev_poll", timeout, 0.45, _check_vpd,
        replay_max_polls=4, handle_benign_dialogs=True, dismiss_prefix="post_dismiss",
        check_challenges=True, challenge_stage="点击 ADS",
        on_timeout=lambda o, t, k, d: finish("timeout", reason=f"点击 ADS 后 {timeout}s 内未进入 VPD 首页",
                                             action_required=True, final_shot=True),
    )


import re

_LOADING_MARKERS = ("正在加载", "加载中", "搜索中")
_FLOOR_RE = re.compile(r"^(?:[BLF]\d+层?|负?\d+层)$", re.IGNORECASE)
_SPOT_CODE_RE = re.compile(r"^[A-Za-z]{0,4}\d+[A-Za-z0-9_-]*$")
_ROW_METADATA_LABELS = frozenset({"路线", "去这里", "默认", "收藏", "已收藏", "上车点", "下车点", "电梯口", "充电桩"})


def _extract_matched_spot_row(app, tree, obs, query: str, mode: str) -> tuple[str, Optional[dict], Optional[str]]:
    """Extract unique matched spot/waypoint row from SearchPoiPage without borrowing neighbour rows."""
    if tree is None or tree.status != "ok":
        return "pending", None, None
    park_name = read_target_text(app, "qk_search_same_park_result_header", tree, obs)
    if mode == "name" and "qk_search_name_result_row" in app.targets:
        _, _, loc = resolve_target(app, "qk_search_name_result_row", tree, obs)
        if loc.get("status") == "ambiguous":
            return "ambiguous", None, park_name
        if loc.get("status") == "found":
            node = hit_node(tree, loc)
            cards = list(row_card_texts(tree, node)) if node else []
            if query not in cards:
                return "none", None, park_name
            floor = next((t for t in cards if _FLOOR_RE.fullmatch(t)), None)
            code = next((t for t in cards if t != query and t != floor and _SPOT_CODE_RE.fullmatch(t)), None)
            return "found", {
                "name": query,
                "floor": floor,
                "code": code or query,
                "has_route_entry": "路线" in cards or "去这里" in cards,
                "card_texts": cards,
            }, park_name
    # Fallback structural scan across searchPoiSpot_* / SearchPoiPage rows for code or general matches
    rows = []
    for n in tree.nodes:
        if not (tree.visible_rect(n) and tree.visible_lineage(n)):
            continue
        if n.id.startswith("searchPoiSpot_") or (n.type == "Row" and any(a.id == "search_list" for a in tree.ancestors(n))):
            texts = [t.strip() for t in tree.subtree_texts(n) if (t or "").strip()]
            if mode == "code":
                code_candidates = [
                    t for t in texts
                    if not _FLOOR_RE.fullmatch(t) and t not in _ROW_METADATA_LABELS
                    and (_SPOT_CODE_RE.fullmatch(t) or "-" in t)
                ]
                matched = any(query == t or t.endswith(f"-{query}") for t in code_candidates)
            else:
                name_candidates = [
                    t for t in texts
                    if not _FLOOR_RE.fullmatch(t) and t not in _ROW_METADATA_LABELS
                ]
                matched = query in name_candidates
            if matched:
                rows.append((n, texts))
    # Deduplicate ancestor/descendant wrappers keeping innermost row
    leaf_rows = [
        (n, ts) for n, ts in rows
        if not any(other.idx != n.idx and tree.is_within(other, n) for other, _ in rows)
    ]
    if len(leaf_rows) > 1:
        return "ambiguous", None, park_name
    if len(leaf_rows) == 1:
        _, cards = leaf_rows[0]
        floor = next((t for t in cards if _FLOOR_RE.fullmatch(t)), None)
        code = next((t for t in cards if t != floor and _SPOT_CODE_RE.fullmatch(t)), query)
        return "found", {
            "name": cards[0] if cards else query,
            "floor": floor,
            "code": code,
            "has_route_entry": "路线" in cards or "去这里" in cards,
            "card_texts": cards,
        }, park_name
    return "none", None, park_name


def search_spot_app(ws, app, device, *, query: str, mode: str = "name",
                    expect_park: Optional[str] = None, vin_tail: Optional[str] = None,
                    authorize=None, timeout_s: float = 15.0,
                    store: Optional[RunStore] = None, sleep=None,
                    _ctx: Optional[RunContext] = None) -> dict:
    """P1 原子车位/路点搜索能力（含 #322 显式 ENTER 提交检索与 4 帧签名稳态判空修复）。"""
    t0 = time.monotonic()
    _require_vpd_nav(app, "search_spot")
    q = "" if query is None else str(query)
    if not q or any(ch.isspace() for ch in q):
        raise ValueError("--query 须为非空且不含空白字符的字符串")
    if mode not in ("name", "code"):
        raise ValueError("--mode 须为 name 或 code")
    timeout = validate_timeout(timeout_s, max_s=60.0)
    vin = validate_vin_tail(vin_tail) if vin_tail is not None else None
    granted = set(authorize or [])
    if vin is not None and "vehicle_selection" not in granted:
        return {
            "app": app.id, "device": device.spec, "status": "authorization_required",
            "reason": "传入 --vin-tail 切车须显式传入 --authorize vehicle_selection",
            "query": q, "mode": mode, "action_required": False, "actions": 0,
            "elapsed_s": round(time.monotonic() - t0, 2), "steps": [],
        }

    rt = CapabilityRuntime.open(
        ws, app, device,
        kind="search_spot", capability="search_spot", prefix="ss", granted=granted,
        store=store, sleep=sleep, _ctx=_ctx,
        extra_start={"query": q, "mode": mode, **({"vin_tail": vin} if vin else {})},
        classify=lambda a, o, t: _classify_screen(a, o, t), t0=t0,
    )
    base_finish = rt.finish

    def finish(status: str, *, reason: Optional[str] = None, park_name: Optional[str] = None,
               matched_row: Optional[dict] = None, action_required: bool = False,
               final_shot: bool = False, extra: Optional[dict] = None) -> dict:
        fields = {
            "query": q, "mode": mode,
            **({"park_name": park_name} if park_name else {}),
            **({"matched_row": matched_row} if matched_row is not None else {}),
        }
        return base_finish(
            status, reason=reason, action_required=action_required, final_shot=final_shot,
            fields=fields, event_fields={"query": q, "mode": mode, "park_name": park_name}, extra=extra,
        )

    rt.finish = finish  # type: ignore[method-assign]

    ev = enter_vpd_app(ws, app, device, authorize=granted, vin_tail=vin,
                       timeout_s=min(25.0, max(timeout, 10.0)), store=rt.store, sleep=rt.sleep, _ctx=rt.ctx)
    rt.steps.append({"step": "ensure_vpd", "status": ev["status"], "method": ev.get("method")})
    if ev["status"] != "ready":
        return finish(ev["status"], reason=ev.get("reason", "未能进入 VPD 页面"),
                      action_required=bool(ev.get("action_required")), final_shot=False,
                      extra=handoff_extra(ev))

    obs, tree = rt.observe_fast("ss_before_entry")
    if not app.states.is_state(obs.get("page"), "qk_spot_search"):
        ok, rec = rt.send_tap("open_search", "qk_search_entry", tree, obs)
        if not ok:
            return finish("blocked", reason=f"点击搜索入口失败：{rec['status']}",
                          action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))
        rt.sleep(0.35)
        obs, tree = rt.observe_fast("ss_after_open")

    # 聚焦、按需清空并输入查询词（遇 IME 遮挡自动 back 重试一次）
    input_ok = False
    for attempt in range(2):
        tid, target, loc = resolve_target(app, "qk_search_input", tree, obs)
        if loc.get("status") != "found":
            return finish("blocked", reason=f"未定位到搜索输入框：{loc.get('status')}", final_shot=True)
        node = hit_node(tree, loc)
        hint = (node.attrs.get("hint") or "") if node else ""
        existing = (node.text or "") if node else ""
        if existing and existing != hint:
            c_att = {"action": "input", "step_id": "ss_clear_query"}
            c_tap = {"tree": tree, "loc": loc, "target": target, "target_ref": "qk_search_input",
                     "page": obs.get("page"), "layout": obs.get("layout"),
                     "observed_action_epoch": rt.last_obs_epoch}
            c_res = rt.dispatcher.send("clear_text", *loc["point"], len(existing) + 4,
                                       preconditions=rt.dispatcher.app_conditions("input"), att=c_att, tap=c_tap)
            if not c_res.ok:
                c_st = c_att.get("status") or c_res.error_class or "clear_failed"
                if c_st == "target_obscured" and attempt == 0:
                    rt.send_back("ss_dismiss_ime_clear")
                    rt.sleep(0.25)
                    obs, tree = rt.observe_fast("ss_retry_after_clear_back")
                    continue
                return finish("blocked", reason=f"清空搜索输入框失败：{c_st}",
                              action_required=bool(c_att.get("action_required")), final_shot=True,
                              extra={"trigger_status": c_st, **({"error_class": c_res.error_class} if c_res.error_class else {})})
            rt.sleep(0.2)
            obs, tree = rt.observe_fast("ss_after_clear")
            tid, target, loc = resolve_target(app, "qk_search_input", tree, obs)
            if loc.get("status") != "found":
                return finish("blocked", reason="清空后重新定位搜索框失败", final_shot=True)

        i_att = {"action": "input", "step_id": "ss_input_query",
                 "dispatch_coordinates": {"system": "px", "point": loc["point"]}}
        i_tap = {"tree": tree, "loc": loc, "target": target, "target_ref": "qk_search_input",
                 "page": obs.get("page"), "layout": obs.get("layout"),
                 "observed_action_epoch": rt.last_obs_epoch}
        i_res = rt.dispatcher.send("input_text", *loc["point"], q,
                                   preconditions=rt.dispatcher.app_conditions("input"), att=i_att, tap=i_tap)
        if i_res.ok:
            rt.steps.append({"step": "input_query" if attempt == 0 else "input_query_retry",
                             "target": tid, "status": "ok", "action_required": False})
            input_ok = True
            break
        st = i_att.get("status") or i_res.error_class or "failed"
        if st == "target_obscured" and attempt == 0:
            rt.send_back("ss_dismiss_ime_retry")
            rt.sleep(0.25)
            obs, tree = rt.observe_fast("ss_after_ime_back")
            continue
        return finish("blocked", reason=f"输入搜索关键词失败：{st}",
                      action_required=bool(i_att.get("action_required")), final_shot=True,
                      extra={"trigger_status": st, **({"error_class": i_res.error_class} if i_res.error_class else {})})

    if not input_ok:
        return finish("blocked", reason="输入搜索关键词未完成", final_shot=True)

    # #322 缺陷 1 根治：显式发送 ENTER（keyEvent 2054）触发检索提交
    ok_sub, rec_sub = rt.send_key("submit_search", "enter")
    if not ok_sub:
        return finish("blocked", reason=f"提交搜索（ENTER）失败：{rec_sub['status']}",
                      action_required=needs_human(rec_sub), final_shot=True, extra=handoff_extra(rec_sub))

    # #322 缺陷 2 根治：基于可见文本签名连续 >=4 帧稳态（遇加载提示自动清零计数）判定空结果，严禁 poll_n>=3 早判
    quiescence = {"prev_sig": None, "stable_frames": 0}
    min_stable = 2 if device.kind == "replay" else 4

    def _eval_search(o, t, k, d, pn):
        texts = visible_texts(t)
        if _has_loading_marker(t, _LOADING_MARKERS):
            quiescence["prev_sig"] = None
            quiescence["stable_frames"] = 0
            return None
        row_st, row_data, park = _extract_matched_spot_row(app, t, o, q, mode)
        if row_st == "pending":
            quiescence["prev_sig"] = None
            quiescence["stable_frames"] = 0
            return None
        if row_st == "ambiguous":
            return finish("ambiguous", park_name=park, reason=f"关键词 {q!r} 命中多条结果行，拒绝消歧猜测", final_shot=True)
        if row_st == "found":
            if expect_park and park and park != expect_park:
                return finish("park_mismatch", park_name=park, matched_row=row_data,
                              reason=f"命中结果所属园区 {park!r} 与预期 {expect_park!r} 不符", final_shot=True)
            return finish("found", park_name=park, matched_row=row_data, final_shot=True)
        sig = tuple(sorted(texts))
        if sig == quiescence["prev_sig"]:
            quiescence["stable_frames"] += 1
        else:
            quiescence["prev_sig"] = sig
            quiescence["stable_frames"] = 1
        if quiescence["stable_frames"] >= min_stable:
            return finish("empty_result", reason=f"检索提交后连续 {quiescence['stable_frames']} 帧结果区稳定无匹配项",
                          final_shot=True)
        return None

    return rt.poll_until(
        "ss_poll", timeout, 0.5, _eval_search,
        replay_max_polls=5, handle_benign_dialogs=True, dismiss_prefix="ss_dismiss",
        check_challenges=True, challenge_stage="提交搜索",
        on_timeout=lambda o, t, k, d: finish("timeout", reason=f"搜索 {q!r} 在 {timeout}s 内未收敛到稳定结果",
                                             action_required=False, final_shot=True),
    )


def start_plan_app(ws, app, device, *, mode: str = "default_spot", query: Optional[str] = None,
                   vin_tail: Optional[str] = None, authorize=None, timeout_s: float = 25.0,
                   store: Optional[RunStore] = None, sleep=None,
                   _ctx: Optional[RunContext] = None) -> dict:
    """P1 原子算路能力（只到算路结果页，绝不触碰「开始」控车；依赖 #321 卡片动作语义解耦）。"""
    t0 = time.monotonic()
    _require_vpd_nav(app, "start_plan")
    if mode not in ("default_spot", "search"):
        raise ValueError("--mode 须为 default_spot 或 search")
    if mode == "search" and (not query or any(ch.isspace() for ch in str(query))):
        raise ValueError("mode=search 时须提供非空且无空白的 --query")
    timeout = validate_timeout(timeout_s, max_s=90.0)
    vin = validate_vin_tail(vin_tail) if vin_tail is not None else None
    granted = set(authorize or [])
    if vin is not None and "vehicle_selection" not in granted:
        return {
            "app": app.id, "device": device.spec, "status": "authorization_required",
            "reason": "传入 --vin-tail 切车须显式传入 --authorize vehicle_selection",
            "mode": mode, "action_required": False, "actions": 0,
            "elapsed_s": round(time.monotonic() - t0, 2), "steps": [],
        }

    rt = CapabilityRuntime.open(
        ws, app, device,
        kind="start_plan", capability="start_plan", prefix="sp", granted=granted,
        store=store, sleep=sleep, _ctx=_ctx,
        extra_start={"mode": mode, **({"query": query} if query else {}), **({"vin_tail": vin} if vin else {})},
        classify=lambda a, o, t: _classify_screen(a, o, t), t0=t0,
    )
    base_finish = rt.finish

    def finish(status: str, *, reason: Optional[str] = None, start_enabled: Optional[bool] = None,
               action_required: bool = False, final_shot: bool = False, extra: Optional[dict] = None) -> dict:
        fields = {
            "mode": mode,
            **({"query": query} if query else {}),
            **({"start_enabled": start_enabled} if start_enabled is not None else {}),
        }
        return base_finish(
            status, reason=reason, action_required=action_required, final_shot=final_shot,
            fields=fields, event_fields={"mode": mode, "start_enabled": start_enabled}, extra=extra,
        )

    rt.finish = finish  # type: ignore[method-assign]

    if mode == "default_spot":
        nav = _vpd_nav_cfg(app)
        home_state = nav["vpd_home_state"]
        ev = enter_vpd_app(ws, app, device, authorize=granted, vin_tail=vin, ensure_home=True,
                           timeout_s=min(25.0, timeout), store=rt.store, sleep=rt.sleep, _ctx=rt.ctx)
        rt.steps.append({"step": "ensure_vpd", "status": ev["status"], "method": ev.get("method")})
        if ev["status"] != "ready":
            return finish(ev["status"], reason=ev.get("reason", "未能进入 VPD 首页"),
                          action_required=bool(ev.get("action_required")), final_shot=False,
                          extra=handoff_extra(ev))
        obs, tree = rt.observe_fast("sp_home")
        if not app.states.is_state(obs.get("page"), home_state):
            rt.send_back("sp_back_to_home")
            rt.sleep(0.35)
            obs, tree = rt.observe_fast("sp_after_back")
        ok, rec = rt.send_tap("plan_default", "qk_default_spot", tree, obs)
        if not ok:
            return finish("blocked", reason=f"点击默认车位失败：{rec['status']}",
                          action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))
    else:
        ss = search_spot_app(ws, app, device, query=str(query), mode="name", vin_tail=vin,
                             authorize=granted, timeout_s=min(20.0, timeout),
                             store=rt.store, sleep=rt.sleep, _ctx=rt.ctx)
        rt.steps.append({"step": "search_spot", "status": ss["status"]})
        if ss["status"] != "found":
            return finish(ss["status"], reason=ss.get("reason", "未找到目标车位，无法发起算路"),
                          action_required=bool(ss.get("action_required")), final_shot=False,
                          extra=handoff_extra(ss))
        obs, tree = rt.observe_fast("sp_search_hit")
        route_target = "qk_spot_route_btn" if "qk_spot_route_btn" in app.targets else {
            "label": "sp:route_btn", "side_effect": "route_planning",
            "strategies": [{"kind": "text", "value": "路线"}, {"kind": "text", "value": "去这里"}],
        }
        ok, rec = rt.send_tap("tap_route", route_target, tree, obs)
        if not ok:
            return finish("blocked", reason=f"点击路线按钮失败：{rec['status']}",
                          action_required=needs_human(rec), final_shot=True, extra=handoff_extra(rec))

    def _eval_plan(o, t, k, d, pn):
        texts = visible_texts(t)
        if "路线规划失败" in texts or "算路失败" in texts:
            return finish("plan_failed", reason="页面显示算路失败提示", final_shot=True)
        if app.states.is_state(o.get("page"), "qk_route_result") or "开始" in texts:
            _, _, sloc = resolve_target(app, "qk_start", t, o)
            snode = hit_node(t, sloc) if sloc.get("status") == "found" else None
            op_val = None
            if snode is not None:
                try:
                    op_val = bool(snode.enabled) and float(snode.attrs.get("opacity", "1.0")) >= 1.0
                except (TypeError, ValueError):
                    op_val = bool(snode.enabled)
            return finish("planned", start_enabled=op_val, final_shot=True)
        return None

    return rt.poll_until(
        "sp_poll", timeout, 0.5, _eval_plan,
        replay_max_polls=4, handle_benign_dialogs=True, dismiss_prefix="sp_dismiss",
        check_challenges=True, challenge_stage="等待算路结果",
        on_timeout=lambda o, t, k, d: finish("timeout", reason=f"发起算路后 {timeout}s 内未到达算路结果页",
                                             action_required=False, final_shot=True),
    )
