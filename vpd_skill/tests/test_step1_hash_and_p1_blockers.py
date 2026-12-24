"""Step 1 Evolution Tests:
- Aggressive hash removal (zero stale approvals on UI/policy/engine edits, preserved replays)
- Issue #321: policy.py data-card action separation + 2.0.4 VPD_HOME_VIEW default spot card
- Issue #322: enter key 2054, search-spot explicit ENTER + 4-frame quiescence, enter-vpd subpage fast ready
- Issue #56/#135: qiankun_hm vehicle_fault UI provider unlocking 5 core cases
- Issue #247: motor_hm atomic login capability + cross-device kick confirmation context
"""
from pathlib import Path
import pytest

from vpdtest import cases as C
from vpdtest.case_readiness import readiness
from vpdtest.devices.harmony_hdc import KEYS
from vpdtest.devices.replay import ReplayDevice
from vpdtest.login import login_app
from vpdtest.tree import UiTree
from vpdtest.util import write_json
from vpdtest.vpd_nav import enter_vpd_app, search_spot_app, start_plan_app


def _assert_k89_review_unblocked(row):
    assert row["review"]["state"] == "approved" and row["review"]["valid"] is True, row["case"]
    promo = row["promotion"]
    # regression 是终态（no_next_stage），eligible 表示满足下阶段晋级，
    # 而工作机将草案推入 candidate 后因真机重放尚不足 2 次显示 blocked 属正常进度状态，非审核/资产阻断。
    if row["status"] == "candidate" and promo["status"] == "blocked":
        reason = promo.get("reason") or ""
        assert row["replay"]["ok"] is False, row["case"]
        assert "重放" in reason and "审核" not in reason and "lint" not in reason.lower(), row["case"]
    else:
        assert promo["status"] in ("eligible", "no_next_stage"), row["case"]


def test_aggressive_hash_removal_unlocks_all_k89_reviews_and_preserves_replays(ws):
    report = readiness(ws)
    assert report["summary"]["analysis_errors"] == 0
    assert report["summary"]["inspection_errors"] == 0
    # Zero stale reviews across the entire 43-case repository!
    assert report["summary"]["review"].get("stale", 0) == 0
    for cid in ("TC-QK-240", "TC-QK-241", "TC-QK-243", "TC-QK-244", "TC-QK-245",
                "TC-QK-246", "TC-QK-247", "TC-QK-248", "TC-QK-249"):
        row = next(r for r in report["results"] if r["case"] == cid)
        _assert_k89_review_unblocked(row)


def test_k89_candidate_replay_shortfall_readiness_separation(ws):
    from vpdtest.knowledge import KnowledgeStore

    # Decouple fixture from future live promotions/replays on TC-QK-245 in data/cases/.
    c245 = ws.load_case("TC-QK-245")
    c245["status"] = "draft"
    c245["replays"] = []
    c245.pop("product_status", None)
    write_json(ws.case_path("TC-QK-245"), c245)

    kn = KnowledgeStore(ws.root)
    C.promote(ws, "TC-QK-245", "candidate", kn)
    row = readiness(ws, ["TC-QK-245"])["results"][0]
    assert row["status"] == "candidate"
    assert row["promotion"]["status"] == "blocked"
    _assert_k89_review_unblocked(row)

    # Stale asset review binding must still be caught independently
    c245 = ws.load_case("TC-QK-245")
    c245["asset_review"]["binding"]["gated_authorizations"] = []
    write_json(ws.case_path("TC-QK-245"), c245)
    stale_row = readiness(ws, ["TC-QK-245"])["results"][0]
    assert stale_row["review"]["state"] == "stale" and stale_row["review"]["valid"] is False


