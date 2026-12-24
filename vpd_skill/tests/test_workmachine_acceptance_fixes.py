"""Workmachine acceptance regression suite (#324/#325/#326/#321/#322/#56/#247/#135).

All tests use synthetic UI trees / ReplayDevice worlds only — no real credentials or device state.
"""
from __future__ import annotations

import json

import pytest

from vpdtest import runtime_data
from vpdtest.capability_runtime import classify_motor_screen, resolve_secret
from vpdtest.case_readiness import readiness
from vpdtest.conditions import evaluate_guard
from vpdtest.devices.replay import ReplayDevice
from vpdtest.locate import resolve
from vpdtest.login import login_app
from vpdtest.observe import RunStore
from vpdtest.params import Params
from vpdtest.sysdialog import dismissable, load_dialogs, resolve_screen_cover
from vpdtest.tree import UiTree
from vpdtest.unlock import unlock_device
from vpdtest.util import SecretFormatError, extract_secret_strings, write_json
from vpdtest.vpd_nav import enter_vpd_app


def test_issue325_motor_app_ability_is_xcarapp_entry_ability(ws):
    app = ws.app("motor_hm")
    assert app.ability == "XCarApp:EntryAbility"


def test_issue325_326_secret_dict_unwrapping_redaction_and_malformed_rejection(ws, tmp_path, monkeypatch):
    monkeypatch.delenv("VPD_SECRET_MOTOR_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_MOTOR_PASSWORD", raising=False)
    monkeypatch.delenv("VPD_SECRET_LOCK_PIN_TEST", raising=False)

    ws.config["secrets"] = {
        "MOTOR_PHONE": {"value": "13800138000", "note": "dict-wrapped"},
        "MOTOR_PASSWORD": {"value": "SynthPass99"},
        "LOCK_PIN_TEST": {"value": "246810"},
        "BROKEN_SHAPE": {"val": "should-not-echo"},
    }
    assert resolve_secret(ws, "MOTOR_PHONE") == "13800138000"
    assert resolve_secret(ws, "MOTOR_PASSWORD") == "SynthPass99"

    # Params and redaction extractors unwrap {"value": "..."} consistently
    p = Params({"u": {"secret": "MOTOR_PHONE"}, "p": {"secret": "MOTOR_PASSWORD"}}, ws.config["secrets"], "run-dict-1")
    assert p.vars == {"u": "13800138000", "p": "SynthPass99"}
    assert p.is_sensitive("13800138000") and p.is_sensitive("SynthPass99")
    extracted = extract_secret_strings(ws.config["secrets"])
    assert "13800138000" in extracted and "SynthPass99" in extracted and "246810" in extracted

    # Malformed shape raises SecretFormatError without echoing the raw value
    with pytest.raises(SecretFormatError) as exc_info:
        resolve_secret(ws, "BROKEN_SHAPE")
    assert "should-not-echo" not in str(exc_info.value)

    # login_app reports truthful format error (not misleading whitespace error)
    ws.config["secrets"] = {"MOTOR_PHONE": {"wrong_key": "13800138000"}, "MOTOR_PASSWORD": "SynthPass99"}
    world_path = tmp_path / "motor_bad_secret.json"
    write_json(world_path, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"foreground": "app.huawei.hmos.motor"},
        "launch_screen": "my_out",
        "screens": {
            "my_out": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "注册/登录", "b": [292, 440, 589, 519], "click": True}
            ]}}
        },
    })
    dev = ReplayDevice(world_path)
    dev.launch(dev.bundle, "XCarApp:EntryAbility")
    res = login_app(ws, ws.app("motor_hm"), dev, authorize=["account_state"])
    assert res["status"] == "invalid_secret"
    assert res["action_required"] is True
    assert "配置形态不合法" in res["reason"]
    assert "空白" not in res["reason"]
    assert "13800138000" not in json.dumps(res, ensure_ascii=False)

    # unlock_device also rejects malformed PIN shape cleanly without crashing
    ws.config["unlock_secrets"] = {dev.spec: "LOCK_PIN_TEST"}
    ws.config["secrets"] = {"LOCK_PIN_TEST": {"bad": "246810"}}
    dev.state["locked"] = True
    ul = unlock_device(ws, dev)
    assert ul["status"] == "missing_secret" and "配置形态不合法" in ul["reason"]


def test_issue325_lazy_credentials_already_logged_in_behind_resource_dialog_or_fx_tab(ws, tmp_path, monkeypatch):
    monkeypatch.delenv("VPD_SECRET_MOTOR_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_MOTOR_PASSWORD", raising=False)
    # Even with NO secrets configured, already-logged-in sessions behind dialog or fx_tab succeed with 0 secret reads
    ws.config["secrets"] = {}

    world_path = tmp_path / "motor_lazy_creds.json"
    write_json(world_path, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"foreground": "app.huawei.hmos.motor"},
        "launch_screen": "dlg_over_car",
        "screens": {
            "dlg_over_car": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Dialog", "b": [120, 900, 1200, 1600], "children": [
                    {"t": "Text", "text": "请下载车辆资源包", "b": [200, 980, 1100, 1080]},
                    {"t": "Button", "text": "下次再说", "b": [200, 1400, 560, 1520], "click": True, "go": "car_logged_in"},
                ]}
            ]}},
            "fx_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "全系车型", "b": [80, 300, 400, 380]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [40, 2620, 300, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "发现", "b": [80, 2660, 260, 2760]}
                    ]},
                    {"t": "Column", "b": [960, 2620, 1260, 2820], "click": True, "go": "my_logged_in", "children": [
                        {"t": "Text", "text": "我的", "b": [1000, 2660, 1200, 2760]}
                    ]},
                ]},
            ]}},
            "my_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "我的车辆", "b": [80, 400, 400, 480]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [960, 2620, 1260, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "我的", "b": [1000, 2660, 1200, 2760]}
                    ]},
                ]},
            ]}},
            "car_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [480, 2620, 780, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "爱车", "b": [520, 2660, 720, 2760]}
                    ]},
                ]},
            ]}},
        },
    })
    dev1 = ReplayDevice(world_path)
    dev1.launch(dev1.bundle, "XCarApp:EntryAbility")
    res1 = login_app(ws, ws.app("motor_hm"), dev1, authorize=["account_state"])
    assert res1["status"] == "logged_in" and res1["method"] == "already"
    assert any(s["step"] == "dismiss_motor_vehicle_resource_dialog" for s in res1["steps"])

    dev2 = ReplayDevice(world_path)
    dev2.launch(dev2.bundle, "XCarApp:EntryAbility")
    dev2.state["stack"] = ["fx_logged_in"]
    res2 = login_app(ws, ws.app("motor_hm"), dev2, authorize=["account_state"])
    assert res2["status"] == "logged_in" and res2["method"] == "already"
    assert any(s["step"] == "tap_my_tab" for s in res2["steps"])


