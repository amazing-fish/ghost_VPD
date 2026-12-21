"""Focused tests for v0.4 safety, evidence integrity, privacy cleanup, and dep fail-fast fixes."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from vpdtest import evidence, locate, observe, report, report_html, run_diagnostic, runner, sysdialog
from vpdtest.devices import DeviceResult
from vpdtest.observe import Observer, RunStore
from vpdtest.tree import UiTree
from vpdtest.util import write_json
from vpdtest.workspace import Workspace


def test_corrupt_newest_observation_marks_explicit_fallback_and_metrics(tmp_path):
    rdir = tmp_path / "run-corrupt-flag"
    obs1 = rdir / "obs" / "obs-0001"
    obs2 = rdir / "obs" / "obs-0002"
    obs3 = rdir / "obs" / "obs-0003"
    obs4 = rdir / "obs" / "obs-0004"
    obs1.mkdir(parents=True)
    obs2.mkdir(parents=True)
    obs3.mkdir(parents=True)
    (obs4 / "observation.json").mkdir(parents=True)  # directory masquerading as observation.json
    (obs1 / "screen.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    write_json(obs1 / "observation.json", {
        "obs_id": "obs-0001",
        "ts": "2026-12-21T00:00:00Z",
        "foreground": "app.test",
        "page": {"state": "home"},
        "tree": {"status": "ok"},
        "screenshot": {"status": "ok", "path": "obs/obs-0001/screen.png", "sha256": "abc123"},
    })
    (obs2 / "observation.json").write_text('{"obs_id": "obs-0002", "broken": ', encoding="utf-8")
    (obs3 / "observation.json").write_text("{}", encoding="utf-8")

    diag_ev = run_diagnostic._latest_obs_evidence(rdir)
    assert diag_ev["obs_id"] == "obs-0001"
    assert diag_ev["fallback_from_corrupt"] is True
    assert diag_ev["corrupt_observations_skipped"] == ["obs-0004", "obs-0003", "obs-0002"]

    ev_meta = evidence.latest_obs_evidence(rdir, prefer_ok=True)
    assert ev_meta["obs_id"] == "obs-0001"
    assert ev_meta["fallback_from_corrupt"] is True
    assert ev_meta["corrupt_observations_skipped"] == ["obs-0004", "obs-0003", "obs-0002"]

    metrics = evidence.collect_run_metrics({"actions": 0, "steps": [], "cleanup": []}, rdir)
    assert metrics["corrupt_observations"] == 3

    gallery = report_html.render_evidence_gallery([ev_meta], rdir)
    assert "已从损坏观测回退" in gallery
    assert "obs-0002" in gallery


def test_read_obs_meta_and_image_src_reject_symlink_escape_and_allow_symlinked_parent(tmp_path):
    secret = tmp_path / "secret.png"
    secret.write_bytes(b"\x89PNG\r\n\x1a\nsecret")
    real_runs = tmp_path / "real_runs"
    rdir = real_runs / "run-escape"
    obs1 = rdir / "obs" / "obs-0001"
    obs1.mkdir(parents=True)
    write_json(obs1 / "observation.json", {
        "obs_id": "obs-0001",
        "ts": "2026-12-21T00:00:00Z",
        "screenshot": {"status": "ok", "path": "../secret.png"},
    })
    meta = evidence.read_obs_meta(rdir, "obs-0001")
    assert meta["screenshot_status"] == "invalid_path"
    assert meta["screenshot_exists"] is False
    assert report_html._image_src("../secret.png", rdir) == (None, False)
    with pytest.raises(ValueError):
        evidence.safe_rel_evidence_path(rdir, "C:foo.png")
    with pytest.raises(ValueError):
        evidence.safe_rel_evidence_path(rdir, "/etc/passwd")

    # Symlinked parent directory above run_dir (e.g. macOS /var -> /private/var) stays valid
    alias_runs = tmp_path / "alias_runs"
    alias_runs.symlink_to(real_runs)
    ok_obs = real_runs / "run-20261221-000001-aaaa" / "obs" / "obs-0001"
    ok_obs.mkdir(parents=True)
    (ok_obs / "screen.png").write_bytes(b"\x89PNG\r\n\x1a\nok")
    write_json(ok_obs / "observation.json", {
        "obs_id": "obs-0001",
        "ts": "2026-12-21T00:00:00Z",
        "screenshot": {"status": "ok", "path": "obs/obs-0001/screen.png"},
    })
    aliased_meta = evidence.latest_obs_evidence(alias_runs / "run-20261221-000001-aaaa")
    assert aliased_meta is not None and aliased_meta["screenshot_status"] == "ok"

    # Suite report may inline sibling ../run-*/obs/obs-NNNN/*.{png,jpg,jpeg,webp}, nothing else
    suite_dir = real_runs / "suite-20261221-000001-abcd"
    suite_dir.mkdir()
    src, inlined = report_html._image_src("../run-20261221-000001-aaaa/obs/obs-0001/screen.png", suite_dir)
    assert inlined is True and src.startswith("data:image/png;base64,")
    assert report_html._image_src("../run-20261221-000001-aaaa/events.jsonl", suite_dir) == (None, False)
    assert report_html._image_src("../secret.png", suite_dir) == (None, False)

    # Symlinked observation.json inside run_dir is counted as corrupt by metrics & skipped by latest
    obs2 = real_runs / "run-20261221-000001-aaaa" / "obs" / "obs-0002"
    obs2.mkdir(parents=True)
    (obs2 / "observation.json").symlink_to(ok_obs / "observation.json")
    assert evidence.collect_run_metrics({"actions": 0, "steps": [], "cleanup": []}, real_runs / "run-20261221-000001-aaaa")["corrupt_observations"] == 1
    assert evidence.latest_obs_evidence(real_runs / "run-20261221-000001-aaaa")["corrupt_observations_skipped"] == ["obs-0002"]

    link_path = obs1 / "screen.png"
    link_path.symlink_to(secret)
    assert report_html._image_src("obs/obs-0001/screen.png", rdir) == (None, False)


def test_empty_suite_html_is_not_rendered_as_passed():
    html_out = report_html.render_suite_html({
        "suite": "empty-suite",
        "suite_run": "suite-empty",
        "counts": {"passed": 0, "failed": 0, "error": 0, "blocked": 0, "pending": 0, "not_applicable": 0, "not_run": 0},
        "results": [],
        "not_run": [],
        "completed": True,
    })
    assert "空套件（无用例）" in html_out
    assert "全部通过" not in html_out


def test_session_none_outcome_not_rendered_literally(tmp_path):
    summary = {
        "session_id": "sess-test",
        "goal": "check none outcome",
        "overall": {"verdict": "blocked", "label": "阻塞"},
        "counts": {"passed": 0, "failed": 0, "error": 0, "blocked": 1, "pending": 0, "observe": 0},
        "metrics": {"obs_count": 0, "actions": 0},
        "verdict_evidence": [],
        "trail": [{
            "kind": "rejected",
            "bucket": "blocked",
            "outcome": None,
            "action": "tap",
            "select": "btn",
            "obs": [None, None],
            "screenshot_status": "unavailable",
            "reason": "",
        }],
        "ui_alerts": [],
    }
    html_out = report_html.render_session_html(summary, tmp_path)
    md_out = report.render_session(summary)
    assert "(None)" not in html_out
    assert "()" not in md_out
    assert "(None)" not in md_out


def test_observe_unlinks_cover_screen_tree_and_redacts_texts_on_fg_drift(tmp_path):
    store = RunStore(tmp_path, kind="run")
    fg_calls = iter(["app.test", "app.test", "com.other.secret"])

    class DriftDevice:
        kind = "fake"
        serial = "fake:drift"
        last_query_error = None
        last_query_error_detail = None
        process_query_error = None

        def foreground(self):
            return next(fg_calls)

        def dump_tree(self, _bundle, _path):
            return DeviceResult("dump_tree", False, True, None, None, "", 0, {"tree": {"attributes": {"type": "root"}, "children": []}})

        def dump_screen(self, _path):
            return DeviceResult("dump_screen", False, True, None, None, "", 0, {
                "tree": {"attributes": {"type": "root"}, "children": [
                    {"attributes": {"type": "Text", "text": "private notification", "bounds": "[0,0][100,40]"}, "children": []}
                ]}
            })

        def shown_windows(self):
            return ["SystemUI"]

        def screenshot(self, path):
            Path(path).write_bytes(b"\x89PNG\r\n\x1a\nshot")
            return DeviceResult("screenshot", False, True, None, None, "", 0, {})

        def display_info(self):
            return {"width": 1000, "height": 2000}

        def process_alive(self, _bundle):
            return True

    policy = SimpleNamespace(screenshot_allowed=lambda pkg: pkg == "app.test")
    states = SimpleNamespace(identify=lambda *args, **kwargs: {"state": "unknown", "interrupts": []})
    dialogs = {"priv_dlg": {"match": {"require_any_text": ["private notification"]}, "class": "unknown", "review": "pending"}}
    obs_inst = Observer(DriftDevice(), "app.test", policy, states, store, dialogs=dialogs, app_id="test_app")
    obs, _ = obs_inst.observe("drift-cover", screenshot=True)
    obs_dir = store.dir / "obs" / obs["obs_id"]
    assert not (obs_dir / "screen.png").exists()
    assert not (obs_dir / "cover" / "screen_tree.json").exists()
    assert obs["screen_cover"]["screen_tree"] is None
    assert obs["screen_cover"]["screen_tree_withheld"] is True
    assert obs["screen_cover"]["texts"] == []
    assert obs["screen_cover"]["matched"] is None
    assert "dialog" not in obs["screen_cover"]
    assert "private notification" not in json.dumps(obs, ensure_ascii=False)


def test_sysdialog_matches_dialog_text_past_60_items(tmp_path):
    children = [
        {"attributes": {"type": "Text", "text": f"item-{i}", "bounds": f"[0,{i * 20}][200,{i * 20 + 18}]"}, "children": []}
        for i in range(65)
    ]
    children.append({"attributes": {"type": "Text", "text": "特殊系统弹窗标题", "bounds": "[0,1400][300,1440]"}, "children": []})
    raw_tree = {"attributes": {"type": "root", "bounds": "[0,0][1000,2000]"}, "children": children}

    class DenseCoverDev:
        window_query_error = None

        def shown_windows(self):
            return ["SystemDialog"]

        def dump_screen(self, _path):
            return DeviceResult("dump_screen", False, True, None, None, "", 0, {"tree": raw_tree})

    store = RunStore(tmp_path, kind="run")
    dialogs = {"dense_dlg": {"match": {"require_any_text": ["特殊系统弹窗标题"]}, "class": "benign", "review": "reviewed"}}
    diag = sysdialog.diagnose_cover(DenseCoverDev(), store, store.dir / "cov", dialogs, app_id="test_app")
    assert len(diag["texts"]) == 60
    assert diag["matched"] == "dense_dlg"


def test_locate_reraises_missing_lxml_but_allows_optional_cv2_fallback(monkeypatch, tmp_path):
    def boom_xpath(_self, _expr):
        raise ModuleNotFoundError("No module named 'lxml'", name="lxml")

    monkeypatch.setattr(UiTree, "xpath", boom_xpath)
    tree = UiTree({
        "attributes": {"type": "root", "bounds": "[0,0][100,100]"},
        "children": [{"attributes": {"type": "Text", "text": "确认", "bounds": "[0,0][50,20]"}, "children": []}],
    })
    target = {"strategies": [{"kind": "xpath", "value": "//Text"}]}
    with pytest.raises(ModuleNotFoundError, match="lxml"):
        locate.resolve("t1", target, tree, None, tmp_path)

    # Optional cv2 missing on a template strategy must degrade to strategy error and fall back to text
    tpl = tmp_path / "btn.png"
    tpl.write_bytes(b"\x89PNG\r\n\x1a\n")
    shot = tmp_path / "shot.png"
    shot.write_bytes(b"\x89PNG\r\n\x1a\n")
    import vpdtest.templates as templates_mod

    def boom_cv2(*_args, **_kwargs):
        raise ModuleNotFoundError("No module named 'cv2'", name="cv2")

    monkeypatch.setattr(templates_mod, "match_template", boom_cv2)
    fallback_target = {"strategies": [{"kind": "template", "file": "btn.png"}, {"kind": "text", "value": "确认"}]}
    res = locate.resolve("t2", fallback_target, tree, str(shot), tmp_path)
    assert res["status"] == "found"
    assert res["strategy_kind"] == "text"
    assert res["attempts"][0]["status"] == "error"


def test_runner_invokes_safe_stop_on_uncaught_exception_when_motion_armed(tmp_path, monkeypatch):
    ws = Workspace(load_local_config=False)
    ws.runs_dir = tmp_path / "runs"
    ws.runs_dir.mkdir(parents=True, exist_ok=True)
    called = []

    def fake_safe_stop(executor, trigger, detail=None):
        called.append((trigger, detail))
        return {"trigger": trigger, "confirmed_stopped": True, "steps": []}

    orig_run_step = runner.Executor.run_step

    def arm_then_crash(self, step, case_id):
        if step["id"] == "S1":
            self.ctx.motion.arm("S1", "start")
            raise RuntimeError("boom while moving")
        return orig_run_step(self, step, case_id)

    monkeypatch.setattr(runner.safety_mod, "safe_stop", fake_safe_stop)
    monkeypatch.setattr(runner.Executor, "run_step", arm_then_crash)
    with pytest.raises(RuntimeError, match="boom while moving"):
        runner.run_case(ws, "TC-MOTOR-HM-002", device_spec="replay:motor_hm_base.json", propose=False)
    assert called and called[0][0] == "uncaught_exception"
    diag_files = list(ws.runs_dir.glob("*/run_diagnostic.json"))
    assert len(diag_files) == 1
    assert json.loads(diag_files[0].read_text(encoding="utf-8"))["phase"] == "step"
