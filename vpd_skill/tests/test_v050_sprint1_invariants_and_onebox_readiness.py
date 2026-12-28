"""v0.5.0 Sprint 1 PR-1: generic invariants, Favorites cold-start case, and OneBox dual coverage."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from vpdtest import cases as C, evidence, report, report_html, verdict
from vpdtest.case_readiness import readiness
from vpdtest.commands import cmd_session
from vpdtest.invariants import detect_explore_invariants, detect_session_invariants
from vpdtest.knowledge import KnowledgeStore
from vpdtest.session import from_session
from vpdtest.tree import UiTree
from vpdtest.util import append_jsonl, write_json
from vpdtest.workspace import Workspace

PROD_DATA = Path(__file__).resolve().parents[1] / "data"


def _write_obs(
    run_dir: Path,
    obs_id: str,
    texts: list[str],
    *,
    state: str = "unknown",
    ui_alerts: list[str] | None = None,
) -> None:
    odir = run_dir / "obs" / obs_id
    odir.mkdir(parents=True, exist_ok=True)
    payload: dict = {
        "obs_id": obs_id,
        "ts": "2026-12-28T10:00:00+08:00",
        "texts": texts,
        "page": {"state": state, "active": [state] if state != "unknown" else []},
        "screenshot": {"status": "skipped"},
    }
    if ui_alerts:
        payload["ui_alerts"] = {"texts": list(ui_alerts), "ts": "2026-12-28T10:00:00+08:00"}
    write_json(odir / "observation.json", payload)


def _make_knowledge(tmp_path: Path, statuses: dict[str, str]) -> KnowledgeStore:
    kdir = tmp_path / "knowledge"
    kdir.mkdir(parents=True, exist_ok=True)
    items = []
    for kid, status in statuses.items():
        items.append({
            "id": kid,
            "kind": "generic_invariant",
            "subject": f"generic.{kid}",
            "statement": f"Synthetic invariant {kid}",
            "expected": kid,
            "applies_to": {"app": "*"},
            "source": {"type": "reviewer", "ref": "pytest"},
            "status": status,
            "history": [],
        })
    write_json(kdir / "items.json", {"items": items})
    return KnowledgeStore(tmp_path).snapshot()


def _node(text: str, *, idx: int, bounds: str = "[0,0][200,80]", clickable: bool = False) -> dict:
    return {
        "attributes": {
            "type": "Text",
            "text": text,
            "clickable": "true" if clickable else "false",
            "visible": "true",
            "bounds": bounds,
            "origBounds": bounds,
        },
        "children": [],
    }


def _tree(texts: list[str]) -> UiTree:
    children = [_node(t, idx=i + 1, bounds=f"[0,{i * 80}][400,{i * 80 + 60}]") for i, t in enumerate(texts)]
    return UiTree({"attributes": {"type": "root", "bounds": "[0,0][1080,2400]"}, "children": children})


def _write_session_events(sdir: Path, *, app: str = "qiankun_hm", items: list[dict]) -> None:
    sdir.mkdir(parents=True, exist_ok=True)
    ev = sdir / "events.jsonl"
    ts = "2026-12-28T10:00:00+08:00"
    append_jsonl(ev, {
        "ts": ts,
        "event": "session_open",
        "app": app,
        "bundle": "com.example.app",
        "device": "hdc:TEST",
        "validation_level": "real_device",
        "facts": {"app": app, "app_version": "2.0.5.300", "device_form": "folded"},
    })
    for row in items:
        append_jsonl(ev, {"ts": ts, **row})


def test_production_knowledge_confirms_sprint1_invariants_and_favorites_rule():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    kn = KnowledgeStore(ws.root).snapshot()
    res_gen = kn.oracle_status(["K-GEN-002", "K-GEN-003", "K-GEN-004", "K-GEN-005"])
    assert res_gen["status"] == "confirmed", res_gen
    res_fav = kn.oracle_status(["K-QK-FAV-002"], facts={"app": "qiankun_hm"})
    assert res_fav["status"] == "confirmed", res_fav


def test_cross_page_contradiction_and_cold_start_flash_produce_failed_product(tmp_path):
    sdir = tmp_path / "runs" / "session-fav-bug"
    _write_obs(sdir, "obs-0001", ["搜索", "泊车代驾", "收藏及常去", "收藏夹", "4号车位", "默认", ":", "1号停车点", ":", "停泊位置"], state="qk_vpd_home")
    _write_obs(sdir, "obs-0002", ["收藏夹", "反馈", "暂无收藏"], state="qk_favorites")
    _write_obs(sdir, "obs-0003", ["收藏夹", "反馈", "4号车位", "1号停车点"], state="qk_favorites")

    kn = _make_knowledge(tmp_path / "data", {"K-GEN-002": "confirmed", "K-GEN-003": "confirmed", "K-GEN-005": "confirmed"})
    tr = {
        "actions": 1,
        "items": [
            {"kind": "facts", "facts": {"app": "qiankun_hm", "app_version": "2.0.5.300"}},
            {"kind": "observe", "obs": "obs-0001", "label": "home", "state": "qk_vpd_home"},
            {
                "kind": "act",
                "seq": 1,
                "step_id": "A1",
                "request": {"action": "tap", "select": "text=收藏夹"},
                "outcome": "passed",
                "dispatched": True,
                "obs_before": "obs-0001",
                "obs_after": "obs-0002",
            },
            {"kind": "observe", "obs": "obs-0003", "label": "reprobe", "state": "qk_favorites"},
        ],
    }

    viols = detect_session_invariants(tr, sdir, knowledge=kn)
    by_rule = {v["rule_id"]: v for v in viols}
    assert set(by_rule) == {"K-GEN-002", "K-GEN-003"}
    assert by_rule["K-GEN-002"]["severity"] == "failed"
    assert by_rule["K-GEN-002"]["attribution"] == "product"
    assert by_rule["K-GEN-002"]["before_items"] == ["4号车位", "1号停车点"]
    assert by_rule["K-GEN-003"]["severity"] == "failed"
    assert by_rule["K-GEN-003"]["obs_recovered"] == "obs-0003"

    ev = evidence.collect_session_evidence(tr, sdir, knowledge=kn)
    assert ev["verdict"] == "failed"
    assert ev["product_verdict"] == "failed"
    assert ev["product_failed"] is True
    assert ev["attribution"] == "product"
    assert ev["counts"]["failed"] == 2

    summary = {
        "session": "session-fav-bug",
        "identity": {"app": "qiankun_hm", "bundle": "com.yinwang.qiankunapp.hm", "device": "hdc:TEST", "validation_level": "real_device"},
        **ev,
    }
    md_out = report.render_session(summary)
    html_out = report_html.render_session_html(summary, sdir)
    assert "产品不变量违背" in md_out and "K-GEN-002" in md_out and "K-GEN-003" in md_out
    assert "产品不变量违背" in html_out and "K-GEN-002" in html_out and "K-GEN-003" in html_out


def test_cross_page_detection_works_with_bare_target_id_and_ignores_loading_state(tmp_path):
    sdir = tmp_path / "runs" / "session-target-and-loading"
    _write_obs(sdir, "obs-0001", ["收藏及常去", "收藏夹", "4号车位", "停泊位置"], state="qk_vpd_home")
    _write_obs(sdir, "obs-0002", ["收藏夹", "暂无收藏"], state="qk_favorites")
    _write_obs(sdir, "obs-0003", ["收藏夹", "正在加载...", "暂无收藏"], state="qk_favorites")
    kn = _make_knowledge(tmp_path / "data", {"K-GEN-002": "confirmed", "K-GEN-003": "confirmed", "K-GEN-005": "confirmed"})

    tr_bare = {
        "actions": 1,
        "items": [
            {"kind": "observe", "obs": "obs-0001", "state": "qk_vpd_home"},
            {
                "kind": "act",
                "seq": 1,
                "step_id": "A1",
                "request": {"action": "tap", "target": "custom_fav_nav"},
                "outcome": "passed",
                "dispatched": True,
                "obs_before": "obs-0001",
                "obs_after": "obs-0002",
            },
        ],
    }
    viols_bare = detect_session_invariants(tr_bare, sdir, knowledge=kn)
    assert [v["rule_id"] for v in viols_bare] == ["K-GEN-002"]

    tr_loading = {
        "actions": 1,
        "items": [
            {"kind": "observe", "obs": "obs-0001", "state": "qk_vpd_home"},
            {
                "kind": "act",
                "seq": 1,
                "step_id": "A1",
                "request": {"action": "tap", "select": "text=收藏夹"},
                "outcome": "passed",
                "dispatched": True,
                "obs_before": "obs-0001",
                "obs_after": "obs-0003",
            },
        ],
    }
    assert detect_session_invariants(tr_loading, sdir, knowledge=kn) == []
    ev_loading = evidence.collect_session_evidence(tr_loading, sdir, knowledge=kn)
    assert ev_loading["verdict"] == "passed"


def test_online_ui_alerts_fail_while_offline_context_skips_kgen005_and_unconfirmed_degrades(tmp_path):
    sdir = tmp_path / "runs" / "session-alert"
    _write_obs(sdir, "obs-0001", ["泊车代驾", "停车场信息加载失败"], state="qk_vpd_home", ui_alerts=["停车场信息加载失败"])
    kn_conf = _make_knowledge(tmp_path / "data_conf", {"K-GEN-005": "confirmed"})
    tr = {
        "actions": 0,
        "items": [
            {"kind": "facts", "facts": {"app": "qiankun_hm"}},
            {"kind": "observe", "obs": "obs-0001", "label": "home", "state": "qk_vpd_home"},
        ],
    }
    ev_online = evidence.collect_session_evidence(tr, sdir, knowledge=kn_conf)
    assert ev_online["verdict"] == "failed"
    assert ev_online["counts"]["failed"] == 1
    assert ev_online["product_verdict"] == "failed"
    assert ev_online["attribution"] == "product"
    assert [v["rule_id"] for v in ev_online["invariant_violations"]] == ["K-GEN-005"]

    ev_offline_goal = evidence.collect_session_evidence(tr, sdir, knowledge=kn_conf, goal="断网场景验证")
    assert ev_offline_goal["invariant_violations"] == []

    tr_offline_fact = {
        "actions": 0,
        "items": [
            {"kind": "facts", "facts": {"app": "qiankun_hm", "network": "offline"}},
            {"kind": "observe", "obs": "obs-0001", "label": "home", "state": "qk_vpd_home"},
        ],
    }
    assert detect_session_invariants(tr_offline_fact, sdir, knowledge=kn_conf) == []

    # Fail-closed when rule is unconfirmed or missing
    kn_unconf = _make_knowledge(tmp_path / "data_unconf", {"K-GEN-005": "unconfirmed"})
    ev_unconf = evidence.collect_session_evidence(tr, sdir, knowledge=kn_unconf)
    assert ev_unconf["verdict"] == "pending"
    assert ev_unconf["product_verdict"] == "pending"
    assert ev_unconf["attribution"] == "requirement_unclear"
    assert ev_unconf["counts"]["failed"] == 0
    assert ev_unconf["counts"]["pending"] == 1


def test_cmd_session_surfaces_invariant_verdict(tmp_path):
    data_dir = tmp_path / "data"
    _make_knowledge(data_dir, {"K-GEN-002": "confirmed", "K-GEN-003": "confirmed", "K-GEN-005": "confirmed"})
    (data_dir / "policy.json").write_text("{}", encoding="utf-8")
    runs_dir = tmp_path / "runs"
    sdir = runs_dir / "session-cmd"
    _write_obs(sdir, "obs-0001", ["收藏及常去", "收藏夹", "4号车位", "停泊位置"], state="qk_vpd_home")
    _write_obs(sdir, "obs-0002", ["收藏夹", "暂无收藏"], state="qk_favorites")
    _write_session_events(sdir, app="qiankun_hm", items=[
        {"event": "agent_observe", "obs_id": "obs-0001", "label": "home", "state": "qk_vpd_home"},
        {"event": "act_request", "seq": 1, "step_id": "A1", "request": {"action": "tap", "select": "text=收藏夹"}},
        {"event": "act_result", "seq": 1, "step_id": "A1", "outcome": "passed", "dispatched": True,
         "obs_before": "obs-0001", "obs_after": "obs-0002"},
    ])
    ws = Workspace(str(data_dir), load_local_config=False)
    ws.runs_dir = runs_dir
    out = cmd_session(ws, SimpleNamespace(session="cmd", goal=None, no_report=False))
    assert out["verdict"] == "failed"
    assert out["product_verdict"] == "failed"
    assert out["product_failed"] is True
    assert out["attribution"] == "product"
    assert [v["rule_id"] for v in out["invariant_violations"]] == ["K-GEN-002"]
    assert Path(out["report"]).is_file()
    assert Path(out["report_html"]).is_file()


def test_from_session_auto_generates_red_light_assertions_and_knowledge_used(tmp_path):
    data_dir = tmp_path / "data"
    kn = _make_knowledge(data_dir, {"K-GEN-002": "confirmed", "K-GEN-003": "confirmed"})
    sdir = tmp_path / "runs" / "session-gen-case"
    _write_obs(sdir, "obs-0001", ["收藏及常去", "收藏夹", "4号车位", "停泊位置"], state="qk_vpd_home")
    _write_obs(sdir, "obs-0002", ["收藏夹", "暂无收藏"], state="qk_favorites")
    _write_obs(sdir, "obs-0003", ["收藏夹", "4号车位"], state="qk_favorites")
    _write_session_events(sdir, app="qiankun_hm", items=[
        {"event": "agent_observe", "obs_id": "obs-0001", "label": "home", "state": "qk_vpd_home"},
        {"event": "act_request", "seq": 1, "step_id": "A1", "request": {"action": "tap", "select": "text=收藏夹"}},
        {"event": "act_result", "seq": 1, "step_id": "A1", "outcome": "passed", "dispatched": True,
         "obs_before": "obs-0001", "obs_after": "obs-0002"},
        {"event": "agent_observe", "obs_id": "obs-0003", "label": "reprobe", "state": "qk_favorites"},
    ])
    app = SimpleNamespace(id="qiankun_hm")
    draft = from_session(sdir, "TC-DRAFT-FAV", app, "检查收藏夹", knowledge=kn)
    assert len(draft["assertions"]) == 1
    a1 = draft["assertions"][0]
    assert a1["type"] == "text_absent"
    assert a1["text"] == "暂无收藏"
    assert a1["oracle_refs"] == ["K-GEN-002", "K-GEN-003"]
    assert {k["id"] for k in draft["knowledge_used"]} == {"K-GEN-002", "K-GEN-003"}


def test_explore_invariant_violation_turns_verdict_failed_and_renders(tmp_path):
    rdir = tmp_path / "explore-fav"
    _write_obs(rdir, "obs-0001", ["收藏及常去", "收藏夹", "4号车位", "停泊位置"], state="qk_vpd_home")
    _write_obs(rdir, "obs-0002", ["收藏夹", "反馈", "暂无收藏"], state="qk_favorites")
    kn = _make_knowledge(tmp_path / "data", {"K-GEN-002": "confirmed", "K-GEN-003": "confirmed", "K-GEN-005": "confirmed"})
    exp = {
        "run_id": "explore-fav",
        "app": "qiankun_hm",
        "start": "qk_vpd_home",
        "goal": "探索收藏夹",
        "budget": 10,
        "actions": 1,
        "exit": {"reason": "frontier_exhausted"},
        "states": {
            "qk_vpd_home": {"declared": True, "obs": "obs-0001", "texts": ["收藏及常去", "收藏夹", "4号车位"]},
            "qk_favorites": {"declared": True, "obs": "obs-0002", "texts": ["收藏夹", "暂无收藏"]},
        },
        "transitions": [
            {"id": "T1", "from": "qk_vpd_home", "label": "收藏夹", "to": "qk_favorites", "to_declared": True,
             "obs_before": "obs-0001", "obs_after": "obs-0002"},
        ],
        "skipped": [],
        "anomalies": [],
        "anomaly_records": [],
        "coverage": {"declared": ["qk_vpd_home", "qk_favorites"], "visited_declared": ["qk_vpd_home", "qk_favorites"],
                     "unvisited_declared": [], "unknown_states": [], "supervised_entries": [], "disclaimer": ""},
    }
    viols = detect_explore_invariants(exp, rdir, knowledge=kn)
    assert [v["rule_id"] for v in viols] == ["K-GEN-002"]
    exp["invariant_violations"] = viols
    exp["verdict"] = evidence.classify_explore_verdict(exp)
    assert exp["verdict"]["verdict"] == "failed"
    assert exp["verdict"]["product_verdict"] == "failed"
    assert exp["verdict"]["product_failed"] is True
    assert exp["verdict"]["attribution"] == "product"
    exp["verdict_evidence"] = evidence.collect_explore_verdict_evidence(exp, rdir)
    md_out = report.render_exploration(exp)
    html_out = report_html.render_exploration_html(exp, rdir)
    assert "产品不变量违背" in md_out and "K-GEN-002" in md_out
    assert "产品不变量违背" in html_out and "K-GEN-002" in html_out


def test_tc_qk_259_lint_state_and_offline_verdict_reproduction():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    kn = KnowledgeStore(ws.root).snapshot()
    case = ws.load_case("TC-QK-259")
    issues = C.lint(case, app, kn, ws.policy())
    errors = [it for it in issues if it.get("level") == "error"]
    assert errors == [], issues

    rd = readiness(ws, ["TC-QK-259"])
    assert rd["summary"]["analysis_errors"] == 0
    assert rd["summary"]["inspection_errors"] == 0

    fav_tree = _tree(["收藏夹", "反馈", "暂无收藏"])
    home_tree = _tree(["泊车代驾", "收藏及常去", "收藏夹", "4号车位", "搜车位号、电梯设为终点"])
    assert app.states.identify(fav_tree, app.bundle, True, None, None)["state"] == "qk_favorites"
    assert app.states.identify(home_tree, app.bundle, True, None, None)["state"] == "qk_vpd_home"

    facts = {"app": "qiankun_hm", "app_version": "2.0.5.300", "device_form": "folded"}
    kn.bind(facts)

    def _eval_assertion_tree(assertion: dict, tree: UiTree, obs_state: str, *, target_found: bool = True) -> dict:
        atype = assertion["type"]
        if atype == "state_is":
            ok = obs_state == assertion["state"]
        elif atype == "target_present":
            ok = target_found
        elif atype == "text_absent":
            ok = not any(assertion["text"] in t for t in tree.visible_texts())
        else:
            raise AssertionError(atype)
        ost = kn.oracle_status(assertion["oracle_refs"])
        return {
            "id": assertion["id"],
            "at": assertion["at"],
            "type": atype,
            "advisory": False,
            "desc": assertion["desc"],
            "result": ("pass" if ok else "fail") if ost["status"] == "confirmed" else "pending",
            "verified": ost["status"] == "confirmed",
            "oracle": ost["status"],
        }

    # Failing cold-start bug: S2 shows 「暂无收藏」, S3 recovers
    fail_steps = [
        {"step_id": "S1", "action": "wait", "outcome": "passed", "critical": True},
        {"step_id": "S2", "action": "tap", "outcome": "passed", "critical": True},
        {"step_id": "S3", "action": "wait", "outcome": "passed", "critical": False},
    ]
    t_fail = _tree(["收藏夹", "反馈", "暂无收藏"])
    t_ok = _tree(["收藏夹", "反馈", "4号车位"])
    a_fail = [
        _eval_assertion_tree(case["assertions"][0], home_tree, "qk_vpd_home"),
        _eval_assertion_tree(case["assertions"][1], home_tree, "qk_vpd_home", target_found=True),
        _eval_assertion_tree(case["assertions"][2], t_fail, "qk_favorites"),
        _eval_assertion_tree(case["assertions"][3], t_fail, "qk_favorites"),
        _eval_assertion_tree(case["assertions"][4], t_ok, "qk_favorites"),
    ]
    v_fail = verdict.case_verdict({"ok": True, "checks": []}, {"ok": True}, fail_steps, a_fail, kn, step_ids={"S1", "S2", "S3"})
    assert v_fail["verdict"] == "failed"
    assert v_fail["attribution"] == "product"

    # Passing fix: both S2 and S3 show saved item without 「暂无收藏」
    a_pass = [
        _eval_assertion_tree(case["assertions"][0], home_tree, "qk_vpd_home"),
        _eval_assertion_tree(case["assertions"][1], home_tree, "qk_vpd_home", target_found=True),
        _eval_assertion_tree(case["assertions"][2], t_ok, "qk_favorites"),
        _eval_assertion_tree(case["assertions"][3], t_ok, "qk_favorites"),
        _eval_assertion_tree(case["assertions"][4], t_ok, "qk_favorites"),
    ]
    v_pass = verdict.case_verdict({"ok": True, "checks": []}, {"ok": True}, fail_steps, a_pass, kn, step_ids={"S1", "S2", "S3"})
    assert v_pass["verdict"] == "passed"


def test_onebox_baseline_coverage_production_and_absent_workspace(tmp_path):
    prod_ws = Workspace(str(PROD_DATA), load_local_config=False)
    prod_ob = readiness(prod_ws)["summary"]["onebox_baseline_coverage"]
    assert prod_ob["available"] is True
    assert prod_ob["total_rows"] == 150
    assert prod_ob["total_l0_rows"] == 59
    assert prod_ob["covered_rows"] == 19
    assert prod_ob["covered_l0_rows"] == 11
    assert "OCT-UI-37" in prod_ob["draft_only_ref_ids"]

    data_dir = tmp_path / "isolated_data"
    (data_dir / "cases").mkdir(parents=True)
    write_json(data_dir / "policy.json", {})
    syn_ws = Workspace(str(data_dir), load_local_config=False)
    syn_ob = readiness(syn_ws)["summary"]["onebox_baseline_coverage"]
    assert syn_ob == {"available": False, "baseline_id": "onebox-10month-20261027"}
