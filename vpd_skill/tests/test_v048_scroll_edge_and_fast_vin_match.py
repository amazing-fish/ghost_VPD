"""v0.4.8 contract tests: scroll edge confirmation fixes and default fast VIN tail matching."""
from __future__ import annotations

from tests.test_vpd_nav_capabilities import _nav_world
from vpdtest import vpd_nav
from vpdtest.capability_runtime import CapabilityRuntime
from vpdtest.devices.replay import ReplayDevice
from vpdtest.util import read_json, write_json


def test_version_is_048():
    import vpdtest
    assert vpdtest.__version__.startswith("0.4.")


def _make_vin_list_screen(vins: list[tuple[str, str]], *, go: str | None = None, start_y: int = 260) -> dict:
    children = [{"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]}]
    for idx, (name, vin) in enumerate(vins):
        y = start_y + idx * 180
        row = {
            "t": "ListItem", "click": True, "b": [40, y, 1200, y + 140],
            "children": [
                {"t": "Text", "text": name, "b": [60, y + 10, 400, y + 50]},
                {"t": "Text", "text": f"车架号 {vin}(后六位)", "b": [60, y + 65, 700, y + 115]},
            ],
        }
        if go:
            row["go"] = go
        children.append(row)
    return {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": children}}


def test_switch_vehicle_default_stops_immediately_on_page0_with_zero_swipes(ws, tmp_path, monkeypatch):
    """Default verify_unique=False selects matching VIN on page 0 without scrolling or scanning later pages."""
    spec = _nav_world(tmp_path, start="veh_list", scrolled_vin=False, post_vin_screen="car_tab_k89")
    app = ws.app("qiankun_hm")
    swipe_count = {"n": 0}

    def swipe_infinite_dup(d, x1, y1, x2, y2, speed=2000):
        swipe_count["n"] += 1
        sid = f"inf_dup_{swipe_count['n']}"
        # Even if a later page held the same VIN, default mode stops immediately on page 0.
        d.world["screens"][sid] = _make_vin_list_screen([("赛力斯M9", "000228")])
        d.state["stack"][-1] = sid
        return d._res("swipe", raw=sid)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_infinite_dup)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = vpd_nav.switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"])
    assert res["status"] == "switched", res
    assert res["current_vehicle"] == "问界K89"
    assert swipe_count["n"] == 0
    assert not any(s.get("step", "").startswith(("scroll_top_", "scroll_vin_", "scroll_back_")) for s in res["steps"])


def test_switch_vehicle_default_scrolls_to_page6_and_taps_without_rollback(ws, tmp_path, monkeypatch):
    spec = _nav_world(tmp_path, start="veh_list_p0", post_vin_screen="car_tab_k89")
    app = ws.app("qiankun_hm")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    page_ids = []
    for idx in range(6):
        sid = f"veh_list_p{idx}"
        page_ids.append(sid)
        vins = [("问界K89", "000228")] if idx == 5 else [(f"其他车{idx}", f"70000{idx}")]
        w["screens"][sid] = _make_vin_list_screen(vins, go="car_tab_k89" if idx == 5 else None)
    write_json(p, w)

    state = {"idx": 0}
    orig_swipe = ReplayDevice.swipe

    def swipe_six(d, x1, y1, x2, y2, speed=2000):
        if y1 > y2:
            state["idx"] = min(5, state["idx"] + 1)
        elif y1 < y2:
            state["idx"] = max(0, state["idx"] - 1)
        d.state["stack"][-1] = page_ids[state["idx"]]
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_six)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = vpd_nav.switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"])
    assert res["status"] == "switched", res
    assert res["current_vehicle"] == "问界K89"
    scan_steps = [s for s in res["steps"] if str(s.get("step", "")).startswith("scroll_vin_")]
    back_steps = [s for s in res["steps"] if str(s.get("step", "")).startswith("scroll_back_")]
    assert len(scan_steps) == 5
    assert back_steps == []


def test_switch_vehicle_default_not_found_confirms_bottom_and_infinite_returns_inconclusive(ws, tmp_path, monkeypatch):
    spec = _nav_world(tmp_path, start="veh_list_p0", post_vin_screen="car_tab_k89")
    app = ws.app("qiankun_hm")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    page_ids = []
    for idx in range(6):
        sid = f"veh_list_p{idx}"
        page_ids.append(sid)
        w["screens"][sid] = _make_vin_list_screen([(f"其他车{idx}", f"80000{idx}")])
    write_json(p, w)

    state = {"idx": 0}
    orig_swipe = ReplayDevice.swipe

    def swipe_six(d, x1, y1, x2, y2, speed=2000):
        if y1 > y2:
            state["idx"] = min(5, state["idx"] + 1)
        elif y1 < y2:
            state["idx"] = max(0, state["idx"] - 1)
        d.state["stack"][-1] = page_ids[state["idx"]]
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_six)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res_nf = vpd_nav.switch_vehicle_app(ws, app, dev, vin_tail="999999", authorize=["vehicle_selection"])
    assert res_nf["status"] == "not_found", res_nf
    assert res_nf["action_required"] is False

    # Infinite list with absent VIN stops at 10 swipes and returns inconclusive
    counter = {"n": 0}

    def swipe_infinite(d, x1, y1, x2, y2, speed=2000):
        if y1 < y2:
            return d._res("swipe", raw="at top")
        counter["n"] += 1
        sid = f"inf_miss_{counter['n']}"
        d.world["screens"][sid] = _make_vin_list_screen([(f"无限车{counter['n']}", f"X{counter['n']:05d}")])
        d.state["stack"][-1] = sid
        return d._res("swipe", raw=sid)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_infinite)
    dev2 = ws.device(spec)
    dev2.launch(app.bundle, app.ability)
    dev2.state["stack"] = ["veh_list_p0"]
    res_inc = vpd_nav.switch_vehicle_app(ws, app, dev2, vin_tail="999999", authorize=["vehicle_selection"])
    assert res_inc["status"] == "inconclusive", res_inc
    assert "未找到尾号 999999" in res_inc["reason"]
    assert res_inc["action_required"] is True
    assert len([s for s in res_inc["steps"] if str(s.get("step", "")).startswith("scroll_vin_")]) == 10


