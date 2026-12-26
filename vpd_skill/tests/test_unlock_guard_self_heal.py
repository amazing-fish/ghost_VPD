"""Tests for automatic unlock-guard self-healing (device_unlocked and pin_changed)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from vpdtest.devices.replay import ReplayDevice
from vpdtest.observe import RunStore
from vpdtest.unlock import unlock_device, unlock_guard_path
from vpdtest.util import read_json, write_json


def _make_world(tmp_path: Path, name: str, *, locked: bool = True, pin: str = "246810") -> Path:
    world = tmp_path / f"{name}.json"
    write_json(world, {
        "bundle": "com.example.synthetic",
        "screen": [1320, 2848],
        "initial": {"locked": locked, "lock_pin": pin},
        "launch_screen": "home",
        "screens": {"home": {"root": {"t": "Column", "b": [0, 0, 1320, 2848]}}},
    })
    return world


def test_pin_rejected_stores_salted_digest_and_blocks_same_pin(ws, tmp_path, monkeypatch):
    world = _make_world(tmp_path, "same-pin", locked=True, pin="246810")
    dev = ws.device(f"replay:{world}")
    ws.config.update(unlock_secrets={dev.spec: "LOCK_PIN_TEST"}, secrets={"LOCK_PIN_TEST": "111111"})
    taps = []
    orig_tap = ReplayDevice.tap

    def counting_tap(self, *args):
        taps.append(args)
        return orig_tap(self, *args)

    monkeypatch.setattr(ReplayDevice, "tap", counting_tap)
    store = RunStore(ws.runs_dir, kind="unlock")

    first = unlock_device(ws, dev, store)
    guard = unlock_guard_path(ws.runs_dir, dev.spec)
    assert first["status"] == "pin_rejected" and first["action_required"] is True
    assert guard.exists()
    raw = guard.read_text(encoding="utf-8")
    data = json.loads(raw)
    assert data["status"] == "pin_rejected"
    assert isinstance(data["pin_salt"], str) and len(data["pin_salt"]) == 32
    assert isinstance(data["pin_digest"], str) and len(data["pin_digest"]) == 32
    assert "111111" not in raw and "246810" not in raw
    assert len(taps) == 6

    second = unlock_device(ws, dev, store)
    assert second["status"] == "pin_rejected" and second["action_required"] is True
    assert "手动解锁手机一次或修正锁屏密码后将自动恢复" in second["reason"]
    assert len(taps) == 6  # zero repeated PIN taps


def test_pin_changed_auto_clears_pin_rejected_guard_and_unlocks(ws, tmp_path):
    world = _make_world(tmp_path, "pin-change", locked=True, pin="246810")
    dev = ws.device(f"replay:{world}")
    ws.config.update(unlock_secrets={dev.spec: "LOCK_PIN_TEST"}, secrets={"LOCK_PIN_TEST": "999999"})
    store = RunStore(ws.runs_dir, kind="unlock")

    first = unlock_device(ws, dev, store)
    guard = unlock_guard_path(ws.runs_dir, dev.spec)
    assert first["status"] == "pin_rejected" and guard.exists()

    ws.config["secrets"]["LOCK_PIN_TEST"] = "246810"
    second = unlock_device(ws, dev, store)
    assert second["status"] == "unlocked" and second["method"] == "pin"
    assert second["action_required"] is False
    assert second["guard_auto_cleared"] == "pin_changed"
    assert not guard.exists()


@pytest.mark.parametrize("prior_status", ["pin_rejected", "indeterminate"])
def test_device_unlocked_auto_clears_stale_guard_and_allows_future_unlock(ws, tmp_path, prior_status):
    world = _make_world(tmp_path, f"manual-{prior_status}", locked=False, pin="246810")
    dev = ws.device(f"replay:{world}")
    ws.config.update(unlock_secrets={dev.spec: "LOCK_PIN_TEST"}, secrets={"LOCK_PIN_TEST": "246810"})
    guard = unlock_guard_path(ws.runs_dir, dev.spec)
    write_json(guard, {"ts": "2026-12-26T00:00:00Z", "device": dev.spec, "status": prior_status})
    store = RunStore(ws.runs_dir, kind="unlock")

    res = unlock_device(ws, dev, store)
    assert res["status"] == "unlocked" and res["method"] == "already"
    assert res["guard_auto_cleared"] == "device_unlocked"
    assert not guard.exists()

    # Re-lock device and confirm automatic unlock proceeds without manual --clear-guard
    dev.state["locked"] = True
    res2 = unlock_device(ws, dev, store)
    assert res2["status"] == "unlocked" and res2["method"] == "pin"
    assert not guard.exists()


def test_in_progress_not_cleared_by_unlocked_and_indeterminate_not_cleared_by_pin_change(ws, tmp_path):
    # in_progress must NOT be cleared when screen_locked is False
    open_world = _make_world(tmp_path, "inprog-open", locked=False, pin="246810")
    dev_open = ws.device(f"replay:{open_world}")
    ws.config.update(unlock_secrets={dev_open.spec: "LOCK_PIN_TEST"}, secrets={"LOCK_PIN_TEST": "246810"})
    guard_open = unlock_guard_path(ws.runs_dir, dev_open.spec)
    write_json(guard_open, {"ts": "2026-12-26T00:00:00Z", "device": dev_open.spec, "status": "in_progress"})
    store = RunStore(ws.runs_dir, kind="unlock")

    res_open = unlock_device(ws, dev_open, store)
    assert res_open["status"] == "unlocked" and "guard_auto_cleared" not in res_open
    assert guard_open.exists() and read_json(guard_open)["status"] == "in_progress"

    # indeterminate must NOT be cleared merely by changing PIN while still locked
    lock_world = _make_world(tmp_path, "indet-lock", locked=True, pin="246810")
    dev_lock = ws.device(f"replay:{lock_world}")
    ws.config["unlock_secrets"][dev_lock.spec] = "LOCK_PIN_TEST"
    guard_lock = unlock_guard_path(ws.runs_dir, dev_lock.spec)
    write_json(guard_lock, {"ts": "2026-12-26T00:00:00Z", "device": dev_lock.spec, "status": "indeterminate"})

    res_lock = unlock_device(ws, dev_lock, store)
    assert res_lock["status"] == "pin_rejected" and res_lock["action_required"] is True
    assert guard_lock.exists() and read_json(guard_lock)["status"] == "indeterminate"


@pytest.mark.parametrize("locked", [False, True])
def test_symlink_guard_is_rejected_on_auto_clear_paths(ws, tmp_path, locked):
    world = _make_world(tmp_path, f"sym-{locked}", locked=locked, pin="246810")
    dev = ws.device(f"replay:{world}")
    ws.config.update(unlock_secrets={dev.spec: "LOCK_PIN_TEST"}, secrets={"LOCK_PIN_TEST": "246810"})
    target = tmp_path / "outside.json"
    write_json(target, {"status": "pin_rejected", "pin_salt": "a" * 32, "pin_digest": "b" * 32})
    guard = unlock_guard_path(ws.runs_dir, dev.spec)
    try:
        guard.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    store = RunStore(ws.runs_dir, kind="unlock")

    with pytest.raises(ValueError, match="符号链接|junction"):
        unlock_device(ws, dev, store)
    assert target.exists()
