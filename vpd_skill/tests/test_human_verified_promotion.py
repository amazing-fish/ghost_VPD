"""Tests for lightweight human-verified direct promotion and top case-spec review cards."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from vpdtest import cases as C, report, report_html, runner
from vpdtest.case_readiness import readiness
from vpdtest.cli import build_parser
from vpdtest.commands import cmd_case
from vpdtest.knowledge import KnowledgeStore
from vpdtest.util import read_json, write_json
from vpdtest.workspace import Workspace

PROD_DATA = Path(__file__).resolve().parents[1] / "data"


def _copy_prod_ws(tmp_path: Path) -> tuple[Workspace, KnowledgeStore]:
    dst = tmp_path / "data"
    shutil.copytree(PROD_DATA, dst)
    ws = Workspace(str(dst), load_local_config=False)
    ws.runs_dir = tmp_path / "runs"
    ws.runs_dir.mkdir(parents=True, exist_ok=True)
    return ws, KnowledgeStore(ws.root)


def _reset_candidate(ws: Workspace, case_id: str = "TC-QK-250") -> None:
    case = ws.load_case(case_id)
    case["status"] = "candidate"
    case.pop("product_status", None)
    write_json(ws.case_path(case_id), case)


def test_prod_tc_qk_250_promoted_via_human_verified_signoff():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    case = ws.load_case("TC-QK-250")
    assert case["status"] == "regression"
    assert not case.get("replays")
    assert case["product_status"]["status"] == "conforming"
    assert case["product_status"]["verification_mode"] == "human_verified"
    assert case["product_status"]["reviewer"] == "amazing-fish"
    rd = readiness(ws, ["TC-QK-250"])
    assert rd["summary"]["analysis_errors"] == 0
    assert rd["summary"]["inspection_errors"] == 0


def test_human_verified_direct_promotion_from_candidate_and_replay_verified(tmp_path):
    ws, kn = _copy_prod_ws(tmp_path)
    _reset_candidate(ws)
    case_before = ws.load_case("TC-QK-250")
    assert case_before["status"] == "candidate"
    assert not case_before.get("replays")

    # dry_run must not mutate disk
    preview = C.promote(
        ws, "TC-QK-250", "regression", kn,
        reviewer="amazing-fish", human_verified=True, basis="run-20261224-dryrun 人工看图确认",
        dry_run=True,
    )
    assert preview["from"] == "candidate"
    assert preview["to"] == "regression"
    assert preview["verification_mode"] == "human_verified"
    assert ws.load_case("TC-QK-250")["status"] == "candidate"

    # Real direct promotion from candidate -> regression
    promoted = C.promote(
        ws, "TC-QK-250", "regression", kn,
        reviewer="amazing-fish", human_verified=True, basis="run-20261224-live01 人工核对前提/步骤/预期与真机截图通过",
    )
    assert promoted["status"] == "regression"
    assert not promoted.get("replays")
    assert promoted["product_status"]["status"] == "conforming"
    assert promoted["product_status"]["verification_mode"] == "human_verified"
    assert promoted["product_status"]["reviewer"] == "amazing-fish"
    assert promoted["history"][-1]["verification_mode"] == "human_verified"
    assert promoted["history"][-1]["from"] == "candidate"
    assert promoted["history"][-1]["to"] == "regression"

    rd = readiness(ws, ["TC-QK-250"])
    assert rd["summary"]["analysis_errors"] == 0
    assert rd["summary"]["inspection_errors"] == 0

    # Also allow replay_verified -> regression with human_verified=True
    c = ws.load_case("TC-QK-250")
    c["status"] = "replay_verified"
    write_json(ws.case_path("TC-QK-250"), c)
    promoted2 = C.promote(
        ws, "TC-QK-250", "regression", kn,
        reviewer="amazing-fish", human_verified=True, basis="run-20261224-live02 复核",
    )
    assert promoted2["status"] == "regression"
    assert promoted2["history"][-1]["from"] == "replay_verified"


def test_human_verified_promotion_cli_and_known_issue(tmp_path):
    ws, _ = _copy_prod_ws(tmp_path)
    _reset_candidate(ws)
    args = build_parser().parse_args([
        "case", "promote", "TC-QK-250", "--to", "regression",
        "--human-verified", "--reviewer", "amazing-fish",
        "--basis", "run-20261224-cli01 人工看图确认",
        "--known-issue", "ISSUE-413",
    ])
    out = cmd_case(ws, args)
    assert out["status"] == "regression"
    assert out["product_status"]["status"] == "known_failure"
    assert out["product_status"]["issue"] == "ISSUE-413"
    assert out["product_status"]["verification_mode"] == "human_verified"
    assert out["history"]["verification_mode"] == "human_verified"


def test_human_verified_promotion_fail_closed_guards(tmp_path):
    ws, kn = _copy_prod_ws(tmp_path)
    _reset_candidate(ws)

    # Wrong target status
    with pytest.raises(PermissionError, match="仅支持 --to regression"):
        C.promote(ws, "TC-QK-250", "replay_verified", kn, reviewer="u", human_verified=True, basis="b")

    # Missing reviewer / basis
    with pytest.raises(PermissionError, match="评审人"):
        C.promote(ws, "TC-QK-250", "regression", kn, reviewer="   ", human_verified=True, basis="ok")
    with pytest.raises(PermissionError, match="评审人"):
        C.promote(ws, "TC-QK-250", "regression", kn, reviewer="u", human_verified=True, basis="   ")

    # Disallowed source statuses (exploration_record fails closed even earlier at require_review)
    for bad_status, pattern in (
        ("draft", "不能从"),
        ("exploration_record", "尚无有效资产审核"),
        ("regression", "不能从"),
    ):
        c = ws.load_case("TC-QK-250")
        c["status"] = bad_status
        write_json(ws.case_path("TC-QK-250"), c)
        with pytest.raises(PermissionError, match=pattern):
            C.promote(ws, "TC-QK-250", "regression", kn, reviewer="u", human_verified=True, basis="b")

    # Restore candidate for oracle & lint checks
    c = ws.load_case("TC-QK-250")
    c["status"] = "candidate"
    write_json(ws.case_path("TC-QK-250"), c)

    # Unconfirmed oracle
    kn_path = ws.root / "knowledge" / "items.json"
    kn_orig = read_json(kn_path)
    kn_doc = read_json(kn_path)
    for item in kn_doc["items"]:
        if item.get("id") == "K-QK-TC-004":
            item["status"] = "unconfirmed"
    write_json(kn_path, kn_doc)
    with pytest.raises(PermissionError, match="尚未确认"):
        C.promote(ws, "TC-QK-250", "regression", kn, reviewer="u", human_verified=True, basis="b")

    # Conflicted oracle in same app (restore kn_orig so K-QK-TC-004 is confirmed)
    kn_doc = read_json(kn_path)
    kn_doc["items"] = [dict(it) for it in kn_orig["items"]]
    kn_doc["items"].append({
        "id": "K-QK-CONFLICT-TEST",
        "kind": "requirement",
        "subject": "qiankun_hm.vpd.map_entry_elements",
        "statement": "冲突期望",
        "expected": {"required_texts": ["不存在文本"]},
        "applies_to": {"app": "qiankun_hm"},
        "source": {"type": "reviewer", "ref": "test"},
        "status": "confirmed",
        "history": [],
    })
    write_json(kn_path, kn_doc)
    with pytest.raises(PermissionError, match="尚无有效资产审核|冲突"):
        C.promote(ws, "TC-QK-250", "regression", kn, reviewer="u", human_verified=True, basis="b")
    with pytest.raises(PermissionError, match="冲突"):
        C._verify_human_verified_oracles(ws.load_case("TC-QK-250"), kn)

    # Wrong-app oracle (restore kn_orig cleanly first)
    kn_doc = read_json(kn_path)
    kn_doc["items"] = [dict(it) for it in kn_orig["items"]]
    for item in kn_doc["items"]:
        if item.get("id") == "K-QK-TC-004":
            item["applies_to"] = {"app": "motor_hm"}
    write_json(kn_path, kn_doc)
    with pytest.raises(PermissionError, match="不适用于"):
        C.promote(ws, "TC-QK-250", "regression", kn, reviewer="u", human_verified=True, basis="b")

    # Restore knowledge, break lint (missing precondition)
    write_json(kn_path, kn_orig)
    c = ws.load_case("TC-QK-250")
    c["preconditions"] = []
    write_json(ws.case_path("TC-QK-250"), c)
    with pytest.raises(PermissionError, match="不完整"):
        C.promote(ws, "TC-QK-250", "regression", kn, reviewer="u", human_verified=True, basis="b")


def test_runner_populates_case_spec_and_renders_review_card_in_md_and_html(tmp_path):
    from test_wave1_b1_assets import _make_wave1_world

    ws, _ = _copy_prod_ws(tmp_path)
    world = _make_wave1_world(tmp_path)
    run = runner.run_case(
        ws, "TC-QK-250", device_spec=f"replay:{world}",
        authorize=["vehicle_selection"],
        runtime_values={"vin_tail": "002685"},
        propose=False,
    )
    spec = run["case"]["spec"]
    assert spec["goal"]
    assert spec["preconditions"]
    assert any(s["id"] == "S1" for s in spec["steps"])
    assert any(a["id"] == "A5" for a in spec["expected"])

    rdir = Path(run["dir"])
    md = (rdir / "report.md").read_text(encoding="utf-8")
    html_out = (rdir / "report.html").read_text(encoding="utf-8")
    for text in (
        "用例审阅卡（前提 / 步骤 / 预期）",
        spec["goal"],
        spec["preconditions"][0],
        spec["steps"][0]["desc"],
        spec["expected"][0]["desc"],
    ):
        assert text in md, f"missing in MD: {text}"
        assert text in html_out, f"missing in HTML: {text}"
    assert html_out.index('data-section="case_spec"') < html_out.index('data-section="verdict_evidence"')
