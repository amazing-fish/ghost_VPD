"""Focused tests for PR-C2: E1 (suite --data), E1b (v04_qiankun_regression), E2 (unsupported park block), E3-2 (D4 + event_id in suite reports)."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
from conftest import SKILL, WORLDS, confirm, world

from vpdtest import cases as case_mod, cli, commands, human_handoff, observe, report, report_html, report_model, runner, runtime_data, workspace
from vpdtest.devices.replay import load_world
from vpdtest.experience import ExperienceStore
from vpdtest.execute import Executor
from vpdtest.observe import RunStore
from vpdtest.tree import UiTree
from vpdtest.util import read_json, write_json
from vpdtest.vpd_nav import enter_vpd_app
from vpdtest.workspace import RunContext, Workspace

PROD_DATA = SKILL / "data"
HEX64_RE = re.compile(r"\b[0-9a-f]{64}\b")


def _run_cli(ws: Workspace, capsys, monkeypatch, *argv: str) -> tuple[int, dict]:
    monkeypatch.setattr(cli, "Workspace", lambda *a, **kw: ws)
    code = cli.main(["--workspace", str(ws.root), *argv])
    raw = capsys.readouterr().out.strip()
    assert raw, f"expected JSON stdout for argv={argv!r}"
    return code, json.loads(raw)


def _node(typ: str, text: str = "", *, bounds: str = "[0,0][1000,100]", nid: str = "", clickable: bool = False,
          children: list | None = None, description: str = "") -> dict:
    return {
        "attributes": {
            "type": typ,
            "text": text,
            "description": description,
            "id": nid,
            "bounds": bounds,
            "clickable": "true" if clickable else "false",
            "visible": "true",
        },
        "children": children or [],
    }


def _unsupported_park_root(*, extra_texts: list[str] | None = None, extra_desc: str = "") -> dict:
    """Reproduces #390 c6 (TC-QK-241 R1 obs-0021) unsupported-park UI without hardcoded park/city names."""
    texts = [
        "停车区域",
        "L1",
        "全览",
        "本停车场暂不支持泊车代驾辅助",
        "合成示例停车点",
        "搜索车位号设为起点",
        "遥控泊车辅助",
        "遥控直行辅助",
        *(extra_texts or []),
    ]
    children = [
        _node("Text", txt, bounds=f"[40,{100 + idx * 80}][960,{160 + idx * 80}]")
        for idx, txt in enumerate(texts)
    ]
    if extra_desc:
        children.append(_node("Image", "", bounds="[40,900][200,980]", description=extra_desc))
    return _node("Column", "", bounds="[0,0][1320,2848]", nid="VPD_HOME_VIEW", children=children)


def _unsupported_park_world(tmp_path: Path, *, start_screen: str = "qk_car_tab", extra_texts: list[str] | None = None,
                            skip_loading: bool = True) -> str:
    base = load_world(WORLDS / "qiankun_hm_ready.json")
    base.pop("extends", None)
    base["initial"]["screen"] = start_screen
    base["launch_screen"] = start_screen
    if skip_loading:
        def _retarget(node):
            if isinstance(node, dict):
                if node.get("go") == "qk_vpd_loading":
                    node["go"] = "qk_vpd_home"
                for v in node.values():
                    _retarget(v)
            elif isinstance(node, list):
                for item in node:
                    _retarget(item)
        _retarget(base["screens"]["qk_car_tab"])
    # Replace qk_vpd_home with unsupported-park screen so tapping ADS lands on it.
    texts = [
        "停车区域",
        "L1",
        "全览",
        "本停车场暂不支持泊车代驾辅助",
        "合成示例停车点",
        "搜索车位号设为起点",
        "遥控泊车辅助",
        "遥控直行辅助",
        *(extra_texts or []),
    ]
    base["screens"]["qk_vpd_home"] = {
        "root": {
            "t": "Column",
            "id": "VPD_HOME_VIEW",
            "b": [0, 0, 1320, 2848],
            "children": [
                {"t": "Text", "text": txt, "b": [40, 100 + i * 90, 960, 170 + i * 90]}
                for i, txt in enumerate(texts)
            ],
        }
    }
    path = tmp_path / f"qk_unsupported_{start_screen}_{len(extra_texts or [])}_{int(skip_loading)}.json"
    write_json(path, base)
    return f"replay:{path}"


# ---------------------------------------------------------------------------
# E1 + E1b: suite --data routing & v04_qiankun_regression.json
# ---------------------------------------------------------------------------


