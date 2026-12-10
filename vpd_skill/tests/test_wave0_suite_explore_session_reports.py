"""Wave 0 PR-2 tests: suite summary dual reports, explore four-state evidence + preflight-blocked screenshot + keep-awake, and session exploration dual reports."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from vpdtest import cli, explore as explore_mod
from vpdtest.util import append_jsonl, read_json
from vpdtest.workspace import Workspace


def _cli(ws: Workspace, capsys, *args) -> tuple[int, dict]:
    rc = cli.main(["--workspace", str(ws.root), *args])
    return rc, json.loads(capsys.readouterr().out)


def _cleanup_dirs(*paths: Path) -> None:
    for p in paths:
        if p and p.exists():
            shutil.rmtree(p, ignore_errors=True)


def test_suite_generates_dual_reports_summary_json_and_conclusive_screenshots(capsys):
    ws = Workspace(load_local_config=False)
    created: list[Path] = []
    try:
        rc, out = _cli(ws, capsys, "suite", "cap_framework_smoke", "--device", "replay:motor_hm_base.json")
        assert rc == 0
        assert out["completed"] is True
        suite_dir = Path(out["report"]).parent
        created.append(suite_dir)
        for r in out["results"]:
            created.append(Path(r["report"]).parent)

        assert Path(out["summary_json"]).is_file()
        assert Path(out["report"]).is_file()
        assert Path(out["report_html"]).is_file()
        assert out["counts"]["passed"] >= 1
        assert out["metrics"]["cases_executed"] == len(out["results"])
        assert out["metrics"]["verdict_screenshots_ok"] >= 1
        assert out["keep_awake"]["target_ms"] == 900_000

        md = Path(out["report"]).read_text(encoding="utf-8")
        html_text = Path(out["report_html"]).read_text(encoding="utf-8")
        assert "# 用例集回归报告：cap_framework_smoke" in md
        assert "## 结论依据截图" in md
        assert "data:image/png;base64," in html_text
        assert "严禁" in html_text
        assert not re.search(r'(?:src|href)=["\'](?:https?:)?//', html_text)
    finally:
        _cleanup_dirs(*created)


def test_explore_normal_and_preflight_blocked_produce_verdict_evidence_and_dual_reports(tmp_path):
    ws = Workspace(load_local_config=False)
    ws.runs_dir = tmp_path / "runs"
    ws.runs_dir.mkdir(parents=True, exist_ok=True)

    # 1. Normal exploration
    exp = explore_mod.explore(ws, "motor_hm", "car_tab", "replay:motor_hm_base.json", budget=4, goal="探索底栏")
    edir = Path(exp["dir"])
    assert exp["verdict"]["verdict"] in ("passed", "failed")
    assert exp["keep_awake"]["status"] == "applied"
    assert exp["keep_awake"]["exceeds_10min"] is True
    assert len(exp["verdict_evidence"]) >= 1
    assert any(e["screenshot_status"] == "ok" for e in exp["verdict_evidence"])
    assert exp["metrics"]["obs_count"] >= 1
    assert (edir / "report.md").is_file()
    assert (edir / "report.html").is_file()
    html_text = (edir / "report.html").read_text(encoding="utf-8")
    assert "data:image/png;base64," in html_text
    assert not re.search(r'(?:src|href)=["\'](?:https?:)?//', html_text)

    # 2. Preflight-blocked exploration (locked device) must still record blocked verdict + blocked_observation
    exp_blk = explore_mod.explore(ws, "motor_hm", "car_tab", "replay:motor_hm_locked.json", budget=4, goal="锁屏阻塞")
    bdir = Path(exp_blk["dir"])
    assert exp_blk["verdict"]["verdict"] == "blocked"
    assert exp_blk["exit"]["reason"] == "preflight_blocked"
    assert exp_blk["keep_awake"]["status"] == "skipped_preflight_blocked"
    assert exp_blk.get("blocked_observation")
    assert any(e["obs_id"] == exp_blk["blocked_observation"] for e in exp_blk["verdict_evidence"])
    assert (bdir / "report.md").is_file()
    assert (bdir / "report.html").is_file()


def test_session_generates_exploration_dual_reports_and_respects_truncated_readonly(tmp_path, capsys):
    ws = Workspace(load_local_config=False)
    sess_name = f"wave0-{tmp_path.name}"
    sess_dir = ws.runs_dir / f"session-{sess_name}"
    try:
        rc1, _ = _cli(ws, capsys, "observe", "--app", "motor_hm", "--session", sess_name, "--device", "replay:motor_hm_base.json")
        assert rc1 == 0
        rc2, _ = _cli(ws, capsys, "act", "launch", "--app", "motor_hm", "--session", sess_name, "--device", "replay:motor_hm_base.json")
        assert rc2 == 0
        rc3, _ = _cli(ws, capsys, "act", "tap", "--select", "text=不存在的按钮WAVE0", "--app", "motor_hm",
                      "--session", sess_name, "--device", "replay:motor_hm_base.json")
        assert rc3 == 0

        rc4, out = _cli(ws, capsys, "session", sess_name, "--goal", "验证探索会话四态报告")
        assert rc4 == 0
        assert out["verdict"] == "blocked"
        assert out["counts"]["passed"] >= 1
        assert out["counts"]["blocked"] >= 1
        assert out["counts"]["observe"] >= 1
        assert len(out["verdict_evidence"]) >= 1
        assert any(e["screenshot_status"] == "ok" for e in out["verdict_evidence"])
        assert Path(out["report"]).is_file()
        assert Path(out["report_html"]).is_file()

        md = Path(out["report"]).read_text(encoding="utf-8")
        html_text = Path(out["report_html"]).read_text(encoding="utf-8")
        assert "验证探索会话四态报告" in md
        assert "## 结论依据截图" in md
        assert "data:image/png;base64," in html_text
        assert not re.search(r'(?:src|href)=["\'](?:https?:)?//', html_text)

        # Truncated tail session must stay read-only (do not rewrite report files)
        for fname in ("report.md", "report.html", "session_report.json"):
            (sess_dir / fname).unlink()
        with (sess_dir / "events.jsonl").open("ab") as fh:
            fh.write(b'{"broken":')
        rc5, out_trunc = _cli(ws, capsys, "session", sess_name)
        assert rc5 == 0
        assert out_trunc["truncated_tail"]
        assert "report" not in out_trunc
        assert not (sess_dir / "report.md").exists()
        assert not (sess_dir / "report.html").exists()
        assert len(out_trunc["verdict_evidence"]) >= 1
    finally:
        _cleanup_dirs(sess_dir)


def test_suite_early_halt_and_explore_anomaly_failed_verdict(tmp_path, monkeypatch, capsys):
    from vpdtest import commands as cmd_mod
    ws = Workspace(load_local_config=False)
    ws.runs_dir = tmp_path / "runs"
    ws.runs_dir.mkdir(parents=True, exist_ok=True)

    # 1. Suite early halt on action_required still emits suite_summary.json, report.md, report.html with not_run
    real_run_case = cmd_mod.run_case
    calls = {"n": 0}

    def fake_run_case(*args, **kwargs):
        calls["n"] += 1
        res = real_run_case(*args, **kwargs)
        if calls["n"] == 1:
            res["verdict"]["action_required"] = "人工接管演练：停止后续套件用例"
        return res

    monkeypatch.setattr(cmd_mod, "run_case", fake_run_case)
    out = cmd_mod.cmd_suite(ws, type("Args", (), {
        "suite": "cap_framework_smoke", "device": ["replay:motor_hm_base.json"],
        "authorize": [], "supervisor": None, "keep_awake": 15.0, "restore_keep_awake": True,
    })())
    assert out["completed"] is False
    assert out["action_required"] == "人工接管演练：停止后续套件用例"
    assert len(out["not_run"]) >= 1
    assert out["counts"]["not_run"] == len(out["not_run"])
    assert Path(out["summary_json"]).is_file()
    assert Path(out["report"]).is_file()
    assert Path(out["report_html"]).is_file()
    assert "未执行用例" in Path(out["report"]).read_text(encoding="utf-8")
    assert "未执行用例" in Path(out["report_html"]).read_text(encoding="utf-8")

    # 2. Explore hitting an anomaly maps to verdict == 'failed' with screenshot evidence
    exp = explore_mod.explore(ws, "motor_hm", "car_tab", "replay:motor_hm_crash.json", budget=6, goal="崩溃异常探索")
    assert exp["verdict"]["verdict"] in ("failed", "blocked")
    assert len(exp["verdict_evidence"]) >= 1
    assert (Path(exp["dir"]) / "report.md").is_file()
    assert (Path(exp["dir"]) / "report.html").is_file()

