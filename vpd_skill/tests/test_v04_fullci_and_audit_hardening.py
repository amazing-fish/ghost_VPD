"""Regression tests for v0.4 full-CI fixes, handoff lookup, corrupt fallback, HDC/Console hardening, and pure-Image switch-vehicle."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from vpdtest import cli, evidence, explore, login, report, report_html, report_model, vpd_nav
from vpdtest.console import progress
from vpdtest.console.server import Console, serve
from vpdtest.devices import DeviceResult
from vpdtest.devices.harmony_hdc import HdcDevice
from vpdtest.dispatch import Dispatcher
from vpdtest.observe import RunStore
from vpdtest.tree import UiTree
from vpdtest.util import read_json, write_json

from test_console import FakeDevice, req
from test_console_cache_consistency import records
from test_vpd_nav_capabilities import _nav_world

_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _write_ok_and_corrupt_obs(rdir: Path) -> None:
    obs1 = rdir / "obs" / "obs-0001"
    obs2 = rdir / "obs" / "obs-0002"
    obs1.mkdir(parents=True, exist_ok=True)
    obs2.mkdir(parents=True, exist_ok=True)
    (obs1 / "screen.png").write_bytes(_PNG_1X1)
    write_json(obs1 / "observation.json", {
        "obs_id": "obs-0001",
        "ts": "2026-12-22T00:00:00Z",
        "foreground": "app.test",
        "page": {"state": "home"},
        "tree": {"status": "ok"},
        "screenshot": {"status": "ok", "path": "obs/obs-0001/screen.png", "sha256": "abc123"},
    })
    (obs2 / "observation.json").write_text('{"broken": ', encoding="utf-8")


# ---- 1. Console /api/handoffs nested action_required & dict case ----
def test_lookup_handoff_source_resolves_nested_run_suite_bool_and_dict_case(tmp_path):
    runs = tmp_path / "runs"

    # Real runner run.json shape: nested verdict.action_required + dict case
    r_run = runs / "run-20261222-111800-496c"
    r_run.mkdir(parents=True)
    write_json(r_run / "run.json", {
        "case": {"id": "TC-QK-243", "title": "停车场楼层列表"},
        "verdict": {"verdict": "pending", "action_required": "步骤 S4.1 需人工确认当前页面"},
    })
    out_run = progress._lookup_handoff_source(runs, {"record": r_run.name})
    assert out_run["source_missing"] is False
    assert out_run["action_required"] == "步骤 S4.1 需人工确认当前页面"
    assert out_run["display_message"] == "步骤 S4.1 需人工确认当前页面"
    assert out_run["title"] == "TC-QK-243 停车场楼层列表"
    assert out_run["verdict"] == "pending"

    # suite_summary.json deferred_handovers shape: suite_action_required.summary
    r_suite = runs / "suite-20261222-120000-aaaa"
    r_suite.mkdir(parents=True)
    write_json(r_suite / "suite_summary.json", {
        "suite": "k89_smoke",
        "suite_action_required": {"status": "deferred", "summary": "共 1 条独立用例记录人工核对项"},
    })
    out_suite = progress._lookup_handoff_source(runs, {"record": r_suite.name})
    assert out_suite["action_required"] == "共 1 条独立用例记录人工核对项"
    assert out_suite["title"] == "k89_smoke"

    # bool action_required=True + reason
    r_bool = runs / "explore-20261222-120001-bbbb"
    r_bool.mkdir(parents=True)
    write_json(r_bool / "exploration.json", {
        "goal": "登录验证",
        "action_required": True,
        "reason": "遇短信验证码需人工处理",
        "verdict": {"verdict": "blocked"},
    })
    out_bool = progress._lookup_handoff_source(runs, {"record": r_bool.name})
    assert out_bool["action_required"] == "遇短信验证码需人工处理"
    assert out_bool["title"] == "登录验证"
    assert out_bool["verdict"] == "blocked"

    # bool action_required=True without reason still produces non-empty fallback message
    r_bool_bare = runs / "session-20261222-120002-cccc"
    r_bool_bare.mkdir(parents=True)
    write_json(r_bool_bare / "session_report.json", {"action_required": True})
    out_bare = progress._lookup_handoff_source(runs, {"record": r_bool_bare.name})
    assert out_bare["action_required"] and "action_required=true" in out_bare["action_required"]


# ---- 2. Corrupt-observation fallback preserved end-to-end across run / explore / session ----
def test_corrupt_observation_fallback_preserved_end_to_end_across_run_explore_session(tmp_path):
    # Run (terminal_observation AND last_step paths)
    rdir = tmp_path / "run-corrupt-e2e"
    _write_ok_and_corrupt_obs(rdir)
    for steps in ([], [{"step_id": "S1", "action": "tap", "outcome": "passed", "final_obs": "obs-0001"},
                       {"step_id": "S2", "action": "tap", "outcome": "blocked", "final_obs": "obs-0002"}]):
        run = {
            "run_id": rdir.name,
            "case": {"id": "TC-CORRUPT", "title": "corrupt check"},
            "app": {"id": "test_app", "bundle": "app.test"},
            "device": {"serial": "s1"},
            "verdict": {"verdict": "blocked", "label": "阻塞", "findings": [], "alerts": []},
            "steps": steps,
            "cleanup": [],
            "assertions": [],
        }
        ev = evidence.collect_run_verdict_evidence(run, rdir)
        assert len(ev) == 1
        assert ev[0]["obs_id"] == "obs-0001"
        assert ev[0]["fallback_from_corrupt"] is True
        assert ev[0]["corrupt_observations_skipped"] == ["obs-0002"]
        run["verdict_evidence"] = ev
        run["metrics"] = evidence.collect_run_metrics(run, rdir)
        model = report_model.build_run_model(run)
        assert any(b.code == "corrupt_evidence_fallback" for b in model.banners)
        assert "已从损坏观测回退" in report.render_run(run)
        assert "已从损坏观测回退" in report_html.render_run_html(run, rdir)

    # Explore (empty entries AND corrupt final_obs)
    edir = tmp_path / "explore-corrupt-e2e"
    _write_ok_and_corrupt_obs(edir)
    exp = {
        "run_id": edir.name,
        "app": "test_app",
        "start": "home",
        "goal": "corrupt explore",
        "exit": {"reason": "tool_error", "final_obs": "obs-0002"},
        "states": {},
        "transitions": [],
        "skipped": [],
        "anomalies": [],
        "anomaly_records": [],
    }
    exp["verdict"] = evidence.classify_explore_verdict(exp)
    exp["verdict_evidence"] = evidence.collect_explore_verdict_evidence(exp, edir)
    exp["metrics"] = explore._explore_metrics(exp, edir, 120.0)
    assert any(e.get("fallback_from_corrupt") is True and e.get("corrupt_observations_skipped") == ["obs-0002"]
               for e in exp["verdict_evidence"])
    assert exp["metrics"]["corrupt_observations"] == 1
    assert "已从损坏观测回退" in report.render_exploration(exp)
    assert "已从损坏观测回退" in report_html.render_exploration_html(exp, edir)

    # Session
    sdir = tmp_path / "session-corrupt-e2e"
    _write_ok_and_corrupt_obs(sdir)
    sev = evidence.collect_session_evidence({"actions": 0, "items": []}, sdir)
    assert sev["verdict_evidence"][0]["fallback_from_corrupt"] is True
    assert sev["verdict_evidence"][0]["corrupt_observations_skipped"] == ["obs-0002"]
    assert sev["metrics"]["corrupt_observations"] == 1
    summary = {"session": sdir.name, "goal": "corrupt session", **sev}
    assert "已从损坏观测回退" in report.render_session(summary)
    assert "已从损坏观测回退" in report_html.render_session_html(summary, sdir)


# ---- 3. HdcDevice bundle validation across launch / stop / app_version / process_alive / foreground_and_alive / dump_tree ----
def test_hdc_bundle_validation_accepts_valid_and_fails_closed_on_unsafe_tokens(tmp_path):
    dev = HdcDevice.__new__(HdcDevice)
    calls = []

    def fake_shell(*args, op="", **_kw):
        calls.append((args, op))
        return DeviceResult(op, True, True, raw="start ability successfully.")

    dev._shell = fake_shell
    dev._run = lambda *a, **kw: (_ for _ in ()).throw(AssertionError("_run must not be called"))

    for good in ("com.yinwang.qiankunapp.hm", "app.huawei.hmos.motor", "com.example.app_1", "com.my-app.v2"):
        assert dev.launch(good, "EntryAbility").ok
        assert dev.stop(good).ok

    before = len(calls)
    bad_bundles = ("", None, "-b", "--help", "com.app;id", "com.app foo", "com.app:mod", "com.app/bar", "$(id)")
    for bad in bad_bundles:
        r_launch = dev.launch(bad, "EntryAbility")
        assert not r_launch.ok and not r_launch.sent and r_launch.error_class == "invalid_step"
        r_stop = dev.stop(bad)
        assert not r_stop.ok and not r_stop.sent and r_stop.error_class == "invalid_step"
        assert dev.app_version(bad) is None and dev.version_query_error["error_class"] == "invalid_step"
        assert dev.process_alive(bad) is None and dev.process_query_error["error_class"] == "invalid_step"
        assert dev.foreground_and_alive(bad) == (None, None)
        assert dev.last_query_error == "invalid_step" and dev.process_query_error["error_class"] == "invalid_step"
        r_tree = dev.dump_tree(bad, tmp_path / "tree.json")
        assert not r_tree.ok and not r_tree.sent and r_tree.error_class == "invalid_step"
    assert len(calls) == before


# ---- 4. Console URL token strip, _stream security headers, and symlink guards ----
def test_console_page_strips_url_token_after_both_scripts_read_token():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js required")
    page = Path(__file__).parents[1].joinpath("vpdtest", "console", "page.html").read_text(encoding="utf-8")
    scripts = re.findall(r'<script nonce="\{\{NONCE\}\}">(.*?)</script>', page, re.S)
    assert len(scripts) == 2
    s1_init = "\n".join(line for line in scripts[0].splitlines()[:6] if "TOKEN" in line or "replaceState" in line)
    s2_init = "\n".join(line for line in scripts[1].splitlines()[:6] if "TOKEN" in line or "replaceState" in line)
    js = f"""