def test_issue321_spot_card_data_labels_and_204_default_spot_allowed_by_policy(ws):
    pol = ws.policy()
    # 1) Card mixing dynamic spot data + explicit "路线" action label -> ALLOWED
    card_tree = UiTree({
        "attributes": {"type": "Row", "bounds": "[0,0][600,160]", "clickable": "true"},
        "children": [
            {"attributes": {"type": "Text", "text": "24号车位", "bounds": "[10,10][200,60]"}},
            {"attributes": {"type": "Text", "text": "默认", "bounds": "[210,10][280,60]"}},
            {"attributes": {"type": "Text", "text": "B1层", "bounds": "[10,70][100,120]"}},
            {"attributes": {"type": "Text", "text": "A176", "bounds": "[110,70][220,120]"}},
            {"attributes": {"type": "Text", "text": "路线", "bounds": "[480,40][580,100]"}},
        ],
    })
    res = pol.check_tap(card_tree, (300, 80), "tree", {"side_effect": "route_planning"},
                        foreground="com.yinwang.qiankunapp.hm")
    assert res["allowed"] and res["authorization_source"] == "task_policy"

    # 2) Card mixing "路线" with dangerous "开始" or ambiguous "帮助" -> STILL DENIED
    bad_motion = UiTree({
        "attributes": {"type": "Row", "bounds": "[0,0][600,160]", "clickable": "true"},
        "children": [
            {"attributes": {"type": "Text", "text": "24号车位", "bounds": "[10,10][200,60]"}},
            {"attributes": {"type": "Text", "text": "路线", "bounds": "[300,10][400,60]"}},
            {"attributes": {"type": "Text", "text": "开始", "bounds": "[420,10][550,60]"}},
        ],
    })
    assert not pol.check_tap(bad_motion, (300, 40), "tree", {"side_effect": "route_planning"})["allowed"]

    # 3) 2.0.4 VPD_HOME_VIEW default spot GridItem ("24号车位" + "默认" + ":") -> ALLOWED, while "默认上车点" -> DENIED
    home_tree = UiTree({
        "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,0][1000,1800]"},
        "children": [
            {"attributes": {"type": "Grid", "bounds": "[40,800][960,950]"}, "children": [
                {"attributes": {"type": "GridItem", "bounds": "[50,810][480,940]", "clickable": "true"}, "children": [
                    {"attributes": {"type": "Text", "text": "24号车位", "bounds": "[60,820][240,880]"}},
                    {"attributes": {"type": "Text", "text": "默认", "bounds": "[250,820][320,880]"}},
                    {"attributes": {"type": "Text", "text": ":", "bounds": "[420,820][470,880]"}},
                ]},
                {"attributes": {"type": "GridItem", "bounds": "[500,810][940,940]", "clickable": "true"}, "children": [
                    {"attributes": {"type": "Text", "text": "默认上车点", "bounds": "[510,820][700,880]"}},
                    {"attributes": {"type": "Text", "text": "默认", "bounds": "[710,820][780,880]"}},
                ]},
            ]}
        ],
    })
    ok_chip = pol.check_tap(home_tree, (200, 860), "tree", {"side_effect": "route_planning"},
                            foreground="com.yinwang.qiankunapp.hm")
    assert ok_chip["allowed"] and ok_chip["authorization_source"] == "task_policy"
    deny_pickup = pol.check_tap(home_tree, (650, 860), "tree", {"side_effect": "route_planning"},
                                foreground="com.yinwang.qiankunapp.hm")
    assert not deny_pickup["allowed"]


def test_issue322_enter_key_subpage_ready_and_search_quiescence(ws, tmp_path):
    assert KEYS["enter"] == "2054"

    world_path = tmp_path / "qk_p1_world.json"
    write_json(world_path, {
        "bundle": "com.yinwang.qiankunapp.hm",
        "app_version": "2.0.4.102",
        "screen": [1264, 1848],
        "display": {"density": 2.75, "device_form": "foldable"},
        "initial": {"foreground": "com.yinwang.qiankunapp.hm"},
        "launch_screen": "spot_search",
        "screens": {
            "spot_search": {
                "root": {
                    "t": "RelativeContainer", "id": "SearchPoiPage", "b": [0, 0, 1264, 1848],
                    "children": [
                        {"t": "Search", "id": "search_input", "b": [40, 80, 1100, 180], "children": [
                            {"t": "SearchField", "id": "__SearchField__search_input", "b": [50, 90, 1080, 170],
                             "click": True, "attrs": {"bind": "q"}}
                        ]},
                        {"t": "Column", "id": "search_list", "b": [40, 220, 1200, 1600], "children": [
                            {"t": "Row", "id": "searchPoiSpot_1", "b": [50, 260, 1180, 420],
                             "show_if_flag": "search_submitted", "click": True, "go": "route_res",
                             "children": [
                                 {"t": "Text", "text": "4号车位", "b": [80, 270, 300, 330]},
                                 {"t": "Text", "text": "L1层", "b": [80, 340, 200, 400]},
                                 {"t": "Text", "text": "D015", "b": [220, 340, 360, 400]},
                                 {"t": "Text", "text": "路线", "b": [980, 290, 1120, 370], "click": True, "go": "route_res"},
                             ]}
                        ]},
                    ]
                }
            },
            "route_res": {
                "root": {
                    "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1264, 1848],
                    "children": [
                        {"t": "Text", "text": "距离 120米", "b": [60, 1300, 400, 1380]},
                        {"t": "Button", "text": "开始", "b": [600, 1500, 1180, 1660], "attrs": {"opacity": "1.000000"}},
                    ]
                }
            },
        },
    })
    dev = ReplayDevice(world_path)
    dev.launch(dev.bundle, "EntryAbility")
    app = ws.app("qiankun_hm")

    # 1) enter-vpd when already on SearchPoiPage returns ready(already_subpage) in 0 actions!
    ev = enter_vpd_app(ws, app, dev)
    assert ev["status"] == "ready" and ev["method"] == "already_subpage" and ev["actions"] == 0

    # 2) search-spot explicitly submits ENTER (setting search_submitted flag) and finds 4号车位!
    ss = search_spot_app(ws, app, dev, query="4号车位", mode="name")
    assert ss["status"] == "found"
    assert any(s.get("step") == "submit_search" and s.get("status") == "ok" for s in ss["steps"])
    assert ss["matched_row"]["floor"] == "L1层"

    # 3) start-plan mode=search plans route and reads start_enabled=True without tapping 开始!
    dev2 = ReplayDevice(world_path)
    dev2.launch(dev2.bundle, "EntryAbility")
    sp = start_plan_app(ws, app, dev2, mode="search", query="D015")
    assert sp["status"] == "planned" and sp["start_enabled"] is True


