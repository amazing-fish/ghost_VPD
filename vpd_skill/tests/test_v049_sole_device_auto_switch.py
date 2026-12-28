"""v0.4.9 contract tests: sole online HDC device auto-switch and full-chain recording."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

import vpdtest
from vpdtest import commands, report, report_html, report_model
from vpdtest.devices import harmony_hdc
from vpdtest.devices.harmony_hdc import HdcDevice
from vpdtest.util import read_jsonl
from vpdtest.workspace import Workspace


def test_version_is_049():
    assert vpdtest.__version__.startswith("0.4.")


def test_list_hdc_targets_parses_online_ignores_empty_and_offline_and_handles_errors(monkeypatch):
    def _proc(stdout: bytes, stderr: bytes = b"", rc: int = 0):
        return subprocess.CompletedProcess(["hdc", "list", "targets"], rc, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: _proc(b"[Empty]\n\n"))
    assert harmony_hdc.list_hdc_targets() == []

    monkeypatch.setattr(
        subprocess, "run",
        lambda *a, **kw: _proc(b"6HQ0226505000341\n5MT0225B05000904\tUSB\tOffline\n6HQ0226505000341\n"),
    )
    assert harmony_hdc.list_hdc_targets() == ["6HQ0226505000341"]

    for exc in (FileNotFoundError("no hdc"), subprocess.TimeoutExpired(["hdc"], 5), PermissionError("denied")):
        monkeypatch.setattr(subprocess, "run", lambda *a, _e=exc, **kw: (_ for _ in ()).throw(_e))
        assert harmony_hdc.list_hdc_targets() is None

    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: _proc(b"", rc=1))
    assert harmony_hdc.list_hdc_targets() is None


def test_workspace_auto_switches_when_omitted_or_offline_with_sole_online_phone(tmp_path, monkeypatch):
    from vpdtest import workspace as ws_mod

    ws = Workspace(str(tmp_path / "data"), load_local_config=False)
    ws.config = {
        "unlock_pin_layouts": {
            "hdc:5MT0225B05000904": "standard_3x4_blank",
            "hdc:6HQ0226505000341": "standard_3x4_blank",
        }
    }

    # 1) Omitted spec with sole online phone -> auto-selects and uses that phone's layout
    monkeypatch.setattr(ws_mod, "list_online_devices", lambda backend="hdc": ["6HQ0226505000341"])
    dev1 = ws.device(None)
    assert dev1.spec == "hdc:6HQ0226505000341"
    assert dev1.pin_pad_layout == "standard_3x4_blank"
    assert dev1.device_switch == {
        "requested": None,
        "source": "auto",
        "resolved": "hdc:6HQ0226505000341",
        "reason": "sole_online_device",
        "online_targets": ["6HQ0226505000341"],
    }

    # 2) Requested offline phone with sole other online phone -> switches and does NOT inherit offline phone's layout
    ws.config = {"unlock_pin_layouts": {"hdc:5MT0225B05000904": "standard_3x4_blank"}}
    dev2 = ws.device("hdc:5MT0225B05000904")
    assert dev2.spec == "hdc:6HQ0226505000341"
    assert dev2.pin_pad_layout is None
    assert dev2.device_switch["reason"] == "requested_offline_sole_online_fallback"
    assert dev2.device_switch["requested"] == "hdc:5MT0225B05000904"
    assert dev2.device_switch["source"] == "cli"

    # 3) Multiple online phones -> omitted raises listing choices; explicit offline stays untouched
    monkeypatch.setattr(ws_mod, "list_online_devices", lambda backend="hdc": ["6HQ0226505000341", "2SR0225303002019"])
    with pytest.raises(ValueError, match="未指定设备") as exc_info:
        ws.device(None)
    assert "hdc:6HQ0226505000341" in str(exc_info.value) and "hdc:2SR0225303002019" in str(exc_info.value)
    dev_multi = ws.device("hdc:5MT0225B05000904")
    assert dev_multi.spec == "hdc:5MT0225B05000904"
    assert not hasattr(dev_multi, "device_switch")

    # 4) Empty/failed discovery -> omitted raises; explicit offline stays untouched
    for empty_val in ([], None):
        monkeypatch.setattr(ws_mod, "list_online_devices", lambda backend="hdc", _v=empty_val: _v)
        with pytest.raises(ValueError, match="未指定设备"):
            ws.device(None)
        dev_stay = ws.device("hdc:5MT0225B05000904")
        assert dev_stay.spec == "hdc:5MT0225B05000904"

    # 5) replay: never triggers list_online_devices
    monkeypatch.setattr(ws_mod, "list_online_devices", lambda backend="hdc": pytest.fail("must not probe hdc for replay"))
    resolved, sw = ws.resolve_device_spec("replay:motor_hm_base.json")
    assert resolved == "replay:motor_hm_base.json" and sw is None


def test_doctor_console_unlock_status_and_report_model_record_device_switch(ws, tmp_path, monkeypatch, capsys):
    from vpdtest import commands as cmd_mod
    from vpdtest import workspace as ws_mod

    monkeypatch.setattr(ws_mod, "list_online_devices", lambda backend="hdc": ["6HQ0226505000341"])
    monkeypatch.setattr(cmd_mod, "list_online_devices", lambda backend="hdc": ["6HQ0226505000341"])
    monkeypatch.setattr(HdcDevice, "preflight", lambda self, bundle: {"ok": True, "checks": [], "device": {"serial": self.serial}})

    # doctor auto-switches from offline 5MT -> sole online 6HQ and reports device_switch
    doc_args = SimpleNamespace(device="hdc:5MT0225B05000904", app="qiankun_hm")
    doc_out = commands.cmd_doctor(ws, doc_args)
    assert doc_out["device"] == "hdc:6HQ0226505000341"
    assert doc_out["device_switch"]["reason"] == "requested_offline_sole_online_fallback"

    # console with no --device attaches sole online 6HQ, logs event, emits device + device_switch in ready JSON
    def _fake_serve(console, host, port, duration, on_ready=None):
        if on_ready:
            on_ready("http://127.0.0.1:8765/?token=SYNTH", 8765)
        return {"ok": True}

    monkeypatch.setattr("vpdtest.console.server.serve", _fake_serve)
    ws.config = {}
    con_args = SimpleNamespace(
        host="127.0.0.1", port=0, duration=0, no_device=False, device=None,
        source="auto", view_only=False, max_fps=12.0, keep_awake=None,
    )
    commands.cmd_console(ws, con_args)
    ready_line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert ready_line["device"] == "hdc:6HQ0226505000341"
    assert ready_line["device_switch"]["reason"] == "sole_online_device"
    con_dirs = sorted(ws.runs_dir.glob("console-*"))
    assert con_dirs
    events = read_jsonl(con_dirs[-1] / "events.jsonl")
    assert any(e.get("event") == "device_auto_switched" and e.get("resolved") == "hdc:6HQ0226505000341" for e in events)

    # console with no --device and offline config["device"] records source="config" (not "cli")
    ws.config = {"device": "hdc:5MT0225B05000904"}
    commands.cmd_console(ws, con_args)
    ready_cfg = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert ready_cfg["device"] == "hdc:6HQ0226505000341"
    assert ready_cfg["device_switch"]["source"] == "config"
    assert ready_cfg["device_switch"]["reason"] == "requested_offline_sole_online_fallback"

    # unlock --status stays exact and does NOT switch guard lookup
    ul_args = SimpleNamespace(device="hdc:5MT0225B05000904", status=True, clear_guard=False, lock_secret=None)
    ul_out = commands.cmd_unlock(ws, ul_args)
    assert ul_out["device"] == "hdc:5MT0225B05000904"

    # report_model / report.md / report.html include 设备自动切换 row
    run = {
        "run_id": "run-v049-001",
        "dir": str(tmp_path),
        "validation_level": "real_device",
        "case": {"id": "TC-V049-01", "title": "自动切设备", "version": 1, "hash": "abc", "status": "regression"},
        "app": {"id": "qiankun_hm", "bundle": "com.example.qk", "version": "2.0.5.300"},
        "device": {"model": "HOP-AL00", "os": "OpenHarmony-7.0"},
        "device_spec": "hdc:6HQ0226505000341",
        "device_switch": {
            "requested": "hdc:5MT0225B05000904",
            "source": "cli",
            "resolved": "hdc:6HQ0226505000341",
            "reason": "requested_offline_sole_online_fallback",
            "online_targets": ["6HQ0226505000341"],
        },
        "policy": {"version": "policy-0.11", "hash": "deadbeef"},
        "overlay": {"version": 0},
        "layout": {},
        "verdict": {"verdict": "passed", "label": "通过", "product_verdict": "passed", "findings": [], "execution": {"status": "completed", "errors": []}},
        "steps": [],
        "cleanup": [],
        "assertions": [],
        "verdict_evidence": [],
    }
    model = report_model.build_run_model(run)
    sw_rows = [m for m in model.meta if m["key"] == "device_switch"]
    assert len(sw_rows) == 1
    assert sw_rows[0]["label"] == "设备自动切换"
    assert "hdc:5MT0225B05000904 → hdc:6HQ0226505000341" in sw_rows[0]["value"]
    assert "设备自动切换" in report.render_run(run)
    assert "设备自动切换" in report_html.render_run_html(run, tmp_path)
