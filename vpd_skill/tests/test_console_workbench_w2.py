"""NK3 PR-W2 tests: keep_awake reuse, last_evidence diagnostic, O(delta) tailing, read-only workbench APIs, and NK4 boundary."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from vpdtest import commands
from vpdtest.console import frames, progress
from vpdtest.console.server import Console, serve
from vpdtest.devices import DeviceResult
from vpdtest.observe import RunStore
from vpdtest.util import write_json
from test_console import FakeDevice, fake_jpeg, req
from test_console_cache_consistency import append_bytes, make_file, observe_reads, records


_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture
def served_w2(tmp_path):
    started = []

    def start(runs_dir: Path | None = None, allow_input: bool = False, keep_awake=None):
        rdir = Path(runs_dir) if runs_dir is not None else (tmp_path / "runs")
        rdir.mkdir(parents=True, exist_ok=True)
        dev = FakeDevice()
        store = RunStore(rdir, kind="console")
        con = Console(dev, store, rdir, allow_input=allow_input, keep_awake_min=keep_awake)
        ready, stop, box = threading.Event(), threading.Event(), {}

        def on_ready(url, port):
            box.update(url=url, port=port)
            ready.set()

        th = threading.Thread(target=serve, args=(con, "127.0.0.1", 0), kwargs={"on_ready": on_ready, "stop": stop}, daemon=True)
        th.start()
        assert ready.wait(5)
        started.append((stop, th))
        box.update(token=box["url"].split("token=", 1)[1], dev=dev, con=con, store=store, runs_dir=rdir)
        return box

    yield start
    for stop, th in started:
        stop.set()
        th.join(10)


def _sample_run(run_dir: Path, *, obs_id: str = "obs-0001", shot_rel: str | None = "obs/obs-0001/screen.png",
                shot_status: str = "ok", action_required: str | None = None, extra_obs: str | None = None) -> dict:
    run_dir.mkdir(parents=True, exist_ok=True)
    if shot_rel and shot_status == "ok":
        p = run_dir / shot_rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(_PNG_1X1)
    if extra_obs:
        extra = run_dir / "obs" / extra_obs / "screen.png"
        extra.parent.mkdir(parents=True, exist_ok=True)
        extra.write_bytes(_PNG_1X1)
    run = {
        "run_id": run_dir.name,
        "case": "TC-W2",
        "title": "W2 synthetic run",
        "validation_level": "offline_replay",
        "informal": True,
        "verdict": {"verdict": "passed", "label": "通过"},
        "steps": [],
        "cleanup": [],
        "assertions": [{"id": "A1", "result": "pass", "verified": True, "reason": "ok"}],
        "verdict_evidence": [{
            "role": "assertion:A1",
            "result": "pass",
            "obs_id": obs_id,
            "state": "home",
            "foreground": "com.example.app",
            "screenshot": shot_rel,
            "screenshot_status": shot_status,
            "fallback_from_corrupt": True,
            "corrupt_observations_skipped": ["obs-0002"],
            "screen_cover": {"matched": "home", "screen_tree": "obs/obs-0001/tree.json"},
        }],
    }
    if action_required:
        run["action_required"] = action_required
    write_json(run_dir / "run.json", run)
    (run_dir / "events.jsonl").write_bytes(records({"event": "run_start", "case": "TC-W2"}, {"event": "run_end", "verdict": "passed"}))
    return run


# ---- 1. keep_awake reuse ----
def test_console_reuses_keep_awake_and_never_restores_10000ms(tmp_path):
    rdir = tmp_path / "runs"
    dev = FakeDevice()
    dev.override = 10000
    con = Console(dev, RunStore(rdir, kind="console"), rdir, keep_awake_min=30).start()
    assert con.keep_awake["status"] == "applied" and con.keep_awake["source"] == "console"
    assert dev.calls == [("set_screen_off", 1800000)]
    con.close()
    assert dev.calls == [("set_screen_off", 1800000), ("set_screen_off", None)]
    events = (con.store.dir / "events.jsonl").read_text(encoding="utf-8")
    assert '"event": "keep_awake"' in events and '"event": "keep_awake_restore"' in events
    assert "console_keep_awake" not in events

    # Non-10000ms override IS restored verbatim
    dev2 = FakeDevice()
    dev2.override = 30000
    con2 = Console(dev2, RunStore(rdir, kind="console"), rdir, keep_awake_min=20).start()
    con2.close()
    assert dev2.calls == [("set_screen_off", 1200000), ("set_screen_off", 30000)]


@pytest.mark.parametrize("locked", [True, None])
def test_console_keep_awake_skips_when_locked_or_unknown(tmp_path, locked):
    rdir = tmp_path / "runs"
    dev = FakeDevice()
    dev.locked = locked
    con = Console(dev, RunStore(rdir, kind="console"), rdir, keep_awake_min=20).start()
    try:
        assert con.keep_awake["status"] == "skipped_locked"
        assert con.keep_awake["applied"] is False
        assert dev.calls == []
    finally:
        con.close()
    assert dev.calls == []


@pytest.mark.parametrize("bad_min", [-1, float("nan"), float("inf"), 241, True])
def test_console_rejects_invalid_keep_awake_min(tmp_path, bad_min):
    with pytest.raises(ValueError):
        Console(FakeDevice(), RunStore(tmp_path / "runs", kind="console"), tmp_path / "runs", keep_awake_min=bad_min)


# ---- 2. _read_diagnostic with last_evidence ----
def _base_diag(run_dir: Path) -> dict:
    return {
        "schema_version": 1,
        "run_id": run_dir.name,
        "dir": str(run_dir),
        "state": "tool_error",
        "phase": "step",
        "step": "S1",
        "error_type": "OSError",
        "persisted": True,
        "safety": {"motion_armed": False, "motion_timeout": False, "safety_hold": False},
    }


def test_read_diagnostic_accepts_valid_last_evidence(tmp_path):
    rdir = tmp_path / "run-diag-ok"
    rdir.mkdir()
    diag = {
        **_base_diag(rdir),
        "last_evidence": {
            "obs_id": "obs-0001",
            "ts": "2026-12-22T00:00:00Z",
            "state": "home",
            "foreground": "com.example.app",
            "screenshot": "obs/obs-0001/screen.png",
            "screenshot_status": "ok",
            "sha256": "abc123",
            "fallback_from_corrupt": True,
            "corrupt_observations_skipped": ["obs-0002"],
        },
    }
    write_json(rdir / "run_diagnostic.json", diag)
    (rdir / "events.jsonl").write_bytes(records({"event": "run_start", "case": "TC-D"}))
    out = progress.summarize(rdir)
    assert out["state"] == "tool_error"
    assert out["run_diagnostic"] == diag
    assert "read_errors" not in out


@pytest.mark.parametrize("bad_ev", [
    None,
    [],
    "obs-0001",
    {"obs_id": "../evil"},
    {"screenshot": "../escape.png"},
    {"screenshot": "/etc/passwd"},
    {"screenshot": "C:\\temp\\a.png"},
    {"screenshot": 123},
    {"fallback_from_corrupt": "yes"},
    {"corrupt_observations_skipped": ["../bad"]},
    {"unexpected_field": 1},
])
def test_read_diagnostic_rejects_malformed_last_evidence(tmp_path, bad_ev):
    rdir = tmp_path / "run-diag-bad"
    rdir.mkdir()
    write_json(rdir / "run_diagnostic.json", {**_base_diag(rdir), "last_evidence": bad_ev})
    out = progress.summarize(rdir)
    assert out["state"] == "unknown"
    assert "run_diagnostic" not in out
    assert {"source": "run_diagnostic.json", "reason": "invalid_record"} in out["read_errors"]


def test_read_diagnostic_rejects_symlink_last_evidence_screenshot(tmp_path):
    rdir = tmp_path / "run-diag-sym"
    (rdir / "obs" / "obs-0001").mkdir(parents=True)
    secret = tmp_path / "secret.png"
    secret.write_bytes(_PNG_1X1)
    try:
        (rdir / "obs" / "obs-0001" / "screen.png").symlink_to(secret)
    except OSError:
        pytest.skip("symlinks unavailable")
    write_json(rdir / "run_diagnostic.json", {
        **_base_diag(rdir),
        "last_evidence": {"obs_id": "obs-0001", "screenshot": "obs/obs-0001/screen.png", "screenshot_status": "ok"},
    })
    out = progress.summarize(rdir)
    assert out["state"] == "unknown" and "run_diagnostic" not in out


# ---- 3. O(delta) vs verify="full" ----
def test_delta_tailing_reads_at_most_8k_plus_delta_and_full_catches_middle_tamper(tmp_path, monkeypatch):
    head = records({"event": "run_start", "case": "SAME", "pad": "h" * 6000})
    middle = records({"event": "step_done", "step": "S1", "outcome": "passed", "pad": "m" * 6000})
    tail = records({"event": "observe", "state": "home", "pad": "t" * 6000})
    original = head + middle + tail
    assert len(original) > 18000
    f = make_file(tmp_path, original)

    s1 = progress._scan(f, verify="delta")
    assert s1.digest == hashlib.sha256(original).digest()

    extra = records({"event": "observe", "state": "next"})
    append_bytes(f, extra)
    with monkeypatch.context() as patch:
        reads, _ = observe_reads(patch, f)
        s2 = progress._scan(f, verify="delta")
    assert s2 is s1
    total_read = sum(n for _, n in reads)
    assert total_read <= 8192 + len(extra)
    assert s2.digest is None  # middle was intentionally skipped
    assert s2.last_obs_state == "next"

    # Rewrite middle bytes while preserving size, inode, mtime, head 4 KiB, and tail 4 KiB
    cur = f.read_bytes()
    st_before = f.stat()
    tampered = cur.replace(b'"outcome":"passed"', b'"outcome":"failed"', 1)
    assert tampered[:4096] == cur[:4096] and tampered[-4096:] == cur[-4096:]
    f.write_bytes(tampered)
    os.utime(f, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))

    s_delta = progress._scan(f, verify="delta")
    assert s_delta is s1 and s_delta.last_outcome == "passed"  # delta trades middle check for O(delta)
    s_full = progress._scan(f, verify="full")
    assert s_full is not s1 and s_full.last_outcome == "failed"
    assert s_full.digest == hashlib.sha256(tampered).digest()


@pytest.mark.parametrize("edit_where", ["head", "tail", "truncate", "swap"])
def test_delta_tailing_detects_head_tail_truncate_and_inode_swap(tmp_path, edit_where):
    head = records({"event": "run_start", "case": "ORIG", "pad": "h" * 6000})
    mid = records({"event": "observe", "state": "mid", "pad": "m" * 6000})
    tail = records({"pad": "t" * 6000, "event": "observe", "state": "tail"})
    data = head + mid + tail
    f = make_file(tmp_path, data)
    old = progress._scan(f, verify="delta")
    st_before = f.stat()
    if edit_where == "head":
        f.write_bytes(data.replace(b"ORIG", b"NEW!", 1))
        os.utime(f, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))
        fresh = progress._scan(f, verify="delta")
        assert fresh is not old and fresh.head["case"] == "NEW!"
    elif edit_where == "tail":
        f.write_bytes(data.replace(b'"state":"tail"', b'"state":"DIFF"', 1))
        os.utime(f, ns=(st_before.st_atime_ns, st_before.st_mtime_ns))
        fresh = progress._scan(f, verify="delta")
        assert fresh is not old and fresh.last_obs_state == "DIFF"
    elif edit_where == "truncate":
        f.write_bytes(records({"event": "run_start", "case": "SHORT"}))
        fresh = progress._scan(f, verify="delta")
        assert fresh is not old and fresh.head["case"] == "SHORT"
    else:
        alt = f.with_name("events.new")
        alt.write_bytes(records({"event": "run_start", "case": "SWAPPED"}))
        os.replace(alt, f)
        fresh = progress._scan(f, verify="delta")
        assert fresh is not old and fresh.head["case"] == "SWAPPED"


# ---- 4. Workbench HTTP APIs, Security, Sandbox CSP, Handoffs ----
def test_workbench_view_screen_report_and_auth(served_w2, tmp_path):
    real_runs = tmp_path / "real_runs"
    real_runs.mkdir()
    link_runs = tmp_path / "link_runs"
    use_runs = real_runs
    try:
        link_runs.symlink_to(real_runs, target_is_directory=True)
        use_runs = link_runs  # verifies symlinked parent dir above run_dir still works (#23)
    except OSError:
        pass

    rdir = real_runs / "run-w2-01"
    _sample_run(rdir, obs_id="obs-0001", extra_obs="obs-0003")
    (rdir / "report.html").write_text("<html><body><script>1</script>ok</body></html>", encoding="utf-8")
    (rdir / "diagnostic_report.html").write_text("<html><body>diag</body></html>", encoding="utf-8")

    # Also create suite referencing child screenshot
    sdir = real_runs / "suite-w2-01"
    sdir.mkdir()
    write_json(sdir / "suite_summary.json", {
        "suite": "S1",
        "completed": True,
        "counts": {"passed": 1},
        "deferred_handovers": [],
        "halted_devices": [],
        "results": [{"case": "TC-W2", "device": "d1", "run_id": rdir.name, "verdict": "passed"}],
        "verdict_evidence": [{
            "role": "child:TC-W2",
            "result": "passed",
            "obs_id": "obs-0001",
            "screenshot": f"../{rdir.name}/obs/obs-0001/screen.png",
            "screenshot_status": "ok",
        }],
    })
    (sdir / "events.jsonl").write_bytes(records({"event": "suite_start", "suite": "S1", "total": 1}, {"event": "suite_end"}))

    # Symlinked run directory inside runs_dir must be rejected
    outside = tmp_path / "outside_run"
    _sample_run(outside)
    sym_run = real_runs / "run-sym"
    try:
        sym_run.symlink_to(outside, target_is_directory=True)
    except OSError:
        sym_run = None

    # Withheld key-point entry
    wdir = real_runs / "run-withheld"
    _sample_run(wdir, shot_rel="obs/obs-0001/screen.png", shot_status="withheld")

    # Diagnostic run with last_evidence
    ddir = real_runs / "run-diag"
    (ddir / "obs" / "obs-0005").mkdir(parents=True)
    (ddir / "obs" / "obs-0005" / "screen.png").write_bytes(_PNG_1X1)
    write_json(ddir / "run_diagnostic.json", {
        **_base_diag(ddir),
        "last_evidence": {"obs_id": "obs-0005", "screenshot": "obs/obs-0005/screen.png", "screenshot_status": "ok"},
    })

    # Large (> 4 MiB) key-point screenshot
    ldir = real_runs / "run-large"
    _sample_run(ldir, shot_rel="obs/obs-0001/screen.png", shot_status="ok")
    large_png = _PNG_1X1 + b"\x00" * (4 * 1024 * 1024 + 128)
    (ldir / "obs" / "obs-0001" / "screen.png").write_bytes(large_png)

    box = served_w2(runs_dir=use_runs, allow_input=True)
    tk = box["token"]
    hdr = {"X-VPD-Token": tk}

    # /api/status exposes runs_dir
    r, body = req(box, "GET", "/api/status", headers=hdr)
    assert r.status == 200 and json.loads(body)["runs_dir"] == str(use_runs)

    # /api/runs/<id>/view
    r, body = req(box, "GET", "/api/runs/run-w2-01/view", headers=hdr)
    assert r.status == 200
    view = json.loads(body)
    assert view["model_kind"] == "run" and view["has_report_html"] is True and view["has_diagnostic_report_html"] is True
    assert view["model"]["assertions"][0]["verified_state"] == "verified"
    assert view["model"]["evidence"][0]["fallback_from_corrupt"] is True
    assert req(box, "GET", "/api/runs/run-w2-01/view?verify=full", headers=hdr)[0].status == 200
    assert req(box, "GET", "/api/runs/run-w2-01/view?verify=bogus", headers=hdr)[0].status == 400
    assert req(box, "GET", "/api/runs/run-w2-01/view?verify=full&verify=delta", headers=hdr)[0].status == 400
    assert req(box, "GET", "/api/runs/run-w2-01/view")[0].status == 401
    assert req(box, "GET", f"/api/runs/run-w2-01/view?token={tk}")[0].status == 401  # header required
    assert req(box, "GET", "/api/runs/run-w2-01/view", host="evil.example", headers=hdr)[0].status == 421
    assert req(box, "GET", "/api/runs/..%2Foutside_run/view", headers=hdr)[0].status == 404
    if sym_run is not None:
        assert req(box, "GET", "/api/runs/run-sym/view", headers=hdr)[0].status == 404

    # /api/runs/<id>/obs/<obs_id>/screen
    r, body = req(box, "GET", f"/api/runs/run-w2-01/obs/obs-0001/screen?token={tk}")
    assert r.status == 200 and body == _PNG_1X1
    assert r.getheader("Content-Type") == "image/png"
    assert r.getheader("X-Content-Type-Options") == "nosniff"
    assert r.getheader("Referrer-Policy") == "no-referrer"
    assert r.getheader("Cache-Control") == "no-store"
    assert req(box, "GET", f"/api/runs/run-w2-01/obs/obs-0003/screen?token={tk}")[0].status == 403  # non-key-point
    assert req(box, "GET", f"/api/runs/run-withheld/obs/obs-0001/screen?token={tk}")[0].status == 404
    assert req(box, "GET", f"/api/runs/run-diag/obs/obs-0005/screen?token={tk}")[0].status == 200
    r, body = req(box, "GET", f"/api/runs/run-large/obs/obs-0001/screen?token={tk}")
    assert r.status == 200 and len(body) == len(large_png)
    # Suite ../run-* containment
    assert req(box, "GET", f"/api/runs/suite-w2-01/obs/obs-0001/screen?token={tk}")[0].status == 200
    assert req(box, "GET", f"/api/runs/suite-w2-01/obs/obs-0001/screen?child=run-w2-01&token={tk}")[0].status == 200
    assert req(box, "GET", f"/api/runs/suite-w2-01/obs/obs-0001/screen?child=run-other&token={tk}")[0].status == 403
    assert req(box, "GET", f"/api/runs/suite-w2-01/obs/obs-0001/screen?child=bad&token={tk}")[0].status == 400
    # Auth / traversal
    assert req(box, "GET", "/api/runs/run-w2-01/obs/obs-0001/screen")[0].status == 401
    assert req(box, "GET", f"/api/runs/run-w2-01/obs/obs-0001/screen?token={tk}", host="evil.example")[0].status == 421
    assert req(box, "GET", f"/api/runs/run-w2-01/obs/..%2F..%2Fetc/screen?token={tk}")[0].status == 404

    # /runs/<id>/report.html sandbox CSP (NO allow-same-origin!)
    r, body = req(box, "GET", f"/runs/run-w2-01/report.html?token={tk}")
    assert r.status == 200 and b"<script>1</script>" in body
    assert r.getheader("Referrer-Policy") == "no-referrer"
    assert r.getheader("Cache-Control") == "no-store"
    assert r.getheader("X-Content-Type-Options") == "nosniff"
    assert r.getheader("X-Frame-Options") == "DENY"
    csp = r.getheader("Content-Security-Policy")
    assert "sandbox allow-scripts" in csp
    assert "allow-same-origin" not in csp
    assert "frame-ancestors 'none'" in csp
    assert req(box, "GET", f"/runs/run-w2-01/report.html?kind=diagnostic&token={tk}")[0].status == 200
    assert req(box, "GET", f"/runs/run-w2-01/report.html?kind=other&token={tk}")[0].status == 400
    assert req(box, "GET", "/runs/run-w2-01/report.html")[0].status == 401
    assert req(box, "GET", f"/runs/run-w2-01/report.html?token={tk}", host="evil.example")[0].status == 421
    assert req(box, "GET", f"/runs/..%2Foutside_run/report.html?token={tk}")[0].status == 404

    # POST to read-only routes is denied & non-integer Content-Length returns 400
    post_h = {"X-VPD-Token": tk, "Content-Type": "application/json", "Origin": f"http://127.0.0.1:{box['port']}"}
    assert req(box, "POST", "/api/handoffs", headers=post_h, body="{}")[0].status == 404
    assert req(box, "POST", "/api/runs/run-w2-01/view", headers=post_h, body="{}")[0].status == 404
    assert req(box, "POST", "/runs/run-w2-01/report.html", headers=post_h, body="{}")[0].status == 404
    assert req(box, "POST", "/api/input", headers={**post_h, "Content-Length": "abc"}, body="{}")[0].status == 400


def test_screen_rejects_symlink_and_bad_extension(served_w2, tmp_path):
    rdir = tmp_path / "runs" / "run-symshot"
    _sample_run(rdir, shot_rel=None, shot_status="ok")
    (rdir / "obs" / "obs-0001").mkdir(parents=True)
    secret = tmp_path / "secret.png"
    secret.write_bytes(_PNG_1X1)
    try:
        (rdir / "obs" / "obs-0001" / "screen.png").symlink_to(secret)
    except OSError:
        pytest.skip("symlinks unavailable")
    run = json.loads((rdir / "run.json").read_text(encoding="utf-8"))
    run["verdict_evidence"][0]["screenshot"] = "obs/obs-0001/screen.png"
    write_json(rdir / "run.json", run)
    (rdir / "obs" / "obs-0001" / "notes.html").write_text("<script>alert(1)</script>", encoding="utf-8")

    # Bad extension in verdict_evidence
    bdir = tmp_path / "runs" / "run-badext"
    _sample_run(bdir, shot_rel=None, shot_status="ok")
    (bdir / "obs" / "obs-0001").mkdir(parents=True)
    (bdir / "obs" / "obs-0001" / "screen.html").write_text("<x/>", encoding="utf-8")
    brun = json.loads((bdir / "run.json").read_text(encoding="utf-8"))
    brun["verdict_evidence"][0]["screenshot"] = "obs/obs-0001/screen.html"
    write_json(bdir / "run.json", brun)

    # Symlinked report.html
    srep = tmp_path / "runs" / "run-symrep"
    _sample_run(srep)
    (srep / "report.html").symlink_to(secret)

    box = served_w2(runs_dir=tmp_path / "runs")
    tk = box["token"]
    assert req(box, "GET", f"/api/runs/run-symshot/obs/obs-0001/screen?token={tk}")[0].status == 403
    assert req(box, "GET", f"/api/runs/run-badext/obs/obs-0001/screen?token={tk}")[0].status == 403
    assert req(box, "GET", f"/runs/run-symrep/report.html?token={tk}")[0].status == 403


def test_handoffs_api_read_only_and_auth(served_w2, tmp_path):
    runs_dir = tmp_path / "runs"
    r_present = runs_dir / "run-handoff-1"
    _sample_run(r_present, action_required="请在手机上完成二次确认")
    hdir = runs_dir / ".human-handoffs"
    hdir.mkdir(parents=True)
    ev1 = "a" * 64
    ev2 = "b" * 64
    write_json(hdir / f"{ev1}.json", {"event_id": ev1, "source": {"record": r_present.name}})
    write_json(hdir / f"{ev2}.json", {"event_id": ev2, "source": {"record": "run-deleted"}})
    (hdir / f"{ev2}.claimed").mkdir()
    before = {p.name: p.read_bytes() if p.is_file() else "DIR" for p in sorted(hdir.iterdir())}

    box = served_w2(runs_dir=runs_dir)
    tk = box["token"]
    assert req(box, "GET", f"/api/handoffs?token={tk}")[0].status == 401  # header required
    assert req(box, "GET", "/api/handoffs", host="evil.example", headers={"X-VPD-Token": tk})[0].status == 421
    r, body = req(box, "GET", "/api/handoffs", headers={"X-VPD-Token": tk})
    assert r.status == 200
    data = json.loads(body)
    assert data["runs_dir"] == str(runs_dir) and data["pending_count"] == 1
    by_id = {it["event_id"]: it for it in data["handoffs"]}
    assert by_id[ev1]["claim"] == "unclaimed" and by_id[ev1]["action_required"] == "请在手机上完成二次确认"
    assert by_id[ev2]["claim"] == "claimed" and by_id[ev2]["source_missing"] is True
    assert "源记录已缺失" in by_id[ev2]["display_message"]

    after = {p.name: p.read_bytes() if p.is_file() else "DIR" for p in sorted(hdir.iterdir())}
    assert after == before  # strictly read-only


# ---- 5. NK4 FRAME_SOURCE_FACTORIES & cmd_console ----
def test_frame_source_factories_extensible_and_cmd_console_platform_neutral(tmp_path, monkeypatch):
    started = []

    class CustomSource:
        name = "wda_mjpeg"

        def __init__(self, hub):
            self.hub = hub

        def start(self):
            started.append(self.name)
            self.hub.push(fake_jpeg(400, 800))

        def stop(self):
            return None

    monkeypatch.setitem(frames.FRAME_SOURCE_FACTORIES, "ios", lambda dev, hub, tmp_dir, cb: (CustomSource(hub), None))

    class IosDev(FakeDevice):
        kind, serial, spec = "ios", "SIM-01", "ios:SIM-01"

    dev = IosDev()
    con = Console(dev, RunStore(tmp_path / "runs", kind="console"), tmp_path / "runs").start()
    try:
        assert started == ["wda_mjpeg"] and con.src.name == "wda_mjpeg" and con.fast is None
    finally:
        con.close()

    # cmd_console rejects replay:, rejects missing snapshot(), accepts non-hdc device with snapshot()
    class FakeWs:
        def __init__(self, device_obj):
            self.runs_dir = tmp_path / "runs"
            self.config = {}
            self._dev = device_obj

        def device(self, spec):
            return self._dev

    args = SimpleNamespace(host="127.0.0.1", port=0, duration=0, no_device=False, device="replay:w.json",
                           source="auto", view_only=True, max_fps=12.0, keep_awake=None)
    with pytest.raises(ValueError, match="replay"):
        commands.cmd_console(FakeWs(None), args)

    args.device = "ios:SIM-01"
    with pytest.raises(ValueError, match="snapshot"):
        commands.cmd_console(FakeWs(SimpleNamespace(kind="ios", serial="SIM-01")), args)

    called = {}
    monkeypatch.setattr("vpdtest.console.server.serve", lambda con, *a, **kw: called.setdefault("spec", con.device.spec))
    commands.cmd_console(FakeWs(IosDev()), args)
    assert called["spec"] == "ios:SIM-01"


# ---- 6. page.html static security check ----
def test_page_html_workbench_has_no_unsafe_dom_external_urls_or_iframe():
    page = Path(__file__).parents[1].joinpath("vpdtest", "console", "page.html").read_text(encoding="utf-8")
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "<iframe", "http://", "https://", "allow-same-origin"):
        assert forbidden not in page, forbidden
    assert 'id="p-handoffs"' in page and 'id="handoffs-tray"' in page and 'id="workbench"' in page
    assert 'id="wb-lightbox"' in page and 'rel: "noopener noreferrer"' in page and "verify=full" in page
    assert len(re.findall(r'nonce="\{\{NONCE\}\}"', page)) >= 4
    assert "child=" in page and "read_errors" in page and r"/^(?:\.\.\/(run-[A-Za-z0-9_.\-]+)|cases\/([A-Za-z0-9][A-Za-z0-9_.\-]{0,127}))\/obs\/(obs-[0-9]{4,})\//.exec" in page


def test_review_regressions_view_schema_errors_symlinks_and_valid_id(tmp_path):
    # #4: trailing newline rejected by valid_id
    assert progress.valid_id("run-123\n") is False
    assert progress.valid_id("run-123") is True

    # #1: schema-invalid JSON dicts in view() record read_errors instead of raising TypeError
    runs = tmp_path / "runs"
    bad_run = runs / "run-bad-schema"
    bad_run.mkdir(parents=True)
    write_json(bad_run / "run.json", {"steps": "oops", "assertions": 42})
    (bad_run / "events.jsonl").write_bytes(records({"event": "run_start", "case": "X"}))
    v = progress.view(runs, "run-bad-schema")
    assert v["model"] is None and v["model_kind"] is None
    assert {"source": "run.json", "reason": "invalid_record"} in v["read_errors"]

    bad_suite = runs / "suite-bad-schema"
    bad_suite.mkdir(parents=True)
    write_json(bad_suite / "suite_summary.json", {"results": 123})
    (bad_suite / "events.jsonl").write_bytes(records({"event": "suite_start", "suite": "S", "total": 1}))
    vs = progress.view(runs, "suite-bad-schema")
    assert vs["model"] is None and {"source": "suite_summary.json", "reason": "invalid_record"} in vs["read_errors"]

    # #2: symlinked run.json and run_diagnostic.json blocked in _collect() AND view()
    ext_run = tmp_path / "ext_run.json"
    write_json(ext_run, {"verdict": {"verdict": "passed", "label": "通过"}, "steps": [], "assertions": []})
    ext_diag = tmp_path / "ext_diag.json"
    sym_dir = runs / "run-sym-meta"
    sym_dir.mkdir(parents=True)
    (sym_dir / "events.jsonl").write_bytes(records({"event": "run_start", "case": "X"}, {"event": "run_end", "verdict": "passed"}))
    write_json(ext_diag, _base_diag(sym_dir))
    try:
        (sym_dir / "run.json").symlink_to(ext_run)
        (sym_dir / "run_diagnostic.json").symlink_to(ext_diag)
    except OSError:
        pytest.skip("symlinks unavailable")
    sv = progress.view(runs, "run-sym-meta")
    assert sv["model"] is None and "diagnostic_model" not in sv
    assert "verdict_label" not in sv["summary"]
    assert {"source": "run.json", "reason": "invalid_record"} in sv["read_errors"]
    assert {"source": "run_diagnostic.json", "reason": "invalid_record"} in sv["read_errors"]

    # nit: unregistered stream kind sets explicit fallback_reason
    hub = frames.FrameHub()
    src, fast, reason = frames.build_frame_source(SimpleNamespace(kind="android"), hub, tmp_path / "tmp", source="stream")
    assert isinstance(src, frames.SnapshotSource) and fast is None and reason and "android" in reason

    # nit: handoff source.record must be str
    hdir = runs / ".human-handoffs"
    hdir.mkdir(parents=True)
    bad_ev = "c" * 64
    write_json(hdir / f"{bad_ev}.json", {"event_id": bad_ev, "source": {"record": 123}})
    h = progress.list_handoffs(runs)
    assert h["handoffs"] == [] and {"source": f"{bad_ev}.json", "reason": "invalid_record"} in h["read_errors"]


def test_keypoint_screen_handles_non_list_verdict_evidence_and_results(tmp_path):
    runs = tmp_path / "runs"
    for rid, filename, payload in (
        ("run-nonlist", "run.json", {"verdict_evidence": 123}),
        ("explore-nonlist", "exploration.json", {"verdict_evidence": "oops"}),
        ("session-nonlist", "session_report.json", {"verdict_evidence": {"obs_id": "obs-0001"}}),
        ("suite-nonlist-1", "suite_summary.json", {"verdict_evidence": 99, "results": 42}),
        ("suite-nonlist-2", "suite_summary.json", {"results": [{"verdict_evidence": "bad"}]}),
    ):
        d = runs / rid
        d.mkdir(parents=True)
        write_json(d / filename, payload)
        code, data, _ = progress.read_keypoint_screen(runs, rid, "obs-0001")
        assert code == 403 and data is None


