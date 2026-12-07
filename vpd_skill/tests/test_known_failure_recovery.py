"""Controlled recovery from regression+known_failure to conforming (DEC-248) and #345 version_diff diagnostics."""
import copy
import json
from pathlib import Path

import pytest

from verdict_fixtures import NAV_CASE, NAV_RULE, SETTINGS_RULE, make_verdict_workspace
from vpdtest import cases, cli
from vpdtest.case_readiness import readiness
from vpdtest.cases import assertion_spec_hash, content_hash, known_failure_recovery_basis, recover_known_failure, replay_basis
from vpdtest.knowledge import KnowledgeStore
from vpdtest.util import write_json

SKILL_ROOT = Path(__file__).resolve().parents[1]


def _make_replay_row(case: dict, run_id: str, *, verdict: str, ts_min: int,
                     validation_level: str = "real_device", hash_override: str | None = None,
                     spec_hash_override: str | None = None, facts: dict | None = None) -> dict:
    h = hash_override or content_hash(case)
    f = facts if facts is not None else {"app": case["app"], "app_version": "3.0.3.200"}
    assert_result = "pass" if verdict == "passed" else "fail"
    assertions = []
    cov_assertions = []
    for a in case["assertions"]:
        if a.get("advisory"):
            continue
        sh = spec_hash_override or assertion_spec_hash(a)
        assertions.append({
            "id": a["id"],
            "result": assert_result,
            "verified": True,
            "applicable": True,
            "oracle": {"status": "confirmed"},
            "facts": f,
            "spec_hash": sh,
        })
        cov_assertions.append({
            "id": a["id"],
            "result": assert_result,
            "verified": True,
            "applicable": True,
            "spec_hash": sh,
        })
    started = f"2026-12-07T10:{ts_min:02d}:00+08:00"
    finished = f"2026-12-07T10:{ts_min:02d}:20+08:00"
    row = {
        "run_id": run_id,
        "hash": h,
        "verdict": verdict,
        "validation_level": validation_level,
        "started": started,
        "finished": finished,
        "ts": finished,
        "oracle_facts": f,
        "assertions": assertions,
        "coverage": {"assertions": cov_assertions},
        "product_failed": verdict == "failed",
        "product_verdict": verdict,
    }
    if verdict == "failed":
        row["failure_signature"] = ["A1:assert_failed"]
    return row


def _seed_known_failure_regression(tmp_path: Path, *, level: str = "real_device"):
    ws = make_verdict_workspace(tmp_path, SKILL_ROOT)
    kn = KnowledgeStore(ws.root)
    kn.confirm(NAV_RULE, reviewer="pytest-human", basis="confirm nav")
    kn.confirm(SETTINGS_RULE, reviewer="pytest-human", basis="confirm settings")
    cases.approve(ws, NAV_CASE, kn, reviewer="pytest-human", basis="approve synthetic nav")
    cases.promote(ws, NAV_CASE, "candidate", kn)
    case = ws.load_case(NAV_CASE)
    case["replays"] = [
        _make_replay_row(case, "run-20261207-100100-fail1", verdict="failed", ts_min=1, validation_level=level),
        _make_replay_row(case, "run-20261207-100200-fail2", verdict="failed", ts_min=2, validation_level=level),
    ]
    write_json(ws.case_path(NAV_CASE), case)
    cases.promote(ws, NAV_CASE, "replay_verified", kn, known_issue="ISSUE-999")
    cases.promote(ws, NAV_CASE, "regression", kn, reviewer="alice", allow_offline=(level != "real_device"))
    return ws, kn