def test_e1_suite_data_parser_and_pre_allocation_fail_closed(ws, capsys, monkeypatch):
    # Prevent any RunStore or device creation on invalid --data.
    def forbidden_runstore(*a, **kw):
        raise AssertionError("RunStore must not be created before --data validation passes")

    def forbidden_device(*a, **kw):
        raise AssertionError("ws.device must not be opened before --data validation passes")

    monkeypatch.setattr(commands, "RunStore", forbidden_runstore)
    monkeypatch.setattr(ws, "device", forbidden_device)

    # 1. Malformed KEY=VAL rejected by argparse (_kv -> exit 3 UsageError).
    for bad in ("vin_tail_no_eq", "=123456", "  =123456"):
        with pytest.raises(SystemExit) as exc:
            cli.build_parser().parse_args(["suite", "v04_qiankun_regression", "--data", bad])
        assert exc.value.code == 3
        err = json.loads(capsys.readouterr().out)
        assert err["error"] == "UsageError"

    # 2. Duplicate --data key rejected fail-closed BEFORE RunStore/device.
    code, err = _run_cli(
        ws, capsys, monkeypatch,
        "suite", "v04_qiankun_regression",
        "--data", "vin_tail=111111", "--data", "vin_tail=222222",
    )
    assert code == 3 and err["error"] == "ValueError" and "重复" in err["message"]

    # 3. Missing required slot (no --data on v04_qiankun_regression) rejected BEFORE RunStore/device.
    code, err = _run_cli(ws, capsys, monkeypatch, "suite", "v04_qiankun_regression")
    assert code == 3 and err["error"] == "ValueError" and "vin_tail" in err["message"]

    # 4. Typo key (vin_tial=123456) rejected BEFORE RunStore/device.
    code, err = _run_cli(ws, capsys, monkeypatch, "suite", "v04_qiankun_regression", "--data", "vin_tial=123456")
    assert code == 3 and err["error"] == "ValueError" and "vin_tial" in err["message"]

    # 5. Extra unknown key alongside valid key rejected BEFORE RunStore/device.
    code, err = _run_cli(
        ws, capsys, monkeypatch,
        "suite", "v04_qiankun_regression",
        "--data", "vin_tail=123456", "--data", "extra_typo=foo",
    )
    assert code == 3 and err["error"] == "ValueError" and "extra_typo" in err["message"]

    # 6. Invalid VIN format rejected BEFORE RunStore/device.
    code, err = _run_cli(ws, capsys, monkeypatch, "suite", "v04_qiankun_regression", "--data", "vin_tail=BAD!VIN")
    assert code == 3 and err["error"] == "ValueError" and "vin_tail" in err["message"]

    # 7. Extra --data on non-runtime suite OR attempting to override static test_data fails closed.
    write_json(ws.root / "suites" / "static_only.json", {"id": "static_only", "cases": ["TC-MOTOR-HM-001"]})
    code, err = _run_cli(ws, capsys, monkeypatch, "suite", "static_only", "--data", "vin_tail=123456")
    assert code == 3 and err["error"] == "ValueError" and "vin_tail" in err["message"]

    static_case = copy.deepcopy(ws.load_case("TC-MOTOR-HM-001"))
    static_case["id"] = "TC-STATIC-TESTDATA"
    static_case["test_data"] = {"static_key": "fixed"}
    static_case.pop("test_data_none", None)
    write_json(ws.case_path("TC-STATIC-TESTDATA"), static_case)
    write_json(ws.root / "suites" / "static_td.json", {"id": "static_td", "cases": ["TC-STATIC-TESTDATA"]})
    code, err = _run_cli(ws, capsys, monkeypatch, "suite", "static_td", "--data", "static_key=override")
    assert code == 3 and err["error"] == "ValueError" and "static_key" in err["message"]
    assert not ws.runs_dir.exists() or not list(ws.runs_dir.glob("suite-*"))


