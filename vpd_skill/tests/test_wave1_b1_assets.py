"""Wave 1 (B1 10-row non-control baseline pack) contract, parameterization, and offline replay tests."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from vpdtest import cases as C, runner
from vpdtest.case_readiness import readiness
from vpdtest.devices.replay import expand
from vpdtest.knowledge import KnowledgeStore
from vpdtest.locate import resolve
from vpdtest.tree import UiTree
from vpdtest.util import read_json, write_json
from vpdtest.workspace import Workspace

REPO_ROOT = Path(__file__).resolve().parents[2]
PROD_DATA = Path(__file__).resolve().parents[1] / "data"
OCT_BASELINE_PATH = REPO_ROOT / "docs" / "baselines" / "onebox-10month-20261027.json"

WAVE1_B1_MAP = {
    "TC-QK-250": "OCT-UI-04",
    "TC-QK-251": "OCT-UI-20",
    "TC-QK-252": "OCT-UI-34",
    "TC-QK-253": "OCT-UI-35",
    "TC-QK-254": "OCT-UI-38",
    "TC-QK-255": "OCT-RT-01",
    "TC-QK-256": "OCT-RT-03",
    "TC-QK-242": "OCT-RT-04",
    "TC-QK-257": "OCT-RT-05",
    "TC-QK-258": "OCT-RT-06",
}

NEW_WAVE1_ORACLES = [
    "K-QK-W1-UI20",
    "K-QK-W1-UI34",
    "K-QK-W1-UI35",
    "K-QK-W1-UI38",
    "K-QK-W1-RT01",
    "K-QK-W1-RT03",
    "K-QK-W1-RT05",
    "K-QK-W1-RT06",
]


def _make_wave1_world(tmp_path: Path, *, vin_tail: str = "002685", poi_id: str = "4000191310",
                      spot_title: str = "B1层-A207 车位") -> Path:
    """Build a realistic multi-screen HarmonyOS qiankun_hm ReplayDevice world exercising all 9 Wave 1 cases."""
    app_bundle = "com.yinwang.qiankunapp.hm"

    def _car_tab(car_name: str):
        return {
            "app": app_bundle,
            "root": {
                "t": "Column", "b": [0, 0, 1320, 2848],
                "children": [
                    {"t": "Image", "id": "vehicleListBgImg", "b": [0, 0, 1320, 160]},
                    {"t": "Column", "b": [0, 160, 1320, 320], "children": [
                        {"t": "Row", "b": [0, 160, 1320, 260], "children": [
                            {"t": "Row", "b": [40, 180, 420, 260], "children": [
                                {"t": "Text", "text": car_name, "click": True, "go": "vehicle_list", "b": [40, 180, 420, 260]},
                            ]},
                        ]},
                    ]},
                    {"t": "Text", "text": "车锁", "b": [100, 1500, 220, 1560]},
                    {"t": "Row", "b": [0, 2600, 1320, 2760], "children": [
                        {"t": "Text", "text": "爱车", "sel": True, "click": True, "b": [550, 2620, 720, 2720]},
                        {"t": "Text", "text": "ADS", "click": True, "go": "vpd_home_l1", "b": [320, 2620, 460, 2720]},
                    ]},
                ],
            },
        }

    def _vpd_home(selected_floor: str, *, scrolled: bool = False):
        children = [
            {"t": "Row", "b": [54, 140, 1266, 220], "children": [
                {"t": "Text", "text": "示例测试园区", "b": [54, 145, 460, 210]},
                {"t": "Text", "text": "泊车代驾", "b": [480, 145, 700, 210]},
            ]},
            {"t": "Column", "b": [1160, 520, 1280, 760], "children": [
                {"t": "Row", "click": True, "sel": selected_floor == "L1", "go": "vpd_home_l1",
                 "b": [1160, 520, 1280, 630], "children": [
                     {"t": "Text", "text": "L1", "sel": selected_floor == "L1", "b": [1180, 540, 1260, 610]},
                 ]},
                {"t": "Row", "click": True, "sel": selected_floor == "B1", "go": "vpd_home_b1",
                 "b": [1160, 640, 1280, 750], "children": [
                     {"t": "Text", "text": "B1", "sel": selected_floor == "B1", "b": [1180, 660, 1260, 730]},
                 ]},
            ]},
            {"t": "Button", "text": "回自车", "click": True, "b": [1080, 820, 1280, 920]},
            {"t": "Row", "click": True, "go": "spot_search", "b": [54, 1420, 1266, 1520], "children": [
                {"t": "Text", "text": "搜索", "b": [120, 1440, 300, 1500]},
            ]},
            {"t": "Row", "click": True, "go": "route_result_along", "b": [54, 1560, 1266, 1680], "children": [
                {"t": "Text", "text": "沿途找车位", "b": [100, 1585, 480, 1655]},
            ]},
            {"t": "GridItem", "b": [54, 1700, 620, 1840], "children": [
                {"t": "Text", "text": spot_title, "b": [70, 1720, 480, 1780]},
                {"t": "Column", "click": True, "go": "fav_spot_panel", "b": [500, 1710, 600, 1820], "children": [
                    {"t": "Text", "text": ":", "b": [530, 1730, 570, 1800]},
                ]},
            ]},
        ]
        if scrolled:
            children.append({
                "t": "Column", "b": [54, 1900, 1266, 2140], "children": [
                    {"t": "Text", "text": "停泊位置", "b": [80, 1920, 360, 1980]},
                    {"t": "Text", "text": "B1层 A207车位", "b": [80, 2000, 560, 2080]},
                ],
            })
        return {
            "app": app_bundle,
            "on_swipe_up": "vpd_home_scrolled",
            "on_back": "car_tab_target",
            "root": {
                "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1320, 2848],
                "children": children,
            },
        }

    fav_spot_panel = {
        "app": app_bundle,
        "on_back": "vpd_home_l1",
        "root": {
            "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Row", "b": [40, 1400, 1280, 1700], "children": [
                    {"t": "Column", "b": [60, 1420, 960, 1680], "children": [
                        {"t": "Text", "text": spot_title, "b": [80, 1440, 640, 1510]},
                        {"t": "Row", "b": [80, 1530, 640, 1600], "children": [
                            {"t": "Text", "text": "B1层", "b": [80, 1535, 220, 1595]},
                            {"t": "Text", "text": "B1-A207车位", "b": [240, 1535, 560, 1595]},
                        ]},
                    ]},
                    {"t": "Column", "b": [980, 1440, 1240, 1580], "children": [
                        {"t": "Text", "text": "编辑", "b": [1020, 1470, 1200, 1540]},
                    ]},
                ]},
                {"t": "Text", "text": "添加标签", "b": [80, 1740, 340, 1810]},
            ],
        },
    }

    search_screen = {
        "app": app_bundle,
        "on_back": "vpd_home_l1",
        "root": {
            "t": "RelativeContainer", "id": "SearchPoiPage", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "__Common__", "id": "back_button", "b": [20, 158, 160, 293], "children": [
                    {"t": "Image", "click": True, "go": "vpd_home_l1", "b": [20, 158, 155, 293]},
                ]},
                {"t": "Search", "id": "search_input", "b": [180, 158, 1240, 293], "children": [
                    {"t": "SearchField", "id": "__SearchField__search_input", "text": "",
                     "click": True, "bind": "q", "text_bound": "q",
                     "attrs": {"hint": "输入目的地或车位号"}, "b": [190, 168, 1220, 283]},
                ]},
                {"t": "Column", "id": "search_list", "b": [0, 340, 1320, 2400], "children": [
                    {"t": "List", "b": [0, 340, 1320, 2400], "children": [
                        {"t": "__Common__", "id": f"searchPoiSpot_{poi_id}", "b": [40, 380, 1280, 560], "children": [
                            {"t": "Row", "b": [40, 380, 1280, 560], "children": [
                                {"t": "Column", "b": [60, 390, 960, 550], "children": [
                                    {"t": "Text", "text": spot_title, "click": True, "go": "spot_panel",
                                     "b": [60, 400, 620, 465]},
                                    {"t": "Text", "text": "B1层", "b": [60, 475, 220, 535]},
                                ]},
                                {"t": "Column", "click": True, "go": "route_result_spot",
                                 "b": [1000, 410, 1240, 520], "children": [
                                     {"t": "Text", "text": "路线", "click": True, "go": "route_result_spot",
                                      "b": [1040, 430, 1200, 500]},
                                 ]},
                            ]},
                        ]},
                        {"t": "__Common__", "id": f"searchPoiSpot_{poi_id}_l1", "b": [40, 600, 1280, 780], "children": [
                            {"t": "Row", "b": [40, 600, 1280, 780], "children": [
                                {"t": "Column", "b": [60, 610, 960, 770], "children": [
                                    {"t": "Text", "text": "L1层-A101 车位", "b": [60, 620, 620, 685]},
                                    {"t": "Text", "text": "L1层", "b": [60, 695, 220, 755]},
                                ]},
                                {"t": "Column", "click": True, "go": "route_result_spot",
                                 "b": [1000, 630, 1240, 740], "children": [
                                     {"t": "Text", "text": "路线", "click": True, "go": "route_result_spot",
                                      "b": [1040, 650, 1200, 720]},
                                 ]},
                            ]},
                        ]},
                    ]},
                ]},
            ],
        },
    }

    spot_panel = {
        "app": app_bundle,
        "on_back": "spot_search",
        "root": {
            "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Column", "b": [40, 1400, 1280, 2200], "children": [
                    {"t": "Text", "text": spot_title, "b": [80, 1450, 640, 1520]},
                    {"t": "Text", "text": "添加标签", "b": [80, 1560, 340, 1630]},
                    {"t": "Text", "text": "收藏", "b": [400, 1560, 580, 1630]},
                    {"t": "Button", "text": "去这里", "b": [80, 1720, 600, 1840]},
                ]},
            ],
        },
    }

    route_result_along = {
        "app": app_bundle,
        "on_back": "vpd_home_l1",
        "root": {
            "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Text", "text": "泊入沿途最近空车位", "b": [80, 1480, 720, 1560]},
                {"t": "Button", "text": "开始", "attrs": {"opacity": "1.000000"}, "b": [740, 1760, 1220, 1890]},
            ],
        },
    }

    route_result_spot = {
        "app": app_bundle,
        "on_back": "spot_search",
        "root": {
            "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Text", "text": spot_title, "b": [80, 1460, 680, 1540]},
                {"t": "Text", "text": "泊入车位", "b": [80, 1560, 420, 1630]},
                {"t": "Button", "text": "开始", "attrs": {"opacity": "1.000000"}, "b": [740, 1760, 1220, 1890]},
            ],
        },
    }

    world = {
        "bundle": app_bundle,
        "app_version": "2.0.4.106",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar", "fold_status": "unknown"},
        "initial": {"installed": True, "foreground": "com.ohos.sceneboard", "locked": False, "screen_on": True},
        "launch_screen": "car_tab_other",
        "screens": {
            "car_tab_other": _car_tab("问界M9"),
            "car_tab_target": _car_tab("问界F2A"),
            "vehicle_list": {
                "app": app_bundle,
                "on_back": "car_tab_target",
                "root": {
                    "t": "Column", "b": [0, 0, 1320, 2848],
                    "children": [
                        {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
                        {"t": "Row", "click": True, "go": "car_tab_other", "b": [40, 300, 1200, 400], "children": [
                            {"t": "Text", "text": "问界M9", "b": [60, 305, 400, 340]},
                            {"t": "Text", "text": "车架号 999111(后6位)", "b": [60, 345, 700, 390]},
                        ]},
                        {"t": "Row", "click": True, "go": "car_tab_target", "b": [40, 420, 1200, 520], "children": [
                            {"t": "Text", "text": "问界F2A", "b": [60, 425, 400, 460]},
                            {"t": "Text", "text": f"车架号 {vin_tail}(后6位)", "b": [60, 465, 700, 510]},
                        ]},
                    ],
                },
            },
            "vpd_home_l1": _vpd_home("L1", scrolled=False),
            "vpd_home_b1": _vpd_home("B1", scrolled=False),
            "vpd_home_scrolled": _vpd_home("L1", scrolled=True),
            "fav_spot_panel": fav_spot_panel,
            "spot_search": search_screen,
            "spot_panel": spot_panel,
            "route_result_along": route_result_along,
            "route_result_spot": route_result_spot,
        },
    }
    path = tmp_path / "wave1_world.json"
    write_json(path, world)
    return path


def _temp_prod_workspace(tmp_path: Path, *, confirm_wave1_oracles: bool | None = None) -> Workspace:
    dst = tmp_path / "data"
    shutil.copytree(PROD_DATA, dst)
    if confirm_wave1_oracles is not None:
        kn_path = dst / "knowledge" / "items.json"
        kn_doc = read_json(kn_path)
        for item in kn_doc["items"]:
            if item.get("id") in NEW_WAVE1_ORACLES:
                if confirm_wave1_oracles:
                    if item.get("status") != "confirmed":
                        item["status"] = "confirmed"
                        item["confirmed_by"] = "pytest-synthetic"
                        item["confirmed_at"] = "2026-12-10T09:20:00Z"
                        item["confirm_basis"] = "synthetic test confirmation"
                else:
                    item["status"] = "unconfirmed"
                    for key in ("confirmed_by", "confirmed_at", "confirm_basis"):
                        item.pop(key, None)
        write_json(kn_path, kn_doc)
    ws = Workspace(str(dst), load_local_config=False)
    ws.runs_dir = tmp_path / "runs"
    ws.runs_dir.mkdir(parents=True, exist_ok=True)
    return ws


def test_wave1_b1_suite_roles_baseline_bijection_and_zero_lint_issues():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    kn = KnowledgeStore(ws.root)
    app = ws.app("qiankun_hm")
    pol = ws.policy()

    suite = ws.load_suite("biz_wave1_b1_candidates")
    assert set(suite["cases"]) == set(WAVE1_B1_MAP.keys())
    assert len(suite["cases"]) == 10

    roles_cfg = read_json(PROD_DATA / "case_roles.json")["cases"]
    oct_ids = {r["id"] for r in read_json(OCT_BASELINE_PATH)["rows"]}
    for cid, oct_id in WAVE1_B1_MAP.items():
        assert oct_id in oct_ids
        assert oct_id in (roles_cfg[cid].get("baseline_refs") or [])
        case = ws.load_case(cid)
        assert C.lint(case, app, kn, pol) == [], f"{cid} has lint issues"
        caps = case.get("requires_capabilities") or []
        assert any(c.get("capability") == "vpd_ready" and c.get("vin_tail") == "${var:vin_tail}" for c in caps)
        assert case["test_data"]["vin_tail"] == {"runtime": True}
        assert "vehicle_motion" not in (case.get("authorizations") or [])
        if cid != "TC-QK-242":
            assert case.get("status") in ("candidate", "replay_verified", "regression"), (
                f"{cid} unexpected status: {case.get('status')}"
            )

    # All 8 Wave 1 oracles were signed off by maintainer on 2026-12-24
    for kid in NEW_WAVE1_ORACLES:
        item = kn.get(kid)
        assert item is not None, f"missing oracle {kid}"
        assert item["status"] == "confirmed", f"{kid} must remain confirmed after sign-off"
        assert item.get("confirmed_by"), f"{kid} missing confirmed_by"
        assert item.get("confirm_basis"), f"{kid} missing confirm_basis"

    rd = readiness(ws)
    assert rd["summary"]["analysis_errors"] == 0
    assert rd["summary"]["inspection_errors"] == 0


def test_wave1_runtime_data_fail_closed_on_missing_or_xpath_injection(tmp_path):
    ws = _temp_prod_workspace(tmp_path)
    world = _make_wave1_world(tmp_path)

    # Missing required vin_tail fails closed before device creation
    with pytest.raises(ValueError, match="vin_tail"):
        runner.run_case(
            ws, "TC-QK-251", device_spec=f"replay:{world}",
            authorize=["vehicle_selection"],
            runtime_values={},
            propose=False,
        )

    # XPath injection payload in target_params runtime fixture (TC-QK-242) is rejected fail-closed
    with pytest.raises(ValueError, match="spot_title"):
        runner.run_case(
            ws, "TC-QK-242", device_spec=f"replay:{world}",
            authorize=["vehicle_selection"],
            runtime_values={
                "vin_tail": "002685",
                "parking_area": "测试园区",
                "spot_query": "A207",
                "spot_title": 'B1"] | //*',
                "poi_id": "4000191310",
            },
            propose=False,
        )


def test_tc_qk_250_passes_deterministically_with_confirmed_oracles_and_wave0_reports(tmp_path):
    ws = _temp_prod_workspace(tmp_path)
    world = _make_wave1_world(tmp_path)
    run = runner.run_case(
        ws, "TC-QK-250", device_spec=f"replay:{world}",
        authorize=["vehicle_selection"],
        runtime_values={"vin_tail": "002685"},
        propose=False,
    )
    assert run["verdict"]["verdict"] == "passed"
    assert run["verdict"]["product_failed"] is False
    assert run["keep_awake"]["status"] == "applied"
    assert run["keep_awake"]["exceeds_10min"] is True
    rdir = Path(run["dir"])
    assert (rdir / "report.md").is_file()
    assert (rdir / "report.html").is_file()


@pytest.mark.parametrize(
    "case_id,data",
    [
        ("TC-QK-251", {"vin_tail": "002685"}),
        ("TC-QK-252", {"vin_tail": "002685"}),
        ("TC-QK-253", {"vin_tail": "002685"}),
        ("TC-QK-254", {"vin_tail": "002685"}),
        ("TC-QK-255", {"vin_tail": "002685"}),
        ("TC-QK-256", {"vin_tail": "002685"}),
        ("TC-QK-257", {"vin_tail": "002685"}),
        ("TC-QK-258", {"vin_tail": "002685"}),
    ],
)
def test_wave1_new_cases_honestly_pending_before_signoff_and_pass_after_confirmation(tmp_path, case_id, data):
    world = _make_wave1_world(tmp_path)

    # 1) Unconfirmed production oracles -> steps execute cleanly, every assertion observed_holds=True, verdict stays pending
    ws_unconf = _temp_prod_workspace(tmp_path / "unconf", confirm_wave1_oracles=False)
    run_u = runner.run_case(
        ws_unconf, case_id, device_spec=f"replay:{world}",
        authorize=["vehicle_selection"],
        runtime_values=data,
        propose=False,
    )
    assert run_u["verdict"]["verdict"] == "pending", f"{case_id} unexpected verdict: {run_u['verdict']}"
    assert all(a["observed_holds"] is True for a in run_u["assertions"]), (
        f"{case_id} assertion holds failed: {json.dumps(run_u['assertions'], ensure_ascii=False)}"
    )

    # 2) Unmodified production PROD_DATA has confirmed K-QK-W1-* oracles -> flips deterministically to passed
    ws_conf = _temp_prod_workspace(tmp_path / "conf")
    run_c = runner.run_case(
        ws_conf, case_id, device_spec=f"replay:{world}",
        authorize=["vehicle_selection"],
        runtime_values=data,
        propose=False,
    )
    assert run_c["verdict"]["verdict"] == "passed", f"{case_id} failed after confirm: {run_c['verdict']}"
    assert run_c["verdict"]["product_failed"] is False


def _bind_param(target: dict, key: str, val: str) -> dict:
    bound = json.loads(json.dumps(target, ensure_ascii=False))
    for s in bound.get("strategies", []):
        if isinstance(s.get("value"), str):
            s["value"] = s["value"].replace(f"${{param:{key}}}", val)
    return bound


def test_wave1_parked_location_card_unique_on_nested_column_row():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    # Real Qiankun 2.0.5.200 obs-0027 structure: outer Column wraps inner Row containing Text "停泊位置".
    tree = UiTree(expand({
        "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1828, 2584],
        "children": [
            {
                "t": "Column", "b": [44, 1322, 1784, 1996],
                "children": [
                    {
                        "t": "Row", "b": [44, 1322, 1784, 1374],
                        "children": [
                            {"t": "Text", "text": "停泊位置", "b": [44, 1322, 220, 1374]},
                            {"t": "Text", "text": "L1层 车位", "b": [242, 1322, 437, 1374]},
                        ],
                    },
                    {"t": "Text", "text": "俯视", "b": [1600, 1450, 1720, 1510]},
                ],
            }
        ],
    }))
    loc = resolve(
        "qk_home_parked_location_card",
        app.targets["qk_home_parked_location_card"],
        tree,
        None,
        app.dir,
    )
    assert loc["status"] == "found", loc
    assert loc["bounds"] == [44, 1322, 1784, 1374], loc


def test_wave1_floor_selected_btn_background_color_fallback_and_fail_closed():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    target = _bind_param(app.targets["qk_home_floor_selected_btn"], "target_floor", "B1")

    def _floor_tree(l1_bg: str, b1_bg: str) -> UiTree:
        return UiTree(expand({
            "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1828, 2584],
            "children": [
                {
                    "t": "Column", "b": [55, 1029, 154, 1238],
                    "children": [
                        {
                            "t": "Row", "click": True, "sel": False,
                            "attrs": {"backgroundColor": l1_bg},
                            "b": [55, 1029, 154, 1128],
                            "children": [{"t": "Text", "text": "L1", "sel": False, "b": [70, 1050, 140, 1105]}],
                        },
                        {
                            "t": "Row", "click": True, "sel": False,
                            "attrs": {"backgroundColor": b1_bg},
                            "b": [55, 1139, 154, 1238],
                            "children": [{"t": "Text", "text": "B1", "sel": False, "b": [70, 1160, 140, 1215]}],
                        },
                    ],
                }
            ],
        }))

    # obs-0024 (before tap): L1 highlighted, B1 white -> B1 NOT selected.
    before_loc = resolve("qk_home_floor_selected_btn", target, _floor_tree("#FFE3EAF7", "#CCFFFFFF"), None, app.dir)
    assert before_loc["status"] == "not_found", before_loc

    # obs-0026 (after tap): B1 highlighted, L1 white -> B1 found uniquely via backgroundColor contrast.
    after_loc = resolve("qk_home_floor_selected_btn", target, _floor_tree("#CCFFFFFF", "#FFE3EAF7"), None, app.dir)
    assert after_loc["status"] == "found", after_loc
    assert after_loc["bounds"] == [55, 1139, 154, 1238], after_loc

    # Fail-closed controls: identical colors on both buttons must NOT match.
    for same_bg in ("#FFE3EAF7", "#CCFFFFFF"):
        same_loc = resolve("qk_home_floor_selected_btn", target, _floor_tree(same_bg, same_bg), None, app.dir)
        assert same_loc["status"] == "not_found", (same_bg, same_loc)


def test_tc_qk_250_accepts_overview_btn_both_toggle_states_and_fails_when_absent(tmp_path):
    ws = _temp_prod_workspace(tmp_path)

    for label, expect_verdict in (("全览", "passed"), ("回自车", "passed"), (None, "failed")):
        case_tmp = tmp_path / (label or "absent")
        world_path = _make_wave1_world(case_tmp)
        world = read_json(world_path)
        for screen_key in ("vpd_home_l1", "vpd_home_b1", "vpd_home_scrolled"):
            children = world["screens"][screen_key]["root"]["children"]
            # Replace the bare "回自车" Button with real 2.0.5.200 right_icon_btn/overview_btn structure
            new_children = [c for c in children if c.get("text") != "回自车"]
            if label is not None:
                new_children.append({
                    "t": "Column", "id": "right_icon_btn", "b": [1080, 760, 1280, 960],
                    "children": [{
                        "t": "Column", "id": "overview_btn", "click": True, "b": [1080, 820, 1280, 920],
                        "children": [{"t": "Text", "text": label, "b": [1100, 850, 1260, 900]}],
                    }],
                })
            world["screens"][screen_key]["root"]["children"] = new_children
        write_json(world_path, world)

        run = runner.run_case(
            ws, "TC-QK-250", device_spec=f"replay:{world_path}",
            authorize=["vehicle_selection"],
            runtime_values={"vin_tail": "002685"},
            propose=False,
        )
        assert run["verdict"]["verdict"] == expect_verdict, (label, run["verdict"])
        a5 = next(a for a in run["assertions"] if a["id"] == "A5")
        if expect_verdict == "passed":
            assert run["verdict"]["product_failed"] is False
            assert a5["result"] == "pass"
        else:
            assert a5["result"] == "fail"


def test_tc230_waypoint_discovery_matches_real_205200_obs0043_and_obs0047():
    import re
    from vpdtest.knowledge import KnowledgeStore
    from vpdtest.verdict import case_verdict

    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    knowledge = KnowledgeStore(PROD_DATA).snapshot()
    assert knowledge.oracle_status(["K-QK-FAV-001"], facts={"app": "qiankun_hm"})["status"] == "confirmed"

    case = ws.load_case("TC-QK-230")
    assert case["version"] == 10
    assert case["test_data"]["spot_index"] == {"runtime": True, "default": "1"}
    assert case["test_data"]["waypoint_index"] == {"runtime": True, "default": "1"}
    steps = {s["id"]: s for s in case["steps"]}
    assert steps["S_OPEN_SPOT_PANEL"]["expect_text"] == "编辑"
    assert steps["S_OPEN_SPOT_PANEL"]["oracle_refs"] == ["K-QK-FAV-001"]
    assert steps["S_OPEN_SPOT_PANEL"]["target"] == "qk_home_fav_spot_panel_btn_by_index"
    assert steps["R_WP_NAME"]["target"] == "qk_home_fav_waypoint_name_by_index"
    assert steps["S_OPEN_WP_PANEL"]["expect_text"] == "编辑"
    assert steps["S_OPEN_WP_PANEL"]["oracle_refs"] == ["K-QK-FAV-001"]
    assert steps["S_OPEN_WP_PANEL"]["target"] == "qk_home_fav_waypoint_panel_btn_by_index"
    assert any(x.get("id") == "K-QK-FAV-001" for x in case.get("knowledge_used", []))

    for other_id, panel_step in (
        ("TC-QK-230-SPOT-NAME", "S_OPEN_PANEL"),
        ("TC-QK-255", "S_OPEN_PANEL"),
        ("TC-QK-257", "S_OPEN_PANEL"),
        ("TC-QK-258", "S_OPEN_PANEL"),
    ):
        other = ws.load_case(other_id)
        osteps = {s["id"]: s for s in other["steps"]}
        assert osteps[panel_step]["expect_text"] == "编辑", other_id
        assert osteps[panel_step]["oracle_refs"] == ["K-QK-FAV-001"], other_id
        assert any(x.get("id") == "K-QK-FAV-001" for x in other.get("knowledge_used", [])), other_id

    # Real 2.0.5.200 obs-0043 home favorites grid structure
    obs0043 = UiTree(expand({
        "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1828, 2584],
        "children": [
            {"t": "GridItem", "b": [55, 1867, 914, 1965], "children": [
                {"t": "Row", "click": True, "b": [77, 1890, 848, 1942], "children": [
                    {"t": "Text", "text": "4号车位", "b": [121, 1890, 260, 1942]},
                    {"t": "Row", "b": [271, 1892, 347, 1941], "children": [
                        {"t": "Text", "text": "默认", "b": [276, 1897, 342, 1936]},
                    ]},
                ]},
                {"t": "Column", "click": True, "b": [848, 1883, 914, 1949], "children": [
                    {"t": "Text", "text": ":", "b": [875, 1887, 888, 1945]},
                ]},
            ]},
            {"t": "GridItem", "b": [914, 1867, 1773, 1985], "children": [
                {"t": "Row", "click": True, "b": [939, 1883, 1771, 1979], "children": [
                    {"t": "Text", "text": "默认上车点", "b": [983, 1883, 1176, 1935]},
                    {"t": "Text", "text": "点击道路去设置", "b": [983, 1935, 1771, 1979]},
                ]},
            ]},
            {"t": "GridItem", "b": [55, 1995, 914, 2093], "children": [
                {"t": "Row", "click": True, "b": [77, 2018, 848, 2070], "children": [
                    {"t": "Flex", "b": [121, 2018, 849, 2070], "children": [
                        {"t": "Text", "text": "1号停车点", "b": [121, 2018, 298, 2070]},
                    ]},
                    {"t": "Row", "b": [309, 2020, 385, 2069], "children": [
                        {"t": "Text", "text": "默认", "b": [314, 2025, 380, 2064]},
                    ]},
                ]},
                {"t": "Column", "click": True, "b": [848, 2011, 914, 2077], "children": [
                    {"t": "Text", "text": ":", "b": [875, 2015, 888, 2073]},
                ]},
            ]},
            {"t": "GridItem", "b": [914, 1995, 1773, 2093], "children": [
                {"t": "Row", "click": True, "b": [939, 2018, 1707, 2070], "children": [
                    {"t": "Text", "text": "2号停车点", "b": [983, 2018, 1160, 2070]},
                ]},
                {"t": "Column", "click": True, "b": [1707, 2011, 1773, 2077], "children": [
                    {"t": "Text", "text": ":", "b": [1734, 2015, 1747, 2073]},
                ]},
            ]},
        ],
    }))
    wp_name_loc = resolve("qk_home_fav_first_waypoint_name", app.targets["qk_home_fav_first_waypoint_name"], obs0043, None, app.dir)
    assert wp_name_loc["status"] == "found", wp_name_loc
    wp_name_node = next(a for a in wp_name_loc["attempts"] if a["status"] == "found")["node"]
    assert wp_name_node["text"] == "1号停车点", wp_name_loc
    wp_btn_loc = resolve("qk_home_fav_first_waypoint_panel_btn", app.targets["qk_home_fav_first_waypoint_panel_btn"], obs0043, None, app.dir)
    assert wp_btn_loc["status"] == "found", wp_btn_loc
    assert wp_btn_loc["bounds"] == [848, 2011, 914, 2077], wp_btn_loc

    # Indexed waypoint targets select GridItem 3 for waypoint_index=1 and GridItem 4 for waypoint_index=2
    from vpdtest.params import with_params
    for idx_val, exp_name, exp_bounds in (
        ("1", "1号停车点", [848, 2011, 914, 2077]),
        ("2", "2号停车点", [1707, 2011, 1773, 2077]),
    ):
        t_name = with_params(app.targets["qk_home_fav_waypoint_name_by_index"], None, {"waypoint_index": idx_val})
        loc_n = resolve("qk_home_fav_waypoint_name_by_index", t_name, obs0043, None, app.dir)
        assert loc_n["status"] == "found", (idx_val, loc_n)
        node_n = next(a for a in loc_n["attempts"] if a["status"] == "found")["node"]
        assert node_n["text"] == exp_name, (idx_val, node_n)

        t_btn = with_params(app.targets["qk_home_fav_waypoint_panel_btn_by_index"], None, {"waypoint_index": idx_val})
        loc_b = resolve("qk_home_fav_waypoint_panel_btn_by_index", t_btn, obs0043, None, app.dir)
        assert loc_b["status"] == "found", (idx_val, loc_b)
        assert loc_b["bounds"] == exp_bounds, (idx_val, loc_b)

    # Buggy 2.0.5.200 obs-0047 panel (degraded unfavorited POI, no "编辑") must NOT match qk_waypoint_panel_floor
    obs0047_buggy = UiTree(expand({
        "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1828, 2584],
        "children": [
            {"t": "Row", "click": True, "b": [55, 1372, 154, 1471], "children": [
                {"t": "Text", "text": "L1", "b": [70, 1400, 140, 1445]},
            ]},
            {"t": "Row", "click": True, "b": [55, 1482, 154, 1581], "children": [
                {"t": "Text", "text": "B1", "b": [70, 1510, 140, 1555]},
            ]},
            {"t": "Column", "b": [44, 1752, 1784, 1934], "children": [
                {"t": "Text", "text": "L1层-电梯附近", "b": [93, 1811, 386, 1869]},
            ]},
            {"t": "Text", "text": "添加标签", "b": [44, 1978, 199, 2023]},
            {"t": "Text", "text": "电梯口", "b": [117, 2083, 233, 2128]},
            {"t": "Text", "text": "楼梯口", "b": [346, 2083, 462, 2128]},
            {"t": "Text", "text": "收藏", "b": [44, 2273, 110, 2312]},
            {"t": "Text", "text": "发送到车", "b": [143, 2274, 275, 2313]},
            {"t": "Button", "click": True, "b": [308, 2207, 1784, 2317], "children": [
                {"t": "Text", "text": "查看路线", "b": [958, 2233, 1134, 2291]},
            ]},
        ],
    }))
    buggy_floor_loc = resolve("qk_waypoint_panel_floor", app.targets["qk_waypoint_panel_floor"], obs0047_buggy, None, app.dir)
    assert buggy_floor_loc["status"] == "not_found", buggy_floor_loc

    # Healthy favorite waypoint panel WITH "编辑" MUST match qk_waypoint_panel_floor
    healthy_panel = UiTree(expand({
        "t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1828, 2584],
        "children": [
            {"t": "Row", "b": [44, 1752, 1784, 1934], "children": [
                {"t": "Column", "b": [44, 1752, 1400, 1934], "children": [
                    {"t": "Row", "b": [44, 1760, 800, 1820], "children": [
                        {"t": "Text", "text": "L1层", "b": [44, 1760, 160, 1820]},
                    ]},
                ]},
                {"t": "Column", "click": True, "b": [1500, 1760, 1784, 1850], "children": [
                    {"t": "Text", "text": "编辑", "b": [1560, 1775, 1660, 1835]},
                ]},
            ]},
        ],
    }))
    floor_loc = resolve("qk_waypoint_panel_floor", app.targets["qk_waypoint_panel_floor"], healthy_panel, None, app.dir)
    assert floor_loc["status"] == "found", floor_loc
    floor_node = next(a for a in floor_loc["attempts"] if a["status"] == "found")["node"]
    assert floor_node["text"] == "L1层", floor_loc
    m = re.search(steps["R_WP_FLOOR"]["pattern"], floor_node["text"])
    assert m and m.group(1) == "L1"

    # Hitting the buggy panel fails postcondition expect_text="编辑" and with confirmed K-QK-FAV-001 produces failed/product
    verdict = case_verdict(
        steps=[{
            "step_id": "S_OPEN_WP_PANEL",
            "action": "tap",
            "outcome": "fail_candidate",
            "attribution": "product",
            "final_status": "postcondition_not_met",
            "reason": "未出现预期文本「编辑」",
            "oracle_refs": ["K-QK-FAV-001"],
            "critical": True,
        }],
        assertions=[],
        cleanup=[{"step_id": "C1", "outcome": "passed"}],
        preflight={"ok": True},
        env_check={"ok": True},
        knowledge=knowledge.bind({"app": "qiankun_hm"}),
    )
    assert verdict["verdict"] == "failed", verdict
    assert verdict["product_verdict"] == "failed", verdict
    assert verdict["product_failed"] is True, verdict
    assert verdict["attribution"] == "product", verdict


def test_monitor_until_not_text_waits_past_loading_overlay(monkeypatch):
    from types import SimpleNamespace
    from vpdtest.execute import Executor

    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    polls = [
        ["4号车位", "开始", "路线规划中，请稍后…", "系统功能启动中4%", "正在加载..."],
        ["4号车位", "开始", "距离 120m"],
    ]
    idx = {"i": 0}
    now = {"t": 0.0}

    def fake_clock():
        return now["t"]

    def fake_sleep(secs):
        now["t"] += secs

    def fake_observe(label, screenshot=True):
        texts = polls[min(idx["i"], len(polls) - 1)]
        idx["i"] += 1
        obs = {
            "obs_id": f"obs-{idx['i']:04d}",
            "texts": texts,
            "process_alive": True,
            "page": {"state": "unknown", "interrupts": []},
        }
        return obs, None

    monkeypatch.setattr(app.states, "environment_blocks", lambda *a, **k: [])
    ctx = SimpleNamespace(
        app=app,
        policy=SimpleNamespace(max_monitor_s=60),
        clock=fake_clock,
        sleep=fake_sleep,
        last_obs={"process_alive": True},
        observe=fake_observe,
        motion=SimpleNamespace(armed=False, elapsed=lambda: 0.0, breached_since=lambda mark: False),
        store=SimpleNamespace(event=lambda *a, **k: None),
    )
    exe = Executor(ctx)
    step = {
        "id": "S5",
        "action": "monitor",
        "duration_s": 15,
        "interval_s": 3,
        "until_text": "开始|泊车代驾辅助暂不可用",
        "until_not_text": "路线规划中|系统功能启动中|正在加载",
    }
    att = {}
    res = exe._monitor(step, att)
    assert res["status"] == "ok", res
    assert idx["i"] == 2, f"expected monitor to wait past loading overlay on poll 1: {res}"
    assert res["monitor"]["timeline"][0]["obs"] == "obs-0001"
    assert res["monitor"]["timeline"][1]["obs"] == "obs-0002"
    assert res["obs_after"] == "obs-0002"

