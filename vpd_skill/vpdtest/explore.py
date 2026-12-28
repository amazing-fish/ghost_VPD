"""探索模式：在已声明状态上，逐个尝试允许的可点击元素，记录状态迁移；每次尝试前经 recipe 回到来源状态。

边界：只展开已声明状态；未声明页面只记录签名与证据后返回，不继续深入（可由 Agent 看截图后
提议新增状态签名，经评审再展开）。安全策略拒绝的元素只记录不点击。覆盖只基于本次实际观察。
"""
from __future__ import annotations

import time
from typing import Optional

from .evidence import (
    classify_explore_verdict,
    collect_explore_verdict_evidence,
    is_corrupt_obs_entry,
    list_obs_ids,
    read_obs_meta,
)
from .execute import Executor
from .experience import ExperienceStore
from .invariants import detect_explore_invariants
from .keep_awake import DEFAULT_KEEP_AWAKE_MIN, ensure_keep_awake, restore_keep_awake, validate_keep_awake_min
from .knowledge import KnowledgeStore
from .locate import resolve
from .observe import RunStore
from .report import render_exploration
from .report_html import render_exploration_html
from .util import now_iso, write_json
from .workspace import RunContext, Workspace

DISCLAIMER = "覆盖仅相对于 states.json 已声明的状态与本次实际观察，不代表 APP 的完整覆盖"


def _candidates(ctx, tree, page: dict, layout: dict, foreground: Optional[str] = None) -> list:
    out, seen = [], set()
    min_vis = (layout or {}).get("min_visible_fraction", 0.5)
    # 目标在整棵树上预解析一次，避免每个可点击节点重复全树扫描 O(M×T×N)。
    resolved_targets = []
    for tid, t in ctx.app.targets.items():
        loc = resolve(tid, t, tree, None, ctx.app.dir, layout=layout)
        if loc["status"] == "found":
            resolved_targets.append((tid, loc["point"]))
    for n in tree.nodes:
        if not (n.visible and n.clickable):
            continue
        vis = tree.visibility(n)
        if not vis["center"] or vis["fraction"] < min_vis:
            continue  # 滚出可视区或只露出边缘：不作为本次候选（记录中的点只作证据，不写入用例）
        texts = [t for t in tree.subtree_texts(n) if t.strip()]
        label = texts[0] if texts else ""
        if label in seen:
            continue
        seen.add(label)
        ref = next((tid for tid, pt in resolved_targets
                    if n.bounds[0] <= pt[0] <= n.bounds[2] and n.bounds[1] <= pt[1] <= n.bounds[3]), None)
        pol = ctx.policy.check_tap(tree, vis["center"], "tree", ctx.app.targets.get(ref),
                                   ctx.app.states.deny_for_page(page),
                                   confirmation_sources=ctx.app.states.confirmation_sources(
                                       tree, ref, ctx.app.targets.get(ref), page, layout),
                                   layout=layout, foreground=foreground)
        out.append({"label": label, "point": list(vis["center"]), "target": ref or {
            "label": label, "strategies": [{"kind": "text", "value": label}], "side_effect": "navigation"},
                    "policy": pol, "selected": any(tree.nodes[c].selected for c in n.children) or n.selected})
    return out


def _stop_for_handoff(exp, result, state, phase):
    """Preserve the current step's instruction before any further device call."""
    if not result.get("action_required"):
        return False
    exp["action_required"] = result["action_required"]
    exp["exit"] = {"reason": "human_handoff", "state": state, "phase": phase,
                   "step": result["step_id"], "source_step": result.get("failure_source") or result["step_id"],
                   **{key: result[key] for key in ("effect_unknown", "final_status", "final_obs")
                      if result.get(key) is not None}}
    return True


def _explore_metrics(exp: dict, run_dir, total_ms: float) -> dict:
    obs_ids = list_obs_ids(run_dir)
    shots = {"ok": 0, "withheld": 0, "error": 0, "skipped": 0}
    corrupt_obs = 0
    for oid in obs_ids:
        meta = read_obs_meta(run_dir, oid)
        if meta:
            st = meta.get("screenshot_status")
            if st in shots:
                shots[st] += 1
        elif is_corrupt_obs_entry(run_dir, oid):
            corrupt_obs += 1
    ev_list = exp.get("verdict_evidence") or []
    out = {
        "schema_version": 1,
        "total_ms": int(round(total_ms)),
        "obs_count": len(obs_ids),
        "actions": int(exp.get("actions") or 0),
        "transitions": len(exp.get("transitions") or []),
        "skipped": len(exp.get("skipped") or []),
        "anomalies": len(exp.get("anomalies") or []),
        "screenshots": shots,
        "verdict_evidence_count": len(ev_list),
        "verdict_screenshots_ok": sum(1 for e in ev_list if e.get("screenshot_status") == "ok"),
    }
    if corrupt_obs:
        out["corrupt_observations"] = corrupt_obs
    return out


