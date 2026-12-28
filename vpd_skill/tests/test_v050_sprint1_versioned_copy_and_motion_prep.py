"""v0.5.0 Sprint 1 PR-2: version-scoped UI copy verification (#433), dry-run-before-motion gate (#437), TC-QK-260/261, and invariants ordering."""
from __future__ import annotations

from pathlib import Path

from test_qiankun_cases import _classified_task_world

from vpdtest import cases as C, verdict
from vpdtest.case_readiness import readiness
from vpdtest.invariants import detect_explore_invariants
from vpdtest.knowledge import KnowledgeStore, applicability
from vpdtest.runner import _step_triggers_motion, run_case
from vpdtest.tree import UiTree
from vpdtest.util import write_json
from vpdtest.workspace import Workspace

PROD_DATA = Path(__file__).resolve().parents[1] / "data"


def _make_copy_store(tmp_path: Path, items: list[dict], *, facts: dict | None = None) -> KnowledgeStore:
    kdir = tmp_path / "knowledge"
    kdir.mkdir(parents=True, exist_ok=True)
    write_json(kdir / "items.json", {"items": items})
    store = KnowledgeStore(tmp_path, facts=facts).snapshot()
    return store


def _search_tree(copy_text: str) -> UiTree:
    return UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1080,2400]"},
        "children": [
            {
                "attributes": {
                    "type": "Text",
                    "id": "search_entry",
                    "text": copy_text,
                    "clickable": "true",
                    "visible": "true",
                    "bounds": "[40,200][1000,300]",
                    "origBounds": "[40,200][1000,300]",
                },
                "children": [],
            }
        ],
    })


def test_version_comparator_ranges_and_disjoint_subjects_have_no_conflict(tmp_path):
    items = [
        {
            "id": "K-TEST-COPY-1",
            "kind": "ui_copy",
            "subject": "app.home.search_placeholder",
            "statement": "old copy",
            "expected": {"any": ["搜索车位号设为目的地", "搜索车位号设为起点"]},
            "applies_to": {"app": "qiankun_hm", "app_version": "<2.0.5.300"},
            "source": {"type": "reviewer", "ref": "pytest"},
            "status": "confirmed",
            "history": [],
        },
        {
            "id": "K-TEST-COPY-2",
            "kind": "ui_copy",
            "subject": "app.home.search_placeholder",
            "statement": "mid copy",
            "expected": {"exact": "搜车位号、电梯设为终点"},
            "applies_to": {"app": "qiankun_hm", "app_version": ">=2.0.5.300,<2.0.6.0"},
            "source": {"type": "reviewer", "ref": "pytest"},
            "status": "confirmed",
            "history": [],
        },
    ]
    kn = _make_copy_store(tmp_path, items)
    assert kn.conflicts() == {}
    assert applicability(items[0], {"app": "qiankun_hm", "app_version": "2.0.5.200"})["status"] == "applies"
    assert applicability(items[0], {"app": "qiankun_hm", "app_version": "2.0.5.300"})["status"] == "out_of_scope"
    assert applicability(items[1], {"app": "qiankun_hm", "app_version": "2.0.5.300"})["status"] == "applies"
    assert applicability(items[1], {"app": "qiankun_hm", "app_version": "2.0.5.900"})["status"] == "applies"
    assert applicability(items[1], {"app": "qiankun_hm", "app_version": "2.0.6.0"})["status"] == "out_of_scope"
    assert applicability(items[1], {"app": "qiankun_hm", "app_version": "内部debug版"})["status"] == "unknown"


