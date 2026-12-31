"""Atomic navigation capability (`vpdtest switch-vehicle` & `vpdtest enter-vpd`) tests (synthetic only)."""
from __future__ import annotations

import json
import time
import pytest

from vpdtest import cli
from vpdtest.devices import DeviceResult
from vpdtest.devices.replay import ReplayDevice
from vpdtest.dispatch import Dispatcher
from vpdtest.util import write_json


def _car_screen(vehicle_name: str, *, ads_target: str = "vpd_home", ads_scrolled: bool = False):
    tab_children = [
        {"t": "Text", "text": "爱车", "sel": True, "click": True, "b": [550, 2620, 720, 2720]},
    ]
    if not ads_scrolled:
        tab_children.append({"t": "Text", "text": "ADS", "click": True, "go": ads_target, "b": [320, 2620, 460, 2720]})
    return {
        "root": {
            "t": "Column", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Image", "id": "vehicleListBgImg", "b": [0, 0, 1320, 160]},
                {"t": "Column", "b": [0, 160, 1320, 320], "children": [
                    {"t": "Row", "b": [0, 160, 1320, 260], "children": [
                        {"t": "Row", "b": [40, 180, 420, 260], "children": [
                            {"t": "Text", "text": vehicle_name, "click": True, "go": "veh_list", "b": [40, 180, 420, 260]},
                        ]},
                    ]},
                ]},
                {"t": "Text", "text": "车锁", "b": [100, 1500, 220, 1560]},
                {"t": "Row", "b": [0, 2600, 1320, 2760], "children": tab_children},
            ],
        }
    }


def _nav_world(
    tmp_path,
    *,
    start: str = "car_tab",
    vin_on_page: str = "000228",
    scrolled_vin: bool = False,
    ambiguous_vin: bool = False,
    non_whitelist_home: bool = False,
    ads_target: str = "vpd_home",
    ads_scrolled: bool = False,
    post_vin_screen: str = "car_tab_k89",
):
    veh_rows = [
        {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
        {"t": "Row", "click": True, "go": "car_tab", "b": [40, 300, 1200, 400], "children": [
            {"t": "Text", "text": "问界M9", "b": [60, 305, 400, 340]},
            {"t": "Text", "text": "车架号 999111(后6位)", "b": [60, 345, 700, 390]},
        ]},
    ]
    if not scrolled_vin:
        veh_rows.append({"t": "Row", "click": True, "go": post_vin_screen, "b": [40, 420, 1200, 520], "children": [
            {"t": "Text", "text": "问界K89", "b": [60, 425, 400, 460]},
            {"t": "Text", "text": f"车架号 {vin_on_page}(后6位)", "b": [60, 465, 700, 510]},
        ]})
        if ambiguous_vin:
            veh_rows.append({"t": "Row", "click": True, "go": post_vin_screen, "b": [40, 540, 1200, 640], "children": [
                {"t": "Text", "text": "赛力斯M9", "b": [60, 545, 400, 580]},
                {"t": "Text", "text": f"车架号 {vin_on_page}(后六位)", "b": [60, 585, 700, 630]},
            ]})

    veh_list_scrolled = {
        "root": {
            "t": "Column", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
                {"t": "Row", "click": True, "go": post_vin_screen, "b": [40, 420, 1200, 520], "children": [
                    {"t": "Text", "text": "问界K89", "b": [60, 425, 400, 460]},
                    {"t": "Text", "text": f"车架号 {vin_on_page}(后6位)", "b": [60, 465, 700, 510]},
                ]},
            ],
        }
    }

    if non_whitelist_home:
        vpd_home_children = [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "伟业金锦苑", "b": [54, 1463, 460, 1526]},
                {"t": "Text", "text": "搜索", "b": [216, 1639, 338, 1710]},
                {"t": "Text", "text": "收藏及常去", "b": [216, 1739, 500, 1810]},
                {"t": "Text", "text": "停泊位置", "b": [216, 1839, 500, 1910]},
            ]},
        ]
    else:
        vpd_home_children = [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Row", "b": [54, 1460, 1266, 1530], "children": [
                    {"t": "Text", "text": "金桥出口加工区", "b": [54, 1463, 460, 1526]},
                    {"t": "Text", "text": "泊车代驾", "b": [480, 1464, 680, 1525]},
                ]},
                {"t": "Text", "text": "搜索", "b": [216, 1639, 338, 1710]},
            ]},
        ]

    pwd_children = [
        {"t": "Text", "text": "欢迎登录华为乾崑", "b": [30, 30, 400, 80]},
        {"t": "TextInput", "text": "", "click": True, "bind": "phone", "text_bound": "phone",
         "attrs": {"hint": "请输入手机号"}, "b": [30, 140, 400, 190]},
        {"t": "TextInput", "text": "", "click": True, "bind": "pw", "text_bound": "pw",
         "attrs": {"hint": "请输入密码"}, "b": [30, 210, 400, 260]},
        {"t": "Checkbox", "text": "userProtocol", "click": True, "attrs": {"checked": "true"}, "b": [30, 280, 90, 320]},
        {"t": "Button", "text": "登录", "click": True, "go": "car_tab", "b": [30, 390, 400, 450]},
    ]

    screens = {
        "car_tab": _car_screen("问界M9", ads_target=ads_target, ads_scrolled=ads_scrolled),
        "car_tab_m9_pro": _car_screen("问界M9 Pro", ads_target=ads_target, ads_scrolled=False),
        "car_tab_k89": _car_screen("问界K89", ads_target=ads_target, ads_scrolled=False),
        "other_tab_with_ads": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "充电服务", "b": [54, 1645, 270, 1716]},
            {"t": "Row", "b": [0, 2600, 1320, 2760], "children": [
                {"t": "Text", "text": "ADS", "click": True, "sel": True, "b": [320, 2620, 460, 2720]},
                {"t": "Text", "text": "爱车", "click": True, "go": "car_tab", "b": [550, 2620, 720, 2720]},
            ]},
        ]}},
        "veh_list": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": veh_rows}},
        "veh_list_scrolled": veh_list_scrolled,
        "vpd_home": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": vpd_home_children}},
        "vpd_dialog": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "请下载车辆资源包", "b": [100, 500, 600, 560]},
            {"t": "Button", "text": "下次再说", "click": True, "go": "vpd_home", "b": [200, 600, 500, 660]},
        ]}},
        "vpd_load_failed": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "停车场信息加载失败", "b": [100, 500, 600, 560]},
            {"t": "Text", "text": "搜索车位号设为目的地", "b": [100, 600, 600, 660]},
            {"t": "Text", "text": "爱车", "click": True, "go": "car_tab", "b": [550, 2620, 720, 2720]},
        ]}},
        "vpd_location_off": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 132, 1320, 2570], "children": [
                {"t": "Text", "text": "定位权限未开启", "b": [165, 1440, 496, 1501]},
                {"t": "Text", "text": "充电服务", "b": [54, 1645, 270, 1716]},
            ]},
        ]}},
        "vpd_charging_only": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 132, 1320, 2570], "children": [
                {"t": "Text", "text": "充电服务", "b": [54, 1645, 270, 1716]},
                {"t": "Text", "text": "附近充电", "b": [54, 1750, 270, 1810]},
            ]},
        ]}},
        "safe_code": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "请输入安全码", "b": [100, 300, 600, 360]},
        ]}},
        "sms_verify": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "身份验证", "b": [100, 300, 600, 360]},
            {"t": "Text", "text": "验证码已发至151****0000", "b": [100, 400, 700, 460]},
        ]}},
        "logged_out_dialog": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "请下载车辆资源包", "b": [100, 500, 600, 560]},
            {"t": "Button", "text": "下次再说", "click": True, "go": "logged_out", "b": [200, 600, 500, 660]},
        ]}},
        "logged_out": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "我的车辆", "b": [40, 100, 300, 160]},
            {"t": "Button", "text": "登录/注册", "click": True, "go": "password", "b": [40, 200, 300, 260]},
        ]}},
        "password": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": pwd_children}},
        "unclassified": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "未知占位页", "b": [100, 100, 500, 160]},
        ]}},
    }

    data = {
        "bundle": "com.yinwang.qiankunapp.hm",
        "app_version": "2.0.4.100",
        "screen": [1320, 2848],
        "display": {"density": 3.375, "device_form": "bar", "fold_status": "unknown"},
        "initial": {"installed": True, "foreground": "com.ohos.sceneboard"},
        "launch_screen": start,
        "screens": screens,
    }
    path = tmp_path / f"nav-{start}-{vin_on_page}-{scrolled_vin}-{ambiguous_vin}-{non_whitelist_home}-{post_vin_screen}.json"
    write_json(path, data)
    return "replay:" + str(path)


def test_switch_vehicle_requires_vehicle_selection_authorization(ws, tmp_path):
    from vpdtest.vpd_nav import switch_vehicle_app
    spec = _nav_world(tmp_path)
    dev = ws.device(spec)
    res = switch_vehicle_app(ws, ws.app("qiankun_hm"), dev, vin_tail="000228", authorize=[])
    assert res["status"] == "authorization_required"
    assert res["actions"] == 0
    assert res["action_required"] is False


@pytest.mark.parametrize("bad_vin", ["", "   ", "000-228", "A" * 18])
def test_switch_vehicle_rejects_invalid_vin_tail(ws, tmp_path, bad_vin):
    from vpdtest.vpd_nav import switch_vehicle_app
    spec = _nav_world(tmp_path)
    dev = ws.device(spec)
    with pytest.raises(ValueError, match="vin-tail"):
        switch_vehicle_app(ws, ws.app("qiankun_hm"), dev, vin_tail=bad_vin, authorize=["vehicle_selection"])


@pytest.mark.parametrize("bad_timeout", [float("nan"), float("inf"), 0, -2, 61])
def test_switch_vehicle_rejects_non_finite_timeout(ws, tmp_path, bad_timeout):
    from vpdtest.vpd_nav import switch_vehicle_app
    spec = _nav_world(tmp_path)
    dev = ws.device(spec)
    with pytest.raises(ValueError, match="timeout_s"):
        switch_vehicle_app(ws, ws.app("qiankun_hm"), dev, vin_tail="000228",
                           authorize=["vehicle_selection"], timeout_s=bad_timeout)