def test_e1_suite_heterogeneous_routing_and_e2e_replay_forwarding(ws, capsys, monkeypatch):
    # Heterogeneous routing on real v04_qiankun_regression cases:
    # TC-QK-240..249 get {"vin_tail": "000123"}, TC-QK-230-SPOT-NAME gets {}.
    suite = ws.load_suite("v04_qiankun_regression")
    loaded = [ws.load_case(cid) for cid in suite["cases"]]
    routed = runtime_data.prepare_suite(loaded, {"vin_tail": "000123"}, suite_id="v04_qiankun_regression")
    assert routed["TC-QK-230-SPOT-NAME"] == {}
    for cid in suite["cases"][:-1]:
        assert routed[cid] == {"vin_tail": "000123"}

    # End-to-end replay suite forwarding runtime_values into run.json (heterogeneous: 1 runtime case + 1 static case).
    confirm(ws, "K-MOT-001", "K-MOT-002")
    rt_case = copy.deepcopy(ws.load_case("TC-MOTOR-HM-001"))
    rt_case["id"] = "TC-RT-SUITE-A"
    rt_case["test_data"] = {"expect_label": {"runtime": True}}
    rt_case.pop("test_data_none", None)
    rt_case["steps"][-1]["expect_text"] = "${var:expect_label}"
    write_json(ws.case_path("TC-RT-SUITE-A"), rt_case)

    write_json(ws.root / "suites" / "mixed_rt.json", {
        "id": "mixed_rt",
        "cases": ["TC-RT-SUITE-A", "TC-MOTOR-HM-002"],
    })
    code, out = _run_cli(
        ws, capsys, monkeypatch,
        "suite", "mixed_rt",
        "--device", world("motor_hm_base.json"),
        "--data", "expect_label=爱车",
    )
    assert code == 0, out
    assert out["completed"] is True and len(out["results"]) == 2
    by_case = {r["case"]: r for r in out["results"]}
    assert by_case["TC-RT-SUITE-A"]["runtime_data"]["values"] == {"expect_label": "爱车"}
    assert "runtime_data" not in by_case["TC-MOTOR-HM-002"]
    rt_run = read_json(ws.runs_dir / by_case["TC-RT-SUITE-A"]["run_id"] / "run.json")
    assert rt_run["runtime_data"]["values"] == {"expect_label": "爱车"}


def test_e1b_v04_qiankun_regression_suite_schema_order_and_preflight():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    suite = ws.load_suite("v04_qiankun_regression")
    expected_cases = [
        "TC-QK-240",
        "TC-QK-241",
        "TC-QK-243",
        "TC-QK-244",
        "TC-QK-245",
        "TC-QK-246",
        "TC-QK-247",
        "TC-QK-248",
        "TC-QK-249",
        "TC-QK-250",
        "TC-QK-252",
        "TC-QK-253",
        "TC-QK-254",
        "TC-QK-230-SPOT-NAME",
    ]
    assert suite["id"] == "v04_qiankun_regression"
    assert suite["track"] == "business"
    assert suite["role"] == "business_vpd_core"
    assert suite["cases"] == expected_cases
    # Vehicle-agnostic description: no K89/VIN/park literals.
    for forbidden in ("000228", "S00133", "K89", "金闽园", "练秋湖", "金桥"):
        assert forbidden not in suite["desc"]
    # Preflight batch passes (9 approved + 5 not_required, all regression).
    case_mod.preflight_batch(ws, expected_cases)
    loaded = [ws.load_case(cid) for cid in expected_cases]
    assert all(c["status"] == "regression" for c in loaded)
    routed = runtime_data.prepare_suite(loaded, {"vin_tail": "ABC123"}, suite_id="v04_qiankun_regression")
    assert set(routed) == set(expected_cases)
    assert routed["TC-QK-230-SPOT-NAME"] == {}
    for cid in expected_cases[:-1]:
        assert routed[cid] == {"vin_tail": "ABC123"}


def test_v04_qiankun_full_suite_schema_order_preflight_and_routing():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    suite = ws.load_suite("v04_qiankun_full")
    expected_cases = [
        "TC-QK-240",
        "TC-QK-241",
        "TC-QK-243",
        "TC-QK-244",
        "TC-QK-245",
        "TC-QK-246",
        "TC-QK-247",
        "TC-QK-248",
        "TC-QK-249",
        "TC-QK-250",
        "TC-QK-252",
        "TC-QK-253",
        "TC-QK-254",
        "TC-QK-230-SPOT-NAME",
        "TC-QK-251",
        "TC-QK-255",
        "TC-QK-256",
        "TC-QK-257",
        "TC-QK-258",
        "TC-QK-230",
    ]
    assert suite["id"] == "v04_qiankun_full"
    assert suite["track"] == "business"
    assert suite["role"] == "business_vpd_core"
    assert suite["cases"] == expected_cases
    for forbidden in ("000228", "S00133", "K89", "金闽园", "练秋湖", "金桥"):
        assert forbidden not in suite["desc"]
    case_mod.preflight_batch(ws, expected_cases)
    loaded = [ws.load_case(cid) for cid in expected_cases]
    assert len(loaded) == 20 and all(c["status"] == "regression" for c in loaded)
    routed = runtime_data.prepare_suite(loaded, {"vin_tail": "ABC123"}, suite_id="v04_qiankun_full")
    assert set(routed) == set(expected_cases)
    assert routed["TC-QK-230-SPOT-NAME"] == {}
    for cid in expected_cases:
        if cid == "TC-QK-230":
            assert routed[cid] == {"vin_tail": "ABC123", "spot_index": "1", "waypoint_index": "1"}, (cid, routed[cid])
        elif cid != "TC-QK-230-SPOT-NAME":
            assert routed[cid] == {"vin_tail": "ABC123"}, (cid, routed[cid])


