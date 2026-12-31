"""Shared runtime primitives for L2/L3 atomic capabilities and declarative capability specs.

Centralizes observation/classification, challenge & benign-dialog interception,
unlock/launch convergence, bounded poll loops, bounded edge-to-edge scrolling,
and declarative capability metadata so atomic capabilities (login, switch-vehicle,
enter-vpd, future P1 capabilities) and Executor preconditions share one contract.

Layer rule: this module sits below `execute`/`runner`/`cases`/`verdict` and may
only import standard library + lower/sibling foundation modules (`experience`,
`locate`, `observe`, `outcomes`, `unlock`, `workspace`).
"""
from __future__ import annotations

import math
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from .experience import ExperienceStore
from .locate import resolve
from .observe import RunStore
from .outcomes import error_attribution, usable_tree
from .unlock import unlock_device
from .util import SKILL_ROOT, read_json, resolve_secret_value
from .workspace import RunContext

SECRET_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
VIN_TAIL_RE = re.compile(r"^[A-Za-z0-9]{1,6}$")
_PARAM_PLACEHOLDER_RE = re.compile(r"^\$\{(?:var|param):([A-Za-z0-9_.-]+)\}$")

LOGGED_OUT_KINDS = frozenset({"logged_out_my", "account_select", "one_click", "method_select", "password_form"})
FATAL_DISPATCH_STATUSES = frozenset({"budget_exhausted", "motion_timeout", "safety_hold"})

CAPABILITY_SPECS: dict[str, dict] = {
    "logged_in": {
        "required_params": (),
        "allowed_params": ("account_secret", "password_secret", "timeout_s"),
        "max_timeout_s": 60.0,
        "success_statuses": frozenset({"logged_in"}),
    },
    "vehicle_vin": {
        "required_params": ("vin_tail",),
        "allowed_params": ("vin_tail", "timeout_s"),
        "max_timeout_s": 60.0,
        "success_statuses": frozenset({"switched"}),
    },
    "vpd_ready": {
        "required_params": (),
        "allowed_params": ("vin_tail", "auto_login", "ensure_home", "cold_start", "account_secret", "password_secret", "timeout_s"),
        "max_timeout_s": 120.0,
        "success_statuses": frozenset({"ready"}),
    },
    "search_spot": {
        "required_params": ("query",),
        "allowed_params": ("query", "mode", "expect_park", "vin_tail", "timeout_s"),
        "max_timeout_s": 60.0,
        "success_statuses": frozenset({"found"}),
    },
    "start_plan": {
        "required_params": (),
        "allowed_params": ("mode", "query", "vin_tail", "timeout_s"),
        "max_timeout_s": 90.0,
        "success_statuses": frozenset({"planned"}),
    },
}


@lru_cache(maxsize=8)
def _load_policy_account_state_patterns(policy_path_str: str, mtime_ns: int) -> tuple[re.Pattern[str], ...]:
    del mtime_ns
    data = read_json(Path(policy_path_str), {})
    return tuple(
        re.compile(c["pattern"])
        for c in (data.get("confirmation_contexts") or [])
        if isinstance(c, dict) and c.get("class") == "account_state" and isinstance(c.get("pattern"), str)
    )


def _account_state_confirm_patterns(app) -> tuple[re.Pattern[str], ...]:
    app_dir = getattr(app, "dir", None)
    path = (app_dir.parent.parent / "policy.json") if isinstance(app_dir, Path) else (SKILL_ROOT / "data" / "policy.json")
    if not path.is_file():
        path = SKILL_ROOT / "data" / "policy.json"
    return _load_policy_account_state_patterns(str(path), path.stat().st_mtime_ns) if path.is_file() else ()


def _app_capability_registry() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in sorted((SKILL_ROOT / "data" / "apps").glob("*/app.json")):
        meta = read_json(p, {})
        out[meta.get("id") or p.parent.name] = meta.get("capabilities") or {}
    return out


def _capability_targets(cap_name: str, *, owner_cap: Optional[str] = None, app=None) -> tuple[str, ...]:
    if app is not None:
        return tuple(((app.meta.get("capabilities") or {}).get("targets") or {}).get(cap_name) or ())
    refs: list[str] = []
    for cfg in _app_capability_registry().values():
        if owner_cap is not None and owner_cap not in (cfg.get("supported") or ()):
            continue
        refs.extend((cfg.get("targets") or {}).get(cap_name) or ())
    return tuple(dict.fromkeys(refs))

_STEP_META_KEYS = frozenset({
    "id", "action", "desc", "critical", "oracle_refs", "when", "retry",
    "_safety", "_condition_guards", "_condition_bindings", "_selected_condition",
    "_flow_params", "_flow_raw", "_lint_cycle",
})


def validate_secret_key(name: Optional[str], default: str, flag: str) -> str:
    key = default if name is None else str(name)
    if not SECRET_KEY_RE.fullmatch(key):
        raise ValueError(f"{flag} 只接受环境变量/secrets 键名（大写字母、数字、下划线，如 {default}），不接受明文凭据")
    return key


def validate_vin_tail(vin_tail: Optional[str]) -> str:
    val = "" if vin_tail is None else str(vin_tail).strip()
    if not VIN_TAIL_RE.fullmatch(val):
        raise ValueError("--vin-tail 须为 1-6 位字母数字车架号尾号（例如 000228）")
    return val


def _is_valid_bounded_number(val, *, max_s: float) -> bool:
    if not isinstance(val, (int, float)) or isinstance(val, bool):
        return False
    if isinstance(val, float) and not math.isfinite(val):
        return False
    return 0 < val <= max_s


def validate_timeout(timeout_s: float, *, max_s: float) -> float:
    if not _is_valid_bounded_number(timeout_s, max_s=max_s):
        raise ValueError(f"timeout_s 须为 (0, {int(max_s)}] 秒内的有限数字")
    return float(timeout_s)


def resolve_secret(ws, key: str) -> Optional[str]:
    return resolve_secret_value(ws.config.get("secrets"), key)