def test_switch_vehicle_changes_from_m9_to_k89_and_scrolls_when_needed(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import switch_vehicle_app
    spec = _nav_world(tmp_path, start="car_tab", scrolled_vin=True, post_vin_screen="car_tab_k89")
    dev = ws.device(spec)
    orig_swipe = ReplayDevice.swipe

    def swipe_to_scrolled(d, x1, y1, x2, y2, speed=2000):
        if d.current_screen() == "veh_list":
            d.state["stack"][-1] = "veh_list_scrolled"
            return d._res("swipe", raw="scrolled vehicle list")
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_to_scrolled)
    res = switch_vehicle_app(ws, ws.app("qiankun_hm"), dev, vin_tail="000228", authorize=["vehicle_selection"])
    assert res["status"] == "switched", res
    assert res["current_vehicle"] == "问界K89"
    assert res["action_required"] is False
    assert any(s.get("step", "").startswith("scroll_vin_") for s in res["steps"])


def test_switch_vehicle_rejects_unchanged_vehicle_readback_and_substring_match(ws, tmp_path):
    from vpdtest.vpd_nav import switch_vehicle_app
    from vpdtest.util import read_json

    # 1) Exact same car returned instead of 问界K89 -> unconfirmed
    spec = _nav_world(tmp_path, start="car_tab", post_vin_screen="car_tab")
    res = switch_vehicle_app(ws, ws.app("qiankun_hm"), ws.device(spec), vin_tail="000228",
                             authorize=["vehicle_selection"])
    assert res["status"] == "unconfirmed" and res["action_required"] is True
    assert res["current_vehicle"] == "问界M9"

    # 2) Substring containment pair: selected row says "问界M9 Pro", readback still shows "问界M9" -> unconfirmed
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["veh_list"]["root"]["children"][2]["children"][0]["text"] = "问界M9 Pro"
    write_json(p, w)
    res_sub = switch_vehicle_app(ws, ws.app("qiankun_hm"), ws.device(spec), vin_tail="000228",
                                 authorize=["vehicle_selection"])
    assert res_sub["status"] == "unconfirmed" and res_sub["action_required"] is True
    assert res_sub["current_vehicle"] == "问界M9"


def test_switch_vehicle_stops_on_ambiguous_vin_match(ws, tmp_path):
    from vpdtest.vpd_nav import switch_vehicle_app
    spec = _nav_world(tmp_path, start="veh_list", ambiguous_vin=True)
    app = ws.app("qiankun_hm")
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"])
    assert res["status"] == "ambiguous"
    assert res["action_required"] is False


def test_switch_vehicle_scans_full_list_detects_cross_page_duplicate_and_inconclusive(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import switch_vehicle_app
    spec = _nav_world(tmp_path, start="veh_list", scrolled_vin=False)
    app = ws.app("qiankun_hm")
    from vpdtest.util import read_json
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["veh_list_p2"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
            {"t": "Row", "click": True, "go": "car_tab_k89", "b": [40, 420, 1200, 520], "children": [
                {"t": "Text", "text": "赛力斯M9", "b": [60, 425, 400, 460]},
                {"t": "Text", "text": "车架号 000228(后六位)", "b": [60, 465, 700, 510]},
            ]},
        ]}
    }
    write_json(p, w)

    orig_swipe = ReplayDevice.swipe
    def swipe_to_p2(d, x1, y1, x2, y2, speed=2000):
        if d.current_screen() == "veh_list" and y1 > y2:
            d.state["stack"][-1] = "veh_list_p2"
            return d._res("swipe", raw="page 2")
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_to_p2)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res_dup = switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"], verify_unique=True)
    assert res_dup["status"] == "ambiguous", res_dup

    # Non-terminating scroll list (never reaches bottom within max_scrolls) -> inconclusive
    counter = {"n": 0}
    w["screens"]["veh_list_p2"]["root"]["children"] = [
        {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
    ]
    write_json(p, w)

    def swipe_infinite(d, x1, y1, x2, y2, speed=2000):
        if y1 < y2:
            return d._res("swipe", raw="at top")
        counter["n"] += 1
        sid = f"dyn_{counter['n']}"
        d.world["screens"][sid] = {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": f"车架号 X{counter['n']:05d}(后六位)", "b": [60, 300, 700, 360]},
        ]}}
        d.state["stack"][-1] = sid
        return d._res("swipe", raw=sid)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_infinite)
    dev2 = ws.device(spec)
    dev2.launch(app.bundle, app.ability)
    res_inc = switch_vehicle_app(ws, app, dev2, vin_tail="000228", authorize=["vehicle_selection"], verify_unique=True)
    assert res_inc["status"] == "inconclusive", res_inc
    assert res_inc["action_required"] is True


def test_switch_vehicle_scans_to_bottom_and_scrolls_back_to_unique_match(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import switch_vehicle_app
    spec = _nav_world(tmp_path, start="veh_list", scrolled_vin=False, post_vin_screen="car_tab_k89")
    app = ws.app("qiankun_hm")
    from vpdtest.util import read_json
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["veh_list_p2"] = {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
        {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
        {"t": "Text", "text": "车架号 777888(后六位)", "b": [60, 320, 700, 380]},
    ]}}
    write_json(p, w)

    orig_swipe = ReplayDevice.swipe
    def swipe_both(d, x1, y1, x2, y2, speed=2000):
        if y1 > y2 and d.current_screen() == "veh_list":
            d.state["stack"][-1] = "veh_list_p2"
        elif y1 < y2 and d.current_screen() == "veh_list_p2":
            d.state["stack"][-1] = "veh_list"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_both)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"], verify_unique=True)
    assert res["status"] == "switched", res
    assert res["current_vehicle"] == "问界K89"
    assert any(s.get("step", "").startswith("scroll_back_") for s in res["steps"])