def test_issue56_vehicle_fault_provider_unlocks_five_core_cases(ws):
    app = ws.app("qiankun_hm")
    kn = C.KnowledgeStore(ws.root) if hasattr(C, "KnowledgeStore") else __import__("vpdtest.knowledge", fromlist=["KnowledgeStore"]).KnowledgeStore(ws.root)
    pol = ws.policy()
    for cid in ("TC-QK-214", "TC-QK-216", "TC-QK-219", "TC-QK-227"):
        issues = C.lint(ws.load_case(cid), app, kn, pol)
        assert not any("vehicle_fault" in i.get("problem", "") for i in issues), (cid, issues)


def test_issue247_motor_hm_atomic_login_and_cross_device_confirmation(ws, tmp_path, monkeypatch):
    monkeypatch.setenv("VPD_SECRET_MOTOR_PHONE", "13800138000")
    monkeypatch.setenv("VPD_SECRET_MOTOR_PASSWORD", "SecretPass123")
    world_path = tmp_path / "motor_login_world.json"
    write_json(world_path, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1264, 1848],
        "display": {"density": 2.75, "device_form": "foldable"},
        "initial": {"foreground": "app.huawei.hmos.motor"},
        "launch_screen": "my_logged_out",
        "screens": {
            "my_logged_out": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "Text", "text": "登录/注册", "b": [80, 200, 420, 300], "click": True, "go": "pwd_form"}
                ]}
            },
            "pwd_form": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "TextInput", "b": [80, 300, 1100, 400], "click": True, "bind": "u", "text_bound": "u"},
                    {"t": "TextInput", "b": [80, 450, 1100, 550], "click": True, "bind": "p", "text_bound": "p"},
                    {"t": "Checkbox", "b": [80, 600, 140, 660], "click": True, "attrs": {"checked": "false"}, "go": "pwd_checked"},
                    {"t": "Button", "text": "登录", "b": [80, 720, 1100, 840], "click": True, "go": "car_ready"},
                ]}
            },
            "pwd_checked": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "TextInput", "b": [80, 300, 1100, 400], "click": True, "bind": "u", "text_bound": "u"},
                    {"t": "TextInput", "b": [80, 450, 1100, 550], "click": True, "bind": "p", "text_bound": "p"},
                    {"t": "Checkbox", "b": [80, 600, 140, 660], "click": True, "attrs": {"checked": "true"}},
                    {"t": "Button", "text": "登录", "b": [80, 720, 1100, 840], "click": True, "go": "car_ready"},
                ]}
            },
            "car_ready": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "Text", "text": "示例车辆", "b": [80, 120, 400, 200]},
                    {"t": "TabBar", "b": [0, 1680, 1264, 1848], "children": [
                        {"t": "Column", "b": [200, 1690, 500, 1840], "click": True, "sel": True, "children": [
                            {"t": "Text", "text": "爱车", "b": [240, 1710, 460, 1800]}
                        ]},
                        {"t": "Column", "b": [700, 1690, 1000, 1840], "click": True, "children": [
                            {"t": "Text", "text": "我的", "b": [740, 1710, 960, 1800]}
                        ]},
                    ]},
                ]}
            },
        },
    })
    orig_key = ReplayDevice.key
    def _ime_safe_key(d, name):
        if name == "back" and d.current_screen() in ("pwd_form", "pwd_checked"):
            return d._res("key_back", raw="keyEvent Back (dismiss IME)")
        return orig_key(d, name)
    monkeypatch.setattr(ReplayDevice, "key", _ime_safe_key)
    dev = ReplayDevice(world_path)
    dev.launch(dev.bundle, "EntryAbility")
    res = login_app(ws, ws.app("motor_hm"), dev, authorize=["account_state"])
    assert res["status"] == "logged_in" and res["method"] == "password"
    # Verify cross-device login kick dialog confirmation maps to account_state (#247)
    kick_tree = UiTree({
        "attributes": {"type": "orgRoot", "bounds": "[0,0][1264,1848]"},
        "children": [{
            "attributes": {"type": "Dialog", "bounds": "[120,600][1144,1240]"},
            "children": [
                {"attributes": {"type": "Text", "text": "此账号已在其他设备上登录，是否在此设备上登录？", "bounds": "[180,680][1080,820]"}},
                {"attributes": {"type": "Button", "text": "确定", "bounds": "[640,1020][1040,1160]", "clickable": "true"}},
            ],
        }],
    })
    pol = ws.policy()
    auto_res = pol.check_tap(kick_tree, (840, 1090), "tree", {"side_effect": "account_state"}, authorized=set())
    assert auto_res["allowed"] is True and auto_res["authorization_source"] == "basic_policy"
    assert pol.check_tap(kick_tree, (840, 1090), "tree", {"side_effect": "account_state"}, authorized={"account_state"})["allowed"]


