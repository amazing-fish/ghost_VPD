"""P0 asset role accounting, goal-driven suites, and readiness breakdown tests."""
import json
from pathlib import Path

from verdict_fixtures import NAV_CASE

from vpdtest import cases as C
from vpdtest.case_readiness import readiness
from vpdtest.cli import build_parser
from vpdtest.commands import cmd_case
from vpdtest.knowledge import KnowledgeStore
from vpdtest.util import write_json
from vpdtest.workspace import Workspace

PROD_DATA = Path(__file__).resolve().parents[1] / "data"


def test_production_case_roles_cover_all_cases_and_preserve_honest_counts():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    roles_cfg = json.loads((PROD_DATA / "case_roles.json").read_text(encoding="utf-8"))
    disk_ids = sorted(p.stem for p in (PROD_DATA / "cases").glob("*.json"))
    declared_ids = sorted(roles_cfg["cases"].keys())
    assert declared_ids == disk_ids

    out = readiness(ws)
    summary = out["summary"]
    assert summary["requested"] == 62
    assert summary["analysis_errors"] == 0
    assert summary["inspection_errors"] == 0
    assert summary["review"]["approved"] == 11
    # 2 条框架冒烟回归 + 20 条业务回归（9 条 K89 地图 + 11 条 VPD 核心：TC-QK-230-SPOT-NAME、TC-QK-230 v6 与 Wave 1 TC-QK-250~258）
    assert summary["maturity"]["regression"] == 22

    by_role = summary["by_role"]
    assert by_role["framework_smoke"]["total"] == 10
    assert by_role["framework_smoke"]["business_coverage"] is False
    assert by_role["framework_smoke"]["approved_regression"] == 2

    assert by_role["capability_precondition"]["total"] == 10
    assert by_role["capability_precondition"]["business_coverage"] is False
    assert by_role["capability_precondition"]["approved_regression"] == 0

    assert by_role["business_vpd_core"]["total"] == 32
    assert by_role["business_vpd_core"]["business_coverage"] is True
    assert by_role["business_vpd_core"]["approved_regression"] == 11

    assert by_role["business_k89_map"]["total"] == 10
    assert by_role["business_k89_map"]["business_coverage"] is True
    assert by_role["business_k89_map"]["approved_regression"] == 9

    assert summary["business_regression"] == {
        "total_business_cases": 42,
        "approved_regression": 20,
    }
    ob = summary["onebox_baseline_coverage"]
    assert ob["available"] is True
    assert ob["baseline_id"] == "onebox-10month-20261027"
    assert ob["total_rows"] == 150
    assert ob["total_l0_rows"] == 59
    assert ob["covered_rows"] == 19
    assert ob["covered_l0_rows"] == 11
    assert "OCT-UI-37" in ob["draft_only_ref_ids"]
    assert "OCT-CC-01" in ob["draft_only_ref_ids"]
    for oct_id in ("OCT-UI-25", "OCT-UI-26", "OCT-UI-27", "OCT-UI-29", "OCT-RT-14", "OCT-RT-15", "OCT-RT-24"):
        assert oct_id in ob["draft_only_ref_ids"]


def test_readiness_cli_role_filter_and_suites_match_existing_cases():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    res = cmd_case(ws, build_parser().parse_args(["case", "readiness", "--role", "business_vpd_core"]))
    assert res["scope"]["selection"] == "role_filter"
    assert res["scope"]["role"] == "business_vpd_core"
    assert res["summary"]["requested"] == 32
    assert all(r["asset_role"] == "business_vpd_core" for r in res["results"])
    assert any(r["case"] == "TC-QK-230-SPOT-NAME" and r.get("baseline_refs") == ["OCT-RT-02"] for r in res["results"])

    disk_ids = {p.stem for p in (PROD_DATA / "cases").glob("*.json")}
    for suite_file in sorted((PROD_DATA / "suites").glob("*.json")):
        suite = ws.load_suite(suite_file.stem)
        suite_ids = [c["id"] if isinstance(c, dict) else c for c in suite["cases"]]
        assert suite_ids, f"empty suite: {suite_file.name}"
        assert set(suite_ids) <= disk_ids, f"unknown case in suite {suite_file.name}: {set(suite_ids) - disk_ids}"


def test_synthetic_business_regression_counts_only_valid_business_role(verdict_ws):
    ws = verdict_ws
    base_out = readiness(ws)
    assert all(r["asset_role"] == "unclassified" for r in base_out["results"] if r["source"] == "present")
    assert base_out["summary"]["business_regression"] == {"total_business_cases": 0, "approved_regression": 0}

    case = ws.load_case(NAV_CASE)
    case["status"] = "regression"
    case["origin"] = {"type": "session"}
    write_json(ws.case_path(NAV_CASE), case)
    write_json(ws.root / "case_roles.json", {
        "schema": 1,
        "roles": {
            "business_vpd_core": {"track": "business", "business_coverage": True}
        },
        "cases": {
            NAV_CASE: {"role": "business_vpd_core"}
        },
    })
    kn = KnowledgeStore(ws.root)
    C.approve(ws, NAV_CASE, kn, "pytest", "synthetic business approval")
    updated = readiness(ws)
    nav_row = next(r for r in updated["results"] if r["case"] == NAV_CASE)
    assert nav_row["asset_role"] == "business_vpd_core"
    assert updated["summary"]["business_regression"] == {
        "total_business_cases": 1,
        "approved_regression": 1,
    }


def test_inspection_error_without_review_is_not_counted_as_approved_regression(verdict_ws, monkeypatch):
    ws = verdict_ws
    case = ws.load_case(NAV_CASE)
    case["status"] = "regression"
    write_json(ws.case_path(NAV_CASE), case)
    write_json(ws.root / "case_roles.json", {
        "schema": 1,
        "roles": {"business_vpd_core": {"track": "business", "business_coverage": True}},
        "cases": {NAV_CASE: {"role": "business_vpd_core"}},
    })
    orig_review_status = C.review_status

    def fail_nav(workspace, asset, *args, **kwargs):
        if asset["id"] == NAV_CASE:
            raise RuntimeError("synthetic failure before review populated")
        return orig_review_status(workspace, asset, *args, **kwargs)

    monkeypatch.setattr(C, "review_status", fail_nav)
    out = readiness(ws)
    nav_row = next(r for r in out["results"] if r["case"] == NAV_CASE)
    assert "review" not in nav_row
    assert out["summary"]["inspection_errors"] == 1
    assert out["summary"]["by_role"]["business_vpd_core"]["approved_regression"] == 0
    assert out["summary"]["business_regression"]["approved_regression"] == 0
