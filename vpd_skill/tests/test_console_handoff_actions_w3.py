"""Slim PR-W3: authenticated Console POST /api/handoffs/<id>/claim|resolve and queue banner."""
from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from vpdtest import human_handoff
from vpdtest.console import server
from vpdtest.observe import RunStore
from vpdtest.util import read_json, write_json


def _req(box, method: str, path: str, *, host=None, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", box["port"], timeout=5)
    try:
        h = {"Host": host or f"127.0.0.1:{box['port']}", **(headers or {})}
        conn.request(method, path, body=body, headers=h)
        resp = conn.getresponse()
        return resp, resp.read()
    finally:
        conn.close()


@pytest.fixture
def served_w3(tmp_path):
    started = []

    def _start(*, runs_dir: Path | None = None, allow_input: bool = False):
        rdir = runs_dir or (tmp_path / "runs")
        rdir.mkdir(parents=True, exist_ok=True)
        store = RunStore(rdir, kind="console")
        console = server.Console(None, store, allow_input=allow_input, runs_dir=rdir)
        box: dict = {"console": console, "store": store, "runs_dir": rdir}
        ready = threading.Event()
        stop = threading.Event()

        def on_ready(url, port):
            box["url"] = url
            box["port"] = port
            box["token"] = url.split("token=", 1)[1]
            ready.set()

        th = threading.Thread(
            target=lambda: server.serve(console, port=0, on_ready=on_ready, stop=stop),
            daemon=True,
        )
        th.start()
        assert ready.wait(timeout=5)
        started.append((stop, th))
        return box

    yield _start
    for stop, th in started:
        stop.set()
        th.join(timeout=5)


def _seed_handoff(runs_dir: Path, run_id: str = "run-w3-01", event_id: str | None = None) -> tuple[str, Path, bytes]:
    rdir = runs_dir / run_id
    rdir.mkdir(parents=True, exist_ok=True)
    write_json(rdir / "run.json", {
        "run_id": run_id,
        "case": {"id": "TC-W3-01", "title": "测试交接"},
        "verdict": {"verdict": "pending", "action_required": "请人工核对现场"},
    })
    ev = event_id or ("d" * 64)
    hpath = runs_dir / ".human-handoffs" / f"{ev}.json"
    write_json(hpath, {"event_id": ev, "source": {"record": run_id}})
    return ev, hpath, hpath.read_bytes()


def test_human_handoff_claim_and_resolve_helpers_preserve_event_record(tmp_path):
    runs = tmp_path / "runs"
    ev, hpath, orig_bytes = _seed_handoff(runs)

    ins0 = human_handoff.inspect_handoff(runs, ev)
    assert ins0 == {"event_id": ev, "source": {"record": "run-w3-01"}, "claim": "unclaimed"}

    c1 = human_handoff.claim_handoff(runs, ev)
    assert c1["claim"] == "acquired"
    c2 = human_handoff.claim_handoff(runs, ev)
    assert c2["claim"] == "already_claimed"
    assert hpath.read_bytes() == orig_bytes  # never mutate <event_id>.json

    r1 = human_handoff.resolve_handoff(
        runs, ev, resolved_by="  alice  ", resolution="manual_fixed", note="  已核对现场  ",
    )
    assert r1["resolved"]["event_id"] == ev
    assert r1["resolved"]["resolved_by"] == "alice"
    assert r1["resolved"]["resolution"] == "manual_fixed"
    assert r1["resolved"]["note"] == "已核对现场"
    assert r1["resolved"]["ts"]
    assert hpath.read_bytes() == orig_bytes
    assert read_json(runs / ".human-handoffs" / f"{ev}.resolved.json") == r1["resolved"]

    # Overwrite/update resolution is permitted cleanly without touching event record
    r2 = human_handoff.resolve_handoff(runs, ev, resolved_by="bob", resolution="ignored", note=None)
    assert r2["resolved"]["resolution"] == "ignored"
    assert r2["resolved"]["note"] == ""
    assert hpath.read_bytes() == orig_bytes


@pytest.mark.parametrize("bad_kwargs", [
    {"resolved_by": "alice", "resolution": "unknown_status", "note": ""},
    {"resolved_by": "", "resolution": "manual_fixed", "note": ""},
    {"resolved_by": "   ", "resolution": "manual_fixed", "note": ""},
    {"resolved_by": "a" * (human_handoff.MAX_RESOLVED_BY_LEN + 1), "resolution": "manual_fixed", "note": ""},
    {"resolved_by": "alice\n", "resolution": "manual_fixed", "note": ""},
    {"resolved_by": "alice\x00bob", "resolution": "manual_fixed", "note": ""},
    {"resolved_by": "alice", "resolution": 123, "note": ""},
    {"resolved_by": 123, "resolution": "manual_fixed", "note": ""},
    {"resolved_by": "alice", "resolution": "manual_fixed", "note": "n" * (human_handoff.MAX_NOTE_LEN + 1)},
    {"resolved_by": "alice", "resolution": "manual_fixed", "note": "bad\x07note"},
    {"resolved_by": "alice", "resolution": "manual_fixed", "note": ["not-str"]},
])
def test_resolve_handoff_rejects_invalid_fields(tmp_path, bad_kwargs):
    runs = tmp_path / "runs"
    ev, _, _ = _seed_handoff(runs)
    with pytest.raises(ValueError):
        human_handoff.resolve_handoff(runs, ev, **bad_kwargs)


def test_claim_and_resolve_reject_missing_invalid_and_symlinked_paths(tmp_path):
    runs = tmp_path / "runs"
    ev, _, _ = _seed_handoff(runs)
    missing = "e" * 64

    with pytest.raises(ValueError):
        human_handoff.claim_handoff(runs, "short")
    with pytest.raises(FileNotFoundError):
        human_handoff.claim_handoff(runs, missing)
    with pytest.raises(FileNotFoundError):
        human_handoff.resolve_handoff(runs, missing, resolved_by="op", resolution="aborted")

    # Symlink guards for <event_id>.json, .claimed, and .resolved.json
    outside = tmp_path / "outside.json"
    write_json(outside, {"event_id": "f" * 64, "source": {"record": "run-x"}})
    hdir = runs / ".human-handoffs"
    try:
        (hdir / f"{'f' * 64}.json").symlink_to(outside)
        (hdir / f"{ev}.claimed").symlink_to(tmp_path)
        (hdir / f"{ev}.resolved.json").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError):
        human_handoff.claim_handoff(runs, "f" * 64)
    with pytest.raises(ValueError):
        human_handoff.claim_handoff(runs, ev)
    with pytest.raises(ValueError):
        human_handoff.resolve_handoff(runs, ev, resolved_by="op", resolution="aborted")