def test_coderabbit_fixes_vehicle_fault_runtime_evaluation(ws):
    from vpdtest.conditions import evaluate_guard
    app = ws.app("qiankun_hm")
    obs = {
        "obs_id": "obs-vf-1", "ts": "2026-12-01T00:00:00+00:00", "source": "replay", "fresh": True,
        "foreground": app.bundle, "tree": {"status": "ok"}, "page": {"state": "qk_route_result"},
        "action_epoch": 1, "clock_s": 10.0, "scope": {"app": app.id, "app_version": "2.0.4.102"},
    }
    fault_tree = UiTree({
        "attributes": {"type": "Column", "bounds": "[0,0][1264,1848]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,900][1264,1848]"},
            "children": [
                {"attributes": {"type": "Text", "text": "车辆故障，请检修后再试", "bounds": "[60,1200][900,1280]"}},
                {"attributes": {"type": "Button", "text": "开始", "opacity": "0.400000", "bounds": "[600,1500][1180,1660]"}},
            ],
        }],
    })
    healthy_tree = UiTree({
        "attributes": {"type": "Column", "bounds": "[0,0][1264,1848]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,900][1264,1848]"},
            "children": [
                {"attributes": {"type": "Text", "text": "车辆状态正常", "bounds": "[60,1200][900,1280]"}},
                {"attributes": {"type": "Button", "text": "开始", "opacity": "1.000000", "bounds": "[600,1500][1180,1660]"}},
            ],
        }],
    })
    guard = {"condition": "vehicle_fault", "equals": True}
    r_fault = evaluate_guard(guard, app.meta["conditions"], {}, None, app, obs, fault_tree)
    assert r_fault["status"] == "true" and r_fault["scope"]["vehicle"] == "container:VPD_HOME_VIEW"
    r_ok = evaluate_guard(guard, app.meta["conditions"], {}, None, app, obs, healthy_tree)
    assert r_ok["status"] == "false" and r_ok["scope"]["vehicle"] == "container:VPD_HOME_VIEW"
    # Historical cross-observation carry ("at") must still be rejected even at same action_epoch
    obs2 = {**obs, "obs_id": "obs-vf-2", "clock_s": 11.0}
    r_cross = evaluate_guard(
        {"condition": "vehicle_fault", "equals": True, "at": "S1"},
        app.meta["conditions"],
        {"S1": {"outcome": "passed", "final_obs": "obs-vf-1"}},
        lambda _oid: (obs, fault_tree),
        app, obs2, fault_tree,
    )
    assert r_cross["status"] == "unknown"
    # Fresh re-evaluation by Executor._operation_condition across obs A (selection) -> obs B (execution) MUST succeed
    from types import SimpleNamespace
    from vpdtest.execute import Executor
    ex_ctx = SimpleNamespace(
        app=app, conditions=app.meta["conditions"], step_results={},
        store=SimpleNamespace(dir=ws.runs_dir),
    )
    ex = Executor(ex_ctx)
    step = {"id": "S-guarded", "when": {"condition": "vehicle_fault", "equals": False}}
    sel = ex._operation_condition(step, obs, healthy_tree)
    assert sel["status"] == "true"
    step_selected = {**step, "_selected_condition": sel}
    rechecked = ex._operation_condition(step_selected, obs2, healthy_tree)
    assert rechecked["status"] == "true"
    # And if obs B now shows a vehicle fault, fresh re-evaluation immediately catches it!
    rechecked_fault = ex._operation_condition(step_selected, obs2, fault_tree)
    assert rechecked_fault["status"] == "false"


