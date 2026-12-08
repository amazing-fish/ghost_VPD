"""Observed VIN suffix spellings must share identity and ambiguity semantics."""
from copy import deepcopy

import pytest

from vpdtest.locate import resolve
from vpdtest.params import Params
from vpdtest.tree import UiTree


def _vehicles(*labels):
    return UiTree({"attributes": {"type": "Column", "bounds": "[0,0][500,800]"},
                   "children": [{"attributes": {"type": "Text", "text": label,
                                  "clickable": "true", "bounds": f"[0,{i*100}][480,{i*100+80}]"}}
                                for i, label in enumerate(labels)]})


@pytest.mark.parametrize("suffix", ["后6位", "后六位"])
def test_vehicle_list_and_parameterized_target_recognize_vin_spelling(ws, suffix):
    app = ws.app("qiankun_hm")
    tree = _vehicles(f"车架号 000228({suffix})", f"车架号 002685({suffix})")
    assert app.states.identify(tree, app.bundle, True)["state"] == "qk_vehicle_list"
    target = Params({}, {}, "vin-test").subst(deepcopy(app.targets["qk_car_by_vin"]), {"vin_tail": "0228"})
    found = resolve("qk_car_by_vin", target, tree, None, app.dir)
    assert found["status"] == "found"
    assert found["attempts"][0]["node"]["text"] == f"车架号 000228({suffix})"
    page = app.states.identify(tree, app.bundle, True)
    sources = app.states.confirmation_sources(tree, page=page)
    assert sources[0]["candidates"][0]["rules"] == [{"pattern": "车架号", "class": "vehicle_selection"}]


@pytest.mark.parametrize("vin_tail,other", [("0228", "110228"), ("000228", "000228")])
def test_mixed_spelling_duplicate_suffix_remains_ambiguous(ws, vin_tail, other):
    app = ws.app("qiankun_hm")
    tree = _vehicles("车架号 000228(后6位)", f"车架号 {other}(后六位)")
    target = Params({}, {}, "vin-test").subst(deepcopy(app.targets["qk_car_by_vin"]), {"vin_tail": vin_tail})
    assert resolve("qk_car_by_vin", target, tree, None, app.dir)["status"] == "ambiguous"


@pytest.mark.parametrize("label", ["车架号 00228(后六位)", "车架号 0000228(后六位)",
                                  "订单号 000228(后六位)", "车架号 000228(后四位)"])
def test_other_labels_do_not_identify_vehicle_list(ws, label):
    app = ws.app("qiankun_hm")
    assert app.states.identify(_vehicles(label), app.bundle, True)["state"] == "unknown"


def test_issue376_offscreen_identical_vin_card_fails_closed_as_ambiguous(ws):
    """#376: 卡片#1可见+卡片#4同名同尾号在屏外时 qk_car_by_vin 须返回 ambiguous，单卡仍可命中 found。"""
    app = ws.app("qiankun_hm")

    def _card(name, vin_text, bounds):
        return {
            "attributes": {"type": "ListItem", "clickable": "true", "bounds": bounds},
            "children": [
                {"attributes": {"type": "Text", "text": name, "bounds": bounds}},
                {"attributes": {"type": "Text", "text": "被授权的车辆", "bounds": bounds}},
                {"attributes": {"type": "Text", "text": vin_text, "bounds": bounds}},
            ],
        }

    # Window size comes from outer container [0,0][1008,2232]; Card #4 at [94,2500][453,2560] is offscreen
    dup_tree = UiTree({
        "attributes": {"type": "Column", "bounds": "[0,0][1008,2232]"},
        "children": [
            _card("问界 F3", "车架号 S00133(后六位)", "[94,463][453,509]"),
            _card("问界M9EV F2A", "车架号 002685(后六位)", "[94,900][453,950]"),
            _card("问界 F3", "车架号 S00133(后六位)", "[94,2500][453,2560]"),
        ],
    })
    target = Params({}, {}, "vin-dup-376").subst(deepcopy(app.targets["qk_car_by_vin"]), {"vin_tail": "S00133"})
    res_dup = resolve("qk_car_by_vin", target, dup_tree, None, app.dir)
    assert res_dup["status"] == "ambiguous", res_dup
    assert res_dup["attempts"][0]["known_tree_matches"] == 2

    unique_tree = UiTree({
        "attributes": {"type": "Column", "bounds": "[0,0][1008,2232]"},
        "children": [
            _card("问界 F3", "车架号 S00133(后六位)", "[94,463][453,509]"),
            _card("问界M9EV F2A", "车架号 002685(后六位)", "[94,900][453,950]"),
        ],
    })
    res_ok = resolve("qk_car_by_vin", target, unique_tree, None, app.dir)
    assert res_ok["status"] == "found", res_ok