def test_known_failure_recovery_end_to_end_and_readiness_lifecycle(tmp_path, monkeypatch, capsys):
    ws, kn = _seed_known_failure_regression(tmp_path)

    inv1 = readiness(ws, [NAV_CASE])["results"][0]
    assert inv1["recorded_product_status"]["status"] == "known_failure"
    assert inv1["known_failure_recovery"]["status"] == "blocked"
    assert "0 次干净通过重放" in inv1["known_failure_recovery"]["reason"]

    case = ws.load_case(NAV_CASE)
    case["replays"].append(_make_replay_row(case, "run-20261207-100500-pass1", verdict="passed", ts_min=5))
    write_json(ws.case_path(NAV_CASE), case)
    inv2 = readiness(ws, [NAV_CASE])["results"][0]
    assert inv2["known_failure_recovery"]["status"] == "blocked"
    assert "仅 1 次干净通过重放" in inv2["known_failure_recovery"]["reason"]

    case["replays"].append(_make_replay_row(case, "run-20261207-100600-pass2", verdict="passed", ts_min=6))
    write_json(ws.case_path(NAV_CASE), case)
    inv3 = readiness(ws, [NAV_CASE])["results"][0]
    assert inv3["known_failure_recovery"] == {
        "status": "eligible",
        "replays": ["run-20261207-100500-pass1", "run-20261207-100600-pass2"],
        "hash": content_hash(case),
    }

    before_bytes = ws.case_path(NAV_CASE).read_text(encoding="utf-8")
    preview = recover_known_failure(ws, NAV_CASE, kn, reviewer="bob", basis="fix verified", dry_run=True)
    assert preview["to_product_status"] == "conforming"
    assert ws.case_path(NAV_CASE).read_text(encoding="utf-8") == before_bytes

    monkeypatch.setattr(cli, "Workspace", lambda *args, **kwargs: ws)
    capsys.readouterr()
    code = cli.main([
        "--workspace", str(ws.root), "case", "recover-known-failure", NAV_CASE,
        "--reviewer", "bob", "--basis", "DEC-248 fix verified on 2.0.4.100",
    ])
    out = json.loads(capsys.readouterr().out)
    assert code == 0
    assert out["status"] == "regression"
    assert out["product_status"]["status"] == "conforming"
    assert out["product_status"]["recovered_from"]["issue"] == "ISSUE-999"
    assert out["product_status"]["recovered_from"]["replays"] == [
        "run-20261207-100500-pass1",
        "run-20261207-100600-pass2",
    ]
    assert out["history"]["event"] == "known_failure_recovered"

    saved = ws.load_case(NAV_CASE)
    assert [r["run_id"] for r in saved["replays"]] == [
        "run-20261207-100100-fail1",
        "run-20261207-100200-fail2",
        "run-20261207-100500-pass1",
        "run-20261207-100600-pass2",
    ]
    inv4 = readiness(ws, [NAV_CASE])["results"][0]
    assert inv4["recorded_product_status"] == {"status": "conforming", "since_hash": content_hash(saved)}
    assert "known_failure_recovery" not in inv4


def test_known_failure_recovery_fail_closed_gates(tmp_path):
    ws, kn = _seed_known_failure_regression(tmp_path)
    case = ws.load_case(NAV_CASE)

    # Overlap timestamp between fail2 finished (10:02:20) and pass1 started (10:02:00) must fail
    overlap_pass = _make_replay_row(case, "run-20261207-100200-overlap", verdict="passed", ts_min=2)
    pass2 = _make_replay_row(case, "run-20261207-100600-pass2", verdict="passed", ts_min=6)
    case["replays"].extend([overlap_pass, pass2])
    write_json(ws.case_path(NAV_CASE), case)
    with pytest.raises(PermissionError, match="仅 1 次干净通过重放"):
        recover_known_failure(ws, NAV_CASE, kn, reviewer="bob", basis="overlap must fail")

    # Replace overlap with clean pass1, then add a subsequent failure -> must reject
    case["replays"][-2] = _make_replay_row(case, "run-20261207-100500-pass1", verdict="passed", ts_min=5)
    case["replays"].append(_make_replay_row(case, "run-20261207-100800-fail3", verdict="failed", ts_min=8))
    write_json(ws.case_path(NAV_CASE), case)
    assert not known_failure_recovery_basis(case)["ok"]

    # Remove tailing fail3; validate blank reviewer/basis & wrong oracle/case state gates
    case["replays"].pop()
    write_json(ws.case_path(NAV_CASE), case)

    with pytest.raises(PermissionError, match="非空评审人"):
        recover_known_failure(ws, NAV_CASE, kn, reviewer="  ", basis="ok")
    with pytest.raises(PermissionError, match="非空评审人"):
        recover_known_failure(ws, NAV_CASE, kn, reviewer="bob", basis="")

    # Offline replays cannot recover without allow_offline
    ws_off, kn_off = _seed_known_failure_regression(tmp_path / "off", level="offline_replay")
    c_off = ws_off.load_case(NAV_CASE)
    c_off["replays"].extend([
        _make_replay_row(c_off, "run-20261207-100500-p1", verdict="passed", ts_min=5, validation_level="offline_replay"),
        _make_replay_row(c_off, "run-20261207-100600-p2", verdict="passed", ts_min=6, validation_level="offline_replay"),
    ])
    write_json(ws_off.case_path(NAV_CASE), c_off)
    inv_off_blocked = readiness(ws_off, [NAV_CASE])["results"][0]
    assert inv_off_blocked["known_failure_recovery"]["status"] == "blocked"
    assert "没有真机重放" in inv_off_blocked["known_failure_recovery"]["reason"]
    inv_off_allowed = readiness(ws_off, [NAV_CASE], allow_offline=True)["results"][0]
    assert inv_off_allowed["known_failure_recovery"]["status"] == "eligible"
    with pytest.raises(PermissionError, match="没有真机重放"):
        recover_known_failure(ws_off, NAV_CASE, kn_off, reviewer="bob", basis="offline check")
    rec_off = recover_known_failure(ws_off, NAV_CASE, kn_off, reviewer="bob", basis="offline ok", allow_offline=True)
    assert rec_off["product_status"]["status"] == "conforming"

    # Reject already-conforming recovery attempt
    with pytest.raises(PermissionError, match="known_failure"):
        recover_known_failure(ws_off, NAV_CASE, kn_off, reviewer="bob", basis="twice", allow_offline=True)

    # Unconfirmed oracle blocks recovery in both readiness and recover_known_failure
    ws_unconf, kn_unconf = _seed_known_failure_regression(tmp_path / "unconf")
    c_u = ws_unconf.load_case(NAV_CASE)
    bad_facts = {"app": "motor_hm", "app_version": "9.9.9"}
    c_u["replays"].extend([
        _make_replay_row(c_u, "run-20261207-100500-p1", verdict="passed", ts_min=5, facts=bad_facts),
        _make_replay_row(c_u, "run-20261207-100600-p2", verdict="passed", ts_min=6, facts=bad_facts),
    ])
    write_json(ws_unconf.case_path(NAV_CASE), c_u)
    inv_unconf = readiness(ws_unconf, [NAV_CASE])["results"][0]
    assert inv_unconf["known_failure_recovery"]["status"] == "blocked"
    assert "判据未全部确认" in inv_unconf["known_failure_recovery"]["reason"]
    with pytest.raises(PermissionError, match="判据未全部确认"):
        recover_known_failure(ws_unconf, NAV_CASE, kn_unconf, reviewer="bob", basis="scope mismatch")