def needs_human(rec: dict) -> bool:
    return bool(rec.get("action_required")) or rec.get("status") == "state_indeterminate"


def handoff_extra(src: Optional[dict]) -> Optional[dict]:
    """Forward structured halt/handoff keys from a dispatch record or nested capability result."""
    if not isinstance(src, dict):
        return None
    out = {k: src[k] for k in ("handoff_code", "trigger_status", "error_class", "execution_error") if src.get(k)}
    if not out.get("trigger_status") and src.get("status"):
        out["trigger_status"] = src["status"]
    return out or None


def visible_texts(tree) -> set[str]:
    if tree is None or tree.status != "ok":
        return set()
    out = set()
    for n in tree.nodes:
        t = (n.text or "").strip()
        if t and tree.visible_rect(n) and tree.visible_lineage(n):
            out.add(t)
    return out


def resolve_target(app, target_ref, tree, obs) -> tuple[str, dict, dict]:
    tid, target = app.target(target_ref)
    loc = resolve(tid, target, tree, None, app.dir, layout=obs.get("layout"))
    return tid, target, loc


def hit_node(tree, loc):
    if tree is None or tree.status != "ok" or loc.get("status") != "found":
        return None
    hit = next((a.get("node") for a in loc.get("attempts", []) if a.get("status") == "found" and a.get("node")), None)
    if hit is not None and 0 <= hit["idx"] < len(tree.nodes):
        return tree.nodes[hit["idx"]]
    return tree.node_at(*loc["point"]) if loc.get("point") else None


def read_target_text(app, target_ref: str, tree, obs) -> Optional[str]:
    if tree is None or tree.status != "ok" or target_ref not in app.targets:
        return None
    _, _, loc = resolve_target(app, target_ref, tree, obs)
    if loc.get("status") != "found":
        return None
    node = hit_node(tree, loc)
    if node is None:
        return None
    if (node.text or "").strip():
        return node.text.strip()
    texts = [t.strip() for t in tree.subtree_texts(node) if (t or "").strip()]
    return texts[0] if texts else None


_CARD_STOP_TYPES = frozenset({"List", "Grid", "Scroll", "Swiper", "WaterFlow"})


def row_card_texts(tree, hit_node_obj) -> tuple[str, ...]:
    if tree is None or hit_node_obj is None:
        return ()
    anc = [hit_node_obj, *tree.ancestors(hit_node_obj)]
    holder = next((n for n in anc if n.type == "ListItem"), None)
    if holder is None:
        for idx, n in enumerate(anc):
            if n.type in _CARD_STOP_TYPES:
                holder = anc[idx - 1] if idx > 0 else hit_node_obj
                break
            if n.clickable and n.parent is not None:
                holder = n
                break
    holder = holder or hit_node_obj
    texts = tuple(t.strip() for t in tree.subtree_texts(holder) if (t or "").strip())
    return texts or ((hit_node_obj.text or "").strip(),)


def swipe_points(tree, observer, direction: str = "up") -> Optional[tuple[int, int, int, int]]:
    rect = None
    if tree is not None and tree.status == "ok":
        sc = tree.scroll_container(None)
        rect = tree.visible_rect(sc) if sc is not None else tree.window_rect()
    if not rect:
        rect = getattr(observer, "last_window", None)
    if not rect or rect[2] <= rect[0] or rect[3] <= rect[1]:
        return None
    x = (rect[0] + rect[2]) // 2
    top = rect[1] + int((rect[3] - rect[1]) * 0.25)
    bottom = rect[1] + int((rect[3] - rect[1]) * 0.75)
    y1, y2 = (bottom, top) if direction == "up" else (top, bottom)
    return x, y1, x, y2


CHALLENGE_HALT_STATUSES = (
    "sms_required",
    "safe_code_required",
    "login_authorize_required",
    "verification_code_required",
)


def _redact_cover_clue(raw_texts: list[str]) -> str:
    """Summarize overlay texts while redacting verification codes, phone numbers, and emails."""
    cleaned = []
    for t in raw_texts[:4]:
        s = re.sub(r"\S+@\S+", "<redacted>", t)
        s = re.sub(r"\d{4,}", "***", s)
        cleaned.append(s)
    return " / ".join(cleaned)[:120]


def classify_challenge_texts(texts: set[str]) -> Optional[str]:
    """Identify human-intervention login/security challenges from bundle or system-dialog texts."""
    if not texts:
        return None
    if "请输入安全码" in texts:
        return "safe_code"
    if "在您的设备上输入此验证码以登录。" in texts:
        return "code_confirm"
    if any("是否允许华为账号" in t for t in texts) and {"不允许", "允许"} <= texts:
        return "login_authorize"
    if ("需要验证您的身份" in texts or "身份验证" in texts or "输入验证码" in texts
            or any(t.startswith(("验证码已发至", "验证码已发送至")) for t in texts)):
        return "sms_verify"
    return None


