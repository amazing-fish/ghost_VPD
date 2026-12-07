"""Case integration and same-row counterexamples, using synthetic UI only."""
from copy import deepcopy
from pathlib import Path

import pytest
from conftest import unconfirm

from vpdtest import cases
from vpdtest.cases import lint, require_review, review_status
from vpdtest.execute import _measure
from vpdtest.knowledge import KnowledgeStore
from vpdtest.locate import resolve
from vpdtest.params import Params
from vpdtest.tree import UiTree
from vpdtest.util import read_json
from vpdtest.verdict import evaluate_assertion

AREA = "由度金闽园地下停车场"
OTHER = "华为练秋湖研发中心"
REPO = Path(__file__).resolve().parents[2]
ACCEPTED = {240, 241, 243, 244, 245, 246, 247, 248, 249}


def _node(typ, text="", children=None, y=0):
    return {"attributes": {"type": typ, "text": text, "bounds": f"[0,{y}][1000,{y+160}]"},
            "children": children or []}


def _tree(rows):
    return UiTree({"attributes": {"type": "Column", "bounds": "[0,0][1100,1600]"}, "children": rows})


def _row(name, fields, y, typ="ListItem"):
    return _node(typ, children=[_node("Text", name, y=y),
                               *[_node("Text", s, y=y+20+i*20) for i, s in enumerate(fields)]], y=y)


def _read(ws, case_id, step_id, tree):
    case = ws.load_case(case_id)
    app = ws.app(case["app"])
    step = next(s for s in case["steps"] if s["id"] == step_id)
    _, raw_target = app.target(step["target"])
    target = Params(case["test_data"], {}, "synthetic").subst(raw_target)
    loc = resolve("synthetic-case-read", target, tree, None, app.dir)
    if loc["status"] != "found":
        return loc["status"], None
    return loc["status"], _measure(tree, loc, step)


@pytest.mark.parametrize("number", range(240, 250))
def test_assets_preserve_the_users_per_case_review_decisions(ws, number):
    case = ws.load_case(f"TC-QK-{number}")
    kn = KnowledgeStore(ws.root)
    issues = lint(case, ws.app(case["app"]), kn, ws.policy(), runs_dir=None)
    if number == 242:
        # Preserve the original scope declaration and pending human decision;
        # its free text now has a precise metadata diagnostic, never an automatic migration.
        assert case["knowledge_used"][0]["applicability"] == (
            "qiankun_hm 1.0.26.100 / K89由度园区A207专用子范围")
        assert len(issues) == 1 and issues[0]["field"] == "knowledge_used[0].applicability"
        assert "rationale" in issues[0]["problem"]
    else:
        assert issues == []
    review = review_status(ws, case, kn)
    first = read_json(REPO / "docs/reviews/K89_20261026.json")
    followup = read_json(REPO / "docs/reviews/K89_20261026_FOLLOWUP.json")
    decision = next(d for d in first["decisions"] if d["case"] == case["id"])
    assert review["required"]
    if number in ACCEPTED:
        if number in {244, 248}:
            assert followup["decisions"][str(number)].startswith("accept ")
            reviewed = followup["reviewed_bindings"][str(number)]
        else:
            assert decision["decision"] == "accept"
            reviewed = decision["reviewed_binding"]
        archive = read_json(REPO / "docs/evidence/K89_TAG_ENGINE_20261026.json")
        prior = next(r for r in archive["unchanged_cases"] if r["case"] == case["id"])
        record = case["asset_review"]
        assert record["schema"] == 1 and record["reviewer"] == first["reviewer"]
        assert record["basis"] == prior["basis"]
        assert record["binding"] == {"case_id": case["id"], "gated_authorizations": ["vehicle_selection"]}
        assert review["valid"] is True and review["state"] == "approved"
        assert review["record"] == record
    else:
        assert decision["decision"] == "change"
        assert followup["decisions"][str(number)].startswith("clarify:")
        assert case.get("asset_review") is None
        assert review["state"] == "pending" and review["valid"] is False
    assert case["onebox_case_ref"]["full_row_coverage"] is False
    assert all(kn.get(ref)["status"] == "confirmed"
               for a in case["assertions"] for ref in a["oracle_refs"])


