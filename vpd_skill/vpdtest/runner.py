"""回归执行：前置检查 → 执行步骤 → 清理 → 断言判定 → 报告 → 经验候选。"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from . import __version__
from . import layout as layout_mod
from . import safety as safety_mod
from . import sysdialog as sysdialog_mod
from . import unlock as unlock_mod
from .capability_runtime import CHALLENGE_HALT_STATUSES
from .cases import (
    assertion_spec_hash,
    assertions_semantic_hash,
    case_capability_authorizations,
    condition_issues,
    content_hash,
    dependency_hash,
    execution_structure_issues,
    iter_case_steps,
    require_review,
    review_context,
    review_status,
)
from .conditions import definitions
from .evidence import collect_run_metrics, collect_run_verdict_evidence, list_obs_ids, safe_rel_evidence_path
from .execute import Executor, capability_handoff, halts_sequence, unresolved_takeover
from .experience import ExperienceStore
from .keep_awake import DEFAULT_KEEP_AWAKE_MIN, ensure_keep_awake, restore_keep_awake, validate_keep_awake_min
from .knowledge import KnowledgeStore
from .observe import RunStore
from .outcomes import PASSED, load_observation
from .params import Params
from . import runtime_data
from .report import render_run
from .report_html import render_diagnostic_html, render_run_html
from .run_diagnostic import RunDiagnostic
from .util import now_iso, read_json, read_jsonl, write_json
from .verdict import (
    ATTR_LABEL,
    LABEL,
    case_verdict,
    evaluate_assertion,
    oracle_guards,
    select_applicability,
    step_oracle_refs,
)
from .workspace import RunContext, Workspace


def _env_check(case: dict, facts: dict, pre_layout: dict) -> dict:
    unmet = [{"key": k, "required": v, "actual": facts.get(k)}
             for k, v in case.get("env_requirements", {}).items() if facts.get(k) != v]
    unmet += layout_mod.check_requirements(case.get("layout_requirements", {}), pre_layout)
    return {"ok": not unmet, "facts": facts, "required": case.get("env_requirements", {}), "unmet": unmet,
            "layout": {"required": case.get("layout_requirements", {}), "display_profile": pre_layout}}


def run_facts(app, pre: dict, declared: dict) -> dict:
    """调度环境投影：身份、版本、形态必须实测；业务声明只参与既有整例门禁。
    产品判据另绑定 oracle_facts，不能把 --env 当当前观测。"""
    disp = pre.get("display") or {}
    measured = {"app": app.id, "app_version": pre.get("app_version"), "device_form": disp.get("device_form")}
    out = {k: v for k, v in (declared or {}).items() if v not in (None, "")}
    out.update({k: v if v not in (None, "") else None for k, v in measured.items()})
    return out


def cleanup_dispatch_owned(steps: list, owner: str) -> bool:
    """Only the named main user-data action's primary/clear send grants cleanup ownership.

    Unknown send outcomes may have changed data. Lookup scrolling and dialog
    recovery alone do not create ownership of the requested user-data mutation.
    """
    source = next((s for s in steps if s["step_id"] == owner), {})
    return any(bool(record) and record.get("sent") is not False
               for attempt in source.get("attempts", [])
               for record in (attempt.get("dispatch"), attempt.get("clear")) if isinstance(record, dict))


def build_case_spec_dict(case: dict) -> dict:
    """Build compact human-review spec projection from a loaded case definition."""
    return {
        "goal": case.get("goal") or "",
        "preconditions": [str(p) for p in (case.get("preconditions") or []) if p],
        "steps": [
            {"id": s.get("id") or "", "action": s.get("action") or "", "desc": s.get("desc") or ""}
            for s in (case.get("steps") or []) if isinstance(s, dict)
        ],
        "expected": [
            {"id": a.get("id") or "", "at": a.get("at") or "", "desc": a.get("desc") or ""}
            for a in (case.get("assertions") or []) if isinstance(a, dict) and not a.get("advisory")
        ],
    }


def _step_triggers_motion(st: dict, app, _seen: Optional[set[str]] = None) -> bool:
    if not isinstance(st, dict):
        return False
    if st.get("motion_boundary") is True or st.get("side_effect") == "vehicle_motion":
        return True
    action = st.get("action")
    raw_t = st.get("target")
    if raw_t is not None:
        if isinstance(raw_t, str):
            tgt = (app.targets.get(raw_t) or {})
        elif isinstance(raw_t, dict):
            tgt = raw_t
        else:
            tgt = {}
        if tgt.get("side_effect") == "vehicle_motion":
            return True
    if action == "flow":
        flow_name = st.get("flow")
        if not isinstance(flow_name, str) or not flow_name:
            return False
        seen = set() if _seen is None else set(_seen)
        if flow_name in seen:
            return False
        seen.add(flow_name)
        flow_def = (getattr(app, "flows", None) or {}).get(flow_name) or {}
        return any(_step_triggers_motion(sub, app, seen) for sub in (flow_def.get("steps") or []))
    return False


def run_case(ws: Workspace, case_id: Optional[str] = None, case: Optional[dict] = None, device_spec: Optional[str] = None,
             overlay=None, env: Optional[dict] = None, run_id: Optional[str] = None, propose: bool = False,
             authorize: Optional[list] = None, supervisor: Optional[str] = None, require_asset_review: bool = False,
             runtime_values: Optional[dict] = None, keep_awake_min: Optional[float] = DEFAULT_KEEP_AWAKE_MIN,
             restore_screen_off: bool = False, runs_dir: Optional[Path] = None,
             dry_run_before_motion: bool = False) -> dict:
    case = case or ws.load_case(case_id)
    app = ws.app(case["app"])
    keep_awake_min = validate_keep_awake_min(keep_awake_min)
    # 定义错误先拒绝，不能先解锁或关闭系统弹窗，再发现步骤无法唯一解释。
    structure_issues = execution_structure_issues(case, app)
    if structure_issues:
        raise ValueError(f"执行结构无效：{structure_issues}")
    runtime_values = runtime_data.prepare(case, runtime_values)
    problems = condition_issues(case, app)
    if problems:
        raise ValueError(f"条件定义无效：{problems}")
    condition_defs = definitions(case, app)
    knowledge, policy = KnowledgeStore(ws.root).snapshot(), ws.policy()
    for item in case.get("assertions", []) + [s for s, _, _ in iter_case_steps(case, app)]:
        oracle_guards(item.get("oracle_refs", []), knowledge)  # 定义错误在任何设备操作之前拒绝。
    context = review_context(ws, app)
    asset_review = (require_review if require_asset_review else review_status)(ws, case, knowledge, app, policy, context)
    diagnostic = RunDiagnostic()
    t_run_start = time.monotonic()
    phase_ms: dict[str, float] = {}
    try:
        runs_root = Path(runs_dir) if runs_dir is not None else ws.runs_dir
        store = RunStore(runs_root, run_id, kind="run", on_allocated=diagnostic.allocated)
        diagnostic.phase = "device"
        device = ws.device(device_spec, state_path=store.dir / "replay_state.json")
        device_switch = getattr(device, "device_switch", None)
        if isinstance(device_switch, dict):
            store.event("device_auto_switched", **device_switch)
        xstore = ExperienceStore(ws.root, app.id, runs_dir=ws.runs_dir)
        overlay = overlay or xstore.overlay()
        diagnostic.phase = "context"
        ctx = RunContext(ws, app, device, store, overlay, mode="regression", policy=policy,
                         layout_cfg=context["layout"], dialogs=context["system_dialogs"].get("dialogs") or {})
        diagnostic.context = ctx
        ctx.conditions = condition_defs
        ctx.read_case = case
        # 使用审核检查的同一输入快照；前置检查后再绑定实测事实
        started = now_iso()
        # steps/title 供控制台进度面板显示总步数与标题；只记步骤 id 与动作名，不含目标/文字等内容
        diagnostic.phase = "run_start"
        store.event("run_start", case=case["id"], title=case.get("title"), device=device.spec,
                    overlay=overlay.describe(),
                    steps=[{"id": s["id"], "action": s["action"]} for s in case.get("steps", [])])

        diagnostic.phase = "preflight"
        t_pre = time.monotonic()
        pre = device.preflight(app.bundle)
        device_facts = device.env_facts()
        declared = {**device_facts, **(env or {})}
        facts = run_facts(app, pre, declared)
        pre_layout = layout_mod.profile(None, pre.get("display"), ctx.observer.layout_cfg)
        envc = _env_check(case, facts, pre_layout)
        screen_checks = {"screen_awake", "screen_unlocked"}
        if envc["ok"] and not any(c.get("execution_error") for c in pre["checks"]) and any(c["check"] in screen_checks and not c["ok"] for c in pre["checks"]) and all(
                c["ok"] for c in pre["checks"] if c["check"] not in screen_checks):
            before_checks = [dict(c) for c in pre["checks"]]
            unlocked = unlock_mod.unlock_device(ws, device, store, dispatcher=ctx.dispatcher)
            if unlocked["status"] == "unlocked":
                pre = device.preflight(app.bundle)
                facts = run_facts(app, pre, declared)
                pre_layout = layout_mod.profile(None, pre.get("display"), ctx.observer.layout_cfg)
                envc = _env_check(case, facts, pre_layout)
            else:
                pre["checks"].append({"check": "unlock_capability", "ok": False,
                                      "error_class": unlocked["status"], "value": unlocked.get("reason"),
                                      **({"execution_error": unlocked["execution_error"]} if unlocked.get("execution_error") else {})})
            pre["unlock"] = unlocked
            store.event("preflight_before_unlock", checks=before_checks)

        # 系统弹窗检查：锁屏/前台/安装检查看不见盖在屏幕上的系统弹窗（2026-10-08 真机：USB 连接方式弹窗
        # preflight 全绿却两次阻塞 S1）。先按窗口名快查已登记弹窗，命中才做整屏诊断并用原子能力关闭；
        # 未命中/查询失败不阻塞，动作后的 unobservable 恢复会用完整诊断兜底。
        if pre.get("ok") and envc["ok"]:
            pre["system_dialog"] = sysdialog_mod.preflight_dialog_check(ws, device, store, dispatcher=ctx.dispatcher,
                                                         dialogs=ctx.observer.dialogs, app_id=app.id)
            dialog = pre["system_dialog"]
            dispatches = dialog.get("dispatches", [dialog["dismiss"]] if "dismiss" in dialog else [])
            dialog_meta = (dialog.get("diagnosis") or {}).get("dialog") or {}
            is_anomaly_dialog = dialog_meta.get("class") == "anomaly" and dialog.get("status") != "dismissed"
            if (dispatches and dialog["status"] != "dismissed") or is_anomaly_dialog:
                # A failed/uncertain dismissal or an anomaly system dialog must block preflight immediately.
                failure = next((d for d in reversed(dispatches) if not d.get("ok")), {})
                pre["ok"] = False
                pre["checks"].append({"check": "system_dialog_capability", "ok": False,
                                      "error_class": failure.get("error_class") or ("system_dialog_anomaly" if is_anomaly_dialog else dialog["status"]),
                                      "value": dialog.get("reason"),
                                      **({"execution_error": dialog["execution_error"]}
                                         if dialog.get("execution_error") else {})})

        store.event("preflight", ok=pre["ok"], checks=pre["checks"])
        ctx.observer.display = pre.get("display")  # 复用前置检查读到的显示参数，不重复查询
        # 调度兼容声明与判据事实分开。CLI --env 无时间、观测和身份，不能升级成实测。
        # Replay world 的环境仅是显式标记的合成设备事实，绝不冒充真机。
        oracle_facts = run_facts(app, pre, device_facts if device.kind == "replay" else {})
        ctx.facts = oracle_facts
        knowledge.bind(oracle_facts)
        # 参数与密钥：密钥只从环境变量/本地配置读取；缺失时判环境阻塞，不向输入框写空值
        diagnostic.phase = "authorization"
        params = Params(case.get("test_data"), ws.config.get("secrets"), store.run_id)
        params.vars.update(runtime_values)
        ctx.params = params
        unmet = [{"key": f"secret.{n}", "required": f"环境变量 VPD_SECRET_{n}", "actual": "未设置"}
                 for n in params.preflight_missing(case, app)]
        # task 类来自任务策略；其他 gated/supervised 类必须显式授予，硬禁止类无法授予。
        # supervised 类（车辆运动/车控）还要有在场监护人，vehicle_motion 还要有安全停止声明
        requested = []
        for eff in [a["effect"] if isinstance(a, dict) else a for a in case.get("authorizations", [])] + case_capability_authorizations(case, app):
            if eff not in requested:
                requested.append(eff)
        effective_requested = [eff for eff in requested if eff != "vehicle_motion"] if dry_run_before_motion else requested
        effective_granted = (set(authorize or []) - {"vehicle_motion"}) if dry_run_before_motion else set(authorize or [])
        auth = ctx.policy.check_authorizations(effective_requested, effective_granted, supervisor, case.get("safety"))
        unmet += [{"key": f"authorize.{a}", "required": "本次运行 --authorize " + a, "actual": "未授权"} for a in auth["missing"]]
        unmet += [{"key": f"authorize.{a}", "required": "不可授权（policy 硬禁止）", "actual": "用例申请"} for a in auth["not_grantable"]]
        if auth["missing_supervisor"]:
            unmet.append({"key": "supervisor", "required": f"--supervisor <在场监护人>（{'/'.join(auth['missing_supervisor'])} 需要有人在车旁监护）",
                          "actual": "未指定"})
        if "vehicle_motion" in requested and not dry_run_before_motion:
            unmet += [{"key": p["field"], "required": p["problem"], "actual": "用例未满足"}
                      for p in safety_mod.problems(case.get("safety"), app, ctx.policy)]
        if unmet:
            envc = {**envc, "ok": False, "unmet": envc["unmet"] + unmet}
        ctx.authorized = ctx.policy.effective_grants(set(effective_requested) & effective_granted)
        ctx.supervisor = supervisor
        ctx.motion = safety_mod.MotionGuard(case.get("safety"), ctx.clock, store)
        grant_sources = ctx.policy.grant_sources(ctx.authorized)
        motion_dry_run: Optional[dict] = (
            {"enabled": True, "stopped_before_step": None, "obs": None, "pre_motion_steps_ok": False}
            if dry_run_before_motion else None
        )
        if dry_run_before_motion:
            store.event("motion_dry_run_mode", enabled=True)
        store.event("authorization", requested=requested, granted=sorted(ctx.authorized), grant_sources=grant_sources,
                    supervisor=bool(supervisor))
        steps, cleanup, safety_stops, cap_results = [], [], [], []
        blocked_observation: Optional[str] = None
        keep_awake: Optional[dict] = None
        phase_ms["preflight"] = (time.monotonic() - t_pre) * 1000.0
        if pre["ok"] and envc["ok"]:
            t_ka = time.monotonic()
            keep_awake = ensure_keep_awake(device, store, min_minutes=keep_awake_min, source="run")
            phase_ms["keep_awake"] = (time.monotonic() - t_ka) * 1000.0
            ex = None
            try:
                ex = Executor(ctx)
                cap_halted = None
                t_cap = time.monotonic()
                for i, cap_req in enumerate(case.get("requires_capabilities") or []):
                    cap_id = f"CAP{i + 1}"
                    diagnostic.phase, diagnostic.step = "capability_precondition", cap_id
                    store.event("capability_precondition_start", step=cap_id,
                                capability=cap_req.get("capability") if isinstance(cap_req, dict) else cap_req)
                    cap_res = ex.run_capability(cap_req, step_id=cap_id)
                    cap_results.append(cap_res)
                    store.event("capability_precondition_done", step=cap_id, capability=cap_res.get("capability"),
                                outcome=cap_res["outcome"], capability_status=cap_res.get("capability_status"))
                    if cap_res["outcome"] not in PASSED:
                        cap_halted = cap_res
                        break
                phase_ms["capabilities"] = (time.monotonic() - t_cap) * 1000.0

                if cap_halted is not None:
                    if not cap_halted.get("final_obs"):
                        try:
                            cap_obs, _ = ctx.observe(f"{cap_halted['step_id']}:capability-halted")
                            cap_halted["terminal_obs"] = cap_obs["obs_id"]
                        except Exception:
                            pass
                    if ctx.motion.armed or ctx.motion.locked():
                        diagnostic.phase, diagnostic.step = "safety_stop", cap_halted["step_id"]
                        safety_stops.append(safety_mod.safe_stop(
                            ex,
                            "motion_timeout" if ctx.motion.locked() else "capability_precondition_failed",
                            {
                                "step": cap_halted["step_id"],
                                "capability": cap_halted.get("capability"),
                                "status": cap_halted.get("final_status"),
                            },
                        ))
                    steps = [{
                        "step_id": s["id"], "action": s["action"], "outcome": "not_run",
                        "critical": s.get("critical", True), "attempts": [], "recoveries": [], "adapted": False,
                        "oracle_refs": s.get("oracle_refs", []),
                        "final_status": "capability_precondition_failed",
                        "blocked_by": cap_halted["step_id"],
                        "reason": f"前置原子能力 {cap_halted.get('capability')} 未就绪（{cap_halted.get('capability_status')}），未执行业务步骤",
                    } for s in case["steps"]]
                else:
                    halted = None
                    t_steps = time.monotonic()
                    for st in case["steps"]:
                        if halted:
                            blocked = {"step_id": st["id"], "action": st["action"], "outcome": "not_run",
                                          "critical": st.get("critical", True), "attempts": [], "recoveries": [], "adapted": False,
                                          "oracle_refs": st.get("oracle_refs", [])}
                            if halted["outcome"] == "skipped":
                                blocked.update(final_status="required_step_skipped", blocked_by=halted["step_id"],
                                               reason="必需前置步骤因操作条件未满足而未执行，后继步骤停止")
                            # A cancelled operation is still not_run. Only gather a separate,
                            # read-only applicability observation before cleanup; never invent
                            # final_obs or reuse the old observation as a current timestamp.
                            cause = halted.get("condition") or {}
                            matched = any(a.get("at") == st["id"] and a.get("guard") == {
                                "condition": cause.get("condition"), "equals": cause.get("equals")}
                                for a in case.get("assertions", []))
                            if (halted.get("final_status") == "condition_false" and cause.get("status") == "false"
                                    and halted.get("outcome") == "skipped" and halted.get("attempts") == []
                                    and halted.get("recoveries") == [] and not cause.get("at")
                                    and matched and st.get("when") == {"condition": cause.get("condition"), "equals": cause.get("equals")}
                                    and not ctx.safety_hold and not ctx.motion.locked()):
                                diagnostic.phase, diagnostic.step = "cancelled_applicability", st["id"]
                                applicability_obs, _ = ctx.observe(f"{st['id']}:cancelled-applicability")
                                blocked["applicability_evidence"] = {
                                    "source_step": halted["step_id"], "source_obs": halted.get("final_obs"),
                                    "cancelled_obs": applicability_obs["obs_id"], "operation_guard": st["when"]}
                            if halted.get("final_status") == "dry_run_before_motion":
                                blocked.update(final_status="dry_run_before_motion", blocked_by=halted["step_id"],
                                               reason=f"dry_run_before_motion：已在 {halted['step_id']} 前安全止步，后续步骤未执行")
                            elif unresolved_takeover(halted):
                                blocked.update(blocked_by=halted["step_id"],
                                               reason="前置动作效果未知且需要人工接管，后继业务步骤停止")
                            elif capability_handoff(halted):
                                blocked.update(blocked_by=halted["step_id"],
                                               reason=f"前置原子能力 {halted.get('capability')} 需要人工接管（{halted.get('capability_status')}），后继业务步骤停止")
                            steps.append(blocked)
                            continue
                        if dry_run_before_motion and _step_triggers_motion(st, app):
                            dry_obs, _ = ctx.observe(f"{st['id']}:dry-run-before-motion")
                            stop_step = {
                                "step_id": st["id"], "action": st["action"], "outcome": "skipped",
                                "critical": st.get("critical", True), "attempts": [], "recoveries": [], "adapted": False,
                                "oracle_refs": st.get("oracle_refs", []), "final_status": "dry_run_before_motion",
                                "final_obs": dry_obs["obs_id"],
                                "reason": "dry_run_before_motion：已在首个控车/运动步骤前安全止步，未下发任何运动动作",
                            }
                            steps.append(stop_step)
                            halted = stop_step
                            if motion_dry_run is not None:
                                motion_dry_run.update(
                                    stopped_before_step=st["id"],
                                    obs=dry_obs["obs_id"],
                                    pre_motion_steps_ok=True,
                                )
                            store.event("dry_run_before_motion_stop", step=st["id"], obs=dry_obs["obs_id"])
                            continue
                        diagnostic.phase, diagnostic.step = "step_start", st["id"]
                        store.event("step_start", step=st["id"], action=st["action"])
                        diagnostic.phase = "step"
                        res = ex.run_step(st, case["id"])
                        steps.append(res)
                        diagnostic.phase = "step_done"
                        store.event("step_done", step=st["id"], outcome=res["outcome"])
                        if halts_sequence(res):
                            halted = res
                            diagnostic.phase = "safety_stop"
                            if ctx.motion.armed or ctx.motion.locked():
                                # 运动中出现关键失败或未知效果/能力接管：先安全停止，再清理，保留首次失败。
                                safety_stops.append(safety_mod.safe_stop(
                                    ex,
                                    "critical_step_failed" if res["critical"] else (
                                        "capability_handoff" if capability_handoff(res) else "action_effect_unknown"
                                    ),
                                    {"step": st["id"], "status": res.get("final_status")},
                                ))
                    phase_ms["steps"] = (time.monotonic() - t_steps) * 1000.0
                    diagnostic.phase, diagnostic.step = "safety_stop", None
                    # 超时锁住后不管 stop_at_end 都要走安全停止：它确认已停、解锁之后，清理才能继续下发
                    if ctx.motion.locked() or (ctx.motion.armed and (case.get("safety") or {}).get("stop_at_end", True)):
                        safety_stops.append(safety_mod.safe_stop(ex, "motion_timeout" if ctx.motion.locked()
                                                                 else "case_end_still_moving"))
                    cap_challenge_halt = (
                        halted is not None
                        and halted.get("capability_status") in CHALLENGE_HALT_STATUSES
                    )
                    t_clean = time.monotonic()
                    if not cap_challenge_halt:
                        for i, c in enumerate(case.get("cleanup", [])):
                            owner = c.get("after_dispatch")
                            operation = {"critical": False, "retry": 0, **c, "id": c.get("id", f"C{i + 1}")}
                            diagnostic.phase, diagnostic.step = "cleanup", operation["id"]
                            operation.pop("after_dispatch", None)
                            owned = owner is None or cleanup_dispatch_owned(steps, owner)
                            if owned:
                                res = ex.run_step(operation, case["id"])
                            else:
                                res = {"step_id": operation["id"], "action": operation["action"], "critical": False,
                                       "outcome": "skipped", "attempts": [], "recoveries": [], "adapted": False,
                                       "final_status": "cleanup_not_owned", "reason": "本次未下发所引用的用户数据动作，不清理既有数据"}
                            if owner is not None:
                                res["cleanup_guard"] = {"after_dispatch": owner, "may_have_changed_user_data": owned}
                            if res.get("final_status") == "safety_hold":
                                res.update(outcome="not_run", reason="安全停止未确认，清理暂停，需人工接管")
                            res["required"] = c.get("required", True) if owned else False
                            cleanup.append(res)
                            store.event("cleanup_done", step=res["step_id"], outcome=res["outcome"], required=res["required"])
                    phase_ms["cleanup"] = (time.monotonic() - t_clean) * 1000.0
            except (Exception, KeyboardInterrupt):
                prev_phase = diagnostic.phase
                if ex is not None and prev_phase != "safety_stop":
                    try:
                        if ctx.motion.armed or ctx.motion.locked():
                            diagnostic.phase = "safety_stop"
                            safety_stops.append(safety_mod.safe_stop(
                                ex,
                                "motion_timeout" if ctx.motion.locked() else "uncaught_exception",
                                {"step": diagnostic.step},
                            ))
                    except (Exception, KeyboardInterrupt):
                        pass  # Never mask the original failure or block keep-awake restore.
                    finally:
                        diagnostic.phase = prev_phase
                raise
            finally:
                if restore_screen_off and keep_awake:
                    keep_awake["restore"] = restore_keep_awake(device, store, keep_awake, source="run")
        else:
            keep_awake = {"status": "skipped_preflight_blocked", "requested_min": keep_awake_min, "applied": False}
            diagnostic.phase = "blocked_observation"
            blocked_obs, _ = ctx.observe("preflight-blocked")
            blocked_observation = blocked_obs["obs_id"]
            steps = [{"step_id": s["id"], "action": s["action"], "outcome": "not_run", "critical": s.get("critical", True),
                      "attempts": [], "recoveries": [], "adapted": False, "oracle_refs": s.get("oracle_refs", [])}
                     for s in case["steps"]]

        diagnostic.phase, diagnostic.step = "evaluation", None
        t_eval = time.monotonic()

        def load(obs_id: str):
            return load_observation(store.dir, obs_id)

        by_id = {s["step_id"]: s for s in steps}
        def bind_step_scenes(items, inherited=()):
            for result in items:
                refs = step_oracle_refs(result, inherited)
                guards = oracle_guards(refs, knowledge)
                if guards and result.get("final_obs"):
                    observed, tree = load(result["final_obs"])
                    result["oracle_guard"] = select_applicability(guards, condition_defs, by_id, load, app, observed, tree)
                bind_step_scenes(result.get("sub_steps") or [], result.get("oracle_refs") or inherited)
        bind_step_scenes(steps)

        assertions = [
            evaluate_assertion(
                runtime_data.bind_assertion(a, runtime_values),
                by_id, load, knowledge, app, condition_defs,
                spec_hash=assertion_spec_hash(a),
            )
            for a in case.get("assertions", [])
        ]
        for assertion in assertions:
            if assertion.get("guard"):
                store.event("assertion_selected", assertion=assertion["id"], guard=assertion["guard"],
                            result=assertion["result"], verified=assertion["verified"])
        verdict = case_verdict(pre, envc, steps, assertions, knowledge, safety_stops, cleanup,
                               step_ids={s["id"] for s in case["steps"]},
                               capability_preconditions=cap_results)
        known = case.get("product_status") or {}
        if known.get("status") == "known_failure":
            # 已知缺陷用例：结论照常判定，另外说明缺陷是否仍按同一特征复现（不把失败改成通过）
            sig = verdict.get("failure_signature")
            reproduced = bool(verdict.get("product_failed") and sig == known.get("signature"))
            verdict["known_issue"] = {"ref": known.get("issue"), "expected_signature": known.get("signature"),
                                      "reproduced": reproduced,
                                      "note": "产品失败仍按同一特征复现（执行结果另列）" if reproduced
                                      else "未按已知特征复现：可能已修复、路径变化或本次被其他问题挡住，需人工核对"}
        refs = sorted({r for x in case.get("assertions", []) + [s for s, _, _ in iter_case_steps(case, app)]
                       for r in x.get("oracle_refs", [])})
        run = {"run_id": store.run_id, "skill_version": __version__, "started": started, "finished": now_iso(),
               "validation_level": "offline_replay" if device.kind == "replay" else "real_device",
               "case": {"id": case["id"], "title": case.get("title"), "version": case.get("version"),
                        "status": case.get("status"), "hash": content_hash(case),
                        "assertions_hash": assertions_semantic_hash(case),
                        "deps": dependency_hash(case, app, knowledge), "sources": case.get("sources", []),
                        "spec": build_case_spec_dict(case)},
               "informal": case.get("status") != "regression" or (asset_review["required"] and not asset_review["valid"]),
               "asset_review": {**asset_review, "use": "batch" if require_asset_review else "single"},
               "app": {"id": app.id, "bundle": app.bundle, "version": pre.get("app_version")},
               "device": pre.get("device") or device.info(), "device_spec": device.spec,
               **({"device_switch": device_switch} if isinstance(device_switch, dict) else {}),
               "policy": {"version": ctx.policy.version, "hash": ctx.policy.hash}, "overlay": overlay.describe(),
               "layout": {"display": pre.get("display"), "profile": pre_layout,
                          "seen": ctx.observer.layouts_seen},
               "env": envc, "preflight": pre,
               **({"keep_awake": keep_awake} if keep_awake is not None else {}),
               **({"blocked_observation": blocked_observation} if blocked_observation else {}),
               **({"capability_preconditions": cap_results} if cap_results else {}),
               **({"motion_dry_run": motion_dry_run} if motion_dry_run is not None else {}),
               "steps": steps, "cleanup": cleanup, "assertions": assertions,
               "knowledge_snapshot": knowledge.oracle_status(refs)["items"] if refs else [],
               "facts": facts, "oracle_facts": knowledge.facts,
               "declarations": {"source": "cli_env", "values": env or {}, "measured": False},
               "condition_definitions": condition_defs, "knowledge_used": case.get("knowledge_used", []), "goal": case.get("goal"),
               "verdict": verdict, "actions": ctx.actions, "seed": ctx.seed,
               "runtime_data": {"values": runtime_values, "source": "run_arguments", "measured": False},
               "test_data": params.public(), "authorized": sorted(ctx.authorized), "authorization_sources": grant_sources,
               "supervision": {"supervisor": supervisor,
                               "supervised_granted": sorted(ctx.authorized & ctx.policy.supervised_side_effects),
                               "safety": case.get("safety")},
               "motion": ctx.motion.history, "safety_stops": safety_stops, "safety_hold": ctx.safety_hold,
               "measurements": [{"step": s["step_id"], **{k: v for k, v in s["measurement"].items()}}
                                for s in steps if s.get("measurement")]}
        # 运行中所有观测里出现过的页面内失败提示（ui_alert 事件），按时间列出
        alerts = []
        for oid in list_obs_ids(store.dir):
            try:
                obs_path = safe_rel_evidence_path(store.dir, f"obs/{oid}/observation.json")
                if not obs_path.is_file():
                    continue
                o = read_json(obs_path, {})
            except (OSError, ValueError, RecursionError):
                continue
            ua = o.get("ui_alerts") if isinstance(o, dict) else None
            if isinstance(ua, dict) and ua:
                alerts.append({"obs": o.get("obs_id") or oid, "ts": o.get("ts"), "texts": ua.get("texts") or []})
        run["ui_alerts"] = alerts
        # 系统弹窗能力的每次介入（preflight 快查关闭/恢复关闭）都列进报告，含诊断证据位置
        run["system_dialogs"] = [{"ts": e["ts"], "status": e.get("status"), "reason": e.get("reason"),
                                  "dialog": (e.get("diagnosis") or {}).get("matched"),
                                  "screen_tree": (e.get("diagnosis") or {}).get("screen_tree")}
                                 for e in read_jsonl(store.events_path)
                                 if e.get("event") == "capability_result" and e.get("capability") == "system_dialog"]
        # Diagnostic screenshots at a rejected preflight are not product evidence.
        # Count all dispatcher receipts, including rejected/unknown auxiliary actions.
        dispatch_events = read_jsonl(store.events_path)
        if not (pre["ok"] and envc["ok"]) and any(e.get("event") == "run_start" for e in dispatch_events):
            run["preflight_evidence"] = {
                "schema": 1, "case_execution_started": False,
                "dispatch_count": sum(e.get("event") == "dispatch" for e in dispatch_events),
                "product_observations": sum(bool(s.get("final_obs")) for s in steps),
            }
        run["verdict_evidence"] = collect_run_verdict_evidence(run, store.dir)
        phase_ms["evaluation"] = (time.monotonic() - t_eval) * 1000.0
        phase_ms["total"] = (time.monotonic() - t_run_start) * 1000.0
        run["metrics"] = collect_run_metrics(run, store.dir, phase_ms=phase_ms)
        diagnostic.phase = "experience"
        try:
            run["experience_candidates"] = [c["id"] for c in xstore.propose_from_run(run)] if propose else []
        except (Exception, KeyboardInterrupt) as error:
            # Core evidence and completed product verdict are already finalized before optional
            # experience proposing. Preserve completed passed/failed verdicts instead of
            # overwriting them to "error", record structured experience_error, persist reports
            # independently, and re-raise so callers/CLI never silently swallow the fault.
            try:
                run["finished"] = now_iso()
                failure = {"kind": "experience", "result": "error", "attribution": "tool",
                           "stage": "experience", "error_class": type(error).__name__,
                           "reason": "经验候选生成未完成，候选可能部分写入；核心产品结论保留"}
                run["experience_error"] = {
                    "stage": "experience",
                    "error_class": type(error).__name__,
                    "reason": failure["reason"],
                }
                completed_product_verdict = (
                    verdict.get("verdict") in ("passed", "failed")
                    and not (verdict.get("execution") or {}).get("errors")
                )
                if not completed_product_verdict:
                    verdict["findings"].append(failure)
                    verdict["execution"]["errors"].append(failure)
                    verdict["execution"]["status"] = "error"
                    verdict.update(verdict="error", label=LABEL["error"], attribution="tool",
                                   attribution_label=ATTR_LABEL["tool"])
                run["verdict_evidence"] = collect_run_verdict_evidence(run, store.dir)
                phase_ms["total"] = (time.monotonic() - t_run_start) * 1000.0
                run["metrics"] = collect_run_metrics(run, store.dir, phase_ms=phase_ms)
            except (Exception, KeyboardInterrupt):
                pass  # Never persist an unqualified result or mask the proposal error.
            else:
                try:
                    write_json(store.dir / "run.json", run)
                except (Exception, KeyboardInterrupt):
                    pass
                try:
                    (store.dir / "report.md").write_text(render_run(run), encoding="utf-8")
                except (Exception, KeyboardInterrupt):
                    pass
                try:
                    (store.dir / "report.html").write_text(render_run_html(run, store.dir), encoding="utf-8")
                except (Exception, KeyboardInterrupt):
                    pass
                try:
                    store.event("experience_error", stage="experience", error_class=type(error).__name__)
                except (Exception, KeyboardInterrupt):
                    pass
            raise
        diagnostic.phase = "run_record"
        write_json(store.dir / "run.json", run)
        diagnostic.phase = "report"
        (store.dir / "report.md").write_text(render_run(run), encoding="utf-8")
        (store.dir / "report.html").write_text(render_run_html(run, store.dir), encoding="utf-8")
        diagnostic.phase = "run_end"
        store.event("run_end", verdict=verdict["verdict"])
        run["dir"] = str(store.dir)
        return run
    except (Exception, KeyboardInterrupt) as error:
        diagnostic.capture(error)
        if diagnostic.record and diagnostic.record.get("persisted") and diagnostic.phase != "report":
            try:
                run_dir = Path(diagnostic.record["dir"])
                (run_dir / "diagnostic_report.html").write_text(
                    render_diagnostic_html(diagnostic.record, run_dir), encoding="utf-8"
                )
            except (Exception, KeyboardInterrupt):
                pass
        raise
