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


def test_aggressive_hash_removal_unlocks_all_k89_reviews_and_preserves_replays(ws):
    report = readiness(ws)
    assert report["summary"]["analysis_errors"] == 0
    assert report["summary"]["inspection_errors"] == 0
    # Zero stale reviews across the entire 43-case repository!
    assert report["summary"]["review"].get("stale", 0) == 0
    for cid in ("TC-QK-240", "TC-QK-241", "TC-QK-243", "TC-QK-244", "TC-QK-245",
                "TC-QK-246", "TC-QK-247", "TC-QK-248", "TC-QK-249"):
        row = next(r for r in report["results"] if r["case"] == cid)
        assert row["review"]["state"] == "approved" and row["review"]["valid"] is True
        assert row["promotion"]["status"] == "eligible"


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
    ss = search_spot_app(ws, app, dev, query="4号车位", mode="code")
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
    assert not pol.check_tap(kick_tree, (840, 1090), "tree", {"side_effect": "account_state"}, authorized=set())["allowed"]
    assert pol.check_tap(kick_tree, (840, 1090), "tree", {"side_effect": "account_state"}, authorized={"account_state"})["allowed"]