def test_suite_isolates_partial_missing_data_without_aborting_ready_cases(ws, capsys, monkeypatch):
    confirm(ws, "K-MOT-001", "K-MOT-002")
    ready_case = copy.deepcopy(ws.load_case("TC-MOTOR-HM-001"))
    ready_case["id"] = "TC-RT-READY"
    ready_case["test_data"] = {"expect_label": {"runtime": True}}
    ready_case.pop("test_data_none", None)
    ready_case["steps"][-1]["expect_text"] = "${var:expect_label}"
    write_json(ws.case_path("TC-RT-READY"), ready_case)

    missing_case = copy.deepcopy(ws.load_case("TC-MOTOR-HM-001"))
    missing_case["id"] = "TC-RT-MISSING"
    missing_case["test_data"] = {"expect_label": {"runtime": True}, "extra_key": {"runtime": True}}
    missing_case.pop("test_data_none", None)
    missing_case["steps"][-1]["expect_text"] = "${var:expect_label}"
    missing_case["assertions"] = [
        {"id": "A_EXTRA", "at": missing_case["steps"][-1]["id"], "type": "text_present", "text": "${var:extra_key}", "exact": True}
    ]
    write_json(ws.case_path("TC-RT-MISSING"), missing_case)

    write_json(ws.root / "suites" / "mixed_missing.json", {
        "id": "mixed_missing",
        "cases": ["TC-RT-MISSING", "TC-RT-READY", "TC-MOTOR-HM-002"],
    })

    # Partial missing key: ready & static cases run normally; missing case is isolated blocked/environment.
    code, out = _run_cli(
        ws, capsys, monkeypatch,
        "suite", "mixed_missing",
        "--device", world("motor_hm_base.json"),
        "--data", "expect_label=爱车",
    )
    assert code == 0, out
    assert out["completed"] is True
    assert out["counts"]["blocked"] == 1
    assert out["counts"]["passed"] == 2
    by_case = {r["case"]: r for r in out["results"]}
    assert by_case["TC-RT-MISSING"]["verdict"] == "blocked"
    assert by_case["TC-RT-MISSING"]["attribution"] == "environment"
    assert by_case["TC-RT-MISSING"]["product_failed"] is False
    assert by_case["TC-RT-MISSING"]["run_id"] is None
    assert "extra_key" in by_case["TC-RT-MISSING"]["reason"]
    assert by_case["TC-RT-READY"]["verdict"] == "passed"
    assert by_case["TC-MOTOR-HM-002"]["verdict"] == "passed"
    assert out.get("action_required") is None

    # All runtime cases missing required keys -> still fail closed (exit 3) before RunStore/device.
    code_all, err_all = _run_cli(
        ws, capsys, monkeypatch,
        "suite", "mixed_missing",
        "--device", world("motor_hm_base.json"),
    )
    assert code_all == 3 and err_all["error"] == "ValueError" and "expect_label" in err_all["message"]

    # Invalid value on a provided key of an otherwise missing case -> still fail closed (exit 3).
    with pytest.raises(ValueError, match="extra_key"):
        runtime_data.prepare_suite_isolated(
            [missing_case, ready_case], {"extra_key": "${bad}"}, suite_id="mixed_missing"
        )


# ---------------------------------------------------------------------------
# E2: Unsupported VPD park detection as environment block
# ---------------------------------------------------------------------------