def classify_app_screen(app, obs, tree) -> tuple[str, Optional[dict]]:
    if obs.get("foreground") != app.bundle:
        return "out_of_app", None
    if tree is None or tree.status != "ok":
        return "unobservable", None
    texts = visible_texts(tree)
    challenge = classify_challenge_texts(texts)
    if challenge is not None:
        return challenge, None
    for intr in (obs.get("page") or {}).get("interrupts") or []:
        iid = intr.get("id") if isinstance(intr, dict) else intr
        spec = app.states.interrupts.get(iid) if isinstance(iid, str) else None
        if isinstance(spec, dict) and spec.get("class") == "anomaly":
            return "anomaly_dialog", {"name": iid, "desc": spec.get("desc", iid)}
        if isinstance(spec, dict) and spec.get("class") == "benign" and spec.get("review") == "reviewed" and spec.get("dismiss_text"):
            return "benign_dialog", {"name": iid, "dismiss_text": spec["dismiss_text"]}
    cfg = (getattr(app.states, "data", None) or {}).get("screen_classifier") or {}
    kick_target = cfg.get("kick_confirm_target")
    if (kick_target and kick_target in app.targets
            and any(p.fullmatch(t) for p in _account_state_confirm_patterns(app) for t in texts)
            and resolve_target(app, kick_target, tree, obs)[2].get("status") == "found"):
        return "kick_confirm", None
    acct_sel = cfg.get("account_select_texts") or ()
    if acct_sel and (texts & set(acct_sel)):
        return "account_select", None
    pwd_target = cfg.get("pwd_input_target")
    if pwd_target and pwd_target in app.targets and resolve_target(app, pwd_target, tree, obs)[2].get("status") == "found":
        return "password_form", None
    if "密码登录" in texts:
        return "method_select", None
    if "其他登录方式" in texts:
        return "one_click", None
    if texts & set(cfg.get("logged_out_texts") or ()):
        return "logged_out_my", None
    if texts & set(cfg.get("login_block_texts") or ()):
        return ("one_click" if "本机号码一键登录" in texts else "logged_out_my"), None
    state = (obs.get("page") or {}).get("state")
    if state in set(cfg.get("logged_in_states") or ()):
        return "logged_in", None
    if any(t in texts for t in (cfg.get("logged_in_any_texts") or ())) or any(
            set(g) <= texts for g in (cfg.get("logged_in_all_text_groups") or ())):
        return "logged_in", None
    if state in set(cfg.get("landing_states") or ()):
        return "landing_tab", None
    return "unknown", None


classify_qiankun_screen = classify_app_screen
classify_motor_screen = classify_app_screen


def normalize_capability_spec(entry) -> Optional[dict]:
    """Normalize a capability precondition or step declaration without mutating input."""
    if isinstance(entry, str):
        name = entry.strip()
        return {"capability": name} if name else None
    if isinstance(entry, dict):
        if "action" in entry and entry.get("action") == "capability":
            return {k: v for k, v in entry.items() if k not in _STEP_META_KEYS}
        return dict(entry)
    return None


def validate_capability_spec(entry, app_id: str, field: str) -> list[dict]:
    """Validate a capability precondition or action=capability step declaration."""
    spec = normalize_capability_spec(entry)
    if spec is None:
        return [{"field": field, "problem": "能力声明须为非空能力名字符串或对象"}]
    cap = spec.get("capability")
    if not isinstance(cap, str) or cap not in CAPABILITY_SPECS:
        return [{"field": field, "problem": f"未知原子能力 {cap!r}，当前支持 {sorted(CAPABILITY_SPECS)}"}]
    meta = CAPABILITY_SPECS[cap]
    supported_apps = sorted(aid for aid, cfg in _app_capability_registry().items() if cap in (cfg.get("supported") or ()))
    issues = []
    if app_id not in supported_apps:
        issues.append({"field": field, "problem": f"原子能力 {cap} 当前仅支持 {supported_apps}，不支持 {app_id}"})
    unknown_keys = sorted(set(spec) - {"capability"} - set(meta["allowed_params"]))
    if unknown_keys:
        issues.append({"field": field, "problem": f"原子能力 {cap} 不支持参数 {unknown_keys}"})
    for req in meta["required_params"]:
        if req not in spec or spec[req] in (None, ""):
            issues.append({"field": f"{field}.{req}", "problem": f"原子能力 {cap} 缺少必需参数 {req}"})
    if "vin_tail" in spec and spec["vin_tail"] is not None:
        raw_vin = str(spec["vin_tail"]).strip()
        if not (_PARAM_PLACEHOLDER_RE.fullmatch(raw_vin) or VIN_TAIL_RE.fullmatch(raw_vin)):
            issues.append({"field": f"{field}.vin_tail", "problem": "vin_tail 须为 1-6 位字母数字或 ${var:x}/${param:x} 引用"})
    for key_field in ("account_secret", "password_secret"):
        if key_field in spec and spec[key_field] is not None:
            val = spec[key_field]
            if not isinstance(val, str) or not SECRET_KEY_RE.fullmatch(val):
                issues.append({"field": f"{field}.{key_field}",
                               "problem": f"{key_field} 只接受大写字母/数字/下划线键名，不接受明文凭据"})
    if "query" in spec and spec["query"] is not None:
        q = str(spec["query"])
        if not q or any(ch.isspace() for ch in q):
            issues.append({"field": f"{field}.query", "problem": "query 须为非空且不含空白字符的字符串"})
    if cap == "search_spot" and "mode" in spec and spec["mode"] not in ("name", "code"):
        issues.append({"field": f"{field}.mode", "problem": "search_spot mode 须为 name 或 code"})
    if cap == "start_plan":
        mode_val = spec.get("mode", "default_spot")
        if mode_val not in ("default_spot", "search"):
            issues.append({"field": f"{field}.mode", "problem": "start_plan mode 须为 default_spot 或 search"})
        elif mode_val == "search" and not spec.get("query"):
            issues.append({"field": f"{field}.query", "problem": "start_plan mode=search 时必须提供 query"})
    if "auto_login" in spec and type(spec["auto_login"]) is not bool:
        issues.append({"field": f"{field}.auto_login", "problem": "auto_login 须为布尔值"})
    if "ensure_home" in spec and type(spec["ensure_home"]) is not bool:
        issues.append({"field": f"{field}.ensure_home", "problem": "ensure_home 须为布尔值"})
    if "cold_start" in spec and type(spec["cold_start"]) is not bool:
        issues.append({"field": f"{field}.cold_start", "problem": "cold_start 须为布尔值"})
    if "timeout_s" in spec:
        ts = spec["timeout_s"]
        if not _is_valid_bounded_number(ts, max_s=meta["max_timeout_s"]):
            issues.append({"field": f"{field}.timeout_s",
                           "problem": f"timeout_s 须为 (0, {int(meta['max_timeout_s'])}] 秒内的有限数字"})
    return issues


