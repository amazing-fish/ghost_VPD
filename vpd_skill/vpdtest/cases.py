"""用例生命周期：exploration_record → candidate → replay_verified → regression。

- 探索来源晋级和批量运行前须有效资产审核；转候选还须补齐目的、前置、数据、步骤、判据、清理、来源。
- 判定依据必须是独立的知识条目；不能用"探索时看到了什么"来证明"应该是什么"。
- replay_verified 需要当前内容和依赖版本下至少 2 次不同运行的确定、一致重放（失败须登记缺陷）；
  regression 还需评审人、全部判据已确认，默认要求至少 1 次真机重放。
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import Optional

from .capability_runtime import (
    capability_required_authorizations,
    capability_target_refs,
    normalize_capability_spec,
    validate_capability_spec,
)
from .knowledge import ACTIVE, NOT_ORACLE_KINDS, item_status
from .outcomes import has_execution_error, iter_case_steps
from .readrefs import structure_issues as read_reference_issues
from .safety import TREE_KINDS, untreed_strategies
from .session import relative_scope_target, swipe_options_error, swipe_scope_definition_error
from .util import now_iso, read_json, session_lock, sha256_file, sha256_obj, validate_stable_id, write_json

REQUIRED = ("purpose", "preconditions", "test_data", "steps", "assertions", "cleanup", "sources")
CONTENT_KEYS = ("app", "preconditions", "env_requirements", "test_data", "steps", "assertions", "cleanup")
# 只在声明时计入，避免改变既有用例的内容哈希。授权与安全停止决定实际会产生哪些物理副作用，改了就要重新重放
OPTIONAL_CONTENT_KEYS = ("layout_requirements", "authorizations", "safety", "conditions", "requires_capabilities")
# Issue #14：obs 编号属于单次运行（重放后编号会变）。裸引用会让判定证据链指向不存在的观测
# （真机上出现过：rationale 引 obs-0010/0012，而本 run 实际是 obs-0007/0008）。
# 但「run 目录名/会话名 + obs 编号」是可解析引用：锚点目录确实留存了该观测时证据链可追溯，允许。
# (?<![A-Za-z0-9_-]) 排除复合标识里的片段——K-QK-OBS-201 是知识 ID（稳定标识），不是观测编号。
OBS_REF_RE = re.compile(r"(?<![A-Za-z0-9_-])obs-\d{3,6}\b", re.IGNORECASE)
RUN_ANCHOR_RE = re.compile(r"\b(run-\d{8}-\d{6}-[0-9a-z]+|session-[0-9a-z_-]+)", re.IGNORECASE)
# Source identities are complete, portable directory names, never text fragments.
SOURCE_ID_RE = re.compile(r'[^/\\:*?"<>|\x00-\x1f\x7f-\x9f]+(?<![. ])')
SOURCE_RUN_RE = re.compile(r"run-[0-9]{8}-[0-9]{6}-[0-9a-z]+")
NEXT = {"exploration_record": "candidate", "draft": "candidate", "candidate": "replay_verified",
        "replay_verified": "regression"}


def unresolvable_obs_refs(text: str, runs_dir: Optional[Path] = None) -> list:
    """rationale 里的 obs 引用哪些不可解析（check-refs）。

    - 无 run/session 锚点 → 不可解析（裸编号，重放后必过期）；
    - 有锚点且显式给出 runs_dir（签发审核/证据诊断）→ 锚点目录必须真实存在且包含该观测，否则不可解析
      （防止「随手加个 run- 前缀」绕过：真机缺陷正是锚点 run 里根本没有被引的那个编号）；
    - 有锚点但没给 runs_dir → 只能核对形式，暂不判不可解析。
    """
    text = text or ""
    problems = []
    # 每个 obs 引用归属其前方最近的锚点（“run-A obs-1；run-B obs-2”各归各），不做全文笛卡尔匹配——
    # 否则错引能在其它 run 留存同名观测时蒙混过关（review P2：跨 run 错配）。
    anchors = [(m.start(), m.group(1).lower()) for m in RUN_ANCHOR_RE.finditer(text)]
    for m in OBS_REF_RE.finditer(text):
        prior = [a for s, a in anchors if s < m.start()]
        if not prior:
            problems.append(f"{m.group(0)}：无 run/session 锚点（引用须写在锚点之后）")
        elif runs_dir is not None and not (runs_dir / prior[-1] / "obs" / m.group(0).lower()).is_dir():
            problems.append(f"{m.group(0)}：锚点 {prior[-1]} 未留存该观测（目录不存在或缺 obs）")
    return problems


def content_hash(case: dict) -> str:
    body = {k: case.get(k) for k in CONTENT_KEYS}
    body.update({k: case[k] for k in OPTIONAL_CONTENT_KEYS if case.get(k)})
    return sha256_obj(body)[:12]


def _condition_references(case: dict, app, knowledge=None, *, strict=False):
    """Actual guards and direct Oracle requirements share one provider selection."""
    from .conditions import definitions
    oracles, names = set(), set()
    def collect_refs(row, where):
        refs = row.get("oracle_refs")
        if strict and refs is not None and (not isinstance(refs, list)
                                           or any(not isinstance(ref, str) or not ref for ref in refs)):
            raise ValueError(f"{where}.oracle_refs 须为列表，元素须为非空知识 ID 字符串")
        oracles.update(refs or [])

    for step, _, where in iter_case_steps(case, app, strict=strict):
        for guard in (step.get("when"), step.get("dismiss_obstruction_when")):
            if isinstance(guard, dict) and isinstance(guard.get("condition"), str):
                names.add(guard["condition"])
        collect_refs(step, where)
    for index, assertion in enumerate(case.get("assertions", [])):
        guard = assertion.get("guard")
        if isinstance(guard, dict) and isinstance(guard.get("condition"), str):
            names.add(guard["condition"])
        collect_refs(assertion, f"assertions.{assertion.get('id', index)}")
    if knowledge is not None:
        for ref in oracles:
            requirements = (knowledge.get(ref) or {}).get("condition_requirements")
            if isinstance(requirements, dict):
                names.update(requirements)
    providers = definitions(case, app)
    selected = {name: providers.get(name) for name in sorted(names)} if isinstance(providers, dict) else providers
    return oracles, names, selected


def _provider_target_refs(value):
    if isinstance(value, dict):
        yield value.get("target")
        if isinstance(value.get("scope"), dict):
            yield from value["scope"].values()
        for child in value.values():
            yield from _provider_target_refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from _provider_target_refs(child)


def knowledge_references(ws, kid: str) -> dict:
    """Read current case declarations for a confirmation response; never run or rewrite assets."""
    out = {"scope": "workspace_case_declarations", "status": "complete", "cases": [], "errors": [],
           "tests": "not_scanned",
           "note": "当前 cases/*.json 的显式引用，用于选择后续核对范围；运行判定、复验需求和审核状态沿原门禁计算"}
    apps = {}
    try:
        paths = sorted((ws.root / "cases").glob("*.json"))
    except Exception as exc:
        out.update(status="incomplete", errors=[{"case": None, "error": str(exc)}])
        return out
    for path in paths:
        try:
            case = read_json(path)
            app_id = case["app"]
            if app_id not in apps:
                apps[app_id] = ws.app(app_id)
            refs, _, _ = _condition_references(case, apps[app_id], strict=True)
            uses = ["oracle_refs"] if kid in refs else []
            if any(entry and entry.get("id") == kid for entry in case.get("knowledge_used") or []):
                uses.append("knowledge_used")
            if uses:
                out["cases"].append({"case": case.get("id", path.stem), "app": app_id, "uses": uses})
        except Exception as exc:
            out["status"] = "incomplete"
            out["errors"].append({"case": path.stem, "error": str(exc)})
    return out


def dependency_hash(case: dict, app=None, knowledge=None) -> str:
    """轻量诊断摘要（不再参与资产审核或重放失效门禁；代码与目标演进由 Git 审计）。"""
    oracles = sorted({r for a in case.get("assertions", []) for r in (a.get("oracle_refs") or [])})
    return sha256_obj({"id": case.get("id"), "app": case.get("app"), "oracles": oracles})[:12]


# 审核仅绑定用例身份与受控副作用范围；定位器适配、策略微调、引擎重构或重放追加均不使既有审核失效。
REVIEW_METADATA = {"status", "history", "replays", "product_status", "asset_review"}
EXPLORATION_ORIGINS = {"session", "exploration", "template"}


def exploration_signals(case: dict) -> list:
    signals = []
    if case.get("status") == "exploration_record":
        signals.append("status:exploration_record")
    origin = case.get("origin")
    if isinstance(origin, dict) and isinstance(origin.get("type"), str) and origin["type"] in EXPLORATION_ORIGINS:
        signals.append("origin:" + origin["type"])
    for source in case.get("sources") or []:
        if isinstance(source, dict) and isinstance(source.get("type"), str) and source["type"] in EXPLORATION_ORIGINS:
            signals.append("source:" + source["type"])
    for entry in case.get("history") or []:
        if isinstance(entry, dict) and "exploration_record" in (entry.get("from"), entry.get("to")):
            signals.append("history:exploration_record")

    def visit(value):
        if isinstance(value, dict):
            for key in ("from_session", "from_transition"):
                if key in value:
                    signals.append("step:" + key)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)
    visit([case.get("steps"), case.get("cleanup"), (case.get("safety") or {}).get("safe_stop")])
    return sorted(set(signals))


def review_context(ws, app) -> dict:
    """运行时布局与系统弹窗配置快照（供 Runner 共用，不再计算模板文件哈希）。"""
    return {"app": app.meta, "layout": ws.layout_config(),
            "system_dialogs": read_json(ws.root / "system_dialogs.json", {})}


def _requested_gated_effects(case: dict, app=None, policy=None) -> list[str]:
    raw = {a["effect"] if isinstance(a, dict) else a for a in (case.get("authorizations") or []) if a}
    if app is not None:
        raw.update(case_capability_authorizations(case, app))
    else:
        raw.update(case_capability_authorizations(case))
    task_effects = getattr(policy, "task_side_effects", None)
    basic_effects = getattr(policy, "basic_side_effects", None)
    auto_effects = (
        set(("vpd_entry", "route_planning") if task_effects is None else task_effects)
        | set(("account_state",) if basic_effects is None else basic_effects)
    )
    return sorted(e for e in raw if isinstance(e, str) and e not in auto_effects)


def _review_binding(ws, case: dict, app=None, knowledge=None, policy=None, context=None, **_kwargs) -> dict:
    """精简语义绑定：仅锚定 case_id 与非任务类受控副作用授权，彻底废除五维文件哈希连坐失效。"""
    return {
        "case_id": case["id"],
        "gated_authorizations": _requested_gated_effects(case, app, policy),
    }


def _complete_review(record) -> bool:
    complete = isinstance(record, dict) and type(record.get("schema")) is int and record["schema"] == 1 and all(
        isinstance(record.get(k), str) and record[k].strip() for k in ("reviewer", "basis", "ts"))
    if complete:
        try:
            complete = datetime.fromisoformat(record["ts"]).utcoffset() is not None
        except ValueError:
            complete = False
    return bool(complete)


def _withdrawal(case: dict, record) -> tuple:
    """Withdrawal persists through relabelling or removal/restoration of an old review."""
    history = case.get("history") or []
    events = [(i, h) for i, h in enumerate(history)
              if isinstance(h, dict) and h.get("event") == "asset_review_revoked"]
    marked = isinstance(record, dict) and "revocation" in record
    if not events:
        return marked, marked, record.get("revocation") if marked else None
    index, event = events[-1]
    keys = ("schema", "reviewer", "basis", "ts", "binding")
    renewed = isinstance(record, dict) and any(
        isinstance(h, dict) and h.get("event") == "asset_review"
        and all(h.get(k) == record.get(k) for k in keys) for h in history[index + 1:])
    revoked = marked or not renewed
    return True, revoked, ({k: event.get(k) for k in ("reviewer", "basis", "ts")} if revoked else None)


_ASSERTION_NON_SEMANTIC_KEYS = frozenset({"desc", "note", "comment", "severity"})


def assertion_spec_hash(assertion: dict) -> str:
    """Stable semantic digest of an assertion definition (ignores prose/note edits)."""
    semantic = {k: v for k, v in assertion.items() if k not in _ASSERTION_NON_SEMANTIC_KEYS}
    return sha256_obj(semantic)[:16]


def assertions_semantic_hash(case: dict) -> str:
    """Semantic digest of all required assertions in a case."""
    required = [
        {k: v for k, v in a.items() if k not in _ASSERTION_NON_SEMANTIC_KEYS}
        for a in case.get("assertions", [])
        if isinstance(a, dict) and not a.get("advisory")
    ]
    return sha256_obj(required)[:16]


def _binding_compatible(recorded_binding, current_binding: dict) -> tuple[bool, list[str]]:
    """Verify identity and ensure gated/supervised authorizations did not silently escalate."""
    if not isinstance(recorded_binding, dict) or not recorded_binding:
        return False, ["binding_missing"]
    if recorded_binding.get("case_id") != current_binding["case_id"]:
        return False, ["case_id"]
    current_auth = set(current_binding.get("gated_authorizations") or [])
    if "gated_authorizations" in recorded_binding:
        approved_auth = set(recorded_binding.get("gated_authorizations") or [])
    else:
        # 旧版未记录 gated_authorizations 的绑定一律按空授权集合保守处理，防止静默提权
        approved_auth = set()
    if not (current_auth <= approved_auth):
        return False, ["gated_authorizations"]
    return True, []


def review_status(ws, case: dict, knowledge=None, app=None, policy=None, context=None, **_kwargs) -> dict:
    from .knowledge import KnowledgeStore
    app = app or ws.app(case["app"])
    knowledge = knowledge or KnowledgeStore(ws.root)
    policy = policy or ws.policy()
    signals = exploration_signals(case)
    record = case.get("asset_review")
    recorded_binding = record.get("binding") if isinstance(record, dict) else None
    binding = _review_binding(ws, case, app, knowledge, policy, context)
    complete = _complete_review(record)
    withdrawal_required, revoked, revocation = _withdrawal(case, record)
    lineage_issues = oracle_lineage_issues(case, knowledge)
    refs, _, _ = _condition_references(case, app, knowledge)
    conflicted = {kid for ids in knowledge.conflicts().values() for kid in ids}
    oracle_conflicted = bool(refs & conflicted)
    binding_ok, changed_fields = _binding_compatible(recorded_binding, binding) if complete else (False, [])
    if oracle_conflicted:
        changed_fields = sorted(set(changed_fields) | {"oracle_conflict"})
    required = bool(signals) or withdrawal_required or bool(lineage_issues) or oracle_conflicted
    valid = bool(complete and not revoked and binding_ok and not lineage_issues and not oracle_conflicted)
    evidence_verification = None
    if complete and record.get("review_kind") == "agent":
        valid = bool(valid and definition_blocker(ws, case, knowledge, app, policy) is None
                     and isinstance(record.get("independent_ref"), str) and record["independent_ref"].strip()
                     and isinstance(record.get("evidence_run"), str)
                     and re.fullmatch(r"run-[A-Za-z0-9_-]+", record["evidence_run"])
                     and isinstance(record.get("evidence_sha256"), str)
                     and re.fullmatch(r"[0-9a-f]{64}", record["evidence_sha256"]))
        evidence_verification = {"status": "not_checked", "affects_review_validity": False,
                                 "reason": "复用既有审核只核身份与静态规则，不要求本机原件；review-route可单独诊断原件"}
    state = ("revoked" if revoked else "approved" if valid else
             "stale" if complete else "pending" if required else "not_required")
    record_view = {k: v for k, v in record.items() if k != "engine_snapshot"} if isinstance(record, dict) else None
    return {"required": required, "valid": valid, "state": state, "origin_signals": signals,
            "current": binding, "changed_binding_fields": changed_fields, "record": record_view,
            **({"evidence_verification": evidence_verification} if evidence_verification else {}),
            **({"lineage_issues": lineage_issues} if lineage_issues else {}),
            **({"revocation": revocation} if revoked else {})}


def definition_blocker(ws, case, knowledge, app, policy):
    """Static review/risk checks only: portable reuse must not require local raw files."""
    reasons, engineering = [], []
    def result(kind, *extra, **fields):
        return {"route": kind, "reasons": reasons + list(extra), **fields}
    if _withdrawal(case, case.get("asset_review"))[1]:
        reasons.append("已有审核被撤销，须人工决定是否恢复")
    if oracle_lineage_issues(case, knowledge):
        reasons.append("判据与被审资产同源，不能由观察证明预期")
    refs, _, _ = _condition_references(case, app, knowledge)
    conflicts = {kid for ids in knowledge.conflicts().values() for kid in ids}
    if not refs:
        engineering.append("缺少判据引用，先由 Agent 查找已有独立要求")
    for ref in sorted(refs):
        item = knowledge.get(ref) or {}
        if item_status(item) != "confirmed" or item.get("kind") in NOT_ORACLE_KINDS or ref in conflicts:
            reasons.append(f"判据 {ref} 未确认、无效或冲突")
    if case.get("authorizations"):
        reasons.append("用例声明受控副作用，超出自主导航复核范围")
    # Expand flows/recipes, cleanup and safe-stop, not only top-level steps.
    allowed = {"launch", "stop_app", "back", "home", "resume", "wait", "tap", "swipe", "flow", "ensure_state"}
    try:
        for step, _, where in iter_case_steps(case, app, strict=True):
            if step.get("action") not in allowed:
                engineering.append(f"{where}: 动作未纳入当前导航分流器，先由 Agent 分析，不能自动批准")
            if step.get("action") == "tap":
                target = step.get("target")
                target = app.targets.get(target) if isinstance(target, str) else target
                effect = target.get("side_effect") if isinstance(target, dict) else None
                if effect in policy.authorizable:
                    reasons.append(f"{where}: 点击涉及受控副作用 {effect}")
                elif effect != "navigation":
                    engineering.append(f"{where}: 点击目标作用未分类，先由 Agent 补证据而非找用户签字")
    except (ValueError, TypeError, KeyError) as exc:
        engineering.append(f"执行结构无法展开：{exc}")
    if reasons:
        return result("human_required")
    if engineering:
        return result("evidence_needed", *engineering)
    issues = lint(case, app, knowledge, policy)
    if issues:
        return result("evidence_needed", "先由 Agent 修复定义或补证据", issues=issues)
    return None


def route(ws, case, knowledge, app, policy, evidence_run=None):
    blocked = definition_blocker(ws, case, knowledge, app, policy)
    if blocked:
        return blocked
    def result(kind, *reasons, **fields):
        return {"route": kind, "reasons": list(reasons), **fields}
    if not evidence_run:
        return result("evidence_needed", "需指定当前定义的真机运行证据；无需因此请求用户签字")
    if not isinstance(evidence_run, str) or not re.fullmatch(r"run-[A-Za-z0-9_-]+", evidence_run):
        return result("evidence_needed", "evidence-run 须为本工作区 run ID，不接受路径")
    path = (ws.runs_dir / evidence_run / "run.json").resolve()
    if not path.is_relative_to(ws.runs_dir.resolve()) or not path.is_file():
        return result("evidence_needed", "运行原件不在本工作区或尚未留存")
    try:
        # Validate and hash exactly the same bytes; never reread an unchecked replacement.
        manifest, captured = {}, {}
        root = path.parent
        def source(relative):
            if relative in captured:
                return captured[relative]
            candidate = (root / relative).resolve()
            if not candidate.is_relative_to(root):
                raise ValueError("证据路径越出运行目录")
            raw = candidate.read_bytes()
            if not raw:
                raise ValueError(f"证据为空：{relative}")
            captured[relative] = raw
            manifest[relative] = hashlib.sha256(raw).hexdigest()
            return raw
        run = json.loads(source("run.json"))
        old = run.get("asset_review", {}).get("current", {})
        if not isinstance(old, dict):
            return result("evidence_needed", "运行审核上下文无效")
        definition = run.get("case", {})
        if (run.get("run_id") != evidence_run or run.get("validation_level") != "real_device"
                or definition.get("id") != case["id"]):
            return result("evidence_needed", "运行不是本用例的真机证据")
        if run.get("verdict", {}).get("verdict") not in {"passed", "failed"}:
            return result("evidence_needed", "运行尚无确定结论；不得把 pending/blocked/error 变成通过")
        verdict = run["verdict"]
        if (verdict.get("execution", {}).get("status") != "completed" or has_execution_error(verdict)
                or verdict.get("alerts") or verdict.get("not_verified")):
            return result("evidence_needed", "执行未完整结束或存在告警/未验证项，先由 Agent 排查")
        actual = {a.get("id"): a for a in run.get("assertions", [])}
        referenced = set()
        def observations(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key in {"obs", "final_obs", "obs_before", "obs_after"} and isinstance(child, str):
                        referenced.add(child)
                    observations(child)
            elif isinstance(value, list):
                for child in value:
                    observations(child)
        observations(run.get("steps", []))
        observations(run.get("cleanup", []))
        current_case_hash = content_hash(case)
        current_assertions_hash = assertions_semantic_hash(case)
        legacy_case_match = (
            definition.get("assertions_hash") == current_assertions_hash
            or definition.get("hash") == current_case_hash
        )
        for assertion in case.get("assertions", []):
            if assertion.get("advisory"):
                continue
            row = actual.get(assertion.get("id"), {})
            expected_spec = assertion_spec_hash(assertion)
            row_spec = row.get("spec_hash")
            semantic_ok = (row_spec == expected_spec) if isinstance(row_spec, str) else legacy_case_match
            if (not semantic_ok
                    or row.get("oracle_refs") != assertion.get("oracle_refs")
                    or row.get("verified") is not True or row.get("result") not in {"pass", "fail"}
                    or row.get("oracle", {}).get("status") != "confirmed"):
                return result("evidence_needed", f"断言 {assertion.get('id')} 缺与当前断言语义匹配的已验证判据证据")
            ev = row.get("evidence", {})
            oid = ev.get("obs")
            if not isinstance(oid, str) or not re.fullmatch(r"obs-[0-9]+", oid):
                return result("evidence_needed", f"断言 {assertion.get('id')} 缺观测原件引用")
            referenced.add(oid)
            observation = json.loads(source(f"obs/{oid}/observation.json"))
            if (observation.get("obs_id") != oid or observation.get("source") != "hdc"
                    or any(observation.get(k, {}).get("status") != "ok" for k in ("tree", "screenshot"))
                    or any(ev.get(k) != observation.get(k, {}).get("path") for k in ("tree", "screenshot"))):
                return result("evidence_needed", f"断言 {assertion.get('id')} 原始观测不完整或引用不匹配")
            status = knowledge.oracle_status(assertion.get("oracle_refs", []), facts=row.get("facts") or {})
            if status["status"] != "confirmed":
                return result("evidence_needed", f"断言 {assertion.get('id')} 当前适用性未成立：{status['status']}")
        # Bind the observations used by steps/cleanup as well as assertions, and raw event trail.
        for oid in sorted(referenced):
            if not re.fullmatch(r"obs-[0-9]+", oid):
                return result("evidence_needed", "非法观测引用")
            observation = json.loads(source(f"obs/{oid}/observation.json"))
            if observation.get("obs_id") != oid:
                return result("evidence_needed", "观测 ID 与引用不匹配")
            captures = [(kind, observation.get(kind, {})) for kind in ("tree", "screenshot")]
            recheck = observation.get("tree_recheck", {})
            if "initial_tree" in recheck:
                # The first empty-tree JSON is still a retained original, not absent evidence.
                captures.append(("initial_tree", recheck["initial_tree"]))
            for kind, capture in captures:
                # Pre-action/out-of-app observations may legitimately have no capture.
                # Their metadata is bound; assertion observations above must be complete.
                if kind != "initial_tree" and capture.get("status") != "ok":
                    continue
                relative = capture.get("path")
                if (not isinstance(relative, str) or not relative.startswith(f"obs/{oid}/")
                        or not (root / relative).resolve().is_relative_to(root / "obs" / oid)):
                    return result("evidence_needed", f"观测 {oid} 缺少 {kind} 原件路径")
                raw = source(relative)
                if kind in {"tree", "initial_tree"}:
                    json.loads(raw)
        for line in source("events.jsonl").splitlines():
            json.loads(line)
        digest = sha256_obj(manifest)
        previous = case.get("asset_review") or {}
        match = (previous.get("evidence_sha256") == digest
                 if previous.get("review_kind") == "agent" and previous.get("evidence_run") == evidence_run else None)
        return result("independent_agent", "独立判据已确认且在证据范围适用；仅导航动作；当前真机原件完整",
                      evidence_run=evidence_run, evidence_sha256=digest, recorded_evidence_match=match)
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        return result("evidence_needed", f"运行原件不可验证：{exc}")


def require_review(ws, case: dict, knowledge=None, app=None, policy=None, context=None, **_kwargs) -> dict:
    if case.get("status", "draft") not in {*NEXT, "regression"}:
        raise PermissionError(f"用例 {case.get('id')} 状态无效，不能晋级或批量执行")
    info = review_status(ws, case, knowledge, app, policy, context)
    issues = info.get("lineage_issues")
    if issues:
        raise PermissionError(f"用例判据不独立，不能晋级或批量执行：{issues}")
    if info["required"] and not info["valid"]:
        if info["state"] == "revoked":
            raise PermissionError(f"用例 {case['id']} 的资产审核已撤销；请由人重新审查后执行 case approve "
                                  f"{case['id']} --reviewer <人> --basis <依据>。撤销不改写历史结论或授予动作权限")
        why = "审核失效：用例身份不匹配、受控副作用扩大或判据冲突" if info["state"] == "stale" else "尚无有效资产审核"
        origin = " 来自探索/会话" if info["origin_signals"] else ""
        raise PermissionError(f"用例 {case['id']}{origin}，{why}；先用 case review-route 分流，再经相应评审执行 case approve "
                              f"{case['id']} --reviewer <评审人> --basis <依据>。审核不代替 Oracle 确认或动作授权")
    return info


def validate_case_id(case_id: str) -> None:
    """The shared stable identity contract for general case creation and lifecycle."""
    validate_stable_id(case_id, error_message="用例 ID 不能是路径，须为字母/数字开头的稳定 ID")


def _case_update(function):
    """Serialize every case read-modify-write; a replay must not restore an old approval."""
    @wraps(function)
    def locked(ws, case_id, *args, **kwargs):
        validate_case_id(case_id)
        if kwargs.get("dry_run"):
            return function(ws, case_id, *args, **kwargs)  # No lock file for read-only previews.
        try:
            # The writable workspace must suffice; do not require its parent to
            # be writable (e.g. a separately mounted data directory).
            with session_lock(ws.root / ".case-locks" / case_id):
                return function(ws, case_id, *args, **kwargs)
        except TimeoutError as exc:
            raise TimeoutError(f"用例 {case_id} 更新等待超时；请检查是否有并发操作") from exc
    return locked


@_case_update
def revoke_review(ws, case_id: str, reviewer: str, basis: str) -> dict:
    """Withdraw a recorded approval without loading broken execution dependencies."""
    if not isinstance(reviewer, str) or not reviewer.strip() or not isinstance(basis, str) or not basis.strip():
        raise ValueError("撤销资产审核须提供非空 --reviewer 与 --basis")
    case = deepcopy(ws.load_case(case_id))
    if not isinstance(case, dict) or case.get("id") != case_id:
        raise ValueError("用例文件须为对象，且 ID 与文件名一致")
    history = case.get("history", [])
    if not isinstance(history, list) or any(not isinstance(h, dict) for h in history):
        raise ValueError("history 须为对象列表；不能覆盖无法保全的审核历史")
    record = case.get("asset_review")
    if _withdrawal(case, record)[1]:
        raise PermissionError("资产审核已撤销；保留原撤销依据，重新启用须由人执行 case approve")
    if not _complete_review(record):
        raise PermissionError("没有完整的既有审核记录可撤销；该命令不创建批准")
    revocation = {"reviewer": reviewer.strip(), "basis": basis.strip(), "ts": now_iso()}
    record["revocation"] = revocation
    case["history"] = history + [{"event": "asset_review_revoked", **revocation,
                                  "binding": deepcopy(record.get("binding"))}]
    write_json(ws.case_path(case_id), case)
    return case


@_case_update
def approve(ws, case_id: str, knowledge, reviewer: str, basis: str, *, review_kind="human",
            evidence_run=None, independent_ref=None) -> dict:
    if not isinstance(reviewer, str) or not reviewer.strip() or not isinstance(basis, str) or not basis.strip():
        raise ValueError("资产审核须提供非空 --reviewer 与 --basis")
    if review_kind not in {"human", "agent"}:
        raise ValueError("review_kind 须为 human 或 agent")
    case = ws.load_case(case_id)
    # Bind the approval to the same knowledge version that passed lint.
    # Later status queries still compare against the live knowledge store.
    knowledge = knowledge.snapshot()
    app, policy = ws.app(case["app"]), ws.policy()
    issues = lint(case, app, knowledge, policy, runs_dir=ws.runs_dir)
    if issues:
        raise PermissionError(f"用例不完整，不能审核为可复用资产：{issues}")
    routing = None
    if review_kind == "agent":
        routing = route(ws, case, knowledge, app, policy, evidence_run)
        if routing["route"] != "independent_agent":
            raise PermissionError(f"不能由 Agent 批准：{routing}")
        if routing.get("recorded_evidence_match") is False:
            raise PermissionError("同一 run 的原件与既有审核记录不一致，不能当作原证据重新签发；请使用新的独立运行")
        if not isinstance(independent_ref, str) or not independent_ref.strip():
            raise ValueError("Agent 复核须提供独立评审出处 --independent-ref；身份文字不构成鉴权")
    signals = exploration_signals(case)
    origin = case.get("origin")
    if signals and not (isinstance(origin, dict) and isinstance(origin.get("type"), str)
                        and origin["type"] in EXPLORATION_ORIGINS):
        session_origin = "source:session" in signals or "step:from_session" in signals
        case["origin"] = {"type": "session" if session_origin else "exploration", "inferred_from": signals}
    binding = _review_binding(ws, case, app, knowledge, policy)
    record = {"schema": 1, "reviewer": reviewer.strip(), "basis": basis.strip(), "ts": now_iso(), "binding": binding}
    if routing is not None:
        record.update(review_kind="agent", independent_ref=independent_ref.strip(),
                      evidence_run=routing["evidence_run"], evidence_sha256=routing["evidence_sha256"])
    case["asset_review"] = record
    case["history"] = case.get("history", []) + [{"event": "asset_review", **record}]
    write_json(ws.case_path(case_id), case)
    return case


def preflight_batch(ws, case_ids: list) -> list:
    from .knowledge import KnowledgeStore
    knowledge, policy = KnowledgeStore(ws.root), ws.policy()
    return [require_review(ws, ws.load_case(cid), knowledge, policy=policy) for cid in case_ids]


def capability_issues(case: dict, app) -> list:
    """Validate declarative requires_capabilities and action=capability steps."""
    issues = []
    if "requires_capabilities" in case:
        reqs = case.get("requires_capabilities")
        if not isinstance(reqs, list):
            issues.append({"field": "requires_capabilities", "problem": "requires_capabilities 须为列表"})
        else:
            for i, entry in enumerate(reqs):
                issues += validate_capability_spec(entry, app.id, f"requires_capabilities[{i}]")
    for step, _, where in iter_case_steps(case, app):
        if step.get("action") != "capability":
            continue
        if where.startswith("safe_stop."):
            issues.append({"field": where, "problem": "safe_stop 不允许调用复合原子能力"})
            continue
        issues += validate_capability_spec(step, app.id, where)
    return issues


def case_capability_authorizations(case: dict, app=None) -> list[str]:
    """Return unique side-effect authorizations required by capability preconditions/steps."""
    entries = list(case.get("requires_capabilities") or [])
    if app is not None:
        entries += [step for step, _, _ in iter_case_steps(case, app) if step.get("action") == "capability"]
    else:
        entries += [step for step in (*case.get("steps", []), *case.get("cleanup", []))
                    if isinstance(step, dict) and step.get("action") == "capability"]
    ordered: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        spec = normalize_capability_spec(entry)
        if not spec:
            continue
        for eff in capability_required_authorizations(spec):
            if eff not in seen:
                seen.add(eff)
                ordered.append(eff)
    return ordered


def execution_structure_issues(case: dict, app, *, read_sources=True) -> list:
    """lint、Runner 与选中的复合步骤共用；只核执行结构，不代替资产审核。"""
    from .runtime_data import structure_issues as runtime_data_issues
    issues = (assertion_scope_issues(case, app)
              + read_reference_issues(case, app, sources=read_sources)
              + runtime_data_issues(case, app)
              + capability_issues(case, app))
    seen, runtime_ids, child_counts, root_counts = {}, {}, {}, {}
    main = {s.get("id"): s for s in case.get("steps", []) if isinstance(s.get("id"), str)}
    for i, cleanup in enumerate(case.get("cleanup", [])):
        if "after_dispatch" not in cleanup:
            continue
        owner = cleanup["after_dispatch"]
        source = main.get(owner) if isinstance(owner, str) and owner else None
        target = (source or {}).get("target")
        target = app.targets.get(target) if isinstance(target, str) else target
        if (source is None or source.get("action") not in {"tap", "input"}
                or not isinstance(target, dict) or target.get("side_effect") != "user_data"):
            issues.append({"field": f"cleanup.{cleanup.get('id', f'C{i + 1}')}.after_dispatch",
                           "problem": "须引用本用例顶层tap/input步骤，且其目标明确声明user_data"})

    def reserve(step_id, where):
        if not isinstance(step_id, str) or not step_id:
            issues.append({"field": where, "problem": "步骤 ID 必须为非空字符串"})
        elif step_id in seen:
            issues.append({"field": where, "problem": f"运行步骤 ID {step_id!r} 重复，与 {seen[step_id]} 冲突"})
        else:
            seen[step_id] = where

    for step, parent, where in iter_case_steps(case, app):
        if "require_empty_after_clear" in step and (not isinstance(step["require_empty_after_clear"], bool)
                or step.get("action") != "input" or step.get("clear") is not True):
            issues.append({"field": where + ".require_empty_after_clear",
                           "problem": "须为布尔值，且只允许在显式 clear=true 的 input 上声明"})
        if "submit_enter" in step and (not isinstance(step["submit_enter"], bool)
                or step.get("action") != "input"):
            issues.append({"field": where + ".submit_enter",
                           "problem": "须为布尔值，且只允许在 input 步骤上声明"})
        if "after_dispatch" in step and (parent is not None or not where.startswith("cleanup.")):
            issues.append({"field": where + ".after_dispatch", "problem": "只允许在顶层cleanup声明清理归属"})
        if parent is None:
            source = where.split(".", 1)[0]
            root_counts[source] = root_counts.get(source, 0) + 1
            number = root_counts[source]
            step_id = (f"SAFE{number}" if source == "safe_stop" else
                       step.get("id", f"C{number}" if source == "cleanup" else None))
        else:
            child_counts[id(parent)] += 1
            step_id = f"{runtime_ids[id(parent)]}.{child_counts[id(parent)]}"
        runtime_ids[id(step)], child_counts[id(step)] = step_id, 0
        reserve(step_id, where)
        error = swipe_options_error(step) or swipe_scope_definition_error(step, app)
        if error:
            issues.append({"field": where, "problem": error})
        from .transient import options_error as transient_options_error
        error = transient_options_error(step, app)
        if error:
            issues.append({"field": where + ".capture_transient", "problem": error})
        if step.get("_lint_cycle"):
            issues.append({"field": where, "problem": "flow/recipe 存在递归引用，不能展开执行"})
        # ensure_state 自动添加的终态检查也写入同一 step_results 命名空间。
        if step.get("action") == "ensure_state" and not step.get("_lint_cycle"):
            recipe = app.states.recipes.get(step.get("state"))
            if recipe:
                reserve(f"{step_id}.{len(recipe) + 1}", f"{where}→终态检查")
    for assertion in case.get("assertions", []):
        if assertion.get("type") != "transient_text_seen":
            continue
        source = main.get(assertion.get("at")) or {}
        field = f"assertions.{assertion.get('id', '?')}"
        if "capture_transient" not in source:
            issues.append({"field": field, "problem": "transient_text_seen须绑定本例声明capture_transient的顶层tap"})
        try:
            if not isinstance(assertion.get("pattern"), str) or not assertion["pattern"]:
                raise ValueError("pattern须为非空正则")
            re.compile(assertion["pattern"])
        except (ValueError, re.error) as exc:
            issues.append({"field": field + ".pattern", "problem": str(exc)})
        if "expected" in assertion and type(assertion["expected"]) is not bool:
            issues.append({"field": field + ".expected", "problem": "expected须为布尔值"})
        if "min_count" in assertion and (type(assertion["min_count"]) is not int or assertion["min_count"] < 1):
            issues.append({"field": field + ".min_count", "problem": "min_count须为正整数"})
    return issues


def assertion_scope_issues(case: dict, app) -> list:
    """Registered tree scopes; strict display checks are explicit, positive-only."""
    issues = []
    for assertion in case.get("assertions", []):
        if "strict_visible_text" in assertion:
            strict_field = f"assertions.{assertion.get('id', '?')}.strict_visible_text"
            if (type(assertion["strict_visible_text"]) is not bool
                    or assertion.get("type") not in ("text_present", "text_present_any")
                    or "within" not in assertion):
                issues.append({"field": strict_field, "problem": "strict_visible_text 须为布尔值，"
                               "且只支持带已登记 within 的 text_present/text_present_any"})
        if "within" not in assertion:
            continue
        field = f"assertions.{assertion.get('id', '?')}.within"
        if assertion.get("type") not in ("text_present", "text_absent", "text_present_any"):
            issues.append({"field": field, "problem": "within 只支持 text_present/text_absent/text_present_any"})
        target_id = assertion["within"]
        if not isinstance(target_id, str) or not target_id or target_id not in app.targets:
            issues.append({"field": field, "problem": "within 须引用已登记的容器目标 ID"})
            continue
        target = app.targets[target_id]
        strategies = target.get("strategies") if isinstance(target, dict) else None
        if (not isinstance(strategies, list) or not strategies
                or any(not isinstance(s, dict) or s.get("kind") not in TREE_KINDS
                       or not isinstance(s.get("value"), str) or not s["value"] for s in strategies)):
            issues.append({"field": field, "problem": "within 容器只支持带非空字符串 value 的 text/id/xpath 树定位策略"})
        if assertion.get("type") == "text_present_any":
            values = assertion.get("any")
            if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v for v in values):
                issues.append({"field": field, "problem": "限定范围的 any 须为非空文本列表"})
        elif assertion.get("type") in ("text_present", "text_absent"):
            if not isinstance(assertion.get("text"), str) or not assertion["text"]:
                issues.append({"field": field, "problem": "限定范围的 text 须为非空文本"})
            if "exact" in assertion and type(assertion["exact"]) is not bool:
                issues.append({"field": field, "problem": "限定范围的 exact 须为布尔值"})
    return issues


def hypothesis_targets(case: dict, app, knowledge=None) -> list:
    """实际用到的 hypothesis 目标；资产 lint 传 knowledge 以包含规则的条件前提。"""
    used = []
    for s, _, _ in iter_case_steps(case, app):
        for t in (s.get("target"), relative_scope_target(s)):
            if isinstance(t, str) and (app.targets.get(t) or {}).get("status") == "hypothesis" and t not in used:
                used.append(t)
    for a in case.get("assertions", []):
        for t in (a.get("target"), a.get("within")):
            target = app.targets.get(t) if isinstance(t, str) else None
            if isinstance(target, dict) and target.get("status") == "hypothesis" and t not in used:
                used.append(t)
    _, _, conditions = _condition_references(case, app, knowledge)
    for provider in conditions.values() if isinstance(conditions, dict) else []:
        for t in _provider_target_refs(provider):
            target = app.targets.get(t) if isinstance(t, str) else None
            if isinstance(target, dict) and target.get("status") == "hypothesis" and t not in used:
                used.append(t)
    for state in app.states.states.values():
        for t in (state.get("require_target"), state.get("navigation_context_target")):
            target = app.targets.get(t) if isinstance(t, str) else None
            if isinstance(target, dict) and target.get("status") == "hypothesis" and t not in used:
                used.append(t)
    return used


def _lint_effects(case: dict, app, policy) -> list:
    """副作用相关检查：申请的授权要覆盖实际会点的目标；运动类必须有安全声明；改用户数据必须有清理；
    密钥只能以引用形式写入 secret 输入框；流程与监视参数完整。"""
    import re
    issues = []
    requested = {a["effect"] if isinstance(a, dict) else a for a in case.get("authorizations", [])}
    authorizable = policy.authorizable if policy else set()
    secrets = {k for k, v in (case.get("test_data") or {}).items() if isinstance(v, dict) and "secret" in v}
    for s, parent, where in iter_case_steps(case, app):
        if s.get("action") == "flow":
            spec = app.flows.get(s.get("flow"))
            if spec is None:
                issues.append({"field": where, "problem": f"flows.json 中没有流程 {s.get('flow')}"})
            else:
                if spec.get("status") == "falsified_on_device":
                    issues.append({"field": where, "problem": f"流程 {s['flow']} 已被真机证伪：{spec.get('status_note', '')[:80]}"})
                miss = [p for p in spec.get("params", {}) if p not in (s.get("params") or {})]
                if miss:
                    issues.append({"field": where, "problem": f"流程 {s['flow']} 缺少参数 {miss}"})
        t = s.get("target")
        target = app.targets.get(t) if isinstance(t, str) else (t if isinstance(t, dict) else None)
        eff = (target or {}).get("side_effect")
        if s.get("action") in ("tap", "input") and eff in authorizable and eff not in requested:
            verb = "点击" if s.get("action") == "tap" else "输入到"
            issues.append({"field": where, "problem": f"会{verb} side_effect={eff} 的目标 {t}，但用例 authorizations 未申请 {eff}"})
        if s.get("action") == "tap" and eff == "safe_stop" and untreed_strategies(target):
            issues.append({"field": where, "problem": f"safe_stop 目标 {t} 含非 UI 树策略 {untreed_strategies(target)}，运行时无树会拒绝点击"})
        if s.get("action") == "input" and target is not None:
            text = str(s.get("text", ""))
            pm = re.fullmatch(r"\$\{param:([A-Za-z0-9_]+)\}", text)
            if parent and pm:  # 流程子步骤：按调用方传入的参数值检查
                text = str((parent.get("params") or {}).get(pm.group(1), text))
            ref = re.fullmatch(r"\$\{var:([A-Za-z0-9_]+)\}", text)
            if target.get("secret") and not (ref and ref.group(1) in secrets):
                issues.append({"field": where, "problem": "敏感输入框只能写 ${var:x}，且 x 须在 test_data 中声明为 {\"secret\": NAME}"})
            if ref and ref.group(1) in secrets and not target.get("secret"):
                issues.append({"field": where, "problem": "密钥引用只能写入声明了 secret 的输入框"})
        if s.get("action") == "monitor" and policy:
            cap = policy.max_monitor_s
            if float(s.get("duration_s", 30)) > cap:
                issues.append({"field": where, "problem": f"监视时长超过 policy 上限 {cap}s"})
            for k, v in (s.get("watch") or {}).items():
                try:
                    re.compile(v)
                except re.error as e:
                    issues.append({"field": where, "problem": f"watch.{k} 不是合法正则：{e}"})
            for k in set(s.get("stop_on", [])) | set(s.get("abort_on", [])):
                if k not in (s.get("watch") or {}):
                    issues.append({"field": where, "problem": f"stop_on/abort_on 引用了未定义的 watch 规则 {k}"})
    if "vehicle_motion" in requested and policy:
        from .safety import problems
        issues += problems(case.get("safety"), app, policy)
    for eff in case_capability_authorizations(case, app):
        if eff in authorizable and eff not in requested:
            issues.append({"field": "authorizations",
                           "problem": f"原子能力前置/步骤需要副作用 {eff}，但用例 authorizations 未申请 {eff}"})
    if "user_data" in requested and not case.get("cleanup"):
        issues.append({"field": "cleanup", "problem": "申请了 user_data（收藏/重命名/标签）的用例必须有清理步骤，恢复账号数据"})
    if policy:
        bad = [r for r in requested if r not in authorizable]
        if bad:
            issues.append({"field": "authorizations", "problem": f"{bad} 不可授权（policy 硬禁止）或不是已知副作用类"})
    return issues


def _source_run_ids(source) -> set:
    """Declared identities only; an unparsed ref is neither an ID nor proof of independence."""
    from .observe import observation_number

    if not isinstance(source, dict):
        return set()
    identities = set()
    run = source.get("run")
    if isinstance(run, str) and SOURCE_ID_RE.fullmatch(run):
        identities.add(run)  # Explicit legacy IDs need not use run-/session- prefixes.
    ref = source.get("ref")
    if isinstance(ref, str):
        parts = ref.removeprefix("runs/").split("/obs/")
        name = parts[0]
        try:
            locator = len(parts) == 1 or (len(parts) == 2 and observation_number(parts[1]) is not None)
        except ValueError:  # An oversized integer is an unsupported locator, not a broken lint request.
            locator = False
        if (locator and SOURCE_ID_RE.fullmatch(name)
                and (SOURCE_RUN_RE.fullmatch(name) or (name.startswith("session-") and len(name) > 8))):
            identities.add(name)
    return identities


def oracle_lineage_issues(case: dict, knowledge) -> list:
    """The existing non-advisory Oracle gate, shared by lint and formal preflight."""
    origins = set().union(*(_source_run_ids(source) for source in case.get("sources") or []))
    issues = []
    for assertion in case.get("assertions", []):
        if assertion.get("advisory"):
            continue
        for ref in assertion.get("oracle_refs", []):
            item = knowledge.get(ref)
            source = (item or {}).get("source")
            if (item is not None and item_status(item) in ACTIVE and isinstance(source, dict)
                    and source.get("type") == "observation" and origins & _source_run_ids(source)):
                issues.append({"field": f"assertions.{assertion.get('id')}",
                               "problem": f"判据 {ref} 来自本用例的探索观察，不独立"})
    return issues


def condition_issues(case: dict, app) -> list:
    """条件定义、step.when、assertion.guard 与输入遮挡声明的唯一校验入口；lint 与 Runner 共用。"""
    from .conditions import definitions, validate_definitions, validate_guard, validate_input_obstruction

    def at(prefix, problems):
        return [{"field": prefix + (f".{p['field'].removeprefix('guard.')}" if p.get("field") else ""),
                 "problem": p["problem"]} for p in problems]

    defs = definitions(case, app)
    issues = validate_definitions(defs, app)
    if not isinstance(defs, dict):
        defs = {}  # 结构问题已保留；继续检查其余字段。
    step_ids = {s.get("id") for s in case.get("steps", [])}
    for step, _, where in iter_case_steps(case, app):
        issues += [{**p, "field": where + "." + p["field"]} for p in validate_input_obstruction(step, defs)]
        if "when" in step:
            issues += at(f"{where}.when", validate_guard(step["when"], defs, step_ids))
    for assertion in case.get("assertions", []):
        if "guard" in assertion:
            issues += at(f"assertions.{assertion.get('id')}.guard", validate_guard(assertion["guard"], defs, step_ids))
    return issues


def _navigation_without_cleanup(case: dict, app) -> bool:
    """Bounded opt-in, independent of optional policy and authorization declarations."""
    if (case.get("cleanup_none") is not True or not isinstance(case.get("cleanup_note"), str)
            or not case["cleanup_note"].strip() or case.get("authorizations")):
        return False
    try:
        for step, _, _ in iter_case_steps(case, app, strict=True):
            action = step.get("action")
            if action == "tap":
                target = step.get("target")
                target = app.targets.get(target) if isinstance(target, str) else target
                if not isinstance(target, dict) or target.get("side_effect") != "navigation":
                    return False
            elif action not in {"launch", "stop_app", "back", "home", "resume", "wait", "swipe", "flow", "ensure_state"}:
                return False
    except (ValueError, TypeError, KeyError):
        return False
    return True


def lint(case: dict, app, knowledge, policy=None, runs_dir: Optional[Path] = None) -> list:
    """runs_dir 用于 check-refs：核对 rationale 里「run/会话 + obs」引用是否真的可解析到留存证据。"""
    issues = execution_structure_issues(case, app)
    for k in REQUIRED:
        v = case.get(k)
        if k == "cleanup" and v == [] and _navigation_without_cleanup(case, app):
            continue  # Side-effect cleanup obligations remain enforced by _lint_effects.
        if v is None or v == [] or v == "" or (k == "test_data" and v == {} and not case.get("test_data_none")):
            issues.append({"field": k, "problem": "缺失或为空" + ("（无测试数据请写 test_data_none: true）" if k == "test_data" else "")})
    step_ids = {s.get("id") for s in case.get("steps", [])}
    issues += condition_issues(case, app)
    from .conditions import definitions
    condition_defs = definitions(case, app)
    if not isinstance(condition_defs, dict):
        condition_defs = {}  # 结构问题已在 condition_issues 中报告。
    for k, v in (case.get("test_data") or {}).items():
        if isinstance(v, dict) and v.get("missing_from_session"):
            issues.append({"field": f"test_data.{k}", "problem": "会话没有保留这次输入的原文（不允许输入/敏感框/疑似密钥）："
                                                                 "非敏感数据请直接填值，账号密码改写为 {\"secret\": NAME}"})
    for s, _, where in iter_case_steps(case, app):
        if s["action"] in ("tap", "input"):
            t = s.get("target")
            if isinstance(t, dict):
                # 现场选择器：只用 UI 树策略、且附有"在哪次观测中解析成功"的来源，才可以直接留在用例里
                kinds = {st.get("kind") for st in t.get("strategies", [])}
                if not kinds:
                    issues.append({"field": where, "problem": "内联目标没有定位策略（会话里是坐标点击且无法"
                                                                           "从 UI 树推出选择器）：请补文本/id/xpath 选择器或模板"})
                elif not kinds <= set(TREE_KINDS) or not t.get("observed"):
                    issues.append({"field": where, "problem": "内联目标需只含 text/id/xpath 策略并附 observed 来源"
                                                                           "（会话观测），否则请登记到 targets.json 并评审"})
                elif not (t["observed"].get("node") and t["observed"].get("dispatched")):
                    # 只要求"选择器在现场解析到了唯一节点并实际下发过"，不要求该步通过（缺陷复现步骤本身可能失败）
                    issues.append({"field": where, "problem": f"内联选择器在会话中没有解析成功并下发过"
                                                                           f"（会话结果 {t['observed'].get('outcome')}）：重新观察后"
                                                                           "用能唯一定位的选择器再做一次，或写明理由排除该步"})
            elif not isinstance(t, str) or t not in app.targets:
                issues.append({"field": where, "problem": f"目标 {t} 未登记"})
        if s.get("expect_state_unresolved"):
            issues.append({"field": where, "problem": "终点是未声明状态，缺少可判定的后置条件"})
        if s.get("point") is not None or (isinstance(s.get("target"), dict) and any(
                st.get("kind") == "point" for st in s["target"].get("strategies", []))):
            issues.append({"field": where, "problem": "用例中不能写像素坐标：屏幕尺寸/密度/折叠状态不同坐标就失效，"
                                                                   "请登记为 targets.json 中的文本/xpath/id/模板目标"})
        if s["action"] == "ensure_state" and s.get("state") not in app.states.recipes:
            issues.append({"field": where, "problem": f"没有到达 {s.get('state')} 的 recipe"})
    from .layout import REQUIREMENT_KEYS
    for k in case.get("layout_requirements", {}):
        if k not in REQUIREMENT_KEYS:
            issues.append({"field": "layout_requirements", "problem": f"{k} 不能在启动前判定，可用 {list(REQUIREMENT_KEYS)}；"
                                                                     "是否分栏请写成步骤后的断言"})
    issues += _lint_effects(case, app, policy)
    hyp = hypothesis_targets(case, app, knowledge)
    if hyp:
        issues.append({"field": "targets", "problem": f"用到未经真机校准的假设目标 {hyp}（status=hypothesis）："
                                                      "先在真机上校准选择器并改为 calibrated_on_device，才能晋级"})
    real = [a for a in case.get("assertions", []) if not a.get("advisory")]
    if not real and case.get("assertions"):
        issues.append({"field": "assertions", "problem": "没有非建议类断言"})
    for a in case.get("assertions", []):
        if a.get("at") not in step_ids:
            issues.append({"field": f"assertions.{a.get('id')}", "problem": f"at={a.get('at')} 不是用例中的步骤 ID"})
        if a.get("type") == "ui_copy_match":
            subj = a.get("subject")
            tgt = a.get("target")
            if not isinstance(subj, str) or not subj.strip():
                issues.append({"field": f"assertions.{a.get('id')}.subject", "problem": "ui_copy_match 须指定非空字符串 subject"})
            if not isinstance(tgt, str) or tgt not in app.targets:
                issues.append({"field": f"assertions.{a.get('id')}.target", "problem": f"ui_copy_match 目标 {tgt} 未登记"})
    for src in case.get("sources", []):
        for r in src.get("rejected") or []:
            if r.get("dispatched"):
                issues.append({"field": f"sources.rejected.A{r.get('seq')}",
                               "problem": "已下发过手势/按键的动作被记成了被拒：现场可能已改变，须作为效果未知的步骤保留，"
                                          "或用 --drop 写明理由排除"})
    for s, _, where in iter_case_steps(case, app):
        fs = s.get("from_session") or {}
        if fs.get("effect_unknown") and not s.get("effect_reviewed"):
            issues.append({"field": where, "problem": f"会话里这一步已下发但结果未确认（{fs.get('outcome')}）："
                                                                   "看 obs_after 确认实际效果后写 effect_reviewed，"
                                                                   "或用 --drop 写明理由排除"})
    if any(s.get("type") == "session" for s in case.get("sources", [])) and not case.get("knowledge_used"):
        issues.append({"field": "knowledge_used", "problem": "由会话生成的用例须说明用到了哪些知识、是否适用、怎样映射到动作"
                                                             "（没有可用知识也要写明，例如 [{\"id\": null, \"note\": \"...\"}]）"})
    # Issue #14：支持可解析的 run/session + obs 证据引用，不能一刀切禁止 obs 编号——
    # 不可解析的引用（裸编号、锚点目录未留存该观测）才拦。稳定引用 = 知识 ID / 步骤 ID，
    # 或「run 目录名/会话名 + obs 编号」且证据确实还在。
    for index, k in enumerate(case.get("knowledge_used") or []):
        if not k:
            continue
        if "applicability" in k and (not isinstance(k["applicability"], str)
                                     or k["applicability"] not in ("applies", "unknown", "out_of_scope")):
            issues.append({"field": f"knowledge_used[{index}].applicability", "problem":
                "适用性声明仅可为 applies / unknown / out_of_scope；确认状态写在知识条目，范围和依据写在 rationale。"
                "此声明不替代运行时独立判据适用性判断"})
        bad = unresolvable_obs_refs(str(k.get("rationale") or ""), runs_dir)
        if bad:
            issues.append({"field": "knowledge_used", "problem":
                f"knowledge_used[{k.get('id')}] 的 rationale 引用了不可解析的 obs 证据（{'；'.join(bad)}）："
                "观测编号属于单次运行、重放后会过期。请改引稳定标识（知识 ID / 步骤 ID），"
                "或写成「run 目录名/会话名 + obs 编号」并确保该目录留存了对应观测"})
    for a in real:
        if not a.get("oracle_refs"):
            issues.append({"field": f"assertions.{a.get('id')}", "problem": "缺少 oracle_refs（需求/已确认用例/产品规则）"})
        for r in a.get("oracle_refs", []):
            it = knowledge.get(r)
            if it is None:
                issues.append({"field": f"assertions.{a.get('id')}", "problem": f"判据 {r} 不存在"})
            elif item_status(it) not in ACTIVE:
                issues.append({"field": f"assertions.{a.get('id')}",
                               "problem": f"判据 {r} 的状态 {it.get('status')!r} 已废弃或无效，不能作判据"})
            if it and it.get("condition_requirements") is not None:
                requirements = it["condition_requirements"]
                if not isinstance(requirements, dict) or any(not isinstance(cid, str) or type(value) is not bool
                                                              for cid, value in requirements.items()):
                    issues.append({"field": f"assertions.{a.get('id')}.oracle_refs",
                                   "problem": f"判据 {r} 的 condition_requirements 须为条件 ID 到布尔值的映射"})
                else:
                    for cid in requirements:
                        if cid not in condition_defs:
                            issues.append({"field": f"assertions.{a.get('id')}.oracle_refs",
                                           "problem": f"判据 {r} 的条件 {cid} 没有当前事实 provider，不能用于确定判定"})
    return issues + oracle_lineage_issues(case, knowledge)


def from_exploration(exp: dict, transitions: list, case_id: str, app_id: str) -> dict:
    by_id = {t["id"]: t for t in exp["transitions"]}
    chain = [by_id[t] for t in transitions]
    for a, b in zip(chain, chain[1:]):
        if a["to"] != b["from"]:
            raise ValueError(f"迁移 {a['id']} 的终点 {a['to']} 与 {b['id']} 的起点 {b['from']} 不连续")
    steps = [{"id": "S1", "action": "ensure_state", "state": chain[0]["from"]}]
    for i, t in enumerate(chain, start=2):
        st = {"id": f"S{i}", "action": "tap", "target": t["target"], "timeout_s": 8, "retry": 1, "critical": True,
              "oracle_refs": [], "from_transition": t["id"]}
        if t.get("to_declared"):
            st["expect_state"] = t["to"]
        else:
            st["expect_state_unresolved"] = t["to"]
        steps.append(st)
    return {"id": case_id, "version": 1, "status": "exploration_record", "app": app_id,
            "origin": {"type": "exploration"},
            "title": f"[探索生成] {' → '.join([chain[0]['from']] + [t['to'] for t in chain])}",
            "purpose": "", "preconditions": [f"APP 处于 {chain[0]['from']}"], "env_requirements": {},
            "test_data": {}, "steps": steps, "assertions": [], "cleanup": [],
            "sources": [{"type": "exploration", "run": exp["run_id"], "transitions": transitions,
                         "obs": [o for t in chain for o in (t["obs_before"], t["obs_after"])]}],
            "history": [{"ts": now_iso(), "to": "exploration_record", "why": "由探索迁移生成，待补齐目的/判据/清理"}]}


def _replay_difference_fields(left: dict, right: dict) -> list:
    """Only the top-level ingestion timestamp is disposable, not nested evidence.

    Canonical JSON preserves missing/null and bool/number distinctions that Python
    equality would collapse. Diagnostics expose field names, never evidence values.
    """
    return [key for key in sorted((left.keys() | right.keys()) - {"ts"})
            if key not in left or key not in right or sha256_obj(left[key]) != sha256_obj(right[key])]


def _replay_conflict_reason(conflicts: list) -> str:
    details = "; ".join(f"{c['run_id']} ({', '.join(c['fields'])})" for c in conflicts)
    return f"同一 run_id 的重放证据冲突：{details}；不能作为晋级依据，请核对原始运行材料"


@_case_update
def record_replay(ws, case_id: str, run: dict) -> dict:
    case = ws.load_case(case_id)
    v = run["verdict"]
    summary = {
        "run_id": run["run_id"], "verdict": v["verdict"], "hash": run["case"]["hash"], "deps": run["case"].get("deps"),
        "validation_level": run["validation_level"], "device": run["device_spec"], "ts": now_iso(),
        "failure_signature": v.get("failure_signature", []), "alerts": len(v.get("alerts") or []),
        "not_verified": len(v.get("not_verified") or []), "facts": run.get("facts"),
        "oracle_facts": run.get("oracle_facts"),
        **{k: run[k] for k in ("started", "finished") if k in run},
        "assertions": [{k: a[k] for k in ("id", "result", "advisory", "oracle_refs", "oracle", "facts", "guard", "verified")
                        if k in a} for a in run.get("assertions", [])],
        **{k: v[k] for k in ("execution", "product_verdict", "product_failed", "coverage") if k in v}}
    from .runtime_data import declarations as runtime_declarations, prepare as prepare_runtime_data
    runtime = run.get("runtime_data")
    if runtime_declarations(case) and run["case"]["hash"] == content_hash(case):
        if (not isinstance(runtime, dict) or set(runtime) != {"values", "source", "measured"}
                or runtime.get("source") != "run_arguments" or runtime.get("measured") is not False):
            raise ValueError("运行参数摘要缺失或无效，不能登记本版本重放")
        prepare_runtime_data(case, runtime["values"])
    if isinstance(runtime, dict) and runtime.get("values"):
        summary["runtime_data"] = deepcopy(runtime)
    proof = run.get("preflight_evidence")
    if (_empty_preflight_proof(proof)
            and type(run.get("actions")) is int and run["actions"] == 0
            and run.get("cleanup") == [] and run.get("safety_stops") == []
            and "safety_hold" in run and run["safety_hold"] is None
            and isinstance(run.get("steps"), list) and bool(run["steps"])
            and all(s.get("outcome") == "not_run" and s.get("attempts") == []
                    and s.get("recoveries") == [] and not s.get("final_obs") for s in run["steps"])
            and isinstance(run.get("assertions"), list)
            and all(a.get("result") == "not_run" for a in run["assertions"])):
        summary["preflight_evidence"] = proof.copy()
    previous = [r for r in case.get("replays", []) if r["run_id"] == summary["run_id"]]
    compared = summary
    if previous and all(not ({"started", "finished"} & row.keys()) for row in previous):
        # Only a wholly legacy history permits this no-write retry. A mixed
        # history must keep strict comparison, including every present interval.
        compared = {k: v for k, v in summary.items() if k not in ("started", "finished")}
    if previous and all("preflight_evidence" not in row for row in previous):
        # Idempotent legacy retry must not retroactively reclassify recorded runs.
        compared = {k: v for k, v in compared.items() if k != "preflight_evidence"}
    fields = sorted({field for r in previous for field in _replay_difference_fields(r, compared)})
    if fields:
        raise ValueError(_replay_conflict_reason([{"run_id": summary["run_id"], "fields": fields}]))
    if previous:
        return case  # Idempotent retry: retain first position and original bytes.
    case.setdefault("replays", []).append(summary)
    write_json(ws.case_path(case_id), case)
    return case


def _empty_preflight_proof(proof) -> bool:
    expected = {"schema": 1, "case_execution_started": False, "dispatch_count": 0,
                "product_observations": 0}
    return (isinstance(proof, dict) and proof == expected
            and all(type(proof[k]) is type(value) for k, value in expected.items()))


def _preflight_only_replay(row: dict) -> bool:
    """Only explicit runner evidence exempts an unexecuted attempt, never missing fields."""
    return (row.get("verdict") == "blocked" and not has_execution_error(row)
            and not row.get("alerts") and not row.get("product_failed")
            and row.get("product_verdict") != "failed"
            and _empty_preflight_proof(row.get("preflight_evidence"))
            and all(a.get("result") == "not_run" for a in row.get("assertions") or [])
            and all(a.get("result") == "not_run" for a in (row.get("coverage") or {}).get("assertions") or []))


def _replay_instant(value):
    """Only timezone-aware source times establish an instant, never array order."""
    if not isinstance(value, str):
        return None
    try:
        instant = datetime.fromisoformat(value)
        return instant if instant.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def _replay_interval(row: dict) -> tuple:
    if not ({"started", "finished"} & row.keys()):
        return None, None, None  # Historical summary: no invented start/finish.
    start, finish = (_replay_instant(row.get(k)) for k in ("started", "finished"))
    if start is None or finish is None:
        return None, None, "started/finished 缺失或不是含时区的有效时间"
    if finish < start:
        return None, None, "finished 早于 started，运行区间倒退"
    return start, finish, None


def _replays_after_resets(candidates: list, resets: list) -> tuple:
    """A new run starts strictly after every reset finishes (no total order needed).

    For a wholly untimed legacy reset only, its valid ingestion time is a
    conservative completion upper bound, not an actual finish. Unknown bounds,
    equal timestamps and overlaps cannot establish a subsequent run.
    """
    if not resets:
        return candidates, {}
    bounds, unbounded, legacy = [], [], []
    for row in resets:
        _, finish, error = _replay_interval(row)
        if finish is None and error is None:
            finish = _replay_instant(row.get("ts"))
            if finish is not None:
                legacy.append(row["run_id"])
        if finish is None:
            unbounded.append(row["run_id"])
        else:
            bounds.append(finish)
    boundary = max(bounds) if bounds and not unbounded else None
    accepted, missing, not_after = [], [], []
    for row in candidates:
        start, _, error = _replay_interval(row)
        if start is None or error:
            missing.append(row["run_id"])
        elif boundary is not None and start > boundary:
            accepted.append(row)
        else:
            not_after.append(row["run_id"])
    return accepted, {"resets": [r["run_id"] for r in resets], "unbounded": unbounded,
                      "legacy_upper_bounds": legacy, "missing_intervals": missing, "not_after": not_after}


def _replay_time_reason(timing: dict) -> str:
    parts = ["须以运行 started 严格晚于全部重置运行的完成上界证明先后；相同时间或重叠不算后续"]
    if timing.get("unbounded"):
        parts.append(f"重置运行缺少有效完成上界 {timing['unbounded']}，须核对原始材料")
    if timing.get("missing_intervals"):
        parts.append(f"候选运行缺少有效时间区间 {timing['missing_intervals']}")
    if timing.get("legacy_upper_bounds"):
        parts.append(f"旧摘要录入 ts 仅用作保守完成上界 {timing['legacy_upper_bounds']}，不是实际 finished")
    return "；".join(parts)


def _assertion_replay_coverage(case: dict, rows: list, history: list | None = None) -> dict:
    """Every branch must have its own current, decisive evidence; aggregate pass is insufficient.

    Historical unconditional assets without assertion summaries retain their original
    interpretation. Matching dependency hashes remain mandatory at the caller.
    Explicit N/A adds no evidence, while an unknown/error/not-run occurrence resets
    that assertion's consecutive verified evidence without changing stored history.
    """
    required = [a for a in case.get("assertions", []) if not a.get("advisory")]
    conditional = bool(case.get("conditions")) or any(a.get("guard") for a in required)
    conditional = conditional or any(s.get("when") for s in case.get("steps", []))
    history = rows if history is None else history
    recorded = any("coverage" in row for row in history)
    current_hash = content_hash(case)
    # Historical unconditional replays without per-assertion coverage can only qualify
    # current required assertions if their recorded case hash still matches the current
    # case definition (so adding/editing an assertion cannot reuse unverified history).
    if not conditional and not recorded and rows and all(row.get("hash") == current_hash for row in rows):
        return {"ok": True, "coverage": {}}
    evidence, gaps = {}, []
    for assertion in required:
        aid, candidates, na_candidates, resets = assertion["id"], [], [], []
        optional_na = assertion.get("optional_if_read_absent") is True
        has_assertion_guard = bool(assertion.get("guard"))
        expected_spec_hash = assertion_spec_hash(assertion)
        eligible = {row["run_id"] for row in rows}
        all_results = set()
        for row in history:
            if _preflight_only_replay(row):
                continue
            coverage = row.get("coverage") or {}
            actual = next((a for a in coverage.get("assertions") or [] if a.get("id") == aid), None)
            spec_ok = (actual is not None and (
                actual.get("spec_hash") == expected_spec_hash
                if "spec_hash" in actual
                else row.get("hash") == current_hash
            ))
            if (spec_ok and actual.get("verified") is True and actual.get("applicable") is True
                    and actual.get("result") in ("pass", "fail") and not has_execution_error(row) and not row.get("alerts")):
                if row["run_id"] in eligible:
                    candidates.append(row)
                    all_results.add(actual["result"])
            elif (spec_ok and actual.get("result") == "not_applicable"
                  and actual.get("applicable") is False and not has_execution_error(row) and not row.get("alerts")):
                guard_info = actual.get("guard")
                guard_passed = (
                    isinstance(guard_info, dict) and guard_info.get("status") == "true"
                    if has_assertion_guard
                    else (guard_info is None or (isinstance(guard_info, dict) and guard_info.get("status") == "true"))
                )
                if optional_na and guard_passed and row["run_id"] in eligible:
                    na_candidates.append(row)
                continue
            else:
                resets.append(row)
        verified, timing = _replays_after_resets(candidates, resets)
        if optional_na:
            stable_optional, opt_timing = _replays_after_resets(candidates + na_candidates, resets)
            na_ids = {r["run_id"] for r in na_candidates}
            evidence[aid] = {
                "count": len(verified),
                "not_applicable_count": sum(1 for r in stable_optional if r["run_id"] in na_ids),
                "optional_if_read_absent": True,
                "runs": [r["run_id"] for r in stable_optional],
                "results": sorted(all_results),
            }
            if opt_timing:
                evidence[aid]["timing"] = opt_timing
            if len(stable_optional) < 2:
                gaps.append(f"{aid}（可选读取断言）仅 {len(stable_optional)} 次稳定确定重放（需至少 2 次适用或一致不适用；未知/异常/未执行不计覆盖）")
                if opt_timing:
                    gaps.append(_replay_time_reason(opt_timing))
            elif len(all_results) > 1:
                gaps.append(f"{aid} 的确定断言结果不一致 {sorted(all_results)}")
            continue
        evidence[aid] = {"count": len(verified), "runs": [a["run_id"] for a in verified],
                         "results": sorted(all_results)}
        if timing:
            evidence[aid]["timing"] = timing
        if len(verified) < 2:
            gaps.append(f"{aid} 仅 {len(verified)} 次适用且 verified 的确定重放（需至少 2 次；不涉及/未知/异常/未执行不计覆盖）")
            if timing:
                gaps.append(_replay_time_reason(timing))
        elif len(all_results) != 1:
            gaps.append(f"{aid} 的确定断言结果不一致 {sorted(all_results)}")
    if required and not gaps and not any(ev["count"] >= 2 for ev in evidence.values()):
        gaps.append("至少须有 1 条必选断言完成 ≥2 次适用且 verified 的确定重放，不能仅凭全部不适用晋级")
    return {"ok": not gaps, "coverage": evidence, "why": "；".join(gaps)}


def _index_and_validate_replays(history: list) -> tuple[dict, Optional[dict]]:
    runs, differences = {}, {}
    for row in history:
        run_id = row["run_id"]
        if run_id not in runs:
            runs[run_id] = row
        else:
            fields = _replay_difference_fields(runs[run_id], row)
            if fields:
                differences.setdefault(run_id, set()).update(fields)
    base = {"replays": list(runs), "count": len(runs)}
    if differences:
        conflicts = [{"run_id": run_id, "fields": sorted(fields)} for run_id, fields in differences.items()]
        return runs, {**base, "ok": False, "conflicts": conflicts, "why": _replay_conflict_reason(conflicts)}
    timing_issues = [{"run_id": row["run_id"], "reason": error} for row in runs.values()
                     if (error := _replay_interval(row)[2])]
    if timing_issues:
        return runs, {**base, "ok": False, "timing_issues": timing_issues,
                      "why": "重放运行时间无效：" + "；".join(f"{i['run_id']} ({i['reason']})" for i in timing_issues)}
    return runs, None


def _verify_regression_oracles(case: dict, rows: list[dict], knowledge, allow_offline: bool) -> None:
    # 判据适用性按计入晋级/恢复的重放里实际测到的事实判断（优先真机）
    ordered = sorted(rows, key=lambda r: (r["validation_level"] == "real_device", r["ts"]))
    for assertion in [a for a in case["assertions"] if not a.get("advisory")]:
        aid = assertion["id"]
        candidates = []
        for row in ordered:
            actual = next((a for a in (row.get("coverage") or {}).get("assertions") or [] if a.get("id") == aid), None)
            if actual and not (actual.get("verified") is True and actual.get("applicable") is True):
                continue
            snapshot = next((a for a in row.get("assertions") or [] if a.get("id") == aid), {})
            # New runs bind Oracle facts at assertion time. Never restore a
            # business --env declaration from the legacy flat run facts.
            facts = snapshot.get("facts")
            if facts is None:
                facts = row.get("oracle_facts")
            if facts is None and "coverage" not in row:
                facts = row.get("facts")
            candidates.append((row, snapshot, facts or {}))
        if not candidates:
            if assertion.get("optional_if_read_absent") is True:
                fallback_facts = ordered[-1].get("oracle_facts") or {}
                st = knowledge.oracle_status(assertion["oracle_refs"], facts=fallback_facts)
                if st["status"] != "confirmed":
                    raise PermissionError(f"断言 {aid} 判据未全部确认：{st['reason']}")
                continue
            raise PermissionError(f"断言 {aid} 没有适用且已验证的判据上下文")
        _, snapshot, facts = candidates[-1]
        st = knowledge.oracle_status(assertion["oracle_refs"], facts=facts)
        if st["status"] != "confirmed":
            raise PermissionError(f"断言 {aid} 判据未全部确认：{st['reason']}")
        # The runtime snapshot also records conditional scope and conflicts;
        # a coarse app/build fact map cannot replace that evidence.
        if snapshot.get("oracle") and snapshot["oracle"].get("status") != "confirmed":
            raise PermissionError(f"断言 {aid} 重放时的判据未确认或不适用")
    if not allow_offline and not any(r["validation_level"] == "real_device" for r in ordered):
        raise PermissionError("没有真机重放；如确需仅凭离线回放晋级，请显式 --allow-offline 并在评审中说明")


def replay_basis(case: dict, deps: Optional[str] = None) -> dict:
    """用例成熟度与产品状态分开判断（废除 content_hash / dependency_hash 对历史有效重放的连坐清空）。
    最近一次待确认/阻塞的重放之后至少 2 次来自不同运行、结论确定的重放，且所有确定结论一致：
    全部通过 → conforming；全部失败且失败特征相同 → known_failure（需登记缺陷单）。"""
    h = content_hash(case)
    history = case.get("replays", [])
    runs, err = _index_and_validate_replays(history)
    out = {"hash": h, "replays": list(runs), "count": len(runs)}
    if err is not None:
        return {"hash": h, **err}
    stale_rows = [
        r for r in history
        if isinstance(r.get("hash"), str) and r.get("hash") and r.get("hash") != h
    ]
    stale_hashes = sorted({r["hash"] for r in stale_rows})

    def _with_version_diff(payload: dict) -> dict:
        if not stale_hashes:
            return payload
        stale_count = len(stale_rows)
        vd = {
            "current_hash": h,
            "replays_found": stale_count,
            "replays_bound_to": stale_hashes,
            "action": "用例内容已变更，需在新版本下重新执行至少 2 次 --record-replay",
        }
        suffix = f"（另有 {stale_count} 条历史重放绑定旧内容版本 {stale_hashes}，用例内容已变更，需在新版本下重新执行至少 2 次 --record-replay）"
        return {**payload, "version_diff": vd, "why": payload["why"] + suffix}

    if len(runs) < 2:
        return _with_version_diff({**out, "ok": False, "why": f"当前内容版本 {h} 下的重放不足 2 次（现有 {len(runs)}）"})
    # 待确认/阻塞/含人工接管信号的重放后重新计独立重放次数；之前的确定结论仍参与全版本一致性核对。
    # 判据确认或偶发人工接管/恢复之前的运行因此不会永久挡住晋级，只要求在其完成之后完成 ≥2 次干净重放
    order = list(runs.values())  # Preserve stored history, not an execution order.
    decisive = [r for r in order if r["verdict"] in ("passed", "failed") and not has_execution_error(r) and not r.get("alerts")]
    resets = [r for r in order if r not in decisive and not _preflight_only_replay(r)]
    rows, timing = _replays_after_resets(decisive, resets)
    out["ignored"] = [{"run_id": r["run_id"], "verdict": r["verdict"],
                       **({"reason": "alerts_manual_intervention"} if r.get("alerts") else
                          {"reason": "preflight_only_no_product_evidence"} if _preflight_only_replay(r) else {})}
                      for r in order if r not in rows]
    if timing:
        out["timing"] = timing
    if len(rows) < 2:
        why = f"当前内容版本 {h} 下给出确定结论的重放不足 2 次（现有 {len(rows)}）：重放不足"
        if resets:
            alert_note = "（含人工接管信号）" if any(r.get("alerts") for r in resets) else ""
            why = (f"当前内容版本 {h} 下不确定重放{alert_note}之后给出确定结论的重放只有 {len(rows)} 次："
                   f"重放不足，需至少 2 次；{_replay_time_reason(timing)}")
        return _with_version_diff({**out, "ok": False, "why": why})
    out["replays"] = [r["run_id"] for r in rows]
    coverage = _assertion_replay_coverage(case, rows, order)
    out["coverage"] = coverage["coverage"]
    if not coverage["ok"]:
        return _with_version_diff({**out, "ok": False, "why": "断言分支重放不足或不一致：" + coverage["why"]})
    if coverage["coverage"]:
        qualified_ids = {rid for ev in coverage["coverage"].values() for rid in ev.get("runs") or []}
        qualifying_rows = [r for r in rows if r["run_id"] in qualified_ids]
    else:
        qualifying_rows = rows
    out["replays"] = [r["run_id"] for r in qualifying_rows]
    verdicts = {r["verdict"] for r in decisive}  # 早于不确定运行的确定结论也要一致，否则说明不稳定
    if verdicts == {"passed"}:
        return {**out, "ok": True, "product": "conforming", "rows": qualifying_rows}
    if verdicts == {"failed"}:
        sigs = {tuple(r.get("failure_signature") or []) for r in decisive}
        if len(sigs) == 1 and next(iter(sigs)):
            return {**out, "ok": True, "product": "known_failure", "signature": list(next(iter(sigs))), "rows": qualifying_rows}
        return {**out, "ok": False, "why": f"失败重放的失败特征不一致 {sorted(sigs)}：还不能稳定复现"}
    return {**out, "ok": False, "why": f"重放结论不一致或不确定 {sorted(verdicts)}：还不能稳定复测"}


def known_failure_recovery_basis(case: dict) -> dict:
    """DEC-248 受控恢复前置核验：regression + known_failure 须有最近一次失败/重置之后 ≥2 次干净通过重放。"""
    if case.get("status") != "regression" or (case.get("product_status") or {}).get("status") != "known_failure":
        return {"ok": False, "why": "仅处于 regression 且 product_status=known_failure 的用例可执行已知失败恢复"}
    h = content_hash(case)
    history = case.get("replays", [])
    runs, err = _index_and_validate_replays(history)
    if err is not None:
        return {"hash": h, **err}
    order = list(runs.values())
    passed_decisive = [r for r in order if r.get("verdict") == "passed" and not has_execution_error(r) and not r.get("alerts")]
    blockers = [r for r in order if r not in passed_decisive and not _preflight_only_replay(r)]
    post_fix, timing = _replays_after_resets(passed_decisive, blockers)
    if len(post_fix) < 2:
        why = f"最近一次失败/重置之后仅 {len(post_fix)} 次干净通过重放（恢复为 conforming 须至少 2 次恢复后通过重放）"
        if blockers and timing:
            why += f"；{_replay_time_reason(timing)}"
        return {"ok": False, "hash": h, "replays": [r["run_id"] for r in post_fix],
                **({"timing": timing} if timing else {}), "why": why}
    coverage = _assertion_replay_coverage(case, post_fix, post_fix)
    if not coverage["ok"] or any("fail" in (ev.get("results") or ()) for ev in coverage["coverage"].values()):
        return {"ok": False, "hash": h, "replays": [r["run_id"] for r in post_fix],
                "coverage": coverage["coverage"], "why": "恢复期断言覆盖不足或仍含失败：" + coverage["why"]}
    if coverage["coverage"]:
        qualified_ids = {rid for ev in coverage["coverage"].values() for rid in ev.get("runs") or []}
        qualifying_rows = [r for r in post_fix if r["run_id"] in qualified_ids]
    else:
        qualifying_rows = post_fix
    return {"ok": True, "hash": h, "replays": [r["run_id"] for r in qualifying_rows],
            "coverage": coverage["coverage"], "rows": qualifying_rows}


@_case_update
def recover_known_failure(ws, case_id: str, knowledge, *, reviewer: str, basis: str,
                          allow_offline: bool = False, dry_run: bool = False, app=None,
                          policy=None, context=None, engine_files=None) -> dict:
    """将已知产品缺陷用例（regression + known_failure）在修复后受控恢复为 conforming，完整保留历史失败重放。"""
    case = ws.load_case(case_id)
    if dry_run:
        case = deepcopy(case)
    reviewer_s = reviewer.strip() if isinstance(reviewer, str) else ""
    basis_s = basis.strip() if isinstance(basis, str) else ""
    if not reviewer_s or not basis_s:
        raise PermissionError("已知失败恢复必须提供非空评审人 --reviewer 与依据 --basis")
    app = app or ws.app(case["app"])
    policy = policy or ws.policy()
    require_review(ws, case, knowledge, app=app, policy=policy, context=context, engine_files=engine_files)
    issues = lint(case, app, knowledge, policy)
    if issues:
        raise PermissionError(f"用例存在校验问题，不能恢复：{issues}")
    rec = known_failure_recovery_basis(case)
    if not rec["ok"]:
        raise PermissionError(rec["why"])
    _verify_regression_oracles(case, rec["rows"], knowledge, allow_offline)
    old_ps = deepcopy(case.get("product_status") or {})
    ts = now_iso()
    new_ps = {
        "status": "conforming",
        "since_hash": rec["hash"],
        "recovered_from": {
            "status": "known_failure",
            "issue": old_ps.get("issue"),
            "signature": old_ps.get("signature"),
            "since_hash": old_ps.get("since_hash"),
            "reviewer": reviewer_s,
            "basis": basis_s,
            "ts": ts,
            "replays": rec["replays"],
        },
    }
    if dry_run:
        return {"case": case_id, "from_product_status": "known_failure", "to_product_status": "conforming",
                "hash": rec["hash"], "replays": rec["replays"], "product_status": new_ps}
    case["product_status"] = new_ps
    case["history"] = case.get("history", []) + [{
        "ts": ts,
        "event": "known_failure_recovered",
        "from_product_status": "known_failure",
        "to_product_status": "conforming",
        "known_issue": old_ps.get("issue"),
        "by": reviewer_s,
        "basis": basis_s,
        "hash": rec["hash"],
        "replays": rec["replays"],
    }]
    write_json(ws.case_path(case_id), case)
    return case


def _verify_human_verified_oracles(case: dict, knowledge) -> None:
    real = [a for a in case.get("assertions", []) if not a.get("advisory")]
    if not real:
        raise PermissionError("人工看图直通晋级至少需要 1 条非建议类断言")
    conflicted = {k for ids in knowledge.conflicts({"app": case["app"]}).values() for k in ids}
    for assertion in real:
        aid = assertion.get("id")
        refs = assertion.get("oracle_refs") or []
        if not refs:
            raise PermissionError(f"断言 {aid} 缺少 oracle_refs，不能人工看图直通晋级")
        for ref in refs:
            item = knowledge.get(ref)
            if item is None:
                raise PermissionError(f"断言 {aid} 引用的判据 {ref} 不存在")
            if item.get("kind") in NOT_ORACLE_KINDS:
                raise PermissionError(f"断言 {aid} 引用的 {ref} 类型为 {item.get('kind')!r}，不能作为判据")
            if item_status(item) != "confirmed":
                raise PermissionError(f"断言 {aid} 引用的判据 {ref} 尚未确认（status={item.get('status')!r}）")
            if ref in conflicted:
                raise PermissionError(f"断言 {aid} 引用的判据 {ref} 在 {case['app']} 范围内存在冲突")
            applies_to = item.get("applies_to")
            if isinstance(applies_to, dict) and applies_to.get("app") and applies_to["app"] != case["app"]:
                raise PermissionError(
                    f"断言 {aid} 引用的判据 {ref} 仅适用于 {applies_to['app']!r}，不适用于 {case['app']!r}"
                )


@_case_update
def promote(ws, case_id: str, to: str, knowledge, reviewer: Optional[str] = None, allow_offline: bool = False,
            known_issue: Optional[str] = None, *, dry_run: bool = False, app=None, policy=None, context=None,
            engine_files=None, human_verified: bool = False, basis: Optional[str] = None) -> dict:
    case = ws.load_case(case_id)
    if dry_run:
        case = deepcopy(case)  # A cached/custom workspace must remain read-only too.
    app = app or ws.app(case["app"])
    policy = policy or ws.policy()
    require_review(ws, case, knowledge, app=app, policy=policy, context=context, engine_files=engine_files)
    cur = case.get("status", "draft")
    if human_verified:
        if to != "regression":
            raise PermissionError("人工看图直通晋级仅支持 --to regression")
        if cur not in ("candidate", "replay_verified"):
            raise PermissionError(
                f"不能从 {cur} 人工看图直通晋级到 {to}（允许：candidate / replay_verified → regression）"
            )
        reviewer_s = reviewer.strip() if isinstance(reviewer, str) else ""
        basis_s = basis.strip() if isinstance(basis, str) else ""
        if not reviewer_s or not basis_s:
            raise PermissionError("人工看图直通晋级必须提供非空评审人 --reviewer 与依据 --basis")
        issues = lint(case, app, knowledge, policy)
        if issues:
            raise PermissionError(f"用例不完整，不能晋级：{issues}")
        _verify_human_verified_oracles(case, knowledge)
        h = content_hash(case)
        if known_issue:
            case["product_status"] = {
                "status": "known_failure",
                "issue": known_issue,
                "since_hash": h,
                "verification_mode": "human_verified",
                "reviewer": reviewer_s,
                "basis": basis_s,
            }
        else:
            case["product_status"] = {
                "status": "conforming",
                "since_hash": h,
                "verification_mode": "human_verified",
                "reviewer": reviewer_s,
                "basis": basis_s,
            }
        if dry_run:
            return {
                "case": case_id,
                "from": cur,
                "to": to,
                "hash": h,
                "verification_mode": "human_verified",
                "basis": basis_s,
                "product_status": case["product_status"],
            }
        case["history"] = case.get("history", []) + [{
            "ts": now_iso(),
            "from": cur,
            "to": to,
            "by": reviewer_s,
            "hash": h,
            "verification_mode": "human_verified",
            "basis": basis_s,
            "product_status": case["product_status"]["status"],
        }]
        case["status"] = to
        write_json(ws.case_path(case_id), case)
        return case
    if NEXT.get(cur) != to:
        raise PermissionError(f"不能从 {cur} 晋级到 {to}（允许：{cur} → {NEXT.get(cur)}）")
    issues = lint(case, app, knowledge, policy)
    if issues:
        raise PermissionError(f"用例不完整，不能晋级：{issues}")
    h = content_hash(case)
    basis_info = replay_basis(case, dependency_hash(case, app, knowledge)) if to in ("replay_verified", "regression") else {"replays": []}
    if to in ("replay_verified", "regression"):
        # regression 也按当前内容版本重新核对：replay_verified 之后改过步骤/断言/授权，旧重放不再作数
        if not basis_info["ok"]:
            raise PermissionError(basis_info["why"])
        if basis_info["product"] == "known_failure":
            if not (known_issue or (case.get("product_status") or {}).get("issue")):
                raise PermissionError("重放稳定复现产品失败：请用 --known-issue <缺陷单/Issue> 登记；不要改预期把缺陷变成通过")
            case["product_status"] = {"status": "known_failure", "signature": basis_info["signature"],
                                      "issue": known_issue or case["product_status"]["issue"], "since_hash": h}
        else:
            case["product_status"] = {"status": "conforming", "since_hash": h}
    if to == "regression":
        if not reviewer:
            raise PermissionError("晋级正式回归用例需要评审人 --reviewer")
        _verify_regression_oracles(case, basis_info["rows"], knowledge, allow_offline)
    if dry_run:
        return {"case": case_id, "from": cur, "to": to, "hash": h, "replays": basis_info["replays"],
                "product_status": case.get("product_status")}
    case["history"] = case.get("history", []) + [{"ts": now_iso(), "from": cur, "to": to, "by": reviewer,
                                                   "hash": h, "replays": basis_info["replays"],
                                                   "product_status": (case.get("product_status") or {}).get("status")}]
    case["status"] = to
    write_json(ws.case_path(case_id), case)
    return case


def load_exploration(ws, run_id: str) -> dict:
    return read_json(ws.runs_dir / run_id / "exploration.json")
