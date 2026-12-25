"""Focused unit and integration tests for D4 suite tiered circuit-breaker contract."""
from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

import pytest

from vpdtest import cli, commands, human_handoff, outcomes, report, report_html, verdict
from vpdtest.capability_runtime import handoff_extra
from vpdtest.workspace import Workspace


def _make_run(
    run_id: str,
    case_id: str,
    verdict_name: str,
    *,
    attribution: str = "tool",
    action_required: str | None = None,
    alerts: list[dict] | None = None,
    findings: list[dict] | None = None,
    execution: dict | None = None,
    safety_hold=None,
    safety_stops: list[dict] | None = None,
    keep_awake: dict | None = None,
) -> dict:
    v = {
        "verdict": verdict_name,
        "label": verdict_name,
        "attribution": attribution,
        "product_failed": verdict_name == "failed",
        "product_verdict": verdict_name if verdict_name in ("passed", "failed") else None,
        "coverage": {},
        "recovered": False,
        "adapted": False,
        "first_anomaly": None,
        "findings": findings or [],
        "alerts": alerts or [],
        "assertions": [],
        "execution": execution or {"status": "error" if verdict_name == "error" else "ok", "errors": []},
    }
    if action_required:
        v["action_required"] = action_required
    return {
        "run_id": run_id,
        "dir": f"/tmp/{run_id}",
        "case": {"id": case_id, "status": "regression"},
        "verdict": v,
        "actions": 0,
        "assertions": [],
        "steps": [],
        "cleanup": [],
        "experience_candidates": [],
        "validation_level": "replay",
        "safety_hold": safety_hold,
        "safety_stops": safety_stops or [],
        "verdict_evidence": [],
        "metrics": {"total_ms": 10},
        **({"keep_awake": keep_awake} if keep_awake is not None else {}),
    }


def _suite_ws(tmp_path: Path, cases: list[str], *, default_device: str | None = None) -> Workspace:
    ws = Workspace(load_local_config=False)
    ws.runs_dir = tmp_path / "runs"
    ws.runs_dir.mkdir(parents=True, exist_ok=True)
    if default_device:
        ws.config["device"] = default_device
    ws.load_suite = lambda _name: {"name": "d4-suite", "cases": cases}
    ws.load_case = lambda cid: {"id": cid, "test_data": {}}
    return ws


def _invoke_cli_suite(ws: Workspace, monkeypatch, argv_extra: list[str] | None = None) -> tuple[int, dict]:
    monkeypatch.setattr(commands, "Workspace", lambda *a, **kw: ws)
    monkeypatch.setattr(cli, "Workspace", lambda *a, **kw: ws)
    monkeypatch.setattr(commands.case_mod, "preflight_batch", lambda *_a, **_kw: None)
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(["suite", "d4-suite", *(argv_extra or [])])
    return code, json.loads(buf.getvalue())


# ---------------------------------------------------------------------------
# 1. Pure classifier matrix & verdict alert propagation
# ---------------------------------------------------------------------------