def explore(ws: Workspace, app_id: str, start: str, device_spec: Optional[str], budget: int = 30,
            goal: str = "", prefer: Optional[list] = None,
            keep_awake_min: Optional[float] = DEFAULT_KEEP_AWAKE_MIN,
            restore_screen_off: bool = False) -> dict:
    keep_awake_min = validate_keep_awake_min(keep_awake_min)
    app = ws.app(app_id)
    t_start = time.monotonic()
    started = now_iso()
    store = RunStore(ws.runs_dir, kind="explore")
    device = ws.device(device_spec, state_path=store.dir / "replay_state.json")
    device_switch = getattr(device, "device_switch", None)
    if isinstance(device_switch, dict):
        store.event("device_auto_switched", **device_switch)
    ctx = RunContext(ws, app, device, store, ExperienceStore(ws.root, app_id, runs_dir=ws.runs_dir).overlay(), mode="explore")
    ctx.policy.max_actions_per_run = min(budget, ctx.policy.max_actions_per_run)
    ex = Executor(ctx)
    exp = {"run_id": store.run_id, "app": app_id, "start": start, "goal": goal, "budget": budget,
           "started": started,
           "validation_level": "offline_replay" if device.kind == "replay" else "real_device",
           **({"device_switch": device_switch} if isinstance(device_switch, dict) else {}),
           "states": {}, "transitions": [], "skipped": [], "anomalies": [], "anomaly_records": [], "exit": {}}
    store.event("explore_start", app=app_id, start=start, goal=goal, budget=budget, device=device.spec)
    pre = device.preflight(app.bundle)
    ctx.observer.display = pre.get("display")
    ctx.facts = {"app": app.id, "app_version": pre.get("app_version"),
                 "device_form": (pre.get("display") or {}).get("device_form")}
    tried, frontier, n = set(), [start], 0
    keep_awake: Optional[dict] = None
    if not pre["ok"]:
        keep_awake = {"status": "skipped_preflight_blocked", "requested_min": keep_awake_min, "applied": False}
        exp["exit"] = {"reason": "preflight_blocked", "detail": [c for c in pre["checks"] if not c["ok"]]}
        try:
            blocked_obs, _ = ctx.observe("explore-preflight-blocked")
            exp["blocked_observation"] = blocked_obs["obs_id"]
        except Exception:
            pass
    else:
        keep_awake = ensure_keep_awake(device, store, min_minutes=keep_awake_min, source="explore")
        try:
            while frontier:
                state = frontier.pop(0)
                home = ex.run_step({"id": f"R{n}", "action": "ensure_state", "state": state}, "explore")
                if _stop_for_handoff(exp, home, state, "enter_state"):
                    break
                if not home["outcome"].startswith("passed"):
                    msg = f"无法回到已知状态 {state}：{home.get('reason')}"
                    exp["anomalies"].append(msg)
                    exp["anomaly_records"].append({"message": msg, "obs": home.get("final_obs"), "state": state})
                    exp["exit"] = {"reason": "reset_failed", "state": state,
                                   **({"final_obs": home["final_obs"]} if home.get("final_obs") else {})}
                    break
                obs, tree = ctx.observe(f"explore:{state}:enumerate")
                exp["states"].setdefault(state, {"declared": True, "obs": obs["obs_id"], "texts": obs["texts"][:20]})
                cands = _candidates(ctx, tree, obs["page"], obs.get("layout"), obs.get("foreground"))
                cands.sort(key=lambda c: (0 if prefer and any(p in c["label"] for p in prefer) else 1))
                for c in cands:
                    key = (state, c["label"])
                    if key in tried:
                        continue
                    tried.add(key)
                    if not c["policy"]["allowed"] or not c["label"] or c["selected"]:
                        reason = ("当前已选中" if c["selected"] else c["policy"]["reason"] if not c["policy"]["allowed"]
                                  else "无文本标识，副作用无法确认；需 Agent 看截图判断后经 act --point --basis 单步执行")
                        deny = (c["policy"].get("deny") or {}) if not c["policy"]["allowed"] else {}
                        rec = {"state": state, "label": c["label"] or "（无文本控件）", "reason": reason, "point": c["point"]}
                        if deny.get("supervised"):
                            # 控车/运动不是禁止项，但无人值守时可能挡路、终点不对卡住：自动探索只记录入口，不点
                            rec.update(supervised=True, deny_class=deny.get("class"),
                                       reason="控车/运动入口：自动探索不执行，需有人监护的 act 单步或回归用例（--authorize --supervisor）")
                        exp["skipped"].append(rec)
                        continue
                    if ctx.actions >= ctx.policy.max_actions_per_run:
                        exp["exit"] = {"reason": "budget_exhausted"}
                        break
                    n += 1
                    reset = ex.run_step({"id": f"R{n}", "action": "ensure_state", "state": state}, "explore")
                    if _stop_for_handoff(exp, reset, state, "reset_candidate"):
                        break
                    if not reset["outcome"].startswith("passed"):
                        exp["exit"] = {"reason": "reset_failed", "state": state,
                                       **({"final_obs": reset["final_obs"]} if reset.get("final_obs") else {})}
                        break
                    step = ex.run_step({"id": f"E{n}", "action": "tap", "target": c["target"], "retry": 0}, "explore")
                    if _stop_for_handoff(exp, step, state, "tap_candidate"):
                        break
                    att = step["attempts"][-1] if step["attempts"] else {}
                    if not (att.get("dispatch") or {}).get("sent") or not att.get("post"):
                        # 没点出去（定位失败、被关口拦下）或点后没有观测：不知道会去哪，不能当成迁移写进记录，
                        # 否则 from_exploration 会据此生成一个从未验证过的步骤
                        exp["skipped"].append({"state": state, "label": c["label"], "target": c["target"],
                                               "reason": f"未下发或无点击后观测：{att.get('status') or step.get('outcome')}"})
                        continue
                    page = (att.get("post") or {})
                    to = page.get("observed") or "unknown"
                    obs_after = att.get("obs_after")
                    if to in ("unknown", "ambiguous"):
                        sig = ctx.last_obs["page"].get("signature")
                        to = f"unknown:{sig}"
                        exp["states"].setdefault(to, {"declared": False, "obs": obs_after, "texts": ctx.last_obs["texts"][:20]})
                    if page.get("interrupts") or page.get("suspected_crash"):
                        msg = f"{state} 点击「{c['label']}」后：中断 {page.get('interrupts')} 崩溃疑似 {page.get('suspected_crash')}"
                        exp["anomalies"].append(msg)
                        exp["anomaly_records"].append({"message": msg, "obs": obs_after, "state": state, "label": c["label"]})
                    # 分栏时 to 可能是组合状态（如 my_tab+settings）：各部分都已声明也只记录迁移，不作为新的展开起点，
                    # 因为 recipe 只能到达单一状态
                    declared = to in app.states.states
                    exp["transitions"].append({"id": f"T{len(exp['transitions']) + 1}", "from": state, "label": c["label"],
                                               "target": c["target"], "to": to, "to_declared": declared,
                                               "obs_before": att.get("obs_before"), "obs_after": obs_after,
                                               "step_status": att.get("status")})
                    if declared and to not in exp["states"] and to not in frontier:
                        frontier.append(to)
                if exp["exit"]:
                    break
        finally:
            if restore_screen_off and keep_awake:
                keep_awake["restore"] = restore_keep_awake(device, store, keep_awake, source="explore")
    exp["exit"] = exp["exit"] or {"reason": "frontier_exhausted"}
    exp["actions"] = ctx.actions
    exp["finished"] = now_iso()
    exp["keep_awake"] = keep_awake
    declared = list(app.states.states)
    visited = [s for s in declared if s in exp["states"]]
    exp["coverage"] = {"declared": declared, "visited_declared": visited,
                       "unvisited_declared": [s for s in declared if s not in visited],
                       "unknown_states": [s for s in exp["states"] if s.startswith("unknown:")],
                       "transitions": len(exp["transitions"]), "skipped_by_policy": len(exp["skipped"]),
                       "supervised_entries": [s["label"] for s in exp["skipped"] if s.get("supervised")],
                       "disclaimer": DISCLAIMER}
    exp["facts"] = dict(ctx.facts)
    kn = KnowledgeStore(ws.root, facts=ctx.facts).snapshot()
    violations = detect_explore_invariants(exp, store.dir, knowledge=kn)
    exp["invariant_violations"] = violations
    for v in violations:
        if v.get("severity") == "failed" and v.get("summary") not in exp["anomalies"]:
            exp["anomalies"].append(v["summary"])
            exp["anomaly_records"].append({
                "message": v["summary"],
                "obs": v.get("obs_after") or v.get("obs_before"),
                "rule_id": v.get("rule_id"),
                "attribution": v.get("attribution"),
            })
    exp["verdict"] = classify_explore_verdict(exp)
    exp["verdict_evidence"] = collect_explore_verdict_evidence(exp, store.dir)
    exp["metrics"] = _explore_metrics(exp, store.dir, (time.monotonic() - t_start) * 1000.0)
    write_json(store.dir / "exploration.json", exp)
    (store.dir / "report.md").write_text(render_exploration(exp), encoding="utf-8")
    (store.dir / "report.html").write_text(render_exploration_html(exp, store.dir), encoding="utf-8")
    store.event("explore_end", exit=exp["exit"]["reason"], verdict=exp["verdict"]["verdict"],
                transitions=len(exp["transitions"]), actions=ctx.actions)
    exp["dir"] = str(store.dir)
    return exp