def test_e2_unsupported_park_state_and_environment_blocks():
    ws = Workspace(str(PROD_DATA), load_local_config=False)
    app = ws.app("qiankun_hm")

    # (a) #390 c6 tree does NOT match qk_vpd_home; matches reviewed environment_block.
    tree = UiTree(_unsupported_park_root())
    page = app.states.identify(tree, app.bundle, True)
    assert page["state"] == "unknown"
    assert "qk_vpd_home" not in page["candidates"]
    assert any(i["id"] == "qk_vpd_park_unsupported" and i["class"] == "environment_block" and i["review"] == "reviewed"
               for i in page["interrupts"])
    blocks = app.states.environment_blocks(tree, page)
    assert len(blocks) == 1 and blocks[0]["id"] == "qk_vpd_park_unsupported"
    assert "本停车场暂不支持泊车代驾辅助" in blocks[0]["desc"]

    # (f) Loading frames ("正在加载..." or description-only "加载中") must NOT trigger environment_block.
    loading_tree = UiTree(_unsupported_park_root(extra_texts=["正在加载..."]))
    loading_page = app.states.identify(loading_tree, app.bundle, True)
    assert app.states.environment_blocks(loading_tree, loading_page) == []

    desc_loading_tree = UiTree(_unsupported_park_root(extra_desc="加载中"))
    desc_loading_page = app.states.identify(desc_loading_tree, app.bundle, True)
    assert app.states.environment_blocks(desc_loading_tree, desc_loading_page) == []

    # Authoritative page["interrupts"] with pending review must NOT fall through to tree scan.
    authoritative_pending = {"state": "unknown", "interrupts": [
        {"id": "qk_vpd_park_unsupported", "class": "environment_block", "review": "pending"},
    ]}
    assert app.states.environment_blocks(tree, authoritative_pending) == []
    # Minimal page omitting "interrupts" still falls back to tree scan.
    assert len(app.states.environment_blocks(tree, {"state": "unknown"})) == 1

    # (e) Unreviewed environment_block is ignored by environment_blocks().
    app.states.interrupts["qk_vpd_park_unsupported"]["review"] = "pending"
    pending_page = app.states.identify(tree, app.bundle, True)
    assert app.states.environment_blocks(tree, pending_page) == []


def test_e2_classic_tap_and_ensure_state_block_as_environment_without_exit2(ws, tmp_path):
    spec = _unsupported_park_world(tmp_path, start_screen="qk_car_tab", skip_loading=True)

    # (b) TC-QK-241-style tap qk_ads with expect_state=qk_vpd_home, retry=0.
    tap_case = {
        "id": "TC-E2-TAP",
        "version": 1,
        "status": "draft",
        "app": "qiankun_hm",
        "purpose": "合成验证未开通 VPD 停车场点击 ADS 立即判为环境阻塞",
        "preconditions": ["合成回放"],
        "test_data": {},
        "test_data_none": True,
        "authorizations": ["vpd_entry"],
        "steps": [
            {"id": "S1", "action": "launch", "timeout_s": 5, "retry": 0, "critical": True},
            {"id": "S2", "action": "tap", "target": "qk_ads", "expect_state": "qk_vpd_home", "timeout_s": 5, "retry": 0, "critical": True},
        ],
        "assertions": [],
        "cleanup": [],
        "cleanup_none": True,
        "cleanup_note": "合成回放无写操作",
    }
    run_tap = runner.run_case(ws, case=tap_case, device_spec=spec)
    assert run_tap["verdict"]["verdict"] == "blocked", run_tap["verdict"]
    assert run_tap["verdict"]["attribution"] == "environment"
    assert not run_tap["verdict"].get("action_required")
    assert run_tap["verdict"]["product_failed"] is False
    s2 = next(s for s in run_tap["steps"] if s["step_id"] == "S2")
    assert s2["final_status"] == "environment_blocked"
    assert s2["outcome"] == "blocked" and s2["attribution"] == "environment"
    assert "本停车场暂不支持泊车代驾辅助" in s2["reason"]
    assert "仅文本证据，非环境证明" not in s2["reason"]
    assert not s2.get("action_required")

    # (c) ensure_state qk_vpd_home (recipe -> tap qk_ads @in_app + monitor until_state=qk_vpd_home) stops immediately.
    spec_with_loading = _unsupported_park_world(tmp_path, start_screen="qk_car_tab", skip_loading=False)
    ensure_case = copy.deepcopy(tap_case)
    ensure_case["id"] = "TC-E2-ENSURE"
    ensure_case["steps"] = [
        {"id": "S1", "action": "launch", "timeout_s": 5, "retry": 0, "critical": True},
        {"id": "S2", "action": "ensure_state", "state": "qk_vpd_home", "timeout_s": 120, "retry": 0, "critical": True},
    ]
    run_ens = runner.run_case(ws, case=ensure_case, device_spec=spec_with_loading)
    assert run_ens["verdict"]["verdict"] == "blocked", run_ens["verdict"]
    assert run_ens["verdict"]["attribution"] == "environment"
    assert not run_ens["verdict"].get("action_required")
    assert any("本停车场暂不支持泊车代驾辅助" in (f.get("reason") or "") for f in run_ens["verdict"]["findings"])

    # (e) Unreviewed environment_block exits immediately on poll #1 as interrupted / requirement_unclear (even with poll_interval > 0).
    states_path = ws.app("qiankun_hm").dir / "states.json"
    sdata = read_json(states_path)
    sdata["interrupts"]["qk_vpd_park_unsupported"]["review"] = "pending"
    write_json(states_path, sdata)
    orig_device = ws.device

    def slow_poll_device(spec_arg, **kw):
        d = orig_device(spec_arg, **kw)
        d.poll_interval = 0.2
        return d

    ws.device = slow_poll_device
    try:
        run_unrev = runner.run_case(ws, case=tap_case, device_spec=spec)
    finally:
        ws.device = orig_device
    s2_unrev = next(s for s in run_unrev["steps"] if s["step_id"] == "S2")
    assert s2_unrev["final_status"] == "interrupted"
    assert s2_unrev["attribution"] == "requirement_unclear"
    assert s2_unrev["attempts"][0]["post"]["polls"] == 1