def capability_required_authorizations(spec: dict) -> tuple[str, ...]:
    """Return all side-effect authorizations required by a normalized capability spec."""
    cap = spec.get("capability")
    if cap == "logged_in":
        return ()
    if cap == "vehicle_vin":
        return ("vehicle_selection",)
    if cap == "search_spot":
        effects = ["vpd_entry"]
        if spec.get("vin_tail") not in (None, ""):
            effects.append("vehicle_selection")
        return tuple(effects)
    if cap == "start_plan":
        effects = ["vpd_entry", "route_planning"]
        if spec.get("vin_tail") not in (None, ""):
            effects.append("vehicle_selection")
        return tuple(effects)
    if cap == "vpd_ready":
        effects = ["vpd_entry"]
        if spec.get("vin_tail") not in (None, ""):
            effects.append("vehicle_selection")
        return tuple(effects)
    return ()


def capability_target_refs(spec: dict, app=None) -> tuple[str, ...]:
    """Return all app.targets IDs resolved by a normalized capability spec."""
    cap = spec.get("capability")
    if cap not in CAPABILITY_SPECS:
        return ()
    if cap == "logged_in":
        return ()  # Validated dynamically per app profile in login.py
    refs: list[str] = list(_capability_targets(cap, owner_cap=cap, app=app))
    if cap == "search_spot":
        refs.extend(_capability_targets("vpd_ready", owner_cap=cap, app=app))
        if spec.get("vin_tail") not in (None, ""):
            refs.extend(_capability_targets("vehicle_vin", owner_cap=cap, app=app))
    elif cap == "start_plan":
        refs.extend(_capability_targets("vpd_ready", owner_cap=cap, app=app))
        if spec.get("mode") == "search":
            refs.extend(_capability_targets("search_spot", owner_cap=cap, app=app))
        if spec.get("vin_tail") not in (None, ""):
            refs.extend(_capability_targets("vehicle_vin", owner_cap=cap, app=app))
    elif cap == "vpd_ready":
        if spec.get("vin_tail") not in (None, ""):
            refs.extend(_capability_targets("vehicle_vin", owner_cap=cap, app=app))
        if spec.get("auto_login") is True:
            refs.extend(_capability_targets("logged_in", owner_cap=cap, app=app))
    return tuple(dict.fromkeys(refs))