def test_switch_vehicle_open_list_or_vin_tap_sms_and_pin_rejected(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import switch_vehicle_app
    app = ws.app("qiankun_hm")

    # 1) open_vehicle_list lands on sms_verify -> sms_required
    spec_sms = _nav_world(tmp_path, start="car_tab")
    from vpdtest.util import read_json
    p = spec_sms.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["car_tab"]["root"]["children"][1]["children"][0]["children"][0]["children"][0]["go"] = "sms_verify"
    write_json(p, w)
    res_sms = switch_vehicle_app(ws, app, ws.device(spec_sms), vin_tail="000228", authorize=["vehicle_selection"])
    assert res_sms["status"] == "sms_required" and res_sms["action_required"] is True

    # 2) pin_rejected propagation
    spec_pin = _nav_world(tmp_path, start="car_tab")
    dev = ws.device(spec_pin)
    dev.launch(app.bundle, app.ability)
    orig_send = Dispatcher.send

    def fake_send(self, op, *args, preconditions=None, att=None, tap=None, transient=None):
        if att and att.get("step_id") == "sv_open_vehicle_list":
            att.update(status="screen_locked", action_required=True)
            return DeviceResult(op, False, False, "screen_locked", "pin rejected")
        return orig_send(self, op, *args, preconditions=preconditions, att=att, tap=tap, transient=transient)

    monkeypatch.setattr(Dispatcher, "send", fake_send)
    res_pin = switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"])
    assert res_pin["status"] == "blocked" and res_pin["action_required"] is True


def test_enter_vpd_already_ready_zero_actions_and_replay_launch_cap(ws, tmp_path):
    from vpdtest.vpd_nav import enter_vpd_app
    spec = _nav_world(tmp_path, start="vpd_home", non_whitelist_home=False)
    app = ws.app("qiankun_hm")
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = enter_vpd_app(ws, app, dev)
    assert res["status"] == "ready" and res["method"] == "already" and res["actions"] == 0
    assert res["park_name"] == "金桥出口加工区"

    # Replay launch polling on unclassified screen must stop quickly (not 8 real seconds);
    # single-screen stack exits to launcher on back_to_car_1 and stops cleanly without blind back_to_car_2.
    t0 = time.monotonic()
    spec_unk = _nav_world(tmp_path, start="unclassified")
    res_unk = enter_vpd_app(ws, app, ws.device(spec_unk))
    assert time.monotonic() - t0 < 2.0
    assert res_unk["status"] == "blocked" and res_unk["action_required"] is False
    assert [s["step"] for s in res_unk["steps"] if s.get("action") == "back"] == ["back_to_car_1"]


def test_enter_vpd_works_on_non_whitelist_three_anchor_home(ws, tmp_path):
    from vpdtest.vpd_nav import enter_vpd_app
    spec = _nav_world(tmp_path, start="car_tab", non_whitelist_home=True)
    res = enter_vpd_app(ws, ws.app("qiankun_hm"), ws.device(spec))
    assert res["status"] == "ready", res
    assert res["method"] == "entered"


def test_enter_vpd_with_vin_tail_auth_gate_returns_zero_actions(ws, tmp_path, capsys):
    rc = cli.main(["--workspace", str(ws.root), "enter-vpd", "--app", "qiankun_hm",
                   "--device", _nav_world(tmp_path), "--vin-tail", "000228"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["status"] == "authorization_required" and out["actions"] == 0


def test_enter_vpd_chains_auto_login_switch_vehicle_and_shares_budget(ws, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("VPD_SECRET_QIANKUN_PHONE", "13900007777")
    monkeypatch.setenv("VPD_SECRET_QIANKUN_PASSWORD", "SyntheticPwd777")
    orig_key = ReplayDevice.key
    monkeypatch.setattr(
        ReplayDevice, "key",
        lambda d, name: d._res("key_back") if name == "back" and d.current_screen() == "password" else orig_key(d, name),
    )
    spec = _nav_world(tmp_path, start="logged_out_dialog", post_vin_screen="car_tab_k89")
    rc = cli.main(["--workspace", str(ws.root), "enter-vpd", "--app", "qiankun_hm", "--device", spec,
                   "--vin-tail", "000228", "--authorize", "account_state", "vehicle_selection"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0, out
    assert out["status"] == "ready"
    assert any(s["step"] == "pre_dismiss_qk_vehicle_resource_dialog" for s in out["steps"])
    assert any(s["step"] == "login" and s["status"] == "logged_in" for s in out["steps"])
    assert any(s["step"] == "switch_vehicle" and s["current_vehicle"] == "问界K89" for s in out["steps"])

    # Shared budget check: login finishes completely, then switch_vehicle exhausts the shared cap
    login_step = next(s for s in out["steps"] if s["step"] == "login")
    budget = 2 + int(login_step["actions"]) + 1  # launch(1) + pre_dismiss(1) + login + 1st switch action
    p_data = ws.root / "policy.json"
    from vpdtest.util import read_json
    pol = read_json(p_data)
    pol["max_actions_per_run"] = budget
    write_json(p_data, pol)

    orig_send = Dispatcher.send
    counts = {"sent": 0, "rejected": 0}

    def spy_send(self, op, *args, preconditions=None, att=None, tap=None, transient=None):
        res = orig_send(self, op, *args, preconditions=preconditions, att=att, tap=tap, transient=transient)
        if op != "clear_text" and res.sent is not False:
            counts["sent"] += 1
        if att and att.get("status") == "budget_exhausted":
            counts["rejected"] += 1
        return res

    monkeypatch.setattr(Dispatcher, "send", spy_send)
    cli.main(["--workspace", str(ws.root), "enter-vpd", "--app", "qiankun_hm", "--device", spec,
              "--vin-tail", "000228", "--authorize", "account_state", "vehicle_selection"])
    out2 = json.loads(capsys.readouterr().out)
    assert any(s["step"] == "login" and s["status"] == "logged_in" for s in out2["steps"]), out2
    sw_step = next(s for s in out2["steps"] if s["step"] == "switch_vehicle")
    assert sw_step["status"] == "blocked", out2
    assert any(s.get("status") == "budget_exhausted" for s in out2.get("switch_vehicle", {}).get("steps", [])), out2
    assert "budget_exhausted" in out2.get("reason", ""), out2
    assert counts["sent"] <= budget
    assert counts["rejected"] >= 1
    assert out2["actions"] == counts["sent"]
    assert out2["status"] != "ready"


def test_enter_vpd_stops_for_login_when_logged_out_without_account_state(ws, tmp_path, capsys, monkeypatch):
    from vpdtest.vpd_nav import enter_vpd_app

    monkeypatch.setenv("VPD_SECRET_QIANKUN_PHONE", "13900008888")
    monkeypatch.setenv("VPD_SECRET_QIANKUN_PASSWORD", "SyntheticPwd888")
    spec_auto = _nav_world(tmp_path / "auto", start="logged_out")
    rc = cli.main(["--workspace", str(ws.root), "enter-vpd", "--app", "qiankun_hm", "--device", spec_auto])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["status"] == "ready", out
    assert any(s.get("step") == "login" and s.get("status") == "logged_in" for s in out["steps"])

    spec_optout = _nav_world(tmp_path / "optout", start="logged_out")
    app = ws.app("qiankun_hm")
    res_optout = enter_vpd_app(ws, app, ws.device(spec_optout), auto_login=False)
    assert res_optout["status"] == "login_required" and res_optout["action_required"] is True
    assert not any(s.get("step") == "login" for s in res_optout.get("steps") or [])
    assert "显式禁用了自动登录" in res_optout["reason"]
    assert "--authorize account_state" not in res_optout["reason"]


def test_enter_vpd_terminal_states_pre_and_post_tap(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import enter_vpd_app

    # 1) Already on ADS/VPD view with 定位权限未开启 -> immediately reports without switching away (0 actions)
    spec_pre = _nav_world(tmp_path, start="vpd_location_off")
    app = ws.app("qiankun_hm")
    dev_pre = ws.device(spec_pre)
    dev_pre.launch(app.bundle, app.ability)
    res_pre = enter_vpd_app(ws, app, dev_pre)
    assert res_pre["status"] == "location_permission_required" and res_pre["action_required"] is True
    assert res_pre["actions"] == 0

    # 2) When starting on previous vehicle's vpd_load_failed WITH --vin-tail 000228, defer availability checks until after switch
    spec_switch_from_lf = _nav_world(tmp_path, start="vpd_load_failed", post_vin_screen="car_tab_k89")
    res_sw_lf = enter_vpd_app(ws, app, ws.device(spec_switch_from_lf), vin_tail="000228",
                              authorize=["vehicle_selection"])
    assert res_sw_lf["status"] == "ready"
    assert any(s.get("step") == "switch_vehicle" and s.get("current_vehicle") == "问界K89" for s in res_sw_lf["steps"])

    # 3) Post-tap safe_code / load_failed / benign_dialog / location_off / charging_only
    for target_scr, expected_st, expected_req in [
        ("safe_code", "safe_code_required", True),
        ("vpd_load_failed", "load_failed", False),
        ("vpd_location_off", "location_permission_required", True),
        ("vpd_charging_only", "vpd_unavailable", False),
    ]:
        spec = _nav_world(tmp_path, start="car_tab", ads_target=target_scr)
        res = enter_vpd_app(ws, app, ws.device(spec))
        assert res["status"] == expected_st and res["action_required"] is expected_req

    spec_dlg = _nav_world(tmp_path, start="car_tab", ads_target="vpd_dialog")
    res_dlg = enter_vpd_app(ws, app, ws.device(spec_dlg))
    assert res_dlg["status"] == "ready"
    assert any(s["step"].startswith("post_dismiss_") for s in res_dlg["steps"])

    # 4) Budget exhausted while dismissing post-ADS dialog
    orig_send = Dispatcher.send
    def fail_dismiss(self, op, *args, preconditions=None, att=None, tap=None, transient=None):
        if att and str(att.get("step_id", "")).startswith("ev_post_dismiss_"):
            att["status"] = "budget_exhausted"
            return DeviceResult(op, False, False, "budget_exhausted", "budget exhausted")
        return orig_send(self, op, *args, preconditions=preconditions, att=att, tap=tap, transient=transient)

    monkeypatch.setattr(Dispatcher, "send", fail_dismiss)
    res_bud = enter_vpd_app(ws, app, ws.device(spec_dlg))
    assert res_bud["status"] == "blocked" and res_bud["action_required"] is True


def test_switch_vehicle_navigates_to_car_tab_even_when_ads_tab_visible_and_handles_car_tab_timeout(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import switch_vehicle_app
    spec = _nav_world(tmp_path, start="other_tab_with_ads", post_vin_screen="car_tab_k89")
    res = switch_vehicle_app(ws, ws.app("qiankun_hm"), ws.device(spec), vin_tail="000228",
                             authorize=["vehicle_selection"])
    assert res["status"] == "switched", res
    assert res["current_vehicle"] == "问界K89"
    assert any(s.get("step", "").startswith("tap_car_tab_") for s in res["steps"])

    # If 爱车 tab never opens car_tab within timeout_s, _ensure_car_tab stops with terminal timeout
    from vpdtest.util import read_json
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["other_tab_with_ads"]["root"]["children"][1]["children"][1]["go"] = "other_tab_with_ads"
    write_json(p, w)
    res_to = switch_vehicle_app(ws, ws.app("qiankun_hm"), ws.device(spec), vin_tail="000228",
                                authorize=["vehicle_selection"], timeout_s=0.1)
    assert res_to["status"] == "timeout" and res_to["action_required"] is True

    # If 爱车 tab tap opens sms_verify even as timeout expires -> sms_required (not timeout)
    import vpdtest.vpd_nav as vpd_nav_mod
    w["screens"]["other_tab_with_ads"]["root"]["children"][1]["children"][1]["go"] = "sms_verify"
    write_json(p, w)
    now = [0.0]
    monkeypatch.setattr(vpd_nav_mod.time, "monotonic", lambda: now[0])
    app = ws.app("qiankun_hm")
    dev_sms = ws.device(spec)
    dev_sms.launch(app.bundle, app.ability)
    res_sms = switch_vehicle_app(
        ws, app, dev_sms, vin_tail="000228",
        authorize=["vehicle_selection"], timeout_s=1.0,
        sleep=lambda _: now.__setitem__(0, now[0] + 10.0),
    )
    assert now[0] >= 10.0
    assert res_sms["status"] == "sms_required" and res_sms["action_required"] is True


def test_switch_vehicle_bottom_start_normalizes_to_top_and_verifies_rollback_card(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import switch_vehicle_app
    from vpdtest.util import read_json

    # 1) Already open on bottom page with 000228, duplicate 000228 on top page -> must normalize to top and return ambiguous
    spec = _nav_world(tmp_path, start="veh_list_p2", post_vin_screen="car_tab_k89")
    app = ws.app("qiankun_hm")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["veh_list_p2"] = {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
        {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
        {"t": "Row", "click": True, "go": "car_tab_k89", "b": [40, 420, 1200, 520], "children": [
            {"t": "Text", "text": "赛力斯M9", "b": [60, 425, 400, 460]},
            {"t": "Text", "text": "车架号 000228(后六位)", "b": [60, 465, 700, 510]},
        ]},
    ]}}
    write_json(p, w)

    orig_swipe = ReplayDevice.swipe
    def swipe_two_pages(d, x1, y1, x2, y2, speed=2000):
        if y1 < y2 and d.current_screen() == "veh_list_p2":
            d.state["stack"][-1] = "veh_list"
        elif y1 > y2 and d.current_screen() == "veh_list":
            d.state["stack"][-1] = "veh_list_p2"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_two_pages)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res_dup = switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"], verify_unique=True)
    assert res_dup["status"] == "ambiguous", res_dup

    # 2) Rollback sees a different card with same VIN -> return ambiguous without tapping
    w["screens"]["veh_list_p2"] = {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
        {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
        {"t": "Text", "text": "车架号 777888(后六位)", "b": [60, 320, 700, 380]},
    ]}}
    w["screens"]["veh_list_changed"] = {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
        {"t": "Text", "text": "我的车辆", "b": [40, 120, 320, 180]},
        {"t": "Row", "click": True, "go": "car_tab_m9_pro", "b": [40, 420, 1200, 520], "children": [
            {"t": "Text", "text": "问界M9 Pro", "b": [60, 425, 400, 460]},
            {"t": "Text", "text": "车架号 000228(后6位)", "b": [60, 465, 700, 510]},
        ]},
    ]}}
    write_json(p, w)

    def swipe_changed_on_back(d, x1, y1, x2, y2, speed=2000):
        if y1 > y2 and d.current_screen() == "veh_list":
            d.state["stack"][-1] = "veh_list_p2"
        elif y1 < y2 and d.current_screen() == "veh_list_p2":
            d.state["stack"][-1] = "veh_list_changed"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    # Reuse edited file path
    monkeypatch.setattr(ReplayDevice, "swipe", swipe_changed_on_back)
    dev2 = ws.device("replay:" + p)
    dev2.state["stack"] = ["veh_list"]
    dev2.state["foreground"] = app.bundle
    dev2.state["alive"] = True
    res_rb = switch_vehicle_app(ws, app, dev2, vin_tail="000228", authorize=["vehicle_selection"], verify_unique=True)
    assert res_rb["status"] == "ambiguous", res_rb
    assert not any(s.get("step") == "select_vin" for s in res_rb["steps"])


def test_switch_vehicle_swipe_revealing_challenge_stops_immediately(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import switch_vehicle_app

    spec = _nav_world(tmp_path, start="veh_list", scrolled_vin=True, post_vin_screen="car_tab_k89")
    app = ws.app("qiankun_hm")
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)

    orig_swipe = ReplayDevice.swipe
    swipe_calls = {"n": 0}

    def swipe_to_sms(d, x1, y1, x2, y2, speed=2000):
        swipe_calls["n"] += 1
        d.state["stack"][-1] = "sms_verify"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_to_sms)
    res = switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"])
    assert res["status"] == "sms_required" and res["action_required"] is True, res
    assert swipe_calls["n"] == 1


def test_switch_vehicle_empty_selected_names_returns_unconfirmed(ws, tmp_path):
    from vpdtest.vpd_nav import switch_vehicle_app

    spec = _nav_world(tmp_path, start="car_tab", post_vin_screen="car_tab")
    res = switch_vehicle_app(ws, ws.app("qiankun_hm"), ws.device(spec), vin_tail="8", authorize=["vehicle_selection"])
    assert res["status"] == "unconfirmed" and res["action_required"] is True, res
    assert res.get("current_vehicle") == "问界M9"


def test_issue344_enter_vpd_blocks_nearby_charging_station_and_unknown_vpd_container(ws, tmp_path):
    """Issue #344: 2.0.4.102 附近充电站退化页须返回 vpd_unavailable；unknown 容器不得误判 already_subpage；合法子页不回归。"""
    from vpdtest.tree import UiTree
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import _vpd_subpage_state, enter_vpd_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="vpd_nearby_charging")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["vpd_nearby_charging"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 95, 1008, 2000], "children": [
                {"t": "Text", "text": "200m", "b": [40, 120, 140, 170]},
                {"t": "Text", "text": "回自车", "b": [40, 180, 160, 230]},
                {"t": "Text", "text": "充电", "b": [40, 1300, 140, 1350]},
                {"t": "Text", "text": "附近充电站", "b": [40, 1380, 260, 1430]},
                {"t": "Text", "text": "充电站", "b": [40, 1450, 180, 1500]},
                {"t": "Text", "text": "扫码充电", "b": [200, 1450, 380, 1500]},
                {"t": "Text", "text": "ADS旅程", "b": [40, 1700, 200, 1750]},
                {"t": "Text", "text": "行程轨迹", "b": [220, 1700, 380, 1750]},
            ]},
        ]}
    }
    w["screens"]["vpd_unknown_container"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 95, 1008, 2000], "children": [
                {"t": "Text", "text": "ADS旅程", "b": [40, 1700, 200, 1750]},
                {"t": "Text", "text": "行程轨迹", "b": [220, 1700, 380, 1750]},
            ]},
        ]}
    }
    w["screens"]["vpd_valid_route_result"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 95, 1008, 2000], "children": [
                {"t": "Text", "text": "开始", "b": [600, 1600, 900, 1700]},
            ]},
        ]}
    }
    w["screens"]["vpd_search_poi"] = {
        "root": {"t": "RelativeContainer", "id": "SearchPoiPage", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Search", "id": "search_input", "b": [40, 80, 960, 180], "children": [
                {"t": "SearchField", "id": "__SearchField__search_input", "b": [50, 90, 940, 170], "click": True},
            ]},
        ]}
    }
    write_json(p, w)

    # 1) Pre-check: VPD_HOME_VIEW + unknown + 附近充电站/扫码充电 -> vpd_unavailable (0 actions)
    dev_pre = ws.device(spec)
    dev_pre.launch(app.bundle, app.ability)
    res_pre = enter_vpd_app(ws, app, dev_pre)
    assert res_pre["status"] == "vpd_unavailable", res_pre
    assert res_pre["action_required"] is False
    assert res_pre["actions"] == 0

    # 2) Post-tap ADS landing on 附近充电站 -> vpd_unavailable
    spec_post = _nav_world(tmp_path, start="car_tab", ads_target="vpd_nearby_charging")
    p_post = spec_post.split("replay:", 1)[1]
    w_post = read_json(p_post)
    w_post["screens"]["vpd_nearby_charging"] = w["screens"]["vpd_nearby_charging"]
    write_json(p_post, w_post)
    res_post = enter_vpd_app(ws, app, ws.device(spec_post))
    assert res_post["status"] == "vpd_unavailable", res_post
    assert res_post["action_required"] is False

    # 3) VPD_HOME_VIEW + unknown (no charging text, no valid subpage) -> must NOT return ready/already_subpage
    dev_unk = ws.device(spec)
    dev_unk.launch(app.bundle, app.ability)
    dev_unk.state["stack"] = ["vpd_unknown_container"]
    res_unk = enter_vpd_app(ws, app, dev_unk, timeout_s=0.1)
    assert res_unk["status"] != "ready", res_unk
    assert res_unk.get("method") != "already_subpage", res_unk

    # Direct unit check: None / "" / "unknown" page.state on VPD_HOME_VIEW all return None
    raw_unk_tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1008,2232]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,2000]"},
            "children": [{"attributes": {"type": "Text", "text": "ADS旅程", "bounds": "[40,1700][200,1750]"}}],
        }],
    })
    for bad_obs in ({}, {"page": None}, {"page": {}}, {"page": {"state": ""}}, {"page": {"state": "unknown"}}):
        assert _vpd_subpage_state(app, bad_obs, raw_unk_tree) is None

    # 4) Valid registered VPD subpage (qk_route_result) -> ready / already_subpage preserved
    dev_sub = ws.device(spec)
    dev_sub.launch(app.bundle, app.ability)
    dev_sub.state["stack"] = ["vpd_valid_route_result"]
    res_sub = enter_vpd_app(ws, app, dev_sub)
    assert res_sub["status"] == "ready" and res_sub["method"] == "already_subpage", res_sub
    assert res_sub["subpage"] == "qk_route_result"
    assert res_sub["actions"] == 0

    # 5) SearchPoiPage -> ready / already_subpage preserved
    dev_poi = ws.device(spec)
    dev_poi.launch(app.bundle, app.ability)
    dev_poi.state["stack"] = ["vpd_search_poi"]
    res_poi = enter_vpd_app(ws, app, dev_poi)
    assert res_poi["status"] == "ready" and res_poi["method"] == "already_subpage", res_poi
    assert res_poi["actions"] == 0