def test_issue326_motor_full_login_funnel_fx_tab_account_select_textfield_sheetwrapper_kick_confirm(ws, tmp_path, monkeypatch):
    monkeypatch.delenv("VPD_SECRET_MOTOR_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_MOTOR_PASSWORD", raising=False)
    fake_phone = "13911112222"
    fake_pwd = "SynthMotor99"
    # Dict-wrapped secrets matching workmachine config.local.json
    ws.config["secrets"] = {
        "MOTOR_PHONE": {"value": fake_phone},
        "MOTOR_PASSWORD": {"value": fake_pwd},
    }

    pwd_form_children = [
        {"t": "Text", "text": "登录华为账号", "b": [81, 400, 800, 500]},
        {"t": "genericContainer", "b": [81, 880, 1242, 1028], "children": [
            {"t": "genericContainer", "b": [81, 886, 1242, 1022], "children": [
                {"t": "textField", "b": [81, 886, 1242, 1022], "click": True, "bind": "acc", "text_bound": "acc",
                 "attrs": {"hint": "手机号/邮件地址/账号名"}},
            ]}
        ]},
        {"t": "genericContainer", "b": [81, 1052, 1242, 1188], "children": [
            {"t": "textField", "b": [81, 1052, 999, 1188], "click": True, "bind": "pwd", "text_bound": "pwd",
             "attrs": {"hint": "密码"}},
            # Decoy toggle button whose hint contains '密码' (must NOT match motor_pwd_input)
            {"t": "Button", "b": [1010, 1052, 1200, 1188], "click": True,
             "attrs": {"hint": "单指双击长按会朗读密码内容"}},
        ]},
        {"t": "Button", "text": "登录", "b": [81, 1300, 1242, 1440], "click": True, "go": "kick_dialog"},
    ]

    world_path = tmp_path / "motor_full_326.json"
    write_json(world_path, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"foreground": "app.huawei.hmos.motor"},
        "launch_screen": "fx_logged_out",
        "screens": {
            "fx_logged_out": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "邀请购车", "b": [80, 200, 320, 280]},
                {"t": "Text", "text": "全系车型", "b": [80, 300, 320, 380]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [20, 2620, 240, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "发现", "b": [60, 2660, 200, 2760]}
                    ]},
                    {"t": "Column", "b": [520, 2620, 740, 2820], "click": True, "children": [
                        {"t": "Text", "text": "购车", "b": [560, 2660, 700, 2760]}
                    ]},
                    {"t": "Column", "b": [1040, 2620, 1280, 2820], "click": True, "go": "my_logged_out", "children": [
                        {"t": "Text", "text": "我的", "b": [1080, 2660, 1240, 2760]}
                    ]},
                ]},
            ]}},
            "my_logged_out": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "注册/登录", "b": [292, 440, 589, 519], "click": True, "go": "account_select"},
                {"t": "Text", "text": "我的车辆", "b": [80, 700, 340, 780]},
                {"t": "Text", "text": "暂未绑定车辆", "b": [80, 800, 420, 880]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [1040, 2620, 1280, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "我的", "b": [1080, 2660, 1240, 2760]}
                    ]},
                ]},
            ]}},
            "account_select": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "选择账号登录", "b": [80, 300, 600, 380]},
                {"t": "Text", "text": "178******36", "b": [80, 500, 460, 560]},
                {"t": "Text", "text": "(已登录)", "b": [480, 500, 680, 560]},
                {"t": "Button", "text": "使用已登录华为账号", "b": [80, 900, 1240, 1020], "click": True},
                {"t": "Button", "text": "使用其他华为账号", "b": [80, 1060, 1240, 1180], "click": True, "go": "pwd_sheet_obscured"},
            ]}},
            "pwd_sheet_obscured": {"root": {"t": "root", "b": [0, 0, 1320, 2848], "children": [
                *pwd_form_children,
                {"t": "SheetWrapper", "b": [0, 132, 1320, 2848], "click": True},
            ]}},
            "pwd_form_clean": {"root": {"t": "root", "b": [0, 0, 1320, 2848], "children": pwd_form_children}},
            "kick_dialog": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Dialog", "b": [120, 800, 1200, 1500], "children": [
                    {"t": "Text", "text": "此账号已在其他设备上登录，是否在此设备上登录？", "b": [180, 880, 1120, 1020]},
                    {"t": "Button", "text": "确定", "b": [680, 1300, 1120, 1420], "click": True, "go": "car_logged_in"},
                ]}
            ]}},
            "car_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [480, 2620, 780, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "爱车", "b": [520, 2660, 720, 2760]}
                    ]},
                ]},
            ]}},
        },
    })

    # Verify Back dismisses SheetWrapper (only ONCE); if a blind Back were sent on pwd_form_clean it would
    # pop the stack back to account_select and FAIL the test — proving conditional IME dismissal is safe!
    orig_key = ReplayDevice.key
    back_calls = []

    def _sheet_back(d, name):
        back_calls.append((name, d.current_screen()))
        if name == "back" and d.current_screen() == "pwd_sheet_obscured":
            d.state["stack"][-1] = "pwd_form_clean"
            return d._res("key_back", raw="dismissed SheetWrapper")
        return orig_key(d, name)

    monkeypatch.setattr(ReplayDevice, "key", _sheet_back)
    dev = ReplayDevice(world_path)
    dev.launch(dev.bundle, "XCarApp:EntryAbility")
    res = login_app(ws, ws.app("motor_hm"), dev, authorize=["account_state"])
    assert res["status"] == "logged_in", res
    assert res["method"] == "password"
    assert dev.bound.get("acc") == fake_phone
    assert dev.bound.get("pwd") == fake_pwd
    # Exactly one back was sent (to dismiss SheetWrapper) — NO blind back on clean form!
    assert back_calls == [("back", "pwd_sheet_obscured")]
    step_names = [s["step"] for s in res["steps"]]
    assert "tap_my_tab" in step_names
    assert "tap_login_register" in step_names
    assert "tap_account_select_other" in step_names
    assert "phone_dismiss_sheetwrapper" in step_names
    assert "confirm_kick" in step_names
    # Zero credential leakage
    payload_str = json.dumps(res, ensure_ascii=False)
    events_str = (ws.runs_dir / res["run"] / "events.jsonl").read_text(encoding="utf-8")
    assert fake_phone not in payload_str and fake_pwd not in payload_str
    assert fake_phone not in events_str and fake_pwd not in events_str


def test_issue326_sheetwrapper_fails_closed_if_persistent_and_unknown_blocker_not_bypassed(ws, tmp_path, monkeypatch):
    monkeypatch.setenv("VPD_SECRET_MOTOR_PHONE", "13911113333")
    monkeypatch.setenv("VPD_SECRET_MOTOR_PASSWORD", "SynthMotor88")
    world_path = tmp_path / "motor_sticky_blocker.json"
    write_json(world_path, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"foreground": "app.huawei.hmos.motor"},
        "launch_screen": "sticky_sheet",
        "screens": {
            "sticky_sheet": {"root": {"t": "root", "b": [0, 0, 1320, 2848], "children": [
                {"t": "textField", "b": [81, 886, 1242, 1022], "click": True, "attrs": {"hint": "手机号/邮件地址/账号名"}},
                {"t": "textField", "b": [81, 1052, 999, 1188], "click": True, "attrs": {"hint": "密码"}},
                {"t": "SheetWrapper", "b": [0, 132, 1320, 2848], "click": True},
            ]}},
            "unknown_blocker": {"root": {"t": "root", "b": [0, 0, 1320, 2848], "children": [
                {"t": "textField", "b": [81, 886, 1242, 1022], "click": True, "attrs": {"hint": "手机号/邮件地址/账号名"}},
                {"t": "textField", "b": [81, 1052, 999, 1188], "click": True, "attrs": {"hint": "密码"}},
                {"t": "Button", "text": "未知拦截层", "b": [0, 800, 1320, 1200], "click": True},
            ]}},
        },
    })
    back_count = [0]
    orig_key = ReplayDevice.key

    def _noop_back(d, name):
        if name == "back":
            back_count[0] += 1
            return d._res("key_back", raw="sticky")
        return orig_key(d, name)

    monkeypatch.setattr(ReplayDevice, "key", _noop_back)
    dev1 = ReplayDevice(world_path)
    dev1.launch(dev1.bundle, "XCarApp:EntryAbility")
    res1 = login_app(ws, ws.app("motor_hm"), dev1, authorize=["account_state"])
    assert res1["status"] == "blocked" and "target_obscured" in res1["reason"]
    assert back_count[0] == 1  # strictly one controlled back for blocked focus

    back_count[0] = 0
    dev2 = ReplayDevice(world_path)
    dev2.launch(dev2.bundle, "XCarApp:EntryAbility")
    dev2.state["stack"] = ["unknown_blocker"]
    res2 = login_app(ws, ws.app("motor_hm"), dev2, authorize=["account_state"])
    assert res2["status"] == "blocked" and "target_obscured" in res2["reason"]
    assert back_count[0] == 0  # unknown blocker never triggers blind back


def test_issue324_no_handler_dialog_per_app_benign_in_qiankun_and_anomaly_in_motor(ws, tmp_path):
    dialogs = load_dialogs(ws.root)
    assert "no_handler_dialog" in dialogs
    assert dismissable(dialogs["no_handler_dialog"], app_id="qiankun_hm") is True
    assert dismissable(dialogs["no_handler_dialog"], app_id="motor_hm") is False
    assert dismissable(dialogs["no_handler_dialog"], app_id=None) is False

    # 1) System-window level: SCBSysDialogDefault3 covering screen -> qiankun_hm auto-dismisses, motor_hm blocks
    world_path = tmp_path / "sys_no_handler.json"
    write_json(world_path, {
        "bundle": "com.yinwang.qiankunapp.hm",
        "app_version": "2.0.4.102",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"foreground": "com.yinwang.qiankunapp.hm", "system_dialog": "no_handler"},
        "launch_screen": "home",
        "screens": {
            "home": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "爱车", "b": [100, 100, 300, 180]}
            ]}},
            "no_handler": {
                "kind": "system_dialog",
                "window_name": "SCBSysDialogDefault3",
                "root": {"t": "Dialog", "b": [120, 900, 1200, 1500], "children": [
                    {"t": "Text", "text": "暂无可用打开方式", "b": [200, 980, 1100, 1080]},
                    {"t": "Button", "id": "advanced_dialog_button_0", "text": "知道了",
                     "b": [400, 1300, 920, 1420], "click": True, "dismiss_system_dialog": True},
                ]},
            },
        },
    })
    dev_qk = ReplayDevice(world_path)
    dev_qk.launch(dev_qk.bundle, "EntryAbility")
    store_qk = RunStore(ws.runs_dir, kind="sysdiag")
    res_qk = resolve_screen_cover(ws, dev_qk, store_qk, app_id="qiankun_hm")
    assert res_qk["status"] == "dismissed"

    dev_m = ReplayDevice(world_path)
    dev_m.launch(dev_m.bundle, "EntryAbility")
    store_m = RunStore(ws.runs_dir, kind="sysdiag")
    res_m = resolve_screen_cover(ws, dev_m, store_m, app_id="motor_hm")
    assert res_m["status"] == "needs_review"
    assert res_m["diagnosis"]["dialog"]["class"] == "anomaly"

    # 2) In-app interrupt classification: motor_no_handler_dialog halts login_app with action_required=True
    motor_app = ws.app("motor_hm")
    tree = UiTree({"attributes": {"type": "Dialog", "bounds": "[0,0][1320,2848]"}, "children": [
        {"attributes": {"type": "Text", "text": "暂无可用打开方式", "bounds": "[200,980][1100,1080]"}},
        {"attributes": {"type": "Button", "text": "知道了", "bounds": "[400,1300][920,1420]", "clickable": "true"}},
    ]})
    obs = {"foreground": motor_app.bundle, "page": {"state": "unknown", "interrupts": [{"id": "motor_no_handler_dialog"}]}}
    kind, detail = classify_motor_screen(motor_app, obs, tree)
    assert kind == "anomaly_dialog" and detail["name"] == "motor_no_handler_dialog"


