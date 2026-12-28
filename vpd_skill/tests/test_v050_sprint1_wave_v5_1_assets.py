"""v0.5.0 Sprint 1 PR-3: Wave V5-1 L0 candidate assets (TC-QK-262~268), unconfirmed knowledge, and non-motion suite invariants."""
from __future__ import annotations

import json
import re
from pathlib import Path

from vpdtest import cases as C
from vpdtest.case_readiness import readiness
from vpdtest.knowledge import KnowledgeStore
from vpdtest.workspace import Workspace

PROD_DATA = Path(__file__).resolve().parents[1] / "data"
WAVE_CASES = [f"TC-QK-{n}" for n in range(262, 269)]
WAVE_KNOWLEDGE = [
    "K-QK-V5-UI25",
    "K-QK-V5-UI26",
    "K-QK-V5-UI27",
    "K-QK-V5-UI29",
    "K-QK-V5-RT14",
    "K-QK-V5-RT15",
    "K-QK-V5-RT24",
]
FORBIDDEN_LITERALS = ("S00133", "S01112", "S01395", "上海", "金桥")
COORD_RE = re.compile(r"[0-9]+,\s*[0-9]+")


def test_wave_v5_1_cases_lint_and_readiness_clean():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")
    kn = KnowledgeStore(ws.root).snapshot()
    for cid in WAVE_CASES:
        case = ws.load_case(cid)
        issues = C.lint(case, app, kn, ws.policy())
        errors = [it for it in issues if it.get("level") == "error"]
        assert errors == [], (cid, issues)
    rd = readiness(ws, WAVE_CASES)
    assert rd["summary"]["analysis_errors"] == 0
    assert rd["summary"]["inspection_errors"] == 0


def test_wave_v5_1_knowledge_items_stay_unconfirmed():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    kn = KnowledgeStore(ws.root).snapshot()
    for kid in WAVE_KNOWLEDGE:
        item = kn.get(kid)
        assert item is not None, kid
        assert item["kind"] == "requirement", kid
        assert item["status"] == "unconfirmed", kid
        assert item["applies_to"] == {"app": "qiankun_hm"}, kid


def test_wave_v5_1_cases_are_parameterized_and_free_of_hardcoded_values():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    for cid in WAVE_CASES:
        case = ws.load_case(cid)
        assert case["status"] == "draft", cid
        assert case["test_data"]["vin_tail"]["runtime"] is True, cid
        assert case["test_data_none"] is False, cid
        blob = json.dumps(
            {
                "goal": case["goal"],
                "preconditions": case["preconditions"],
                "steps": case["steps"],
                "assertions": case["assertions"],
            },
            ensure_ascii=False,
        )
        for token in FORBIDDEN_LITERALS:
            assert token not in blob, (cid, token)
        assert COORD_RE.search(blob) is None, (cid, COORD_RE.search(blob).group(0))


def test_wave_v5_1_suite_excludes_vehicle_motion_and_tc_qk_268_has_safety_block():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    suite = ws.load_suite("v05_wave1_l0_candidates")
    suite_ids = [c["id"] if isinstance(c, dict) else c for c in suite["cases"]]
    expected_ids = ["TC-QK-259", "TC-QK-262", "TC-QK-263", "TC-QK-264", "TC-QK-265", "TC-QK-266", "TC-QK-267"]
    assert suite_ids == expected_ids
    assert "TC-QK-268" not in suite_ids
    for cid in suite_ids:
        case = ws.load_case(cid)
        assert "vehicle_motion" not in (case.get("authorizations") or []), cid

    c268 = ws.load_case("TC-QK-268")
    assert "vehicle_motion" in (c268.get("authorizations") or [])
    safety = c268.get("safety") or {}
    for key in ("safe_stop", "max_motion_s", "stopped_states", "moving_states"):
        assert safety.get(key), key