def test_classify_suite_halt_precedence_and_zero_chinese_matching():
    # Issue #390 shape with arbitrary English action_required (zero Chinese string reliance)
    v390 = {
        "verdict": "error",
        "attribution": "tool",
        "action_required": "arbitrary-english-token",
        "alerts": [{
            "kind": "step_recovery",
            "trigger": "S1",
            "phase": "step",
            "action": "launch",
            "final_status": "device_error",
            "error_class": "command_failed",
            "effect_unknown": True,
            "action_required": "arbitrary-english-token",
        }],
        "execution": {"status": "error", "errors": [{"error_class": "command_failed"}]},
        "findings": [],
    }
    res = outcomes.classify_suite_halt(v390)
    assert res["halt_scope"] == "case_isolated"
    assert res["reason_code"] == "step_error_isolated"
    assert outcomes.is_non_product_failure(v390, res) is True

    # Mixed alerts: must inspect ALL alerts, not just alerts[0]
    mixed = {
        **v390,
        "alerts": v390["alerts"] + [{"kind": "safety_stop", "trigger": "motion", "action_required": "stop now"}],
    }
    assert outcomes.classify_suite_halt(mixed)["halt_scope"] == "fatal_suite"
    assert outcomes.classify_suite_halt(mixed)["reason_code"] == "safety_stop"

    # safety_hold=True fails closed even with empty alerts & no action_required
    empty_v = {"verdict": "blocked", "alerts": [], "findings": [], "execution": {"errors": []}}
    sh = outcomes.classify_suite_halt(empty_v, safety_hold=True)
    assert sh["halt_scope"] == "fatal_suite"
    assert sh["reason_code"] == "safety_hold"

    # safety_active=True escalates isolated alerts, returns 'none' when no alert/error exists
    assert outcomes.classify_suite_halt(empty_v, safety_active=True)["halt_scope"] == "none"
    esc = outcomes.classify_suite_halt(v390, safety_active=True)
    assert esc["halt_scope"] == "fatal_suite"
    assert esc["reason_code"] == "safety_active"

    # capability_precondition logged_in timeout uses 'status' (no 'capability_status' key, matching verdict.py:665)
    cap_login = {
        "verdict": "blocked",
        "action_required": "login uncertain",
        "alerts": [{
            "kind": "capability_precondition",
            "trigger": "CAP1",
            "capability": "logged_in",
            "status": "timeout",
            "action_required": "login uncertain",
        }],
    }
    res_login = outcomes.classify_suite_halt(cap_login)
    assert res_login["halt_scope"] == "fatal_suite"
    assert res_login["reason_code"] == "account_login_uncertain"

    # Account challenges and lock statuses -> fatal_suite
    for st in sorted(outcomes.ACCOUNT_CHALLENGE_STATUSES):
        out = outcomes.classify_suite_halt({
            "action_required": "challenge",
            "alerts": [{"kind": "capability_precondition", "capability": "vpd_ready", "status": st, "action_required": "challenge"}],
        })
        assert out["halt_scope"] == "fatal_suite" and out["reason_code"] == "account_challenge"

    for st in sorted(outcomes.LOCK_HALT_STATUSES):
        out = outcomes.classify_suite_halt({
            "action_required": "lock",
            "alerts": [{"kind": "step_recovery", "trigger": "S1", "final_status": st, "action_required": "lock"}],
        })
        assert out["halt_scope"] == "fatal_suite" and out["reason_code"] == "lock_or_state_handover"

    # system_dialog_anomaly (handoff_code + preflight check via verdict.case_verdict)
    cap_anom = {
        "action_required": "anomaly",
        "alerts": [{"kind": "capability_precondition", "capability": "vpd_ready", "status": "blocked",
                    "handoff_code": "system_dialog_anomaly", "action_required": "anomaly"}],
    }
    assert outcomes.classify_suite_halt(cap_anom)["halt_scope"] == "fatal_suite"
    assert outcomes.classify_suite_halt(cap_anom)["reason_code"] == "system_dialog_anomaly"

    pv = verdict.case_verdict(
        {"ok": False, "checks": [{"check": "system_dialog", "ok": False, "error_class": "system_dialog_anomaly", "value": "USB err"}],
         "system_dialog": {"status": "anomaly"}},
        {"ok": True}, [], [], None,
    )
    assert pv["verdict"] == "blocked"
    assert any(a["kind"] == "system_dialog" and a["status"] == "system_dialog_anomaly" for a in pv["alerts"])
    assert outcomes.classify_suite_halt(pv)["halt_scope"] == "fatal_suite"
    assert outcomes.classify_suite_halt(pv)["reason_code"] == "system_dialog_anomaly"

    # device_offline / transport_unavailable -> fatal_device; tool_missing -> fatal_suite
    for ec in ("device_offline", "transport_unavailable"):
        pref_off = {
            "verdict": "error",
            "attribution": "environment",
            "alerts": [],
            "findings": [{"kind": "preflight", "error_class": ec}],
            "execution": {"status": "error", "errors": []},
        }
        assert outcomes.classify_suite_halt(pref_off)["halt_scope"] == "fatal_device"
        assert outcomes.classify_suite_halt(pref_off)["reason_code"] == ec
        # Propagated via handoff_extra inside login/capability failure
        cap_off = {
            "action_required": "lost device",
            "alerts": [{"kind": "capability_precondition", "capability": "logged_in", "status": "blocked",
                        **(handoff_extra({"status": "blocked", "error_class": ec}) or {}), "action_required": "lost device"}],
        }
        assert outcomes.classify_suite_halt(cap_off)["halt_scope"] == "fatal_device"

    pref_tool = {
        "verdict": "error",
        "attribution": "tool",
        "alerts": [],
        "findings": [{"kind": "preflight", "error_class": "tool_missing"}],
    }
    assert outcomes.classify_suite_halt(pref_tool)["halt_scope"] == "fatal_suite"
    assert outcomes.classify_suite_halt(pref_tool)["reason_code"] == "tool_missing"

    # input_required preserves live page/SMS challenge state -> fatal_suite
    r_inp = outcomes.classify_suite_halt({
        "action_required": "supply input",
        "alerts": [{"kind": "step_recovery", "trigger": "S1", "final_status": "input_required", "action_required": "supply input"}],
    })
    assert r_inp["halt_scope"] == "fatal_suite"
    assert r_inp["reason_code"] == "input_required"

    # unlock_handover & account_login_uncertain handoff_codes (pr1-reviewer #1, #2)
    r_ul = outcomes.classify_suite_halt({
        "action_required": "unlock unknown",
        "alerts": [{"kind": "capability_precondition", "capability": "vpd_ready", "status": "indeterminate",
                    "handoff_code": "unlock_handover", "action_required": "unlock unknown"}],
    })
    assert r_ul["halt_scope"] == "fatal_suite" and r_ul["reason_code"] == "unlock_handover"
    r_ul_off = outcomes.classify_suite_halt({
        "action_required": "unlock offline",
        "alerts": [{"kind": "capability_precondition", "capability": "vpd_ready", "status": "indeterminate",
                    "handoff_code": "unlock_handover", "error_class": "device_offline", "action_required": "unlock offline"}],
    })
    assert r_ul_off["halt_scope"] == "fatal_device" and r_ul_off["reason_code"] == "device_offline"

    r_lgn_wrap = outcomes.classify_suite_halt({
        "action_required": "login timeout",
        "alerts": [{"kind": "capability_precondition", "capability": "vpd_ready", "status": "timeout",
                    "handoff_code": "account_login_uncertain", "action_required": "login timeout"}],
    })
    assert r_lgn_wrap["halt_scope"] == "fatal_suite" and r_lgn_wrap["reason_code"] == "account_login_uncertain"

    # Isolated step statuses & non-challenge capability timeout -> case_isolated
    for st in ("clear_not_confirmed", "target_stale"):
        r = outcomes.classify_suite_halt({
            "action_required": "check",
            "alerts": [{"kind": "step_recovery", "trigger": "S1", "final_status": st, "action_required": "check"}],
        })
        assert r["halt_scope"] == "case_isolated"

    r_vin = outcomes.classify_suite_halt({
        "action_required": "check vin",
        "alerts": [{"kind": "capability_precondition", "capability": "vehicle_vin", "status": "timeout", "action_required": "check vin"}],
    })
    assert r_vin["halt_scope"] == "case_isolated"

    # clear_text / submit_search device_offline forwarded via trigger_status/error_class -> fatal_device (pr1-reviewer #3)
    r_sub_off = outcomes.classify_suite_halt({
        "action_required": "submit lost",
        "alerts": [{"kind": "capability_precondition", "capability": "search_spot", "status": "blocked",
                    "trigger_status": "device_error", "error_class": "device_offline", "action_required": "submit lost"}],
    })
    assert r_sub_off["halt_scope"] == "fatal_device" and r_sub_off["reason_code"] == "device_offline"

    # Unknown / missing-metadata action_required -> fail-closed fatal_suite
    assert outcomes.classify_suite_halt({"action_required": "legacy text", "alerts": []})["halt_scope"] == "fatal_suite"
    assert outcomes.classify_suite_halt({"alerts": [{"kind": "step_recovery", "trigger": "S1", "action_required": "no status"}]})["halt_scope"] == "fatal_suite"