def test_issue321_324_qk_default_spot_excludes_parking_point_and_dual_grid_union_precedence(ws):
    app = ws.app("qiankun_hm")
    # Exact Mate XT 2.0.4.102 narrow-screen tree from #324: both 4号车位 and 1号停车点 carry 「默认」 badge,
    # plus a second Grid to verify global (…)[1] union precedence
    tree = UiTree({
        "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,0][1052,2232]"},
        "children": [
            {"attributes": {"type": "Grid", "bounds": "[40,1500][1010,1800]"}, "children": [
                {"attributes": {"type": "GridItem", "bounds": "[57,1531][504,1634]", "clickable": "true"}, "children": [
                    {"attributes": {"type": "Text", "text": "4号车位", "bounds": "[70,1550][260,1610]"}},
                    {"attributes": {"type": "Text", "text": "默认", "bounds": "[270,1550][350,1610]"}},
                    {"attributes": {"type": "Text", "text": ":", "bounds": "[460,1550][490,1610]"}},
                ]},
                {"attributes": {"type": "GridItem", "bounds": "[57,1666][504,1769]", "clickable": "true"}, "children": [
                    {"attributes": {"type": "Text", "text": "1号停车点", "bounds": "[70,1685][280,1745]"}},
                    {"attributes": {"type": "Text", "text": "默认", "bounds": "[290,1685][370,1745]"}},
                    {"attributes": {"type": "Text", "text": ":", "bounds": "[460,1685][490,1745]"}},
                ]},
            ]},
            {"attributes": {"type": "Grid", "bounds": "[40,1820][1010,1960]"}, "children": [
                {"attributes": {"type": "GridItem", "bounds": "[57,1830][504,1930]", "clickable": "true"}, "children": [
                    {"attributes": {"type": "Text", "text": "8号车位", "bounds": "[70,1850][260,1910]"}},
                    {"attributes": {"type": "Text", "text": "默认", "bounds": "[270,1850][350,1910]"}},
                ]},
            ]},
        ],
    })
    loc = resolve("qk_default_spot", app.targets["qk_default_spot"], tree, None, app.dir)
    assert loc["status"] == "found", loc
    assert loc["bounds"] == [57, 1531, 504, 1634]


def test_issue56_324_vehicle_fault_healthy_obs0004_and_sibling_overlay_fault(ws):
    app = ws.app("qiankun_hm")
    obs = {
        "obs_id": "obs-0004", "ts": "2026-12-01T00:00:00+00:00", "source": "replay", "fresh": True,
        "foreground": app.bundle, "tree": {"status": "ok"}, "page": {"state": "qk_route_result"},
        "action_epoch": 1, "clock_s": 10.0, "scope": {"app": app.id, "app_version": "2.0.4.102"},
    }
    # 1) Exact obs-0004 healthy 18-text tree: qk_vpd_fault_banner=not_found + qk_vpd_start_ready=found -> fault=False
    healthy = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1052,2232]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,0][1052,2232]"},
            "children": [
                {"attributes": {"type": "Text", "text": "车辆已就绪，请点击开始", "bounds": "[60,1400][700,1480]"}},
                {"attributes": {"type": "Button", "text": "开始", "opacity": "1.000000", "bounds": "[600,1600][980,1740]"}},
            ],
        }],
    })
    r_ok = evaluate_guard({"condition": "vehicle_fault", "equals": False}, app.meta["conditions"], {}, None, app, obs, healthy)
    assert r_ok["status"] == "true" and r_ok["value"] is False

    # 2) Sibling overlay banner outside VPD_HOME_VIEW with disabled start -> fault=True
    sibling_fault = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1052,2232]"},
        "children": [
            {"attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,0][1052,2232]"}, "children": [
                {"attributes": {"type": "Button", "text": "开始", "opacity": "0.400000", "bounds": "[600,1600][980,1740]"}},
            ]},
            {"attributes": {"type": "Column", "bounds": "[80,200][960,320]"}, "children": [
                {"attributes": {"type": "Text", "text": "泊车代驾辅助暂不可用", "bounds": "[120,220][900,300]"}},
            ]},
        ],
    })
    r_fault = evaluate_guard({"condition": "vehicle_fault", "equals": True}, app.meta["conditions"], {}, None, app, obs, sibling_fault)
    assert r_fault["status"] == "true" and r_fault["value"] is True

    # 3) Canvas-only transient fault (neither banner in AA tree nor start_ready) -> fail-closed unknown
    canvas_only = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1052,2232]"},
        "children": [{
            "attributes": {"type": "Stack", "id": "VPD_HOME_VIEW", "bounds": "[0,0][1052,2232]"},
            "children": [
                {"attributes": {"type": "Button", "text": "开始", "opacity": "0.400000", "bounds": "[600,1600][980,1740]"}},
            ],
        }],
    })
    r_unk = evaluate_guard({"condition": "vehicle_fault", "equals": False}, app.meta["conditions"], {}, None, app, obs, canvas_only)
    assert r_unk["status"] == "unknown"


def test_issue322_unlock_actions_reported_separately_from_capability_actions(ws, tmp_path):
    world_path = tmp_path / "locked_subpage.json"
    write_json(world_path, {
        "bundle": "com.yinwang.qiankunapp.hm",
        "app_version": "2.0.4.102",
        "screen": [1264, 1848],
        "display": {"width_px": 1264, "height_px": 1848, "density": 2.75, "device_form": "foldable"},
        "initial": {"foreground": "com.yinwang.qiankunapp.hm", "locked": True, "screen_on": False, "lock_pin": "246810"},
        "launch_screen": "spot_search",
        "screens": {
            "spot_search": {
                "root": {"t": "RelativeContainer", "id": "SearchPoiPage", "b": [0, 0, 1264, 1848], "children": [
                    {"t": "SearchField", "id": "__SearchField__search_input", "b": [50, 90, 1080, 170], "click": True}
                ]}
            }
        },
    })
    dev = ReplayDevice(world_path)
    dev.state["foreground"] = dev.bundle
    dev.state["alive"] = True
    dev.state["stack"] = ["spot_search"]
    ws.config["unlock_secrets"] = {dev.spec: "LOCK_PIN_TEST"}
    ws.config["secrets"] = {"LOCK_PIN_TEST": {"value": "246810"}}
    res = enter_vpd_app(ws, ws.app("qiankun_hm"), dev)
    assert res["status"] == "ready" and res["method"] == "already_subpage", res
    assert res["unlock_actions"] == 8  # wake + swipe + 6 PIN digits
    assert res["actions"] == 8
    assert res["capability_actions"] == 0


def test_issue135_runtime_vin_tail_validation_rejects_injection_and_preserves_k89_readiness(ws):
    case = ws.load_case("TC-QK-240")
    assert runtime_data.prepare(case, {"vin_tail": "0228"}) == {"vin_tail": "0228"}
    assert runtime_data.prepare(case, {"vin_tail": "002685"}) == {"vin_tail": "002685"}
    assert runtime_data.prepare(case, {"vin_tail": "S01395"}) == {"vin_tail": "S01395"}
    # switch_vehicle only matches (后6位)/(后六位) -> reject >6 chars before device creation
    for bad in ("1000228", "000228' or '1'='1", "000 228", "VIN/../../x", "0" * 18):
        with pytest.raises(ValueError, match="vin_tail|switch_vehicle"):
            runtime_data.prepare(case, {"vin_tail": bad})
    # Capability vin_tail slots also enforce the unified 1-6 char tail rule (#330)
    cap_case = {
        "test_data": {"target_vin": {"runtime": True}},
        "requires_capabilities": [{"capability": "vehicle_vin", "vin_tail": "${var:target_vin}"}],
        "steps": [],
    }
    assert runtime_data.prepare(cap_case, {"target_vin": "002685"}) == {"target_vin": "002685"}
    with pytest.raises(ValueError, match="1-6"):
        runtime_data.prepare(cap_case, {"target_vin": "1234567"})

    report = readiness(ws)
    assert report["summary"]["analysis_errors"] == 0
    assert report["summary"]["inspection_errors"] == 0
    assert report["summary"]["review"].get("stale", 0) == 0
    for cid in ("TC-QK-240", "TC-QK-241", "TC-QK-243", "TC-QK-244", "TC-QK-245",
                "TC-QK-246", "TC-QK-247", "TC-QK-248", "TC-QK-249"):
        row = next(r for r in report["results"] if r["case"] == cid)
        assert row["review"]["state"] == "approved" and row["review"]["valid"] is True
        promo = row["promotion"]
        if row["status"] == "candidate" and promo["status"] == "blocked":
            reason = promo.get("reason") or ""
            assert row["replay"]["ok"] is False
            assert "重放" in reason and "审核" not in reason and "lint" not in reason.lower()
        else:
            # regression 是终态，已晋级用例没有下一阶段可推（no_next_stage）；两者都表示“无阻断”
            assert promo["status"] in ("eligible", "no_next_stage")


def test_coderabbit_preflight_blocks_on_anomaly_system_dialog_without_running_steps(ws, tmp_path):
    from vpdtest.runner import run_case
    world_path = tmp_path / "motor_anomaly_preflight.json"
    write_json(world_path, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"installed": True, "foreground": "app.huawei.hmos.motor", "system_dialog": "no_handler"},
        "launch_screen": "car_tab",
        "screens": {
            "car_tab": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [480, 2620, 780, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "爱车", "b": [520, 2660, 720, 2760]}
                    ]},
                ]},
            ]}},
            "no_handler": {
                "kind": "system_dialog",
                "window_name": "SCBSysDialogDefault3",
                "root": {"t": "Dialog", "b": [120, 900, 1200, 1500], "children": [
                    {"t": "Text", "text": "暂无可用打开方式", "b": [200, 980, 1100, 1080]},
                    {"t": "Button", "id": "advanced_dialog_button_0", "text": "知道了",
                     "b": [400, 1300, 920, 1420], "click": True, "dismiss_system_dialog": True},
                ]},
            },
        },
    })
    run = run_case(ws, "TC-MOTOR-HM-001", device_spec="replay:" + str(world_path), propose=False)
    assert run["preflight"]["ok"] is False
    assert any(c.get("check") == "system_dialog_capability" and c.get("error_class") == "system_dialog_anomaly"
               for c in run["preflight"]["checks"])
    assert run["actions"] == 0
    assert all(s["outcome"] == "not_run" for s in run["steps"])
    assert run["verdict"]["verdict"] == "blocked"


