"""v0.4.4 tests: nested suite runs, single-page suite HTML report, console compatibility, K-QK-FAV-001, and until_gone guard."""
from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

from vpdtest import commands as cmd_mod
from vpdtest import report_html, report_model
from vpdtest.console import progress as console_progress
from vpdtest.execute import Executor
from vpdtest.observe import write_json
from vpdtest.report import render_suite
from vpdtest.workspace import Workspace

PROD_DATA = Path(__file__).resolve().parents[1] / "data"
# Valid 1x1 PNG bytes for offline base64 inlining checks
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _write_fake_child_run(
    ws: Workspace,
    runs_root: Path,
    run_id: str,
    case_id: str,
    verdict: str,
    *,
    attribution: str | None = None,
    findings: list | None = None,
    assertions: list | None = None,
    measurements: list | None = None,
    with_screen: bool = True,
) -> dict:
    rdir = runs_root / run_id
    obs_dir = rdir / "obs" / "obs-0001"
    obs_dir.mkdir(parents=True, exist_ok=True)
    if with_screen:
        (obs_dir / "screen.png").write_bytes(PNG_1X1)
    ev = [
        {
            "role": "assertion:A1",
            "result": "pass" if verdict == "passed" else "fail",
            "obs_id": "obs-0001",
            "state": "qk_vpd_home",
            "screenshot": "obs/obs-0001/screen.png",
            "screenshot_status": "ok" if with_screen else "missing",
            "note": f"{case_id} evidence",
        }
    ]
    steps = []
    if measurements:
        for m in measurements:
            steps.append({
                "step_id": m["step"],
                "action": "read",
                "outcome": "passed",
                "measurement": {"name": m["measure"], "value": m["value"], "raw": m["raw"]},
            })
    raw_run = {
        "run_id": run_id,
        "dir": str(rdir),
        "validation_level": "offline_replay",
        "informal": False,
        "case": {
            "id": case_id,
            "title": f"标题 {case_id}",
            "status": "regression",
            "spec": {
                "goal": f"验证 {case_id}",
                "preconditions": ["已登录乾崑"],
                "steps": [{"id": "S1", "action": "tap", "desc": "点击冒号"}],
                "expected": [{"id": "A1", "at": "S1", "desc": "面板含编辑"}],
            },
        },
        "steps": steps,
        "assertions": assertions or [
            {"id": "A1", "at": "S1", "result": "pass" if verdict == "passed" else "fail",
             "applicable": True, "verified": True, "reason": "校验说明"}
        ],
        "verdict": {
            "verdict": verdict,
            "label": "通过" if verdict == "passed" else "失败",
            "product_verdict": verdict,
            "product_failed": verdict == "failed",
            "attribution": attribution,
            "execution": {"status": "completed", "errors": []},
            "coverage": {},
            "not_verified": [],
            "known_issue": None,
            "recovered": False,
            "adapted": False,
            "first_anomaly": None,
            "findings": findings or [],
        },
        "verdict_evidence": ev,
        "metrics": {"total_ms": 1200},
        "asset_review": {"required": False, "valid": True, "status": "not_required"},
    }
    write_json(rdir / "run.json", raw_run)
    (rdir / "events.jsonl").write_text(
        '{"event":"run_start","case":"%s"}\n{"event":"run_end","verdict":"%s"}\n' % (case_id, verdict),
        encoding="utf-8",
    )
    (rdir / "report.html").write_text("<html><body>child</body></html>", encoding="utf-8")
    (rdir / "report.md").write_text("# child\n", encoding="utf-8")
    return raw_run