@pytest.mark.parametrize("number", sorted(ACCEPTED))
def test_historical_acceptance_stays_valid_across_state_tuning_but_blocks_escalation(ws, number):
    case = ws.load_case(f"TC-QK-{number}")
    before = ws.case_path(case["id"]).read_bytes()
    app = ws.app(case["app"])
    app.states.states["qk_vpd_home"]["forbid_text"].append("Synthetic changed home requirement")
    ok_res = review_status(ws, case, app=app)
    assert ok_res["valid"] is True and ok_res["state"] == "approved"
    escalated = deepcopy(case)
    escalated["authorizations"] = ["vpd_entry", "vehicle_selection", "vehicle_motion"]
    esc_res = review_status(ws, escalated, app=app)
    assert esc_res["required"] and esc_res["valid"] is False and esc_res["state"] == "stale"
    with pytest.raises(PermissionError, match="审核失效"):
        require_review(ws, escalated, app=app)
    assert ws.case_path(case["id"]).read_bytes() == before


@pytest.mark.parametrize("case_id,step_id,typ,good_fields,anchor_only", [
    ("TC-QK-241", "S_COUNT", "Row", ["泊车代驾", "共 695 个"], ["泊车代驾"]),
    ("TC-QK-246", "S_LIST_ROW", "ListItem", ["当前位置", "共 695 个", "可用 L1、B1/共 2 层"], ["当前位置"]),
    ("TC-QK-248", "S_CURRENT", "ListItem", ["当前位置", "共 695 个", "可用 L1、B1/共 2 层"], ["当前位置"]),
    ("TC-QK-249", "S_INFO_COUNT", "ListItem", ["当前位置", "共 695 个", "可用 L1、B1/共 2 层"], ["当前位置"]),
    ("TC-QK-249", "S_INFO_FLOORS", "ListItem", ["当前位置", "共 695 个", "可用 L1、B1/共 2 层"], ["当前位置"]),
])
def test_neighbor_fields_cannot_complete_current_parking_row(ws, case_id, step_id, typ, good_fields, anchor_only):
    good = _tree([_row(AREA, good_fields, 0, typ), _row(OTHER, ["63.7km"], 300, typ)])
    status, measurement = _read(ws, case_id, step_id, good)
    assert status == "found" and measurement["value"] is not None
    # Same visible whole-page words split across two rows cannot complete the anchored row.
    other_fields = [f for f in good_fields if f not in anchor_only]
    wrong_row = _tree([_row(AREA, anchor_only, 0, typ), _row(OTHER, other_fields, 300, typ)])
    status, measurement = _read(ws, case_id, step_id, wrong_row)
    if case_id == "TC-QK-241":
        assert status == "not_found" and measurement is None
    else:
        assert status == "found" and measurement["value"] is None


def test_same_parking_name_in_two_rows_is_not_silently_selected(ws):
    tree = _tree([_row(AREA, ["当前位置", "共 695 个", "可用 L1、B1/共 2 层"], y)
                  for y in (0, 300)])
    assert _read(ws, "TC-QK-249", "S_INFO_COUNT", tree) == ("ambiguous", None)


def test_display_evidence_keeps_unconfirmed_product_verdict(ws):
    unconfirm(ws, "K-QK-IDX-241")
    case = ws.load_case("TC-QK-241")
    status, measurement = _read(ws, case["id"], "S_COUNT", _tree([_row(AREA, ["泊车代驾", "共 695 个"], 0, "Row")]))
    assert status == "found"
    assertion = deepcopy(case["assertions"][0])
    evaluated = evaluate_assertion(assertion, {"S_COUNT": {"outcome": "passed", "measurement": measurement}},
                                   lambda _: (_ for _ in ()).throw(AssertionError("read measurement should be used")),
                                   KnowledgeStore(ws.root), ws.app(case["app"]))
    assert evaluated["observed_holds"] is True and evaluated["result"] == "pending"