def test_issue328_login_nav_loop_waits_for_transient_unknown_and_bounds_persistent_unknown(ws, tmp_path, monkeypatch):
    monkeypatch.delenv("VPD_SECRET_MOTOR_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_MOTOR_PASSWORD", raising=False)
    ws.config["secrets"] = {
        "MOTOR_PHONE": {"value": "13900008888"},
        "MOTOR_PASSWORD": {"value": "MotorPass#328"},
    }
    app = ws.app("motor_hm")
    spec = tmp_path / "motor_unknown_transition.json"
    write_json(spec, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"installed": True, "foreground": "app.huawei.hmos.motor"},
        "launch_screen": "account_select",
        "screens": {
            "account_select": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "选择账号登录", "b": [100, 300, 700, 380]},
                {"t": "Button", "b": [120, 1200, 1200, 1340], "click": True, "go": "webview_loading", "children": [
                    {"t": "Text", "text": "使用其他华为账号", "b": [300, 1230, 1000, 1310]},
                ]},
            ]}},
            "webview_loading": {"root": {"t": "Web", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "加载中...", "b": [400, 1200, 900, 1280]},
            ]}},
            "pwd_form": {"root": {"t": "Web", "b": [0, 0, 1320, 2848], "children": [
                {"t": "textField", "b": [81, 886, 1242, 1022], "click": True, "bind": "acc", "text_bound": "acc",
                 "attrs": {"hint": "手机号/邮件地址/账号名"}},
                {"t": "textField", "b": [81, 1052, 999, 1188], "click": True, "bind": "pwd", "text_bound": "pwd",
                 "attrs": {"hint": "密码"}},
                {"t": "Button", "text": "登录", "b": [100, 1400, 1220, 1520], "click": True, "go": "my_logged_in"},
            ]}},
            "my_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "我的车辆", "b": [80, 400, 400, 480]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [920, 2620, 1220, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "我的", "b": [960, 2660, 1160, 2760]},
                    ]},
                ]},
            ]}},
        },
    })
    dev = ws.device(f"replay:{spec}")
    dev.state["alive"] = True
    dev.state["stack"] = ["account_select"]

    # Simulate WebView staying unknown for 2 observes before painting password_form
    orig_dump = dev.dump_tree
    unknown_frames = {"n": 0}

    def delayed_dump(*args, **kwargs):
        if dev.state["stack"][-1] == "webview_loading":
            unknown_frames["n"] += 1
            if unknown_frames["n"] >= 3:
                dev.state["stack"].append("pwd_form")
        return orig_dump(*args, **kwargs)

    monkeypatch.setattr(dev, "dump_tree", delayed_dump)
    res = login_app(ws, app, dev, authorize=["account_state"], timeout_s=30.0)
    assert res["status"] == "logged_in", res
    assert unknown_frames["n"] == 3

    # Persistent unknown must stop cleanly after bounded waits without hanging
    dev2 = ws.device(f"replay:{spec}")
    dev2.state["alive"] = True
    dev2.state["stack"] = ["webview_loading"]
    res_stuck = login_app(ws, app, dev2, authorize=["account_state"], timeout_s=30.0)
    assert res_stuck["status"] == "blocked", res_stuck
    assert "渲染等待" in res_stuck["reason"] and "unknown" in res_stuck["reason"]
    assert res_stuck["actions"] == 0


def test_issue329_motor_kick_confirm_unique_38char_title_policy_and_e2e_login(ws, tmp_path, monkeypatch):
    from vpdtest.capability_runtime import classify_motor_screen, resolve_target
    from vpdtest.tree import UiTree

    app = ws.app("motor_hm")
    full_title = "此账号已在其他设备上登录，是否在此设备上登录，将其他设备上的已登录账号下线？"
    # Nested real-device Dialog tree: root > Dialog > Column > __Common__ > Button > Text("确定")
    raw_kick = {
        "attributes": {"type": "root", "bounds": "[0,0][1320,2848]", "visible": "true"},
        "children": [{
            "attributes": {"type": "Dialog", "bounds": "[0,132][1320,2848]", "visible": "true"},
            "children": [{
                "attributes": {"type": "Column", "bounds": "[0,2288][1320,2848]", "visible": "true"},
                "children": [{
                    "attributes": {"type": "__Common__", "bounds": "[0,2288][1320,2848]", "visible": "true"},
                    "children": [
                        {"attributes": {"type": "Text", "text": full_title, "bounds": "[80,2350][1240,2500]", "visible": "true"}},
                        {
                            "attributes": {"type": "Button", "clickable": "true", "enabled": "true",
                                           "bounds": "[662,2571][1240,2714]", "visible": "true"},
                            "children": [
                                {"attributes": {"type": "Text", "text": "确定", "bounds": "[880,2610][1020,2675]", "visible": "true"}},
                            ],
                        },
                    ],
                }],
            }],
        }],
    }
    tree = UiTree(raw_kick)
    obs = {"foreground": app.bundle, "page": {"state": "unknown", "interrupts": []}}
    _, target, loc = resolve_target(app, "motor_kick_confirm_btn", tree, obs)
    assert loc["status"] == "found" and loc["attempts"][0]["matches"] == 1, loc
    assert classify_motor_screen(app, obs, tree) == ("kick_confirm", None)

    pol = ws.policy()
    # Under policy-0.11, account_state is a basic capability allowed without explicit authorization
    auto_allowed = pol.check_tap(tree, tuple(loc["point"]), "tree", target, authorized=set())
    assert auto_allowed["allowed"] is True and auto_allowed["authorization_source"] == "basic_policy", auto_allowed
    # With explicit account_state authorization, 38-char full title MUST also be allowed
    allowed = pol.check_tap(tree, tuple(loc["point"]), "tree", target, authorized={"account_state"})
    assert allowed["allowed"] is True, allowed

    # Background '确定' Button outside the kick-confirm Dialog MUST NOT be selected on a no-Button dialog layout
    raw_bg_decoy = {
        "attributes": {"type": "root", "bounds": "[0,0][1320,2848]", "visible": "true"},
        "children": [
            {"attributes": {"type": "Button", "text": "确定", "clickable": "true", "enabled": "true",
                            "bounds": "[40,100][200,180]", "visible": "true"}},
            {
                "attributes": {"type": "Dialog", "bounds": "[0,132][1320,2848]", "visible": "true"},
                "children": [
                    {"attributes": {"type": "Text", "text": full_title, "bounds": "[80,2350][1240,2500]", "visible": "true"}},
                    {"attributes": {"type": "Text", "text": "确定", "clickable": "true", "enabled": "true",
                                    "bounds": "[880,2610][1020,2675]", "visible": "true"}},
                ],
            },
        ],
    }
    _, _, loc_decoy = resolve_target(app, "motor_kick_confirm_btn", UiTree(raw_bg_decoy), obs)
    assert loc_decoy["status"] == "found", loc_decoy
    assert loc_decoy["point"][1] > 2500, loc_decoy  # MUST pick Dialog Text, never background Button at y=140

    # Verify motor_account_select_other also does not amplify ancestors
    raw_sel = {
        "attributes": {"type": "root", "bounds": "[0,0][1320,2848]", "visible": "true"},
        "children": [{
            "attributes": {"type": "Column", "bounds": "[0,0][1320,2848]", "visible": "true"},
            "children": [{
                "attributes": {"type": "Button", "clickable": "true", "enabled": "true",
                               "bounds": "[120,1200][1200,1340]", "visible": "true"},
                "children": [
                    {"attributes": {"type": "Text", "text": "使用其他华为账号", "bounds": "[300,1230][1000,1310]", "visible": "true"}},
                ],
            }],
        }],
    }
    _, _, loc_sel = resolve_target(app, "motor_account_select_other", UiTree(raw_sel), obs)
    assert loc_sel["status"] == "found" and loc_sel["attempts"][0]["matches"] == 1, loc_sel

    # Full e2e login_app flow with 38-char kick-confirm dialog auto-confirmed -> logged_in
    monkeypatch.delenv("VPD_SECRET_MOTOR_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_MOTOR_PASSWORD", raising=False)
    ws.config["secrets"] = {
        "MOTOR_PHONE": {"value": "13900009999"},
        "MOTOR_PASSWORD": {"value": "MotorPass#329"},
    }
    spec = tmp_path / "motor_38char_kick.json"
    write_json(spec, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.3.200",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"installed": True, "foreground": "app.huawei.hmos.motor"},
        "launch_screen": "pwd_form",
        "screens": {
            "pwd_form": {"root": {"t": "Web", "b": [0, 0, 1320, 2848], "children": [
                {"t": "textField", "b": [81, 886, 1242, 1022], "click": True, "bind": "acc", "text_bound": "acc",
                 "attrs": {"hint": "手机号/邮件地址/账号名"}},
                {"t": "textField", "b": [81, 1052, 999, 1188], "click": True, "bind": "pwd", "text_bound": "pwd",
                 "attrs": {"hint": "密码"}},
                {"t": "Button", "text": "登录", "b": [100, 1400, 1220, 1520], "click": True, "go": "kick_dialog"},
            ]}},
            "kick_dialog": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Dialog", "b": [0, 132, 1320, 2848], "children": [
                    {"t": "Column", "b": [0, 2288, 1320, 2848], "children": [
                        {"t": "Text", "text": full_title, "b": [80, 2350, 1240, 2500]},
                        {"t": "Button", "b": [662, 2571, 1240, 2714], "click": True, "go": "my_logged_in", "children": [
                            {"t": "Text", "text": "确定", "b": [880, 2610, 1020, 2675]},
                        ]},
                    ]},
                ]},
            ]}},
            "my_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "我的车辆", "b": [80, 400, 400, 480]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [920, 2620, 1220, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "我的", "b": [960, 2660, 1160, 2760]},
                    ]},
                ]},
            ]}},
        },
    })
    dev = ws.device(f"replay:{spec}")
    dev.state["alive"] = True
    dev.state["stack"] = ["pwd_form"]
    res = login_app(ws, app, dev, authorize=["account_state"], timeout_s=30.0)
    assert res["status"] == "logged_in", res
    assert any(s["step"] == "confirm_kick" and s["status"] == "ok" for s in res["steps"]), res["steps"]