def test_cmd_suite_nests_child_runs_and_builds_unified_single_page_report(tmp_path, monkeypatch):
    ws = Workspace(str(tmp_path), load_local_config=False)
    for cid in ("TC-A", "TC-B"):
        write_json(ws.root / "cases" / f"{cid}.json", {
            "id": cid,
            "version": 1,
            "status": "regression",
            "app": "qiankun_hm",
            "title": f"标题 {cid}",
            "goal": f"目标 {cid}",
            "preconditions": ["已登录"],
            "steps": [{"id": "S1", "action": "wait", "desc": "等待"}],
            "assertions": [{"id": "A1", "at": "S1", "type": "text_present", "text": "ok", "desc": "存在 ok"}],
        })
    write_json(ws.root / "suites" / "nested_demo.json", {
        "id": "nested_demo",
        "cases": ["TC-A", "TC-B"],
    })
    monkeypatch.setattr(cmd_mod.case_mod, "preflight_batch", lambda *a, **kw: None)

    def fake_run_case(ws_, cid, **kwargs):
        runs_root = kwargs["runs_dir"]
        rid = kwargs["run_id"]
        if cid == "TC-A":
            return _write_fake_child_run(
                ws_, runs_root, rid, cid, "passed",
                measurements=[{"step": "R1", "measure": "fav_spot_name", "value": "4号车位", "raw": "4号车位"}],
            )
        return _write_fake_child_run(
            ws_, runs_root, rid, cid, "failed",
            attribution="product",
            findings=[{"result": "failed", "step": "S_OPEN_WP_PANEL", "attribution": "product", "reason": "未出现「编辑」"}],
        )

    monkeypatch.setattr(cmd_mod, "run_case", fake_run_case)
    args = SimpleNamespace(
        suite="nested_demo",
        device=["hdc:DEV001"],
        data=None,
        keep_awake=None,
        restore_keep_awake=False,
        propose=False,
        authorize=[],
        supervisor=None,
    )
    out = cmd_mod.cmd_suite(ws, args)
    suite_id = out["suite_run"]
    suite_dir = ws.runs_dir / suite_id

    # Zero stray top-level run-* directories created outside suite_dir/cases/
    assert [p.name for p in ws.runs_dir.iterdir() if p.name.startswith("run-")] == []
    assert (suite_dir / "cases" / "01_TC-A" / "run.json").is_file()
    assert (suite_dir / "cases" / "02_TC-B" / "run.json").is_file()

    rows = out["results"]
    assert rows[0]["run_rel"] == "cases/01_TC-A"
    assert rows[0]["run_id"] == f"{suite_id}/cases/01_TC-A"
    assert rows[1]["run_rel"] == "cases/02_TC-B"
    assert rows[1]["run_id"] == f"{suite_id}/cases/02_TC-B"
    assert (ws.runs_dir / rows[0]["run_id"] / "run.json").is_file()
    assert (ws.runs_dir / rows[1]["run_id"] / "run.json").is_file()

    # Unified single-page HTML report assertions
    html_text = (suite_dir / "report.html").read_text(encoding="utf-8")
    assert 'data-suite-filter="all"' in html_text
    assert 'data-suite-filter="nonpass"' in html_text
    assert 'data-suite-filter="passed"' in html_text
    assert 'data-suite-toggle="expand"' in html_text
    assert 'href="#case-1" data-case-jump="case-1"' in html_text
    assert 'href="cases/01_TC-A/report.html"' in html_text
    assert 'href="cases/02_TC-B/report.html"' in html_text
    assert "../run-" not in html_text
    # Passed card collapsed; failed card auto-expanded
    assert '<details class="fold case-card" id="case-1" data-verdict="passed">' in html_text
    assert '<details class="fold case-card" id="case-2" data-verdict="failed" open>' in html_text
    # Embedded spec, measurements, assertions, and base64-inlined nested screenshots
    assert "用例审阅卡（前提 / 步骤 / 预期）" in html_text
    assert "关键实读数据" in html_text
    assert "fav_spot_name" in html_text
    assert "逐条断言结果" in html_text
    assert "data:image/png;base64," in html_text

    # Markdown report links cleanly into cases/
    md_text = (suite_dir / "report.md").read_text(encoding="utf-8")
    assert "[MD](cases/01_TC-A/report.md) / [HTML](cases/01_TC-A/report.html)" in md_text
    assert "(cases/01_TC-A/obs/obs-0001/screen.png)" in md_text

    # Console progress compatibility for nested suite child dirs and screenshots
    assert console_progress._safe_run_dir(ws.runs_dir, rows[1]["run_id"]) == suite_dir / "cases" / "02_TC-B"
    assert console_progress._safe_run_dir(ws.runs_dir, f"{suite_id}/cases/../outside") is None
    code, data, mime = console_progress.read_keypoint_screen(
        ws.runs_dir, suite_id, "obs-0001", child_run_id="02_TC-B"
    )
    assert code == 200 and data == PNG_1X1 and mime == "image/png"
    hcode, hdata, _ = console_progress.read_report_html(ws.runs_dir, rows[0]["run_id"])
    assert hcode == 200 and b"child" in hdata
    vinfo = console_progress.view(ws.runs_dir, rows[0]["run_id"])
    assert vinfo is not None and vinfo["kind"] == "run" and vinfo["model_kind"] == "run"

    # Handoff pointing to a nested suite child record resolves cleanly via list_handoffs
    ev_id = "a" * 64
    handoff_dir = ws.runs_dir / ".human-handoffs"
    handoff_dir.mkdir(parents=True, exist_ok=True)
    write_json(handoff_dir / f"{ev_id}.json", {
        "event_id": ev_id,
        "source": {"record": rows[1]["run_id"]},
    })
    child_rj = suite_dir / "cases" / "02_TC-B" / "run.json"
    import json as _json
    child_doc = _json.loads(child_rj.read_text(encoding="utf-8"))
    child_doc["verdict"]["action_required"] = "请人工复核收藏点面板"
    write_json(child_rj, child_doc)
    lh = console_progress.list_handoffs(ws.runs_dir)
    assert lh["pending_count"] == 1
    item = lh["handoffs"][0]
    assert item["source_missing"] is False
    assert item["title"] == "TC-B 标题 TC-B"
    assert item["display_message"] == "请人工复核收藏点面板"

    # Security: non-obs image files and traversal under cases/ are rejected by report_html._image_src
    (suite_dir / "cases" / "01_TC-A" / "secret.png").write_bytes(PNG_1X1)
    assert report_html._image_src("cases/01_TC-A/secret.png", suite_dir) == (None, False)
    assert report_html._image_src("cases/../outside.png", suite_dir) == (None, False)
    src_ok, inlined_ok = report_html._image_src("cases/01_TC-A/obs/obs-0001/screen.png", suite_dir)
    assert inlined_ok is True and src_ok and src_ok.startswith("data:image/png;base64,")


