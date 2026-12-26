"""Tests for v0.4.6 Stage A: single-source evidence grouping, human-first report hierarchy, Console overview, and version."""
from __future__ import annotations

from pathlib import Path
import re

import vpdtest
from vpdtest import report, report_html, report_model


_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _shared_frame_run(tmp_path: Path, *, verdict: str = "passed", label: str = "通过",
                      with_findings: bool = False, cleanup_ok: bool = True,
                      with_anomaly: bool = False) -> dict:
    obs_dir = tmp_path / "obs" / "obs-0023"
    obs_dir.mkdir(parents=True, exist_ok=True)
    (obs_dir / "screen.png").write_bytes(_PNG_1X1)
    obs2 = tmp_path / "obs" / "obs-0024"
    obs2.mkdir(parents=True, exist_ok=True)
    (obs2 / "screen.png").write_bytes(_PNG_1X1)
    evidence = [
        {
            "role": f"assertion:A{i}",
            "result": "pass" if i != 5 or verdict == "passed" else "fail",
            "obs_id": "obs-0023",
            "state": "qk_vpd_home",
            "foreground": "com.yinwang.qiankunapp.hm",
            "screenshot": "obs/obs-0023/screen.png",
            "screenshot_status": "ok",
            "sha256": "deadbeef1234",
            "reason": f"断言 A{i} 说明" if i in (1, 5) else "首页可见",
            "fallback_from_corrupt": (i == 3),
            "corrupt_observations_skipped": ["obs-0009"] if i == 3 else [],
        }
        for i in range(1, 6)
    ]
    evidence.append({
        "role": "terminal",
        "result": verdict,
        "obs_id": "obs-0024",
        "state": "qk_vpd_home",
        "screenshot": "obs/obs-0024/screen.png",
        "screenshot_status": "ok",
        "sha256": "cafe5678",
        "reason": "终态截图",
    })
    evidence.append({
        "role": "unavailable_a",
        "result": "pending",
        "obs_id": "obs-0025",
        "screenshot": None,
        "screenshot_status": "unavailable",
        "screenshot_reason": "未捕获截图",
    })
    evidence.append({
        "role": "unavailable_b",
        "result": "pending",
        "obs_id": "obs-0025",
        "screenshot": None,
        "screenshot_status": "unavailable",
        "screenshot_reason": "未捕获截图",
    })
    return {
        "run_id": "run-v046-001",
        "skill_version": "0.4.6",
        "validation_level": "real_device",
        "device": {"model": "HOP-AL00", "os": "OpenHarmony-7.0"},
        "app": {"bundle": "com.yinwang.qiankunapp.hm", "version": "2.0.5.300"},
        "case": {
            "id": "TC-QK-250",
            "title": "进入 VPD 首页",
            "version": 2,
            "hash": "aa3b0b9d8122",
            "spec": {
                "goal": "核验 VPD 首页展示",
                "preconditions": ["已登录并选车"],
                "steps": [{"id": "S1", "action": "wait", "desc": "等待 VPD 首页"}],
                "expected": [{"id": "A1", "at": "S1", "desc": "显示泊车代驾"}],
            },
        },
        "keep_awake": {"status": "applied", "effective_ms": 900_000},
        "verdict": {
            "verdict": verdict,
            "label": label,
            "findings": [{"result": "failed", "step": "S1", "attribution": "product", "reason": "缺少编辑入口"}] if with_findings else [],
            "first_anomaly": {
                "step": "S1",
                "attempt": 1,
                "status": "postcondition_not_met",
                "obs_before": "obs-0022",
                "obs_after": "obs-0023",
                "detail": {"post": {"expected": "编辑", "observed": "unknown", "interrupts": []}},
            } if with_anomaly else None,
        },
        "steps": [{"step_id": "S1", "action": "wait", "outcome": "passed", "attempts": [], "final_obs": "obs-0023"}],
        "cleanup": [
            {
                "step_id": "C1",
                "action": "stop_app",
                "outcome": "passed" if cleanup_ok else "error",
                "required": True,
                "reason": "" if cleanup_ok else "结束进程超时",
                "attempts": [],
                "final_obs": "obs-0024",
            }
        ],
        "assertions": [{"id": "A1", "result": "pass", "verified": True, "desc": "显示泊车代驾"}],
        "verdict_evidence": evidence,
        "metrics": {"total_ms": 12_340, "obs_count": 3, "verdict_screenshots_ok": 6, "verdict_evidence_count": 8},
    }


def test_version_is_046():
    assert vpdtest.__version__.startswith("0.4.")