def test_ui_copy_match_confirmed_pass_regression_fail_and_new_version_pending(tmp_path):
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    items = [
        {
            "id": "K-TEST-COPY-OLD",
            "kind": "ui_copy",
            "subject": "qiankun_hm.vpd_home.search_placeholder",
            "statement": "old",
            "expected": {"any": ["搜索车位号设为目的地", "搜索车位号设为起点"]},
            "applies_to": {"app": "qiankun_hm", "app_version": "<2.0.5.300"},
            "source": {"type": "reviewer", "ref": "pytest"},
            "status": "confirmed",
            "history": [],
        },
        {
            "id": "K-TEST-COPY-NEW",
            "kind": "ui_copy",
            "subject": "qiankun_hm.vpd_home.search_placeholder",
            "statement": "new",
            "expected": {"exact": "搜车位号、电梯设为终点"},
            "applies_to": {"app": "qiankun_hm", "app_version": "2.0.5.300"},
            "source": {"type": "reviewer", "ref": "pytest"},
            "status": "confirmed",
            "history": [],
        },
    ]
    assertion = {
        "id": "A_COPY",
        "at": "S1",
        "type": "ui_copy_match",
        "target": "qk_search_entry",
        "subject": "qiankun_hm.vpd_home.search_placeholder",
        "desc": "校验当前版本搜索栏文案",
    }
    steps = {"S1": {"step_id": "S1", "action": "wait", "outcome": "passed", "final_obs": "obs-0001", "critical": True}}

    class _StructIdApp:
        def __init__(self, base):
            self._base = base
            self.dir = base.dir
            self.meta = base.meta
            self.bundle = base.bundle

        def target(self, tid):
            if tid == "qk_search_entry":
                return tid, {"strategies": [{"kind": "id", "value": "search_entry"}], "side_effect": "navigation"}
            return self._base.target(tid)

    def _run_eval(version: str, text: str, target_app=app) -> tuple[dict, dict]:
        kn = _make_copy_store(tmp_path / version.replace(".", "_"), items,
                              facts={"app": "qiankun_hm", "app_version": version})
        obs = {
            "obs_id": "obs-0001",
            "fresh": True,
            "tree": {"status": "ok"},
            "screenshot": {"status": "skipped"},
            "page": {"state": "qk_vpd_home", "active": ["qk_vpd_home"]},
        }
        tree = _search_tree(text)
        res = verdict.evaluate_assertion(assertion, steps, lambda _oid: (obs, tree), kn, target_app)
        cv = verdict.case_verdict({"ok": True, "checks": []}, {"ok": True}, list(steps.values()), [res], kn, step_ids={"S1"})
        return res, cv

    # Confirmed version + matching copy -> pass
    r_ok, v_ok = _run_eval("2.0.5.300", "搜车位号、电梯设为终点")
    assert r_ok["result"] == "pass" and r_ok["verified"] is True
    assert v_ok["verdict"] == "passed"

    # Confirmed version + regressed old copy -> failed / product
    r_bad, v_bad = _run_eval("2.0.5.300", "搜索车位号设为目的地")
    assert r_bad["result"] == "fail" and r_bad["verified"] is True
    assert v_bad["verdict"] == "failed" and v_bad["attribution"] == "product"

    # Unregistered new APP version (located structurally by id) -> pending / version_copy_unconfirmed
    r_new, v_new = _run_eval("2.0.6.100", "搜索目的地、楼层或车位", target_app=_StructIdApp(app))
    assert r_new["result"] == "pending"
    assert r_new["reason_code"] == "version_copy_unconfirmed"
    assert r_new["evidence"]["actual_copy"] == "搜索目的地、楼层或车位"
    assert r_new["oracle"]["known_versions"] == ["<2.0.5.300", "2.0.5.300"]
    assert v_new["verdict"] == "pending"


def test_production_copy_seed_items_stay_unconfirmed_and_lint_checks_ui_copy_match():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    kn = KnowledgeStore(ws.root).snapshot()
    for kid in ("K-QK-COPY-001", "K-QK-COPY-002"):
        item = kn.get(kid)
        assert item is not None and item["status"] == "unconfirmed"
    assert kn.resolve_ui_copy(
        "qiankun_hm.vpd_home.search_placeholder",
        facts={"app": "qiankun_hm", "app_version": "2.0.5.300"},
    )["status"] == "unconfirmed"

    bad_case = {
        "id": "TC-BAD-COPY",
        "app": "qiankun_hm",
        "steps": [{"id": "S1", "action": "wait", "duration_s": 1}],
        "assertions": [
            {"id": "A1", "at": "S1", "type": "ui_copy_match", "subject": "", "target": "no_such_target"},
        ],
    }
    issues = C.lint(bad_case, ws.app("qiankun_hm"), kn, ws.policy())
    fields = {i["field"] for i in issues}
    assert "assertions.A1.subject" in fields
    assert "assertions.A1.target" in fields


def test_dry_run_before_motion_executes_pre_motion_steps_and_stops_before_qk_start(tmp_path):
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    world_spec = _classified_task_world(tmp_path, "qiankun_hm_ready.json")
    run = run_case(
        ws,
        "TC-QK-103",
        device_spec=world_spec,
        propose=False,
        authorize=["vpd_entry", "route_planning"],  # NO vehicle_motion and NO supervisor
        dry_run_before_motion=True,
    )
    by = {s["step_id"]: s for s in run["steps"]}
    assert by["S1"]["outcome"] == "passed"
    assert by["S2"]["outcome"] == "passed"
    assert by["S3"]["outcome"] == "skipped"
    assert by["S3"]["final_status"] == "dry_run_before_motion"
    assert all(by[sid]["outcome"] == "not_run" for sid in ("S4", "S5", "S6", "S11"))
    assert run["motion"] == []
    assert run["motion_dry_run"]["enabled"] is True
    assert run["motion_dry_run"]["stopped_before_step"] == "S3"
    assert run["motion_dry_run"]["pre_motion_steps_ok"] is True
    assert run["motion_dry_run"]["obs"]
    assert run["verdict"]["verdict"] != "passed"


def test_tc_qk_260_and_261_lint_and_readiness_clean():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    kn = KnowledgeStore(ws.root).snapshot()
    for cid in ("TC-QK-260", "TC-QK-261"):
        case = ws.load_case(cid)
        issues = C.lint(case, app, kn, ws.policy())
        errors = [it for it in issues if it.get("level") == "error"]
        assert errors == [], (cid, issues)
    rd = readiness(ws, ["TC-QK-260", "TC-QK-261"])
    assert rd["summary"]["analysis_errors"] == 0
    assert rd["summary"]["inspection_errors"] == 0