def test_issue340_track15_204_support_area_and_cross_park_reads(ws):
    """Issue #340: verify 2.0.4.102 Support-Area/City structures for TC-QK-241/245/246/249 cross-park."""
    kn = KnowledgeStore(ws.root)
    app = ws.app("qiankun_hm")
    park = "金桥出口加工区"

    for cid in ("TC-QK-241", "TC-QK-245", "TC-QK-246", "TC-QK-249"):
        case = ws.load_case(cid)
        assert lint(case, app, kn, ws.policy(), runs_dir=None) == [], cid
        assert review_status(ws, case, kn)["state"] == "approved", cid

    # TC-QK-241: VPD home ListItem/Column/Row containing park name + nested Row/Text '共 748 个'
    home_tree = _tree([
        _node("ListItem", children=[
            _node("Column", children=[
                _node("Row", children=[
                    _node("Text", park, y=100),
                    _node("Row", children=[_node("Text", "共 748 个", y=120)], y=120),
                ], y=100),
            ], y=100),
        ], y=100),
    ])
    status, measurement = _read(ws, "TC-QK-241", "S_COUNT", home_tree)
    assert status == "found" and measurement["value"] == "748"

    # TC-QK-245: S_READY & S_CITY_READY accept 2.0.4.102 '当前位置'
    c245 = ws.load_case("TC-QK-245")
    for sid in ("S_READY", "S_CITY_READY"):
        st = next(s for s in c245["steps"] if s["id"] == sid)
        assert "当前位置" in st["expect_text"]

    # TC-QK-246 (GATE-246-SPLIT): S_LIST_ROW checks Support-Area full row; S16 submit + SearchParkingPage query/result
    c246 = ws.load_case("TC-QK-246")
    assert any(s["id"] == "S16" for s in c246["steps"])
    assert any(s["id"] == "R_PARK" and s["target"] == "qk_home_park_name" for s in c246["steps"])
    support_tree = _tree([
        {"attributes": {"type": "TextInput", "id": "", "hint": "请输入停车场名称", "text": park, "bounds": "[236,100][963,180]"}, "children": []},
        _row(park, ["当前位置", "共 748 个", "可用 L1、B1/共 2 层"], 220, "ListItem"),
    ])
    st_list, m_list = _read(ws, "TC-QK-246", "S_LIST_ROW", support_tree)
    assert st_list == "found" and m_list["value"] == park

    search_tree = _tree([
        {
            "attributes": {"type": "RelativeContainer", "id": "SearchParkingPage", "bounds": "[0,0][1008,2232]"},
            "children": [
                {"attributes": {"type": "SearchField", "id": "__SearchField__search_input", "hint": "请输入停车场名称", "text": park, "bounds": "[236,160][750,260]"}, "children": []},
                {"attributes": {"type": "Button", "id": "__SearchField__Button__search_input", "text": "搜索", "bounds": "[760,160][960,260]"}, "children": []},
                {
                    "attributes": {"type": "List", "bounds": "[0,300][1008,800]"},
                    "children": [
                        _row(f"{park}地下停车场", [], 320, "ListItem"),
                    ],
                },
            ],
        },
    ])
    st_q, m_q = _read(ws, "TC-QK-246", "S_PARK_QUERY", search_tree)
    assert st_q == "found" and m_q["value"] == park
    st_r, m_r = _read(ws, "TC-QK-246", "S_PARK_RESULT", search_tree)
    assert st_r == "found" and park in m_r["value"]

    # TC-QK-249: cross-park count + floor reads on 2.0.4.102 Support-Area row
    for sid, expected in (("S_INFO_COUNT", "748"), ("S_INFO_FLOORS", "可用 L1、B1/共 2 层")):
        st, m = _read(ws, "TC-QK-249", sid, support_tree)
        assert st == "found" and m["value"] == expected


def test_issue355_k89_preconditions_unpinned_and_regressions_preserved(ws):
    """Issue #355 §2: the 9 accepted K89 cases must not hardcode K89/000228 in preconditions or steps/cleanup."""
    kn = KnowledgeStore(ws.root)
    for number in sorted(ACCEPTED):
        case = ws.load_case(f"TC-QK-{number}")
        joined = "\n".join(case.get("preconditions") or [])
        assert "K89" not in joined and "000228" not in joined, case["id"]
        assert "--data vin_tail" in joined, case["id"]
        assert "000228" not in str(case.get("steps") or []), case["id"]
        assert "000228" not in str(case.get("cleanup") or []), case["id"]
    for cid in ("TC-QK-240", "TC-QK-241", "TC-QK-243", "TC-QK-244", "TC-QK-249"):
        case = ws.load_case(cid)
        assert case["status"] == "regression"
        assert review_status(ws, case, kn)["state"] == "approved"
        assert cases.replay_basis(case)["ok"] is True