def test_group_evidence_items_merges_shared_frames_and_preserves_unavailable(tmp_path):
    run = _shared_frame_run(tmp_path, verdict="failed", label="失败")
    groups = report_model.group_evidence_items(run["verdict_evidence"])
    # 5 shared obs-0023 -> 1 group; 1 obs-0024 -> 1 group; 2 unavailable -> 2 separate groups
    assert len(groups) == 4
    shared = groups[0]
    assert shared["roles"] == ["assertion:A1", "assertion:A2", "assertion:A3", "assertion:A4", "assertion:A5"]
    assert shared["obs_id"] == "obs-0023"
    assert shared["sha256"] == "deadbeef1234"
    assert shared["fallback_from_corrupt"] is True
    assert shared["corrupt_observations_skipped"] == ["obs-0009"]
    assert shared["result"] == "fail"
    assert shared["unique_reasons"] == ["断言 A1 说明", "首页可见", "断言 A5 说明"]
    assert groups[1]["obs_id"] == "obs-0024"
    assert groups[2]["roles"] == ["unavailable_a"]
    assert groups[3]["roles"] == ["unavailable_b"]


def test_markdown_run_report_deduplicates_and_uses_human_first_hierarchy(tmp_path):
    run = _shared_frame_run(tmp_path, verdict="passed", label="通过", with_findings=False, with_anomaly=False)
    md = report.render_run(run)

    # Compact summary sits ahead of case review card
    assert "> 运行 `run-v046-001` · 设备 HOP-AL00 / OpenHarmony-7.0" in md
    assert md.index("## 用例审阅卡（前提 / 步骤 / 预期）") < md.index("## 结论依据截图")
    assert md.index("## 结论依据截图") < md.index("## 运行环境与元数据")
    assert "## 首次异常" not in md

    # Only 1 table row for obs-0023 containing all 5 assertion roles
    obs23_rows = [line for line in md.splitlines() if line.startswith("| ") and "`obs-0023`" in line]
    assert len(obs23_rows) == 1
    for i in range(1, 6):
        assert f"`assertion:A{i}`" in obs23_rows[0]

    # When anomaly exists, ## 首次异常 IS rendered
    run_anom = _shared_frame_run(tmp_path, verdict="failed", label="失败", with_findings=True, with_anomaly=True)
    md_anom = report.render_run(run_anom)
    assert "## 首次异常" in md_anom


def test_html_run_report_folds_low_signal_sections_when_passed_and_opens_on_issues(tmp_path):
    run_ok = _shared_frame_run(tmp_path, verdict="passed", label="通过", with_findings=False, cleanup_ok=True, with_anomaly=False)
    html_ok = report_html.render_run_html(run_ok, tmp_path)

    assert '<section class="section" data-section="case_spec" id="sec-case_spec"><details class="fold" open>' in html_ok
    assert '<section class="section" data-section="verdict_evidence" id="sec-verdict_evidence">' in html_ok
    assert '<section class="section" data-section="findings" id="sec-findings"><details class="fold">' in html_ok
    assert '<details class="fold" style="margin-top:10px"><summary>运行环境与元数据</summary>' in html_ok
    assert '<section class="section" data-section="cleanup" id="sec-cleanup"><details class="fold">' in html_ok
    assert '<section class="section" data-section="first_anomaly" id="sec-first_anomaly"><details class="fold">' in html_ok
    # obs-0023 is rendered as a single gallery card (1 inline data URI img tag for obs-0023 + 1 for obs-0024)
    assert html_ok.count('<img src="data:image/') == 2

    run_bad = _shared_frame_run(tmp_path, verdict="failed", label="失败", with_findings=True, cleanup_ok=False, with_anomaly=True)
    html_bad = report_html.render_run_html(run_bad, tmp_path)
    assert '<section class="section" data-section="findings" id="sec-findings"><details class="fold" open>' in html_bad
    assert '<section class="section" data-section="cleanup" id="sec-cleanup"><details class="fold" open>' in html_bad
    assert '<section class="section" data-section="first_anomaly" id="sec-first_anomaly"><details class="fold" open>' in html_bad


def test_console_page_html_has_result_first_overview_and_stays_safe():
    page = Path(__file__).parents[1].joinpath("vpdtest", "console", "page.html").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "<iframe", "http://", "https://", "allow-same-origin"):
        assert forbidden not in page, forbidden
    assert 'CustomEvent("vpd:select-run"' in page
    assert 'window.addEventListener("vpd:select-run"' in page
    assert 'CustomEvent("vpd:runs-loaded"' in page
    assert 'window.addEventListener("vpd:runs-loaded"' in page
    assert "function renderSuiteOverview(view, model, panel)" in page
    assert 'if (view.model_kind === "suite") {' in page
    assert "wb-chip-scenario" in page
    assert "btn-link btn-primary" in page
    assert "function groupGalleryEntries(entries)" in page
    assert len(re.findall(r'nonce="\{\{NONCE\}\}"', page)) >= 4