def test_issue330_vin_tail_1_to_6_rejected_before_device_creation_across_cli_commands(ws, monkeypatch):
    from types import SimpleNamespace
    from vpdtest.capability_runtime import validate_capability_spec, validate_vin_tail
    from vpdtest.commands import cmd_enter_vpd, cmd_search_spot, cmd_start_plan, cmd_switch_vehicle

    assert validate_vin_tail("002685") == "002685"
    assert validate_vin_tail("S01395") == "S01395"
    with pytest.raises(ValueError, match="1-6"):
        validate_vin_tail("1234567")

    issues = validate_capability_spec({"capability": "vehicle_vin", "vin_tail": "1234567"}, "qiankun_hm", "step")
    assert issues and "1-6" in issues[0]["problem"]

    device_called = {"count": 0}

    def _boom(*args, **kwargs):
        device_called["count"] += 1
        raise AssertionError("device() must not be called for invalid vin_tail")

    monkeypatch.setattr(ws, "device", _boom)

    with pytest.raises(ValueError, match="1-6"):
        cmd_switch_vehicle(ws, SimpleNamespace(app="qiankun_hm", device="hdc:dummy", vin_tail="1234567", authorize=["vehicle_selection"], timeout=15.0))
    with pytest.raises(ValueError, match="1-6"):
        cmd_enter_vpd(ws, SimpleNamespace(app="qiankun_hm", device="hdc:dummy", vin_tail="1234567", authorize=["vpd_entry", "vehicle_selection"], timeout=25.0))
    with pytest.raises(ValueError, match="1-6"):
        cmd_search_spot(ws, SimpleNamespace(app="qiankun_hm", device="hdc:dummy", query="A1", mode="name", vin_tail="1234567", authorize=["vpd_entry", "vehicle_selection"], timeout=15.0))
    with pytest.raises(ValueError, match="1-6"):
        cmd_start_plan(ws, SimpleNamespace(app="qiankun_hm", device="hdc:dummy", mode="default_spot", query=None, vin_tail="1234567", authorize=["vpd_entry", "route_planning", "vehicle_selection"], timeout=25.0))
    assert device_called["count"] == 0


def test_issue324_sysdialog_pick_dismiss_prefers_exact_button_over_outer_clickable_container(ws):
    from vpdtest.sysdialog import effective_spec, load_dialogs, pick_dismiss
    from vpdtest.tree import UiTree

    dialogs = load_dialogs(ws)
    eff = effective_spec(dialogs["no_handler_dialog"], "qiankun_hm")
    tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1320,2848]", "visible": "true"},
        "children": [{
            "attributes": {"type": "Dialog", "clickable": "true", "enabled": "true",
                           "bounds": "[120,900][1200,1500]", "visible": "true"},
            "children": [
                {"attributes": {"type": "Text", "text": "暂无可用打开方式", "bounds": "[200,980][1100,1080]", "visible": "true"}},
                {
                    "attributes": {"type": "Button", "id": "advanced_dialog_button_0",
                                   "clickable": "true", "enabled": "true",
                                   "bounds": "[400,1300][920,1420]", "visible": "true"},
                    "children": [
                        {"attributes": {"type": "Text", "text": "知道了", "bounds": "[580,1330][740,1390]", "visible": "true"}},
                    ],
                },
            ],
        }],
    })
    btn = pick_dismiss(eff, tree)
    assert btn is not None
    assert btn["text"] == "知道了"
    assert btn["bounds"] == [400, 1300, 920, 1420]
    assert btn["point"] == (660, 1360)


def test_issue335_k89_knowledge_items_version_free_and_pass_on_204102(ws, tmp_path):
    from vpdtest.knowledge import KnowledgeStore
    from vpdtest.runner import run_case
    from tests.test_k89_cross_park_cases import _k89_world

    ks = KnowledgeStore(ws.root)
    idx_items = [it for it in ks.items() if it["id"].startswith("K-QK-IDX-24")]
    assert len(idx_items) == 10
    for it in idx_items:
        assert it.get("applies_to") == {"app": "qiankun_hm"}, it["id"]
        assert "ui_styles" not in it, it["id"]
    states_doc = json.loads((ws.app("qiankun_hm").dir / "states.json").read_text(encoding="utf-8"))
    assert "ui_styles" not in states_doc

    # TC-QK-240 on 2.0.4.102 (and future 2.0.5.999) MUST pass A1 without version-bound pending
    for ver in ("2.0.4.102", "2.0.5.999"):
        spec = _k89_world(tmp_path, home_park="金桥出口加工区", support_parks=["金桥出口加工区"],
                          app_version=ver, vin_tail="S00133")
        run = run_case(ws, "TC-QK-240", device_spec=spec, authorize=["vehicle_selection"],
                       runtime_values={"vin_tail": "S00133"}, propose=False)
        assert run["verdict"]["verdict"] == "passed", (ver, run["verdict"], run["assertions"])
        assert run["verdict"]["product_verdict"] == "passed"
        assert all(a["result"] == "pass" and a["verified"] for a in run["assertions"])


def test_issue336_qk230_spot_name_handles_unnumbered_placeholder_and_floor_with_ceng(ws, tmp_path):
    from vpdtest.runner import run_case
    from tests.test_qk_spot_name_case import _world

    # 1) Real-device 2.0.4.102 unnumbered custom spot: R_FLOOR='L1层', R_CODE='L1层-车位'
    (tmp_path / "unnumbered").mkdir(exist_ok=True)
    spec_unnumbered = _world(
        tmp_path / "unnumbered",
        park_home="金桥出口加工区", park_search="金桥出口加工区",
        spot="4号车位", floor="L1层", code_full="L1层-车位",
        result_floor="L1层", result_code="",
    )
    run = run_case(ws, "TC-QK-230-SPOT-NAME", device_spec=spec_unnumbered, propose=False)
    steps = {s["step_id"]: s for s in run["steps"]}
    assert steps["R_FLOOR"]["measurement"]["value"] == "L1"
    assert steps["R_CODE"]["outcome"] == "passed"
    assert steps["R_CODE"]["read_binding"]["status"] == "absent"
    by_id = {a["id"]: a for a in run["assertions"]}
    assert by_id["first-row-floor"]["result"] == "pass"
    assert by_id["second-row-floor"]["result"] == "pass"
    assert by_id["first-row-code"]["result"] == "not_applicable" and by_id["first-row-code"]["applicable"] is False
    assert by_id["second-row-code"]["result"] == "not_applicable" and by_id["second-row-code"]["applicable"] is False
    assert run["verdict"]["verdict"] == "passed", run["verdict"]
    assert run["verdict"]["product_verdict"] == "passed"

    # 2) Numbered spot with '层' and space (e.g., 'B1层-A176 车位') extracts code and strictly verifies all 14 assertions
    (tmp_path / "numbered").mkdir(exist_ok=True)
    spec_numbered = _world(
        tmp_path / "numbered",
        park_home="金桥出口加工区", park_search="金桥出口加工区",
        spot="4号车位", floor="B1层", code_full="B1层-A176 车位",
        result_floor="B1层", result_code="A176",
    )
    run_num = run_case(ws, "TC-QK-230-SPOT-NAME", device_spec=spec_numbered, propose=False)
    assert run_num["verdict"]["verdict"] == "passed", run_num["verdict"]
    assert all(a["result"] == "pass" and a["verified"] for a in run_num["assertions"])

    # 3) Fail-closed guard: unexpected garbage text matching neither pattern nor absent_pattern MUST NOT pass
    (tmp_path / "garbage").mkdir(exist_ok=True)
    spec_garbage = _world(
        tmp_path / "garbage",
        park_home="金桥出口加工区", park_search="金桥出口加工区",
        spot="4号车位", floor="L1层", code_full="未知异常格式",
        result_floor="L1层", result_code="",
    )
    run_bad = run_case(ws, "TC-QK-230-SPOT-NAME", device_spec=spec_garbage, propose=False)
    bad_steps = {s["step_id"]: s for s in run_bad["steps"]}
    assert bad_steps["R_CODE"]["outcome"] != "passed", bad_steps["R_CODE"]
    bad_by_id = {a["id"]: a for a in run_bad["assertions"]}
    assert bad_by_id["first-row-code"]["result"] != "not_applicable"
    assert run_bad["verdict"]["verdict"] != "passed", run_bad["verdict"]