def test_issue355_204_tc245_clickable_row_and_tc248_cross_park_distance(ws):
    """Issue #355: verify 2.0.4.100 clickable city Row (TC-QK-245 S11) and Jinqiao cross-park reads (TC-QK-248)."""
    kn = KnowledgeStore(ws.root).bind({"app": "qiankun_hm"})
    app = ws.app("qiankun_hm")
    observed = {"obs_id": "fixture", "fresh": True, "tree": {"status": "ok", "path": "synthetic.json"}}

    for cid in ("TC-QK-245", "TC-QK-248"):
        case = ws.load_case(cid)
        assert lint(case, app, kn, ws.policy(), runs_dir=None) == [], cid
        assert review_status(ws, case, kn)["state"] == "approved", cid

    # TC-QK-245 S11: 2.0.4.100 clickable Row parent -> strategy_index 0; 1.0.26 Column fallback -> strategy_index 1
    c245 = ws.load_case("TC-QK-245")
    s11_target = next(s["target"] for s in c245["steps"] if s["id"] == "S11")
    tree_204_city = UiTree({
        "attributes": {"type": "Column", "bounds": "[0,0][1008,2232]"},
        "children": [
            {
                "attributes": {"type": "Row", "clickable": "true", "bounds": "[46,1225][179,1272]"},
                "children": [
                    {"attributes": {"type": "Text", "text": "上海", "clickable": "false", "bounds": "[46,1225][133,1272]"}, "children": []},
                    {"attributes": {"type": "Image", "clickable": "false", "bounds": "[144,1231][179,1266]"}, "children": []},
                ],
            },
            {
                "attributes": {"type": "ListItem", "bounds": "[46,1800][962,1930]"},
                "children": [
                    {"attributes": {"type": "Text", "text": "上海交运汽车动力系统有限公司(金穗路)", "bounds": "[46,1819][839,1873]"}, "children": []},
                ],
            },
        ],
    })
    loc_204 = resolve("S11", s11_target, tree_204_city, None, app.dir)
    assert loc_204["status"] == "found"
    assert loc_204["strategy_index"] == 0
    hit_204 = next(a for a in loc_204["attempts"] if a["status"] == "found")
    assert hit_204["node"]["type"] == "Row" and hit_204["node"]["clickable"] is True

    tree_1026_city = UiTree({
        "attributes": {"type": "Column", "bounds": "[0,0][1280,2800]"},
        "children": [
            {"attributes": {"type": "Text", "text": "上海", "clickable": "false", "bounds": "[54,1775][156,1830]"}, "children": []},
        ],
    })
    loc_1026 = resolve("S11", s11_target, tree_1026_city, None, app.dir)
    assert loc_1026["status"] == "found"
    assert loc_1026["strategy_index"] == 1

    # TC-QK-248: 2.0.4.100 Jinqiao support-area list (3 ListItems per #340 §2 + #355 comment 7478659345)
    c248 = ws.load_case("TC-QK-248")
    a1 = next(a for a in c248["assertions"] if a["id"] == "A1")
    a_icon = next(a for a in c248["assertions"] if a["id"] == "A_CURRENT_ICON")
    a2 = next(a for a in c248["assertions"] if a["id"] == "A2")

    def _other_row(name, dist, count, floors, y):
        children = [{"attributes": {"type": "Text", "text": name, "bounds": f"[46,{y}][700,{y+50}]"}, "children": []}]
        if dist is not None:
            children.append({"attributes": {"type": "Text", "text": dist, "bounds": f"[850,{y+5}][962,{y+45}]"}, "children": []})
        children.extend([
            {"attributes": {"type": "Text", "text": count, "bounds": f"[58,{y+70}][279,{y+110}]"}, "children": []},
            {"attributes": {"type": "Text", "text": floors, "bounds": f"[303,{y+70}][618,{y+110}]"}, "children": []},
        ])
        return {"attributes": {"type": "ListItem", "bounds": f"[46,{y}][962,{y+130}]"}, "children": children}

    def _current_row(name, count, floors, y):
        return {
            "attributes": {"type": "ListItem", "bounds": f"[46,{y}][962,{y+130}]"},
            "children": [
                {
                    "attributes": {"type": "Row", "id": "area_name", "bounds": f"[46,{y}][962,{y+60}]"},
                    "children": [
                        {"attributes": {"type": "Text", "text": name, "bounds": f"[46,{y}][368,{y+54}]"}, "children": []},
                        {"attributes": {"type": "Image", "bounds": f"[770,{y+10}][810,{y+50}]"}, "children": []},
                        {"attributes": {"type": "Text", "text": "当前位置", "bounds": f"[819,{y+7}][957,{y+47}]"}, "children": []},
                    ],
                },
                {
                    "attributes": {"type": "Row", "id": "floors", "bounds": f"[58,{y+70}][618,{y+120}]"},
                    "children": [
                        {"attributes": {"type": "Text", "text": count, "bounds": f"[58,{y+70}][279,{y+114}]"}, "children": []},
                        {"attributes": {"type": "Text", "text": floors, "bounds": f"[303,{y+72}][618,{y+112}]"}, "children": []},
                    ],
                },
            ],
        }

    jinqiao_tree = UiTree({
        "attributes": {"type": "List", "bounds": "[0,0][1008,2232]"},
        "children": [
            _other_row("集安暂落", "<100m", "共 9 个", "可用 L1/共 1 层", 200),
            _current_row("金桥出口加工区", "共 748 个", "可用 L1、B1/共 2 层", 400),
            _other_row("上海交运汽车动力系统有限公司(金穗路)", "208m", "共 167 个", "可用 L1/共 1 层", 600),
        ],
    })

    st_curr, m_curr = _read(ws, "TC-QK-248", "S_CURRENT", jinqiao_tree)
    assert st_curr == "found" and m_curr["value"] == "金桥出口加工区 当前位置"
    res_a1 = evaluate_assertion(a1, {"S_CURRENT": {"outcome": "passed", "measurement": m_curr}},
                                lambda _: (observed, jinqiao_tree), kn, app)
    assert res_a1["result"] == "pass" and res_a1["observed_holds"] is True

    res_icon = evaluate_assertion(a_icon, {"S_CURRENT_ICON": {"outcome": "passed", "final_obs": "fixture"}},
                                  lambda _: (observed, jinqiao_tree), kn, app)
    assert res_icon["result"] == "pass" and res_icon["observed_holds"] is True

    st_dist, m_dist = _read(ws, "TC-QK-248", "S_DISTANCE", jinqiao_tree)
    assert st_dist == "found" and m_dist["value"] == "<100m"
    res_a2 = evaluate_assertion(a2, {"S_DISTANCE": {"outcome": "passed", "measurement": m_dist}},
                                lambda _: (observed, jinqiao_tree), kn, app)
    assert res_a2["result"] == "pass" and res_a2["observed_holds"] is True

    for valid_dist in ("208m", "63.7km"):
        t = UiTree({
            "attributes": {"type": "List", "bounds": "[0,0][1008,2232]"},
            "children": [
                _current_row("金桥出口加工区", "共 748 个", "可用 L1、B1/共 2 层", 200),
                _other_row("参考园区", valid_dist, "共 167 个", "可用 L1/共 1 层", 400),
            ],
        })
        st_d, m_d = _read(ws, "TC-QK-248", "S_DISTANCE", t)
        assert st_d == "found" and m_d["value"] == valid_dist
        ev = evaluate_assertion(a2, {"S_DISTANCE": {"outcome": "passed", "measurement": m_d}},
                                lambda _, tt=t: (observed, tt), kn, app)
        assert ev["result"] == "pass" and ev["observed_holds"] is True

    for bad_dist in ("0m", "0.0km", "<0m", None):
        t = UiTree({
            "attributes": {"type": "List", "bounds": "[0,0][1008,2232]"},
            "children": [
                _other_row("集安暂落", bad_dist, "共 9 个", "可用 L1/共 1 层", 200),
                _current_row("金桥出口加工区", "共 748 个", "可用 L1、B1/共 2 层", 400),
            ],
        })
        st_bad, m_bad = _read(ws, "TC-QK-248", "S_DISTANCE", t)
        assert st_bad == "found" and m_bad["value"] is None
        ev_bad = evaluate_assertion(a2, {"S_DISTANCE": {"outcome": "passed", "measurement": m_bad}},
                                    lambda _, tt=t: (observed, tt), kn, app)
        assert ev_bad["result"] == "fail" and ev_bad["observed_holds"] is False