# ---------------------------------------------------------------------------
# 2. Issue #390 end-to-end suite (isolated launch 10104001 -> Case 2 runs)
# ---------------------------------------------------------------------------

def test_issue_390_isolated_launch_failure_runs_remaining_case_and_exits_2(tmp_path, monkeypatch):
    ws = _suite_ws(tmp_path, ["TC-HM-S01", "TC-MOTOR-HM-002"], default_device="hdc:dev1")
    runs = [
        _make_run(
            "run-hm-s01", "TC-HM-S01", "error",
            attribution="tool",
            action_required="原步骤已下发或部分执行，恢复未重放原动作；请核对现场后人工接管",
            alerts=[{
                "kind": "step_recovery",
                "trigger": "S1",
                "phase": "step",
                "action": "launch",
                "final_status": "device_error",
                "error_class": "command_failed",
                "effect_unknown": True,
                "action_required": "原步骤已下发或部分执行，恢复未重放原动作；请核对现场后人工接管",
            }],
            execution={"status": "error", "errors": [{"error_class": "command_failed"}]},
        ),
        _make_run("run-motor-002", "TC-MOTOR-HM-002", "passed", attribution="product"),
    ]
    it = iter(runs)
    monkeypatch.setattr(commands, "run_case", lambda *_a, **_kw: next(it))

    code, out = _invoke_cli_suite(ws, monkeypatch, ["--fail-on", "failed"])
    assert code == 2
    assert out["completed"] is True
    assert out["not_run"] == []
    assert "action_required" not in out
    assert out["suite_action_required"]["status"] == "deferred"
    assert len(out["deferred_handovers"]) == 1
    assert [r["case"] for r in out["results"]] == ["TC-HM-S01", "TC-MOTOR-HM-002"]
    assert out["results"][1]["verdict"] == "passed"

    handoffs = out["human_handoffs"]
    assert len(handoffs) == 1
    assert handoffs[0]["source"] == {"record": f"{out['suite_run']}/cases/01_TC-HM-S01"}
    assert "registration" not in handoffs[0]

    md_text = Path(out["report"]).read_text(encoding="utf-8")
    html_text = Path(out["report_html"]).read_text(encoding="utf-8")
    assert "已延后人工核对项" in md_text
    assert "已延后人工核对项" in html_text
    assert "全部通过" not in html_text