def test_issue332_login_detects_system_dialog_verification_challenges_immediately(ws, tmp_path, monkeypatch):
    from vpdtest.human_handoff import register_handoffs

    monkeypatch.delenv("VPD_SECRET_MOTOR_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_MOTOR_PASSWORD", raising=False)
    ws.config["secrets"] = {
        "MOTOR_PHONE": {"value": "13900007777"},
        "MOTOR_PASSWORD": {"value": "MotorPass#332"},
    }
    app = ws.app("motor_hm")

    for name, dialog_children, expected_status in (
        (
            "login_auth",
            [
                {"t": "Text", "text": '是否允许华为账号 139******77 在"GRL-AL10"上登录？', "b": [120, 960, 1200, 1100]},
                {"t": "Button", "text": "不允许", "b": [160, 1300, 580, 1420], "click": True},
                {"t": "Button", "text": "允许", "b": [700, 1300, 1120, 1420], "click": True},
            ],
            "login_authorize_required",
        ),
        (
            "code_confirm",
            [
                {"t": "Text", "text": "在您的设备上输入此验证码以登录。", "b": [120, 960, 1200, 1100]},
                {"t": "Text", "text": "803394", "b": [400, 1120, 900, 1220]},
                {"t": "Button", "text": "知道了", "b": [400, 1300, 920, 1420], "click": True},
            ],
            "verification_code_required",
        ),
    ):
        spec = tmp_path / f"motor_{name}.json"
        write_json(spec, {
            "bundle": "app.huawei.hmos.motor",
            "app_version": "3.0.4.241",
            "screen": [1320, 2848],
            "display": {"density": 3.0, "device_form": "bar"},
            "initial": {"installed": True, "foreground": "app.huawei.hmos.motor"},
            "launch_screen": "pwd_form",
            "screens": {
                "pwd_form": {"root": {"t": "Web", "b": [0, 0, 1320, 2848], "children": [
                    {"t": "textField", "b": [81, 886, 1242, 1022], "click": True, "bind": "acc", "text_bound": "acc",
                     "attrs": {"hint": "手机号/邮件地址/账号名"}},
                    {"t": "textField", "b": [81, 1052, 999, 1188], "click": True, "bind": "pwd", "text_bound": "pwd",
                     "attrs": {"hint": "密码"}},
                    {"t": "Button", "text": "登录", "b": [100, 1400, 1220, 1520], "click": True, "go": "after_submit"},
                ]}},
                "after_submit": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": []}},
                "sys_challenge": {
                    "kind": "system_dialog",
                    "window_name": "SCBSysDialogDefault3",
                    "root": {"t": "Dialog", "b": [120, 900, 1200, 1500], "children": dialog_children},
                },
            },
        })
        dev = ws.device(f"replay:{spec}")
        dev.state["alive"] = True
        dev.state["stack"] = ["pwd_form"]
        orig_tap = dev.tap

        def tap_and_cover(*args, _orig=orig_tap, _dev=dev, **kwargs):
            r = _orig(*args, **kwargs)
            if _dev.state["stack"][-1] == "after_submit":
                _dev.state["system_dialog"] = "sys_challenge"
            return r

        monkeypatch.setattr(dev, "tap", tap_and_cover)
        res = login_app(ws, app, dev, authorize=["account_state"], timeout_s=30.0)
        assert res["status"] == expected_status, res
        assert res["action_required"] is True
        assert res["unlock_actions"] == 0 and res["capability_actions"] == res["actions"]
        # Redaction guard: raw on-screen verification codes or account text must NOT echo into result/handoff reason
        reason_text = str(res.get("reason") or "")
        assert "123456" not in reason_text and "138****" not in reason_text, reason_text
        notices = register_handoffs(ws.runs_dir, "login", res, [res])
        assert notices and notices[0].get("event_id"), notices
        from vpdtest.capability_runtime import CHALLENGE_HALT_STATUSES
        assert expected_status in CHALLENGE_HALT_STATUSES


def test_issue333_motor_location_permission_privacy_update_and_always_present_action_split(ws, tmp_path, monkeypatch):
    monkeypatch.delenv("VPD_SECRET_MOTOR_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_MOTOR_PASSWORD", raising=False)
    ws.config["secrets"] = {
        "MOTOR_PHONE": {"value": "13900006666"},
        "MOTOR_PASSWORD": {"value": "MotorPass#333"},
    }
    app = ws.app("motor_hm")

    # 1) Already logged-in cold start covered by permissionSubWindowF -> auto-dismiss '仅使用期间允许' -> logged_in
    spec_loc = tmp_path / "motor_loc_perm.json"
    write_json(spec_loc, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.4.241",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"installed": True, "foreground": "app.huawei.hmos.motor", "system_dialog": "loc_perm"},
        "launch_screen": "my_logged_in",
        "screens": {
            "my_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "我的车辆", "b": [80, 400, 400, 480]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [920, 2620, 1220, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "我的", "b": [960, 2660, 1160, 2760]},
                    ]},
                ]},
            ]}},
            "loc_perm": {
                "kind": "system_dialog",
                "window_name": "permissionSubWindowF",
                "root": {"t": "Dialog", "b": [100, 1100, 1220, 1900], "children": [
                    {"t": "Text", "text": '允许"鸿蒙智行"访问你的位置？', "b": [150, 1180, 1150, 1260]},
                    {"t": "Column", "b": [200, 1470, 1000, 1560], "click": True, "dismiss_system_dialog": True,
                     "children": [{"t": "Text", "text": "本次使用允许", "b": [366, 1491, 642, 1545]}]},
                    {"t": "Column", "b": [200, 1600, 1000, 1690], "click": True, "dismiss_system_dialog": True,
                     "children": [{"t": "Text", "text": "仅使用期间允许", "b": [343, 1617, 665, 1671]}]},
                    {"t": "Column", "b": [200, 1730, 1000, 1820], "click": True, "dismiss_system_dialog": True,
                     "children": [{"t": "Text", "text": "不允许", "b": [435, 1743, 573, 1797]}]},
                ]},
            },
        },
    })
    dev_loc = ws.device(f"replay:{spec_loc}")
    dev_loc.state["alive"] = True
    dev_loc.state["stack"] = ["my_logged_in"]
    res_loc = login_app(ws, app, dev_loc, authorize=["account_state"], timeout_s=30.0)
    assert res_loc["status"] == "logged_in", res_loc
    assert res_loc["unlock_actions"] == 0
    assert res_loc["capability_actions"] == res_loc["actions"] == 1
    assert any(s["step"] == "sysdialog_location_permission_dialog" and s["status"] == "dismissed"
               for s in res_loc["steps"]), res_loc["steps"]

    # 2) Post-submit privacy update dialog ('隐私声明/用户协议变更通知' -> '同意') auto-dismissed -> logged_in
    spec_priv = tmp_path / "motor_privacy_update.json"
    write_json(spec_priv, {
        "bundle": "app.huawei.hmos.motor",
        "app_version": "3.0.4.241",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"installed": True, "foreground": "app.huawei.hmos.motor"},
        "launch_screen": "pwd_form",
        "screens": {
            "pwd_form": {"root": {"t": "Web", "b": [0, 0, 1320, 2848], "children": [
                {"t": "textField", "b": [81, 886, 1242, 1022], "click": True, "bind": "acc", "text_bound": "acc",
                 "attrs": {"hint": "手机号/邮件地址/账号名"}},
                {"t": "textField", "b": [81, 1052, 999, 1188], "click": True, "bind": "pwd", "text_bound": "pwd",
                 "attrs": {"hint": "密码"}},
                {"t": "Button", "text": "登录", "b": [100, 1400, 1220, 1520], "click": True, "go": "privacy_dialog"},
            ]}},
            "privacy_dialog": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Dialog", "b": [40, 1500, 1280, 2200], "children": [
                    {"t": "Text", "text": "隐私声明/用户协议变更通知", "b": [100, 1600, 1200, 1700]},
                    {"t": "Text", "id": "dialogBtn_0", "text": "取消", "b": [68, 1996, 503, 2118], "click": True},
                    {"t": "Text", "id": "dialogBtn_1", "text": "同意", "b": [505, 1996, 940, 2118], "click": True,
                     "go": "my_logged_in"},
                ]},
            ]}},
            "my_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "我的车辆", "b": [80, 400, 400, 480]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [920, 2620, 1220, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "我的", "b": [960, 2660, 1160, 2760]},
                    ]},
                ]},
            ]}},
        },
    })
    dev_priv = ws.device(f"replay:{spec_priv}")
    dev_priv.state["alive"] = True
    dev_priv.state["stack"] = ["pwd_form"]
    res_priv = login_app(ws, app, dev_priv, authorize=["account_state"], timeout_s=30.0)
    assert res_priv["status"] == "logged_in", res_priv
    assert res_priv["unlock_actions"] == 0
    assert res_priv["capability_actions"] == res_priv["actions"]
    assert any(s["step"] == "post_dismiss_motor_privacy_update" and s["status"] == "ok"
               for s in res_priv["steps"]), res_priv["steps"]


def test_issue334_qiankun_protocol_reread_and_privacy_terms_consent_dialog(ws, tmp_path, monkeypatch):
    monkeypatch.delenv("VPD_SECRET_QIANKUN_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_QIANKUN_PASSWORD", raising=False)
    ws.config["secrets"] = {
        "QIANKUN_PHONE": {"value": "13900005555"},
        "QIANKUN_PASSWORD": {"value": "QkPass#334"},
    }
    app = ws.app("qiankun_hm")
    spec = tmp_path / "qk_privacy_consent.json"
    write_json(spec, {
        "bundle": "com.yinwang.qiankunapp.hm",
        "app_version": "2.0.4.102",
        "screen": [1320, 2848],
        "display": {"density": 3.0, "device_form": "bar"},
        "initial": {"installed": True, "foreground": "com.yinwang.qiankunapp.hm"},
        "launch_screen": "pwd_form",
        "screens": {
            "pwd_form": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "欢迎登录华为乾崑", "b": [80, 260, 900, 340]},
                {"t": "TextInput", "b": [229, 589, 962, 681], "click": True, "bind": "phone", "text_bound": "phone",
                 "attrs": {"hint": "请输入手机号"}},
                {"t": "TextInput", "b": [46, 727, 962, 842], "click": True, "bind": "pwd", "text_bound": "pwd",
                 "attrs": {"hint": "请输入密码"}},
                # Checkbox stays checked=false even after tap (matching real device behavior in #334)
                {"t": "Checkbox", "text": "userProtocol", "b": [46, 1300, 120, 1376], "click": True, "attrs": {"checked": "false"}},
                {"t": "Button", "text": "登录", "b": [46, 957, 962, 1084], "click": True, "go": "privacy_terms"},
            ]}},
            "privacy_terms": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Dialog", "b": [60, 1200, 1260, 1900], "children": [
                    {"t": "Text", "text": "用户协议和隐私条款", "b": [120, 1300, 900, 1380]},
                    {"t": "Button", "text": "取消", "b": [120, 1700, 560, 1820], "click": True},
                    {"t": "Button", "text": "同意", "b": [640, 1700, 1140, 1820], "click": True, "go": "home_logged_in"},
                ]},
            ]}},
            "home_logged_in": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
                {"t": "Text", "text": "我的车辆", "b": [80, 400, 400, 480]},
                {"t": "TabBar", "b": [0, 2600, 1320, 2848], "children": [
                    {"t": "Column", "b": [480, 2620, 780, 2820], "click": True, "sel": True, "children": [
                        {"t": "Text", "text": "爱车", "b": [520, 2660, 720, 2760]},
                    ]},
                ]},
            ]}},
        },
    })
    dev = ws.device(f"replay:{spec}")
    dev.state["alive"] = True
    dev.state["stack"] = ["pwd_form"]
    res = login_app(ws, app, dev, authorize=["account_state"], timeout_s=30.0)
    assert res["status"] == "logged_in", res
    proto_step = next(s for s in res["steps"] if s["step"] == "check_protocol")
    assert proto_step["checked_verified"] is False and proto_step["status"] == "unchecked_after_tap"
    assert any(s["step"] == "post_dismiss_qk_privacy_terms_dialog" and s["status"] == "ok"
               for s in res["steps"]), res["steps"]