def test_gate246_split_and_dec248_signoff_verification(ws):
    """Mode A GATE-246-SPLIT & DEC-248: verify updated knowledge history, TC-QK-246 split assertions, and anti-leak guards."""
    kn = KnowledgeStore(ws.root).bind({"app": "qiankun_hm"})
    app = ws.app("qiankun_hm")

    for kid, stmt_marker, hist_marker in (
        ("K-QK-IDX-246", "GATE-246-SPLIT", "GATE-246-SPLIT"),
        ("K-QK-IDX-248", "近距米/<100m", "DEC-248"),
    ):
        item = kn.get(kid)
        assert item["status"] == "confirmed", kid
        assert stmt_marker in item["statement"], kid
        assert any(
            h.get("event") == "human_ruling_applied" and hist_marker in (h.get("by", "") + h.get("why", ""))
            for h in item.get("history") or []
        ), kid

    c246 = ws.load_case("TC-QK-246")
    assert lint(c246, app, kn, ws.policy(), runs_dir=None) == []
    assert review_status(ws, c246, kn)["state"] == "approved"

    steps_by_id = {s["id"]: s for s in c246["steps"]}
    assert steps_by_id["S14"]["expect_text"] == "^搜索$"
    assert "S_SEARCH_READY" not in steps_by_id
    assert "SearchParkingPage" in steps_by_id["S16"]["target"]["strategies"][0]["value"]

    park = "金桥出口加工区"

    def _make_search_page_tree(field_text, result_texts):
        list_items = [
            {
                "attributes": {"type": "ListItem", "bounds": f"[46,{320 + i * 160}][962,{450 + i * 160}]"},
                "children": [
                    {"attributes": {"type": "Text", "text": txt, "bounds": f"[46,{340 + i * 160}][700,{400 + i * 160}]"}, "children": []},
                ],
            }
            for i, txt in enumerate(result_texts)
        ]
        return UiTree({
            "attributes": {"type": "Column", "bounds": "[0,0][1008,2232]"},
            "children": [
                # Stale Support-Area input outside SearchParkingPage must be ignored by SearchParkingPage container scoping.
                {"attributes": {"type": "TextInput", "id": "__SearchField__search_input", "hint": "请输入停车场名称", "text": "旧残留", "bounds": "[236,80][750,150]"}, "children": []},
                {
                    "attributes": {"type": "RelativeContainer", "id": "SearchParkingPage", "bounds": "[0,0][1008,2232]"},
                    "children": [
                        {"attributes": {"type": "SearchField", "id": "__SearchField__search_input", "hint": "请输入停车场名称", "text": field_text, "bounds": "[236,160][750,260]"}, "children": []},
                        {"attributes": {"type": "Button", "id": "__SearchField__Button__search_input", "text": "搜索", "bounds": "[760,160][960,260]"}, "children": []},
                        {"attributes": {"type": "List", "bounds": "[0,300][1008,1600]"}, "children": list_items},
                    ],
                },
            ],
        })

    a1 = next(a for a in c246["assertions"] if a["id"] == "A1")
    a2 = next(a for a in c246["assertions"] if a["id"] == "A2")
    observed = {"obs_id": "obs-search", "fresh": True, "tree": {"status": "ok", "path": "synthetic.json"}}

    def _steps(obs_id):
        return {
            "R_PARK": {
                "action": "read",
                "outcome": "passed",
                "final_obs": "obs-home",
                "measurement": {"name": "current_park", "value": park},
                "read_binding": {"status": "available", "obs": "obs-home", "value": park},
            },
            "S_PARK_QUERY": {"action": "read", "outcome": "passed", "final_obs": obs_id},
            "S_PARK_RESULT": {"action": "read", "outcome": "passed", "final_obs": obs_id},
        }

    # Verify S16 button + A1 pass + A2 pass on genuine SearchParkingPage hit
    good_tree = _make_search_page_tree(park, [f"{park}地下停车场"])
    s16_loc = resolve("S16", steps_by_id["S16"]["target"], good_tree, None, app.dir)
    assert s16_loc["status"] == "found" and s16_loc["strategy_index"] == 0
    assert evaluate_assertion(a1, _steps("obs-search"), lambda _: (observed, good_tree), kn, app)["result"] == "pass"
    assert evaluate_assertion(a2, _steps("obs-search"), lambda _: (observed, good_tree), kn, app)["result"] == "pass"

    # Wrong actual input query in SearchParkingPage -> A1 fails
    mismatch_tree = _make_search_page_tree("其他园区", [f"{park}地下停车场"])
    assert evaluate_assertion(a1, _steps("obs-search"), lambda _: (observed, mismatch_tree), kn, app)["result"] == "fail"

    # Unrelated result ListItem ("反馈 上海 搜索") -> A2 fails even though input box has park name
    unrelated_tree = _make_search_page_tree(park, ["反馈 上海 搜索"])
    assert evaluate_assertion(a2, _steps("obs-search"), lambda _: (observed, unrelated_tree), kn, app)["result"] == "fail"

    # Empty result list -> A2 cannot pass from SearchField input text (remains undeterminable)
    empty_result_tree = _make_search_page_tree(park, [])
    ev_empty = evaluate_assertion(a2, _steps("obs-search"), lambda _: (observed, empty_result_tree), kn, app)
    assert ev_empty["result"] == "undeterminable" and ev_empty.get("observed_holds") is not True