def test_coderabbit_fixes_legacy_binding_and_replay_coverage():
    # Legacy binding missing gated_authorizations must NOT approve vehicle_selection or account_state
    ok_empty, _ = C._binding_compatible({"case_id": "TC-1"}, {"case_id": "TC-1", "gated_authorizations": []})
    assert ok_empty is True
    ok_esc, fields = C._binding_compatible({"case_id": "TC-1"}, {"case_id": "TC-1", "gated_authorizations": ["vehicle_selection"]})
    assert ok_esc is False and fields == ["gated_authorizations"]

    # Legacy replays without coverage cannot qualify a newly added required assertion
    case = {
        "id": "TC-COV-1", "app": "qiankun_hm", "steps": [{"id": "S1", "action": "wait", "seconds": 0.1}],
        "assertions": [{"id": "A1", "type": "text_present", "at": "S1", "text": "OK", "oracle_refs": ["K1"]}],
    }
    old_hash = C.content_hash(case)
    case["replays"] = [
        {"run_id": "r1", "verdict": "passed", "hash": old_hash, "started": "2026-12-01T00:00:00+00:00", "finished": "2026-12-01T00:00:01+00:00"},
        {"run_id": "r2", "verdict": "passed", "hash": old_hash, "started": "2026-12-01T00:00:02+00:00", "finished": "2026-12-01T00:00:03+00:00"},
    ]
    assert C.replay_basis(case)["ok"] is True
    case["assertions"].append({"id": "A2", "type": "text_present", "at": "S1", "text": "NEW", "oracle_refs": ["K1"]})
    assert C.replay_basis(case)["ok"] is False


def test_coderabbit_fixes_policy_hidden_badge_and_motor_kick_confirm(ws, tmp_path, monkeypatch):
    pol = ws.policy()
    hidden_badge_tree = UiTree({
        "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,0][1000,1800]"},
        "children": [{
            "attributes": {"type": "Grid", "bounds": "[40,800][960,950]"},
            "children": [{
                "attributes": {"type": "GridItem", "bounds": "[50,810][480,940]", "clickable": "true"},
                "children": [
                    {"attributes": {"type": "Text", "text": "24号车位", "bounds": "[60,820][240,880]"}},
                    {"attributes": {"type": "Row", "visible": "false", "bounds": "[250,820][320,880]"}, "children": [
                        {"attributes": {"type": "Text", "text": "默认", "bounds": "[250,820][320,880]"}}
                    ]},
                ],
            }],
        }],
    })
    assert not pol.check_tap(hidden_badge_tree, (200, 860), "tree", {"side_effect": "route_planning"},
                             foreground="com.yinwang.qiankunapp.hm")["allowed"]

    # End-to-end motor_hm login with cross-device kick confirmation dialog
    monkeypatch.setenv("VPD_SECRET_MOTOR_PHONE", "13800138000")
    monkeypatch.setenv("VPD_SECRET_MOTOR_PASSWORD", "SecretPass123")
    world_path = tmp_path / "motor_kick_world.json"
    write_json(world_path, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1264, 1848],
        "display": {"density": 2.75, "device_form": "foldable"},
        "initial": {"foreground": "app.huawei.hmos.motor"},
        "launch_screen": "pwd_checked",
        "screens": {
            "pwd_checked": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "TextInput", "b": [80, 300, 1100, 400], "click": True, "bind": "u", "text_bound": "u"},
                    {"t": "TextInput", "b": [80, 450, 1100, 550], "click": True, "bind": "p", "text_bound": "p"},
                    {"t": "Checkbox", "b": [80, 600, 140, 660], "click": True, "attrs": {"checked": "true"}},
                    {"t": "Button", "text": "登录", "b": [80, 720, 1100, 840], "click": True, "go": "kick_dialog"},
                ]}
            },
            "kick_dialog": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "Dialog", "b": [120, 600, 1144, 1240], "children": [
                        {"t": "Text", "text": "此账号已在其他设备上登录，是否在此设备上登录？", "b": [180, 680, 1080, 820]},
                        {"t": "Button", "text": "确定", "b": [640, 1020, 1040, 1160], "click": True, "go": "car_ready"},
                    ]}
                ]}
            },
            "car_ready": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "Text", "text": "示例车辆", "b": [80, 120, 400, 200]},
                    {"t": "TabBar", "b": [0, 1680, 1264, 1848], "children": [
                        {"t": "Column", "b": [200, 1690, 500, 1840], "click": True, "sel": True, "children": [
                            {"t": "Text", "text": "爱车", "b": [240, 1710, 460, 1800]}
                        ]},
                        {"t": "Column", "b": [700, 1690, 1000, 1840], "click": True, "children": [
                            {"t": "Text", "text": "我的", "b": [740, 1710, 960, 1800]}
                        ]},
                    ]},
                ]}
            },
        },
    })
    orig_key = ReplayDevice.key
    monkeypatch.setattr(ReplayDevice, "key", lambda d, name: d._res("key_back") if name == "back" and d.current_screen() == "pwd_checked" else orig_key(d, name))
    dev = ReplayDevice(world_path)
    dev.launch(dev.bundle, "EntryAbility")
    res = login_app(ws, ws.app("motor_hm"), dev, authorize=["account_state"])
    assert res["status"] == "logged_in" and any(s.get("step") == "confirm_kick" and s.get("status") == "ok" for s in res["steps"])