def test_console_handoff_claim_and_resolve_http_in_view_only_mode(served_w3, tmp_path):
    runs = tmp_path / "runs"
    ev, hpath, orig_bytes = _seed_handoff(runs)
    box = served_w3(runs_dir=runs, allow_input=False)
    tk = box["token"]
    origin = f"http://127.0.0.1:{box['port']}"
    h = {"X-VPD-Token": tk, "Content-Type": "application/json", "Origin": origin, "Sec-Fetch-Site": "same-origin"}

    # Initial GET shows pending_count == 1
    r0, b0 = _req(box, "GET", "/api/handoffs", headers={"X-VPD-Token": tk})
    assert r0.status == 200
    assert json.loads(b0)["pending_count"] == 1

    # Claim works even in --view-only / --no-device mode (allow_input=False)
    rc1, bc1 = _req(box, "POST", f"/api/handoffs/{ev}/claim", headers=h, body="{}")
    assert rc1.status == 200
    dc1 = json.loads(bc1)
    assert dc1["ok"] is True and dc1["claim"] == "acquired"

    # Empty body claim is also accepted
    rc2, bc2 = _req(box, "POST", f"/api/handoffs/{ev}/claim", headers={**h, "Content-Length": "0"})
    assert rc2.status == 200
    assert json.loads(bc2)["claim"] == "already_claimed"

    # GET reflects claimed and pending_count decremented
    r1, b1 = _req(box, "GET", "/api/handoffs", headers={"X-VPD-Token": tk})
    assert r1.status == 200
    d1 = json.loads(b1)
    assert d1["pending_count"] == 0
    assert d1["handoffs"][0]["claim"] == "claimed"

    # Resolve records sidecar without mutating <event_id>.json or logging raw note prose
    secret_note = "已完成现场确认-不应进事件日志"
    rr, br = _req(
        box, "POST", f"/api/handoffs/{ev}/resolve", headers=h,
        body=json.dumps({"resolution": "manual_fixed", "resolved_by": "operator", "note": secret_note}).encode("utf-8"),
    )
    assert rr.status == 200
    dr = json.loads(br)
    assert dr["ok"] is True and dr["resolved"]["resolution"] == "manual_fixed"
    assert hpath.read_bytes() == orig_bytes

    r2, b2 = _req(box, "GET", "/api/handoffs", headers={"X-VPD-Token": tk})
    assert r2.status == 200
    d2 = json.loads(b2)
    assert d2["pending_count"] == 0
    assert d2["handoffs"][0]["resolved"]["resolved_by"] == "operator"
    assert d2["handoffs"][0]["resolved"]["note"] == secret_note

    # Console events log structured events without raw note text
    ev_lines = (box["store"].dir / "events.jsonl").read_text(encoding="utf-8")
    assert '"handoff_claim"' in ev_lines and '"handoff_resolve"' in ev_lines
    assert secret_note not in ev_lines

    # Raw /api/input stays strictly forbidden when allow_input=False
    ri, _ = _req(box, "POST", "/api/input", headers=h, body=json.dumps({"op": "wake"}).encode("utf-8"))
    assert ri.status == 403