def test_issue344_structural_degraded_gate_handles_park_skeleton_long_station_and_loading(ws, tmp_path):
    """Issue #344 comment-3: 园区卡骨架退化态与长串充电站名均应返回 vpd_unavailable（非 timeout），加载/空白帧不误判。"""
    from vpdtest.tree import UiTree
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import _vpd_blocker, enter_vpd_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="car_tab", ads_target="vpd_park_skeleton")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["vpd_park_skeleton"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 95, 1008, 1996], "children": [
                {"t": "Text", "text": "搜索", "b": [40, 1200, 160, 1260]},
                {"t": "Text", "text": "收藏及常去", "b": [40, 1300, 260, 1360]},
                {"t": "Text", "text": "收藏夹", "b": [40, 1400, 180, 1460]},
                {"t": "Text", "text": "充电", "b": [40, 1500, 140, 1560]},
                {"t": "Text", "text": "洗车", "b": [180, 1500, 280, 1560]},
            ]},
        ]}
    }
    w["screens"]["vpd_long_station_card"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 95, 1008, 1996], "children": [
                {"t": "Text", "text": "200m", "b": [40, 120, 140, 170]},
                {"t": "Text", "text": "充电", "b": [40, 1300, 140, 1350]},
                {"t": "Text", "text": "示例超充（园区外重卡充电站）", "b": [40, 1380, 620, 1430]},
                {"t": "Text", "text": "停泊位置", "b": [40, 1500, 220, 1550]},
                {"t": "Text", "text": "俯视", "b": [260, 1500, 360, 1550]},
            ]},
        ]}
    }
    write_json(p, w)

    # 1) Park-card skeleton (post-tap ADS) -> vpd_unavailable (not timeout), with structural reason
    res_skel_post = enter_vpd_app(ws, app, ws.device(spec))
    assert res_skel_post["status"] == "vpd_unavailable", res_skel_post
    assert res_skel_post["action_required"] is False
    assert "园区卡骨架" in res_skel_post["reason"]

    # 2) Park-card skeleton (pre-check) -> vpd_unavailable in 0 actions
    dev_skel_pre = ws.device(spec)
    dev_skel_pre.launch(app.bundle, app.ability)
    dev_skel_pre.state["stack"] = ["vpd_park_skeleton"]
    res_skel_pre = enter_vpd_app(ws, app, dev_skel_pre)
    assert res_skel_pre["status"] == "vpd_unavailable" and res_skel_pre["actions"] == 0, res_skel_pre

    # 3) Long station name containing 充电站 + 停泊位置 + 俯视 (no standalone 充电站/充电服务/扫码充电) -> vpd_unavailable
    dev_long = ws.device(spec)
    dev_long.launch(app.bundle, app.ability)
    dev_long.state["stack"] = ["vpd_long_station_card"]
    res_long = enter_vpd_app(ws, app, dev_long)
    assert res_long["status"] == "vpd_unavailable" and res_long["actions"] == 0, res_long
    assert "充电站/充电服务卡片" in res_long["reason"]

    # 4) Loading, blank VPD_HOME_VIEW (with sibling tab / hidden subtree / description-only loading) must NOT trigger vpd_unavailable
    for root_children in (
        [{"attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,1996]"},
          "children": [{"attributes": {"type": "Text", "text": "加载中...", "bounds": "[40,120][200,170]"}}]}],
        [{"attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,1996]"},
          "children": [{"attributes": {"type": "Text", "text": "", "description": "加载中...", "bounds": "[40,120][200,170]"}}]}],
        [{"attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,1996]"},
          "children": [{"attributes": {"type": "Column", "visible": "false", "bounds": "[0,95][1008,1996]"},
                        "children": [{"attributes": {"type": "Text", "text": "充电站", "bounds": "[40,120][200,170]"}}]}]}],
        [{"attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,1996]"}, "children": []}],
        [
            {"attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,1996]"}, "children": []},
            {"attributes": {"type": "Row", "bounds": "[0,2000][1008,2232]"}, "children": [
                {"attributes": {"type": "Text", "text": "ADS", "bounds": "[100,2050][220,2130]"}},
                {"attributes": {"type": "Text", "text": "爱车", "bounds": "[400,2050][520,2130]"}},
            ]},
        ],
    ):
        tree = UiTree({"attributes": {"type": "root", "bounds": "[0,0][1008,2232]"}, "children": root_children})
        assert _vpd_blocker(app, {"page": {"state": "unknown"}}, tree, allow_charging_only=True) is None