def test_issue345_replay_basis_version_diff_when_case_content_changes(tmp_path):
    ws = make_verdict_workspace(tmp_path, SKILL_ROOT)
    kn = KnowledgeStore(ws.root)
    kn.confirm(NAV_RULE, reviewer="pytest-human", basis="confirm nav")
    kn.confirm(SETTINGS_RULE, reviewer="pytest-human", basis="confirm settings")
    cases.approve(ws, NAV_CASE, kn, reviewer="pytest-human", basis="approve nav")
    cases.promote(ws, NAV_CASE, "candidate", kn)

    old_case = ws.load_case(NAV_CASE)
    old_hash = content_hash(old_case)
    r1 = _make_replay_row(old_case, "run-20261207-100100-old1", verdict="passed", ts_min=1, hash_override=old_hash)
    r2 = _make_replay_row(old_case, "run-20261207-100200-old2", verdict="passed", ts_min=2, hash_override=old_hash)

    # Modify an assertion so both content_hash and spec_hash change (#345 scenario)
    edited = copy.deepcopy(old_case)
    edited["assertions"][0]["expected"] = False
    new_hash = content_hash(edited)
    assert new_hash != old_hash

    edited["replays"] = [copy.deepcopy(r1)]
    b1 = replay_basis(edited)
    assert not b1["ok"]
    assert b1["version_diff"] == {
        "current_hash": new_hash,
        "replays_found": 1,
        "replays_bound_to": [old_hash],
        "action": "用例内容已变更，需在新版本下重新执行至少 2 次 --record-replay",
    }
    assert old_hash in b1["why"] and "绑定旧内容版本" in b1["why"]

    edited["replays"] = [copy.deepcopy(r1), copy.deepcopy(r2)]
    b2 = replay_basis(edited)
    assert not b2["ok"]
    assert b2["version_diff"] == {
        "current_hash": new_hash,
        "replays_found": 2,
        "replays_bound_to": [old_hash],
        "action": "用例内容已变更，需在新版本下重新执行至少 2 次 --record-replay",
    }
    assert old_hash in b2["why"]

    # Mixed history (1 stale-hash + 1 current-hash replay): replays_found must count only stale rows
    cur1 = _make_replay_row(edited, "run-20261207-100300-cur1", verdict="passed", ts_min=3, hash_override=new_hash)
    edited["replays"] = [copy.deepcopy(r1), cur1]
    b_mix = replay_basis(edited)
    assert not b_mix["ok"]
    assert b_mix["coverage"]["A1"]["count"] == 1
    assert b_mix["version_diff"] == {
        "current_hash": new_hash,
        "replays_found": 1,
        "replays_bound_to": [old_hash],
        "action": "用例内容已变更，需在新版本下重新执行至少 2 次 --record-replay",
    }
    assert "另有 1 条历史重放绑定旧内容版本" in b_mix["why"]

    edited["replays"] = [copy.deepcopy(r1), copy.deepcopy(r2)]
    write_json(ws.case_path(NAV_CASE), edited)
    with pytest.raises(PermissionError, match=old_hash):
        cases.promote(ws, NAV_CASE, "replay_verified", kn)
    inv = readiness(ws, [NAV_CASE])["results"][0]
    assert inv["replay"]["version_diff"] == b2["version_diff"]
