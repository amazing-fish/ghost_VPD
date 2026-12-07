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
    target = Params(case["test_data"], {}, "synthetic").subst(step["target"])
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
    ("TC-QK-246", "S_PARK_RESULT", "ListItem", ["当前位置", "共 695 个", "可用 L1、B1/共 2 层"], ["当前位置"]),
    ("TC-QK-248", "S_CURRENT", "ListItem", ["当前位置", "共 695 个", "可用 L1、B1/共 2 层"], []),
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

    # TC-QK-246: live-filter TextInput (no submit button S16) & cross-park query/result reads
    c246 = ws.load_case("TC-QK-246")
    assert all(s["id"] != "S16" for s in c246["steps"])
    assert any(s["id"] == "R_PARK" and s["target"] == "qk_home_park_name" for s in c246["steps"])
    support_tree = _tree([
        {"attributes": {"type": "TextInput", "id": "", "hint": "请输入停车场名称", "text": park, "bounds": "[236,100][963,180]"}, "children": []},
        _row(park, ["当前位置", "共 748 个", "可用 L1、B1/共 2 层"], 220, "ListItem"),
    ])
    st_q, m_q = _read(ws, "TC-QK-246", "S_PARK_QUERY", support_tree)
    assert st_q == "found" and m_q["value"] == park
    st_r, m_r = _read(ws, "TC-QK-246", "S_PARK_RESULT", support_tree)
    assert st_r == "found" and m_r["value"] == park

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