def test_issue353_switch_vehicle_list_item_scope_and_clipped_rollback(ws, tmp_path, monkeypatch):
    """Issue #353: 卡片贴顶/外层 List clickable 时 row_card_texts 须锁定内层 ListItem，回滚与跨帧不误报 ambiguous。"""
    from vpdtest.capability_runtime import row_card_texts
    from vpdtest.tree import UiTree
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import switch_vehicle_app

    # 1) Direct unit check: outer List clickable=true, inner ListItem clickable=false -> must NOT bleed sibling cards
    tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1008,2232]"},
        "children": [{
            "attributes": {"type": "List", "clickable": "true", "bounds": "[0,200][1008,1900]"},
            "children": [
                {"attributes": {"type": "ListItem", "clickable": "false", "bounds": "[0,255][1008,357]"},
                 "children": [
                     {"attributes": {"type": "Text", "text": "车架号 S00133(后六位)", "bounds": "[94,255][453,277]"}},
                 ]},
                {"attributes": {"type": "ListItem", "clickable": "true", "bounds": "[0,379][1008,713]"},
                 "children": [
                     {"attributes": {"type": "Text", "text": "问界F1L", "bounds": "[94,400][300,450]"}},
                     {"attributes": {"type": "Text", "text": "车架号 279452(后六位)", "bounds": "[94,460][453,500]"}},
                 ]},
            ],
        }],
    })
    hit = tree.find_text("车架号 S00133(后六位)", exact=True)[0]
    assert row_card_texts(tree, hit) == ("车架号 S00133(后六位)",)

    # 2) End-to-end switch_vehicle: full ListItem on page 1 -> scroll to page 2 -> rollback lands on top-clipped ListItem
    # inside clickable outer List (missing 问界 F3 text due to top-edge clip) -> must switch cleanly (NOT ambiguous)
    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="veh_list_full", post_vin_screen="car_tab_f3")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["car_tab_f3"] = _car_screen("问界 F3")
    w["screens"]["veh_list_full"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": True, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "go": "car_tab_f3", "b": [0, 255, 1008, 357], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 260, 300, 290]},
                    {"t": "Text", "text": "被授权的车辆", "b": [94, 295, 320, 320]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 325, 453, 350]},
                ]},
                {"t": "ListItem", "click": True, "b": [0, 379, 1008, 713], "children": [
                    {"t": "Text", "text": "问界F1L", "b": [94, 400, 300, 440]},
                    {"t": "Text", "text": "车架号 279452(后六位)", "b": [94, 460, 453, 500]},
                ]},
            ]},
        ]}
    }
    w["screens"]["veh_list_p2"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": True, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "b": [0, 300, 1008, 600], "children": [
                    {"t": "Text", "text": "智界 V9", "b": [94, 320, 300, 360]},
                    {"t": "Text", "text": "车架号 999888(后六位)", "b": [94, 380, 453, 420]},
                ]},
            ]},
        ]}
    }
    w["screens"]["veh_list_clipped"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": True, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "go": "car_tab_f3", "b": [0, 255, 1008, 357], "children": [
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 255, 453, 277]},
                ]},
                {"t": "ListItem", "click": True, "b": [0, 379, 1008, 713], "children": [
                    {"t": "Text", "text": "问界F1L", "b": [94, 400, 300, 440]},
                    {"t": "Text", "text": "车架号 279452(后六位)", "b": [94, 460, 453, 500]},
                ]},
            ]},
        ]}
    }
    write_json(p, w)

    orig_swipe = ReplayDevice.swipe

    def swipe_clipped_flow(d, x1, y1, x2, y2, speed=2000):
        cur = d.current_screen()
        if y1 > y2 and cur == "veh_list_full":
            d.state["stack"][-1] = "veh_list_p2"
        elif y1 < y2 and cur == "veh_list_p2":
            d.state["stack"][-1] = "veh_list_clipped"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_clipped_flow)
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = switch_vehicle_app(ws, app, dev, vin_tail="S00133", authorize=["vehicle_selection"], verify_unique=True)
    assert res["status"] == "switched", res
    assert res["current_vehicle"] == "问界 F3"

    # 3) Clipped card during initial scan -> full card revealed on rollback -> retains fuller card & confirms vehicle name
    def swipe_clipped_to_full(d, x1, y1, x2, y2, speed=2000):
        cur = d.current_screen()
        if y1 > y2 and cur == "veh_list_clipped":
            d.state["stack"][-1] = "veh_list_p2"
        elif y1 < y2 and cur == "veh_list_p2":
            d.state["stack"][-1] = "veh_list_full"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_clipped_to_full)
    dev_rev = ws.device(spec)
    dev_rev.launch(app.bundle, app.ability)
    dev_rev.state["stack"] = ["veh_list_clipped"]
    res_rev = switch_vehicle_app(ws, app, dev_rev, vin_tail="S00133", authorize=["vehicle_selection"], verify_unique=True)
    assert res_rev["status"] == "switched", res_rev
    assert res_rev["current_vehicle"] == "问界 F3"

    # 4) Non-edge mid-list card with same VIN tail and subset texts on next page -> must remain ambiguous
    w["screens"]["veh_list_mid_other"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": True, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "b": [0, 700, 1008, 950], "children": [
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 780, 453, 820]},
                ]},
            ]},
        ]}
    }
    write_json(p, w)

    def swipe_to_mid_other(d, x1, y1, x2, y2, speed=2000):
        if y1 > y2 and d.current_screen() == "veh_list_full":
            d.state["stack"][-1] = "veh_list_mid_other"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_to_mid_other)
    dev_dup = ws.device(spec)
    dev_dup.launch(app.bundle, app.ability)
    res_dup = switch_vehicle_app(ws, app, dev_dup, vin_tail="S00133", authorize=["vehicle_selection"], verify_unique=True)
    assert res_dup["status"] == "ambiguous", res_dup


def test_issue376_cross_page_identical_vin_card_fails_closed_and_upward_scroll_succeeds(ws, tmp_path, monkeypatch):
    """#376: 跨页出现同文案同尾号第二张车卡（y 下移）须返回 ambiguous；单卡正常上滑仍返回 switched。"""
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import switch_vehicle_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="veh_list_p1", post_vin_screen="car_tab_f3")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["car_tab_f3"] = _car_screen("问界 F3")
    w["screens"]["veh_list_p1"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": True, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "go": "car_tab_f3", "b": [0, 260, 1008, 500], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 280, 300, 320]},
                    {"t": "Text", "text": "被授权的车辆", "b": [94, 325, 320, 360]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 365, 453, 410]},
                ]},
            ]},
        ]}
    }
    w["screens"]["veh_list_p2_dup"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": True, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "go": "car_tab_f3", "b": [0, 1180, 1008, 1420], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 1200, 300, 1240]},
                    {"t": "Text", "text": "被授权的车辆", "b": [94, 1245, 320, 1280]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 1285, 453, 1330]},
                ]},
            ]},
        ]}
    }
    w["screens"]["veh_list_p2_up"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": True, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "go": "car_tab_f3", "b": [0, 210, 1008, 360], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 215, 300, 245]},
                    {"t": "Text", "text": "被授权的车辆", "b": [94, 250, 320, 280]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 285, 453, 325]},
                ]},
            ]},
        ]}
    }
    write_json(p, w)

    orig_swipe = ReplayDevice.swipe

    def swipe_to_dup(d, x1, y1, x2, y2, speed=2000):
        if y1 > y2 and d.current_screen() == "veh_list_p1":
            d.state["stack"][-1] = "veh_list_p2_dup"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_to_dup)
    dev_dup = ws.device(spec)
    dev_dup.launch(app.bundle, app.ability)
    res_dup = switch_vehicle_app(ws, app, dev_dup, vin_tail="S00133", authorize=["vehicle_selection"], verify_unique=True)
    assert res_dup["status"] == "ambiguous", res_dup

    def swipe_up_same_card(d, x1, y1, x2, y2, speed=2000):
        cur = d.current_screen()
        if y1 > y2 and cur == "veh_list_p1":
            d.state["stack"][-1] = "veh_list_p2_up"
        elif y1 < y2 and cur == "veh_list_p2_up":
            d.state["stack"][-1] = "veh_list_p1"
        return orig_swipe(d, x1, y1, x2, y2, speed=speed)

    monkeypatch.setattr(ReplayDevice, "swipe", swipe_up_same_card)
    dev_ok = ws.device(spec)
    dev_ok.launch(app.bundle, app.ability)
    res_ok = switch_vehicle_app(ws, app, dev_ok, vin_tail="S00133", authorize=["vehicle_selection"], verify_unique=True)
    assert res_ok["status"] == "switched", res_ok
    assert res_ok["current_vehicle"] == "问界 F3"