class CapabilityRuntime:
    """Shared execution runtime for L2/L3 atomic capabilities."""

    def __init__(self, ws, app, device, store: RunStore, ctx: RunContext, *,
                 capability: str, prefix: str, sleep, classify: Callable, t0: float):
        self.ws = ws
        self.app = app
        self.device = device
        self.store = store
        self.ctx = ctx
        self.dispatcher = ctx.dispatcher
        self.observer = ctx.observer
        self.capability = capability
        self.prefix = prefix
        self.sleep = sleep
        self.classify = classify
        self.t0 = t0
        self.actions_start = ctx.actions
        self.unlock_actions = 0
        self.last_obs_epoch = ctx.actions
        self.last_obs_id: Optional[str] = None
        self.last_cover_clue: Optional[str] = None
        self.cover_probes = 0
        self.steps: list[dict] = []

    @classmethod
    def open(cls, ws, app, device, *, kind: str, capability: str, prefix: str, granted: set[str],
             store: Optional[RunStore] = None, sleep=None, _ctx: Optional[RunContext] = None,
             extra_start: Optional[dict] = None, classify: Optional[Callable] = None,
             t0: Optional[float] = None, overlay=None) -> "CapabilityRuntime":
        if sleep is None:
            sleep = time.sleep if device.kind != "replay" else (lambda _: None)
        if _ctx is None:
            store = store or RunStore(ws.runs_dir, kind=kind)
            store.event("capability_start", capability=capability, app=app.id, device=device.spec,
                        **(extra_start or {}))
            resolved_overlay = ExperienceStore(ws.root, app.id, runs_dir=ws.runs_dir).overlay() if overlay is None else overlay
            ctx = RunContext(ws, app, device, store, resolved_overlay, mode="agent")
            ctx.policy.check_grants(granted)
            ctx.authorized = ctx.policy.effective_grants(granted)
        else:
            ctx = _ctx
            store = ctx.store
            store.event("capability_start", capability=capability, app=app.id, device=device.spec,
                        shared_budget=True, **(extra_start or {}))
        return cls(
            ws, app, device, store, ctx,
            capability=capability, prefix=prefix, sleep=sleep,
            classify=classify or classify_app_screen,
            t0=time.monotonic() if t0 is None else t0,
        )

    def observe_fast(self, label: str) -> tuple[dict, object]:
        obs_out, tree_out = self.ctx.observe(label, screenshot=False)
        self.last_obs_epoch = self.ctx.actions
        self.last_obs_id = obs_out.get("obs_id")
        return obs_out, tree_out

    def finish(self, status: str, *, reason: Optional[str] = None, action_required: bool = False,
               final_shot: bool = False, obs_id: Optional[str] = None,
               fields: Optional[dict] = None, event_fields: Optional[dict] = None,
               extra: Optional[dict] = None) -> dict:
        final_obs = obs_id if obs_id is not None else self.last_obs_id
        shot_obs = None
        if final_shot:
            obs_f, _ = self.ctx.observe(f"{self.capability}_{status}", screenshot=True)
            shot_obs = obs_f["obs_id"]
            self.last_obs_id = shot_obs
            final_obs = shot_obs
        elapsed = round(time.monotonic() - self.t0, 2)
        used = self.ctx.actions - self.actions_start
        unlock_meta = {
            "unlock_actions": self.unlock_actions,
            "capability_actions": max(0, used - self.unlock_actions),
        }
        out = {
            "run": self.store.run_id,
            "app": self.app.id,
            "device": self.device.spec,
            "status": status,
            **(fields or {}),
            **({"reason": reason} if reason else {}),
            "action_required": action_required,
            "actions": used,
            **unlock_meta,
            "elapsed_s": elapsed,
            **({"final_obs": final_obs} if final_obs else {}),
            **({"final_shot_obs": shot_obs} if shot_obs else {}),
            "steps": self.steps,
            **(extra or {}),
        }
        ev_fields = dict(event_fields if event_fields is not None else (fields or {}))
        if reason:
            ev_fields["reason"] = reason
        self.store.event(
            "capability_end",
            capability=self.capability,
            status=status,
            **ev_fields,
            actions=used,
            **unlock_meta,
            elapsed_s=elapsed,
            action_required=action_required,
        )
        return out

    def send_tap(self, step_name: str, target_ref, tree, obs, *,
                 allow_fallback_text: Optional[str] = None,
                 fallback_side_effect: str = "account_state") -> tuple[bool, dict]:
        tid, target, loc = resolve_target(self.app, target_ref, tree, obs)
        if loc.get("status") != "found" and allow_fallback_text:
            fb = {
                "label": f"{self.prefix}:{step_name}",
                "side_effect": fallback_side_effect,
                "strategies": [{"kind": "text", "value": allow_fallback_text}],
            }
            tid, target, loc = resolve_target(self.app, fb, tree, obs)
        if loc.get("status") != "found":
            rec = {"step": step_name, "target": tid, "status": loc.get("status"), "action_required": False}
            self.steps.append(rec)
            return False, rec
        att = {
            "action": "tap",
            "step_id": f"{self.prefix}_{step_name}",
            "dispatch_coordinates": {"system": "px", "point": loc["point"]},
        }
        tap = {
            "tree": tree,
            "loc": loc,
            "target": target,
            "target_ref": target_ref if isinstance(target_ref, str) else None,
            "page": obs.get("page"),
            "layout": obs.get("layout"),
        }
        res = self.dispatcher.send("tap", *loc["point"], preconditions=self.dispatcher.app_conditions("tap"),
                                   att=att, tap=tap)
        rec = {
            "step": step_name,
            "target": tid,
            "status": "ok" if res.ok else (att.get("status") or res.error_class or "failed"),
            "sent": res.sent,
            "action_required": bool(att.get("action_required")),
        }
        tap_check = ((att.get("dispatch_recheck") or {}).get("checks") or {}).get("tap") or {}
        if not res.ok and tap_check.get("blocker"):
            rec["blocker"] = tap_check["blocker"]
        if att.get("execution_error"):
            rec["execution_error"] = att["execution_error"]
        self.steps.append(rec)
        return bool(res.ok), rec

    def send_key(self, step_name: str, key_name: str) -> tuple[bool, dict]:
        att = {"action": key_name, "step_id": f"{self.prefix}_{step_name}"}
        res = self.dispatcher.send("key", key_name, preconditions=self.dispatcher.app_conditions("tap"), att=att)
        rec = {
            "step": step_name,
            "action": f"key:{key_name}",
            "status": "ok" if res.ok else (att.get("status") or res.error_class or "failed"),
            "sent": res.sent,
            "action_required": bool(att.get("action_required")),
        }
        if att.get("execution_error"):
            rec["execution_error"] = att["execution_error"]
        self.steps.append(rec)
        return bool(res.ok), rec

    def send_back(self, step_name: str) -> tuple[bool, dict]:
        att = {"action": "back", "step_id": f"{self.prefix}_{step_name}"}
        res = self.dispatcher.send("key", "back", preconditions=self.dispatcher.app_conditions("back"), att=att)
        rec = {
            "step": step_name,
            "action": "back",
            "status": "ok" if res.ok else (att.get("status") or res.error_class or "failed"),
            "sent": res.sent,
            "action_required": bool(att.get("action_required")),
        }
        if att.get("execution_error"):
            rec["execution_error"] = att["execution_error"]
        self.steps.append(rec)
        return bool(res.ok), rec

    def send_swipe(self, step_name: str, tree, direction: str = "up") -> tuple[bool, dict]:
        pts = swipe_points(tree, self.observer, direction=direction)
        if not pts:
            rec = {"step": step_name, "action": "swipe", "status": "screen_size_unknown", "action_required": False}
            self.steps.append(rec)
            return False, rec
        att = {"action": "swipe", "step_id": f"{self.prefix}_{step_name}"}
        res = self.dispatcher.send("swipe", *pts, preconditions=self.dispatcher.app_conditions("swipe"), att=att)
        rec = {
            "step": step_name,
            "action": "swipe",
            "status": "ok" if res.ok else (att.get("status") or res.error_class or "failed"),
            "sent": res.sent,
            "action_required": bool(att.get("action_required")),
        }
        if att.get("execution_error"):
            rec["execution_error"] = att["execution_error"]
        self.steps.append(rec)
        return bool(res.ok), rec

    def dismiss_benign_dialog(self, step_name: str, detail: dict, tree, obs) -> tuple[bool, dict]:
        dismiss_text = detail["dismiss_text"]
        strategies = (
            [{"kind": "xpath", "value": f'//Dialog//*[@text="{dismiss_text}"]'}]
            if '"' not in dismiss_text
            else []
        ) + [{"kind": "text", "value": dismiss_text}]
        fb = {
            "label": f"dismiss:{detail['name']}",
            "side_effect": "dismiss_dialog",
            "strategies": strategies,
        }
        return self.send_tap(step_name, fb, tree, obs)

    def clear_benign_dialogs(self, obs: dict, tree, *, prefix: str, max_dismiss: int = 3,
                             settle_s: float = 0.35, check_logged_out: bool = False,
                             logged_out_reason: Optional[str] = None,
                             stage: Optional[str] = None) -> tuple[dict, object, Optional[dict]]:
        """Dismiss up to max_dismiss consecutive reviewed benign dialogs while halting on challenges."""
        dismissed = False
        for _ in range(max_dismiss):
            halted = self.check_challenge(
                obs, tree, stage=stage,
                check_logged_out=check_logged_out, logged_out_reason=logged_out_reason,
            )
            if halted is not None:
                return obs, tree, halted
            kind, detail = self.classify(self.app, obs, tree)
            if kind != "benign_dialog" or not detail:
                return obs, tree, None
            ok_d, rec_d = self.dismiss_benign_dialog(f"{prefix}_{detail['name']}", detail, tree, obs)
            if not ok_d:
                return obs, tree, self.finish(
                    "blocked", reason=f"关闭弹窗 {detail['name']} 失败：{rec_d['status']}",
                    action_required=needs_human(rec_d), final_shot=True, extra=handoff_extra(rec_d),
                )
            dismissed = True
            spec = self.app.states.interrupts.get(detail["name"]) or {}
            raw_settle = detail.get("settle_s")
            if not isinstance(raw_settle, (int, float)) or isinstance(raw_settle, bool):
                raw_settle = spec.get("settle_s")
            spec_settle = (
                float(raw_settle)
                if isinstance(raw_settle, (int, float)) and not isinstance(raw_settle, bool)
                else 0.0
            )
            self.sleep(max(float(settle_s), spec_settle))
            obs, tree = self.observe_fast(f"{self.prefix}_after_{prefix}")
        if dismissed:
            halted = self.check_challenge(
                obs, tree, stage=stage,
                check_logged_out=check_logged_out, logged_out_reason=logged_out_reason,
            )
            if halted is not None:
                return obs, tree, halted
        return obs, tree, None

    def _challenge_response(self, kind: str, *, stage: Optional[str] = None,
                            clue: Optional[str] = None) -> Optional[dict]:
        prefix = f"{stage}后" if stage else ""
        suffix = f"（界面线索：{clue}）" if clue else ""
        if kind == "safe_code":
            return self.finish("safe_code_required",
                               reason=f"{prefix}命中安全码输入页，已原地保留现场等待人工处理{suffix}",
                               action_required=True, final_shot=True)
        if kind == "login_authorize":
            return self.finish("login_authorize_required",
                               reason=f"{prefix}命中华为账号设备登录授权弹窗（需人工点「允许」），已原地保留现场等待处理{suffix}",
                               action_required=True, final_shot=True)
        if kind == "code_confirm":
            return self.finish("verification_code_required",
                               reason=f"{prefix}命中首次登录华为账号验证码提示（需人工输入华为账号验证码），已原地保留现场等待处理{suffix}",
                               action_required=True, final_shot=True)
        if kind == "sms_verify":
            return self.finish("sms_required",
                               reason=f"{prefix}命中身份验证/验证码输入页（需人工输入验证码），已原地保留现场等待人工处理{suffix}",
                               action_required=True, final_shot=True)
        return None

    def check_challenge(self, obs, tree, *, stage: Optional[str] = None,
                        check_logged_out: bool = False,
                        logged_out_reason: Optional[str] = None) -> Optional[dict]:
        """Stop immediately and preserve foreground screen on human challenges."""
        kind, _ = self.classify(self.app, obs, tree)
        ch_res = self._challenge_response(kind, stage=stage)
        if ch_res is not None:
            return ch_res
        if check_logged_out and kind in LOGGED_OUT_KINDS:
            return self.finish("login_required", reason=logged_out_reason or "当前处于未登录状态，需要登录后再继续",
                               action_required=True, final_shot=True)
        return None

    def probe_unobservable_cover(self, *, stage: Optional[str] = None) -> tuple[bool, Optional[dict]]:
        """Inspect system-level overlay windows when bundle tree is empty/unobservable (#332/#333).

        Returns (dismissed_and_should_reobserve, halted_response).
        """
        if not hasattr(self.device, "dump_screen"):
            return False, None
        from .sysdialog import diagnose_cover, load_dialogs, resolve_screen_cover
        self.cover_probes += 1
        dialogs = load_dialogs(self.ws)
        diag_dir = self.store.dir / "diag" / f"{self.prefix}_cover_{self.cover_probes}"
        diag = diagnose_cover(self.device, self.store, diag_dir, dialogs, app_id=self.app.id)
        raw_texts = [str(t).strip() for t in (diag.get("texts") or []) if str(t).strip()]
        if raw_texts:
            self.last_cover_clue = _redact_cover_clue(raw_texts)
        challenge = classify_challenge_texts(set(raw_texts))
        if challenge is not None:
            win_label = str(diag.get("window") or "system_overlay")
            return False, self._challenge_response(challenge, stage=stage, clue=f"系统窗 {win_label}")
        matched = diag.get("matched")
        dialog_meta = diag.get("dialog") or {}
        if matched and dialog_meta.get("dismissable"):
            res = resolve_screen_cover(
                self.ws, self.device, self.store,
                dispatcher=self.dispatcher, dialogs=dialogs, app_id=self.app.id,
            )
            self.steps.append({"step": f"sysdialog_{matched}", "status": res.get("status")})
            if res.get("status") == "dismissed":
                self.sleep(0.3)
                return True, None
            if res.get("action_required") or res.get("status") in ("dismiss_failed", "no_safe_button", "indeterminate"):
                return False, self.finish(
                    "blocked",
                    reason=res.get("reason") or f"系统弹窗 {matched} 关闭失败（{res.get('status')}）",
                    action_required=True,
                    final_shot=True,
                    extra={"handoff_code": "system_dialog_handoff"},
                )
        elif matched and dialog_meta.get("class") == "anomaly":
            return False, self.finish(
                "blocked",
                reason=f"命中系统异常弹窗 {matched}（{self.last_cover_clue or '未自动关闭'}），已停止等待人工核查",
                action_required=True,
                final_shot=True,
                extra={"handoff_code": "system_dialog_anomaly"},
            )
        return False, None

    def unlock_and_bring_to_foreground(self, timeout_s: float, *, query_error_reason: str,
                                       replay_launch_polls: int = 4,
                                       cold_start: bool = False) -> tuple[Optional[dict], Optional[object], Optional[dict]]:
        locked = self.device.screen_locked()
        if locked is None:
            err = getattr(self.device, "screen_query_error", None)
            extra = {"handoff_code": "unlock_handover"}
            if err:
                extra["execution_error"] = {**err, "stage": f"{self.prefix}_unlock_query",
                                            "attribution": error_attribution(err.get("error_class"))}
                if err.get("error_class"):
                    extra["error_class"] = err["error_class"]
            return None, None, self.finish("indeterminate", reason=query_error_reason,
                                           action_required=True, extra=extra)
        if locked is True:
            before_unlock = self.ctx.actions
            ul = unlock_device(self.ws, self.device, self.store, dispatcher=self.dispatcher)
            ul_actions = max(0, self.ctx.actions - before_unlock)
            self.unlock_actions += ul_actions
            self.steps.append({"step": "unlock", "status": ul["status"], "actions": ul_actions})
            if ul["status"] != "unlocked":
                ul_extra = {**(handoff_extra(ul) or {}), "handoff_code": "unlock_handover"}
                return None, None, self.finish(
                    "indeterminate" if ul["status"] != "pin_rejected" else "screen_locked",
                    reason=ul.get("reason", "自动解锁未完成"),
                    action_required=True,
                    extra=ul_extra,
                )

        if cold_start:
            att_stop = {"action": "stop_app", "step_id": f"{self.prefix}_cold_stop"}
            sres = self.dispatcher.send("stop_app", self.app.bundle, preconditions={}, att=att_stop)
            self.steps.append({"step": "cold_stop", "status": "ok" if sres.ok else (att_stop.get("status") or sres.error_class)})
            if not sres.ok:
                err_cls = att_stop.get("status") or sres.error_class
                raw_ec = sres.error_class or err_cls
                extra = {
                    "error_class": raw_ec,
                    "trigger_status": err_cls,
                    "execution_error": {
                        "stage": f"{self.prefix}_cold_stop",
                        "error_class": raw_ec,
                        "error": sres.error,
                        "attribution": error_attribution(raw_ec),
                    },
                }
                return None, None, self.finish("indeterminate", reason="冷启动前停止被测 APP 失败", action_required=True, extra=extra)
            self.sleep(0.6)

        obs, tree = self.observe_fast(f"{self.prefix}_initial")
        kind, _ = self.classify(self.app, obs, tree)
        if cold_start or kind == "out_of_app":
            att = {"action": "launch", "step_id": f"{self.prefix}_launch"}
            lres = self.dispatcher.send("launch", self.app.bundle, self.app.ability,
                                        preconditions=self.dispatcher.app_conditions("launch"), att=att)
            self.steps.append({"step": "launch", "status": "ok" if lres.ok else (att.get("status") or lres.error_class)})
            if not lres.ok:
                err_cls = att.get("status") or lres.error_class
                raw_ec = lres.error_class or err_cls
                extra = {
                    "error_class": raw_ec,
                    "trigger_status": err_cls,
                    "execution_error": {
                        "stage": f"{self.prefix}_launch",
                        "error_class": raw_ec,
                        "error": lres.error,
                        "attribution": error_attribution(raw_ec),
                    },
                }
                return None, None, self.finish("indeterminate", reason="拉起被测 APP 失败", action_required=True, extra=extra)
            deadline = time.monotonic() + min(8.0, timeout_s)
            poll_n = 0
            while True:
                self.sleep(0.4)
                poll_n += 1
                obs, tree = self.observe_fast(f"{self.prefix}_after_launch")
                kind, _ = self.classify(self.app, obs, tree)
                if kind not in ("out_of_app", "unobservable", "unknown") or time.monotonic() >= deadline or (
                        self.device.kind == "replay" and poll_n >= replay_launch_polls):
                    break
        return obs, tree, None

    def poll_until(self, label_prefix: str, timeout_s: float, interval_s: float, evaluator: Callable, *,
                   replay_max_polls: int = 3, handle_benign_dialogs: bool = True,
                   dismiss_prefix: str = "post_dismiss", check_challenges: bool = True,
                   challenge_stage: Optional[str] = None,
                   on_timeout: Optional[Callable] = None) -> dict:
        """Poll observations until evaluator returns a terminal dict, a challenge hits, or timeout expires."""
        deadline = time.monotonic() + timeout_s
        poll_n = 0
        last_cover_probe_at: Optional[float] = None
        cover_probe_interval_s = max(2.0, interval_s * 2)
        while True:
            self.sleep(interval_s)
            poll_n += 1
            obs, tree = self.observe_fast(f"{label_prefix}_{poll_n}")
            kind, detail = self.classify(self.app, obs, tree)
            if check_challenges:
                halted = self.check_challenge(obs, tree, stage=challenge_stage)
                if halted is not None:
                    return halted
            deadline_reached = time.monotonic() >= deadline or (
                self.device.kind == "replay" and poll_n >= replay_max_polls
            )
            if kind == "unobservable":
                now = time.monotonic()
                due = (
                    self.device.kind == "replay"
                    or last_cover_probe_at is None
                    or (now - last_cover_probe_at) >= cover_probe_interval_s
                )
                if due:
                    last_cover_probe_at = now
                    dismissed, halted = self.probe_unobservable_cover(stage=challenge_stage)
                    if halted is not None:
                        return halted
                    if dismissed:
                        last_cover_probe_at = None
                        if not deadline_reached:
                            continue
            else:
                last_cover_probe_at = None
            if handle_benign_dialogs and kind == "benign_dialog" and detail:
                if not deadline_reached:
                    ok_d, rec_d = self.dismiss_benign_dialog(f"{dismiss_prefix}_{detail['name']}", detail, tree, obs)
                    if not ok_d and (needs_human(rec_d) or rec_d.get("status") in FATAL_DISPATCH_STATUSES):
                        return self.finish("blocked", reason=f"关闭弹窗 {detail['name']} 失败：{rec_d['status']}",
                                           action_required=True, final_shot=True, extra=handoff_extra(rec_d))
            else:
                res = evaluator(obs, tree, kind, detail, poll_n)
                if res is not None:
                    return res
            if deadline_reached:
                if on_timeout is not None:
                    return on_timeout(obs, tree, kind, detail)
                clue = f"；最后界面线索：{self.last_cover_clue}" if self.last_cover_clue else ""
                return self.finish("timeout", reason=f"{timeout_s}s 内未达到预期终态（当前：{kind}{clue}）",
                                   action_required=True, final_shot=True)

    @staticmethod
    def _is_empty_sig(sig) -> bool:
        return sig is None or (isinstance(sig, (set, frozenset, list, tuple, dict, str)) and len(sig) == 0)

    @classmethod
    def _init_edge_state(cls, obs, tree, sig_fn: Callable) -> tuple[object, Optional[set]]:
        if not usable_tree(obs, tree):
            return None, None
        init_sig = sig_fn(tree)
        if cls._is_empty_sig(init_sig):
            return None, None
        if isinstance(init_sig, (set, frozenset)):
            return init_sig, set(init_sig)
        return init_sig, None

    @classmethod
    def _advance_edge_state(cls, new_sig, seen_sig, seen_items: Optional[set]) -> tuple[bool, object, Optional[set]]:
        if cls._is_empty_sig(new_sig):
            return False, seen_sig, seen_items
        if isinstance(new_sig, (set, frozenset)):
            if seen_items is None:
                return False, new_sig, set(new_sig)
            if new_sig.issubset(seen_items):
                return True, new_sig, seen_items
            seen_items.update(new_sig)
            return False, new_sig, seen_items
        if seen_sig is not None and new_sig == seen_sig:
            return True, seen_sig, seen_items
        return False, new_sig, seen_items

    def scroll_to_edge(self, direction: str, *, step_prefix: str, obs_prefix: str,
                       max_swipes: int = 6, settle_unchanged: int = 2, interval_s: float = 0.35,
                       sig_fn: Optional[Callable] = None, stage: str = "滚动列表",
                       obs=None, tree=None) -> tuple[bool, dict, object, Optional[dict]]:
        """Swipe in `direction` until `sig_fn(tree)` stalls `settle_unchanged` consecutive times."""
        sig_fn = sig_fn or visible_texts
        if obs is None or tree is None:
            obs, tree = self.observe_fast(f"{obs_prefix}_0")
        halted = self.check_challenge(obs, tree)
        if halted is not None:
            return False, obs, tree, halted
        seen_sig, seen_items = self._init_edge_state(obs, tree, sig_fn)
        unchanged = 0
        max_total = max_swipes + max(0, settle_unchanged - 1)
        swipe_i = 0
        while swipe_i < max_total:
            if swipe_i >= max_swipes and unchanged == 0:
                break
            ok, rec = self.send_swipe(f"{step_prefix}_{swipe_i + 1}", tree, direction=direction)
            if not ok:
                return False, obs, tree, self.finish("blocked", reason=f"{stage}失败：{rec['status']}",
                                                     action_required=needs_human(rec), final_shot=True,
                                                     extra=handoff_extra(rec))
            self.sleep(interval_s)
            obs, tree = self.observe_fast(f"{obs_prefix}_{swipe_i + 1}")
            halted = self.check_challenge(obs, tree, stage=stage)
            if halted is not None:
                return False, obs, tree, halted
            if not usable_tree(obs, tree):
                unchanged = 0
                swipe_i += 1
                continue
            stalled, seen_sig, seen_items = self._advance_edge_state(sig_fn(tree), seen_sig, seen_items)
            if stalled:
                unchanged += 1
                if unchanged >= settle_unchanged:
                    return True, obs, tree, None
            else:
                unchanged = 0
            swipe_i += 1
        return False, obs, tree, None

    def bounded_scroll_scan(self, direction: str, *, step_prefix: str, obs_prefix: str,
                            on_page: Callable, obs: dict, tree,
                            max_swipes: int = 6, settle_unchanged: int = 2, interval_s: float = 0.35,
                            sig_fn: Optional[Callable] = None,
                            stage: str = "滚动扫描") -> tuple[bool, dict, object, Optional[dict]]:
        """Scan pages across bounded swipes, checking `on_page` before swipes and at edge settle."""
        sig_fn = sig_fn or visible_texts
        halted = self.check_challenge(obs, tree)
        if halted is not None:
            return False, obs, tree, halted
        seen_sig, seen_items = self._init_edge_state(obs, tree, sig_fn)
        unchanged = 0
        max_total = max_swipes + max(0, settle_unchanged - 1)
        swipe_i = 0
        while swipe_i <= max_total:
            early = on_page(obs, tree, swipe_i)
            if early is not None:
                return False, obs, tree, early
            if swipe_i >= max_total or (swipe_i >= max_swipes and unchanged == 0):
                break
            ok, rec = self.send_swipe(f"{step_prefix}_{swipe_i + 1}", tree, direction=direction)
            if not ok:
                return False, obs, tree, self.finish("blocked", reason=f"{stage}失败：{rec['status']}",
                                                     action_required=needs_human(rec), final_shot=True,
                                                     extra=handoff_extra(rec))
            self.sleep(interval_s)
            obs, tree = self.observe_fast(f"{obs_prefix}_{swipe_i + 1}")
            halted = self.check_challenge(obs, tree, stage=stage)
            if halted is not None:
                return False, obs, tree, halted
            if not usable_tree(obs, tree):
                unchanged = 0
                swipe_i += 1
                continue
            stalled, seen_sig, seen_items = self._advance_edge_state(sig_fn(tree), seen_sig, seen_items)
            if stalled:
                unchanged += 1
                if unchanged >= settle_unchanged:
                    end_res = on_page(obs, tree, swipe_i + 1)
                    if end_res is not None:
                        return True, obs, tree, end_res
                    return True, obs, tree, None
            else:
                unchanged = 0
            swipe_i += 1
        return False, obs, tree, None