def test_e2_enter_vpd_capability_and_vpd_ready_block_as_environment(ws, tmp_path):
    app = ws.app("qiankun_hm")

    # (d1) Pre-check (0 actions) when already in-app on unsupported-park screen.
    spec_home = _unsupported_park_world(tmp_path, start_screen="qk_vpd_home", skip_loading=True)
    dev_pre = ws.device(spec_home)
    dev_pre.launch(app.bundle, app.ability)
    res_pre = enter_vpd_app(ws, app, dev_pre, authorize=["vpd_entry"], timeout_s=10.0)
    assert res_pre["status"] == "vpd_unavailable"
    assert res_pre["action_required"] is False
    assert res_pre["actions"] == 0
    assert "本停车场暂不支持泊车代驾辅助" in res_pre["reason"]

    # (d2) Post-ADS poll #1 when starting from qk_car_tab and tapping ADS.
    spec_car = _unsupported_park_world(tmp_path, start_screen="qk_car_tab", skip_loading=False)
    res_post = enter_vpd_app(ws, app, ws.device(spec_car), authorize=["vpd_entry"], timeout_s=10.0)
    assert res_post["status"] == "vpd_unavailable"
    assert res_post["action_required"] is False
    assert "本停车场暂不支持泊车代驾辅助" in res_post["reason"]

    # (d3) vpd_ready capability step inside runner produces blocked / environment with action_required=None.
    cap_case = {
        "id": "TC-E2-CAP",
        "version": 1,
        "status": "draft",
        "app": "qiankun_hm",
        "purpose": "合成验证 vpd_ready 遇到未开通 VPD 停车场判为环境阻塞",
        "preconditions": ["合成回放"],
        "test_data": {},
        "test_data_none": True,
        "authorizations": ["vpd_entry"],
        "steps": [
            {"id": "S1", "action": "capability", "capability": "vpd_ready", "timeout_s": 10, "critical": True},
        ],
        "assertions": [],
        "cleanup": [],
        "cleanup_none": True,
        "cleanup_note": "合成回放无写操作",
    }
    run_cap = runner.run_case(ws, case=cap_case, device_spec=spec_car)
    assert run_cap["verdict"]["verdict"] == "blocked", run_cap["verdict"]
    assert run_cap["verdict"]["attribution"] == "environment"
    assert not run_cap["verdict"].get("action_required")

    # (f) Loading marker prevents premature vpd_unavailable on _vpd_blocker.
    spec_load = _unsupported_park_world(tmp_path, start_screen="qk_vpd_home", extra_texts=["正在加载..."], skip_loading=True)
    res_load = enter_vpd_app(ws, app, ws.device(spec_load), authorize=["vpd_entry"], timeout_s=0.1)
    assert res_load["status"] != "vpd_unavailable"


def test_e2_dispatch_effect_unknown_still_fails_closed_on_environment_blocked(ws):
    app = ws.app("qiankun_hm")
    store = RunStore(ws.runs_dir, kind="run")
    dev = ws.device(world("qiankun_hm_ready.json"))
    ctx = RunContext(ws, app, dev, store, ExperienceStore(ws.root, app.id, runs_dir=ws.runs_dir).overlay())
    ex = Executor(ctx)

    # (g) dispatch_effect_unknown=True + environment_blocked MUST still set action_required=True!
    step = {"id": "S6", "action": "tap", "target": "qk_ads", "expect_state": "qk_vpd_home", "retry": 0}
    unknown_att = {
        "n": 1,
        "status": "environment_blocked",
        "dispatch": {"sent": None, "executor_ok": False, "error_class": "timeout"},
        "post": {"obs_id": "obs-0002", "status": "environment_blocked", "reason": "本停车场暂不支持泊车代驾辅助"},
    }
    out = ex._summarize(step, [unknown_att], [])
    assert out["outcome"] == "blocked" and out["attribution"] == "environment"
    assert out.get("action_required")
    assert out.get("effect_unknown") is True


