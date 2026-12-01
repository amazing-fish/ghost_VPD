"""#56 第二切片：合成 APP 经真实 Runner 留下断言选支与独立产品结论。

这些契约只存在于 pytest 临时工作区，不读取/确认生产知识，不声称真机覆盖。
"""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from vpdtest.cases import content_hash, dependency_hash, record_replay, replay_basis
from vpdtest.devices import DeviceResult
from vpdtest.devices.replay import ReplayDevice
from vpdtest.knowledge import KnowledgeStore
from vpdtest.runner import run_case
from vpdtest.util import read_json, read_jsonl, write_json
from vpdtest.workspace import Workspace

APP = "pytest_conditions"
BUNDLE = "pytest.synthetic.conditions"
CASE = "TC-TEST-CONDITIONS-216"
COMMON_RULE = "K-TEST-CONDITIONS-TASK"
FAULT_RULE = "K-TEST-CONDITIONS-FAULT"
FAULT = "独立故障标签"
HEALTHY = "独立健康标签"


@pytest.fixture
def condition_rig(tmp_path):
    """APP、policy、KnowledgeStore、case、Replay world 全部独立构造。"""
    root = tmp_path / "data"
    app_dir = root / "apps" / APP
    write_json(root / "policy.json", {"version": "pytest-only", "allowed_packages": [BUNDLE],
               "max_actions_per_run": 60, "max_wait_s": 2})
    write_json(app_dir / "app.json", {"id": APP, "name": "合成分支工作台", "platform": "harmony",
               "bundle": BUNDLE, "ability": "EntryAbility"})
    write_json(app_dir / "targets.json", {"targets": {
        "advance": {"desc": "合成下一页", "side_effect": "navigation", "strategies": [
            {"kind": "text", "value": "合成下一页"}]},
        "start": {"desc": "合成开始控件", "side_effect": "navigation", "strategies": [
            {"kind": "text", "value": "合成开始"}]}}})
    write_json(app_dir / "states.json", {"states": {
        "dashboard": {"require_text": ["合成工作台"]},
        "details": {"require_text": ["合成详情"]}}, "interrupts": {}, "recipes": {}})
    ws = Workspace(str(root))
    ws.config = {}
    knowledge = KnowledgeStore(root)
    for kid, subject in ((COMMON_RULE, "任务跨启动可见"), (FAULT_RULE, "故障控件不可用")):
        knowledge.add({"id": kid, "kind": "product_rule", "subject": "pytest.conditions." + kid,
                       "statement": "独立合成规则：" + subject, "expected": subject,
                       "applies_to": {"app": APP, "app_version": "1.0.0"},
                       "source": {"type": "reviewer", "ref": "tests/test_condition_runner.py synthetic only"}})
        knowledge.confirm(kid, reviewer="pytest-synthetic", basis="合成引擎契约，不是产品要求确认")

    def build(markers=(FAULT,), enabled=False, common=True):
        def screen(title, go=None):
            texts = [title, *markers, *(["合成任务仍可见"] if common else [])]
            children = [{"t": "Text", "text": text, "b": [10, 20 + i * 45, 360, 55 + i * 45]}
                        for i, text in enumerate(texts)]
            children += [{"t": "Button", "text": "合成开始", "b": [10, 360, 170, 420],
                          "click": True, "attrs": {"enabled": str(enabled).lower()}}]
            if go:
                children += [{"t": "Button", "text": "合成下一页", "b": [190, 360, 380, 420], "go": go}]
            return {"root": {"t": "Column", "b": [0, 0, 400, 800], "children": children}}
        spec = {"bundle": BUNDLE, "app_version": "1.0.0", "screen": [400, 800],
                "display": {"density": 1, "device_form": "bar"},
                "device": {"model": "SYNTHETIC-ONLY", "os": "Replay"},
                "initial": {"installed": True}, "launch_screen": "dashboard",
                "screens": {"dashboard": screen("合成工作台", "details"), "details": screen("合成详情")}}
        path = tmp_path / "world.json"
        write_json(path, spec)
        return "replay:" + str(path)

    conditions = {"fault": {"kind": "page", "true": {"type": "text_present", "text": FAULT},
                            "false": {"type": "text_present", "text": HEALTHY}}}
    case = {"id": CASE, "version": 1, "status": "draft", "app": APP,
            "title": "216 合成设计：共同断言与故障专属断言独立", "purpose": "断言级选支回归",
            "preconditions": ["pytest 独立合成环境"], "test_data": {}, "test_data_none": True,
            "env_requirements": {}, "conditions": conditions,
            "steps": [{"id": "S1", "action": "launch", "expect_state": "dashboard", "retry": 0}],
            "assertions": [
                {"id": "A-common", "at": "S1", "type": "text_present", "text": "合成任务仍可见",
                 "oracle_refs": [COMMON_RULE]},
                {"id": "A-fault", "at": "S1", "type": "target_enabled", "target": "start", "expected": False,
                 "guard": {"condition": "fault", "equals": True}, "oracle_refs": [FAULT_RULE]}],
            "cleanup": [{"id": "C1", "action": "stop_app", "retry": 0}],
            "sources": [{"type": "text_case", "ref": "tests/test_condition_runner.py synthetic only"}]}
    write_json(ws.case_path(CASE), case)
    return ws, case, build