# ---------------------------------------------------------------------------
# 3. Consecutive non-product failure breaker (N=2 + reset rules)
# ---------------------------------------------------------------------------

def _isolated_err_run(rid: str, cid: str, ar: str | None = None, *, attribution: str = "tool") -> dict:
    msg = ar or f"isolated error in {cid}"
    return _make_run(
        rid, cid, "error",
        attribution=attribution,
        action_required=msg if ar != "" else None,
        alerts=[] if ar == "" else [{
            "kind": "step_recovery",
            "trigger": "S1",
            "phase": "step",
            "action": "launch",
            "final_status": "device_error",
            "error_class": "command_failed",
            "action_required": msg,
        }],
        execution={"status": "error", "errors": [{"error_class": "command_failed"}]},
    )


def test_consecutive_breaker_trips_resets_and_ignores_ordinary_blocked(tmp_path, monkeypatch):
    # Case A: [isolated, isolated, healthy] -> trips fatal_device on #2, skips #3, no double handoff event
    ws_a = _suite_ws(tmp_path / "a", ["C1", "C2", "C3"], default_device="hdc:dev1")
    runs_a = [_isolated_err_run("r1", "C1"), _isolated_err_run("r2", "C2"), _make_run("r3", "C3", "passed")]
    it_a = iter(runs_a)
    monkeypatch.setattr(commands, "run_case", lambda *_a, **_kw: next(it_a))
    code_a, out_a = _invoke_cli_suite(ws_a, monkeypatch)
    assert code_a == 2
    assert out_a["completed"] is False
    assert [r["case"] for r in out_a["results"]] == ["C1", "C2"]
    assert out_a["not_run"] == [{"case": "C3", "device": None}]
    sources_a = [h["source"] for h in out_a["human_handoffs"]]
    assert sources_a == [
        {"record": f"{out_a['suite_run']}/cases/01_C1"},
        {"record": f"{out_a['suite_run']}/cases/02_C2"},
    ]

    # Case B: [isolated, passed, isolated, healthy] -> resets on passed
    ws_b = _suite_ws(tmp_path / "b", ["C1", "C2", "C3", "C4"], default_device="hdc:dev1")
    runs_b = [_isolated_err_run("rb1", "C1"), _make_run("rb2", "C2", "passed"),
              _isolated_err_run("rb3", "C3"), _make_run("rb4", "C4", "passed")]
    it_b = iter(runs_b)
    monkeypatch.setattr(commands, "run_case", lambda *_a, **_kw: next(it_b))
    code_b, out_b = _invoke_cli_suite(ws_b, monkeypatch)
    assert code_b == 2
    assert out_b["completed"] is True
    assert len(out_b["results"]) == 4

    # Case C: [blocked_locator, blocked_locator, healthy] -> never trips breaker
    ws_c = _suite_ws(tmp_path / "c", ["C1", "C2", "C3"], default_device="hdc:dev1")
    runs_c = [
        _make_run("rc1", "C1", "blocked", attribution="tool"),
        _make_run("rc2", "C2", "blocked", attribution="tool"),
        _make_run("rc3", "C3", "passed"),
    ]
    it_c = iter(runs_c)
    monkeypatch.setattr(commands, "run_case", lambda *_a, **_kw: next(it_c))
    code_c, out_c = _invoke_cli_suite(ws_c, monkeypatch)
    assert code_c == 0
    assert out_c["completed"] is True
    assert len(out_c["results"]) == 3

    # Case D: 2x error without action_required -> trips breaker, handoff binds trigger_run_id (zero unbound)
    ws_d = _suite_ws(tmp_path / "d", ["C1", "C2", "C3"], default_device="hdc:dev1")
    runs_d = [_isolated_err_run("rd1", "C1", ar=""), _isolated_err_run("rd2", "C2", ar=""), _make_run("rd3", "C3", "passed")]
    it_d = iter(runs_d)
    monkeypatch.setattr(commands, "run_case", lambda *_a, **_kw: next(it_d))
    code_d, out_d = _invoke_cli_suite(ws_d, monkeypatch)
    assert code_d == 2
    assert out_d["completed"] is False
    assert out_d["not_run"] == [{"case": "C3", "device": None}]
    assert out_d["human_handoffs"] == [{"event_id": out_d["human_handoffs"][0]["event_id"], "source": {"record": f"{out_d['suite_run']}/cases/02_C2"}}]