def test_detect_explore_invariants_sorts_obs_numerically_when_states_list_later_obs(tmp_path):
    rdir = tmp_path / "explore-order"
    for oid, texts, state in (
        ("obs-0001", ["收藏及常去", "收藏夹", "4号车位", "停泊位置"], "qk_vpd_home"),
        ("obs-0002", ["收藏夹", "反馈", "暂无收藏"], "qk_favorites"),
        ("obs-0005", ["收藏夹", "反馈", "4号车位"], "qk_favorites"),
    ):
        odir = rdir / "obs" / oid
        odir.mkdir(parents=True, exist_ok=True)
        write_json(odir / "observation.json", {
            "obs_id": oid,
            "ts": "2026-12-28T10:00:00+08:00",
            "texts": texts,
            "page": {"state": state, "active": [state]},
            "screenshot": {"status": "skipped"},
        })
    kn = _make_copy_store(tmp_path / "data", [
        {
            "id": kid,
            "kind": "generic_invariant",
            "subject": f"generic.{kid}",
            "statement": kid,
            "expected": kid,
            "applies_to": {"app": "*"},
            "source": {"type": "reviewer", "ref": "pytest"},
            "status": "confirmed",
            "history": [],
        }
        for kid in ("K-GEN-002", "K-GEN-003", "K-GEN-005")
    ])
    exp = {
        "run_id": "explore-order",
        "app": "qiankun_hm",
        "goal": "排序测试",
        # Deliberately put later obs-0005 in states while transitions hold earlier empty obs-0002
        "states": {
            "qk_favorites": {"declared": True, "obs": "obs-0005", "texts": ["收藏夹", "4号车位"]},
            "qk_vpd_home": {"declared": True, "obs": "obs-0001", "texts": ["收藏及常去", "收藏夹", "4号车位"]},
        },
        "transitions": [
            {"id": "T1", "from": "qk_vpd_home", "label": "收藏夹", "to": "qk_favorites",
             "obs_before": "obs-0001", "obs_after": "obs-0002"},
        ],
    }
    viols = detect_explore_invariants(exp, rdir, knowledge=kn)
    by_rule = {v["rule_id"]: v for v in viols}
    assert set(by_rule) == {"K-GEN-002", "K-GEN-003"}
    assert by_rule["K-GEN-003"]["obs_after"] == "obs-0002"
    assert by_rule["K-GEN-003"]["obs_recovered"] == "obs-0005"


def test_version_interval_preserves_strict_bounds_and_ui_copy_match_reports_collection_error(tmp_path):
    from vpdtest.knowledge import _version_interval

    assert _version_interval(">2.0.5.200,>=2.0.5.200") == ((2, 0, 5, 200), False, None, False)
    assert _version_interval("<2.0.5.300,<=2.0.5.300") == (None, False, (2, 0, 5, 300), False)
    assert _version_interval(">2.0.5.200,==2.0.5.200") is None
    assert _version_interval("<2.0.5.200,==2.0.5.200") is None

    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    kn = _make_copy_store(tmp_path, [
        {
            "id": "K-COPY-ERR",
            "kind": "ui_copy",
            "subject": "qiankun_hm.vpd_home.search_placeholder",
            "statement": "new",
            "expected": {"exact": "搜车位号、电梯设为终点"},
            "applies_to": {"app": "qiankun_hm", "app_version": "2.0.5.300"},
            "source": {"type": "reviewer", "ref": "pytest"},
            "status": "confirmed",
            "history": [],
        }
    ], facts={"app": "qiankun_hm", "app_version": "2.0.5.300"})
    assertion = {
        "id": "A_COPY",
        "at": "S1",
        "type": "ui_copy_match",
        "target": "qk_search_entry",
        "subject": "qiankun_hm.vpd_home.search_placeholder",
        "desc": "校验当前版本搜索栏文案",
    }
    steps = {"S1": {"step_id": "S1", "action": "wait", "outcome": "passed", "final_obs": "obs-0001", "critical": True}}
    obs_err = {
        "obs_id": "obs-0001",
        "fresh": True,
        "tree": {"status": "ok"},
        "foreground_query_errors": [{"stage": "final", "error_class": "adb_error", "error": "boom"}],
        "screenshot": {"status": "skipped"},
        "page": {"state": "qk_vpd_home", "active": ["qk_vpd_home"]},
    }
    empty_tree = UiTree({"attributes": {"type": "root", "bounds": "[0,0][1080,2400]"}, "children": []})
    res = verdict.evaluate_assertion(assertion, steps, lambda _oid: (obs_err, empty_tree), kn, app)
    assert res["result"] == "error"


def test_step_triggers_motion_covers_step_side_effect_and_any_target_action():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    assert _step_triggers_motion({"action": "wait", "side_effect": "vehicle_motion"}, app) is True
    assert _step_triggers_motion({"action": "long_press", "target": "qk_start"}, app) is True
    assert _step_triggers_motion({"action": "hold", "target": {"side_effect": "vehicle_motion"}}, app) is True
    assert _step_triggers_motion({"action": "long_press", "target": "qk_find_along"}, app) is False