def _run(rig, *, case=None, markers=(FAULT,), enabled=False, common=True, env=None):
    ws, template, world = rig
    return run_case(ws, case=case or deepcopy(template), device_spec=world(markers, enabled, common),
                    env=env, propose=False)


def _assertions(run):
    return {a["id"]: a for a in run["assertions"]}


def _coverage(run, *, verified=(), not_applicable=(), unverified=()):
    actual = run["verdict"]["coverage"]
    for name, expected in (("verified", verified), ("not_applicable", not_applicable), ("unverified", unverified)):
        assert set(actual[name]) == set(expected), actual


@pytest.mark.parametrize("markers,enabled,expected,verdict", [
    ((FAULT,), False, "pass", "passed"),
    ((FAULT,), True, "fail", "failed"),
    ((HEALTHY,), False, "not_applicable", "passed"),
    ((HEALTHY,), True, "not_applicable", "passed"),
    ((), False, "pending", "pending"),
    ((), True, "pending", "pending"),
    ((FAULT, HEALTHY), False, "pending", "pending"),
    ((FAULT, HEALTHY), True, "pending", "pending"),
])
def test_same_conditional_assertion_uses_independent_current_evidence(condition_rig, markers, enabled, expected, verdict):
    # 控件可用/不可用不改变故障前置。两个结果都保留同样 unknown/conflict/false 分支。
    run = _run(condition_rig, markers=markers, enabled=enabled)
    assertions = _assertions(run)
    assert assertions["A-common"]["result"] == "pass"
    assert assertions["A-fault"]["result"] == expected, assertions["A-fault"]
    assert run["verdict"]["verdict"] == verdict, run["verdict"]
    assert run["verdict"]["product_verdict"] == verdict
    _coverage(run, verified=("A-common", "A-fault") if expected in ("pass", "fail") else ("A-common",),
              not_applicable=("A-fault",) if expected == "not_applicable" else (),
              unverified=("A-fault",) if expected == "pending" else ())


@pytest.mark.parametrize("markers,expected", [((HEALTHY,), "not_applicable"), ((), "pending")])
def test_false_and_unknown_cannot_make_an_all_conditional_case_pass(condition_rig, markers, expected):
    _, case, _ = condition_rig
    case["assertions"] = [case["assertions"][1]]
    run = _run(condition_rig, case=case, markers=markers)
    assert run["verdict"]["verdict"] == expected, run["verdict"]
    assert run["verdict"]["product_verdict"] == expected
    _coverage(run, not_applicable=("A-fault",) if expected == "not_applicable" else (),
              unverified=("A-fault",) if expected == "pending" else ())


def test_common_failure_survives_conditional_not_applicable(condition_rig):
    run = _run(condition_rig, markers=(HEALTHY,), common=False)
    assert _assertions(run)["A-common"]["result"] == "fail"
    assert _assertions(run)["A-fault"]["result"] == "not_applicable"
    assert run["verdict"]["verdict"] == "failed"
    assert run["verdict"]["product_failed"] is True
    _coverage(run, verified=("A-common",), not_applicable=("A-fault",))


def test_unconfirmed_applicable_rule_is_neither_verified_nor_pass(condition_rig):
    ws, _, _ = condition_rig
    data = read_json(ws.root / "knowledge" / "items.json")
    next(x for x in data["items"] if x["id"] == FAULT_RULE)["status"] = "unconfirmed"
    write_json(ws.root / "knowledge" / "items.json", data)
    run = _run(condition_rig)
    assert _assertions(run)["A-fault"]["result"] == "pending"
    assert run["verdict"]["verdict"] == "pending"
    _coverage(run, verified=("A-common",), unverified=("A-fault",))


