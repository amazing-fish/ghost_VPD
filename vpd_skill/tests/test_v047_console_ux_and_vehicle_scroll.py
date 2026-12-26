"""v0.4.7 contract tests: narrow-phone vehicle list scroll cap and Console UX / Handoff Action Center."""
from __future__ import annotations

from pathlib import Path

import vpdtest
from tests.test_vpd_nav_capabilities import _nav_world
from vpdtest import vpd_nav
from vpdtest.console import server
from vpdtest.devices.replay import ReplayDevice
from vpdtest.util import read_json, write_json


def test_version_and_vehicle_list_max_swipes_bumped():
    assert vpdtest.__version__.startswith("0.4.")
    assert vpd_nav._VEHICLE_LIST_MAX_SWIPES == 10


def test_switch_vehicle_succeeds_on_six_page_narrow_list_requiring_seven_swipes(ws, tmp_path, monkeypatch):
    """5 swipes to bottom + 2 settle swipes = 7 total (> old 6 cap, <= new 10 cap)."""
    spec = _nav_world(tmp_path, start="veh_list", scrolled_vin=False, post_vin_screen="car_tab_k89")
    app = ws.app("qiankun_hm")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)

    # 6 distinct pages: veh_list (p0) -> p1 -> p2 -> p3 -> p4 -> p5 (bottom).
    # Target VIN 000228 sits uniquely on p0.
    page_ids = ["veh_list"]
    for idx in range(1, 6):
        sid = f"veh_list_p{idx}"
        page_ids.append(sid)
        w["screens"][sid] = {
            "root": {
                "t": "Column",
                "b": [0, 0, 1320, 2848],
                "children": [
                    {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
                    {"t": "Text", "text": f"车架号 70000{idx}(后六位)", "b": [60, 320, 700, 380]},
                ],
            }
        }
    write_json(p, w)

    state = {"idx": 0}
    orig_swipe = ReplayDevice.swipe

    def swipe_six_pages(d, x1, y1, x2, y2, speed=2000):
        if y1 > y2:  # scroll down toward bottom
            state["idx"] = min(len(page_ids) - 1, state["idx"] + 1)
            d.state["stack"][-1] = page_ids[state["idx"]]
            return d._res("swipe", raw=f"down->{page_ids[state['idx']]}")
        if y1 < y2:  # scroll up toward top
            state["idx"] = max(0, state["idx"] - 1)
            d.state["stack"][-1] = page_ids[state["idx"]]
            return d._res("swipe", raw=f"up->{page_ids[state['idx']]}")
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_six_pages)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = vpd_nav.switch_vehicle_app(
        ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"], verify_unique=True,
    )
    assert res["status"] == "switched", res
    assert res["current_vehicle"] == "问界K89"
    scan_steps = [s for s in res["steps"] if str(s.get("step", "")).startswith("scroll_vin_")]
    assert len(scan_steps) == 7


def test_switch_vehicle_inconclusive_reason_mentions_new_ten_page_cap(ws, tmp_path, monkeypatch):
    spec = _nav_world(tmp_path, start="veh_list", scrolled_vin=False)
    app = ws.app("qiankun_hm")
    counter = {"n": 0}

    def swipe_infinite(d, x1, y1, x2, y2, speed=2000):
        if y1 < y2:
            return d._res("swipe", raw="at top")
        counter["n"] += 1
        sid = f"dyn_v047_{counter['n']}"
        d.world["screens"][sid] = {
            "root": {
                "t": "Column",
                "b": [0, 0, 1320, 2848],
                "children": [{"t": "Text", "text": f"车架号 X{counter['n']:05d}(后六位)", "b": [60, 300, 700, 360]}],
            }
        }
        d.state["stack"][-1] = sid
        return d._res("swipe", raw=sid)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_infinite)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = vpd_nav.switch_vehicle_app(
        ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"], verify_unique=True,
    )
    assert res["status"] == "inconclusive", res
    assert "10 页" in res["reason"]
    assert res["action_required"] is True


def test_console_page_has_v047_layout_handoff_action_center_and_safe_dom():
    html = Path(server.PAGE).read_text(encoding="utf-8")
    for token in (
        'id="p-help"',
        'id="help-drawer"',
        'id="help-close"',
        'id="raw-detail-fold"',
        'class="handoff-guide"',
        'id="handoffs-filter-pending"',
        'id="handoffs-filter-all"',
        'id="handoffs-ack-all"',
        "查看关联运行",
        "✓ 已解决",
        "已知晓（归档）",
        "更多选项（自定义状态 / 备注）",
        "wb-kpi-grid",
        "topRecordId",
        "details.handoff-more[open]",
    ):
        assert token in html, f"missing expected token: {token}"

    # Workbench sits above collapsed raw detail fold
    assert html.index('id="workbench"') < html.index('id="raw-detail-fold"')
    assert html.index('id="raw-detail-fold"') < html.index('id="detail"')

    # Security invariants
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "<iframe", "http://", "https://", "allow-same-origin"):
        assert forbidden not in html, f"forbidden token in page.html: {forbidden}"


def test_skill_and_manual_document_v047_defaults():
    repo = Path(__file__).resolve().parents[2]
    skill = (repo / "vpd_skill" / "SKILL.md").read_text(encoding="utf-8")
    assert "默认不加 `--view-only`" in skill
    assert "与用户提问语言保持一致" not in skill

    manual = (repo / "docs" / "USER_MANUAL.md").read_text(encoding="utf-8")
    assert "ghost_VPD v0.4." in manual
    assert "VPD 控制台操作说明" in manual
    assert "待人工交接" in manual
