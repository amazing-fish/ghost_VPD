"""Wave 0 PR-1 tests: keep-awake (>10min), four-state verdict screenshot evidence, lightweight metrics, and dual MD/HTML run reports."""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from vpdtest import cli, keep_awake, runner
from vpdtest.devices import DeviceResult
from vpdtest.util import read_json, write_json
from vpdtest.workspace import Workspace


def _ws_with_case(tmp_path: Path, case_id: str = "TC-MOTOR-HM-002") -> tuple[Workspace, str]:
    ws = Workspace(load_local_config=False)
    ws.runs_dir = tmp_path / "runs"
    ws.runs_dir.mkdir(parents=True, exist_ok=True)
    return ws, case_id


def test_keep_awake_default_exceeds_10min_and_skips_when_already_sufficient():
    calls = []

    class FakeDev:
        def __init__(self, override_ms=None, ok=True):
            self._override = override_ms
            self._ok = ok

        def screen_off_override(self):
            calls.append(("query",))
            return self._override

        def set_screen_off(self, ms):
            calls.append(("set", ms))
            if self._ok:
                self._override = ms
                return DeviceResult("screen_off_override", True, True, None, None, "ok", 0, {})
            return DeviceResult("screen_off_override", True, False, "command_failed", "denied", "denied", 0, {})

    dev = FakeDev(override_ms=None)
    rec = keep_awake.ensure_keep_awake(dev, source="run")
    assert rec["status"] == "applied"
    assert rec["applied"] is True
    assert rec["target_ms"] == 900_000  # 15 min > 10 min
    assert rec["exceeds_10min"] is True
    assert dev._override == 900_000

    # Second call sees already >= 900000ms (>10min) and skips redundant write
    calls.clear()
    rec2 = keep_awake.ensure_keep_awake(dev, source="run")
    assert rec2["status"] == "already_sufficient"
    assert rec2["applied"] is False
    assert rec2["exceeds_10min"] is True
    assert calls == [("query",)]

    # Restore when previous was None calls set_screen_off(None) (power-shell timeout -r)
    rest = keep_awake.restore_keep_awake(dev, record=rec, source="run")
    assert rest["status"] == "restored"
    assert rest["restore_target_ms"] is None
    assert dev._override is None


def test_keep_awake_never_restores_lockscreen_10000ms_override():
    calls = []

    class FakeDev:
        def screen_off_override(self):
            return 10_000

        def set_screen_off(self, ms):
            calls.append(ms)
            return DeviceResult("screen_off_override", True, True, None, None, "ok", 0, {})

    dev = FakeDev()
    rec = keep_awake.ensure_keep_awake(dev, source="run")
    assert rec["applied"] is True and rec["previous_override_ms"] == 10_000
    rest = keep_awake.restore_keep_awake(dev, record=rec, source="run")
    assert rest["restored"] is True
    assert rest["restore_target_ms"] is None
    assert calls == [900_000, None]


def test_keep_awake_disabled_unsupported_and_invalid_values():
    class NoMethodDev:
        pass

    assert keep_awake.ensure_keep_awake(NoMethodDev(), min_minutes=0)["status"] == "disabled"
    assert keep_awake.ensure_keep_awake(NoMethodDev())["status"] == "unsupported"
    with pytest.raises(ValueError):
        keep_awake.validate_keep_awake_min(-1)
    with pytest.raises(ValueError):
        keep_awake.validate_keep_awake_min(500)


def test_run_passed_produces_keep_awake_metrics_verdict_evidence_and_dual_reports(tmp_path):
    ws, cid = _ws_with_case(tmp_path, "TC-MOTOR-HM-002")
    run = runner.run_case(ws, cid, device_spec="replay:motor_hm_base.json", propose=False)
    rdir = Path(run["dir"])
    assert run["verdict"]["verdict"] == "passed"
    assert run["keep_awake"]["status"] == "applied"
    assert run["keep_awake"]["target_ms"] == 900_000
    assert run["keep_awake"]["exceeds_10min"] is True
    # Replay state persisted the >10min screen-off override
    rstate = read_json(rdir / "replay_state.json")
    assert rstate["screen_off_override_ms"] == 900_000

    # Verdict screenshot evidence bound and file exists
    ev = run["verdict_evidence"]
    assert len(ev) >= 1
    assert any(e["screenshot_status"] == "ok" and e["screenshot_exists"] for e in ev)
    assert run["metrics"]["obs_count"] >= 1
    assert run["metrics"]["verdict_screenshots_ok"] >= 1
    assert run["metrics"]["total_ms"] >= 0
    assert "preflight" in run["metrics"]["phase_ms"]

    md = (rdir / "report.md").read_text(encoding="utf-8")
    html_text = (rdir / "report.html").read_text(encoding="utf-8")
    assert "## 结论依据截图" in md
    assert "## 轻量维测摘要" in md
    assert "息屏保活" in md
    assert "data:image/png;base64," in html_text
    assert "严禁" in html_text
    # Zero external CDN URLs
    assert not re.search(r'(?:src|href)=["\'](?:https?:)?//', html_text)


def test_run_blocked_preflight_retains_screenshot_evidence_and_skips_keep_awake(tmp_path):
    ws, cid = _ws_with_case(tmp_path, "TC-MOTOR-HM-002")
    case = ws.load_case(cid)
    case["env_requirements"] = {"account_state": "impossible_state_for_block_test"}
    run = runner.run_case(ws, case=case, device_spec="replay:motor_hm_base.json", propose=False)
    rdir = Path(run["dir"])
    assert run["verdict"]["verdict"] == "blocked"
    assert run["keep_awake"]["status"] == "skipped_preflight_blocked"
    assert run["keep_awake"]["applied"] is False
    assert run.get("blocked_observation")
    assert run["preflight_evidence"]["dispatch_count"] == 0
    assert run["preflight_evidence"]["product_observations"] == 0

    # Blocked verdict MUST carry conclusive evidence referencing the blocked observation
    ev = run["verdict_evidence"]
    assert any(e["obs_id"] == run["blocked_observation"] for e in ev)
    assert (rdir / "report.html").is_file()
    html_text = (rdir / "report.html").read_text(encoding="utf-8")
    assert run["blocked_observation"] in html_text


