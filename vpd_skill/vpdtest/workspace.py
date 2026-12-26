"""工作区：定位 data/ 下的 policy、APP 描述、知识、用例、经验，以及 runs/ 输出目录。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from . import unlock as _unlock
from .conditions import definitions as condition_definitions
from .devices import create_device, list_online_devices
from .dispatch import Dispatcher
from .observe import Observer
from .policy import Policy
from .safety import MotionGuard
from .states import StateModel
from .sysdialog import load_dialogs
from .util import SKILL_ROOT, read_json, validate_stable_id


def load_config() -> dict:
    cfg = read_json(SKILL_ROOT / "config.example.json", {})
    cfg.update(read_json(SKILL_ROOT / "config.local.json", {}))
    return cfg


class App:
    def __init__(self, root: Path, app_id: str):
        self.id = app_id
        self.dir = root / "apps" / app_id
        if not self.dir.exists():
            raise ValueError(f"未知 APP: {app_id}（{self.dir} 不存在）")
        self.meta = read_json(self.dir / "app.json")
        self.bundle, self.ability = self.meta["bundle"], self.meta["ability"]
        self.targets = read_json(self.dir / "targets.json")["targets"]
        self.states = StateModel(read_json(self.dir / "states.json"), self.bundle, self.targets)
        self.flows = read_json(self.dir / "flows.json", {"flows": {}})["flows"]

    def target(self, ref) -> tuple:
        if isinstance(ref, dict):
            return f"inline:{ref.get('label', '?')}", ref
        if ref not in self.targets:
            raise ValueError(f"targets.json 中没有目标 {ref}")
        return ref, self.targets[ref]


class Workspace:
    def __init__(self, root: Optional[str] = None, *, load_local_config: bool = True):
        self.root = Path(root or os.environ.get("VPD_WORKSPACE") or SKILL_ROOT / "data").resolve()
        self.runs_dir = self.root.parent / "runs"
        # Offline evidence inspection has no device/configuration requirements.
        # Keep its CLI path from even loading a local configuration with secrets.
        self.config = load_config() if load_local_config else {}

    def policy(self) -> Policy:
        return Policy(read_json(self.root / "policy.json"))

    def layout_config(self) -> dict:
        return read_json(self.root / "layout.json", {})

    def app(self, app_id: str) -> App:
        return App(self.root, app_id)

    def case_path(self, case_id: str) -> Path:
        validate_stable_id(case_id, error_message="用例 ID 不能是路径，须为字母/数字开头的稳定 ID")
        return self.root / "cases" / f"{case_id}.json"

    def load_case(self, case_id: str) -> dict:
        return read_json(self.case_path(case_id))

    def load_suite(self, suite_id: str) -> dict:
        validate_stable_id(suite_id, error_message="套件 ID 不能是路径，须为字母/数字开头的稳定 ID")
        return read_json(self.root / "suites" / f"{suite_id}.json")

    def resolve_world(self, arg: str) -> Path:
        for p in (Path(arg), SKILL_ROOT / "fixtures" / "worlds" / arg, self.root.parent / "fixtures" / "worlds" / arg):
            if p.exists():
                return p.resolve()
        raise ValueError(f"找不到回放 world: {arg}")

    def resolve_device_spec(self, spec: Optional[str]) -> tuple[str, Optional[dict]]:
        requested = spec if spec is not None else self.config.get("device")
        source = "cli" if spec is not None else ("config" if requested else "auto")
        if isinstance(requested, str) and requested and not requested.startswith("hdc:"):
            return requested, None
        if requested == "hdc:":
            return "hdc:", None
        online = list_online_devices("hdc")
        if not requested:
            if online is not None and len(online) == 1:
                resolved = f"hdc:{online[0]}"
                return resolved, {
                    "requested": None,
                    "source": source,
                    "resolved": resolved,
                    "reason": "sole_online_device",
                    "online_targets": list(online),
                }
            if online is not None and len(online) > 1:
                choices = ", ".join(f"hdc:{s}" for s in online)
                raise ValueError(f"未指定设备：检测到多台在线设备（{choices}），请用 --device 明确指定")
            raise ValueError("未指定设备：--device hdc:<serial> 或 replay:<world.json>")
        req_serial = requested.split(":", 1)[1].strip()
        if req_serial and online is not None and req_serial not in online and len(online) == 1:
            resolved = f"hdc:{online[0]}"
            return resolved, {
                "requested": requested,
                "source": source,
                "resolved": resolved,
                "reason": "requested_offline_sole_online_fallback",
                "online_targets": list(online),
            }
        return requested, None

    def device(self, spec: Optional[str], state_path=None):
        resolved, switch = self.resolve_device_spec(spec)
        layouts = self.config.get("unlock_pin_layouts")
        layout = (layouts.get(resolved) if isinstance(layouts, dict) and resolved.startswith("hdc:")
                  and resolved.split(":", 1)[1].strip() else None)
        if resolved.startswith("replay:"):
            resolved = "replay:" + str(self.resolve_world(resolved.split(":", 1)[1]))
        dev = create_device(resolved, state_path=state_path, pin_pad_layout=layout)
        if switch is not None:
            dev.device_switch = switch
        return dev


def _observation_breaks_account_session(obs: dict, bundle: str) -> bool:
    page = obs.get("page") or {}
    has_anomaly = any(isinstance(i, dict) and i.get("class") == "anomaly"
                      for i in (page.get("interrupts") or []))
    return (obs.get("foreground") != bundle or obs.get("process_alive") is not True
            or obs.get("fresh") is not True or page.get("state") == "out_of_app" or has_anomaly)


class RunContext:
    """一次运行共享的上下文：设备、APP、policy、观测器、经验 overlay 与动作预算。"""

    def __init__(self, ws: Workspace, app: App, device, store, overlay, mode: str = "regression",
                 display: Optional[dict] = None, policy=None, layout_cfg=None, dialogs=None):
        self.ws, self.app, self.device, self.store, self.overlay, self.mode = ws, app, device, store, overlay, mode
        self.facts = {}  # Runner 在实测 preflight 后绑定；--env 声明不成为条件证据
        self.conditions = condition_definitions({}, app)
        if not isinstance(self.conditions, dict):
            raise ValueError("conditions 须为命名条件定义对象")  # noqa: TRY004 - invalid asset
        self.read_case = None  # Runner声明的顶层read来源/消费者；不从旧run加载
        self.read_inputs = {}  # 本次选中输入的只解析一次结果
        self.read_target_params = {}  # 本次选中步骤 target_params 的只解析一次结果
        self.step_results = {}  # 完整步骤 ID → 本次执行结果，供 when 引用已执行的来源
        self.policy = policy or ws.policy()
        self.unlock_fn = lambda *a, **kw: _unlock.unlock_device(*a, **kw)
        self.dispatcher = Dispatcher(device, store, self, unlock_fn=self.unlock_fn)
        self.observer = Observer(device, app.bundle, self.policy, app.states, store,
                                 ws.layout_config() if layout_cfg is None else layout_cfg, display,
                                 dialogs=load_dialogs(ws.root) if dialogs is None else dialogs,
                                 evidence_context=self._evidence_context, app_id=app.id)
        self.params = None        # 用例参数（含密钥引用），由 runner 设置
        self.authorized = self.policy.effective_grants(set())  # 任务许可；gated/supervised 仍需显式授予
        self.supervisor = None    # 在场监护人（supervised 类授权的前提），记入证据
        self.seed = store.run_id  # 随机动作的默认种子，记入证据以便复现
        self.actions = 0
        self.account_epoch = 0
        self._account_epoch_obs_id = None
        self.safety_hold = None  # 本运行停止未确认后的暂停记录；不自动解除
        self.last_obs, self.last_tree = None, None
        self._virtual_s = 0.0     # 回放设备不真等待：等待/监视时长累加到虚拟时钟，保证离线可复现
        self.motion = MotionGuard(None, self.clock, store)

    def _advance_account_epoch(self, obs: dict) -> None:
        obs_id = obs.get("obs_id")
        if obs_id is not None and obs_id == self._account_epoch_obs_id:
            return
        if obs_id is not None:
            self._account_epoch_obs_id = obs_id
        if _observation_breaks_account_session(obs, self.app.bundle):
            self.account_epoch += 1

    def _evidence_context(self, obs: Optional[dict] = None) -> dict:
        if obs is not None:
            self._advance_account_epoch(obs)
        return {"action_epoch": self.actions, "account_epoch": self.account_epoch,
                "clock_s": self.clock(), "scope": {"app": self.app.id, "app_version": self.facts.get("app_version")}}

    def clock(self) -> float:
        import time
        return time.monotonic() + self._virtual_s

    def sleep(self, seconds: float) -> None:
        import time
        if seconds <= 0:
            return
        if self.device.poll_interval > 0:
            time.sleep(seconds)
        else:
            self._virtual_s += seconds

    def observe(self, label: str = "", screenshot: bool = True, *, deadline=None) -> tuple:
        obs, tree = self.observer.observe(label, screenshot, **({"deadline": deadline} if deadline is not None else {}))
        self.last_obs, self.last_tree = obs, tree
        self._advance_account_epoch(obs)
        self.motion.on_observation(obs)
        capture = getattr(self, "transient_capture", None)
        if capture is not None:
            capture.observation(obs, tree)
        return obs, tree
