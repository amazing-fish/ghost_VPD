"""设备适配器。所有适配器实现同一组方法，每个动作返回 DeviceResult，不吞异常。

区分三层结果：
  sent        命令是否已发出（进程启动 / 回放接受）
  ok          执行器是否报告成功（exit code + 输出内容双重判断）
  业务状态    不在这里判断，由 execute.py 在动作后重新观察确认
"""
from __future__ import annotations

from ..outcomes import LAUNCHER, DeviceResult
from .harmony_hdc import list_hdc_targets


def list_online_devices(backend: str = "hdc"):
    """Return online serials for the given device backend, or None if unsupported/discovery failed."""
    if backend == "hdc":
        return list_hdc_targets()
    return None


def create_device(spec: str, state_path=None, pin_pad_layout=None):
    """spec: "hdc:<serial>" 真实 Harmony 设备；"replay:<world.json>" 离线回放替身。"""
    kind, _, arg = spec.partition(":")
    if kind == "hdc":
        from .harmony_hdc import HdcDevice
        return HdcDevice(arg or None, pin_pad_layout=pin_pad_layout)
    if kind == "replay":
        from .replay import ReplayDevice
        return ReplayDevice(arg, state_path=state_path)
    raise ValueError(f"不支持的设备描述: {spec}（v0.1 支持 hdc:<serial> / replay:<world.json>）")
