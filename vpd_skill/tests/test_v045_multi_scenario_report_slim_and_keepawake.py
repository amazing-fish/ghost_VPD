"""v0.4.5 tests: optional runtime defaults, multi-scenario suites, HTML dedup/JPEG slimming, and default auto-restore keep_awake."""
from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from vpdtest import cases as case_mod
from vpdtest import commands as cmd_mod
from vpdtest import report_html, runtime_data
from vpdtest.cli import build_parser
from vpdtest.observe import write_json
from vpdtest.workspace import Workspace

PROD_DATA = Path(__file__).resolve().parents[1] / "data"
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _make_noisy_large_png(seed: int, width: int = 1828, height: int = 2584) -> bytes:
    """Create a realistic high-resolution PNG (>500 KiB) resembling a mobile screenshot."""
    rng = np.random.default_rng(seed)
    canvas = np.full((height, width, 3), 240, dtype=np.uint8)
    # Draw UI-like blocks and subtle texture bands so JPEG compresses cleanly like a real app screen
    for y in range(0, height, 120):
        color = rng.integers(30, 230, size=3, dtype=np.uint8)
        canvas[y : y + 80, 40 : width - 40] = color
    noise = rng.integers(0, 14, size=(height // 4, width // 4, 3), dtype=np.uint8)
    noise_big = cv2.resize(noise, (width, height), interpolation=cv2.INTER_NEAREST)
    canvas = cv2.add(canvas, noise_big)
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    raw = buf.tobytes()
    assert len(raw) > 200 * 1024
    return raw


def test_runtime_defaults_and_positive_index_validation():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    case = ws.load_case("TC-QK-230")
    assert runtime_data.structure_issues(case, app) == []

    # Default fills spot_index & waypoint_index when only vin_tail is passed
    resolved = runtime_data.prepare(case, {"vin_tail": "S00133"})
    assert resolved == {"vin_tail": "S00133", "spot_index": "1", "waypoint_index": "1"}

    # Explicit override works
    resolved2 = runtime_data.prepare(case, {"vin_tail": "S00133", "waypoint_index": "2"})
    assert resolved2 == {"vin_tail": "S00133", "spot_index": "1", "waypoint_index": "2"}

    # Invalid waypoint_index values rejected
    for bad in ("0", "-1", "100", "abc", "1] or [1"):
        with pytest.raises(ValueError, match="1-99"):
            runtime_data.prepare(case, {"vin_tail": "S00133", "waypoint_index": bad})

    # Invalid default rejected in structure_issues
    bad_case = dict(case)
    bad_case["test_data"] = {
        "vin_tail": {"runtime": True},
        "spot_index": {"runtime": True, "default": "0"},
        "waypoint_index": {"runtime": True, "default": "1"},
    }
    assert any(i["field"] == "test_data.spot_index.default" for i in runtime_data.structure_issues(bad_case, app))


def test_real_v04_suites_preflight_and_data_dry_run():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    for suite_name, expected_len in (("v04_qiankun_full", 20), ("v04_qk230_waypoints", 2)):
        suite = ws.load_suite(suite_name)
        assert len(suite["cases"]) == expected_len
        cids = [e["id"] if isinstance(e, dict) else e for e in suite["cases"]]
        case_mod.preflight_batch(ws, cids)
        for entry in suite["cases"]:
            cid = entry["id"] if isinstance(entry, dict) else entry
            edata = entry.get("data") if isinstance(entry, dict) else None
            resolved, miss = runtime_data.prepare_suite_entry(ws.load_case(cid), {"vin_tail": "S00133"}, edata)
            assert miss is None, (suite_name, cid, miss)
            assert resolved["vin_tail"] == "S00133" if "vin_tail" in (resolved or {}) else True
    wp_suite = ws.load_suite("v04_qk230_waypoints")
    r1, m1 = runtime_data.prepare_suite_entry(ws.load_case("TC-QK-230"), {"vin_tail": "S00133"}, wp_suite["cases"][0]["data"])
    r2, m2 = runtime_data.prepare_suite_entry(ws.load_case("TC-QK-230"), {"vin_tail": "S00133"}, wp_suite["cases"][1]["data"])
    assert m1 is None and r1["waypoint_index"] == "1"
    assert m2 is None and r2["waypoint_index"] == "2"


def test_cmd_suite_multi_scenario_creates_distinct_dirs_and_auto_restores_keep_awake(tmp_path, monkeypatch):
    ws = Workspace(str(tmp_path), load_local_config=False)
    write_json(ws.root / "cases" / "TC-MULTI.json", {
        "id": "TC-MULTI",
        "version": 1,
        "status": "regression",
        "app": "qiankun_hm",
        "title": "多路点示例",
        "goal": "同用例多路点",
        "preconditions": ["已登录"],
        "test_data": {
            "vin_tail": {"runtime": True},
            "waypoint_index": {"runtime": True, "default": "1"},
        },
        "steps": [{"id": "S1", "action": "tap", "target": "qk_home_fav_waypoint_panel_btn_by_index",
                   "target_params": {"waypoint_index": "${var:waypoint_index}"}, "desc": "点路点"}],
        "assertions": [{"id": "A1", "at": "S1", "type": "text_present", "text": "编辑", "desc": "含编辑"}],
    })
    write_json(ws.root / "suites" / "multi_wp.json", {
        "id": "multi_wp",
        "cases": [
            {"id": "TC-MULTI", "scenario": "wp1", "data": {"waypoint_index": "1"}},
            {"id": "TC-MULTI", "scenario": "wp2", "data": {"waypoint_index": "2"}},
        ],
    })
    monkeypatch.setattr(cmd_mod.case_mod, "preflight_batch", lambda *a, **kw: None)
    seen_data = []
    restored_calls = []
    monkeypatch.setattr(
        cmd_mod, "restore_keep_awake",
        lambda dev, _store, rec, source="suite": restored_calls.append((dev.spec, rec, source)) or {"restored": True},
    )
    monkeypatch.setattr(ws, "device", lambda spec: SimpleNamespace(spec=spec))

    def fake_run_case(_ws, cid, **kwargs):
        runs_root = kwargs["runs_dir"]
        rid = kwargs["run_id"]
        rv = kwargs["runtime_values"]
        seen_data.append((rid, dict(rv)))
        rdir = runs_root / rid
        rdir.mkdir(parents=True, exist_ok=True)
        verdict = "failed" if rv["waypoint_index"] == "1" else "passed"
        run = {
            "run_id": rid,
            "dir": str(rdir),
            "validation_level": "offline_replay",
            "informal": False,
            "case": {"id": cid, "title": "多路点示例", "status": "regression"},
            "steps": [],
            "assertions": [],
            "verdict": {
                "verdict": verdict, "label": "失败" if verdict == "failed" else "通过",
                "product_verdict": verdict, "product_failed": verdict == "failed",
                "attribution": "product" if verdict == "failed" else None,
                "execution": {"status": "completed", "errors": []},
                "coverage": {}, "not_verified": [], "known_issue": None,
                "recovered": False, "adapted": False, "first_anomaly": None, "findings": [],
            },
            "keep_awake": {"status": "applied", "applied": True, "previous_override_ms": None, "effective_ms": 900000},
            "verdict_evidence": [],
            "asset_review": {"required": False, "valid": True, "status": "not_required"},
        }
        write_json(rdir / "run.json", run)
        return run

    monkeypatch.setattr(cmd_mod, "run_case", fake_run_case)
    # Note: omit restore_keep_awake attribute entirely to verify default=True
    args = SimpleNamespace(
        suite="multi_wp",
        device=["hdc:DEV001"],
        data=["vin_tail=S00133"],
        keep_awake=15.0,
        propose=False,
        authorize=[],
        supervisor=None,
    )
    out = cmd_mod.cmd_suite(ws, args)
    assert seen_data == [
        ("01_TC-MULTI__wp1", {"vin_tail": "S00133", "waypoint_index": "1"}),
        ("02_TC-MULTI__wp2", {"vin_tail": "S00133", "waypoint_index": "2"}),
    ]
    assert [r["scenario"] for r in out["results"]] == ["wp1", "wp2"]
    assert [r["verdict"] for r in out["results"]] == ["failed", "passed"]
    assert len(restored_calls) == 1 and restored_calls[0][0] == "hdc:DEV001"

    md_text = Path(out["report"]).read_text(encoding="utf-8")
    html_text = Path(out["report_html"]).read_text(encoding="utf-8")
    assert "TC-MULTI [wp1]" in md_text and "TC-MULTI [wp2]" in md_text
    assert "wp1" in html_text and "wp2" in html_text
    assert "01_TC-MULTI__wp1/report.html" in html_text
    assert "02_TC-MULTI__wp2/report.html" in html_text


def test_html_deduplicates_shared_obs_and_compresses_large_pngs_under_5mb(tmp_path):
    suite_dir = tmp_path / "suite-20261226-000001-slim"
    results = []
    # Small 1x1 PNG must stay untouched as lossless image/png
    small_obs = suite_dir / "cases" / "01_TC-SMALL" / "obs" / "obs-0001"
    small_obs.mkdir(parents=True)
    (small_obs / "screen.png").write_bytes(PNG_1X1)
    small_src, small_inlined = report_html._image_src("cases/01_TC-SMALL/obs/obs-0001/screen.png", suite_dir)
    assert small_inlined is True and small_src and small_src.startswith("data:image/png;base64,")

    # Realistic 20-case suite: each case has 7 assertions sharing 1 large noisy 1828x2584 PNG
    for i in range(1, 21):
        child = f"{i:02d}_TC-QK-{240 + i}"
        obs_dir = suite_dir / "cases" / child / "obs" / "obs-0001"
        obs_dir.mkdir(parents=True, exist_ok=True)
        (obs_dir / "screen.png").write_bytes(_make_noisy_large_png(seed=i))
        ev = [
            {
                "role": f"assertion:A{j}",
                "result": "pass",
                "obs_id": "obs-0001",
                "state": "qk_vpd_home",
                "screenshot": "obs/obs-0001/screen.png",
                "screenshot_status": "ok",
                "reason": f"断言 A{j} 通过",
            }
            for j in range(1, 8)
        ]
        results.append({
            "case": f"TC-QK-{240 + i}",
            "run_id": f"{suite_dir.name}/cases/{child}",
            "run_rel": f"cases/{child}",
            "verdict": "passed",
            "verdict_evidence": ev,
        })
    summary = {
        "suite": "v04_qiankun_full",
        "suite_run": suite_dir.name,
        "completed": True,
        "counts": {"passed": 20, "failed": 0, "error": 0, "blocked": 0, "pending": 0, "not_applicable": 0, "not_run": 0},
        "results": results,
        "verdict_evidence": [],
    }
    html_out = report_html.render_suite_html(summary, suite_dir)
    html_bytes = len(html_out.encode("utf-8"))
    # 20 unique shots instead of 140 duplicates, compressed as JPEG
    assert html_out.count('<img src="data:image/') == 20
    assert html_out.count('<img src="data:image/jpeg;base64,') == 20
    assert "assertion:A1" in html_out and "assertion:A7" in html_out
    assert html_bytes < 5 * 1024 * 1024, f"report too large: {html_bytes} bytes"


def test_cli_restore_keep_awake_defaults_true_with_opt_out():
    parser = build_parser()
    for argv in (
        ["run", "TC-QK-240"],
        ["suite", "v04_qiankun_full"],
        ["explore", "--start", "qk_vpd_home"],
    ):
        assert parser.parse_args(argv).restore_keep_awake is True
        assert parser.parse_args(argv + ["--restore-keep-awake"]).restore_keep_awake is True
        assert parser.parse_args(argv + ["--no-restore-keep-awake"]).restore_keep_awake is False