const assert = require('node:assert/strict');
const location = {{ search: '?token=secret-console-tok' }};
const replaced = [];
const history = {{ replaceState(state, title, url) {{ replaced.push([state, title, url]); location.search = ''; }} }};
const tokens = [];
(() => {{ {s1_init}; tokens.push(TOKEN); }})();
(() => {{ {s2_init}; tokens.push(TOKEN); }})();
assert.deepEqual(tokens, ['secret-console-tok', 'secret-console-tok']);
assert.deepEqual(replaced, [[null, '', '/']]);
assert.equal(location.search, '');
"""
    subprocess.run([node, "-e", js], check=True, capture_output=True, text=True, timeout=15)


def test_console_stream_headers_and_list_detail_symlink_guards(tmp_path):
    real_runs = tmp_path / "real_runs"
    real_runs.mkdir()
    outside = tmp_path / "outside_secret"
    outside.mkdir()
    (outside / "events.jsonl").write_bytes(records({"event": "run_start", "case": "SECRET"}))
    (outside / "report.md").write_text("SECRET_REPORT", encoding="utf-8")

    # Good run + symlinked run_dir + real run with symlinked events.jsonl & report.md
    good = real_runs / "run-good"
    good.mkdir()
    (good / "events.jsonl").write_bytes(records({"event": "run_start", "case": "GOOD"}, {"event": "run_end", "verdict": "passed"}))

    sym_dir = real_runs / "run-symdir"
    sym_files = real_runs / "run-symfiles"
    sym_files.mkdir()
    link_runs = tmp_path / "link_runs"
    try:
        sym_dir.symlink_to(outside, target_is_directory=True)
        (sym_files / "events.jsonl").symlink_to(outside / "events.jsonl")
        (sym_files / "report.md").symlink_to(outside / "report.md")
        link_runs.symlink_to(real_runs, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")

    rows = {r["run_id"]: r for r in progress.list_runs(link_runs)}
    assert "run-good" in rows and rows["run-good"]["state"] == "finished"
    assert "run-symdir" not in rows
    assert progress.detail(link_runs, "run-symdir") is None

    bad_detail = progress.detail(link_runs, "run-symfiles")
    assert bad_detail is not None and bad_detail["state"] == "unknown"
    assert bad_detail["events"] == 0 and bad_detail["report"] is None
    assert {"source": "events.jsonl", "reason": "unreadable"} in bad_detail["read_errors"]
    assert {"source": "report.md", "reason": "unreadable"} in bad_detail["read_errors"]

    # _stream() security headers
    dev = FakeDevice()
    con = Console(dev, RunStore(real_runs, kind="console"), real_runs, allow_input=False)
    ready, stop, box = threading.Event(), threading.Event(), {}
    th = threading.Thread(
        target=serve, args=(con, "127.0.0.1", 0),
        kwargs={"on_ready": lambda url, port: (box.update(url=url, port=port), ready.set()), "stop": stop},
        daemon=True,
    )
    th.start()
    try:
        assert ready.wait(5)
        tk = box["url"].split("token=", 1)[1]
        deadline = time.time() + 5
        while time.time() < deadline and req(box, "GET", f"/frame.jpg?token={tk}")[0].status != 200:
            time.sleep(0.05)
        r, chunk = req(box, "GET", f"/stream?token={tk}", stream=True)
        assert r.status == 200 and chunk.startswith(b"--vpdframe")
        assert r.getheader("Referrer-Policy") == "no-referrer"
        assert r.getheader("X-Frame-Options") == "DENY"
        assert r.getheader("Content-Security-Policy") == "frame-ancestors 'none'"
    finally:
        stop.set()
        th.join(10)


# ---- 5. Pure-Image _confirm_car VIN reverify + epoch + description-only loading + CLI help ----
def test_issue376_switch_vehicle_pure_image_header_falls_back_to_vin_reverify(ws, tmp_path):
    app = ws.app("qiankun_hm")
    spec = _nav_world(tmp_path / "img_hdr", start="veh_list_img")
    p = spec.split("replay:", 1)[1]
    w = read_json(p)

    def _image_car_screen(reopen_target: str | None):
        img_node = {"t": "Image", "click": True, "b": [40, 180, 420, 260]}
        if reopen_target:
            img_node["go"] = reopen_target
        return {
            "root": {
                "t": "Column", "b": [0, 0, 1320, 2848],
                "children": [
                    {"t": "Image", "id": "vehicleListBgImg", "b": [0, 0, 1320, 160]},
                    {"t": "Column", "b": [0, 160, 1320, 320], "children": [
                        {"t": "Row", "b": [0, 160, 1320, 260], "children": [
                            {"t": "Row", "b": [40, 180, 420, 260], "children": [img_node]},
                        ]},
                    ]},
                    {"t": "Text", "text": "车锁", "b": [100, 1500, 220, 1560]},
                    {"t": "Row", "b": [0, 2600, 1320, 2760], "children": [
                        {"t": "Text", "text": "爱车", "sel": True, "click": True, "b": [550, 2620, 720, 2720]},
                    ]},
                ],
            }
        }

    def _veh_list(cards):
        return {
            "root": {"t": "Column", "b": [0, 0, 1008, 2232], "children": [
                {"t": "Text", "text": "选择车辆", "b": [40, 120, 320, 180]},
                {"t": "List", "click": False, "b": [0, 200, 1008, 1900], "children": [
                    {"t": "ListItem", "click": True, "go": go, "b": [0, 255 + i * 225, 1008, 450 + i * 225], "children": [
                        {"t": "Text", "text": name, "b": [94, 260 + i * 225, 300, 300 + i * 225]},
                        {"t": "Text", "text": f"车架号 {vin}(后六位)", "b": [94, 340 + i * 225, 453, 390 + i * 225]},
                    ]}
                    for i, (name, vin, go) in enumerate(cards)
                ]},
            ]}
        }

    w["screens"]["car_img_ok"] = _image_car_screen("veh_list_after_ok")
    w["screens"]["car_img_bad"] = _image_car_screen("veh_list_after_bad")
    w["screens"]["car_img_stuck"] = _image_car_screen(None)
    w["screens"]["veh_list_img"] = _veh_list([("启境 GX7", "S00133", "car_img_ok"), ("问界 F3", "279452", "car_img_bad")])
    w["screens"]["veh_list_img_bad"] = _veh_list([("启境 GX7", "S00133", "car_img_bad")])
    w["screens"]["veh_list_img_stuck"] = _veh_list([("启境 GX7", "S00133", "car_img_stuck")])
    w["screens"]["veh_list_after_ok"] = _veh_list([("启境 GX7", "S00133", "car_img_ok"), ("问界 F3", "279452", "car_img_bad")])
    w["screens"]["veh_list_after_bad"] = _veh_list([("问界 F3", "279452", "car_img_bad"), ("启境 GX7", "S00133", "car_img_ok")])
    write_json(p, w)

    # A) Pure-Image header -> reopen list confirms VIN -> back to car_tab -> switched + vin_reverified
    dev_ok = ws.device(spec)
    dev_ok.launch(app.bundle, app.ability)
    res_ok = vpd_nav.switch_vehicle_app(ws, app, dev_ok, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res_ok["status"] == "switched" and res_ok["vin_reverified"] is True, res_ok
    assert res_ok["current_vehicle"] == "启境 GX7"
    assert dev_ok.current_screen() == "car_img_ok"

    # B) Top card VIN mismatch -> fail-closed unconfirmed
    dev_bad = ws.device(spec)
    dev_bad.launch(app.bundle, app.ability)
    dev_bad.state["stack"] = ["veh_list_img_bad"]
    res_bad = vpd_nav.switch_vehicle_app(ws, app, dev_bad, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res_bad["status"] == "unconfirmed" and res_bad["action_required"] is True, res_bad
    assert res_bad["vin_reverified"] is False

    # C) Reopening list fails/times out -> fail-closed unconfirmed
    dev_stuck = ws.device(spec)
    dev_stuck.launch(app.bundle, app.ability)
    dev_stuck.state["stack"] = ["veh_list_img_stuck"]
    res_stuck = vpd_nav.switch_vehicle_app(ws, app, dev_stuck, vin_tail="S00133", authorize=["vehicle_selection"])
    assert res_stuck["status"] == "unconfirmed" and res_stuck["action_required"] is True, res_stuck
    assert res_stuck["vin_reverified"] is False


def test_input_text_passes_observed_action_epoch_loading_desc_and_cli_help(ws, tmp_path, monkeypatch):
    # Description-only search spinner detected by _has_loading_marker
    desc_tree = UiTree({
        "attributes": {"type": "Column", "bounds": "[0,0][1008,2232]"},
        "children": [
            {"attributes": {"type": "LoadingProgress", "text": "", "description": "搜索中...", "bounds": "[450,900][550,1000]"},
             "children": []},
        ],
    })
    assert vpd_nav._has_loading_marker(desc_tree, vpd_nav._LOADING_MARKERS) is True

    # Both search_spot_app and login_app pass observed_action_epoch on input_text tap
    seen_epochs: list[tuple[str, object]] = []
    orig_send = Dispatcher.send

    def spy_send(self, op, *args, **kwargs):
        if op == "input_text":
            tap = kwargs.get("tap") or {}
            seen_epochs.append((tap.get("target_ref"), tap.get("observed_action_epoch")))
        return orig_send(self, op, *args, **kwargs)

    monkeypatch.setattr(Dispatcher, "send", spy_send)

    # Exercise search_spot_app input_text
    spec_s = _nav_world(tmp_path / "ss_epoch", start="spot_search")
    p_s = spec_s.split("replay:", 1)[1]
    w_s = read_json(p_s)
    w_s["screens"]["spot_search"] = {
        "root": {"t": "RelativeContainer", "id": "SearchPoiPage", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Search", "id": "search_input", "b": [40, 80, 1100, 180], "children": [
                {"t": "SearchField", "id": "__SearchField__search_input", "text": "",
                 "b": [50, 90, 1080, 170], "click": True}
            ]},
        ]}
    }
    write_json(p_s, w_s)
    app = ws.app("qiankun_hm")
    dev_s = ws.device(spec_s)
    dev_s.launch(app.bundle, app.ability)
    vpd_nav.search_spot_app(ws, app, dev_s, query="A207", mode="code")
    assert any(ref == "qk_search_input" and isinstance(ep, int) for ref, ep in seen_epochs), seen_epochs

    # Exercise login_app input_text
    from test_login_capability import _build_login_world

    monkeypatch.setenv("VPD_SECRET_QIANKUN_PHONE", "13900001234")
    monkeypatch.setenv("VPD_SECRET_QIANKUN_PASSWORD", "SyntheticPwd123")
    spec_l = _build_login_world(tmp_path / "lg_epoch", start="logged_out", post_login="car")
    dev_l = ws.device(spec_l)
    dev_l.launch(app.bundle, app.ability)
    login.login_app(ws, app, dev_l, authorize=["account_state"])
    assert any(ref != "qk_search_input" and isinstance(ep, int) for ref, ep in seen_epochs), seen_epochs

    # CLI help text checks
    parser = cli.build_parser()
    subparsers = next(a for a in parser._actions if hasattr(a, "choices") and isinstance(a.choices, dict))
    sv_help = subparsers.choices["switch-vehicle"].format_help()
    cn_help = subparsers.choices["console"].format_help()
    assert "1-6 位" in sv_help and "1-17 位" not in sv_help
    assert "hdc:<serial>" not in cn_help

    # Description-only spinner resets quiescence so search_spot_app does not falsely return empty_result
    spec_ld = _nav_world(tmp_path / "ss_loading", start="spot_search_loading")
    p_ld = spec_ld.split("replay:", 1)[1]
    w_ld = read_json(p_ld)
    w_ld["screens"]["spot_search_loading"] = {
        "root": {"t": "RelativeContainer", "id": "SearchPoiPage", "b": [0, 0, 1320, 2848], "children": [
            {"t": "Search", "id": "search_input", "b": [40, 80, 1100, 180], "children": [
                {"t": "SearchField", "id": "__SearchField__search_input", "text": "",
                 "b": [50, 90, 1080, 170], "click": True}
            ]},
            {"t": "LoadingProgress", "text": "", "desc": "搜索中...", "b": [500, 900, 620, 1020]},
        ]}
    }
    write_json(p_ld, w_ld)
    dev_ld = ws.device(spec_ld)
    dev_ld.launch(app.bundle, app.ability)
    res_ld = vpd_nav.search_spot_app(ws, app, dev_ld, query="A207", mode="code", timeout_s=0.5)
    assert res_ld["status"] == "timeout", res_ld


def test_review_hardening_unstatable_dirs_invalid_verify_and_stripped_title(tmp_path, monkeypatch):
    # Finding #1: unstatable obs/<oid> (EACCES) does not crash is_corrupt_obs_entry / latest_obs_evidence
    rdir = tmp_path / "run-perm-obs"
    _write_ok_and_corrupt_obs(rdir)
    obs2_file = rdir / "obs" / "obs-0002" / "observation.json"
    orig_lstat = __import__("os").lstat

    def deny_obs2(path, *a, **kw):
        if Path(path) == obs2_file:
            raise PermissionError("synthetic EACCES on obs-0002")
        return orig_lstat(path, *a, **kw)

    monkeypatch.setattr("vpdtest.evidence.os.lstat", deny_obs2)
    assert evidence.is_corrupt_obs_entry(rdir, "obs-0002") is True
    latest = evidence.latest_obs_evidence(rdir, prefer_ok=True)
    assert latest is not None and latest["obs_id"] == "obs-0001"
    assert latest["fallback_from_corrupt"] is True and latest["corrupt_observations_skipped"] == ["obs-0002"]

    # Finding #2: EACCES on run.json / run_diagnostic.json propagates OSError -> 'unreadable', NOT 'invalid_record'
    noperm = tmp_path / "run-noperm"
    noperm.mkdir()
    (noperm / "events.jsonl").write_bytes(records({"event": "run_start", "case": "X"}, {"event": "run_end", "verdict": "passed"}))
    run_json_p = noperm / "run.json"
    diag_json_p = noperm / "run_diagnostic.json"

    def deny_meta(path, *a, **kw):
        if Path(path) in (run_json_p, diag_json_p):
            raise PermissionError("synthetic EACCES on meta")
        return orig_lstat(path, *a, **kw)

    monkeypatch.setattr("vpdtest.evidence.os.lstat", deny_meta)
    d = progress.detail(tmp_path, noperm.name)
    assert {"source": "run.json", "reason": "unreadable"} in d["read_errors"]
    assert {"source": "run_diagnostic.json", "reason": "unreadable"} in d["read_errors"]
    assert {"source": "run.json", "reason": "invalid_record"} not in d["read_errors"]
    monkeypatch.setattr("vpdtest.evidence.os.lstat", orig_lstat)

    # Finding #3: invalid verify mode raises ValueError instead of being swallowed as unreadable
    with pytest.raises(ValueError, match="unsupported verify mode"):
        progress.summarize(noperm, verify="bogus")

    # Finding #5: _extract_handoff_title strips string candidates
    assert progress._extract_handoff_title({"suite": "  k89_smoke  "}) == "k89_smoke"