def test_e2_consecutive_unsupported_park_cases_do_not_trip_suite_breaker(ws, tmp_path, capsys, monkeypatch):
    # (h) 2x consecutive unsupported-park environment blocks do NOT trip consecutive non-product breaker.
    spec = _unsupported_park_world(tmp_path, start_screen="qk_car_tab", skip_loading=True)
    for cid in ("TC-E2-S1", "TC-E2-S2", "TC-E2-S3"):
        write_json(ws.case_path(cid), {
            "id": cid,
            "version": 1,
            "status": "regression",
            "app": "qiankun_hm",
            "purpose": "合成验证连续环境阻塞不触发套件熔断",
            "preconditions": ["合成回放"],
            "test_data": {},
            "test_data_none": True,
            "authorizations": ["vpd_entry"],
            "steps": [
                {"id": "S1", "action": "launch", "timeout_s": 5, "retry": 0, "critical": True},
                {"id": "S2", "action": "tap", "target": "qk_ads", "expect_state": "qk_vpd_home", "timeout_s": 5, "retry": 0, "critical": True},
            ],
            "assertions": [],
            "cleanup": [],
            "cleanup_none": True,
            "cleanup_note": "合成回放无写操作",
        })
    write_json(ws.root / "suites" / "e2_env_suite.json", {"id": "e2_env_suite", "cases": ["TC-E2-S1", "TC-E2-S2", "TC-E2-S3"]})
    code, out = _run_cli(ws, capsys, monkeypatch, "suite", "e2_env_suite", "--device", spec)
    assert code == 0, out
    assert out["completed"] is True
    assert out["not_run"] == []
    assert len(out["results"]) == 3
    assert all(r["verdict"] == "blocked" and r["attribution"] == "environment" for r in out["results"])
    assert not out.get("action_required")
    assert not out.get("halted_devices")
    assert not out.get("human_handoffs")


# ---------------------------------------------------------------------------
# E3-2: D4 fields + full 64-hex human_handoffs.event_id in suite MD & HTML reports
# ---------------------------------------------------------------------------


def _fake_suite_run(ws: Workspace, case_id: str, run_id: str, verdict_dict: dict) -> dict:
    rdir = ws.runs_dir / run_id
    rdir.mkdir(parents=True, exist_ok=True)
    return {
        "run_id": run_id,
        "dir": str(rdir),
        "case": {"id": case_id, "status": "regression"},
        "verdict": verdict_dict,
        "assertions": [],
        "steps": [],
        "cleanup": [],
        "experience_candidates": [],
        "validation_level": "offline_replay",
        "verdict_evidence": [],
        "metrics": {"total_ms": 15},
    }