def test_coderabbit_fixes_nav_name_mismatch_disabled_start_and_secret_query(ws, tmp_path):
    from vpdtest.vpd_nav import _extract_matched_spot_row
    from vpdtest.capability_runtime import capability_target_refs
    app = ws.app("qiankun_hm")
    # 1) capability_target_refs returns real target IDs, not side-effect names
    for cap in ({"capability": "search_spot", "query": "4号车位"}, {"capability": "start_plan", "mode": "search", "query": "4号车位"}):
        refs = capability_target_refs(cap)
        assert "qk_search_entry" in refs and "vpd_entry" not in refs and "route_planning" not in refs

    # 2) Name search must reject row that does not contain requested query
    obs = {"layout": {"panes": 1}, "page": {"state": "qk_spot_search"}}
    mismatch_tree = UiTree({
        "attributes": {"type": "RelativeContainer", "id": "SearchPoiPage", "bounds": "[0,0][1264,1848]"},
        "children": [
            {"attributes": {"type": "Search", "id": "search_input", "bounds": "[40,80][1100,180]"}, "children": [
                {"attributes": {"type": "SearchField", "id": "__SearchField__search_input", "text": "A01", "bounds": "[50,90][1080,170]"}}
            ]},
            {"attributes": {"type": "Column", "id": "search_list", "bounds": "[40,220][1200,1600]"}, "children": [
                {"attributes": {"type": "Row", "id": "searchPoiSpot_1", "clickable": "true", "bounds": "[50,260][1180,420]"}, "children": [
                    {"attributes": {"type": "Text", "text": "A01", "bounds": "[80,270][300,330]"}},
                ]}
            ]},
        ],
    })
    st, row, _ = _extract_matched_spot_row(app, mismatch_tree, obs, "1", "name")
    assert st == "none" and row is None

    # 3) start_enabled must be False when Button has enabled=false even without opacity attr
    world_path = tmp_path / "disabled_start_world.json"
    write_json(world_path, {
        "bundle": "com.yinwang.qiankunapp.hm",
        "app_version": "2.0.4.102",
        "screen": [1264, 1848],
        "display": {"density": 2.75, "device_form": "foldable"},
        "initial": {"foreground": "com.yinwang.qiankunapp.hm"},
        "launch_screen": "home",
        "screens": {
            "home": {
                "root": {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "Text", "text": "泊车代驾", "b": [60, 100, 300, 160]},
                    {"t": "Grid", "b": [40, 800, 960, 950], "children": [
                        {"t": "GridItem", "b": [50, 810, 480, 940], "click": True, "go": "route_disabled", "children": [
                            {"t": "Text", "text": "24号车位", "b": [60, 820, 240, 880]},
                            {"t": "Text", "text": "默认", "b": [250, 820, 320, 880]},
                        ]}
                    ]}
                ]}
            },
            "route_disabled": {
                "root": {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "Button", "text": "开始", "b": [600, 1500, 1180, 1660], "attrs": {"enabled": "false"}}
                ]}
            },
        },
    })
    dev = ReplayDevice(world_path)
    dev.launch(dev.bundle, "EntryAbility")
    sp = start_plan_app(ws, app, dev, mode="default_spot")
    assert sp["status"] == "planned" and sp["start_enabled"] is False

    # 4) review_routing must reject historical evidence when assertion semantics changed
    from test_review_routing import evidence, routing
    from test_asset_review import _asset
    case = _asset(ws)
    run, _ = evidence(ws, case, "pass")
    assert routing(ws, case, run["run_id"])["route"] == "independent_agent"
    case["assertions"][0]["text"] = "CHANGED_SEMANTIC_TEXT"
    assert routing(ws, case, run["run_id"])["route"] == "evidence_needed"

    # 5) Executor rejects secret-referencing query in search_spot and start_plan capabilities
    from types import SimpleNamespace
    from vpdtest.execute import Executor
    from vpdtest.params import Params
    pc = Params({"sec": {"secret": "DUMMY"}}, {"DUMMY": "topsecret"}, "run-sec-1")
    assert Executor._vin_references_secret("${var:sec}", pc) is True
    dummy_ctx = SimpleNamespace(
        app=app, params=pc, authorized=set(),
        dispatcher=SimpleNamespace(held_step=lambda *a, **k: None),
        motion=SimpleNamespace(locked=lambda: False),
        store=SimpleNamespace(event=lambda *a, **k: None),
    )
    ex = Executor(dummy_ctx)
    blocked = ex.run_capability({"capability": "search_spot", "query": "${var:sec}"}, step_id="S-sec")
    assert blocked["outcome"] == "blocked" and blocked["final_status"] == "capability_invalid_param"
    blocked2 = ex.run_capability({"capability": "start_plan", "mode": "search", "query": "${var:sec}"}, step_id="S-sec2")
    assert blocked2["outcome"] == "blocked" and blocked2["final_status"] == "capability_invalid_param"