def test_coderabbit_poll_until_detects_cover_after_three_empty_polls(ws, tmp_path, monkeypatch):
    from vpdtest.capability_runtime import CapabilityRuntime, classify_motor_screen
    import vpdtest.capability_runtime as cr_mod

    app = ws.app("motor_hm")
    spec = tmp_path / "late_cover.json"
    write_json(spec, {
        "bundle": "com.huawei.car.motor.hm",
        "screen": [1320, 2848],
        "initial": {"installed": True, "foreground": "com.huawei.car.motor.hm"},
        "launch_screen": "empty",
        "screens": {"empty": {"root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": []}}},
    })
    dev = ws.device(f"replay:{spec}")
    # Simulate non-replay timing semantics to verify time-based rate-limiting keeps cover detection active past 3 polls
    dev.kind = "hdc"
    fake_now = [100.0]
    monkeypatch.setattr(cr_mod.time, "monotonic", lambda: fake_now[0])

    rt = CapabilityRuntime.open(
        ws, app, dev, kind="login", capability="login", prefix="login",
        granted={"account_state"}, classify=classify_motor_screen,
        sleep=lambda dt: fake_now.__setitem__(0, fake_now[0] + dt),
    )
    monkeypatch.setattr(
        rt, "observe_fast",
        lambda label: ({"obs_id": label, "foreground": app.bundle, "page": {"observation_error": "empty"}}, None),
    )

    probe_calls = []

    def fake_probe(stage=None):
        probe_calls.append(fake_now[0])
        if len(probe_calls) < 4:
            return False, None
        return False, rt.finish("login_authorize_required", reason="检测到华为账号登录授权弹窗", action_required=True)

    monkeypatch.setattr(rt, "probe_unobservable_cover", fake_probe)
    res = rt.poll_until(
        "post", timeout_s=30.0, interval_s=1.0,
        evaluator=lambda obs, tree, kind, detail, n: None,
        challenge_stage="post_submit",
    )
    assert len(probe_calls) == 4, probe_calls
    assert res["status"] == "login_authorize_required" and res["action_required"] is True


def test_coderabbit_absent_never_masks_failed_or_missing_sibling_reads(ws):
    from vpdtest.readrefs import resolve_text
    from vpdtest.verdict import _evaluate_applicable

    steps_missing = {
        "R_CODE": {
            "action": "read", "outcome": "passed", "final_obs": "obs-1",
            "read_binding": {"status": "absent", "obs": "obs-1", "reason": "无编号占位符"},
        },
        "R_EXTRA": {
            "action": "read", "outcome": "failed", "final_obs": "obs-2",
            "read_binding": {"status": "failed", "obs": "obs-2"},
        },
        "S_CHECK": {"action": "wait", "outcome": "passed", "final_obs": "obs-3"},
    }
    # 1) Multi-ref template in resolve_text must NOT return absent when a later ref failed
    res_multi = resolve_text("${read:R_CODE} ${read:R_EXTRA}", steps_missing)
    assert res_multi["status"] == "unknown", res_multi

    steps_error = {
        **steps_missing,
        "R_EXTRA": {
            "action": "read", "outcome": "error", "final_obs": "obs-2",
            "error_class": "read_source_error", "attribution": "tool",
            "read_binding": {"status": "unavailable", "obs": "obs-2"},
        },
    }
    res_err = resolve_text("${read:R_CODE} ${read:R_EXTRA}", steps_error)
    assert res_err["status"] == "error", res_err

    # 2) text_present_any with optional_if_read_absent=True must validate ALL alternatives before exempting
    assertion = {
        "id": "any-code-or-extra",
        "type": "text_present_any",
        "at": "S_CHECK",
        "any": ["${read:R_CODE}", "${read:R_EXTRA}"],
        "optional_if_read_absent": True,
        "oracle_refs": [],
    }
    ev_missing = _evaluate_applicable(assertion, steps_missing, lambda obs_id: None, None, None)
    assert ev_missing["result"] == "pending", ev_missing

    ev_error = _evaluate_applicable(assertion, steps_error, lambda obs_id: None, None, None)
    assert ev_error["result"] == "error", ev_error