# ---------------------------------------------------------------------------
# 4. Multi-device fatal_device + global_tool_streak
# ---------------------------------------------------------------------------

def test_multidevice_offline_and_global_tool_streak(tmp_path, monkeypatch):
    # [offline_dev, healthy_dev]: offline_dev halts its remaining case, healthy_dev runs both
    ws1 = _suite_ws(tmp_path / "m1", ["C1", "C2"])
    calls1 = []

    def run1(_ws, cid, device_spec=None, **_kw):
        calls1.append((device_spec, cid))
        if device_spec == "hdc:off":
            return _make_run(f"r-{device_spec}-{cid}", cid, "error", attribution="environment",
                             findings=[{"kind": "preflight", "error_class": "device_offline"}])
        return _make_run(f"r-{device_spec}-{cid}", cid, "passed")

    monkeypatch.setattr(commands, "run_case", run1)
    code1, out1 = _invoke_cli_suite(ws1, monkeypatch, ["--device", "hdc:off", "--device", "hdc:ok"])
    assert code1 == 2
    assert out1["completed"] is False
    assert calls1 == [("hdc:off", "C1"), ("hdc:ok", "C1"), ("hdc:ok", "C2")]
    assert out1["not_run"] == [{"case": "C2", "device": "hdc:off"}]
    assert [d["device"] for d in out1["halted_devices"]] == ["hdc:off"]
    assert out1["human_handoffs"][0]["source"] == {"record": f"{out1['suite_run']}/cases/01_C1_d1"}

    # [dev_a (ok, tool_err), dev_b (tool_err, healthy)] -> consecutive global_tool_streak == 2 trips fatal_suite
    ws2 = _suite_ws(tmp_path / "m2", ["C1", "C2"])
    calls2 = []

    def run2(_ws, cid, device_spec=None, **_kw):
        calls2.append((device_spec, cid))
        if (device_spec == "hdc:a" and cid == "C2") or (device_spec == "hdc:b" and cid == "C1"):
            return _isolated_err_run(f"r-{device_spec}-{cid}", cid)
        return _make_run(f"r-{device_spec}-{cid}", cid, "passed")

    monkeypatch.setattr(commands, "run_case", run2)
    code2, out2 = _invoke_cli_suite(ws2, monkeypatch, ["--device", "hdc:a", "--device", "hdc:b"])
    assert code2 == 2
    assert out2["completed"] is False
    assert out2["suite_action_required"]["reason_code"] == "consecutive_tool_failures"
    assert calls2 == [("hdc:a", "C1"), ("hdc:a", "C2"), ("hdc:b", "C1")]
    assert out2["not_run"] == [{"case": "C2", "device": "hdc:b"}]

    # [dev_a (ok, tool_err), dev_b (env device_offline), dev_c (tool_err, ok)] -> env fatal_device resets global_tool_streak
    ws3 = _suite_ws(tmp_path / "m3", ["C1", "C2"])

    def run3(_ws, cid, device_spec=None, **_kw):
        if device_spec == "hdc:b":
            return _make_run(f"r-b-{cid}", cid, "error", attribution="environment",
                             findings=[{"kind": "preflight", "error_class": "device_offline"}])
        if (device_spec == "hdc:a" and cid == "C2") or (device_spec == "hdc:c" and cid == "C1"):
            return _isolated_err_run(f"r-{device_spec}-{cid}", cid)
        return _make_run(f"r-{device_spec}-{cid}", cid, "passed")

    monkeypatch.setattr(commands, "run_case", run3)
    code3, out3 = _invoke_cli_suite(ws3, monkeypatch, ["--device", "hdc:a", "--device", "hdc:b", "--device", "hdc:c"])
    assert code3 == 2
    assert out3["suite_action_required"]["halt_scope"] == "fatal_device"
    assert any(r["device"] == "hdc:c" and r["case"] == "C2" for r in out3["results"])

    # [dev_a (tool_err, tool_err), dev_b (tool_err, healthy)] -> tool fatal_device preserves global_tool_streak
    ws4 = _suite_ws(tmp_path / "m4", ["C1", "C2"])
    calls4 = []

    def run4(_ws, cid, device_spec=None, **_kw):
        calls4.append((device_spec, cid))
        if device_spec == "hdc:a" or cid == "C1":
            return _isolated_err_run(f"r-{device_spec}-{cid}", cid)
        return _make_run(f"r-{device_spec}-{cid}", cid, "passed")

    monkeypatch.setattr(commands, "run_case", run4)
    code4, out4 = _invoke_cli_suite(ws4, monkeypatch, ["--device", "hdc:a", "--device", "hdc:b"])
    assert code4 == 2
    assert out4["suite_action_required"]["halt_scope"] == "fatal_suite"
    assert out4["suite_action_required"]["reason_code"] == "consecutive_tool_failures"
    assert calls4 == [("hdc:a", "C1"), ("hdc:a", "C2"), ("hdc:b", "C1")]
    assert out4["not_run"] == [{"case": "C2", "device": "hdc:b"}]