def test_console_handoff_post_security_and_error_gates(served_w3, tmp_path):
    runs = tmp_path / "runs"
    ev, _, _ = _seed_handoff(runs)
    box = served_w3(runs_dir=runs, allow_input=False)
    tk = box["token"]
    origin = f"http://127.0.0.1:{box['port']}"
    h = {"X-VPD-Token": tk, "Content-Type": "application/json", "Origin": origin}
    resolve_body = json.dumps({"resolution": "manual_fixed", "resolved_by": "op"}).encode("utf-8")

    # Missing token, query token, wrong origin, cross-site Sec-Fetch-Site -> 403
    assert _req(box, "POST", f"/api/handoffs/{ev}/claim", headers={"Content-Type": "application/json"}, body="{}")[0].status == 403
    assert _req(box, "POST", f"/api/handoffs/{ev}/claim?token={tk}", headers={"Content-Type": "application/json"}, body="{}")[0].status == 403
    assert _req(box, "POST", f"/api/handoffs/{ev}/claim", headers={**h, "Origin": "http://evil.example"}, body="{}")[0].status == 403
    assert _req(box, "POST", f"/api/handoffs/{ev}/resolve", headers={**h, "Sec-Fetch-Site": "cross-site"}, body=resolve_body)[0].status == 403

    # Bad Host -> 421; wrong Content-Type -> 415; bad JSON / non-dict -> 400; empty resolve -> 413
    assert _req(box, "POST", f"/api/handoffs/{ev}/claim", host="evil.example", headers=h, body="{}")[0].status == 421
    assert _req(box, "POST", f"/api/handoffs/{ev}/claim", headers={**h, "Content-Type": "text/plain"}, body="{}")[0].status == 415
    assert _req(box, "POST", f"/api/handoffs/{ev}/resolve", headers=h, body=b"{bad")[0].status == 400
    assert _req(box, "POST", f"/api/handoffs/{ev}/resolve", headers=h, body=b"[1,2]")[0].status == 400
    assert _req(box, "POST", f"/api/handoffs/{ev}/resolve", headers={**h, "Content-Length": "0"})[0].status == 413

    # Malformed event_id -> 400; nonexistent event_id -> 404; POST /api/handoffs -> 404
    assert _req(box, "POST", "/api/handoffs/not-hex/claim", headers=h, body="{}")[0].status == 400
    assert _req(box, "POST", f"/api/handoffs/{'f' * 64}/claim", headers=h, body="{}")[0].status == 404
    assert _req(box, "POST", f"/api/handoffs/{'f' * 64}/resolve", headers=h, body=resolve_body)[0].status == 404
    assert _req(box, "POST", "/api/handoffs", headers=h, body="{}")[0].status == 404

    # Invalid resolution value -> 400
    assert _req(box, "POST", f"/api/handoffs/{ev}/resolve", headers=h, body=json.dumps({"resolution": "bogus"}).encode())[0].status == 400


def test_console_page_html_has_handoff_banner_and_safe_dom():
    html = (Path(server.PAGE)).read_text(encoding="utf-8")
    assert 'id="handoff-banner"' in html
    assert 'id="handoff-banner-open"' in html
    assert "/claim" in html
    assert "/resolve" in html
    assert "handoffsFormBusy" in html
    assert "handoffsSignature" in html
    assert "handoffsForceQueued" in html
    assert 'data-dirty' in html
    assert "innerHTML" not in html
    assert "http://" not in html and "https://" not in html