def test_issue339_optional_if_read_absent_allows_replay_verified_without_weakening_guards(ws):
    """Issue #339: TC-QK-230-SPOT-NAME with 2 deterministic passed runs where optional code assertions
    are consistently not_applicable must pass replay_basis & dry-run promote to replay_verified,
    while errors still reset stability and all-optional-NA cases still fail closed."""
    from vpdtest import cases as C
    from vpdtest.knowledge import KnowledgeStore

    case = ws.load_case("TC-QK-230-SPOT-NAME")
    h = C.content_hash(case)

    def _row(run_id: str, start_s: int, code_result: str = "not_applicable", code_applicable: bool = False):
        assertions = []
        for a in case["assertions"]:
            is_code = a["id"] in ("first-row-code", "second-row-code")
            if is_code:
                assertions.append({
                    "id": a["id"],
                    "spec_hash": C.assertion_spec_hash(a),
                    "applicable": code_applicable,
                    "verified": code_applicable and code_result in ("pass", "fail"),
                    "result": code_result,
                })
            else:
                assertions.append({
                    "id": a["id"],
                    "spec_hash": C.assertion_spec_hash(a),
                    "applicable": True,
                    "verified": True,
                    "result": "pass",
                })
        return {
            "run_id": run_id,
            "hash": h,
            "ts": f"2026-12-02T09:{start_s:02d}:30Z",
            "verdict": "passed",
            "validation_level": "real_device",
            "oracle_facts": {"app": "qiankun_hm", "app_version": "2.0.4.102", "device_form": "foldable"},
            "started": f"2026-12-02T09:{start_s:02d}:00Z",
            "finished": f"2026-12-02T09:{start_s:02d}:30Z",
            "coverage": {"assertions": assertions},
        }

    # 1) 2 clean replays with optional code assertions consistently not_applicable -> qualifies!
    case["replays"] = [_row("run-1", 10), _row("run-2", 12)]
    basis = C.replay_basis(case)
    assert basis["ok"] is True, basis
    assert basis["product"] == "conforming"
    assert basis["coverage"]["first-row-code"]["count"] == 0
    assert basis["coverage"]["first-row-code"]["not_applicable_count"] == 2
    assert basis["coverage"]["first-row-code"]["optional_if_read_absent"] is True

    # Full candidate -> replay_verified -> regression promotion chain succeeds.
    # 用例在仓内可能已晋级到终态 regression（数据层推进），本测试要验证的是链路本身，
    # 因此显式回到 candidate 起点，而不是依赖仓内当前 status。
    from vpdtest.util import write_json
    write_json(ws.case_path("TC-QK-230-SPOT-NAME"), {**case, "status": "candidate"})
    kn = KnowledgeStore(ws.root)
    preview = C.promote(ws, "TC-QK-230-SPOT-NAME", "replay_verified", kn, dry_run=True)
    assert preview["to"] == "replay_verified"
    rv = C.promote(ws, "TC-QK-230-SPOT-NAME", "replay_verified", kn)
    assert rv["status"] == "replay_verified"
    reg = C.promote(ws, "TC-QK-230-SPOT-NAME", "regression", kn, reviewer="human-reviewer")
    assert reg["status"] == "regression"

    # 2) An intermediate error on the optional assertion still resets consecutive evidence
    case_reset = {**case, "replays": [_row("run-1", 10), _row("run-err", 11, code_result="error", code_applicable=True), _row("run-2", 12)]}
    basis_reset = C.replay_basis(case_reset)
    assert basis_reset["ok"] is False
    assert "first-row-code" in basis_reset["why"]

    # 3) All-optional-not_applicable case (0 applicable verified assertions anywhere) MUST still fail closed
    all_opt_case = {
        **case,
        "assertions": [a for a in case["assertions"] if a.get("optional_if_read_absent") is True],
    }
    all_opt_case["replays"] = [
        {
            "run_id": f"run-opt-{i}",
            "hash": C.content_hash(all_opt_case),
            "verdict": "passed",
            "started": f"2026-12-02T09:{20 + i * 2:02d}:00Z",
            "finished": f"2026-12-02T09:{20 + i * 2:02d}:30Z",
            "coverage": {
                "assertions": [
                    {
                        "id": a["id"],
                        "spec_hash": C.assertion_spec_hash(a),
                        "applicable": False,
                        "verified": False,
                        "result": "not_applicable",
                    }
                    for a in all_opt_case["assertions"]
                ]
            },
        }
        for i in range(2)
    ]
    basis_all_na = C.replay_basis(all_opt_case)
    assert basis_all_na["ok"] is False
    assert "至少须有 1 条必选断言" in basis_all_na["why"]

    # 4) Guard provenance: optional_if_read_absent + false guard MUST NOT count as optional coverage,
    #    whereas optional_if_read_absent + true guard (read absent after guard passed) MUST remain eligible.
    guarded_case = {
        **case,
        "assertions": [
            {**a, "guard": {"condition": "has_code_panel", "equals": True}}
            if a["id"] in ("first-row-code", "second-row-code") else a
            for a in case["assertions"]
        ],
    }
    gh = C.content_hash(guarded_case)

    def _guarded_row(run_id: str, start_s: int, guard_status: str):
        items = []
        for a in guarded_case["assertions"]:
            is_code = a["id"] in ("first-row-code", "second-row-code")
            items.append({
                "id": a["id"],
                "spec_hash": C.assertion_spec_hash(a),
                "applicable": not is_code,
                "verified": not is_code,
                "result": "not_applicable" if is_code else "pass",
                "guard": {"status": guard_status} if is_code else None,
            })
        return {
            "run_id": run_id,
            "hash": gh,
            "ts": f"2026-12-02T09:{start_s:02d}:30Z",
            "verdict": "passed",
            "validation_level": "real_device",
            "started": f"2026-12-02T09:{start_s:02d}:00Z",
            "finished": f"2026-12-02T09:{start_s:02d}:30Z",
            "coverage": {"assertions": items},
        }

    guarded_false = {**guarded_case, "replays": [_guarded_row("g-f-1", 30, "false"), _guarded_row("g-f-2", 32, "false")]}
    basis_gf = C.replay_basis(guarded_false)
    assert basis_gf["ok"] is False
    assert "first-row-code" in basis_gf["why"]

    guarded_true = {**guarded_case, "replays": [_guarded_row("g-t-1", 34, "true"), _guarded_row("g-t-2", 36, "true")]}
    basis_gt = C.replay_basis(guarded_true)
    assert basis_gt["ok"] is True, basis_gt

    # 5) Producer-backed step-when test: evaluate_assertion + verdict.judge
    #    step when=true + read absent -> guard=None -> eligible; step when=false -> guard.status='false' -> rejected
    from vpdtest import verdict as V
    from vpdtest.tree import UiTree

    kn_snap = KnowledgeStore(ws.root).snapshot()
    kn_snap.bind({"app": "qiankun_hm"})
    app = ws.app("qiankun_hm")
    when_case = {
        "id": "TC-SYNTH-WHEN-OPT",
        "app": "qiankun_hm",
        "conditions": {
            "at_search": {
                "kind": "page",
                "true": {"type": "text_present", "text": "搜索"},
                "false": {"type": "text_present", "text": "首页"},
            }
        },
        "steps": [
            {"id": "R_CODE", "action": "read"},
            {"id": "S_BASE", "action": "wait"},
            {"id": "S_STEP", "action": "wait", "when": {"condition": "at_search", "equals": True}},
        ],
        "assertions": [
            {"id": "A_MANDATORY", "at": "S_BASE", "type": "text_present", "text": "结果", "oracle_refs": ["K-QK-TC-059"]},
            {
                "id": "A_OPT_CODE", "at": "S_STEP", "type": "text_present", "text": "${read:R_CODE}",
                "optional_if_read_absent": True, "oracle_refs": ["K-QK-TC-059"],
            },
        ],
    }
    wh = C.content_hash(when_case)
    tree_ok = UiTree({"attributes": {"type": "Column", "bounds": "[0,0][1000,1000]"},
                      "children": [{"attributes": {"type": "Text", "text": "结果", "bounds": "[10,10][200,80]"}, "children": []}]})
    load_obs = lambda _obs_id: ({"obs_id": "obs-1", "state": "qk_spot_search"}, tree_ok)

    def _eval_when_run(run_id: str, start_s: int, step_when_true: bool):
        r_step = {
            "step_id": "R_CODE", "action": "read", "outcome": "passed", "final_obs": "obs-1",
            "read_binding": {"status": "absent", "obs": "obs-1", "reason": "无编号占位"},
        }
        b_step = {"step_id": "S_BASE", "action": "wait", "outcome": "passed", "final_obs": "obs-1"}
        if step_when_true:
            s_step = {"step_id": "S_STEP", "action": "wait", "outcome": "passed", "final_obs": "obs-1"}
        else:
            s_step = {
                "step_id": "S_STEP", "action": "wait", "outcome": "skipped", "final_status": "condition_false",
                "final_obs": "obs-1", "condition": {"status": "false", "reason": "条件不满足"},
            }
        cond_defs = when_case["conditions"]
        by_id = {"R_CODE": r_step, "S_BASE": b_step, "S_STEP": s_step}
        evaluated = [
            V.evaluate_assertion(a, by_id, load_obs, kn_snap, app, cond_defs, spec_hash=C.assertion_spec_hash(a))
            for a in when_case["assertions"]
        ]
        judged = V.case_verdict({"ok": True}, {"ok": True}, [r_step, b_step, s_step], evaluated, kn_snap)
        return {
            "run_id": run_id,
            "hash": wh,
            "ts": f"2026-12-02T09:{start_s:02d}:30Z",
            "verdict": judged["verdict"],
            "validation_level": "real_device",
            "started": f"2026-12-02T09:{start_s:02d}:00Z",
            "finished": f"2026-12-02T09:{start_s:02d}:30Z",
            "coverage": judged["coverage"],
        }

    # Step when=true + read absent -> producer sets guard=None on A_OPT_CODE -> replay_basis passes
    r_true_1, r_true_2 = _eval_when_run("w-t-1", 40, True), _eval_when_run("w-t-2", 42, True)
    opt_row = next(x for x in r_true_1["coverage"]["assertions"] if x["id"] == "A_OPT_CODE")
    assert r_true_1["verdict"] == "passed" and opt_row["result"] == "not_applicable" and opt_row["guard"] is None
    assert C.replay_basis({**when_case, "replays": [r_true_1, r_true_2]})["ok"] is True

    # Step when=false (outcome='skipped') without assertion guard -> producer marks A_OPT_CODE not_run -> rejected
    r_false_1, r_false_2 = _eval_when_run("w-f-1", 44, False), _eval_when_run("w-f-2", 46, False)
    opt_false = next(x for x in r_false_1["coverage"]["assertions"] if x["id"] == "A_OPT_CODE")
    assert opt_false["result"] == "not_run"
    assert C.replay_basis({**when_case, "replays": [r_false_1, r_false_2]})["ok"] is False

    # Producer-backed assertion guard=false (tree shows '首页' -> at_search is false) -> guard.status='false' -> rejected
    tree_home = UiTree({"attributes": {"type": "Column", "bounds": "[0,0][1000,1000]"},
                        "children": [
                            {"attributes": {"type": "Text", "text": "结果", "bounds": "[10,10][200,80]"}, "children": []},
                            {"attributes": {"type": "Text", "text": "首页", "bounds": "[10,90][200,160]"}, "children": []},
                        ]})
    load_home = lambda _obs_id: (
        {
            "obs_id": "obs-home",
            "state": "qk_vpd_home",
            "action_epoch": 0,
            "clock_s": 1.0,
            "scope": {"app": "qiankun_hm", "app_version": "2.0.4.102"},
        },
        tree_home,
    )
    g_when_case = {
        **when_case,
        "assertions": [
            when_case["assertions"][0],
            {**when_case["assertions"][1], "guard": {"condition": "at_search", "equals": True}},
        ],
    }
    gwh = C.content_hash(g_when_case)

    def _eval_guarded_false_run(run_id: str, start_s: int):
        r_step = {"step_id": "R_CODE", "action": "read", "outcome": "passed", "final_obs": "obs-home",
                  "read_binding": {"status": "absent", "obs": "obs-home", "reason": "无编号占位"}}
        b_step = {"step_id": "S_BASE", "action": "wait", "outcome": "passed", "final_obs": "obs-home"}
        s_step = {"step_id": "S_STEP", "action": "wait", "outcome": "skipped", "final_status": "condition_false",
                  "final_obs": "obs-home", "condition": {"status": "false", "reason": "条件不满足"}}
        by_id = {"R_CODE": r_step, "S_BASE": b_step, "S_STEP": s_step}
        evaluated = [
            V.evaluate_assertion(a, by_id, load_home, kn_snap, app, g_when_case["conditions"], spec_hash=C.assertion_spec_hash(a))
            for a in g_when_case["assertions"]
        ]
        judged = V.case_verdict({"ok": True}, {"ok": True}, [r_step, b_step, s_step], evaluated, kn_snap)
        return {
            "run_id": run_id, "hash": gwh, "ts": f"2026-12-02T09:{start_s:02d}:30Z",
            "verdict": judged["verdict"], "validation_level": "real_device",
            "started": f"2026-12-02T09:{start_s:02d}:00Z", "finished": f"2026-12-02T09:{start_s:02d}:30Z",
            "coverage": judged["coverage"],
        }

    gf1, gf2 = _eval_guarded_false_run("gwf-1", 48), _eval_guarded_false_run("gwf-2", 50)
    gwf_opt = next(x for x in gf1["coverage"]["assertions"] if x["id"] == "A_OPT_CODE")
    assert gf1["verdict"] == "passed" and gwf_opt["result"] == "not_applicable"
    assert (gwf_opt["guard"] or {}).get("status") == "false"
    basis_gwf = C.replay_basis({**g_when_case, "replays": [gf1, gf2]})
    assert basis_gwf["ok"] is False and "A_OPT_CODE" in basis_gwf["why"]
