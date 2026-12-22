"""Focused unit & contract tests for PR-C1: A1, B1, E3-3, and E3-4."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from conftest import SKILL, WORLDS, world

from vpdtest import cli, experience, runner, workspace
from vpdtest.devices.replay import load_world
from vpdtest.experience import ExperienceStore
from vpdtest.knowledge import KnowledgeStore, applicability
from vpdtest.unlock import clear_unlock_guard, inspect_unlock_guard, unlock_guard_path
from vpdtest.util import read_json, read_jsonl, write_json


def _run_cli(ws, capsys, *argv: str) -> tuple[int, dict]:
    code = cli.main(["--workspace", str(ws.root), *argv])
    raw = capsys.readouterr().out.strip()
    assert raw, f"expected JSON stdout for argv={argv!r}"
    return code, json.loads(raw)


def _walk_nodes(node: dict):
    yield node
    for child in node.get("children") or []:
        yield from _walk_nodes(child)


def _motor_304241_world(tmp_path: Path, *, logged_in: bool = True) -> str:
    data = load_world(WORLDS / "motor_hm_base.json")
    data.pop("extends", None)
    data["app_version"] = "3.0.4.241"
    if logged_in:
        data["env_facts"] = {"account_state": "logged_in"}
        for screen in data["screens"].values():
            for node in _walk_nodes(screen["root"]):
                if node.get("text") == "注册/登录":
                    node["text"] = "我的车辆"
    path = tmp_path / f"motor_304241_{'in' if logged_in else 'out'}.json"
    write_json(path, data)
    return f"replay:{path}"


def _inject_drift_ambiguity(ws) -> None:
    path = ws.app("motor_hm").dir / "targets.json"
    targets = read_json(path)
    targets["targets"]["tab_my"]["strategies"].insert(
        0, {"kind": "text", "value": "我的", "source": "synthetic B1 ambiguity"}
    )
    write_json(path, targets)


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    if not root.exists():
        return {}
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# ---------------------------------------------------------------------------
# A1: Unlock all 3 confirmed version-pinned knowledge rules
# ---------------------------------------------------------------------------


def test_a1_only_confirmed_rules_unlocked_and_unconfirmed_untouched():
    kn = KnowledgeStore(SKILL / "data")
    items = kn.items()
    by_id = {it["id"]: it for it in items}

    assert by_id["K-MOT-001"]["status"] == "confirmed"
    assert by_id["K-MOT-001"]["applies_to"] == {"app": "motor_hm"}
    assert by_id["K-MOT-002"]["status"] == "confirmed"
    assert by_id["K-MOT-002"]["applies_to"] == {"app": "motor_hm"}
    assert by_id["K-QK-OBS-202"]["status"] == "confirmed"
    assert by_id["K-QK-OBS-202"]["applies_to"] == {"app": "qiankun_hm", "device_form": "bar"}

    confirmed_pinned = [
        it["id"] for it in items
        if it.get("status") == "confirmed" and "app_version" in (it.get("applies_to") or {})
    ]
    unconfirmed_pinned = [
        it["id"] for it in items
        if it.get("status") == "unconfirmed" and "app_version" in (it.get("applies_to") or {})
    ]
    assert confirmed_pinned == []
    assert len(unconfirmed_pinned) == 36

    # K-QK-OBS-202 is an observation rule: verify applicability matches qiankun_hm 2.0.4.100 bar,
    # while still rejecting foldable form.
    obs_ok = applicability(
        by_id["K-QK-OBS-202"],
        {"app": "qiankun_hm", "app_version": "2.0.4.100", "device_form": "bar"},
    )
    assert obs_ok["status"] == "applies"
    obs_fold = applicability(
        by_id["K-QK-OBS-202"],
        {"app": "qiankun_hm", "app_version": "2.0.4.100", "device_form": "foldable"},
    )
    assert obs_fold["status"] == "out_of_scope"

    # K-MOT-001 / K-MOT-002 match motor_hm 3.0.4.241 cleanly without version pinning.
    mot = kn.oracle_status(
        ["K-MOT-001", "K-MOT-002"],
        facts={"app": "motor_hm", "app_version": "3.0.4.241"},
    )
    assert mot["status"] == "confirmed"


def test_a1_motor_hm_smoke_cases_pass_on_304241_replay(ws, tmp_path):
    spec = _motor_304241_world(tmp_path, logged_in=True)

    run_s01 = runner.run_case(ws, "TC-HM-S01", device_spec=spec)
    assert run_s01["app"]["version"] == "3.0.4.241"
    assert run_s01["verdict"]["verdict"] == "passed", run_s01["verdict"]
    decisive_s01 = [a for a in run_s01["assertions"] if not a.get("advisory")]
    assert decisive_s01 and all(a["oracle"]["status"] == "confirmed" for a in decisive_s01)

    run_002 = runner.run_case(ws, "TC-MOTOR-HM-002", device_spec=spec)
    assert run_002["app"]["version"] == "3.0.4.241"
    assert run_002["verdict"]["verdict"] == "passed", run_002["verdict"]
    decisive_002 = [a for a in run_002["assertions"] if not a.get("advisory")]
    assert decisive_002 and all(a["oracle"]["status"] == "confirmed" for a in decisive_002)


def test_a1_knowledge_rsi_documents_version_omission_convention():
    doc = (SKILL / "references" / "knowledge-rsi.md").read_text(encoding="utf-8")
    assert "app_version" in doc
    assert "默认省略" in doc


# ---------------------------------------------------------------------------
# B1: Default propose=False, gitignored staging, adopt promotion, verdict protection
# ---------------------------------------------------------------------------


def test_b1_cli_run_and_suite_default_propose_false_and_opt_in_staging(ws, capsys, monkeypatch):
    _inject_drift_ambiguity(ws)
    monkeypatch.setattr(cli, "Workspace", lambda root, **kw: ws)
    drift_spec = world("motor_hm_drift.json")
    base_spec = world("motor_hm_base.json")
    committed_dir = ws.root / "experience" / "motor_hm"
    staging_dir = ws.runs_dir / ".experience-candidates" / "motor_hm"
    committed_before = _snapshot_tree(committed_dir)

    # 1. Default CLI `run` does NOT propose or write to staging or data/experience/.
    code, out = _run_cli(ws, capsys, "run", "TC-MOTOR-HM-001", "--device", drift_spec)
    assert code == 0, out
    assert out["verdict"] == "passed" and out["adapted"] is True
    assert out["experience_candidates"] == []
    assert not staging_dir.exists()
    assert _snapshot_tree(committed_dir) == committed_before

    # 2. Default CLI `suite` does NOT propose or write to staging or data/experience/.
    write_json(ws.root / "suites" / "b1_smoke.json", {"id": "b1_smoke", "cases": ["TC-MOTOR-HM-001"]})
    code, sout = _run_cli(ws, capsys, "suite", "b1_smoke", "--device", drift_spec)
    assert code == 0, sout
    assert sout["results"][0]["verdict"] == "passed"
    assert sout["results"][0]["experience_candidates"] == []
    assert not staging_dir.exists()
    assert _snapshot_tree(committed_dir) == committed_before

    # 3. Opt-in `run --propose` writes ONLY to gitignored runs/.experience-candidates/<app>/.
    code, pout = _run_cli(ws, capsys, "run", "TC-MOTOR-HM-001", "--device", drift_spec, "--propose")
    assert code == 0, pout
    assert len(pout["experience_candidates"]) == 1
    xid = pout["experience_candidates"][0]
    assert (staging_dir / "items.json").is_file()
    assert (staging_dir / "ledger.jsonl").is_file()
    assert _snapshot_tree(committed_dir) == committed_before

    # 4. Validate updates staging only; data/experience/ remains completely clean.
    xs = ExperienceStore(ws.root, "motor_hm", runs_dir=ws.runs_dir)
    vres = xs.validate(
        xid,
        ["TC-MOTOR-HM-001", "TC-MOTOR-HM-002"],
        [base_spec, drift_spec],
        lambda cid, dev, overlay: runner.run_case(ws, cid, device_spec=dev, overlay=overlay, propose=False),
    )
    assert vres["status"] == "validated", vres
    assert _snapshot_tree(committed_dir) == committed_before

    # 5. Explicit `adopt` promotes into data/experience/<app>/ and clears staging shadow copy.
    act = xs.adopt(xid)
    assert act["version"] == 1 and act["items"] == [xid]
    assert (committed_dir / "active.json").is_file()
    committed_items = read_json(committed_dir / "items.json")["items"]
    assert [it["id"] for it in committed_items] == [xid]
    assert committed_items[0]["status"] == "adopted"
    staged_items = read_json(staging_dir / "items.json")["items"]
    assert all(it["id"] != xid for it in staged_items)
    assert len(xs.items()) == 1  # No duplicate IDs across committed + staging.
    assert any(row["action"] == "adopted" for row in read_jsonl(committed_dir / "ledger.jsonl"))

    # 6. `suite --propose` opt-in also writes to staging without touching data/experience/.
    xs.rollback(0, "reset for suite --propose check")
    committed_after_rb = _snapshot_tree(committed_dir)
    code, spout = _run_cli(ws, capsys, "suite", "b1_smoke", "--device", drift_spec, "--propose")
    assert code == 0, spout
    assert len(spout["results"][0]["experience_candidates"]) == 1
    assert _snapshot_tree(committed_dir) == committed_after_rb

    # Verify runs/ is gitignored in vpd_skill/.gitignore.
    gitignore = (SKILL / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "runs/" in [line.strip() for line in gitignore]


def test_b1_experience_store_preserves_committed_items_and_rejects_symlinks(ws, tmp_path):
    xs = ExperienceStore(ws.root, "motor_hm", runs_dir=ws.runs_dir)
    legacy = {
        "id": "XP-legacy-committed",
        "kind": "wait_timeout",
        "change": {"key": "TC-MOTOR-HM-001:S2", "timeout_s": 9.0},
        "status": "candidate",
        "requires_review": False,
        "origin_case": "TC-MOTOR-HM-001",
        "evidence": [],
        "validations": [],
        "history": [],
    }
    write_json(xs.committed_items_path, {"items": [legacy]})
    committed_bytes = xs.committed_items_path.read_bytes()

    assert xs.get("XP-legacy-committed")["id"] == "XP-legacy-committed"

    # Runtime update via save_item goes to staging only; committed file untouched.
    updated = copy.deepcopy(legacy)
    updated["evidence"].append({"run_id": "run-1"})
    xs.save_item(updated)
    assert xs.committed_items_path.read_bytes() == committed_bytes
    assert len(xs.get("XP-legacy-committed")["evidence"]) == 1
    assert len(xs.items()) == 1

    # Symlink under runs/.experience-candidates/ is rejected fail-closed (items.json & .session.lock).
    outside = tmp_path / "outside.json"
    outside.write_text('{"items": []}', encoding="utf-8")
    xs.items_path.unlink()
    xs.items_path.symlink_to(outside)
    with pytest.raises(ValueError, match="符号链接"):
        xs.items()
    xs.items_path.unlink()

    lock_victim = tmp_path / "lock_victim.txt"
    lock_victim.write_text("do-not-touch", encoding="utf-8")
    xs._lock_dir.mkdir(parents=True, exist_ok=True)
    lock_file = xs._lock_dir / ".session.lock"
    if lock_file.exists() or lock_file.is_symlink():
        lock_file.unlink()
    lock_file.symlink_to(lock_victim)
    with pytest.raises(ValueError, match="符号链接"):
        xs.save_item(updated)
    assert lock_victim.read_text(encoding="utf-8") == "do-not-touch"
    lock_file.unlink()


@pytest.mark.parametrize("product", ["passed", "failed"])
def test_b1_propose_failure_preserves_completed_verdict(ws, monkeypatch, product):
    from vpdtest.report_model import build_run_model

    _inject_drift_ambiguity(ws)
    case = copy.deepcopy(ws.load_case("TC-MOTOR-HM-001"))
    if product == "failed":
        case["assertions"][0]["expected"] = False

    def boom(self, run):
        raise OSError("secret disk fault payload")

    monkeypatch.setattr(experience.ExperienceStore, "propose_from_run", boom)
    with pytest.raises(OSError) as caught:
        runner.run_case(ws, case=case, device_spec=world("motor_hm_drift.json"), propose=True)

    diag = caught.value.run_diagnostic
    assert diag["phase"] == "experience"
    run_dir = Path(diag["dir"])
    saved = read_json(run_dir / "run.json")
    assert saved["verdict"]["verdict"] == product
    assert saved["verdict"]["product_verdict"] == product
    assert saved["verdict"]["execution"]["status"] == "completed"
    assert saved["experience_error"]["stage"] == "experience"
    assert saved["experience_error"]["error_class"] == "OSError"
    assert "经验候选生成未完成" in saved["experience_error"]["reason"]
    assert "secret disk fault payload" not in json.dumps(saved, ensure_ascii=False)
    model = build_run_model(saved)
    exp_banners = [b for b in model.banners if b.code == "experience_error"]
    assert len(exp_banners) == 1 and exp_banners[0].details == {"error_class": "OSError"}
    report_md = (run_dir / "report.md").read_text(encoding="utf-8")
    report_html = (run_dir / "report.html").read_text(encoding="utf-8")
    assert "经验候选生成未完成" in report_md and "OSError" in report_md
    assert "经验候选生成未完成" in report_html and "OSError" in report_html
    assert "secret disk fault payload" not in report_md and "secret disk fault payload" not in report_html
    assert any(e.get("event") == "experience_error" for e in read_jsonl(run_dir / "events.jsonl"))


# ---------------------------------------------------------------------------
# E3-3: vpdtest unlock --status & --clear-guard
# ---------------------------------------------------------------------------


def test_e3_3_unlock_status_and_clear_guard_never_touch_device(ws, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "Workspace", lambda root, **kw: ws)
    monkeypatch.setattr(
        workspace.Workspace,
        "device",
        lambda self, *a, **kw: (_ for _ in ()).throw(AssertionError("unlock --status/--clear-guard must never open device")),
    )
    spec = "hdc:SYNTHETIC_DEV_001"
    guard = unlock_guard_path(ws.runs_dir, spec)

    # 1. No guard present -> status=clear, no RunStore created.
    code, out = _run_cli(ws, capsys, "unlock", "--status", "--device", spec)
    assert code == 0, out
    assert out == {
        "status": "clear",
        "device": spec,
        "guard_path": str(guard),
        "exists": False,
        "guard": None,
        "cleared": False,
    }
    assert not list(ws.runs_dir.glob("unlock-*"))

    # 2. Stuck in_progress guard file -> --status reports it cleanly, including via config default device.
    ws.config["device"] = spec
    guard_payload = {"ts": "2026-12-22T12:00:00+00:00", "device": spec, "status": "in_progress"}
    write_json(guard, guard_payload)
    code, out = _run_cli(ws, capsys, "unlock", "--status")
    assert code == 0, out
    assert out["status"] == "guarded"
    assert out["device"] == spec
    assert out["exists"] is True
    assert out["guard"] == guard_payload
    assert out["cleared"] is False

    # 3. Missing/typo backend scheme, explicit --device "", or non-string config must fail closed (exit 3).
    for bad_spec in ("SYNTHETIC_DEV_001", "hcd:SYNTHETIC_DEV_001", "", "   ", "hdc:", "replay:"):
        code, err = _run_cli(ws, capsys, "unlock", "--status", "--device", bad_spec)
        assert code == 3 and err["error"] == "ValueError", (bad_spec, code, err)
        code, err = _run_cli(ws, capsys, "unlock", "--clear-guard", "--device", bad_spec)
        assert code == 3 and err["error"] == "ValueError", (bad_spec, code, err)
    assert guard.exists()  # Explicit --device "" never falls back to config["device"] to clear guard.

    ws.config["device"] = 12345
    code, err = _run_cli(ws, capsys, "unlock", "--status")
    assert code == 3 and err["error"] == "ValueError"
    ws.config["device"] = spec

    # 4. Combining --status and --clear-guard is rejected with exit 3 and keeps guard untouched.
    code, err = _run_cli(ws, capsys, "unlock", "--status", "--clear-guard", "--device", spec)
    assert code == 3 and err["error"] == "ValueError"
    assert guard.exists()

    # 5. Combining --lock-secret with --status or --clear-guard is rejected with exit 3.
    for flag in ("--status", "--clear-guard"):
        code, err = _run_cli(ws, capsys, "unlock", flag, "--lock-secret", "LOCK_PIN", "--device", spec)
        assert code == 3 and err["error"] == "ValueError"
    assert guard.exists()

    # 6. --clear-guard removes the guard file without touching device.
    code, out = _run_cli(ws, capsys, "unlock", "--clear-guard", "--device", spec)
    assert code == 0, out
    assert out["status"] == "cleared"
    assert out["exists"] is False
    assert out["guard"] == guard_payload
    assert out["cleared"] is True
    assert not guard.exists()

    # 7. Clearing again when absent reports not_found cleanly.
    code, out = _run_cli(ws, capsys, "unlock", "--clear-guard", "--device", spec)
    assert code == 0, out
    assert out["status"] == "not_found" and out["exists"] is False and out["cleared"] is False

    # 8. Corrupt guard file is reported by --status and safely removable by --clear-guard.
    guard.parent.mkdir(parents=True, exist_ok=True)
    guard.write_text("{truncated-corrupt-guard", encoding="utf-8")
    inspected = inspect_unlock_guard(ws.runs_dir, spec)
    assert inspected["status"] == "corrupt" and inspected["exists"] is True and inspected["corrupt"] is True
    assert inspected["guard"] is None and "truncated" not in json.dumps(inspected)
    cleared = clear_unlock_guard(ws.runs_dir, spec)
    assert cleared["status"] == "cleared" and cleared["cleared"] is True and cleared["corrupt"] is True
    assert not guard.exists()

    # 9. Concurrent deletion TOCTOU maps cleanly to clear / not_found without corrupt=True.
    write_json(guard, guard_payload)
    orig_read_text = Path.read_text

    def vanishing_read_text(self, *args, **kwargs):
        if self == guard:
            self.unlink(missing_ok=True)
            raise FileNotFoundError(str(self))
        return orig_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", vanishing_read_text)
    r_inspect = inspect_unlock_guard(ws.runs_dir, spec)
    assert r_inspect["status"] == "clear" and r_inspect["exists"] is False and "corrupt" not in r_inspect
    write_json(guard, guard_payload)
    r_clear = clear_unlock_guard(ws.runs_dir, spec)
    assert r_clear["status"] == "not_found" and r_clear["cleared"] is False and "corrupt" not in r_clear
    monkeypatch.setattr(Path, "read_text", orig_read_text)

    # 10. Symlinked guard file is rejected fail-closed without reading or unlinking target.
    victim = tmp_path / "victim.json"
    victim.write_text('{"secret": "do-not-read-or-delete"}', encoding="utf-8")
    guard.symlink_to(victim)
    code, err = _run_cli(ws, capsys, "unlock", "--status", "--device", spec)
    assert code == 3 and err["error"] == "ValueError"
    code, err = _run_cli(ws, capsys, "unlock", "--clear-guard", "--device", spec)
    assert code == 3 and err["error"] == "ValueError"
    assert victim.is_file()
    guard.unlink()

    # 11. Shorthand replay:<world> resolves identically to Workspace.device().spec.
    resolved_replay = "replay:" + str(ws.resolve_world("motor_hm_locked.json"))
    replay_guard = unlock_guard_path(ws.runs_dir, resolved_replay)
    write_json(replay_guard, {"ts": "2026-12-22T12:00:00+00:00", "device": resolved_replay, "status": "pin_rejected"})
    code, out = _run_cli(ws, capsys, "unlock", "--status", "--device", "replay:motor_hm_locked.json")
    assert code == 0 and out["status"] == "guarded" and out["guard_path"] == str(replay_guard)
    code, out = _run_cli(ws, capsys, "unlock", "--clear-guard", "--device", "replay:motor_hm_locked.json")
    assert code == 0 and out["status"] == "cleared" and not replay_guard.exists()


# ---------------------------------------------------------------------------
# E3-4: Optional hmdriver2==1.4.3 documented, requirements.txt untouched
# ---------------------------------------------------------------------------


def test_e3_4_hmdriver2_documented_optional_and_not_in_requirements():
    reqs = (SKILL / "requirements.txt").read_text(encoding="utf-8")
    assert "hmdriver2" not in reqs

    readme = (SKILL / "README.md").read_text(encoding="utf-8")
    console_doc = (SKILL / "references" / "console-monitor.md").read_text(encoding="utf-8")
    install_ps1 = (SKILL / "install.ps1").read_text(encoding="utf-8")

    for text in (readme, console_doc, install_ps1):
        assert "hmdriver2==1.4.3" in text
        assert "snapshot_display" in text
        assert "1.5fps" in text