def test_run_failed_verdict_binds_conclusive_screenshot_in_both_reports(tmp_path):
    ws, cid = _ws_with_case(tmp_path, "TC-MOTOR-HM-002")
    case = ws.load_case(cid)
    # Inject a guaranteed-failing assertion using an existing confirmed oracle
    confirmed_id = next(i["id"] for i in read_json(ws.root / "knowledge" / "items.json")["items"]
                        if i.get("status") == "confirmed")
    case["assertions"] = [{
        "id": "A_FORCE_FAIL",
        "at": case["steps"][-1]["id"],
        "type": "text_present",
        "text": "__DEFINITELY_ABSENT_WAVE0_SENTINEL__",
        "desc": "强制失败断言以验证 failed 截图依据",
        "oracle_refs": [confirmed_id],
    }]
    run = runner.run_case(ws, case=case, device_spec="replay:motor_hm_base.json", propose=False)
    rdir = Path(run["dir"])
    assert run["verdict"]["verdict"] == "failed"
    ev = run["verdict_evidence"]
    assert any(e["result"] in ("fail", "failed") and e["screenshot_status"] == "ok" for e in ev)
    assert "data:image/png;base64," in (rdir / "report.html").read_text(encoding="utf-8")


def test_run_error_verdict_and_diagnostic_html_fallback(tmp_path, monkeypatch):
    ws, cid = _ws_with_case(tmp_path, "TC-MOTOR-HM-002")
    case = ws.load_case(cid)
    # Error verdict: invalid assertion step reference -> verdict == error with terminal screenshot
    case["assertions"] = [{
        "id": "A_BAD_STEP",
        "at": "NO_SUCH_STEP",
        "type": "text_present",
        "text": "x",
        "desc": "引用不存在步骤触发 error",
        "oracle_refs": [],
    }]
    run = runner.run_case(ws, case=case, device_spec="replay:motor_hm_base.json", propose=False)
    assert run["verdict"]["verdict"] == "error"
    assert any(e["screenshot_status"] == "ok" for e in run["verdict_evidence"])
    assert (Path(run["dir"]) / "report.html").is_file()

    # Uncaught exception after at least one observation -> diagnostic_report.html + last_evidence
    orig_event = runner.RunStore.event

    def boom_on_step_done(self, kind, **data):
        if kind == "step_done":
            raise RuntimeError("synthetic mid-run crash")
        return orig_event(self, kind, **data)

    monkeypatch.setattr(runner.RunStore, "event", boom_on_step_done)
    with pytest.raises(RuntimeError) as caught:
        runner.run_case(ws, cid, device_spec="replay:motor_hm_base.json", propose=False)
    diag = caught.value.run_diagnostic
    assert diag["persisted"] is True
    assert diag["last_evidence"]["obs_id"].startswith("obs-")
    diag_dir = Path(diag["dir"])
    assert json.loads((diag_dir / "run_diagnostic.json").read_text(encoding="utf-8")) == diag
    assert (diag_dir / "diagnostic_report.html").is_file()


def test_cli_run_keep_awake_flags_and_json_contract(tmp_path, capsys):
    import shutil
    ws = Workspace(load_local_config=False)
    rc = cli.main([
        "--workspace", str(ws.root),
        "run", "TC-MOTOR-HM-002",
        "--device", "replay:motor_hm_base.json",
        "--keep-awake", "20",
        "--restore-keep-awake",
    ])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    run_dir = Path(out["report"]).parent
    try:
        assert out["verdict"] == "passed"
        assert out["keep_awake"]["requested_min"] == 20.0
        assert out["keep_awake"]["target_ms"] == 1_200_000
        assert out["keep_awake"]["restore"]["restored"] is True
        assert Path(out["report"]).is_file()
        assert Path(out["report_html"]).is_file()
        assert len(out["verdict_evidence"]) >= 1
        assert out["metrics"]["obs_count"] >= 1
    finally:
        if run_dir.exists() and run_dir.name.startswith("run-"):
            shutil.rmtree(run_dir, ignore_errors=True)


def test_corrupted_newest_observation_falls_back_to_earlier_valid_evidence(tmp_path):
    from vpdtest import evidence, run_diagnostic

    rdir = tmp_path / "run-corrupt"
    obs1 = rdir / "obs" / "obs-0001"
    obs2 = rdir / "obs" / "obs-0002"
    obs1.mkdir(parents=True)
    obs2.mkdir(parents=True)
    (obs1 / "screen.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    write_json(obs1 / "observation.json", {
        "obs_id": "obs-0001",
        "ts": "2026-12-10T00:00:00Z",
        "foreground": "app.test",
        "page": {"state": "home"},
        "screenshot": {"status": "ok", "path": "obs/obs-0001/screen.png", "sha256": "deadbeef"},
    })
    (obs2 / "observation.json").write_text('{"obs_id": "obs-0002", "broken": ', encoding="utf-8")

    diag_ev = run_diagnostic._latest_obs_evidence(rdir)
    assert diag_ev is not None and diag_ev["obs_id"] == "obs-0001"
    ev_meta = evidence.latest_obs_evidence(rdir, prefer_ok=True)
    assert ev_meta is not None and ev_meta["obs_id"] == "obs-0001" and ev_meta["screenshot_status"] == "ok"

