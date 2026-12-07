"""Issue #371: lock-screen fail-closed guard on read/wait, SessionMismatch hints, and session-budget scope clarity."""
from pathlib import Path
import json

import pytest
from test_goal_loop import _lab_world, cli

from vpdtest import workspace as workspace_mod
from vpdtest.cli import build_parser, main
from vpdtest.execute import Executor
from vpdtest.experience import ExperienceStore
from vpdtest.observe import RunStore
from vpdtest.util import read_json, write_json
from vpdtest.workspace import RunContext


def _world(tmp_path: Path, name: str, *, locked: bool = False, screen_on: bool = True) -> str:
    world_path = tmp_path / f"{name}.json"
    write_json(world_path, {
        "bundle": "com.yinwang.qiankunapp.hm",
        "ability": "EntryAbility",
        "screen": [1080, 2400],
        "initial": {
            "installed": True,
            "foreground": "com.yinwang.qiankunapp.hm",
            "locked": locked,
            "screen_on": screen_on,
        },
        "launch_screen": "home",
        "screens": {
            "home": {
                "root": {
                    "t": "Column",
                    "b": [0, 0, 1080, 2400],
                    "children": [
                        {"t": "Text", "text": "支持区域", "b": [40, 200, 320, 280]},
                        {"t": "Text", "text": "共 3 个", "b": [40, 300, 320, 380]},
                    ],
                }
            }
        },
    })
    return f"replay:{world_path}"


def _open_ctx(ws, spec: str, *, launched: bool = True):
    app = ws.app("qiankun_hm")
    store = RunStore(ws.runs_dir)
    dev = ws.device(spec, state_path=store.dir / "replay_state.json")
    if launched:
        dev.state["alive"] = True
        dev.state["stack"] = ["home"]
    ctx = RunContext(ws, app, dev, store, ExperienceStore(ws.root, app.id).overlay(), mode="agent")
    return dev, ctx


def _main(capsys, *argv):
    try:
        code = main(list(argv))
    except SystemExit as exc:
        code = exc.code
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else None


@pytest.mark.parametrize("locked,screen_on", [(True, True), (False, False)])
def test_b7_read_fails_closed_when_screen_locked_or_off(ws, tmp_path, locked, screen_on):
    spec = _world(tmp_path, f"locked_{locked}_{screen_on}", locked=locked, screen_on=screen_on)
    _, ctx = _open_ctx(ws, spec)
    res = Executor(ctx).run_step({
        "id": "R1",
        "action": "read",
        "retry": 0,
        "read_scope": "page",
        "measure": "text",
        "pattern": "支持区域",
    }, "session")
    att = res["attempts"][0]
    assert res["outcome"] == "blocked"
    assert res["attribution"] == "environment"
    assert att["status"] == "screen_locked"
    assert att["operation_condition"] == {"screen_locked": True}
    assert att["state_check"]["stage"] == "read_precheck"
    assert "obs_before" not in att
    assert "measurement" not in att


def test_b7_wait_fails_closed_on_precheck_lock_and_mid_wait_lock(ws, tmp_path):
    locked_spec = _world(tmp_path, "wait_pre_locked", locked=True, screen_on=True)
    _, locked_ctx = _open_ctx(ws, locked_spec)
    zero_res = Executor(locked_ctx).run_step({"id": "W0", "action": "wait", "duration_s": 0, "retry": 0}, "session")
    zero_att = zero_res["attempts"][0]
    assert zero_res["outcome"] == "blocked"
    assert zero_att["status"] == "screen_locked"
    assert zero_att["operation_condition"] == {"screen_locked": True}
    assert zero_att["state_check"]["stage"] == "wait_precheck"
    assert "obs_before" not in zero_att

    spec = _world(tmp_path, "wait_mid_lock", locked=False, screen_on=True)
    dev, ctx = _open_ctx(ws, spec)
    slept = []

    def lock_during_wait(sec: float):
        slept.append(sec)
        dev.state["locked"] = True

    ctx.sleep = lock_during_wait
    timed_res = Executor(ctx).run_step({"id": "W1", "action": "wait", "duration_s": 1, "retry": 0}, "session")
    timed_att = timed_res["attempts"][0]
    assert slept and timed_att["waited_s"] == 1.0
    assert timed_res["outcome"] == "blocked"
    assert timed_res["attribution"] == "environment"
    assert timed_att["status"] == "screen_locked"
    assert timed_att["state_check"]["stage"] == "screen_locked_after_wait"
    assert timed_att["operation_condition"]["screen_locked"] is True
    assert timed_att["operation_condition"]["screen_locked_after_wait"] is True
    assert "post" not in timed_att