@pytest.mark.parametrize("mode", ["fatal_suite", "fatal_device", "case_isolated"])
def test_e3_2_suite_reports_embed_d4_fields_and_claimable_event_id_without_double_register(
    ws, capsys, monkeypatch, mode
):
    write_json(ws.root / "suites" / "d4_rep.json", {"id": "d4_rep", "cases": ["TC-MOTOR-HM-001", "TC-MOTOR-HM-002"]})
    monkeypatch.setattr(commands.case_mod, "preflight_batch", lambda *a, **kw: None)

    xss_msg = "人工核对 <script>alert(1)</script> & 确认现场"
    if mode == "fatal_suite":
        v1 = {
            "verdict": "blocked", "label": "阻塞", "attribution": "environment",
            "action_required": xss_msg,
            "alerts": [{"kind": "unlock", "status": "pin_rejected", "action_required": xss_msg}],
            "findings": [{"result": "blocked", "reason": xss_msg, "attribution": "environment"}],
            "recovered": False, "adapted": False, "first_anomaly": None,
            "product_failed": False, "product_verdict": "pending",
            "execution": {"status": "blocked", "errors": []}, "coverage": {}, "not_verified": [],
        }
        expected_scope, expected_status, expected_reason = "fatal_suite", "halted_suite", "unlock_handover"
    elif mode == "fatal_device":
        v1 = {
            "verdict": "error", "label": "执行错误", "attribution": "environment",
            "action_required": xss_msg,
            "alerts": [{"kind": "device", "error_class": "device_offline", "action_required": xss_msg}],
            "findings": [{"result": "error", "reason": xss_msg, "attribution": "environment"}],
            "recovered": False, "adapted": False, "first_anomaly": None,
            "product_failed": False, "product_verdict": "pending",
            "execution": {"status": "error", "errors": [{"error_class": "device_offline"}]},
            "coverage": {}, "not_verified": [],
        }
        expected_scope, expected_status, expected_reason = "fatal_device", "halted_device", "device_offline"
    else:
        v1 = {
            "verdict": "blocked", "label": "阻塞", "attribution": "tool",
            "action_required": xss_msg,
            "alerts": [{"kind": "step_recovery", "final_status": "target_stale", "action_required": xss_msg}],
            "findings": [{"result": "blocked", "reason": xss_msg, "attribution": "tool"}],
            "recovered": False, "adapted": False, "first_anomaly": None,
            "product_failed": False, "product_verdict": "pending",
            "execution": {"status": "blocked", "errors": []}, "coverage": {}, "not_verified": [],
        }
        expected_scope, expected_status, expected_reason = "case_isolated", "deferred", "deferred_handovers"

    v2 = {
        "verdict": "passed", "label": "通过", "attribution": "none",
        "action_required": None, "alerts": [], "findings": [],
        "recovered": False, "adapted": False, "first_anomaly": None,
        "product_failed": False, "product_verdict": "passed",
        "execution": {"status": "completed", "errors": []}, "coverage": {}, "not_verified": [],
    }
    calls = []

    def fake_run(workspace_arg, cid, **kw):
        calls.append(cid)
        return _fake_suite_run(ws, cid, f"run-d4-{mode}-{len(calls)}", v1 if len(calls) == 1 else v2)

    monkeypatch.setattr(commands, "run_case", fake_run)

    reg_calls = []
    orig_reg = human_handoff.register_handoffs

    def counting_reg(*a, **kw):
        reg_calls.append(a[1])
        return orig_reg(*a, **kw)

    monkeypatch.setattr(human_handoff, "register_handoffs", counting_reg)
    monkeypatch.setattr(cli, "register_handoffs", counting_reg)

    code, out = _run_cli(ws, capsys, monkeypatch, "suite", "d4_rep", "--device", "hdc:SYNTH001")
    assert code == 2, out
    # Registered exactly once (in cmd_suite before reports; cli.py did NOT double-register).
    assert reg_calls == ["suite"]
    assert len(out["human_handoffs"]) == 1
    eid = out["human_handoffs"][0]["event_id"]
    assert re.fullmatch(r"[0-9a-f]{64}", eid)

    summary = read_json(Path(out["summary_json"]))
    assert summary["human_handoffs"] == out["human_handoffs"]
    md = Path(out["report"]).read_text(encoding="utf-8")
    html_text = Path(out["report_html"]).read_text(encoding="utf-8")

    # Both MD & HTML contain section heading, status, halt_scope, reason_code, and full 64-hex event_id.
    for text in (md, html_text):
        assert "熔断与人工交接摘要" in text
        assert expected_scope in text
        assert expected_status in text
        assert expected_reason in text
        assert eid in text
    assert "<script>alert(1)</script>" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    assert "http://" not in html_text and "https://" not in html_text
    assert "None" not in html_text

    # No literal backticks in Banner messages (report_model parity contract).
    model = report_model.build_suite_model(summary)
    assert all("`" not in b["message"] for b in model["banners"])

    # Extract event_id directly from report.md & report.html and claim via CLI `vpdtest handoff <id> --claim`.
    md_ids = HEX64_RE.findall(md)
    html_ids = HEX64_RE.findall(html_text)
    assert eid in md_ids and eid in html_ids
    claim_code, claim_out = _run_cli(ws, capsys, monkeypatch, "handoff", md_ids[0], "--claim")
    assert claim_code == 0 and claim_out["event_id"] == eid and claim_out["claim"] == "acquired"


def test_e3_2_normal_completed_suite_omits_handoff_section(ws, capsys, monkeypatch):
    write_json(ws.root / "suites" / "ok_suite.json", {"id": "ok_suite", "cases": ["TC-MOTOR-HM-002"]})
    code, out = _run_cli(ws, capsys, monkeypatch, "suite", "ok_suite", "--device", world("motor_hm_base.json"))
    assert code == 0, out
    assert out["completed"] is True
    assert "human_handoffs" not in out
    assert not (ws.runs_dir / ".human-handoffs").exists()
    md = Path(out["report"]).read_text(encoding="utf-8")
    html_text = Path(out["report_html"]).read_text(encoding="utf-8")
    assert "熔断与人工交接摘要" not in md
    assert "熔断与人工交接摘要" not in html_text

    # Non-list truthy human_handoffs in a malformed summary must not crash build_suite_model.
    for bad in (1, True, "corrupt", {"event_id": "x"}):
        m = report_model.build_suite_model({"suite": "ok", "suite_run": "s-1", "human_handoffs": bad})
        assert m["human_handoffs"] == []