def test_issue377_search_back_precision_and_enter_vpd_ensure_home(ws, tmp_path, monkeypatch, capsys):
    """#377: qk_search_back 精确命中左侧返回箭头；enter_vpd_app ensure_home=True 退出 SearchPoiPage，默认保持 already_subpage。"""
    from pathlib import Path
    from vpdtest.locate import resolve
    from vpdtest.tree import UiTree
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import enter_vpd_app

    app = ws.app("qiankun_hm")
    s293 = read_json(Path(__file__).parent / "fixtures" / "qiankun_search_s293.json")
    real_tree = UiTree(s293["observations"]["obs-0046"]["root"])
    loc = resolve("qk_search_back", app.targets["qk_search_back"], real_tree, None, app.dir)
    assert loc["status"] == "found", loc
    hit = loc["attempts"][0]["node"]
    assert hit["type"] == "Image" and hit["bounds"] == [20, 158, 155, 293], hit

    spec = _nav_world(tmp_path, start="spot_search_overlay")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["spot_search_overlay"] = {
        "root": {
            "t": "RelativeContainer", "id": "SearchPoiPage", "b": [0, 0, 1320, 2848],
            "children": [
                {
                    "t": "__Common__", "id": "back_button", "b": [0, 132, 1320, 293],
                    "children": [
                        {"t": "Image", "click": True, "go": "vpd_home", "b": [20, 158, 155, 293]},
                        {"t": "Stack", "click": True, "b": [1165, 158, 1300, 293], "children": [
                            {"t": "Column", "b": [1195, 158, 1270, 293], "children": [
                                {"t": "Image", "click": True, "b": [1199, 164, 1267, 232]},
                                {"t": "Text", "text": "反馈", "b": [1195, 237, 1270, 281]},
                            ]},
                        ]},
                    ],
                },
                {"t": "Search", "id": "search_input", "b": [175, 158, 1145, 293], "children": [
                    {"t": "SearchField", "id": "__SearchField__search_input", "click": True, "b": [296, 158, 1037, 293]},
                ]},
            ],
        }
    }
    write_json(p, w)

    # Simulate real SearchPoiPage behavior where system Back key only dismisses IME without popping overlay
    monkeypatch.setattr(ReplayDevice, "key", lambda d, name: d._res(f"key_{name}", raw="ime dismissed"))

    # 1) Default enter_vpd_app preserves already_subpage with 0 actions (#322 / #344 backward compat)
    dev_sub = ws.device(spec)
    dev_sub.launch(app.bundle, app.ability)
    res_sub = enter_vpd_app(ws, app, dev_sub)
    assert res_sub["status"] == "ready" and res_sub["method"] == "already_subpage" and res_sub["actions"] == 0

    # 2) ensure_home=True taps qk_search_back and returns to qk_vpd_home
    dev_home = ws.device(spec)
    dev_home.launch(app.bundle, app.ability)
    res_home = enter_vpd_app(ws, app, dev_home, ensure_home=True)
    assert res_home["status"] == "ready" and res_home["method"] == "returned_home", res_home
    assert dev_home.current_screen() == "vpd_home"

    # 3) CLI --ensure-home works cleanly
    rc = cli.main(["--workspace", str(ws.root), "enter-vpd", "--app", "qiankun_hm", "--device", spec, "--ensure-home"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["status"] == "ready" and out["method"] == "returned_home", out


def test_issue376_switch_vehicle_rejects_multi_vin_receiver_zero_taps(ws, tmp_path, monkeypatch):
    """#376 缺陷3：外层 clickable 容器或单 ListItem 含多个车架号时，禁止点击并在 0 次 tap 内 fail-closed 返回 ambiguous。"""
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import switch_vehicle_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path / "multi_recv", start="veh_list_outer_click")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["veh_list_outer_click"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": True, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": False, "b": [0, 255, 1008, 357], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 260, 300, 290]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 315, 453, 350]},
                ]},
                {"t": "ListItem", "click": False, "b": [0, 379, 1008, 713], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 400, 300, 440]},
                    {"t": "Text", "text": "车架号 279452(后六位)", "b": [94, 460, 453, 500]},
                ]},
            ]},
        ]}
    }
    w["screens"]["veh_list_multi_vin_card"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": False, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "b": [0, 255, 1008, 713], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 260, 300, 290]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 315, 453, 350]},
                    {"t": "Text", "text": "车架号 279452(后六位)", "b": [94, 460, 453, 500]},
                ]},
            ]},
        ]}
    }
    write_json(p, w)

    tap_ops = []
    orig_send = Dispatcher.send

    def spy_send(self, op, *args, **kwargs):
        if op == "tap":
            tap_ops.append(op)
        return orig_send(self, op, *args, **kwargs)

    monkeypatch.setattr(Dispatcher, "send", spy_send)

    # A) Outer clickable List covers two non-clickable ListItems -> ambiguous with 0 taps
    dev_a = ws.device(spec)
    dev_a.launch(app.bundle, app.ability)
    res_a = switch_vehicle_app(ws, app, dev_a, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res_a["status"] == "ambiguous" and res_a["action_required"] is False, res_a
    assert tap_ops == []

    # B) Single ListItem contains multiple VIN labels -> ambiguous with 0 taps
    dev_b = ws.device(spec)
    dev_b.launch(app.bundle, app.ability)
    dev_b.state["stack"] = ["veh_list_multi_vin_card"]
    res_b = switch_vehicle_app(ws, app, dev_b, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res_b["status"] == "ambiguous" and res_b["action_required"] is False, res_b
    assert tap_ops == []


def test_issue376_switch_vehicle_duplicate_model_name_vin_reverify(ws, tmp_path, monkeypatch):
    """#376 缺陷3：同名车型（如两辆「问界 F3」）回到爱车页后须重开列表回读顶部卡片 VIN，校验通过放行、错车 fail-closed。"""
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import switch_vehicle_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path / "dup_model", start="veh_list_dup_ok")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)

    def _car_f3_screen(veh_list_target: str):
        scr = _car_screen("问界 F3")
        scr["root"]["children"][1]["children"][0]["children"][0]["children"][0]["go"] = veh_list_target
        return scr

    w["screens"]["car_tab_f3_ok"] = _car_f3_screen("veh_list_after_ok")
    w["screens"]["car_tab_f3_bad"] = _car_f3_screen("veh_list_after_bad")
    w["screens"]["veh_list_dup_ok"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": False, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "go": "car_tab_f3_ok", "b": [0, 255, 1008, 450], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 260, 300, 300]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 340, 453, 390]},
                ]},
                {"t": "ListItem", "click": True, "go": "car_tab_f3_bad", "b": [0, 480, 1008, 680], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 490, 300, 530]},
                    {"t": "Text", "text": "车架号 279452(后六位)", "b": [94, 570, 453, 620]},
                ]},
            ]},
        ]}
    }
    w["screens"]["veh_list_dup_bad"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": False, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "go": "car_tab_f3_bad", "b": [0, 255, 1008, 450], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 260, 300, 300]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 340, 453, 390]},
                ]},
                {"t": "ListItem", "click": True, "go": "car_tab_f3_bad", "b": [0, 480, 1008, 680], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 490, 300, 530]},
                    {"t": "Text", "text": "车架号 279452(后六位)", "b": [94, 570, 453, 620]},
                ]},
            ]},
        ]}
    }
    w["screens"]["veh_list_after_ok"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": False, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "b": [0, 255, 1008, 450], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 260, 300, 300]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 340, 453, 390]},
                ]},
                {"t": "ListItem", "click": True, "b": [0, 480, 1008, 680], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 490, 300, 530]},
                    {"t": "Text", "text": "车架号 279452(后六位)", "b": [94, 570, 453, 620]},
                ]},
            ]},
        ]}
    }
    w["screens"]["veh_list_after_bad"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
            {"t": "List", "click": False, "b": [0, 200, 1008, 1900], "children": [
                {"t": "ListItem", "click": True, "b": [0, 255, 1008, 450], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 260, 300, 300]},
                    {"t": "Text", "text": "车架号 279452(后六位)", "b": [94, 340, 453, 390]},
                ]},
                {"t": "ListItem", "click": True, "b": [0, 480, 1008, 680], "children": [
                    {"t": "Text", "text": "问界 F3", "b": [94, 490, 300, 530]},
                    {"t": "Text", "text": "车架号 S00133(后六位)", "b": [94, 570, 453, 620]},
                ]},
            ]},
        ]}
    }
    write_json(p, w)

    # A) Top card in re-opened list matches S00133 -> backs out cleanly & returns switched + vin_reverified=True
    dev_ok = ws.device(spec)
    dev_ok.launch(app.bundle, app.ability)
    res_ok = switch_vehicle_app(ws, app, dev_ok, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res_ok["status"] == "switched" and res_ok["current_vehicle"] == "问界 F3", res_ok
    assert res_ok.get("vin_reverified") is True
    assert res_ok.get("reverified_top_vin") == "车架号 S00133(后六位)"
    assert dev_ok.current_screen() == "car_tab_f3_ok"

    # B) Top card in re-opened list is neighbor VIN 279452 -> fail-closed unconfirmed
    dev_bad = ws.device(spec)
    dev_bad.launch(app.bundle, app.ability)
    dev_bad.state["stack"] = ["veh_list_dup_bad"]
    res_bad = switch_vehicle_app(ws, app, dev_bad, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res_bad["status"] == "unconfirmed" and res_bad["action_required"] is True, res_bad
    assert res_bad.get("vin_reverified") is False
    assert "279452" in res_bad["reason"]

    # C) VIN confirmed on top card, but Back is swallowed -> blocked (never returns switched still on list)
    monkeypatch.setattr(ReplayDevice, "key", lambda d, name: d._res(f"key_{name}", raw="swallowed"))
    dev_swallow = ws.device(spec)
    dev_swallow.launch(app.bundle, app.ability)
    res_swallow = switch_vehicle_app(ws, app, dev_swallow, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res_swallow["status"] == "blocked" and res_swallow["action_required"] is True, res_swallow
    assert res_swallow.get("vin_reverified") is True
    assert dev_swallow.current_screen() == "veh_list_after_ok"


def test_issue352_vpd_blocker_excludes_description_only_loading_with_visible_text(ws):
    """#352：VPD_HOME_VIEW 同时含可见文本（如搜索/收藏及常去）与纯 description 加载控件时，禁止提前判 vpd_unavailable。"""
    from vpdtest.tree import UiTree
    from vpdtest.vpd_nav import _vpd_blocker

    app = ws.app("qiankun_hm")
    tree_vis = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1008,2232]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,1996]"},
            "children": [
                {"attributes": {"type": "Text", "text": "搜索", "bounds": "[40,1200][160,1260]"}},
                {"attributes": {"type": "Text", "text": "收藏及常去", "bounds": "[40,1300][260,1360]"}},
                {"attributes": {"type": "Image", "text": "", "description": "加载中...", "bounds": "[420,900][580,1060]"}},
            ],
        }],
    })
    assert _vpd_blocker(app, {"page": {"state": "unknown"}}, tree_vis, allow_charging_only=True) is None

    tree_hidden = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1008,2232]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,1996]"},
            "children": [
                {"attributes": {"type": "Text", "text": "搜索", "bounds": "[40,1200][160,1260]"}},
                {"attributes": {"type": "Text", "text": "收藏及常去", "bounds": "[40,1300][260,1360]"}},
                {"attributes": {"type": "Image", "text": "", "description": "加载中...", "visible": "false", "bounds": "[420,900][580,1060]"}},
            ],
        }],
    })
    blk = _vpd_blocker(app, {"page": {"state": "unknown"}}, tree_hidden, allow_charging_only=True)
    assert blk is not None and blk[0] == "vpd_unavailable", blk