@pytest.mark.parametrize("expect_text,expected_post_status", [
    ("支持区域", "ok"),
    ("不存在的页面文本", "postcondition_not_met"),
])
def test_b7_wait_zero_duration_post_poll_fails_closed_when_locked_mid_poll(ws, tmp_path, expect_text, expected_post_status):
    spec = _world(tmp_path, f"wait_zero_mid_poll_lock_{expected_post_status}", locked=False, screen_on=True)
    dev, ctx = _open_ctx(ws, spec)
    orig_observe = ctx.observe

    def lock_during_after_poll(label: str, *args, **kwargs):
        obs, tree = orig_observe(label, *args, **kwargs)
        if label.endswith(":after"):
            dev.state["locked"] = True
        return obs, tree

    ctx.observe = lock_during_after_poll
    res = Executor(ctx).run_step({
        "id": "W0_POLL",
        "action": "wait",
        "duration_s": 0,
        "timeout_s": 0.1,
        "expect_text": expect_text,
        "retry": 0,
    }, "session")
    att = res["attempts"][0]
    assert res["outcome"] == "blocked"
    assert res["attribution"] == "environment"
    assert att["status"] == "screen_locked"
    assert att["state_check"]["stage"] == "screen_locked_after_wait"
    assert att["operation_condition"]["screen_locked"] is True
    assert att["operation_condition"]["screen_locked_after_wait"] is True
    assert att["post"]["status"] == expected_post_status and att["obs_after"] == att["post"]["obs_id"]


def test_b7_read_fails_closed_as_state_indeterminate_on_screen_query_error(ws, tmp_path):
    spec = _world(tmp_path, "query_err", locked=False, screen_on=True)
    dev, ctx = _open_ctx(ws, spec)
    dev.screen_locked = lambda: None
    dev.screen_query_error = {"error_class": "timeout", "error": "power shell query timeout"}
    res = Executor(ctx).run_step({"id": "R2", "action": "read", "retry": 0, "read_scope": "page"}, "session")
    att = res["attempts"][0]
    assert res["outcome"] == "error"
    assert att["status"] == "state_indeterminate"
    assert att["error_class"] == "state_query_failed"
    assert att["operation_condition"] == {"screen_locked": None}
    assert att["execution_error"]["stage"] == "read_precheck"
    assert att["execution_error"]["error_class"] == "timeout"


def test_b7_unlocked_read_wait_and_safety_wait_record_condition(ws, tmp_path):
    spec = _world(tmp_path, "unlocked_ok", locked=False, screen_on=True)
    _, ctx = _open_ctx(ws, spec)
    ctx.sleep = lambda _sec: None
    read_res = Executor(ctx).run_step({
        "id": "R_OK",
        "action": "read",
        "retry": 0,
        "read_scope": "page",
        "measure": "navigation",
        "pattern": "支持区域",
    }, "session")
    assert read_res["outcome"] == "passed"
    assert read_res["attempts"][0]["operation_condition"] == {"screen_locked": False}

    wait_res = Executor(ctx).run_step({"id": "W_OK", "action": "wait", "duration_s": 1, "retry": 0}, "session")
    assert wait_res["outcome"] == "passed"
    assert wait_res["attempts"][0]["operation_condition"] == {
        "screen_locked": False,
        "screen_locked_after_wait": False,
    }

    locked_spec = _world(tmp_path, "safety_locked", locked=True, screen_on=True)
    _, safety_ctx = _open_ctx(ws, locked_spec)
    safety_ctx.sleep = lambda _sec: None
    safety_res = Executor(safety_ctx).run_step(
        {"id": "W_SAFE", "action": "wait", "duration_s": 1, "retry": 0, "_safety": True},
        "session",
    )
    assert safety_res["outcome"] == "passed"


def test_b6_session_mismatch_surfaces_bound_device_and_default_config_hint(ws, capsys, monkeypatch):
    cli(ws, "act", "launch", "--app", "qiankun_hm", "--session", "qk-b6", "--device", "replay:qiankun_hm_ready.json")
    monkeypatch.setattr(
        workspace_mod,
        "load_config",
        lambda: {"device": "replay:qiankun_hm_base.json", "unlock_secrets": {}},
    )
    code, out = _main(capsys, "--workspace", str(ws.root), "act", "wait", "--duration", "0", "--session", "qk-b6")
    assert code == 3 and out["error"] == "SessionMismatch"
    assert "--device replay:" in out["message"] and "qiankun_hm_ready.json" in out["message"]
    assert "config.local.json" in out["message"]
    assert "qiankun_hm_base.json" in out["message"]

    monkeypatch.setattr(workspace_mod, "load_config", lambda: {"unlock_secrets": {}})
    with pytest.raises(ValueError, match="未指定设备"):
        cli(ws, "act", "wait", "--duration", "0", "--session", "qk-b6")


def test_b3_budget_meta_and_cli_help_clarify_act_vs_run_isolation(ws, tmp_path):
    device = _lab_world(tmp_path)
    out = cli(ws, "act", "wait", "--duration", "0", "--app", "motor_hm", "--device", device, "--session", "b3-sess")
    assert out["budget"] == {"used": 0, "max": 60, "remaining": 60}
    assert out["budget_meta"]["scope"] == "session"
    assert out["budget_meta"]["session"] == "session-b3-sess"
    assert "--session" in out["budget_meta"]["reset_hint"]
    assert "vpdtest run" in out["budget_meta"]["reset_hint"]

    parser = build_parser()
    subparsers = next(a for a in parser._actions if getattr(a, "choices", None) and "act" in a.choices)
    act_help = next(item.help for item in subparsers._choices_actions if item.dest == "act")
    run_help = next(item.help for item in subparsers._choices_actions if item.dest == "run")
    assert "--session" in act_help
    assert "独立动作预算" in run_help and "act --session" in run_help