def test_legacy_flat_suite_href_and_console_screen_remain_compatible(tmp_path):
    runs_dir = tmp_path / "runs"
    legacy_run = runs_dir / "run-20261221-000001-aaaa"
    legacy_obs = legacy_run / "obs" / "obs-0001"
    legacy_obs.mkdir(parents=True)
    (legacy_obs / "screen.png").write_bytes(PNG_1X1)

    suite_id = "suite-20261221-000002-bbbb"
    suite_dir = runs_dir / suite_id
    suite_dir.mkdir(parents=True)
    summary = {
        "suite": "legacy_demo",
        "suite_run": suite_id,
        "completed": True,
        "counts": {"passed": 1, "failed": 0, "error": 0, "blocked": 0, "pending": 0, "not_applicable": 0, "not_run": 0},
        "results": [{
            "case": "TC-OLD",
            "run_id": "run-20261221-000001-aaaa",
            "verdict": "passed",
            "verdict_evidence": [{
                "role": "TC-OLD (passed)",
                "result": "passed",
                "obs_id": "obs-0001",
                "screenshot": "obs/obs-0001/screen.png",
                "screenshot_status": "ok",
            }],
        }],
        "verdict_evidence": [{
            "role": "TC-OLD (passed)",
            "result": "passed",
            "obs_id": "obs-0001",
            "screenshot": "../run-20261221-000001-aaaa/obs/obs-0001/screen.png",
            "screenshot_status": "ok",
        }],
    }
    write_json(suite_dir / "suite_summary.json", summary)

    assert report_model.safe_suite_child_report_href("run-20261221-000001-aaaa", "report.html") == "../run-20261221-000001-aaaa/report.html"
    assert report_model.safe_suite_child_report_href("suite-1/cases/01_TC-A", "report.html") == "cases/01_TC-A/report.html"
    assert report_model.safe_suite_child_report_href("suite-1/cases/../bad", "report.html") is None
    assert "../run-20261221-000001-aaaa/report.html" in render_suite(summary)
    html_out = report_html.render_suite_html(summary, suite_dir)
    assert "data:image/png;base64," in html_out
    assert "../run-20261221-000001-aaaa/report.html" in html_out
    code, data, _ = console_progress.read_keypoint_screen(
        runs_dir, suite_id, "obs-0001", child_run_id="run-20261221-000001-aaaa"
    )
    assert code == 200 and data == PNG_1X1


def test_monitor_until_text_gone_respects_until_not_text_guard(monkeypatch):
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    polls = [
        ["加载中"],
        ["系统功能启动中4%"],
        ["已就绪"],
    ]
    idx = {"i": 0}
    now = {"t": 0.0}

    def fake_clock():
        return now["t"]

    def fake_sleep(secs):
        now["t"] += secs

    def fake_observe(label, screenshot=True):
        texts = polls[min(idx["i"], len(polls) - 1)]
        idx["i"] += 1
        return {
            "obs_id": f"obs-{idx['i']:04d}",
            "texts": texts,
            "process_alive": True,
            "page": {"state": "unknown", "interrupts": []},
        }, None

    monkeypatch.setattr(app.states, "environment_blocks", lambda *a, **k: [])
    ctx = SimpleNamespace(
        app=app,
        policy=SimpleNamespace(max_monitor_s=60),
        clock=fake_clock,
        sleep=fake_sleep,
        last_obs={"process_alive": True},
        observe=fake_observe,
        motion=SimpleNamespace(armed=False, elapsed=lambda: 0.0, breached_since=lambda _m: False),
        store=SimpleNamespace(event=lambda *a, **k: None),
    )
    ex = Executor(ctx)
    att = {}
    res = ex._monitor(
        {
            "id": "M1",
            "duration_s": 10.0,
            "interval_s": 1.0,
            "until_text_gone": "加载中",
            "until_not_text": "系统功能启动中",
        },
        att,
    )
    assert res["status"] == "ok", res
    assert res["monitor"]["stopped_by"] == "until_text_gone:加载中"
    assert idx["i"] == 3  # waited past poll 2 ("系统功能启动中4%")!