def test_condition_in_app_metadata_is_a_real_provider(condition_rig):
    ws, case, _ = condition_rig
    path = ws.app(APP).dir / "app.json"
    meta = read_json(path)
    meta["conditions"] = case.pop("conditions")
    write_json(path, meta)
    run = _run(condition_rig, case=case, markers=(HEALTHY,))
    assert _assertions(run)["A-fault"]["result"] == "not_applicable"
    assert run["verdict"]["verdict"] == "passed"


@pytest.mark.parametrize("provider,markers,expected", [
    (True, (FAULT,), "pass"), (True, (HEALTHY,), "not_applicable"),
    (True, (), "pending"), (False, (FAULT,), "pending"),
])
def test_knowledge_requirement_applies_without_explicit_assertion_guard_and_env_cannot_supply_it(
        condition_rig, provider, markers, expected):
    ws, case, _ = condition_rig
    case["assertions"][1].pop("guard")
    if not provider:
        case.pop("conditions")
    data = read_json(ws.root / "knowledge" / "items.json")
    next(x for x in data["items"] if x["id"] == FAULT_RULE)["condition_requirements"] = {"fault": True}
    write_json(ws.root / "knowledge" / "items.json", data)
    run = _run(condition_rig, case=case, markers=markers,
               env={"fault": True, "vehicle_fault": True, "account_state": "logged_in"})
    assert _assertions(run)["A-fault"]["result"] == expected, run["assertions"]
    assert run["verdict"]["verdict"] == ("pending" if expected == "pending" else "passed")


@pytest.mark.parametrize("markers,step_outcome,assertion_result,verdict", [
    ((FAULT,), "passed", "pass", "passed"),
    ((HEALTHY,), "skipped", "not_applicable", "passed"),
    ((), "pending", "pending", "pending"),
])
def test_operational_when_selects_a_step_without_counting_it_as_coverage(
        condition_rig, markers, step_outcome, assertion_result, verdict):
    _, case, _ = condition_rig
    case["steps"].append({"id": "S2", "action": "tap", "target": "advance", "expect_state": "details", "retry": 0,
                          "when": {"condition": "fault", "equals": True}})
    case["assertions"][1]["at"] = "S2"
    run = _run(condition_rig, case=case, markers=markers)
    assert run["steps"][1]["outcome"] == step_outcome, run["steps"][1]
    assert _assertions(run)["A-fault"]["result"] == assertion_result
    assert run["verdict"]["verdict"] == verdict
    assert (len(run["steps"][1]["attempts"]) > 0) is (step_outcome == "passed")
    _coverage(run, verified=("A-common", "A-fault") if assertion_result == "pass" else ("A-common",),
              not_applicable=("A-fault",) if assertion_result == "not_applicable" else (),
              unverified=("A-fault",) if assertion_result == "pending" else ())


def test_action_invalidates_a_previous_page_condition_even_when_labels_happen_to_match(condition_rig):
    _, case, _ = condition_rig
    case["steps"].append({"id": "S2", "action": "tap", "target": "advance", "expect_state": "details", "retry": 0})
    case["assertions"][1].update(at="S2", guard={"condition": "fault", "equals": True, "at": "S1"})
    run = _run(condition_rig, case=case)
    assert run["steps"][1]["outcome"] == "passed"
    assert _assertions(run)["A-fault"]["result"] == "pending", run["assertions"]
    assert run["verdict"]["verdict"] == "pending"
    _coverage(run, verified=("A-common",), unverified=("A-fault",))


@pytest.mark.parametrize("guarded", [False, True])
def test_skipped_operation_cannot_validate_an_unconditional_or_applicable_assertion(condition_rig, guarded):
    _, case, _ = condition_rig
    case["steps"].append({"id": "S2", "action": "tap", "target": "advance", "expect_state": "details", "retry": 0,
                          "when": {"condition": "fault", "equals": False}})
    case["assertions"][1]["at"] = "S2"
    if not guarded:
        case["assertions"][1].pop("guard")
    run = _run(condition_rig, case=case)
    assert run["steps"][1]["outcome"] == "skipped" and run["steps"][1]["attempts"] == []
    assert _assertions(run)["A-fault"]["result"] == "not_run"
    assert run["verdict"]["verdict"] == "pending"
    _coverage(run, verified=("A-common",), unverified=("A-fault",))


def test_a_new_independent_observation_after_action_can_select_the_same_condition(condition_rig):
    _, case, _ = condition_rig
    case["steps"].append({"id": "S2", "action": "tap", "target": "advance", "expect_state": "details", "retry": 0})
    case["assertions"][1]["at"] = "S2"  # 默认读本步骤 final_obs，不能沿用 S1 缓存。
    run = _run(condition_rig, case=case)
    assert _assertions(run)["A-fault"]["result"] == "pass"
    assert run["verdict"]["verdict"] == "passed"
    assert run["steps"][0]["final_obs"] != run["steps"][1]["final_obs"]


