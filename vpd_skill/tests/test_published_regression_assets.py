"""Published motor_hm regression approvals remain valid and preserve real-device replays across refactors."""
import json
from pathlib import Path
import pytest
from vpdtest import cases as C


@pytest.mark.parametrize("cid", ["TC-HM-S01", "TC-MOTOR-HM-002"])
def test_revalidated_assets_are_portable_and_retain_real_device_replays(ws, cid):
    case = ws.load_case(cid)
    assert not list(ws.runs_dir.glob("run-*"))
    assert case["status"] == "regression"
    info = C.review_status(ws, case)
    assert info["valid"] and info["state"] == "approved", info
    basis = C.replay_basis(case)
    assert basis["ok"] and basis["count"] >= 3, basis
    assert C.preflight_batch(ws, [cid])[0]["valid"]
    meta = json.dumps({k: case[k] for k in C.REVIEW_METADATA if k in case})
    assert "192.168." not in meta and "D:" not in meta