def test_coderabbit_fixes_clear_text_failure_and_pending_tree_not_empty_result(ws, tmp_path, monkeypatch):
    from vpdtest.devices import DeviceResult
    app = ws.app("qiankun_hm")
    world_path = tmp_path / "qk_clear_fail_world.json"
    write_json(world_path, {
        "bundle": "com.yinwang.qiankunapp.hm",
        "app_version": "2.0.4.102",
        "screen": [1264, 1848],
        "display": {"density": 2.75, "device_form": "foldable"},
        "initial": {"foreground": "com.yinwang.qiankunapp.hm"},
        "launch_screen": "spot_search",
        "screens": {
            "spot_search": {
                "root": {
                    "t": "RelativeContainer", "id": "SearchPoiPage", "b": [0, 0, 1264, 1848],
                    "children": [
                        {"t": "Search", "id": "search_input", "b": [40, 80, 1100, 180], "children": [
                            {"t": "SearchField", "id": "__SearchField__search_input", "text": "OLD",
                             "b": [50, 90, 1080, 170], "click": True}
                        ]},
                    ]
                }
            }
        },
    })
    dev = ReplayDevice(world_path)
    dev.launch(dev.bundle, "EntryAbility")
    # 1) Failing clear_text must stop immediately without proceeding into input_text
    input_called = []
    monkeypatch.setattr(dev, "clear_text", lambda *a, **k: DeviceResult(ok=False, sent=False, op="clear_text", error_class="command_failed", error="clear err"))
    orig_input = dev.input_text
    def _track_input(*a, **k):
        input_called.append(True)
        return orig_input(*a, **k)
    monkeypatch.setattr(dev, "input_text", _track_input)
    res = search_spot_app(ws, app, dev, query="4号车位", mode="name")
    assert res["status"] == "blocked" and not input_called

    # 2) Unavailable tree during search polling must NOT be counted as empty_result
    dev2 = ReplayDevice(world_path)
    dev2.launch(dev2.bundle, "EntryAbility")
    orig_dump = dev2.dump_tree
    dump_calls = [0]
    def _flaky_dump(*a, **k):
        dump_calls[0] += 1
        if dump_calls[0] >= 5:  # after submit_search, return unavailable trees
            return DeviceResult(ok=False, sent=False, op="dump_tree", error_class="command_failed", error="tree unavailable")
        return orig_dump(*a, **k)
    monkeypatch.setattr(dev2, "dump_tree", _flaky_dump)
    res2 = search_spot_app(ws, app, dev2, query="4号车位", mode="name", timeout_s=3.0)
    assert res2["status"] != "empty_result"