# ---------------------------------------------------------------------------
# 5. keep_awake normalization & multi-device restore
# ---------------------------------------------------------------------------

def test_suite_keep_awake_dedups_default_device_and_preserves_multidevice(tmp_path, monkeypatch):
    monkeypatch.setattr(commands.case_mod, "preflight_batch", lambda *_a, **_kw: None)
    # Mixing None and ws.config["device"] restores once
    ws1 = _suite_ws(tmp_path / "ka1", ["C1"], default_device="hdc:same")
    restored1 = []
    monkeypatch.setattr(ws1, "device", lambda spec: SimpleNamespace(spec=spec))
    monkeypatch.setattr(commands, "restore_keep_awake", lambda dev, _store, _rec, source="suite": restored1.append(dev.spec) or {"restored": True})
    monkeypatch.setattr(
        commands, "run_case",
        lambda _ws, cid, device_spec=None, **_kw: _make_run(
            f"r-{device_spec or 'none'}-{cid}", cid, "passed",
            keep_awake={"applied": True, "requested_min": 15, "previous_ms": 60000},
        ),
    )
    args1 = SimpleNamespace(suite="d4-suite", device=[None, "hdc:same"], authorize=None, supervisor=None,
                            keep_awake=15, restore_keep_awake=True)
    out1 = commands.cmd_suite(ws1, args1)
    assert len(restored1) == 1
    assert "applied_by_device" not in out1["keep_awake"]

    # Two distinct devices: preserve both in applied_by_device and restore both even after fatal_device
    ws2 = _suite_ws(tmp_path / "ka2", ["C1", "C2"])
    restored2 = []
    monkeypatch.setattr(ws2, "device", lambda spec: SimpleNamespace(spec=spec))
    monkeypatch.setattr(commands, "restore_keep_awake", lambda dev, _store, _rec, source="suite": restored2.append(dev.spec) or {"restored": True})

    def run2(_ws, cid, device_spec=None, **_kw):
        ka = {"applied": True, "requested_min": 15, "tag": device_spec}
        if device_spec == "hdc:d1":
            return _make_run(f"r-d1-{cid}", cid, "error", attribution="environment",
                             findings=[{"kind": "preflight", "error_class": "device_offline"}], keep_awake=ka)
        return _make_run(f"r-d2-{cid}", cid, "passed", keep_awake=ka)

    monkeypatch.setattr(commands, "run_case", run2)
    args2 = SimpleNamespace(suite="d4-suite", device=["hdc:d1", "hdc:d2"], authorize=None, supervisor=None,
                            keep_awake=15, restore_keep_awake=True)
    out2 = commands.cmd_suite(ws2, args2)
    assert sorted(restored2) == ["hdc:d1", "hdc:d2"]
    assert set(out2["keep_awake"]["applied_by_device"]) == {"hdc:d1", "hdc:d2"}
    assert out2["keep_awake"]["applied_by_device"]["hdc:d1"]["tag"] == "hdc:d1"