def test_issue355_tc245_city_ready_accepts_204_city_filtered_rows_and_rejects_empty():
    import re

    case_path = REPO / "vpd_skill" / "data" / "cases" / "TC-QK-245.json"
    c245 = read_json(case_path)
    s_city_ready = next(s for s in c245["steps"] if s["id"] == "S_CITY_READY")
    pat = re.compile(s_city_ready["expect_text"])

    real_204_text = (
        "ADS 5m 回自车 支持区域 上海 "
        "上海苏意实业有限公司 62km 共 1 个 可用 L1/共 1 层 "
        "中铁十五局集团第二工程有限公司 59.1km 共 5 个 可用 L1/共 1 层"
    )
    assert pat.search(real_204_text)
    assert pat.search("金桥出口加工区 当前位置 共 748 个")
    assert pat.search("以上为附近的泊车代驾停车场")
    assert not pat.search("支持区域 上海")
    assert not pat.search("支持区域 上海 上海某园区 共 0 个")


@pytest.mark.parametrize("park", ["金桥出口加工区", AREA])
def test_issue340_355_dec247_tc247_list_to_map_cross_park_calibration(ws, park):
    """Issue #340/#355 DEC-247 Scheme A: current-park list row -> park map with dynamic park binding."""
    from vpdtest import readrefs

    kn = KnowledgeStore(ws.root).bind({"app": "qiankun_hm"})
    app = ws.app("qiankun_hm")
    c247 = ws.load_case("TC-QK-247")
    assert lint(c247, app, kn, ws.policy(), runs_dir=None) == []
    assert review_status(ws, c247, kn)["state"] == "approved"
    assert readrefs.structure_issues(c247, app) == []
    assert "由度金闽园" not in str(c247["steps"])
    assert "由度金闽园" not in str(c247["assertions"])
    assert "由度金闽园" not in str(c247["test_data"])

    steps_by_id = {s["id"]: s for s in c247["steps"]}
    assert "S_READY" in steps_by_id and "S14" not in steps_by_id and "S16" not in steps_by_id

    # Frame 1 (obs-0010): Support Area list with current park row
    frame1 = UiTree({
        "attributes": {"type": "Column", "id": "list_box", "bounds": "[0,0][1008,2232]"},
        "children": [
            {
                "attributes": {"type": "ListItem", "clickable": "false", "bounds": "[46,1421][962,1637]"},
                "children": [
                    {
                        "attributes": {"type": "__Common__", "clickable": "true", "bounds": "[46,1421][962,1637]"},
                        "children": [
                            {
                                "attributes": {"type": "Row", "id": "area_name", "bounds": "[46,1467][962,1521]"},
                                "children": [
                                    {"attributes": {"type": "Text", "text": park, "bounds": "[46,1467][400,1521]"}, "children": []},
                                    {"attributes": {"type": "Text", "text": "当前位置", "bounds": "[420,1467][620,1521]"}, "children": []},
                                ],
                            },
                            {
                                "attributes": {"type": "Row", "id": "floors", "bounds": "[46,1544][618,1590]"},
                                "children": [
                                    {"attributes": {"type": "Text", "text": "共 748 个", "bounds": "[46,1544][260,1590]"}, "children": []},
                                    {"attributes": {"type": "Text", "text": "可用 L1、B1/共 2 层", "bounds": "[280,1544][618,1590]"}, "children": []},
                                ],
                            },
                        ],
                    }
                ],
            }
        ],
    })
    st_res, m_res = _read(ws, "TC-QK-247", "S_PARK_RESULT", frame1)
    assert st_res == "found" and m_res["value"] == park
    s18_loc = resolve("S18", steps_by_id["S18"]["target"], frame1, None, app.dir)
    assert s18_loc["status"] == "found" and s18_loc["strategy_index"] == 0
    assert next(a for a in s18_loc["attempts"] if a["status"] == "found")["node"]["type"] == "__Common__"

    # Frame 2 (obs-0014): Park Map page after clicking current park row
    def _make_map_tree(map_park_name: str, *, with_search_input: bool = False):
        children = [
            {
                "attributes": {"type": "Column", "id": "right_icon_btn", "clickable": "false", "bounds": "[840,1480][960,1740]"},
                "children": [
                    {
                        "attributes": {"type": "__Common__", "clickable": "true", "bounds": "[860,1660][950,1730]"},
                        "children": [
                            {"attributes": {"type": "Text", "text": "列表", "bounds": "[873,1678][937,1715]"}, "children": []},
                        ],
                    }
                ],
            },
            {
                "attributes": {"type": "Row", "id": "area_name", "bounds": "[46,1819][400,1873]"},
                "children": [
                    {
                        "attributes": {"type": "__Common__", "clickable": "true", "bounds": "[46,1819][400,1873]"},
                        "children": [
                            {"attributes": {"type": "Text", "text": map_park_name, "bounds": "[46,1819][368,1873]"}, "children": []},
                        ],
                    }
                ],
            },
        ]
        if with_search_input:
            children.append({
                "attributes": {"type": "TextInput", "id": "__SearchField__search_input", "text": map_park_name, "bounds": "[100,140][900,240]"},
                "children": [],
            })
        return UiTree({"attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,0][1008,2232]"}, "children": children})

    observed = {"obs_id": "obs-0014", "fresh": True, "tree": {"status": "ok", "path": "synthetic.json"}}
    step_results = {
        "S_PARK_RESULT": {
            "action": "read",
            "outcome": "passed",
            "final_obs": "obs-0010",
            "measurement": {"name": "s_park_result", "value": park},
            "read_binding": {"status": "available", "obs": "obs-0010", "value": park},
        },
        "S18": {"action": "tap", "outcome": "passed", "final_obs": "obs-0014"},
    }
    a1 = next(a for a in c247["assertions"] if a["id"] == "A1")
    a2 = next(a for a in c247["assertions"] if a["id"] == "A2")
    a3 = next(a for a in c247["assertions"] if a["id"] == "A3")

    map_ok = _make_map_tree(park)
    assert evaluate_assertion(a1, step_results, lambda _: (observed, map_ok), kn, app)["result"] == "pass"
    assert evaluate_assertion(a2, step_results, lambda _: (observed, map_ok), kn, app)["result"] == "pass"
    assert evaluate_assertion(a3, step_results, lambda _: (observed, map_ok), kn, app)["result"] == "pass"

    # Counterexample 1: map header shows wrong park -> A2 fails
    map_wrong_park = _make_map_tree("其他园区停车场")
    assert evaluate_assertion(a2, step_results, lambda _: (observed, map_wrong_park), kn, app)["result"] == "fail"

    # Counterexample 2: search input still present on page -> A3 fails
    map_with_search = _make_map_tree(park, with_search_input=True)
    assert evaluate_assertion(a3, step_results, lambda _: (observed, map_with_search), kn, app)["result"] == "fail"

    # Counterexample 3: missing area_name container must NOT degrade to matching VPD_HOME_VIEW root
    map_stray_root = UiTree({
        "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,0][1008,2232]"},
        "children": [
            {"attributes": {"type": "Text", "text": park, "bounds": "[46,1819][368,1873]"}, "children": []},
        ],
    })
    ev_no_area = evaluate_assertion(a2, step_results, lambda _: (observed, map_stray_root), kn, app)
    assert ev_no_area["result"] == "undeterminable" and ev_no_area.get("observed_holds") is not True