def test_issue344_enter_vpd_two_poll_confirm_and_charging_forbid_text(ws, tmp_path, monkeypatch):
    """#344：qk_vpd_home 禁止 扫码充电/即插即充/加载中；park_name=None 需连续 2 帧确认，瞬态骨架后切充电卡判 vpd_unavailable。"""
    from vpdtest.tree import UiTree
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import enter_vpd_app

    app = ws.app("qiankun_hm")
    for forbidden in ("扫码充电", "即插即充", "加载中", "加载中..."):
        t_banner = UiTree({
            "attributes": {"type": "root", "bounds": "[0,0][1008,2232]"},
            "children": [
                {"attributes": {"type": "Text", "text": "泊车代驾", "bounds": "[480,1464][680,1525]"}},
                {"attributes": {"type": "Text", "text": "搜索", "bounds": "[216,1639][338,1710]"}},
                {"attributes": {"type": "Text", "text": forbidden, "bounds": "[216,1740][420,1800]"}},
            ],
        })
        assert app.states.identify(t_banner, app.bundle, True)["state"] != "qk_vpd_home"

        t_anchors = UiTree({
            "attributes": {"type": "root", "bounds": "[0,0][1008,2232]"},
            "children": [
                {"attributes": {"type": "Text", "text": "搜索", "bounds": "[216,1639][338,1710]"}},
                {"attributes": {"type": "Text", "text": "收藏及常去", "bounds": "[216,1739][500,1810]"}},
                {"attributes": {"type": "Text", "text": "停泊位置", "bounds": "[216,1839][500,1910]"}},
                {"attributes": {"type": "Text", "text": forbidden, "bounds": "[216,1939][420,2000]"}},
            ],
        })
        assert app.states.identify(t_anchors, app.bundle, True)["state"] != "qk_vpd_home"

    spec = _nav_world(tmp_path / "two_poll", start="car_tab", ads_target="vpd_transient_no_park")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["vpd_transient_no_park"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 95, 1008, 1996], "children": [
                {"t": "Text", "text": "搜索", "b": [216, 1639, 338, 1710]},
                {"t": "Text", "text": "收藏及常去", "b": [216, 1739, 500, 1810]},
                {"t": "Text", "text": "停泊位置", "b": [216, 1839, 500, 1910]},
            ]},
        ]}
    }
    w["screens"]["vpd_charging_settle"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 95, 1008, 1996], "children": [
                {"t": "Text", "text": "鲁桥路-道路停车位", "b": [60, 1420, 480, 1480]},
                {"t": "Text", "text": "充电", "b": [60, 1520, 160, 1580]},
                {"t": "Text", "text": "充电站", "b": [200, 1520, 320, 1580]},
                {"t": "Text", "text": "即插即充", "b": [60, 1620, 240, 1680]},
                {"t": "Text", "text": "扫码充电", "b": [280, 1620, 460, 1680]},
            ]},
        ]}
    }
    write_json(p, w)

    # A) Steady 2 consecutive polls on park_name=None qk_vpd_home -> ready
    dev_steady = ws.device(spec)
    res_steady = enter_vpd_app(ws, app, dev_steady)
    assert res_steady["status"] == "ready" and res_steady["method"] == "entered", res_steady
    assert "park_name" not in res_steady

    # B) Transient 1 frame on park_name=None qk_vpd_home then settles to charging card -> vpd_unavailable
    orig_dump_tree = ReplayDevice.dump_tree
    seen_transient = {"n": 0}

    def transient_to_charging(self, bundle: str, local_path):
        if self.current_screen() == "vpd_transient_no_park":
            seen_transient["n"] += 1
            if seen_transient["n"] >= 2:
                self.state["stack"][-1] = "vpd_charging_settle"
        return orig_dump_tree(self, bundle, local_path)

    monkeypatch.setattr(ReplayDevice, "dump_tree", transient_to_charging)
    dev_trans = ws.device(spec)
    res_trans = enter_vpd_app(ws, app, dev_trans)
    assert res_trans["status"] == "vpd_unavailable" and res_trans["action_required"] is False, res_trans
    assert "充电站/充电服务卡片" in res_trans["reason"]


def test_vpd_blocker_does_not_misclassify_qk_favorites_as_degraded(ws):
    from vpdtest.tree import UiTree
    from vpdtest.vpd_nav import _vpd_blocker, _vpd_subpage_state

    app = ws.app("qiankun_hm")
    tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1008,2232]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,95][1008,1996]"},
            "children": [
                {"attributes": {"type": "Text", "text": "收藏夹", "bounds": "[40,120][200,180]"}},
                {"attributes": {"type": "Text", "text": "金桥出口加工区", "bounds": "[40,260][400,320]"}},
                {"attributes": {"type": "Text", "text": "4号车位", "bounds": "[40,360][260,420]"}},
            ],
        }],
    })
    page = app.states.identify(tree, app.bundle, True)
    obs = {"page": page}
    assert page["state"] == "qk_favorites"
    assert _vpd_blocker(app, obs, tree, allow_charging_only=True) is None
    assert _vpd_subpage_state(app, obs, tree) == "qk_favorites"


def test_enter_vpd_recovers_from_qk_favorites_after_tap_ads(ws, tmp_path, monkeypatch):
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import enter_vpd_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path / "fav_recover", start="car_tab", vin_on_page="S00133", ads_target="qk_fav_retained")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["qk_fav_retained"] = {
        "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 95, 1008, 1996], "children": [
                {"t": "Text", "text": "收藏夹", "b": [40, 120, 200, 180]},
                {"t": "Text", "text": "金桥出口加工区", "b": [40, 260, 400, 320]},
                {"t": "Text", "text": "4号车位", "b": [40, 360, 260, 420]},
            ]},
        ]}
    }
    write_json(p, w)

    # A) Single back key transitions from retained qk_favorites back to qk_vpd_home
    orig_key = ReplayDevice.key
    back_calls_ok = []

    def back_to_home(self, keyname: str):
        back_calls_ok.append(keyname)
        if keyname == "back" and self.current_screen() == "qk_fav_retained":
            self.state["stack"][-1] = "vpd_home"
            return DeviceResult("key", True, True)
        return orig_key(self, keyname)

    monkeypatch.setattr(ReplayDevice, "key", back_to_home)
    dev_ok = ws.device(spec)
    res_ok = enter_vpd_app(ws, app, dev_ok, vin_tail="S00133", authorize=["vehicle_selection"], ensure_home=True)
    assert res_ok["status"] == "ready" and res_ok["method"] == "returned_home", res_ok
    assert res_ok.get("park_name") == "金桥出口加工区", res_ok
    assert "back" in back_calls_ok

    # B) Failure boundary: back never leaves qk_favorites -> blocked cleanly with bounded back attempts
    back_calls_stuck = []

    def back_stays_stuck(self, keyname: str):
        back_calls_stuck.append(keyname)
        if keyname == "back" and self.current_screen() == "qk_fav_retained":
            return DeviceResult("key", True, True)
        return orig_key(self, keyname)

    monkeypatch.setattr(ReplayDevice, "key", back_stays_stuck)
    dev_stuck = ws.device(spec)
    res_stuck = enter_vpd_app(ws, app, dev_stuck, vin_tail="S00133", authorize=["vehicle_selection"], ensure_home=True)
    assert res_stuck["status"] == "blocked", res_stuck
    assert res_stuck.get("subpage") == "qk_favorites", res_stuck
    assert res_stuck["action_required"] is True
    assert len(back_calls_stuck) <= 3


def test_enter_vpd_cold_start_stops_and_relaunches_warm_app_and_fails_closed(ws, tmp_path, monkeypatch):
    from vpdtest.vpd_nav import enter_vpd_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path / "cold_start", start="vpd_home")
    ops = []
    orig_stop = ReplayDevice.stop
    orig_launch = ReplayDevice.launch

    def rec_stop(self, bundle: str):
        ops.append(("stop", bundle))
        return orig_stop(self, bundle)

    def rec_launch(self, bundle: str, ability: str = ""):
        ops.append(("launch", bundle))
        return orig_launch(self, bundle, ability)

    monkeypatch.setattr(ReplayDevice, "stop", rec_stop)
    monkeypatch.setattr(ReplayDevice, "launch", rec_launch)
    dev = ws.device(spec)
    res = enter_vpd_app(ws, app, dev, cold_start=True)
    assert res["status"] == "ready", res
    assert [o[0] for o in ops[:2]] == ["stop", "launch"], ops
    assert any(s.get("step") == "cold_stop" and s.get("status") == "ok" for s in res.get("steps") or []), res

    def fail_stop(self, bundle: str):
        return DeviceResult("stop_app", True, False, "hdc_error", "force-stop failed")

    monkeypatch.setattr(ReplayDevice, "stop", fail_stop)
    dev_fail = ws.device(spec)
    res_fail = enter_vpd_app(ws, app, dev_fail, cold_start=True)
    assert res_fail["status"] == "indeterminate", res_fail
    assert res_fail["action_required"] is True
    assert any(s.get("step") == "cold_stop" and s.get("status") != "ok" for s in res_fail.get("steps") or []), res_fail


def test_vpd_ready_cold_start_param_validation_and_tc_qk_259_lint(ws):
    from vpdtest import cases as C
    from vpdtest.capability_runtime import validate_capability_spec
    from vpdtest.case_readiness import readiness
    from vpdtest.knowledge import KnowledgeStore

    app = ws.app("qiankun_hm")
    kn = KnowledgeStore(ws.root).snapshot()
    case = ws.load_case("TC-QK-259")
    assert case["requires_capabilities"][0].get("cold_start") is True
    issues = C.lint(case, app, kn, ws.policy())
    errors = [it for it in issues if it.get("level") == "error"]
    assert errors == [], issues
    rd = readiness(ws, ["TC-QK-259"])
    assert rd["summary"]["analysis_errors"] == 0
    assert rd["summary"]["inspection_errors"] == 0

    bad = validate_capability_spec({"capability": "vpd_ready", "cold_start": "yes"}, "qiankun_hm", "requires_capabilities[0]")
    assert any(it.get("field", "").endswith(".cold_start") for it in bad), bad