def test_fact_specific_age_limit_is_checked_using_runner_virtual_clock(condition_rig):
    _, case, _ = condition_rig
    case["conditions"]["fault"]["max_age_s"] = 1
    case["steps"].append({"id": "S2", "action": "wait", "duration_s": 3, "expect_state": "dashboard", "retry": 0})
    case["assertions"][1].update(at="S2", guard={"condition": "fault", "equals": True, "at": "S1"})
    run = _run(condition_rig, case=case)
    assert run["steps"][1]["outcome"] == "passed"
    assert _assertions(run)["A-fault"]["result"] == "pending"
    assert run["verdict"]["verdict"] == "pending"
    _coverage(run, verified=("A-common",), unverified=("A-fault",))


def test_key_unexecuted_step_is_not_covered_or_a_pass(condition_rig, monkeypatch):
    _, case, _ = condition_rig
    case["steps"].append({"id": "S2", "action": "wait", "expect_state": "dashboard", "retry": 0})
    case["assertions"][1]["at"] = "S2"
    monkeypatch.setattr(ReplayDevice, "launch", lambda *args: DeviceResult(
        "launch", True, False, "timeout", "synthetic launch timeout"))
    run = _run(condition_rig, case=case)
    assert run["steps"][1]["outcome"] == "not_run"
    assert _assertions(run)["A-fault"]["result"] == "not_run"
    assert run["verdict"]["verdict"] == "error"
    _coverage(run, unverified=("A-common", "A-fault"))


def test_product_failure_and_later_tool_error_keep_separate_signatures(condition_rig, monkeypatch):
    _, case, _ = condition_rig
    case["steps"].append({"id": "S2", "action": "tap", "target": "advance", "expect_state": "details", "retry": 0})
    monkeypatch.setattr(ReplayDevice, "tap", lambda *args: DeviceResult(
        "tap", True, False, "timeout", "synthetic tap timeout full evidence", raw="UNTRUNCATED-CONDITION-ERROR"))
    run = _run(condition_rig, case=case, enabled=True)
    verdict = run["verdict"]
    assert _assertions(run)["A-fault"]["result"] == "fail"
    assert verdict["verdict"] == "error" and verdict["attribution"] == "tool"
    assert verdict["product_verdict"] == "failed" and verdict["product_failed"] is True
    assert any("A-fault" in signature for signature in verdict["failure_signature"])
    serialized = json.dumps(verdict["execution"]["errors"], ensure_ascii=False)
    assert "synthetic tap timeout full evidence" in serialized and "UNTRUNCATED-CONDITION-ERROR" in serialized
    assert run["steps"][1]["final_obs"] in serialized
    _coverage(run, verified=("A-common", "A-fault"))


def test_conditional_rule_does_not_use_failed_tree_collection_as_false(condition_rig, monkeypatch):
    _, case, _ = condition_rig
    original = ReplayDevice.dump_tree

    def fail_after_launch(self, bundle, path):
        if self._in_app():
            return DeviceResult("dump_tree", True, False, "timeout", "synthetic condition tree timeout")
        return original(self, bundle, path)

    monkeypatch.setattr(ReplayDevice, "dump_tree", fail_after_launch)
    run = _run(condition_rig, case=case)
    assert run["verdict"]["verdict"] == "error"
    assert all(a["result"] not in ("pass", "not_applicable") for a in run["assertions"])
    assert "synthetic condition tree timeout" in json.dumps(run, ensure_ascii=False)
    _coverage(run, unverified=("A-common", "A-fault"))


def test_unconditional_legacy_asset_keeps_its_meaning_and_raw_run(condition_rig):
    ws, case, _ = condition_rig
    case.pop("conditions")
    case["assertions"][1].pop("guard")
    before = deepcopy(case)
    run = _run(condition_rig, case=case, markers=())
    assert case == before
    assert run["verdict"]["verdict"] == "passed"
    assert all(a["result"] == "pass" for a in run["assertions"])
    assert run["validation_level"] == "offline_replay"
    raw_path = Path(run["dir"]) / "run.json"
    raw = raw_path.read_bytes()
    assert read_json(raw_path)["verdict"] == run["verdict"]
    _coverage(run, verified=("A-common", "A-fault"))
    # 新运行不得就地改写第一次的 raw run。
    _run(condition_rig, case=case, markers=(), enabled=True)
    assert raw_path.read_bytes() == raw
    assert not (ws.root / "apps" / "motor_hm").exists()