def test_unlock_and_enter_vpd_producers_emit_escalation_metadata(monkeypatch):
    from vpdtest import capability_runtime as cr_mod

    def _rt(screen_locked_fn):
        dev = SimpleNamespace(screen_locked=screen_locked_fn, screen_query_error={"error_class": "timeout", "error": "hang"})
        rt = object.__new__(cr_mod.CapabilityRuntime)
        rt.device = dev
        rt.ws = None
        rt.store = None
        rt.dispatcher = None
        rt.ctx = SimpleNamespace(actions=0)
        rt.prefix = "test"
        rt.steps = []
        rt.unlock_actions = 0
        rt.finish = lambda status, *, reason="", action_required=False, final_shot=False, extra=None: {
            "status": status, "reason": reason, "action_required": action_required, **(extra or {})
        }
        return rt

    # screen_locked() is None with non-offline query error -> unlock_handover -> fatal_suite
    _, _, h1 = _rt(lambda: None).unlock_and_bring_to_foreground(5.0, query_error_reason="no lock state")
    assert h1["handoff_code"] == "unlock_handover"
    v1 = {"action_required": "lock", "alerts": [{"kind": "capability_precondition", "capability": "vpd_ready", **h1}]}
    assert outcomes.classify_suite_halt(v1)["halt_scope"] == "fatal_suite"
    assert outcomes.classify_suite_halt(v1)["reason_code"] == "unlock_handover"

    # unlock_device returns indeterminate -> unlock_handover -> fatal_suite
    monkeypatch.setattr(cr_mod, "unlock_device", lambda *_a, **_kw: {"status": "indeterminate", "reason": "unknown lock UI"})
    _, _, h2 = _rt(lambda: True).unlock_and_bring_to_foreground(5.0, query_error_reason="no lock state")
    assert h2["handoff_code"] == "unlock_handover"
    v2 = {"action_required": "lock", "alerts": [{"kind": "capability_precondition", "capability": "vpd_ready", **h2}]}
    assert outcomes.classify_suite_halt(v2)["halt_scope"] == "fatal_suite"
    assert outcomes.classify_suite_halt(v2)["reason_code"] == "unlock_handover"