def test_vpd_blocker_recognizes_network_and_service_error_pages_without_blocking_car_tab_or_home(ws):
    from vpdtest.tree import UiTree
    from vpdtest.vpd_nav import _vpd_blocker

    app = ws.app("qiankun_hm")
    net_tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1828,2584]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,107][1828,2357]"},
            "children": [
                {"attributes": {"type": "Text", "text": "泊车代驾辅助", "bounds": "[40,180][420,240]"}},
                {"attributes": {"type": "Text", "text": "网络异常，请稍候重试", "bounds": "[40,320][520,380]"}},
            ],
        }],
    })
    blk = _vpd_blocker(app, {"page": {"state": "unknown"}}, net_tree, allow_charging_only=True)
    assert blk is not None and blk[0] == "network_error" and blk[2] is False, blk
    assert "网络异常，请稍候重试" in blk[1]
    assert _vpd_blocker(app, {"page": {"state": "unknown"}}, net_tree, allow_charging_only=False) is None

    net_loading = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1828,2584]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,107][1828,2357]"},
            "children": [
                {"attributes": {"type": "Text", "text": "正在加载...", "bounds": "[40,180][320,240]"}},
                {"attributes": {"type": "Text", "text": "网络异常，请稍候重试", "bounds": "[40,320][520,380]"}},
            ],
        }],
    })
    assert _vpd_blocker(app, {"page": {"state": "unknown"}}, net_loading, allow_charging_only=True) is None

    svc_tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1828,2584]"},
        "children": [
            {"attributes": {"type": "Text", "text": "服务异常，请重试", "bounds": "[40,320][520,380]"}},
        ],
    })
    svc_blk = _vpd_blocker(app, {"page": {"state": "unknown"}}, svc_tree, allow_charging_only=True)
    assert svc_blk is not None and svc_blk[0] == "load_failed" and svc_blk[2] is False, svc_blk

    car_toast = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1828,2584]"},
        "children": [
            {"attributes": {"type": "Text", "text": "爱车", "selected": "true", "bounds": "[550,2300][720,2400]"}},
            {"attributes": {"type": "Text", "text": "网络异常，请稍后重试", "bounds": "[40,320][520,380]"}},
        ],
    })
    car_page = app.states.identify(car_toast, app.bundle, True)
    assert car_page["state"] == "qk_car_tab"
    assert _vpd_blocker(app, {"page": car_page}, car_toast, allow_charging_only=True) is None

    home_toast = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1828,2584]"},
        "children": [
            {"attributes": {"type": "Text", "text": "泊车代驾", "bounds": "[40,180][280,240]"}},
            {"attributes": {"type": "Text", "text": "搜索", "bounds": "[40,260][180,320]"}},
            {"attributes": {"type": "Text", "text": "网络异常，请稍后重试", "bounds": "[40,340][520,400]"}},
        ],
    })
    home_page = app.states.identify(home_toast, app.bundle, True)
    assert home_page["state"] == "qk_vpd_home"
    assert _vpd_blocker(app, {"page": home_page}, home_toast, allow_charging_only=True) is None


def test_enter_vpd_reports_network_error_on_settled_ads_error_page(ws, tmp_path):
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import enter_vpd_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path / "net_err", start="car_tab", ads_target="ads_net_error")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["ads_net_error"] = {
        "root": {"t": "Column", "b": [0, 0, 1828, 2584], "children": [
            {"t": "Stack", "id": "VPD_HOME_VIEW", "b": [0, 107, 1828, 2357], "children": [
                {"t": "Text", "text": "泊车代驾辅助", "b": [40, 180, 420, 240]},
                {"t": "Text", "text": "网络异常，请稍候重试", "b": [40, 320, 520, 380]},
            ]},
        ]}
    }
    write_json(p, w)
    dev = ws.device(spec)
    res = enter_vpd_app(ws, app, dev)
    assert res["status"] == "network_error" and res["action_required"] is False, res
    assert "网络异常" in res["reason"]


def test_qiankun_landing_no_car_classifies_as_landing_tab_and_triggers_auto_login(ws, tmp_path, monkeypatch):
    from vpdtest.capability_runtime import classify_app_screen
    from vpdtest.tree import UiTree
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import enter_vpd_app

    app = ws.app("qiankun_hm")
    landing_tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1828,2584]"},
        "children": [
            {"attributes": {"type": "Text", "text": "推荐", "bounds": "[40,120][140,180]"}},
            {"attributes": {"type": "Text", "text": "社区", "bounds": "[40,2350][180,2450]"}},
            {"attributes": {"type": "Text", "text": "ADS", "bounds": "[380,2350][520,2450]"}},
            {"attributes": {"type": "Text", "text": "选车", "bounds": "[720,2350][860,2450]"}},
            {"attributes": {"type": "Text", "text": "商城", "bounds": "[1060,2350][1200,2450]"}},
            {"attributes": {"type": "Text", "text": "我的", "bounds": "[1400,2350][1540,2450]"}},
        ],
    })
    landing_page = app.states.identify(landing_tree, app.bundle, True)
    assert landing_page["state"] == "qk_landing_no_car"
    assert classify_app_screen(app, {"foreground": app.bundle, "page": landing_page}, landing_tree) == ("landing_tab", None)

    car_tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1828,2584]"},
        "children": [
            {"attributes": {"type": "Text", "text": "社区", "bounds": "[40,2350][180,2450]"}},
            {"attributes": {"type": "Text", "text": "ADS", "bounds": "[380,2350][520,2450]"}},
            {"attributes": {"type": "Text", "text": "爱车", "bounds": "[720,2350][860,2450]"}},
            {"attributes": {"type": "Text", "text": "我的", "bounds": "[1400,2350][1540,2450]"}},
        ],
    })
    car_page = app.states.identify(car_tree, app.bundle, True)
    assert classify_app_screen(app, {"foreground": app.bundle, "page": car_page}, car_tree) == ("logged_in", None)

    spec = _nav_world(tmp_path / "landing_login", start="landing_no_car")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["landing_no_car"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "推荐", "b": [40, 120, 140, 180]},
            {"t": "TabBar", "b": [0, 2600, 1320, 2760], "children": [
                {"t": "Text", "text": "社区", "b": [40, 2620, 180, 2720]},
                {"t": "Text", "text": "ADS", "b": [260, 2620, 400, 2720]},
                {"t": "Text", "text": "选车", "b": [500, 2620, 640, 2720]},
                {"t": "Text", "text": "商城", "b": [760, 2620, 900, 2720]},
                {"t": "Text", "text": "我的", "click": True, "go": "my_logged_out", "b": [1040, 2620, 1200, 2720]},
            ]},
        ]}
    }
    w["screens"]["my_logged_out"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "登录/注册", "click": True, "go": "password", "b": [80, 240, 380, 320]},
        ]}
    }
    write_json(p, w)

    # A) auto_login=False -> login_required without pressing back
    keys_no_auto = []
    orig_key = ReplayDevice.key

    def rec_key(self, keyname: str):
        keys_no_auto.append(keyname)
        return orig_key(self, keyname)

    monkeypatch.setattr(ReplayDevice, "key", rec_key)
    dev_no_auto = ws.device(spec)
    res_no_auto = enter_vpd_app(ws, app, dev_no_auto, auto_login=False)
    assert res_no_auto["status"] == "login_required", res_no_auto
    assert "back" not in keys_no_auto

    # B) auto_login=True -> tap_my_tab -> password login -> car_tab -> enter VPD ready
    ws.config["secrets"] = {"QIANKUN_PHONE": "13800000000", "QIANKUN_PASSWORD": "test-password"}
    dev_auto = ws.device(spec)
    res_auto = enter_vpd_app(ws, app, dev_auto, authorize=["account_state"])
    assert res_auto["status"] == "ready", res_auto
    assert any(s.get("step") == "login" and s.get("status") == "logged_in" for s in res_auto.get("steps") or []), res_auto
    ev_lines = (ws.runs_dir / res_auto["run"] / "events.jsonl").read_text(encoding="utf-8").splitlines()
    assert any(json.loads(line).get("step") == "login_tap_my_tab" for line in ev_lines), ev_lines

    # C) landing_tab persists after login_app returns logged_in -> blocked (possible unbound vehicle), no loop
    import vpdtest.vpd_nav as vpd_nav_mod
    calls = []

    def fake_login(*_args, **_kwargs):
        calls.append(1)
        return {"status": "logged_in", "method": "password", "actions": 1}

    monkeypatch.setattr(vpd_nav_mod, "login_app", fake_login)
    dev_persist = ws.device(spec)
    res_persist = enter_vpd_app(ws, app, dev_persist, authorize=["account_state"])
    assert res_persist["status"] == "blocked", res_persist
    assert res_persist["action_required"] is True, res_persist
    assert "未绑定车辆" in res_persist["reason"], res_persist
    assert len(calls) == 1, calls


def test_switch_vehicle_stops_cleanly_on_landing_tab_without_pressing_back(ws, tmp_path, monkeypatch):
    from vpdtest.util import read_json
    from vpdtest.vpd_nav import switch_vehicle_app

    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path / "sv_landing", start="landing_no_car")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)
    w["screens"]["landing_no_car"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "推荐", "b": [40, 120, 140, 180]},
            {"t": "TabBar", "b": [0, 2600, 1320, 2760], "children": [
                {"t": "Text", "text": "社区", "b": [40, 2620, 180, 2720]},
                {"t": "Text", "text": "ADS", "b": [260, 2620, 400, 2720]},
                {"t": "Text", "text": "选车", "b": [500, 2620, 640, 2720]},
                {"t": "Text", "text": "商城", "b": [760, 2620, 900, 2720]},
                {"t": "Text", "text": "我的", "b": [1040, 2620, 1200, 2720]},
            ]},
        ]}
    }
    write_json(p, w)

    back_calls = []
    orig_key = ReplayDevice.key

    def rec_key(self, keyname: str):
        if keyname == "back":
            back_calls.append(keyname)
        return orig_key(self, keyname)

    monkeypatch.setattr(ReplayDevice, "key", rec_key)
    dev = ws.device(spec)
    res = switch_vehicle_app(ws, app, dev, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res["status"] == "blocked", res
    assert res["action_required"] is True, res
    assert back_calls == [], back_calls


