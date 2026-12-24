"""PR-C3 regression tests: atomic capability events.jsonl handoffs, capability_end reason,
login_block_texts classification fallback, and _ensure_car_tab out_of_app guard.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from vpdtest import cli
from vpdtest.capability_runtime import CapabilityRuntime, classify_app_screen
from vpdtest.console import progress
from vpdtest.tree import UiTree
from vpdtest.util import read_json, read_jsonl, write_json
from vpdtest.vpd_nav import _ensure_car_tab, enter_vpd_app, switch_vehicle_app

from test_console import req
from test_console_cache_consistency import records
from test_console_workbench_w2 import served_w2  # noqa: F401
from test_vpd_nav_capabilities import _nav_world


def _ui_tree(texts: list[str], *, extra_children: list[dict] | None = None) -> UiTree:
    children = [
        {"attributes": {"type": "Text", "text": t, "bounds": f"[40,{100 + i * 80}][600,{160 + i * 80}]", "visible": "true"}}
        for i, t in enumerate(texts)
    ]
    if extra_children:
        children.extend(extra_children)
    return UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][1320,2848]", "visible": "true"},
        "children": children,
    })


def _write_events(run_dir: Path, *events: dict) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "events.jsonl"
    path.write_bytes(records(*events))
    return path


# ---- 1. capability_end reason & atomic events.jsonl handoff lookup ----


def test_capability_end_includes_reason_and_never_leaks_secrets(ws, tmp_path, monkeypatch, capsys):
    secret_phone = "13988776655"
    secret_pwd = "TopSecret#PrC3!"
    monkeypatch.setenv("VPD_SECRET_QIANKUN_PHONE", secret_phone)
    monkeypatch.setenv("VPD_SECRET_QIANKUN_PASSWORD", secret_pwd)

    # Trigger a login-required switch-vehicle CLI run on a logged-out login_block_texts screen
    spec = _nav_world(tmp_path, start="qk_welcome_one_click")
    p = Path(spec.split("replay:", 1)[1])
    w = read_json(p)
    w["screens"]["qk_welcome_one_click"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "欢迎登录华为乾崑", "b": [80, 260, 900, 340]},
            {"t": "Button", "text": "本机号码一键登录", "click": True, "b": [80, 1200, 1100, 1320]},
        ]}
    }
    write_json(p, w)

    rc = cli.main([
        "--workspace", str(ws.root), "switch-vehicle",
        "--app", "qiankun_hm", "--device", spec,
        "--vin-tail", "000228", "--authorize", "vehicle_selection",
    ])
    out = json.loads(capsys.readouterr().out)
    assert rc == 2, out
    assert out["status"] == "login_required" and out["action_required"] is True
    assert out["reason"] and "未登录" in out["reason"]
    assert not any(s.get("step", "").startswith("back_to_car_") for s in out["steps"])

    ev_path = ws.runs_dir / out["run"] / "events.jsonl"
    events = read_jsonl(ev_path)
    end_ev = [e for e in events if e.get("event") == "capability_end"][-1]
    assert end_ev["reason"] == out["reason"]
    assert end_ev["action_required"] is True

    # End-to-end console list_handoffs resolves the atomic switch_vehicle run cleanly
    handoffs = progress.list_handoffs(ws.runs_dir)
    assert handoffs["pending_count"] == 1
    item = handoffs["handoffs"][0]
    assert item["source"] == {"record": out["run"]}
    assert item["source_missing"] is False
    assert item["source_file"] == "events.jsonl"
    assert item["title"] == "switch_vehicle (qiankun_hm)"
    assert item["verdict"] == "login_required"
    assert item["action_required"] == out["reason"]
    assert item["display_message"] == out["reason"]

    # Also verify login_app capability_end includes reason on missing_secret without leaking secrets
    from vpdtest.login import login_app
    ws.config["secrets"] = {}
    monkeypatch.delenv("VPD_SECRET_QIANKUN_PHONE", raising=False)
    monkeypatch.delenv("VPD_SECRET_QIANKUN_PASSWORD", raising=False)
    res_login = login_app(ws, ws.app("qiankun_hm"), ws.device(spec), authorize=["account_state"])
    assert res_login["status"] == "missing_secret" and res_login["action_required"] is True
    login_ev_text = (ws.runs_dir / res_login["run"] / "events.jsonl").read_text(encoding="utf-8")
    assert secret_phone not in login_ev_text and secret_pwd not in login_ev_text
    login_end = [e for e in read_jsonl(ws.runs_dir / res_login["run"] / "events.jsonl") if e.get("event") == "capability_end"][-1]
    assert login_end["reason"] == res_login["reason"]
    assert "QIANKUN_PHONE" in login_end["reason"]


def test_lookup_handoff_source_resolves_atomic_events_new_and_historical(tmp_path):
    runs = tmp_path / "runs"

    # 1) New switch_vehicle-* with reason in capability_end
    d_sw_new = runs / "switch_vehicle-20261223-120000-aa01"
    _write_events(
        d_sw_new,
        {"event": "capability_start", "capability": "switch_vehicle", "app": "qiankun_hm", "device": "hdc:D1"},
        {"event": "capability_end", "capability": "switch_vehicle", "status": "blocked",
         "reason": "返回上一页失败：state_indeterminate", "action_required": True},
    )
    info = progress._lookup_handoff_source(runs, {"record": d_sw_new.name})
    assert info == {
        "action_required": "返回上一页失败：state_indeterminate",
        "source_missing": False,
        "display_message": "返回上一页失败：state_indeterminate",
        "source_file": "events.jsonl",
        "title": "switch_vehicle (qiankun_hm)",
        "verdict": "blocked",
    }

    # 2) Historical switch_vehicle-* (pre-PR-C3: capability_end has action_required=True and NO reason)
    d_sw_old = runs / "switch_vehicle-20261223-115641-6b4a"
    _write_events(
        d_sw_old,
        {"event": "capability_start", "capability": "switch_vehicle", "app": "qiankun_hm", "device": "hdc:D1"},
        {"event": "capability_end", "capability": "switch_vehicle", "status": "blocked", "action_required": True},
    )
    info_old = progress._lookup_handoff_source(runs, {"record": d_sw_old.name})
    assert info_old["source_missing"] is False
    assert info_old["source_file"] == "events.jsonl"
    assert info_old["title"] == "switch_vehicle (qiankun_hm)"
    assert info_old["verdict"] == "blocked"
    assert info_old["action_required"] and "action_required=true" in info_old["action_required"]
    assert info_old["display_message"] == info_old["action_required"]

    # 3) Historical/new unlock-* with capability_result (no app field)
    d_ul = runs / "unlock-20261223-110000-bb02"
    _write_events(
        d_ul,
        {"event": "capability_start", "capability": "unlock", "device": "hdc:D1"},
        {"event": "capability_result", "capability": "unlock", "device": "hdc:D1",
         "status": "pin_rejected", "reason": "该设备有未确认的 PIN 尝试，停止自动重入", "action_required": True},
    )
    info_ul = progress._lookup_handoff_source(runs, {"record": d_ul.name})
    assert info_ul == {
        "action_required": "该设备有未确认的 PIN 尝试，停止自动重入",
        "source_missing": False,
        "display_message": "该设备有未确认的 PIN 尝试，停止自动重入",
        "source_file": "events.jsonl",
        "title": "unlock",
        "verdict": "pin_rejected",
    }

    # 4) Chained enter_vpd-* with nested unlock + login before outer enter_vpd capability_end
    d_ev = runs / "enter_vpd-20261223-120100-cc03"
    _write_events(
        d_ev,
        {"event": "capability_start", "capability": "enter_vpd", "app": "qiankun_hm", "device": "hdc:D1"},
        {"event": "capability_start", "capability": "unlock", "device": "hdc:D1"},
        {"event": "capability_result", "capability": "unlock", "status": "unlocked", "action_required": False},
        {"event": "capability_start", "capability": "login", "app": "qiankun_hm", "shared_budget": True},
        {"event": "capability_end", "capability": "login", "status": "logged_in", "action_required": False},
        {"event": "capability_end", "capability": "enter_vpd", "status": "safe_code_required",
         "reason": "命中安全码输入页，已原地保留现场等待人工处理", "action_required": True},
    )
    info_ev = progress._lookup_handoff_source(runs, {"record": d_ev.name})
    assert info_ev["source_missing"] is False
    assert info_ev["title"] == "enter_vpd (qiankun_hm)"
    assert info_ev["verdict"] == "safe_code_required"
    assert "安全码" in info_ev["action_required"]

    # 5) capability_end with action_required=False returns source_missing=False + fallback display_message
    d_ok = runs / "search_spot-20261223-120200-dd04"
    _write_events(
        d_ok,
        {"event": "capability_start", "capability": "search_spot", "app": "qiankun_hm"},
        {"event": "capability_end", "capability": "search_spot", "status": "found", "action_required": False},
    )
    info_ok = progress._lookup_handoff_source(runs, {"record": d_ok.name})
    assert info_ok == {
        "action_required": None,
        "source_missing": False,
        "display_message": "源记录未包含 action_required 文本",
        "source_file": "events.jsonl",
        "title": "search_spot (qiankun_hm)",
        "verdict": "found",
    }

    # 6) start_plan-* with string action_required and capability inherited from capability_start
    d_sp = runs / "start_plan-20261223-120300-ee05"
    _write_events(
        d_sp,
        {"event": "capability_start", "capability": "start_plan", "app": "qiankun_hm"},
        {"event": "capability_end", "status": "blocked", "action_required": "请人工确认路线规划结果"},
    )
    info_sp = progress._lookup_handoff_source(runs, {"record": d_sp.name})
    assert info_sp["source_missing"] is False
    assert info_sp["title"] == "start_plan (qiankun_hm)"
    assert info_sp["action_required"] == "请人工确认路线规划结果"


def test_lookup_handoff_source_precedence_corrupt_lines_oversized_and_symlinks(tmp_path, monkeypatch):
    runs = tmp_path / "runs"

    # 1) Precedence: run.json takes priority over events.jsonl
    d_both = runs / "run-20261223-121000-0001"
    d_both.mkdir(parents=True)
    write_json(d_both / "run.json", {
        "case": {"id": "TC-PREC", "title": "precedence"},
        "verdict": {"verdict": "blocked", "action_required": "来自 run.json"},
    })
    _write_events(
        d_both,
        {"event": "capability_start", "capability": "unlock"},
        {"event": "capability_result", "capability": "unlock", "status": "pin_rejected",
         "reason": "来自 events.jsonl", "action_required": True},
    )
    out_both = progress._lookup_handoff_source(runs, {"record": d_both.name})
    assert out_both["source_file"] == "run.json"
    assert out_both["action_required"] == "来自 run.json"

    # 2) Corrupt summary JSON must NOT fall back to events.jsonl
    d_corrupt_sum = runs / "run-20261223-121001-0002"
    d_corrupt_sum.mkdir(parents=True)
    (d_corrupt_sum / "run.json").write_text("{corrupt", encoding="utf-8")
    _write_events(
        d_corrupt_sum,
        {"event": "capability_start", "capability": "unlock"},
        {"event": "capability_result", "capability": "unlock", "status": "pin_rejected",
         "reason": "不应误用", "action_required": True},
    )
    assert progress._lookup_handoff_source(runs, {"record": d_corrupt_sum.name})["source_missing"] is True

    # 3) Missing summary JSON on non-capability runs (run_start / session_open / corrupt line 1) stays source_missing=True
    for rec_name, start_ev in (
        ("run-20261223-121002-0003", {"event": "run_start", "case": "TC-X"}),
        ("session-20261223-121002-0003", {"event": "session_open", "schema": 1}),
    ):
        d_noncap = runs / rec_name
        _write_events(
            d_noncap,
            start_ev,
            {"event": "capability_start", "capability": "unlock"},
            {"event": "capability_result", "capability": "unlock", "status": "unlocked", "action_required": False},
        )
        assert progress._lookup_handoff_source(runs, {"record": d_noncap.name})["source_missing"] is True

    # 3b) run-* with missing run.json AND corrupt/truncated run_start line 1 still stays source_missing=True
    d_run_corrupt_l1 = runs / "run-20261223-121002-0009"
    d_run_corrupt_l1.mkdir(parents=True)
    (d_run_corrupt_l1 / "events.jsonl").write_bytes(
        b'{"event": "run_start", "truncated\n'
        b'{"event": "capability_start", "capability": "unlock"}\n'
        b'{"event": "capability_result", "capability": "unlock", "status": "pin_rejected", "reason": "nested", "action_required": true}\n'
    )
    assert progress._lookup_handoff_source(runs, {"record": d_run_corrupt_l1.name})["source_missing"] is True

    # 3c) Defense-in-depth: even non-reserved prefix dir with corrupt line 1 + step_done/run_end stays source_missing=True
    d_custom_run = runs / "custom-20261223-121002-0010"
    d_custom_run.mkdir(parents=True)
    (d_custom_run / "events.jsonl").write_bytes(
        b'{corrupt line 1\n'
        b'{"event": "capability_start", "capability": "unlock"}\n'
        b'{"event": "capability_result", "capability": "unlock", "status": "unlocked", "action_required": false}\n'
        b'{"event": "step_done", "step": "S1", "outcome": "passed"}\n'
    )
    assert progress._lookup_handoff_source(runs, {"record": d_custom_run.name})["source_missing"] is True

    # 4) Corrupt JSONL lines (invalid JSON, NaN, bad UTF-8, non-dict, trailing half-line) are tolerated
    d_noisy = runs / "login-20261223-121003-0004"
    d_noisy.mkdir(parents=True)
    (d_noisy / "events.jsonl").write_bytes(
        b'{"event": "capability_start", "capability": "login", "app": "qiankun_hm"}\n'
        b'{broken json\n'
        b'\xff\xfe\xfd\n'
        b'["not", "a", "dict"]\n'
        b'{"event": "capability_end", "status": "bad", "x": NaN}\n'
        b'{"event": "capability_end", "capability": "login", "status": "sms_required", "reason": "\xe9\x9c\x80\xe7\x9f\xad\xe4\xbf\xa1\xe9\xaa\x8c\xe8\xaf\x81", "action_required": true}\n'
        b'{"event": "truncated'
    )
    out_noisy = progress._lookup_handoff_source(runs, {"record": d_noisy.name})
    assert out_noisy["source_missing"] is False
    assert out_noisy["title"] == "login (qiankun_hm)"
    assert out_noisy["verdict"] == "sms_required"
    assert out_noisy["action_required"] == "需短信验证"

    # 5) events.jsonl without capability_end / capability_result -> source_missing=True
    d_no_end = runs / "switch_vehicle-20261223-121004-0005"
    _write_events(
        d_no_end,
        {"event": "capability_start", "capability": "switch_vehicle", "app": "qiankun_hm"},
        {"event": "observe", "obs_id": "obs-0001"},
    )
    assert progress._lookup_handoff_source(runs, {"record": d_no_end.name})["source_missing"] is True

    # 6) Empty events.jsonl & missing events.jsonl & directory named events.jsonl -> source_missing=True
    d_empty = runs / "unlock-empty"
    d_empty.mkdir(parents=True)
    (d_empty / "events.jsonl").write_bytes(b"")
    assert progress._lookup_handoff_source(runs, {"record": d_empty.name})["source_missing"] is True

    d_missing = runs / "unlock-missing"
    d_missing.mkdir(parents=True)
    assert progress._lookup_handoff_source(runs, {"record": d_missing.name})["source_missing"] is True

    d_dir_ev = runs / "unlock-direv"
    (d_dir_ev / "events.jsonl").mkdir(parents=True)
    assert progress._lookup_handoff_source(runs, {"record": d_dir_ev.name})["source_missing"] is True

    # 7) Oversized events.jsonl (> MAX_HANDOFF_EVENTS_BYTES) fails safely without OOM
    assert progress.MAX_HANDOFF_EVENTS_BYTES == 4 * 1024 * 1024
    d_big = runs / "switch_vehicle-big"
    _write_events(
        d_big,
        {"event": "capability_start", "capability": "switch_vehicle", "app": "qiankun_hm", "pad": "x" * 1024},
        {"event": "capability_end", "capability": "switch_vehicle", "status": "blocked",
         "reason": "oversized", "action_required": True},
    )
    monkeypatch.setattr(progress, "MAX_HANDOFF_EVENTS_BYTES", 256)
    assert progress._lookup_handoff_source(runs, {"record": d_big.name})["source_missing"] is True

    # 8) Symlinked events.jsonl is strictly rejected
    ext_ev = tmp_path / "external_events.jsonl"
    ext_ev.write_bytes(records(
        {"event": "capability_start", "capability": "unlock"},
        {"event": "capability_result", "capability": "unlock", "status": "pin_rejected",
         "reason": "leaked", "action_required": True},
    ))
    d_sym = runs / "unlock-symlink"
    d_sym.mkdir(parents=True)
    try:
        (d_sym / "events.jsonl").symlink_to(ext_ev)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert progress._lookup_handoff_source(runs, {"record": d_sym.name})["source_missing"] is True


def test_console_api_handoffs_serves_atomic_runs_read_only(served_w2, tmp_path):
    runs_dir = tmp_path / "runs"
    d_sw = runs_dir / "switch_vehicle-20261223-115641-6b4a"
    _write_events(
        d_sw,
        {"event": "capability_start", "capability": "switch_vehicle", "app": "qiankun_hm"},
        {"event": "capability_end", "capability": "switch_vehicle", "status": "blocked",
         "reason": "未登录，需要人工处理", "action_required": True},
    )
    d_ul = runs_dir / "unlock-20261223-110000-0001"
    _write_events(
        d_ul,
        {"event": "capability_start", "capability": "unlock", "device": "hdc:D1"},
        {"event": "capability_result", "capability": "unlock", "status": "pin_rejected",
         "reason": "PIN 未确认", "action_required": True},
    )
    hdir = runs_dir / ".human-handoffs"
    hdir.mkdir(parents=True)
    ev_sw = "1" * 64
    ev_ul = "2" * 64
    write_json(hdir / f"{ev_sw}.json", {"event_id": ev_sw, "source": {"record": d_sw.name}})
    write_json(hdir / f"{ev_ul}.json", {"event_id": ev_ul, "source": {"record": d_ul.name}})

    box = served_w2(runs_dir=runs_dir)
    r, body = req(box, "GET", "/api/handoffs", headers={"X-VPD-Token": box["token"]})
    assert r.status == 200
    data = json.loads(body)
    assert data["pending_count"] == 2
    by_id = {it["event_id"]: it for it in data["handoffs"]}
    assert by_id[ev_sw]["source_missing"] is False
    assert by_id[ev_sw]["source_file"] == "events.jsonl"
    assert by_id[ev_sw]["title"] == "switch_vehicle (qiankun_hm)"
    assert by_id[ev_sw]["display_message"] == "未登录，需要人工处理"
    assert by_id[ev_ul]["source_missing"] is False
    assert by_id[ev_ul]["title"] == "unlock"
    assert by_id[ev_ul]["verdict"] == "pin_rejected"
    assert by_id[ev_ul]["display_message"] == "PIN 未确认"


# ---- 2. classify_app_screen login_block_texts fallback & _ensure_car_tab out_of_app guard ----


def test_classify_app_screen_login_block_texts_fallback_and_precedence(ws):
    qk = ws.app("qiankun_hm")
    motor = ws.app("motor_hm")
    obs_qk = {"foreground": qk.bundle, "page": {"state": "unknown", "interrupts": []}}
    obs_motor = {"foreground": motor.bundle, "page": {"state": "unknown", "interrupts": []}}

    # HOP-AL00 #390 c10 logged-out screen: 欢迎登录华为乾崑 + 本机号码一键登录 (no 其他登录方式 / 密码登录 / 登录/注册)
    t_one_click = _ui_tree(["欢迎登录华为乾崑", "本机号码一键登录", "193****6576"])
    assert classify_app_screen(qk, obs_qk, t_one_click) == ("one_click", None)

    # Welcome screen without 本机号码一键登录 (even with background 我的车辆 / tab texts) -> logged_out_my, never logged_in
    t_welcome = _ui_tree(["欢迎登录华为乾崑", "我的车辆", "爱车", "ADS", "我的"])
    assert classify_app_screen(qk, obs_qk, t_welcome) == ("logged_out_my", None)

    # motor_hm one-click without 其他登录方式 -> one_click (even if landing state reported)
    obs_motor_land = {"foreground": motor.bundle, "page": {"state": "fx_tab", "interrupts": []}}
    assert classify_app_screen(motor, obs_motor_land, _ui_tree(["本机号码一键登录"])) == ("one_click", None)

    # Precedence: challenges, interrupts, password_form, method_select, one_click, logged_in, landing_tab, unknown
    assert classify_app_screen(qk, obs_qk, _ui_tree(["欢迎登录华为乾崑", "请输入安全码"])) == ("safe_code", None)
    obs_benign = {"foreground": qk.bundle, "page": {"state": "unknown", "interrupts": [{"id": "qk_privacy_terms_dialog"}]}}
    assert classify_app_screen(qk, obs_benign, _ui_tree(["欢迎登录华为乾崑", "用户协议和隐私条款", "同意"])) == (
        "benign_dialog", {"name": "qk_privacy_terms_dialog", "dismiss_text": "同意"}
    )
    t_pwd = _ui_tree(
        ["欢迎登录华为乾崑"],
        extra_children=[{
            "attributes": {
                "type": "TextInput", "text": "", "hint": "请输入密码",
                "bounds": "[40,400][800,480]", "clickable": "true", "enabled": "true", "visible": "true",
            }
        }],
    )
    assert classify_app_screen(qk, obs_qk, t_pwd) == ("password_form", None)
    assert classify_app_screen(qk, obs_qk, _ui_tree(["欢迎登录华为乾崑", "密码登录"])) == ("method_select", None)
    assert classify_app_screen(qk, obs_qk, _ui_tree(["爱车", "ADS", "我的", "我的车辆"])) == ("logged_in", None)
    assert classify_app_screen(motor, obs_motor_land, _ui_tree(["发现"])) == ("landing_tab", None)
    assert classify_app_screen(qk, obs_qk, _ui_tree(["未知占位页"])) == ("unknown", None)
    assert classify_app_screen(motor, obs_motor, _ui_tree(["未知占位页"])) == ("unknown", None)


def test_enter_vpd_and_switch_vehicle_detect_logged_out_welcome_screen_with_zero_backs(ws, tmp_path):
    spec = _nav_world(tmp_path, start="welcome_only")
    p = Path(spec.split("replay:", 1)[1])
    w = read_json(p)
    w["screens"]["welcome_only"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "欢迎登录华为乾崑", "b": [80, 260, 900, 340]},
            {"t": "Button", "text": "本机号码一键登录", "click": True, "b": [80, 1200, 1100, 1320]},
        ]}
    }
    write_json(p, w)
    app = ws.app("qiankun_hm")

    res_sw = switch_vehicle_app(ws, app, ws.device(spec), vin_tail="000228", authorize=["vehicle_selection"])
    assert res_sw["status"] == "login_required" and res_sw["action_required"] is True
    assert not any(s.get("action") == "back" for s in res_sw["steps"])

    res_ev = enter_vpd_app(ws, app, ws.device(spec), auto_login=False)
    assert res_ev["status"] == "login_required" and res_ev["action_required"] is True
    assert not any(s.get("action") == "back" for s in res_ev["steps"])


def test_ensure_car_tab_stops_immediately_on_out_of_app_without_second_blind_back(ws, tmp_path):
    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="unclassified")

    # 1) Single-screen unknown stack: back_to_car_1 exits to launcher -> stops immediately, NO back_to_car_2
    res_sw = switch_vehicle_app(ws, app, ws.device(spec), vin_tail="000228", authorize=["vehicle_selection"])
    assert res_sw["status"] == "blocked"
    assert res_sw["action_required"] is False
    assert "已退至被测应用外" in res_sw["reason"]
    back_steps = [s["step"] for s in res_sw["steps"] if s.get("action") == "back"]
    assert back_steps == ["back_to_car_1"], res_sw["steps"]
    assert not any(s.get("status") == "state_indeterminate" for s in res_sw["steps"])

    # 2) Direct _ensure_car_tab when already out_of_app (confirmed launcher) sends 0 back actions -> blocked, action_required=False
    dev_out = ws.device(spec)
    rt = CapabilityRuntime.open(
        ws, app, dev_out,
        kind="switch_vehicle", capability="switch_vehicle", prefix="sv", granted={"vehicle_selection"},
    )
    obs, tree = rt.observe_fast("sv_out")
    _, _, halted = _ensure_car_tab(rt, obs, tree, 5.0)
    assert halted is not None
    assert halted["status"] == "blocked" and halted["action_required"] is False
    assert halted["actions"] == 0
    assert halted["steps"] == []

    # 3) Direct _ensure_car_tab when foreground query fails (foreground=None) -> indeterminate, action_required=True, 0 backs
    dev_fg_err = ws.device(spec)
    dev_fg_err.state["query_fail"] = ["foreground"]
    rt_err = CapabilityRuntime.open(
        ws, app, dev_fg_err,
        kind="switch_vehicle", capability="switch_vehicle", prefix="sv", granted={"vehicle_selection"},
    )
    obs_err, tree_err = rt_err.observe_fast("sv_fg_err")
    assert obs_err["foreground"] is None and obs_err.get("foreground_error") == "command_failed"
    _, _, halted_err = _ensure_car_tab(rt_err, obs_err, tree_err, 5.0)
    assert halted_err is not None
    assert halted_err["status"] == "indeterminate" and halted_err["action_required"] is True
    assert halted_err["error_class"] == "command_failed"
    assert halted_err["trigger_status"] == "state_indeterminate"
    assert halted_err["execution_error"]["error_class"] == "command_failed"
    assert halted_err["actions"] == 0 and halted_err["steps"] == []

    # 4) Foreground query fails right after back_to_car_1 -> indeterminate, action_required=True, NO back_to_car_2
    from vpdtest.devices.replay import ReplayDevice
    dev_post_err = ws.device(spec)
    dev_post_err.launch(app.bundle, app.ability)
    orig_key = dev_post_err.key

    def key_then_fg_fail(name: str):
        res_k = orig_key(name)
        if name == "back":
            dev_post_err.state["query_fail"] = ["foreground"]
        return res_k

    dev_post_err.key = key_then_fg_fail  # type: ignore[method-assign]
    res_post_err = switch_vehicle_app(ws, app, dev_post_err, vin_tail="000228", authorize=["vehicle_selection"])
    assert res_post_err["status"] == "indeterminate" and res_post_err["action_required"] is True
    assert res_post_err["error_class"] == "command_failed"
    assert [s["step"] for s in res_post_err["steps"] if s.get("action") == "back"] == ["back_to_car_1"]
    assert isinstance(dev_post_err, ReplayDevice)


def test_ensure_car_tab_preserves_multihop_back_benign_dialog_and_post_back_challenges(ws, tmp_path):
    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="car_tab", post_vin_screen="car_tab_k89")
    p = Path(spec.split("replay:", 1)[1])
    w = read_json(p)
    w["screens"]["sub_1"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "详情子页一", "b": [100, 100, 500, 160]},
        ]}
    }
    w["screens"]["sub_2"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "详情子页二", "b": [100, 100, 500, 160]},
        ]}
    }
    w["screens"]["sub_with_dlg"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "请下载车辆资源包", "b": [100, 500, 600, 560]},
            {"t": "Button", "text": "下次再说", "click": True, "go": "car_tab", "b": [200, 600, 500, 660]},
        ]}
    }
    w["screens"]["welcome_one_click"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "欢迎登录华为乾崑", "b": [80, 260, 900, 340]},
            {"t": "Button", "text": "本机号码一键登录", "click": True, "b": [80, 1200, 1100, 1320]},
        ]}
    }
    write_json(p, w)

    # 1) Valid 2-hop back navigation from nested subpages back to car_tab -> switched cleanly
    dev_multi = ws.device(spec)
    dev_multi.launch(app.bundle, app.ability)
    dev_multi.state["stack"] = ["car_tab", "sub_1", "sub_2"]
    res_multi = switch_vehicle_app(ws, app, dev_multi, vin_tail="000228", authorize=["vehicle_selection"])
    assert res_multi["status"] == "switched", res_multi
    assert [s["step"] for s in res_multi["steps"] if s.get("action") == "back"] == ["back_to_car_1", "back_to_car_2"]

    # 2) Benign dialog during _ensure_car_tab is dismissed and converges to car_tab
    dev_dlg = ws.device(spec)
    dev_dlg.launch(app.bundle, app.ability)
    dev_dlg.state["stack"] = ["sub_with_dlg"]
    res_dlg = switch_vehicle_app(ws, app, dev_dlg, vin_tail="000228", authorize=["vehicle_selection"])
    assert res_dlg["status"] == "switched", res_dlg
    assert any("dismiss_" in s["step"] for s in res_dlg["steps"]), res_dlg["steps"]

    # 3) Back revealing logged-out welcome screen -> login_required (action_required=True)
    dev_lo = ws.device(spec)
    dev_lo.launch(app.bundle, app.ability)
    dev_lo.state["stack"] = ["welcome_one_click", "sub_1"]
    res_lo = switch_vehicle_app(ws, app, dev_lo, vin_tail="000228", authorize=["vehicle_selection"])
    assert res_lo["status"] == "login_required" and res_lo["action_required"] is True, res_lo

    # 4) Back revealing sms_verify -> sms_required (action_required=True)
    dev_sms = ws.device(spec)
    dev_sms.launch(app.bundle, app.ability)
    dev_sms.state["stack"] = ["sms_verify", "sub_1"]
    res_sms = switch_vehicle_app(ws, app, dev_sms, vin_tail="000228", authorize=["vehicle_selection"])
    assert res_sms["status"] == "sms_required" and res_sms["action_required"] is True, res_sms


def _add_car_tab_digital_key_overlay(world_path: Path) -> None:
    w = read_json(world_path)
    car_children = w["screens"]["car_tab"]["root"]["children"]
    overlay_root = {
        "t": "Column", "b": [0, 0, 1320, 2848],
        "children": [
            *car_children,
            {"t": "Dialog", "click": True, "b": [0, 107, 1320, 2848], "children": [
                {"t": "Column", "b": [260, 1000, 1060, 1500], "children": [
                    {"t": "Text", "text": "数字钥匙开通邀请", "b": [340, 1080, 980, 1140]},
                    {"t": "Button", "text": "取消", "click": True, "go": "car_tab", "b": [360, 1340, 600, 1440]},
                    {"t": "Button", "text": "开通", "click": True, "go": "veh_list", "b": [720, 1340, 960, 1440]},
                ]},
            ]},
        ],
    }
    w["screens"]["car_tab_with_dk_invite"] = {"root": overlay_root}
    w["screens"]["sub_to_dk_car"] = {
        "root": {"t": "Column", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Text", "text": "爱车", "click": True, "go": "car_tab_with_dk_invite", "b": [550, 2620, 720, 2720]},
        ]}
    }
    write_json(world_path, w)


def test_switch_vehicle_dismisses_digital_key_invite_overlay_on_car_tab_arrival(ws, tmp_path):
    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="sub_to_dk_car", post_vin_screen="car_tab_k89")
    world_path = Path(spec.split("replay:", 1)[1])
    _add_car_tab_digital_key_overlay(world_path)

    dev = ws.device(spec)
    taps = []
    orig_tap = dev.tap
    dev.tap = lambda x, y: (taps.append((x, y)), orig_tap(x, y))[1]
    dev.launch(app.bundle, app.ability)
    res = switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"], sleep=lambda _: None)
    assert res["status"] == "switched", res
    assert any(s["step"] == "dismiss_qk_digital_key_invite" for s in res["steps"]), res["steps"]
    # Ensure tap hit 取消 [360..600], never 开通 [720..960]
    modal_taps = [(x, y) for x, y in taps if 1340 <= y <= 1440]
    assert len(modal_taps) == 1 and 360 <= modal_taps[0][0] <= 600, modal_taps


def test_switch_vehicle_retries_open_vehicle_list_once_when_blocked_unsent_by_async_benign_dialog(
    ws, tmp_path, monkeypatch
):
    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="car_tab", post_vin_screen="car_tab_k89")
    world_path = Path(spec.split("replay:", 1)[1])
    _add_car_tab_digital_key_overlay(world_path)

    dev = ws.device(spec)
    taps = []
    orig_tap = dev.tap
    dev.tap = lambda x, y: (taps.append((x, y)), orig_tap(x, y))[1]
    dev.launch(app.bundle, app.ability)

    orig_send_tap = CapabilityRuntime.send_tap
    triggered = {"done": False}

    def fake_send_tap(self, step_name, target_ref, tree, obs, **kwargs):
        if step_name == "open_vehicle_list" and not triggered["done"]:
            triggered["done"] = True
            # Simulate an async digital-key invite overlay popping up right before tap dispatch.
            dev.state["stack"] = ["car_tab_with_dk_invite"]
            rec = {"step": step_name, "target": str(target_ref), "status": "target_obscured",
                   "sent": False, "action_required": False}
            self.steps.append(rec)
            return False, rec
        return orig_send_tap(self, step_name, target_ref, tree, obs, **kwargs)

    monkeypatch.setattr(CapabilityRuntime, "send_tap", fake_send_tap)
    res = switch_vehicle_app(ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"], sleep=lambda _: None)
    assert res["status"] == "switched", res
    names = [s["step"] for s in res["steps"]]
    assert "open_vehicle_list" in names
    assert "open_dismiss_qk_digital_key_invite" in names
    assert names.count("open_vehicle_list_retry") == 1
    modal_taps = [(x, y) for x, y in taps if 1340 <= y <= 1440]
    assert len(modal_taps) == 1 and 360 <= modal_taps[0][0] <= 600, modal_taps


def test_clear_benign_dialogs_respects_interrupt_settle_s(ws, tmp_path):
    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="car_tab", post_vin_screen="car_tab_k89")
    world_path = Path(spec.split("replay:", 1)[1])
    _add_car_tab_digital_key_overlay(world_path)
    w = read_json(world_path)
    w["launch_screen"] = "car_tab_with_dk_invite"
    write_json(world_path, w)

    sleeps: list[float] = []
    dev = ws.device(spec)
    dev.launch(app.bundle, app.ability)
    res = switch_vehicle_app(
        ws, app, dev, vin_tail="000228", authorize=["vehicle_selection"],
        sleep=sleeps.append,
    )
    assert res["status"] == "switched", res
    assert any(s["step"] == "pre_dismiss_qk_digital_key_invite" for s in res["steps"]), res["steps"]
    assert 1.0 in sleeps, sleeps


def test_enter_vpd_dismisses_async_benign_dialog_on_scroll_ads_and_tap_ads_retry(ws, tmp_path, monkeypatch):
    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path, start="car_tab", ads_scrolled=True)
    world_path = Path(spec.split("replay:", 1)[1])
    _add_car_tab_digital_key_overlay(world_path)
    w = read_json(world_path)
    w["screens"]["car_tab"]["on_swipe_up"] = "car_tab_ads_with_dk"
    w["screens"]["car_tab_ads_with_dk"] = {
        "root": {
            "t": "Column", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Text", "text": "爱车", "sel": True, "click": True, "b": [550, 2620, 720, 2720]},
                {"t": "Text", "text": "ADS", "click": True, "go": "vpd_home", "b": [320, 2620, 460, 2720]},
                {"t": "Dialog", "click": True, "b": [0, 107, 1320, 2848], "children": [
                    {"t": "Column", "b": [260, 1000, 1060, 1500], "children": [
                        {"t": "Text", "text": "数字钥匙开通邀请", "b": [340, 1080, 980, 1140]},
                        {"t": "Button", "text": "取消", "click": True, "go": "car_tab_ads_ready", "b": [360, 1340, 600, 1440]},
                        {"t": "Button", "text": "开通", "click": True, "go": "veh_list", "b": [720, 1340, 960, 1440]},
                    ]},
                ]},
            ],
        }
    }
    w["screens"]["car_tab_ads_ready"] = {
        "root": {
            "t": "Column", "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Text", "text": "爱车", "sel": True, "click": True, "b": [550, 2620, 720, 2720]},
                {"t": "Text", "text": "ADS", "click": True, "go": "vpd_home", "b": [320, 2620, 460, 2720]},
            ],
        }
    }
    write_json(world_path, w)

    dev = ws.device(spec)
    taps: list[tuple[int, int]] = []
    orig_tap = dev.tap
    dev.tap = lambda x, y: (taps.append((x, y)), orig_tap(x, y))[1]
    dev.launch(app.bundle, app.ability)

    orig_send_tap = CapabilityRuntime.send_tap
    triggered = {"done": False}

    def fake_send_tap(self, step_name, target_ref, tree, obs, **kwargs):
        if step_name == "tap_ads" and not triggered["done"]:
            triggered["done"] = True
            dev.state["stack"] = ["car_tab_ads_with_dk"]
            rec = {"step": step_name, "target": str(target_ref), "status": "target_obscured",
                   "sent": False, "action_required": False}
            self.steps.append(rec)
            return False, rec
        return orig_send_tap(self, step_name, target_ref, tree, obs, **kwargs)

    monkeypatch.setattr(CapabilityRuntime, "send_tap", fake_send_tap)
    res = enter_vpd_app(ws, app, dev, sleep=lambda _: None)
    assert res["status"] == "ready", res
    names = [s["step"] for s in res["steps"]]
    assert "ads_dismiss_qk_digital_key_invite" in names, names
    assert "tap_ads" in names and "tap_ads_dismiss_qk_digital_key_invite" in names, names
    assert names.count("tap_ads_retry") == 1, names
    modal_taps = [(x, y) for x, y in taps if 1340 <= y <= 1440]
    assert len(modal_taps) == 2 and all(360 <= x <= 600 for x, _ in modal_taps), modal_taps