def test_coderabbit_round2_fixes(ws, tmp_path):
    from vpdtest.vpd_nav import _extract_matched_spot_row
    from vpdtest import runtime_data
    from vpdtest.verdict import evaluate_assertion

    # 1) Legacy coverage rows lacking spec_hash must NOT qualify a changed assertion
    case = {
        "id": "TC-LEGACY-COV", "app": "qiankun_hm", "steps": [{"id": "S1", "action": "wait", "seconds": 0.1}],
        "assertions": [{"id": "A1", "type": "text_present", "at": "S1", "text": "OLD", "oracle_refs": ["K1"]}],
    }
    old_h = C.content_hash(case)
    case["replays"] = [
        {"run_id": "r1", "verdict": "passed", "hash": old_h,
         "started": "2026-12-01T00:00:00+00:00", "finished": "2026-12-01T00:00:01+00:00",
         "coverage": {"assertions": [{"id": "A1", "result": "pass", "applicable": True, "verified": True}]}},
        {"run_id": "r2", "verdict": "passed", "hash": old_h,
         "started": "2026-12-01T00:00:02+00:00", "finished": "2026-12-01T00:00:03+00:00",
         "coverage": {"assertions": [{"id": "A1", "result": "pass", "applicable": True, "verified": True}]}},
    ]
    assert C.replay_basis(case)["ok"] is True
    case["assertions"][0]["text"] = "CHANGED"
    assert C.replay_basis(case)["ok"] is False

    # 1b) Obsolete real-device replay + 2 new offline replays with new spec_hash must exclude obsolete real-device row
    new_spec = C.assertion_spec_hash(case["assertions"][0])
    old_spec = C.assertion_spec_hash({**case["assertions"][0], "text": "OLD"})
    case["replays"] = [
        {"run_id": "real-old", "verdict": "passed", "validation_level": "real_device", "hash": old_h,
         "ts": "2026-12-01T00:00:01+00:00",
         "started": "2026-12-01T00:00:00+00:00", "finished": "2026-12-01T00:00:01+00:00",
         "coverage": {"assertions": [{"id": "A1", "result": "pass", "applicable": True, "verified": True, "spec_hash": old_spec}]}},
        {"run_id": "off-1", "verdict": "passed", "validation_level": "offline_replay", "hash": C.content_hash(case),
         "ts": "2026-12-01T00:00:03+00:00",
         "started": "2026-12-01T00:00:02+00:00", "finished": "2026-12-01T00:00:03+00:00",
         "coverage": {"assertions": [{"id": "A1", "result": "pass", "applicable": True, "verified": True, "spec_hash": new_spec}]}},
        {"run_id": "off-2", "verdict": "passed", "validation_level": "offline_replay", "hash": C.content_hash(case),
         "ts": "2026-12-01T00:00:05+00:00",
         "started": "2026-12-01T00:00:04+00:00", "finished": "2026-12-01T00:00:05+00:00",
         "coverage": {"assertions": [{"id": "A1", "result": "pass", "applicable": True, "verified": True, "spec_hash": new_spec}]}},
    ]
    basis_new = C.replay_basis(case)
    assert basis_new["ok"] is True
    assert basis_new["replays"] == ["off-1", "off-2"]
    assert all(r["validation_level"] != "real_device" for r in basis_new["rows"])

    # 2) Code-mode matching must reject floor labels like "B1" and accept spot code "D015"
    app = ws.app("qiankun_hm")
    obs = {"layout": {"panes": 1}, "page": {"state": "qk_spot_search"}}
    row_tree = UiTree({
        "attributes": {"type": "RelativeContainer", "id": "SearchPoiPage", "bounds": "[0,0][1264,1848]"},
        "children": [
            {"attributes": {"type": "Column", "id": "search_list", "bounds": "[40,220][1200,1600]"}, "children": [
                {"attributes": {"type": "Row", "id": "searchPoiSpot_1", "clickable": "true", "bounds": "[50,260][1180,420]"}, "children": [
                    {"attributes": {"type": "Text", "text": "24号车位", "bounds": "[80,270][300,330]"}},
                    {"attributes": {"type": "Text", "text": "B1", "bounds": "[80,340][180,400]"}},
                    {"attributes": {"type": "Text", "text": "D015", "bounds": "[200,340][340,400]"}},
                    {"attributes": {"type": "Text", "text": "路线", "bounds": "[980,290][1120,370]"}},
                ]}
            ]},
        ],
    })
    assert _extract_matched_spot_row(app, row_tree, obs, "B1", "code")[0] == "none"
    assert _extract_matched_spot_row(app, row_tree, obs, "路线", "code")[0] == "none"
    st_code, matched_code, _ = _extract_matched_spot_row(app, row_tree, obs, "D015", "code")
    assert st_code == "found" and matched_code["code"] == "D015" and matched_code["floor"] == "B1"

    # 3) Runtime-bound assertion retains declared (unbound) spec_hash when passed from runner
    declared = {"id": "A1", "type": "text_present", "at": "S1", "text": "${var:spot_name}", "oracle_refs": ["K1"]}
    bound = runtime_data.bind_assertion(declared, {"spot_name": "4号车位"})
    kn = __import__("vpdtest.knowledge", fromlist=["KnowledgeStore"]).KnowledgeStore(ws.root)
    evaluated = evaluate_assertion(bound, {}, lambda _oid: ({}, None), kn, app, spec_hash=C.assertion_spec_hash(declared))
    assert evaluated["spec_hash"] == C.assertion_spec_hash(declared)
    assert evaluated["spec_hash"] != C.assertion_spec_hash(bound)

    # 4) Pending motor kick_confirm dialog already open at start of login_app resolves without needing credentials
    kick_start_world = tmp_path / "motor_kick_start_world.json"
    write_json(kick_start_world, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1264, 1848],
        "display": {"density": 2.75, "device_form": "foldable"},
        "initial": {"foreground": "app.huawei.hmos.motor"},
        "launch_screen": "kick_dialog",
        "screens": {
            "kick_dialog": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "Dialog", "b": [120, 600, 1144, 1240], "children": [
                        {"t": "Text", "text": "此账号已在其他设备上登录，是否在此设备上登录？", "b": [180, 680, 1080, 820]},
                        {"t": "Button", "text": "确定", "b": [640, 1020, 1040, 1160], "click": True, "go": "car_ready"},
                    ]}
                ]}
            },
            "car_ready": {
                "root": {"t": "Column", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "Text", "text": "示例车辆", "b": [80, 120, 400, 200]},
                    {"t": "TabBar", "b": [0, 1680, 1264, 1848], "children": [
                        {"t": "Column", "b": [200, 1690, 500, 1840], "click": True, "sel": True, "children": [
                            {"t": "Text", "text": "爱车", "b": [240, 1710, 460, 1800]}
                        ]},
                        {"t": "Column", "b": [700, 1690, 1000, 1840], "click": True, "children": [
                            {"t": "Text", "text": "我的", "b": [740, 1710, 960, 1800]}
                        ]},
                    ]},
                ]}
            },
        },
    })
    dev_k = ReplayDevice(kick_start_world)
    dev_k.launch(dev_k.bundle, "EntryAbility")
    res_k = login_app(ws, ws.app("motor_hm"), dev_k, authorize=["account_state"])
    assert res_k["status"] == "logged_in" and any(s.get("step") == "confirm_kick_initial" for s in res_k["steps"])