def test_switch_vehicle_default_same_page_ambiguity_still_rejected(ws, tmp_path):
    spec = _nav_world(tmp_path, start="veh_list", ambiguous_vin=True)
    app = ws.app("qiankun_hm")
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = vpd_nav.switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"])
    assert res["status"] == "ambiguous", res
    assert res["action_required"] is False
    assert not any(s.get("step") == "select_vin" for s in res["steps"])


def test_scroll_edge_confirms_at_max_swipes_boundary_on_spring_bounce_and_transient_stale(ws, tmp_path, monkeypatch):
    app = ws.app("qiankun_hm")

    def _open_rt(subdir: str):
        spec = _nav_world(tmp_path / subdir, start="p0")
        p = spec.split("replay:", 1)[1]
        w = read_json(p)
        w["screens"]["p0"] = _make_vin_list_screen([("V0", "000000")])
        write_json(p, w)
        dev = ws.device(spec)
        dev.launch(app.bundle, app.ability)
        rt = CapabilityRuntime.open(
            ws, app, dev, kind="unit_edge", capability="unit_edge", prefix="ue", granted=set(), sleep=lambda _: None,
        )
        obs0, tree0 = rt.observe_fast("ue_0")
        return rt, obs0, tree0

    # 1) 6-page list with max_swipes=6, settle_unchanged=2 finishes confirmation swipe #7 -> hit=True
    rt1, obs1, _ = _open_rt("boundary")
    seq_boundary = [{"V1"}, {"V2"}, {"V3"}, {"V4"}, {"V5"}, {"V5"}, {"V5"}]
    idx1 = {"i": 0}

    def obs_boundary(lbl):
        s = seq_boundary[min(idx1["i"], len(seq_boundary) - 1)]
        idx1["i"] += 1
        return obs1, _FakeTree(s)

    monkeypatch.setattr(rt1, "observe_fast", obs_boundary)
    hit1, _, _, halted1 = rt1.scroll_to_edge(
        "up", step_prefix="b", obs_prefix="bo", max_swipes=6, settle_unchanged=2, sig_fn=lambda t: t.items, obs=obs1, tree=_FakeTree({"V0"}),
    )
    assert hit1 is True and halted1 is None and idx1["i"] == 7

    # 2) Elastic spring bounce at bottom: {V1,V2} -> {V2,V3} -> {V3,V4} -> {V2,V3,V4} -> {V3,V4} -> hit=True
    rt2, obs2, _ = _open_rt("bounce")
    seq_bounce = [{"V2", "V3"}, {"V3", "V4"}, {"V2", "V3", "V4"}, {"V3", "V4"}]
    idx2 = {"i": 0}
    monkeypatch.setattr(rt2, "observe_fast", lambda lbl: (obs2, _FakeTree(seq_bounce[min(idx2.__setitem__("i", idx2["i"] + 1) or idx2["i"] - 1, len(seq_bounce) - 1)])))
    hit2, _, _, halted2 = rt2.scroll_to_edge(
        "up", step_prefix="sp", obs_prefix="spo", max_swipes=6, settle_unchanged=2, sig_fn=lambda t: t.items, obs=obs2, tree=_FakeTree({"V1", "V2"}),
    )
    assert hit2 is True and halted2 is None and idx2["i"] == 4

    # 3) Single transient fresh=False frame preserves seen_items and confirms edge cleanly
    rt3, obs3, _ = _open_rt("stale")
    seq_stale = [(obs3, _FakeTree({"V2"})), ({"obs_id": "obs-stale", "fresh": False, "page": {"state": "undetermined"}}, None), (obs3, _FakeTree({"V2"})), (obs3, _FakeTree({"V2"}))]
    idx3 = {"i": 0}
    monkeypatch.setattr(rt3, "observe_fast", lambda lbl: seq_stale[min(idx3.__setitem__("i", idx3["i"] + 1) or idx3["i"] - 1, len(seq_stale) - 1)])
    hit3, _, _, halted3 = rt3.scroll_to_edge(
        "up", step_prefix="st", obs_prefix="sto", max_swipes=6, settle_unchanged=2, sig_fn=lambda t: t.items, obs=obs3, tree=_FakeTree({"V1"}),
    )
    assert hit3 is True and halted3 is None and idx3["i"] == 4

    # 4) Empty signature never falsely confirms edge
    rt4, obs4, _ = _open_rt("empty")
    monkeypatch.setattr(rt4, "observe_fast", lambda lbl: (obs4, _FakeTree(set())))
    hit4, _, _, _ = rt4.scroll_to_edge(
        "up", step_prefix="em", obs_prefix="emo", max_swipes=3, settle_unchanged=2, sig_fn=lambda t: t.items, obs=obs4, tree=_FakeTree(set()),
    )
    assert hit4 is False


class _FakeTree:
    status = "ok"

    def __init__(self, items: set[str]):
        self.items = items
        self.nodes = []

    def scroll_container(self, _ref):
        return None

    def window_rect(self):
        return (0, 0, 1080, 2340)

    def visible_rect(self, _node):
        return None

    def visible_lineage(self, _node):
        return False
