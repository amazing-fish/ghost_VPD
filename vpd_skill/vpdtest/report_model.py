"""只读报告视图模型（单源投影层）。

设计边界：
- 仅将已落盘的 run / exploration / suite / session / diagnostic 字典投影为结构化视图数据。
- 绝不修改输入字典，绝不重新判定结论，绝不访问设备或文件系统。
- 供 report.py (Markdown)、report_html.py (离线单文件 HTML) 以及后续 Console /api/runs/<id>/view 共享。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import PurePosixPath, PureWindowsPath
import re
from typing import Any, Optional

from .verdict import LABEL as VERDICT_LABEL

_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SAFE_SUITE_CHILD_REL_RE = re.compile(r"^cases/([A-Za-z0-9][A-Za-z0-9._-]{0,127})$")
_SAFE_NESTED_RUN_ID_RE = re.compile(r"^suite-[A-Za-z0-9._-]+/cases/([A-Za-z0-9][A-Za-z0-9._-]{0,127})$")

SCHEMA_VERSION = 1

OUTCOME: dict[str, str] = {
    "passed": "通过",
    "passed_after_adaptation": "通过（定位适配）",
    "passed_after_recovery": "通过（经恢复）",
    "fail_candidate": "失败候选",
    "error": "执行错误",
    "blocked": "阻塞",
    "not_run": "未执行",
    "skipped": "未执行（操作条件不满足）",
    "pending": "待确认",
}

RESULT: dict[str, str] = {
    **VERDICT_LABEL,
    "pass": "通过",
    "fail": "失败",
    "undeterminable": "不可判定",
    "not_run": "未执行",
    "not_verified": "未验证",
}

CONDITION: dict[str, str] = {
    "true": "满足",
    "false": "明确不满足",
    "unknown": "未知",
    "error": "取证异常",
}

RUN_SECTION_ORDER: tuple[str, ...] = (
    "case_spec",
    "verdict_evidence",
    "findings",
    "not_verified",
    "cleanup",
    "preflight_env",
    "transient_captures",
    "measurements",
    "authorization",
    "safety_stops",
    "monitor_timelines",
    "first_anomaly",
    "capability_preconditions",
    "steps",
    "assertions",
    "coverage",
    "selection_evidence",
    "ui_alerts",
    "knowledge",
    "suggestions",
    "experience_candidates",
    "system_dialogs",
    "metrics",
)

BANNER_CODES: tuple[str, ...] = (
    "local_retention_notice",
    "handoff_alert",
    "experience_error",
    "safety_stop_unconfirmed",
    "goal",
    "product_status_stale",
    "known_issue",
    "informal",
    "asset_review",
    "asset_lineage_issue",
    "asset_revoked",
    "recovered_adapted",
    "corrupt_evidence_fallback",
    "cleanup_incomplete",
)

LOCAL_RETENTION_TITLE = "本地留存红线"
LOCAL_RETENTION_MESSAGE = (
    "本报告为工作机本地执行证据（含关键点真机截图），严禁上传至 GitHub Issue / PR 或公网仓库，"
    "亦禁止与 report-for-human@v2.1.0 决策汇报混用。"
)

_ENV_HINTS: dict[str, str] = {
    "layout": "换用满足该形态的设备或窗口状态",
    "secret": "设置对应环境变量后重跑，不要写进用例",
    "authorize": "确认后由人在命令行显式授权",
}

_COVERAGE_DISCLAIMER = "不涉及、未知、执行异常与未执行均不能作为该分支已验证的证据。"


def clean_str(value: Any, default: str = "") -> str:
    """Convert optional values to text without leaking literal 'None'."""
    if value is None:
        return default
    text = str(value)
    return text if text != "" else default


def safe_rel_href(rel_path: Optional[str]) -> Optional[str]:
    """Allow only clean relative local evidence links (strips whitespace; rejects schemes, //, absolute paths, and '..')."""
    if not rel_path or not isinstance(rel_path, str):
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in rel_path):
        return None
    raw = rel_path.strip()
    if not raw:
        return None
    norm = raw.replace("\\", "/")
    if norm.startswith("/") or _SCHEME_RE.match(norm):
        return None
    pp, wp = PurePosixPath(norm), PureWindowsPath(raw)
    if pp.drive or pp.root or pp.anchor or wp.drive or wp.root or wp.anchor:
        return None
    if ".." in pp.parts or ".." in wp.parts:
        return None
    return norm


def safe_sibling_report_href(run_id: str, filename: str) -> Optional[str]:
    """Build ../<run_id>/<filename> only when run_id matches [A-Za-z0-9._-]+ and is not . or .."""
    if not isinstance(run_id, str) or not _SAFE_RUN_ID_RE.fullmatch(run_id):
        return None
    if run_id in (".", ".."):
        return None
    if filename not in ("report.html", "report.md"):
        return None
    return f"../{run_id}/{filename}"


def safe_suite_child_report_href(run_id: str, filename: str, run_rel: Optional[str] = None) -> Optional[str]:
    """Build cases/<child>/<filename> for nested suite runs, or ../<run_id>/<filename> for legacy flat runs."""
    if filename not in ("report.html", "report.md"):
        return None
    if isinstance(run_rel, str):
        m_rel = _SAFE_SUITE_CHILD_REL_RE.fullmatch(run_rel.replace("\\", "/"))
        if m_rel and ".." not in m_rel.group(1):
            return f"cases/{m_rel.group(1)}/{filename}"
    if isinstance(run_id, str):
        m_nested = _SAFE_NESTED_RUN_ID_RE.fullmatch(run_id.replace("\\", "/"))
        if m_nested and ".." not in m_nested.group(1):
            return f"cases/{m_nested.group(1)}/{filename}"
        return safe_sibling_report_href(run_id, filename)
    return None


def _normalize_case_spec(raw_spec: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw_spec, dict):
        return None
    norm_goal = clean_str(raw_spec.get("goal"))
    norm_pre = [clean_str(p) for p in (raw_spec.get("preconditions") or []) if clean_str(p)]
    norm_steps = [
        {"id": clean_str(s.get("id")), "action": clean_str(s.get("action")), "desc": clean_str(s.get("desc"))}
        for s in (raw_spec.get("steps") or []) if isinstance(s, dict)
    ]
    norm_expected = [
        {"id": clean_str(a.get("id")), "at": clean_str(a.get("at")), "desc": clean_str(a.get("desc"))}
        for a in (raw_spec.get("expected") or []) if isinstance(a, dict)
    ]
    if not (norm_goal or norm_pre or norm_steps or norm_expected):
        return None
    return {
        "goal": norm_goal,
        "preconditions": norm_pre,
        "steps": norm_steps,
        "expected": norm_expected,
    }


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@dataclass(frozen=True)
class Banner:
    code: str
    severity: str  # "critical" | "warn" | "info"
    title: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EvidenceItem:
    role: str
    result: str
    result_label: str
    obs_id: str
    state: str
    foreground: str
    screenshot: Optional[str]
    screenshot_status: str
    screenshot_reason: str
    sha256: str
    screen_cover: dict[str, Any]
    reason: str
    fallback_from_corrupt: bool
    corrupt_observations_skipped: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_EVIDENCE_SEVERITY: dict[str, int] = {
    "error": 5,
    "failed": 4,
    "fail": 4,
    "blocked": 3,
    "pending": 2,
    "not_applicable": 1,
    "passed": 0,
    "pass": 0,
}


def group_evidence_items(entries: list[Any]) -> list[dict[str, Any]]:
    """Group evidence items sharing the same (obs_id, screenshot, screenshot_status) frame while preserving order."""
    grouped: list[list[dict[str, Any]]] = []
    group_idx: dict[tuple[str, str, str], int] = {}
    for raw in entries:
        e = raw.to_dict() if isinstance(raw, EvidenceItem) else (raw if isinstance(raw, dict) else {})
        oid = clean_str(e.get("obs_id"), "—")
        status = clean_str(e.get("screenshot_status"), "unavailable")
        rel = e.get("screenshot") if isinstance(e.get("screenshot"), str) else None
        if status == "ok" and rel:
            key = (oid, rel.replace("\\", "/"), status)
            if key in group_idx:
                grouped[group_idx[key]].append(e)
            else:
                group_idx[key] = len(grouped)
                grouped.append([e])
        else:
            grouped.append([e])

    out: list[dict[str, Any]] = []
    for group in grouped:
        lead = group[0]
        roles: list[str] = []
        result_labels: list[str] = []
        reasons: list[tuple[str, str]] = []
        seen_reasons: set[tuple[str, str]] = set()
        unique_reasons: list[str] = []
        skipped_all: list[str] = []
        any_fallback = False
        worst_res = clean_str(lead.get("result") or lead.get("verdict"), "pending")
        worst_label = clean_str(lead.get("result_label")) or RESULT.get(worst_res, worst_res)
        worst_rank = _EVIDENCE_SEVERITY.get(worst_res, 2)
        sha256 = ""
        state = ""
        foreground = ""
        screen_cover: dict[str, Any] = {}
        for e in group:
            r_name = clean_str(e.get("role"), "evidence")
            if r_name not in roles:
                roles.append(r_name)
            r_res = clean_str(e.get("result") or e.get("verdict"), "pending")
            r_label = clean_str(e.get("result_label")) or RESULT.get(r_res, r_res)
            if r_label not in result_labels:
                result_labels.append(r_label)
            r_rank = _EVIDENCE_SEVERITY.get(r_res, 2)
            if r_rank > worst_rank:
                worst_rank = r_rank
                worst_res = r_res
                worst_label = r_label
            r_reason = clean_str(e.get("reason"))
            if r_reason and (r_name, r_reason) not in seen_reasons:
                seen_reasons.add((r_name, r_reason))
                reasons.append((r_name, r_reason))
                if r_reason not in unique_reasons:
                    unique_reasons.append(r_reason)
            if e.get("fallback_from_corrupt"):
                any_fallback = True
            raw_skipped = e.get("corrupt_observations_skipped")
            if isinstance(raw_skipped, (list, tuple)):
                for sid in raw_skipped:
                    s_txt = str(sid) if sid is not None else ""
                    if s_txt and s_txt not in skipped_all:
                        skipped_all.append(s_txt)
            if not sha256 and clean_str(e.get("sha256")):
                sha256 = clean_str(e.get("sha256"))
            if not state and clean_str(e.get("state")):
                state = clean_str(e.get("state"))
            if not foreground and clean_str(e.get("foreground")):
                foreground = clean_str(e.get("foreground"))
            if not screen_cover and isinstance(e.get("screen_cover"), dict) and e.get("screen_cover"):
                screen_cover = dict(e["screen_cover"])

        if len(roles) == 1:
            role_summary = f"`{roles[0]}`"
        elif len(roles) <= 5:
            role_summary = " · ".join(f"`{r}`" for r in roles)
        else:
            role_summary = f"`{roles[0]}` · `{roles[1]}` 等 {len(roles)} 项"

        out.append({
            "roles": roles,
            "role_summary": role_summary,
            "result": worst_res,
            "result_label": worst_label,
            "result_labels": result_labels,
            "obs_id": clean_str(lead.get("obs_id"), "—"),
            "state": state,
            "foreground": foreground,
            "screenshot": lead.get("screenshot") if isinstance(lead.get("screenshot"), str) else None,
            "screenshot_status": clean_str(lead.get("screenshot_status"), "unavailable"),
            "screenshot_reason": clean_str(lead.get("screenshot_reason")),
            "sha256": sha256,
            "screen_cover": screen_cover,
            "fallback_from_corrupt": any_fallback,
            "corrupt_observations_skipped": skipped_all,
            "reasons": reasons,
            "unique_reasons": unique_reasons,
            "items": group,
        })
    return out


@dataclass(frozen=True)
class RunReportModel:
    schema_version: int
    header: dict[str, Any]
    banners: list[Banner]
    meta: list[dict[str, Any]]
    case_spec: Optional[dict[str, Any]]
    evidence: list[EvidenceItem]
    findings: list[dict[str, Any]]
    not_verified: list[dict[str, Any]]
    cleanup_summary: dict[str, Any]
    preflight_unmet: dict[str, Any]
    transient_captures: list[dict[str, Any]]
    measurements: list[dict[str, Any]]
    authorization: dict[str, Any]
    safety_stops: list[dict[str, Any]]
    monitor_timelines: list[dict[str, Any]]
    first_anomaly: Optional[dict[str, Any]]
    capability_preconditions: list[dict[str, Any]]
    steps: list[dict[str, Any]]
    assertions: list[dict[str, Any]]
    coverage: Optional[dict[str, Any]]
    selection_evidence: list[dict[str, Any]]
    ui_alerts: list[dict[str, Any]]
    knowledge: Optional[dict[str, Any]]
    suggestions: list[dict[str, Any]]
    experience_candidates: list[str]
    system_dialogs: list[dict[str, Any]]
    metrics: Optional[dict[str, Any]]
    section_presence: dict[str, bool]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["banners"] = [b.to_dict() for b in self.banners]
        data["evidence"] = [e.to_dict() for e in self.evidence]
        return data


def step_records(steps: list[Any], parent: Optional[str] = None):
    """Yield (step, direct_parent_id) in original tree order without inferring hierarchy from IDs."""
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        yield step, parent
        yield from step_records(step.get("sub_steps") or [], step.get("step_id"))


def iter_steps(steps: list[Any]):
    for step, _ in step_records(steps):
        yield step


def run_step_records(run: dict[str, Any]):
    for phase, key in (("执行", "steps"), ("清理", "cleanup")):
        for step, parent in step_records(run.get(key) or []):
            yield step, phase, parent


def cleanup_steps(steps: list[Any], required: bool = True):
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        item_required = required and bool(step.get("required", True))
        yield {**step, "required": item_required}
        yield from cleanup_steps(step.get("sub_steps") or [], required=item_required)


def condition_rows(owner: str, use: str, record: dict[str, Any]) -> list[dict[str, Any]]:
    """Project raw condition/guard evidence records without re-evaluating against terminal state."""
    records = record.get("records") if isinstance(record, dict) and "records" in record else [record]
    out: list[dict[str, Any]] = []
    for item in records or [record]:
        if not isinstance(item, dict):
            continue
        status_raw = clean_str(item.get("status"))
        detail = {
            k: value for k, value in item.items()
            if k not in ("source", "obs", "ts", "scope", "status", "condition", "reason")
        }
        out.append({
            "owner": clean_str(owner),
            "use": use,
            "status": status_raw,
            "status_label": CONDITION.get(status_raw, status_raw),
            "condition": clean_str(item.get("condition")),
            "source": clean_str(item.get("source")),
            "obs": clean_str(item.get("obs")),
            "ts": clean_str(item.get("ts")),
            "scope": item.get("scope") if isinstance(item.get("scope"), dict) else {},
            "reason": clean_str(item.get("reason")),
            "detail": detail,
        })
    return out


def layout_line(lay: dict[str, Any]) -> str:
    p = (lay or {}).get("profile") or {}
    d = (lay or {}).get("display") or {}
    if not p.get("width_vp"):
        return "未知（未取得像素密度）"
    form = {"bar": "直板", "foldable": "折叠屏"}.get(d.get("device_form"), clean_str(d.get("device_form"), "?"))
    seen = "、".join(clean_str(k) for k in (lay.get("seen") or {}) if clean_str(k)) or "无"
    win = p.get("window_px") if isinstance(p.get("window_px"), (list, tuple)) else []
    win_w = clean_str(win[0] if len(win) > 0 else None, "?")
    win_h = clean_str(win[1] if len(win) > 1 else None, "?")
    density = clean_str(p.get("density"), "?")
    width_vp = clean_str(p.get("width_vp"), "?")
    return (
        f"{form}，{win_w}×{win_h} px ÷ 密度 {density} = {width_vp} vp 宽"
        f"（{clean_str(p.get('width_class'), '?')}，{'宽屏' if p.get('wide') else '窄屏'}，"
        f"折叠状态 {clean_str(d.get('fold_status'), '—')}）；运行中出现的形态：{seen}"
    )


def format_keep_awake(ka: Optional[dict[str, Any]], *, compact: bool = False, missing: str = "未启用") -> str:
    if not isinstance(ka, dict) or not ka:
        return missing
    st = clean_str(ka.get("status"), "unknown")
    eff = ka.get("effective_ms")
    if st in ("applied", "already_sufficient") and isinstance(eff, int):
        return f"{st}（{eff // 60000} min）" if compact else f"{st}（{eff // 60000} min / {eff} ms）"
    if compact:
        return st
    detail = clean_str(ka.get("reason") or ka.get("error"), "—")
    return f"{st}（{detail}）"


def _normalize_evidence(entries: Optional[list[Any]]) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for raw in entries or []:
        if not isinstance(raw, dict):
            continue
        res = clean_str(raw.get("result") or raw.get("verdict"), "pending")
        raw_skipped = raw.get("corrupt_observations_skipped")
        skipped = [str(x) for x in raw_skipped if x is not None and str(x) != ""] if isinstance(raw_skipped, (list, tuple)) else []
        cover = raw.get("screen_cover") if isinstance(raw.get("screen_cover"), dict) else {}
        items.append(EvidenceItem(
            role=clean_str(raw.get("role"), "evidence"),
            result=res,
            result_label=RESULT.get(res, res),
            obs_id=clean_str(raw.get("obs_id")),
            state=clean_str(raw.get("state")),
            foreground=clean_str(raw.get("foreground")),
            screenshot=raw.get("screenshot") if isinstance(raw.get("screenshot"), str) else None,
            screenshot_status=clean_str(raw.get("screenshot_status"), "unavailable"),
            screenshot_reason=clean_str(raw.get("screenshot_reason")),
            sha256=clean_str(raw.get("sha256")),
            screen_cover=dict(cover),
            reason=clean_str(raw.get("reason")),
            fallback_from_corrupt=bool(raw.get("fallback_from_corrupt")),
            corrupt_observations_skipped=skipped,
        ))
    return items


def _corrupt_fallback_banner(evidence: list[EvidenceItem]) -> Optional[Banner]:
    affected_obs: list[str] = []
    skipped_ids: list[str] = []
    triggered = False
    for ev in evidence:
        if ev.fallback_from_corrupt or ev.corrupt_observations_skipped:
            triggered = True
            if ev.obs_id and ev.obs_id not in affected_obs:
                affected_obs.append(ev.obs_id)
            for sid in ev.corrupt_observations_skipped:
                if sid not in skipped_ids:
                    skipped_ids.append(sid)
    if not triggered:
        return None
    skipped_txt = ", ".join(skipped_ids) if skipped_ids else "未知"
    obs_txt = ", ".join(affected_obs) if affected_obs else "当前证据"
    return Banner(
        code="corrupt_evidence_fallback",
        severity="warn",
        title="已从损坏观测回退",
        message=f"部分最新观测损坏或不可读已跳过（{skipped_txt}），以下证据回退至先前有效观测（{obs_txt}）。",
        details={"affected_obs": affected_obs, "corrupt_observations_skipped": skipped_ids},
    )


def _local_retention_banner() -> Banner:
    return Banner(
        code="local_retention_notice",
        severity="warn",
        title=LOCAL_RETENTION_TITLE,
        message=LOCAL_RETENTION_MESSAGE,
        details={"separate_from": "report-for-human@v2.1.0"},
    )


def _safe_outcome_suffix(bucket: str, outcome_val: Any, kind_val: Any) -> str:
    outcome_txt = clean_str(outcome_val)
    if outcome_txt:
        return f" ({outcome_txt})"
    kind_txt = clean_str(kind_val)
    if kind_txt and kind_txt != bucket:
        return f" ({kind_txt})"
    return ""


def _build_metrics_summary(metrics: Any) -> Optional[dict[str, Any]]:
    if not isinstance(metrics, dict) or not metrics:
        return None
    corrupt_raw = metrics.get("corrupt_observations", 0)
    corrupt_n = corrupt_raw if isinstance(corrupt_raw, int) and not isinstance(corrupt_raw, bool) else 0
    return {
        "total_ms": metrics.get("total_ms"),
        "obs_count": 0 if metrics.get("obs_count") is None else metrics.get("obs_count"),
        "verdict_screenshots_ok": 0 if metrics.get("verdict_screenshots_ok") is None else metrics.get("verdict_screenshots_ok"),
        "verdict_evidence_count": 0 if metrics.get("verdict_evidence_count") is None else metrics.get("verdict_evidence_count"),
        "screenshots": dict(metrics.get("screenshots") or {}),
        "trees": dict(metrics.get("trees") or {}),
        "dispatches": 0 if metrics.get("dispatches") is None else metrics.get("dispatches"),
        "retries": 0 if metrics.get("retries") is None else metrics.get("retries"),
        "recoveries": 0 if metrics.get("recoveries") is None else metrics.get("recoveries"),
        "ui_alerts": 0 if metrics.get("ui_alerts") is None else metrics.get("ui_alerts"),
        "phase_ms": dict(metrics.get("phase_ms") or {}),
        "actions": 0 if metrics.get("actions") is None else metrics.get("actions"),
        "corrupt_observations": corrupt_n,
    }


def _collect_run_banners(
    run: dict[str, Any],
    v: dict[str, Any],
    c: dict[str, Any],
    evidence: list[EvidenceItem],
    cleanup_summary: dict[str, Any],
) -> list[Banner]:
    banners: list[Banner] = [_local_retention_banner()]
    for al in v.get("alerts") or []:
        if not isinstance(al, dict):
            continue
        kind = clean_str(al.get("kind"), "handoff")
        trigger = clean_str(al.get("trigger"), "—")
        action = clean_str(al.get("action_required"))
        banners.append(Banner(
            code="handoff_alert",
            severity="critical",
            title="需要人工接管",
            message=f"{action}（{kind}，触发：{trigger}）",
            details={"kind": kind, "trigger": trigger, "action_required": action},
        ))
    has_exp_banner = False
    for error in (v.get("execution") or {}).get("errors") or []:
        if isinstance(error, dict) and error.get("stage") == "experience":
            err_cls = clean_str(error.get("error_class"), "unknown")
            banners.append(Banner(
                code="experience_error",
                severity="warn",
                title="经验候选生成未完成",
                message=f"经验候选生成未完成（{err_cls}）。候选可能部分写入；以下保留核心产品结果，本次执行为工具错误。",
                details={"error_class": err_cls},
            ))
            has_exp_banner = True
            break
    exp_err = run.get("experience_error")
    if not has_exp_banner and isinstance(exp_err, dict) and exp_err:
        err_cls = clean_str(exp_err.get("error_class"), "unknown")
        banners.append(Banner(
            code="experience_error",
            severity="warn",
            title="经验候选生成未完成",
            message=f"经验候选生成未完成（{err_cls}）。候选可能部分写入；以下保留核心产品结论。",
            details={"error_class": err_cls},
        ))
    for s in run.get("safety_stops") or []:
        if isinstance(s, dict) and not s.get("confirmed_stopped"):
            trigger = clean_str(s.get("trigger"), "—")
            banners.append(Banner(
                code="safety_stop_unconfirmed",
                severity="critical",
                title="安全停止未确认",
                message=f"安全停止（{trigger}）未能确认已停止，需现场人工接管。",
                details={
                    "trigger": trigger,
                    "armed_since": clean_str(s.get("armed_since")),
                    "elapsed_s": s.get("elapsed_s"),
                },
            ))
    if run.get("goal"):
        banners.append(Banner(
            code="goal",
            severity="info",
            title="测试目标（原文）",
            message=clean_str(run.get("goal")),
        ))
    stale = v.get("product_status_stale")
    if stale:
        note = clean_str(stale.get("note") if isinstance(stale, dict) else stale)
        banners.append(Banner(
            code="product_status_stale",
            severity="warn",
            title="产品状态已过期",
            message=note,
        ))
    ki = v.get("known_issue")
    if isinstance(ki, dict) and ki:
        ref = clean_str(ki.get("ref"), "—")
        note = clean_str(ki.get("note"))
        exp_sig = clean_str(ki.get("expected_signature"), "—")
        cur_sig = clean_str(v.get("failure_signature"), "—")
        banners.append(Banner(
            code="known_issue",
            severity="info",
            title=f"已知缺陷用例（{ref}）",
            message=f"{note}；预期失败特征 {exp_sig}，本次 {cur_sig}",
            details={"ref": ref, "expected_signature": exp_sig, "failure_signature": cur_sig},
        ))
    if run.get("informal"):
        banners.append(Banner(
            code="informal",
            severity="warn",
            title="非正式运行",
            message=f"本次为非正式运行（用例状态 {clean_str(c.get('status'), '—')} 或资产审核未有效），本结论仅供参考。",
            details={"case_status": clean_str(c.get("status"))},
        ))
    review = run.get("asset_review")
    if isinstance(review, dict) and review:
        record = review.get("record") if isinstance(review.get("record"), dict) else {}
        state = clean_str(review.get("state"), "—")
        use = clean_str(review.get("use"), "—")
        who = (
            f"审核人 {clean_str(record.get('reviewer'))}，时间 {clean_str(record.get('ts'), '—')}，依据 {clean_str(record.get('basis'), '—')}"
            if record.get("reviewer") else "尚无审核记录"
        )
        banners.append(Banner(
            code="asset_review",
            severity="info" if state == "approved" else "warn",
            title="资产审核",
            message=f"资产审核：{state}；使用入口 {use}；{who}。审核不代替产品判据确认或本次动作授权。",
            details={"state": state, "use": use, "record": dict(record)},
        ))
        if review.get("lineage_issues"):
            problems = [clean_str(i.get("problem")) for i in review["lineage_issues"] if isinstance(i, dict)]
            banners.append(Banner(
                code="asset_lineage_issue",
                severity="warn",
                title="资产来源核对异常",
                message=f"当前来源核对：{'；'.join(problems)}。即使审核指纹仍匹配，既有批准也不能作为当前有效审核。",
                details={"problems": problems},
            ))
        if state == "revoked":
            revoked = review.get("revocation") if isinstance(review.get("revocation"), dict) else {}
            r_who = clean_str(revoked.get("reviewer")) or "撤销人未完整记录"
            banners.append(Banner(
                code="asset_revoked",
                severity="warn",
                title="审核已撤销",
                message=(
                    f"审核已撤销：{r_who}；时间 {clean_str(revoked.get('ts'), '—')}；依据 {clean_str(revoked.get('basis'), '—')}。"
                    "上列审核人为原批准记录，不代表当前仍可复用。"
                ),
                details={"revocation": dict(revoked)},
            ))
    if v.get("recovered") or v.get("adapted"):
        parts = [label for label, flag in (("执行恢复", v.get("recovered")), ("定位适配", v.get("adapted"))) if flag]
        banners.append(Banner(
            code="recovered_adapted",
            severity="info",
            title="执行恢复 / 定位适配",
            message=f"本次执行包含{'、'.join(parts)}，首次异常与处理过程见下文，未改变任何断言。",
            details={"recovered": bool(v.get("recovered")), "adapted": bool(v.get("adapted"))},
        ))
    corrupt_banner = _corrupt_fallback_banner(evidence)
    if corrupt_banner is not None:
        banners.append(corrupt_banner)
    if cleanup_summary.get("present") and not cleanup_summary.get("ok"):
        banners.append(Banner(
            code="cleanup_incomplete",
            severity="warn",
            title="清理未完成",
            message=cleanup_summary.get("summary_plain") or "清理步骤未全部完成，测试数据可能未恢复，请人工核对。",
            details={
                "bad_steps": cleanup_summary.get("bad_steps") or [],
                "cleanup_errors": cleanup_summary.get("cleanup_errors") or [],
            },
        ))
    return banners


def build_run_model(run: dict[str, Any]) -> RunReportModel:
    """Build the canonical read-only view model for a single test run record."""
    v = run.get("verdict") if isinstance(run.get("verdict"), dict) else {}
    c = run.get("case") if isinstance(run.get("case"), dict) else {}
    device = run.get("device") if isinstance(run.get("device"), dict) else {}
    app = run.get("app") if isinstance(run.get("app"), dict) else {}
    policy = run.get("policy") if isinstance(run.get("policy"), dict) else {}
    overlay = run.get("overlay") if isinstance(run.get("overlay"), dict) else {}
    metrics = _build_metrics_summary(run.get("metrics"))

    verdict_kind = clean_str(v.get("verdict"), "pending")
    verdict_label = clean_str(v.get("label")) or RESULT.get(verdict_kind, verdict_kind)
    exec_info = v.get("execution") if isinstance(v.get("execution"), dict) else None
    product_verdict = v.get("product_verdict")
    product_verdict_label = (
        RESULT.get(str(product_verdict), clean_str(product_verdict)) if product_verdict is not None else "—"
    )
    val_level = clean_str(run.get("validation_level"))
    is_replay = val_level == "offline_replay"
    header = {
        "kind": "run",
        "run_id": clean_str(run.get("run_id")),
        "case_id": clean_str(c.get("id"), "unknown"),
        "case_title": clean_str(c.get("title")),
        "verdict": verdict_kind,
        "verdict_label": verdict_label,
        "attribution": clean_str(v.get("attribution")),
        "attribution_label": clean_str(v.get("attribution_label")),
        "product_failed": bool(v.get("product_failed")),
        "product_verdict": clean_str(product_verdict),
        "product_verdict_label": product_verdict_label,
        "has_execution": bool(exec_info),
        "execution_status": clean_str(exec_info.get("status")) if exec_info else "",
        "validation_level": val_level,
        "validation_level_label": "离线回放（替身设备，不代表真实产品行为）" if is_replay else "真机",
        "validation_level_short": "离线回放（替身设备）" if is_replay else "真机",
        "skill_version": clean_str(run.get("skill_version")),
        "actions": run.get("actions", 0),
        "keep_awake_text": format_keep_awake(run.get("keep_awake"), missing="未启用"),
        "keep_awake_present": isinstance(run.get("keep_awake"), dict),
    }

    overlay_text = f"{clean_str(policy.get('version'), '—')} / v{clean_str(overlay.get('version'), '0')}"
    if overlay.get("trial"):
        overlay_text += f"（试验 {overlay['trial']}）"
    meta: list[dict[str, Any]] = [
        {"key": "run_id", "label": "运行", "value": clean_str(run.get("run_id"), "—"), "code": True},
        {"key": "validation_level", "label": "验证级别", "value": header["validation_level_label"], "code": False},
        {
            "key": "device",
            "label": "设备",
            "value": f"{clean_str(device.get('model'), '—')} / {clean_str(device.get('os'), '—')} ({clean_str(run.get('device_spec'), '—')})",
            "code": False,
        },
        *(
            [{
                "key": "device_switch",
                "label": "设备自动切换",
                "value": f"{clean_str(run['device_switch'].get('requested'), '未指定')} → {clean_str(run['device_switch'].get('resolved'), '—')}（唯一在线设备）",
                "code": False,
            }]
            if isinstance(run.get("device_switch"), dict)
            else []
        ),
        {
            "key": "app",
            "label": "APP",
            "value": f"{clean_str(app.get('bundle'), '—')} {clean_str(app.get('version'))}".strip(),
            "code": False,
        },
        {"key": "layout", "label": "窗口形态", "value": layout_line(run.get("layout") or {}), "code": False},
        {
            "key": "case_version",
            "label": "用例版本",
            "value": f"v{clean_str(c.get('version'), '—')} hash {clean_str(c.get('hash'), '—')}",
            "code": False,
        },
        {"key": "policy_overlay", "label": "policy / 经验 overlay", "value": overlay_text, "code": False},
        {"key": "actions", "label": "动作数", "value": str(run.get("actions", 0)), "code": False},
    ]
    if isinstance(run.get("keep_awake"), dict):
        meta.append({"key": "keep_awake", "label": "息屏保活", "value": format_keep_awake(run["keep_awake"]), "code": False})
    if run.get("started") or run.get("finished"):
        meta.append({
            "key": "time_window",
            "label": "时间窗口",
            "value": f"{clean_str(run.get('started'), '—')} → {clean_str(run.get('finished'), '—')}",
            "code": True,
        })
    if metrics and isinstance(metrics.get("total_ms"), (int, float)):
        meta.append({
            "key": "total_ms",
            "label": "总耗时",
            "value": f"{metrics['total_ms'] / 1000:.2f}s（{metrics['total_ms']} ms）",
            "code": False,
        })

    case_spec = _normalize_case_spec(c.get("spec"))

    evidence = _normalize_evidence(run.get("verdict_evidence"))

    findings: list[dict[str, Any]] = []
    for f in v.get("findings") or []:
        if not isinstance(f, dict) or f.get("result") == "not_verified":
            continue
        res = clean_str(f.get("result"), "unknown")
        item: dict[str, Any] = {
            "result": res,
            "result_label": RESULT.get(res, res),
            "locator": clean_str(f.get("step") or f.get("id") or f.get("kind")),
            "attribution": clean_str(f.get("attribution")),
            "reason": clean_str(f.get("reason")),
        }
        if res == "error":
            item.update({
                "stage": clean_str(f.get("stage")),
                "error_class": clean_str(f.get("error_class")),
                "error": clean_str(f.get("error")),
                "evidence": clean_str(f.get("evidence")),
            })
        findings.append(item)

    not_verified = [
        {
            "id": clean_str(x.get("id")),
            "at": clean_str(x.get("at")),
            "reason": clean_str(x.get("reason")),
        }
        for x in (v.get("not_verified") or [])
        if isinstance(x, dict)
    ]

    raw_cleanup = run.get("cleanup") or []
    bad_clean = [
        {
            "step_id": clean_str(item.get("step_id")),
            "outcome": clean_str(item.get("outcome")),
            "outcome_label": OUTCOME.get(clean_str(item.get("outcome")), clean_str(item.get("outcome"))),
            "required": bool(item.get("required", True)),
            "reason": clean_str(item.get("reason")),
        }
        for item in cleanup_steps(raw_cleanup)
        if not clean_str(item.get("outcome")).startswith("passed")
    ]
    cleanup_errors = [
        {"step": clean_str(err.get("step")), "error_class": clean_str(err.get("error_class")), "error": clean_str(err.get("error"))}
        for err in ((exec_info or {}).get("errors") or [])
        if isinstance(err, dict) and err.get("kind") == "cleanup"
    ]
    cleanup_present = bool(raw_cleanup or cleanup_errors)
    cleanup_ok = not (bad_clean or cleanup_errors)
    if cleanup_ok:
        summary_plain = "全部完成"
    else:
        bad_parts = [
            f"{b['step_id']} {b['outcome_label']}{'' if b['required'] else '（非必需）'}：{b['reason']}"
            for b in bad_clean
        ]
        summary_plain = "未完成：" + "、".join(bad_parts)
        if cleanup_errors:
            summary_plain += "；子步骤执行错误：" + "、".join(e["step"] for e in cleanup_errors)
        summary_plain += "。测试数据可能未恢复，请人工核对"
    cleanup_summary = {
        "present": cleanup_present,
        "ok": cleanup_ok,
        "bad_steps": bad_clean,
        "cleanup_errors": cleanup_errors,
        "summary_plain": summary_plain,
    }

    preflight = run.get("preflight") if isinstance(run.get("preflight"), dict) else {}
    env = run.get("env") if isinstance(run.get("env"), dict) else {}
    preflight_failed = (
        [
            {
                "check": clean_str(ch.get("check")),
                "error_class": clean_str(ch.get("error_class")),
                "value": clean_str(ch.get("value")),
            }
            for ch in (preflight.get("checks") or [])
            if isinstance(ch, dict) and not ch.get("ok")
        ]
        if not preflight.get("ok", True) else []
    )
    env_unmet = (
        [
            {
                "key": clean_str(u.get("key")),
                "required": clean_str(u.get("required")),
                "actual": clean_str(u.get("actual")),
                "hint": _ENV_HINTS.get(clean_str(u.get("key")).split(".")[0], "可用 --env 声明"),
            }
            for u in (env.get("unmet") or [])
            if isinstance(u, dict)
        ]
        if not env.get("ok", True) else []
    )
    preflight_unmet = {
        "preflight_failed": preflight_failed,
        "env_unmet": env_unmet,
        "present": bool(preflight_failed or env_unmet),
    }

    transient_captures: list[dict[str, Any]] = []
    for step in iter_steps((run.get("steps") or []) + (run.get("cleanup") or [])):
        for attempt in step.get("attempts") or []:
            if isinstance(attempt, dict) and isinstance(attempt.get("transient"), dict):
                cap = attempt["transient"]
                frames = [
                    {
                        "phase": clean_str(fr.get("phase")),
                        "t": fr.get("t"),
                        "path": clean_str(fr.get("path")),
                        "sha256": clean_str(fr.get("sha256")),
                    }
                    for fr in (cap.get("frames") or [])
                    if isinstance(fr, dict)
                ]
                transient_captures.append({
                    "step_id": clean_str(step.get("step_id")),
                    "status": clean_str(cap.get("status")),
                    "capture_id": clean_str(cap.get("capture_id")),
                    "manifest": clean_str(cap.get("manifest")),
                    "frame_count": len(frames),
                    "largest_observed_gap_s": cap.get("largest_observed_gap_s"),
                    "dropped_frames": cap.get("dropped_frames", 0),
                    "frames": frames,
                })

    measurements = [
        {
            "step": clean_str(m.get("step")),
            "name": clean_str(m.get("name")),
            "value": m.get("value"),
            "unit": clean_str(m.get("unit")),
            "raw": clean_str(m.get("raw")),
        }
        for m in (run.get("measurements") or [])
        if isinstance(m, dict)
    ]

    auth_list = [clean_str(x) for x in (run.get("authorized") or []) if clean_str(x)]
    sup = run.get("supervision") if isinstance(run.get("supervision"), dict) else {}
    auth_sources = run.get("authorization_sources") if isinstance(run.get("authorization_sources"), dict) else {}
    task_allowed = [eff for eff in auth_list if auth_sources.get(eff) == "task_policy"]
    explicit_granted = [eff for eff in auth_list if eff not in task_allowed]
    authorization = {
        "present": bool(auth_list),
        "authorized": auth_list,
        "task_allowed": task_allowed,
        "explicit_granted": explicit_granted,
        "supervisor": clean_str(sup.get("supervisor")),
        "supervised_granted": bool(sup.get("supervised_granted")),
        "supervised_effects": sup.get("supervised_granted"),
    }

    safety_stops = [
        {
            "trigger": clean_str(s.get("trigger")),
            "confirmed_stopped": bool(s.get("confirmed_stopped")),
            "armed_since": clean_str(s.get("armed_since")),
            "elapsed_s": s.get("elapsed_s"),
            "steps": [
                {
                    "id": clean_str(x.get("id")),
                    "action": clean_str(x.get("action")),
                    "result": clean_str(x.get("outcome") or x.get("skipped")),
                }
                for x in (s.get("steps") or [])
                if isinstance(x, dict)
            ],
        }
        for s in (run.get("safety_stops") or [])
        if isinstance(s, dict)
    ]

    monitor_timelines: list[dict[str, Any]] = []
    for st, phase, parent in run_step_records(run):
        m = st.get("monitor")
        if not isinstance(m, dict) or not m:
            continue
        timeline = m.get("timeline") or []
        first_entry = timeline[0] if timeline else None
        rows = [
            {
                "t": e.get("t"),
                "state": clean_str(e.get("state")),
                "new_texts": [clean_str(t) for t in (e.get("new_texts") or [])[:6]],
                "hits": [clean_str(h) for h in (e.get("hits") or [])],
                "obs": clean_str(e.get("obs")),
            }
            for e in timeline
            if isinstance(e, dict) and (e.get("new_texts") or e.get("hits") or e is first_entry)
        ]
        hits = [
            {
                "key": clean_str(k),
                "count": h.get("count", 0) if isinstance(h, dict) else 0,
                "first_t": h.get("first_t") if isinstance(h, dict) else None,
                "text": clean_str(h.get("text")) if isinstance(h, dict) else "",
            }
            for k, h in (m.get("hits") or {}).items()
        ]
        monitor_timelines.append({
            "step_id": clean_str(st.get("step_id")),
            "phase": phase,
            "parent": clean_str(parent) if parent is not None else "",
            "samples": m.get("samples", 0),
            "duration_s": m.get("duration_s", 0),
            "stopped_by": clean_str(m.get("stopped_by")),
            "states": [clean_str(s_name) for s_name in (m.get("states") or [])],
            "hits": hits,
            "rows": rows,
        })

    fa_raw = v.get("first_anomaly")
    first_anomaly: Optional[dict[str, Any]] = None
    if isinstance(fa_raw, dict) and fa_raw:
        detail = fa_raw.get("detail") if isinstance(fa_raw.get("detail"), dict) else {}
        post = detail.get("post") if isinstance(detail.get("post"), dict) else None
        locate = detail.get("locate") if isinstance(detail.get("locate"), dict) else None
        dispatch = detail.get("dispatch") if isinstance(detail.get("dispatch"), dict) else None
        first_anomaly = {
            "step": clean_str(fa_raw.get("step")),
            "attempt": fa_raw.get("attempt"),
            "status": clean_str(fa_raw.get("status")),
            "obs_before": clean_str(fa_raw.get("obs_before")),
            "obs_after": clean_str(fa_raw.get("obs_after")),
            "post": (
                {
                    "expected": clean_str(post.get("expected")),
                    "observed": clean_str(post.get("observed")),
                    "interrupts": [clean_str(i.get("id")) for i in (post.get("interrupts") or []) if isinstance(i, dict)],
                }
                if post else None
            ),
            "locate_attempts": [
                {
                    "index": a.get("index"),
                    "kind": clean_str(a.get("kind")),
                    "value": clean_str(a.get("value")),
                    "status": clean_str(a.get("status")),
                    "matches": a.get("matches"),
                }
                for a in ((locate or {}).get("attempts") or [])
                if isinstance(a, dict)
            ],
            "blocking_dialogs": [
                [clean_str(p) for p in dlg] if isinstance(dlg, (list, tuple)) else [clean_str(dlg)]
                for dlg in ((locate or {}).get("blocking_dialogs") or [])
            ],
            "dispatch_error": (
                {
                    "error_class": clean_str(dispatch.get("error_class")),
                    "error": clean_str(dispatch.get("error")),
                }
                if dispatch and not dispatch.get("executor_ok") else None
            ),
        }

    capability_preconditions = [
        {
            "step_id": clean_str(cap.get("step_id")),
            "capability": clean_str(cap.get("capability")),
            "outcome": clean_str(cap.get("outcome")),
            "outcome_label": OUTCOME.get(clean_str(cap.get("outcome")), clean_str(cap.get("outcome"))),
            "capability_status": clean_str(cap.get("capability_status")),
            "actions": cap.get("actions", 0),
            "final_obs": clean_str(cap.get("final_obs") or cap.get("terminal_obs")),
            "reason": clean_str(cap.get("reason")),
        }
        for cap in (run.get("capability_preconditions") or [])
        if isinstance(cap, dict)
    ]

    steps_out: list[dict[str, Any]] = []
    for s, phase, parent in run_step_records(run):
        locs = [a["locate"] for a in (s.get("attempts") or []) if isinstance(a, dict) and isinstance(a.get("locate"), dict)]
        loc = locs[-1] if locs else {}
        loc_idx = loc.get("strategy_index")
        loc_kind = clean_str(loc.get("strategy_kind"))
        loc_summary = (
            (f"{loc_kind}#{loc_idx}" if loc_idx is not None else loc_kind)
            if loc.get("status") == "found" else clean_str(loc.get("status"))
        )
        recs = "; ".join(
            f"{clean_str(r.get('action'))}:{'已执行' if r.get('performed') else '未执行'}"
            for r in (s.get("recoveries") or [])
            if isinstance(r, dict)
        )
        attempts_n = len(s.get("attempts") or [])
        is_summary = bool(s.get("sub_steps"))
        outcome_val = clean_str(s.get("outcome"))
        steps_out.append({
            "step_id": clean_str(s.get("step_id")),
            "phase": phase,
            "parent": clean_str(parent) if parent is not None else "",
            "action": clean_str(s.get("action")),
            "outcome": outcome_val,
            "outcome_label": OUTCOME.get(outcome_val, outcome_val),
            "attempts_count": attempts_n,
            "is_summary": is_summary,
            "attempts_display": f"汇总 {attempts_n}" if is_summary else str(attempts_n),
            "recoveries": recs,
            "locate_summary": loc_summary,
            "final_obs": clean_str(s.get("final_obs")),
            "reason": clean_str(s.get("reason")),
        })

    assertions_out: list[dict[str, Any]] = []
    for a in run.get("assertions") or []:
        if not isinstance(a, dict):
            continue
        orc = a.get("oracle") if isinstance(a.get("oracle"), dict) else {}
        refs = (
            ", ".join(f"{clean_str(i.get('id'))}({clean_str(i.get('status'))})" for i in (orc.get("items") or []) if isinstance(i, dict))
            or ", ".join(clean_str(r) for r in (a.get("oracle_refs") or []))
        )
        ev = a.get("evidence") if isinstance(a.get("evidence"), dict) else {}
        if a.get("verified") is True:
            v_state, v_label = "verified", "已验证"
        elif "verified" in a:
            v_state, v_label = "unverified", "未验证覆盖"
        else:
            v_state, v_label = "legacy_missing", "历史记录未提供"
        res_val = clean_str(a.get("result"))
        assertions_out.append({
            "id": clean_str(a.get("id")),
            "advisory": bool(a.get("advisory")),
            "desc": clean_str(a.get("desc")),
            "result": res_val,
            "result_label": RESULT.get(res_val, res_val),
            "verified_state": v_state,
            "verified_label": v_label,
            "oracle_refs": refs,
            "obs": clean_str(ev.get("obs")),
            "screenshot": ev.get("screenshot") if isinstance(ev.get("screenshot"), str) else None,
            "reason": clean_str(a.get("reason")),
        })

    raw_cov = v.get("coverage")
    coverage_out: Optional[dict[str, Any]] = None
    if raw_cov is not None and isinstance(raw_cov, dict):
        coverage_out = {
            "verified": [clean_str(x) for x in (raw_cov.get("verified") or [])],
            "not_applicable": [clean_str(x) for x in (raw_cov.get("not_applicable") or [])],
            "unverified": [clean_str(x) for x in (raw_cov.get("unverified") or [])],
            "assertions": list(raw_cov.get("assertions") or []),
            "disclaimer": _COVERAGE_DISCLAIMER,
        }

    selection_evidence: list[dict[str, Any]] = []
    for s in iter_steps((run.get("steps") or []) + (run.get("cleanup") or [])):
        if s.get("condition") is not None:
            selection_evidence.extend(condition_rows(clean_str(s.get("step_id")), "操作条件", s["condition"]))
    for a in run.get("assertions") or []:
        if isinstance(a, dict) and a.get("guard") is not None:
            selection_evidence.extend(condition_rows(clean_str(a.get("id")), "断言前置", a["guard"]))

    ui_alerts = [
        {
            "ts": clean_str(u.get("ts")),
            "obs": clean_str(u.get("obs")),
            "texts": [clean_str(t) for t in (u.get("texts") or [])],
        }
        for u in (run.get("ui_alerts") or [])
        if isinstance(u, dict)
    ]

    snap = {
        clean_str(i.get("id")): i
        for i in (run.get("knowledge_snapshot") or [])
        if isinstance(i, dict) and i.get("id") is not None
    }
    knowledge_used = [k for k in (run.get("knowledge_used") or []) if isinstance(k, dict)]
    knowledge_out: Optional[dict[str, Any]] = None
    if knowledge_used or snap:
        f = run.get("facts") if isinstance(run.get("facts"), dict) else {}
        extra_facts = {k: val for k, val in f.items() if k not in ("app", "app_version", "device_form")}
        k_rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for k in knowledge_used:
            kid = clean_str(k.get("id"))
            seen.add(kid)
            s_entry = snap.get(kid) or {}
            app_info = s_entry.get("applicability") if isinstance(s_entry.get("applicability"), dict) else {}
            k_rows.append({
                "id": kid,
                "use": clean_str(k.get("use")),
                "declared": f"{clean_str(k.get('applicability'))}：{clean_str(k.get('rationale'))}",
                "runtime": f"{clean_str(s_entry.get('status'), '（未作判据）')} {clean_str(app_info.get('status'))}".strip(),
            })
        for kid, s_entry in snap.items():
            if kid not in seen:
                app_info = s_entry.get("applicability") if isinstance(s_entry.get("applicability"), dict) else {}
                k_rows.append({
                    "id": kid,
                    "use": "判据",
                    "declared": "（未声明）",
                    "runtime": f"{clean_str(s_entry.get('status'))} {clean_str(app_info.get('status'))}".strip(),
                })
        knowledge_out = {
            "facts": {
                "app": clean_str(f.get("app")),
                "app_version": clean_str(f.get("app_version")),
                "device_form": clean_str(f.get("device_form")),
                "extra": extra_facts,
            },
            "rows": k_rows,
        }

    suggestions = [
        {
            "id": clean_str(s.get("id")),
            "desc": clean_str(s.get("desc")),
            "reason": clean_str(s.get("reason")),
        }
        for s in (v.get("suggestions") or [])
        if isinstance(s, dict)
    ]

    experience_candidates = [clean_str(x) for x in (run.get("experience_candidates") or [])]

    system_dialogs = [
        {
            "ts": clean_str(d.get("ts")),
            "status": clean_str(d.get("status")),
            "reason": clean_str(d.get("reason")),
            "dialog": clean_str(d.get("dialog")),
            "screen_tree": clean_str(d.get("screen_tree")),
        }
        for d in (run.get("system_dialogs") or [])
        if isinstance(d, dict)
    ]

    section_presence: dict[str, bool] = {
        "case_spec": case_spec is not None,
        "verdict_evidence": bool(evidence),
        "findings": True,
        "not_verified": bool(not_verified),
        "cleanup": cleanup_summary["present"],
        "preflight_env": preflight_unmet["present"],
        "transient_captures": bool(transient_captures),
        "measurements": bool(measurements),
        "authorization": authorization["present"],
        "safety_stops": bool(safety_stops),
        "monitor_timelines": bool(monitor_timelines),
        "first_anomaly": True,
        "capability_preconditions": bool(capability_preconditions),
        "steps": True,
        "assertions": True,
        "coverage": coverage_out is not None,
        "selection_evidence": bool(selection_evidence),
        "ui_alerts": bool(ui_alerts),
        "knowledge": knowledge_out is not None,
        "suggestions": bool(suggestions),
        "experience_candidates": bool(experience_candidates),
        "system_dialogs": bool(system_dialogs),
        "metrics": metrics is not None,
    }

    banners = _collect_run_banners(run, v, c, evidence, cleanup_summary)

    return RunReportModel(
        schema_version=SCHEMA_VERSION,
        header=header,
        banners=banners,
        meta=meta,
        case_spec=case_spec,
        evidence=evidence,
        findings=findings,
        not_verified=not_verified,
        cleanup_summary=cleanup_summary,
        preflight_unmet=preflight_unmet,
        transient_captures=transient_captures,
        measurements=measurements,
        authorization=authorization,
        safety_stops=safety_stops,
        monitor_timelines=monitor_timelines,
        first_anomaly=first_anomaly,
        capability_preconditions=capability_preconditions,
        steps=steps_out,
        assertions=assertions_out,
        coverage=coverage_out,
        selection_evidence=selection_evidence,
        ui_alerts=ui_alerts,
        knowledge=knowledge_out,
        suggestions=suggestions,
        experience_candidates=experience_candidates,
        system_dialogs=system_dialogs,
        metrics=metrics,
        section_presence=section_presence,
    )


def _normalize_invariant_violations(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for v in raw or []:
        if not isinstance(v, dict):
            continue
        out.append({
            "rule_id": clean_str(v.get("rule_id")),
            "kind": clean_str(v.get("kind")),
            "severity": clean_str(v.get("severity"), "pending"),
            "attribution": clean_str(v.get("attribution")),
            "oracle_status": clean_str(v.get("oracle_status")),
            "summary": clean_str(v.get("summary")),
            "obs_before": clean_str(v.get("obs_before")),
            "obs_after": clean_str(v.get("obs_after")),
            "obs_recovered": clean_str(v.get("obs_recovered")),
        })
    return out


def build_exploration_model(exp: dict[str, Any]) -> dict[str, Any]:
    """Build the canonical read-only view model for an exploration run."""
    cov = exp.get("coverage") if isinstance(exp.get("coverage"), dict) else {}
    v = exp.get("verdict") if isinstance(exp.get("verdict"), dict) else {}
    exit_info = exp.get("exit") if isinstance(exp.get("exit"), dict) else {}
    evidence = _normalize_evidence(exp.get("verdict_evidence"))
    vkind = clean_str(v.get("verdict"), "pending")
    vlabel = clean_str(v.get("label")) or RESULT.get(vkind, vkind)
    violations = _normalize_invariant_violations(exp.get("invariant_violations"))
    banners: list[Banner] = [_local_retention_banner()]
    if any(item["severity"] == "failed" for item in violations):
        banners.append(Banner(
            code="invariant_violation",
            severity="critical",
            title="产品不变量违背",
            message=f"发现 {sum(1 for item in violations if item['severity'] == 'failed')} 条已确认产品不变量违背（归属：product）。",
        ))
    if exp.get("action_required"):
        banners.append(Banner(
            code="handoff_alert",
            severity="critical",
            title="人工接管",
            message=f"人工接管（{clean_str(exit_info.get('source_step'), '—')}）：{clean_str(exp.get('action_required'))}",
            details={"source_step": clean_str(exit_info.get("source_step"))},
        ))
    corrupt_b = _corrupt_fallback_banner(evidence)
    if corrupt_b is not None:
        banners.append(corrupt_b)

    skipped_all = [s for s in (exp.get("skipped") or []) if isinstance(s, dict)]
    supervised_skipped = [
        {
            "state": clean_str(s.get("state")),
            "label": clean_str(s.get("label")),
            "deny_class": clean_str(s.get("deny_class")),
        }
        for s in skipped_all
        if s.get("supervised")
    ]
    policy_skipped = [
        {
            "state": clean_str(s.get("state")),
            "label": clean_str(s.get("label")),
            "reason": clean_str(s.get("reason")),
        }
        for s in skipped_all
        if not s.get("supervised")
    ]
    transitions = []
    for t in exp.get("transitions") or []:
        if not isinstance(t, dict):
            continue
        obs_after = clean_str(t.get("obs_after"))
        transitions.append({
            "id": clean_str(t.get("id")),
            "from": clean_str(t.get("from")),
            "label": clean_str(t.get("label")),
            "to": clean_str(t.get("to")),
            "to_declared": bool(t.get("to_declared")),
            "obs_before": clean_str(t.get("obs_before")),
            "obs_after": obs_after,
            "obs_after_link": f"obs/{obs_after}/screen.png" if obs_after else None,
        })
    val_level = clean_str(exp.get("validation_level"))
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "explore",
        "run_id": clean_str(exp.get("run_id")),
        "app": clean_str(exp.get("app")),
        "has_verdict": bool(v),
        "verdict": vkind,
        "verdict_label": vlabel,
        "product_verdict": clean_str(v.get("product_verdict")) or None,
        "product_failed": bool(v.get("product_failed")),
        "attribution": clean_str(v.get("attribution")) or None,
        "goal": clean_str(exp.get("goal")),
        "start": clean_str(exp.get("start")),
        "exit_reason": clean_str(exit_info.get("reason")),
        "exit_source_step": clean_str(exit_info.get("source_step")),
        "actions": exp.get("actions", 0),
        "budget": exp.get("budget", 0),
        "validation_level": val_level,
        "validation_level_label": "离线回放" if val_level == "offline_replay" else "真机",
        "keep_awake_present": isinstance(exp.get("keep_awake"), dict),
        "keep_awake_text": format_keep_awake(exp.get("keep_awake"), compact=False, missing="未启用"),
        "keep_awake_compact": format_keep_awake(exp.get("keep_awake"), compact=True, missing="未启用"),
        "action_required": clean_str(exp.get("action_required")),
        "banners": [b.to_dict() for b in banners],
        "evidence": [e.to_dict() for e in evidence],
        "coverage": {
            "declared": [clean_str(x) for x in (cov.get("declared") or [])],
            "visited_declared": [clean_str(x) for x in (cov.get("visited_declared") or [])],
            "unvisited_declared": [clean_str(x) for x in (cov.get("unvisited_declared") or [])],
            "unknown_states": [clean_str(x) for x in (cov.get("unknown_states") or [])],
            "supervised_entries": list(cov.get("supervised_entries") or []),
            "disclaimer": clean_str(cov.get("disclaimer")),
        },
        "transitions": transitions,
        "supervised_skipped": supervised_skipped,
        "policy_skipped": policy_skipped,
        "anomalies": [clean_str(a) for a in (exp.get("anomalies") or [])],
        "invariant_violations": violations,
        "metrics": _build_metrics_summary(exp.get("metrics")),
    }


def build_suite_model(summary: dict[str, Any]) -> dict[str, Any]:
    """Build the canonical read-only view model for a suite summary (consuming D4 fields directly)."""
    counts = summary.get("counts") if isinstance(summary.get("counts"), dict) else {}
    deferred = [d for d in (summary.get("deferred_handovers") or []) if isinstance(d, dict)]
    halted_devs = [h for h in (summary.get("halted_devices") or []) if isinstance(h, dict)]
    suite_ar = summary.get("suite_action_required") if isinstance(summary.get("suite_action_required"), dict) else {}
    results_raw = [r for r in (summary.get("results") or []) if isinstance(r, dict)]
    not_run_raw = [x for x in (summary.get("not_run") or []) if isinstance(x, dict)]
    total_cases = len(results_raw) + len(not_run_raw)
    completed = bool(summary.get("completed", True))
    evidence = _normalize_evidence(summary.get("verdict_evidence"))

    if counts.get("error"):
        overall, label = "error", "含执行错误"
    elif counts.get("failed"):
        overall, label = "failed", "含产品失败"
    elif counts.get("blocked") or not completed:
        overall = "blocked"
        label = "部分设备熔断暂停" if (halted_devs and suite_ar.get("halt_scope") != "fatal_suite") else "含阻塞/暂停"
    elif counts.get("pending") or deferred:
        overall = "pending"
        label = "含延后人工核对项" if deferred else "含待确认"
    elif total_cases == 0:
        overall, label = "pending", "空套件（无用例）"
    else:
        overall, label = "passed", "全部通过"

    if summary.get("completed"):
        done_txt = "已完成（含延后人工核对项，其余独立用例已继续执行）" if deferred else "已完成"
    elif halted_devs and suite_ar.get("halt_scope") != "fatal_suite":
        done_txt = "部分设备熔断暂停"
    else:
        done_txt = "因人工接管提前暂停"

    banners: list[Banner] = [_local_retention_banner()]
    if summary.get("action_required"):
        banners.append(Banner(
            code="handoff_alert",
            severity="critical",
            title="需要人工接管",
            message=f"套件提前暂停，需要人工接管：{clean_str(summary.get('action_required'))}",
        ))
    elif deferred:
        banners.append(Banner(
            code="deferred_handovers",
            severity="warn",
            title="延后人工核对",
            message=f"共 {len(deferred)} 条独立用例已记录核对项，其余独立用例已继续执行。",
            details={"count": len(deferred)},
        ))
    corrupt_b = _corrupt_fallback_banner(evidence)
    if corrupt_b is not None:
        banners.append(corrupt_b)

    results = []
    for row in results_raw:
        rid = clean_str(row.get("run_id"))
        run_rel = clean_str(row.get("run_rel"))
        rv = clean_str(row.get("verdict"), "pending")
        ev_list = [e for e in (row.get("verdict_evidence") or []) if isinstance(e, dict)]
        lead = next((e for e in ev_list if e.get("screenshot_status") == "ok" and e.get("screenshot")),
                    ev_list[0] if ev_list else None)
        report_md_href = safe_suite_child_report_href(rid, "report.md", run_rel=run_rel or None) if (rid or run_rel) else None
        report_html_href = safe_suite_child_report_href(rid, "report.html", run_rel=run_rel or None) if (rid or run_rel) else None
        shot_prefix = report_md_href.rsplit("/", 1)[0] if report_md_href else ""
        prefixed_ev_raw: list[dict[str, Any]] = []
        for e in ev_list:
            ecopy = dict(e)
            raw_shot = ecopy.get("screenshot")
            if isinstance(raw_shot, str) and raw_shot and shot_prefix and not raw_shot.startswith(("../", "cases/")):
                ecopy["screenshot"] = f"{shot_prefix}/{raw_shot}"
            prefixed_ev_raw.append(ecopy)
        row_evidence = _normalize_evidence(prefixed_ev_raw)
        dms = (row.get("metrics") or {}).get("total_ms") if isinstance(row.get("metrics"), dict) else None
        findings_norm: list[dict[str, Any]] = []
        for f in (row.get("findings") or []):
            if not isinstance(f, dict):
                continue
            f_res = clean_str(f.get("result"), "unknown")
            findings_norm.append({
                "result": f_res,
                "result_label": RESULT.get(f_res, f_res),
                "locator": clean_str(f.get("step") or f.get("id") or f.get("kind")),
                "attribution": clean_str(f.get("attribution")),
                "reason": clean_str(f.get("reason")),
            })
        if not findings_norm and clean_str(row.get("reason")):
            findings_norm.append({
                "result": rv,
                "result_label": RESULT.get(rv, rv),
                "locator": "",
                "attribution": clean_str(row.get("attribution")),
                "reason": clean_str(row.get("reason")),
            })
        seen_f: list[str] = []
        for f in findings_norm:
            txt = f["reason"] or f["result_label"]
            if txt and txt not in seen_f:
                seen_f.append(txt)
            if len(seen_f) >= 2:
                break
        f_txt = "；".join(seen_f)
        assertions_norm: list[dict[str, Any]] = []
        for a in (row.get("assertions") or []):
            if not isinstance(a, dict):
                continue
            a_res = clean_str(a.get("result"), "not_run")
            assertions_norm.append({
                "id": clean_str(a.get("id")),
                "at": clean_str(a.get("at")),
                "result": a_res,
                "result_label": RESULT.get(a_res, a_res),
                "applicable": a.get("applicable"),
                "verified": bool(a.get("verified")),
                "advisory": bool(a.get("advisory")),
                "reason": clean_str(a.get("reason")),
                "desc": clean_str(a.get("desc")),
            })
        measurements_norm: list[dict[str, Any]] = []
        for item in (row.get("measurements") or []):
            if not isinstance(item, dict):
                continue
            measurements_norm.append({
                "step": clean_str(item.get("step")),
                "measure": clean_str(item.get("measure")),
                "value": clean_str(item.get("value")),
                "raw": clean_str(item.get("raw")),
            })
        if not f_txt and rv == "passed":
            seen_m: list[str] = []
            for m in measurements_norm:
                mv = m["value"] or m["raw"]
                if mv and mv not in seen_m:
                    seen_m.append(mv)
                if len(seen_m) >= 3:
                    break
            if seen_m:
                f_txt = " · ".join(seen_m)
            elif assertions_norm:
                pass_n = sum(1 for a in assertions_norm if a["result"] == "pass")
                if pass_n > 0:
                    f_txt = f"{pass_n}/{len(assertions_norm)} 项断言通过"
        results.append({
            "case": clean_str(row.get("case")),
            "scenario": clean_str(row.get("scenario")),
            "case_title": clean_str(row.get("case_title")),
            "case_spec": _normalize_case_spec(row.get("case_spec")),
            "device": clean_str(row.get("device")),
            "run_id": rid,
            "run_rel": run_rel,
            "verdict": rv,
            "verdict_label": RESULT.get(rv, rv),
            "attribution": clean_str(row.get("attribution")),
            "duration_ms": dms,
            "findings_summary": f_txt[:140],
            "findings": findings_norm,
            "assertions": assertions_norm,
            "measurements": measurements_norm,
            "evidence": row_evidence,
            "report_md_href": report_md_href,
            "report_html_href": report_html_href,
            "lead_evidence": lead,
        })

    suite_ar_norm: dict[str, Any] = {}
    if suite_ar:
        suite_ar_norm = {
            "status": clean_str(suite_ar.get("status")),
            "halt_scope": clean_str(suite_ar.get("halt_scope")),
            "reason_code": clean_str(suite_ar.get("reason_code")),
            "trigger_case": clean_str(suite_ar.get("trigger_case")),
            "trigger_run_id": clean_str(suite_ar.get("trigger_run_id")),
            "trigger_device": clean_str(suite_ar.get("trigger_device")),
            "summary": clean_str(suite_ar.get("summary")),
            "halted_count": suite_ar["halted_count"] if type(suite_ar.get("halted_count")) is int else None,
            "count": suite_ar["count"] if type(suite_ar.get("count")) is int else None,
        }

    handoffs_norm: list[dict[str, str]] = []
    event_by_record: dict[str, str] = {}
    raw_handoffs = summary.get("human_handoffs") if isinstance(summary.get("human_handoffs"), list) else ()
    for entry in raw_handoffs:
        if not isinstance(entry, dict) or not entry:
            continue
        eid = clean_str(entry.get("event_id"))
        src = entry.get("source") if isinstance(entry.get("source"), dict) else {}
        src_rec = clean_str(src.get("record"))
        reg = clean_str(entry.get("registration"), "registered" if eid else "")
        reason = clean_str(entry.get("reason"))
        if not any((eid, src_rec, reg, reason)):
            continue
        handoffs_norm.append({
            "event_id": eid,
            "source_record": src_rec,
            "registration": reg,
            "reason": reason,
        })
        if eid and src_rec and src_rec not in event_by_record:
            event_by_record[src_rec] = eid

    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "suite",
        "suite": clean_str(summary.get("suite")),
        "suite_run": clean_str(summary.get("suite_run")),
        "completed": completed,
        "done_text": done_txt,
        "verdict": overall,
        "verdict_label": label,
        "total_cases": total_cases,
        "counts": {
            "passed": counts.get("passed", 0),
            "failed": counts.get("failed", 0),
            "error": counts.get("error", 0),
            "blocked": counts.get("blocked", 0),
            "pending": counts.get("pending", 0),
            "not_applicable": counts.get("not_applicable", 0),
            "not_run": counts.get("not_run", 0),
        },
        "keep_awake_text": format_keep_awake(summary.get("keep_awake"), missing="未启用"),
        "action_required": clean_str(summary.get("action_required")),
        "suite_action_required": suite_ar_norm,
        "human_handoffs": handoffs_norm,
        "deferred_handovers": [
            {
                "case": clean_str(item.get("case")),
                "device": clean_str(item.get("device")),
                "run_id": clean_str(item.get("run_id")),
                "run_rel": clean_str(item.get("run_rel")),
                "verdict": clean_str(item.get("verdict"), "pending"),
                "reason_code": clean_str(item.get("reason_code")),
                "action_required": clean_str(item.get("action_required")),
                **({"event_id": event_by_record[clean_str(item.get("run_id"))]}
                   if clean_str(item.get("run_id")) in event_by_record else {}),
            }
            for item in deferred
        ],
        "halted_devices": [
            {
                "device": clean_str(hd.get("device")),
                "reason_code": clean_str(hd.get("reason_code")),
                "trigger_case": clean_str(hd.get("trigger_case")),
                "trigger_run_id": clean_str(hd.get("trigger_run_id")),
                **({"event_id": event_by_record[clean_str(hd.get("trigger_run_id"))]}
                   if clean_str(hd.get("trigger_run_id")) in event_by_record else {}),
            }
            for hd in halted_devs
        ],
        "not_run": [
            {"case": clean_str(x.get("case")), "device": clean_str(x.get("device"))}
            for x in not_run_raw
        ],
        "results": results,
        "banners": [b.to_dict() for b in banners],
        "evidence": [e.to_dict() for e in evidence],
        "metrics": _build_metrics_summary(summary.get("metrics")),
    }


def build_session_model(summary: dict[str, Any]) -> dict[str, Any]:
    """Build the canonical read-only view model for an interactive observe/act session."""
    ident = summary.get("identity") if isinstance(summary.get("identity"), dict) else {}
    counts = summary.get("counts") if isinstance(summary.get("counts"), dict) else {}
    overall_dict = summary.get("overall") if isinstance(summary.get("overall"), dict) else {}
    vkind = clean_str(summary.get("verdict") or overall_dict.get("verdict"), "pending")
    vlabel = clean_str(summary.get("label") or overall_dict.get("label")) or RESULT.get(vkind, vkind)
    evidence = _normalize_evidence(summary.get("verdict_evidence"))

    violations = _normalize_invariant_violations(summary.get("invariant_violations"))
    banners: list[Banner] = [_local_retention_banner()]
    if any(item["severity"] == "failed" for item in violations):
        banners.append(Banner(
            code="invariant_violation",
            severity="critical",
            title="产品不变量违背",
            message=f"发现 {sum(1 for item in violations if item['severity'] == 'failed')} 条已确认产品不变量违背（归属：product）。",
        ))
    corrupt_b = _corrupt_fallback_banner(evidence)
    if corrupt_b is not None:
        banners.append(corrupt_b)

    trail = []
    for row in summary.get("trail") or []:
        if not isinstance(row, dict):
            continue
        if row.get("kind") == "observe":
            trail.append({
                "kind": "observe",
                "obs": clean_str(row.get("obs")),
                "label": clean_str(row.get("label"), "observe"),
                "state": clean_str(row.get("state")),
                "screenshot": row.get("screenshot") if isinstance(row.get("screenshot"), str) else None,
                "screenshot_status": clean_str(row.get("screenshot_status")),
            })
        else:
            bucket = clean_str(row.get("bucket"), "pending")
            obs_pair = row.get("obs") if isinstance(row.get("obs"), (list, tuple)) else [None, None]
            obs_before = clean_str(obs_pair[0] if len(obs_pair) > 0 else None)
            obs_after = clean_str(obs_pair[1] if len(obs_pair) > 1 else None)
            tgt = row.get("select") or row.get("target") or row.get("point") or ""
            trail.append({
                "kind": clean_str(row.get("kind")),
                "step": clean_str(row.get("step")),
                "action": clean_str(row.get("action")),
                "target": clean_str(tgt),
                "bucket": bucket,
                "outcome_suffix": _safe_outcome_suffix(bucket, row.get("outcome"), row.get("kind")),
                "obs_before": obs_before,
                "obs_after": obs_after,
                "screenshot_before": row.get("screenshot_before") if isinstance(row.get("screenshot_before"), str) else None,
                "screenshot_after": row.get("screenshot_after") if isinstance(row.get("screenshot_after"), str) else None,
                "screenshot_status": clean_str(row.get("screenshot_status")),
                "reason": clean_str(row.get("reason")),
            })

    ui_alerts = [
        {
            "obs": clean_str(u.get("obs")),
            "texts": [clean_str(t) for t in (u.get("texts") or [])],
            "screenshot": u.get("screenshot") if isinstance(u.get("screenshot"), str) else None,
        }
        for u in (summary.get("ui_alerts") or [])
        if isinstance(u, dict)
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "session",
        "session": clean_str(summary.get("session") or summary.get("session_id")),
        "verdict": vkind,
        "verdict_label": vlabel,
        "product_verdict": clean_str(summary.get("product_verdict")) or None,
        "product_failed": bool(summary.get("product_failed")),
        "attribution": clean_str(summary.get("attribution")) or None,
        "goal": clean_str(summary.get("goal")),
        "identity": {
            "app": clean_str(ident.get("app")),
            "bundle": clean_str(ident.get("bundle")),
            "device": clean_str(ident.get("device")),
            "validation_level": clean_str(ident.get("validation_level")),
        },
        "counts": {
            "observe": counts.get("observe", 0),
            "passed": counts.get("passed", 0),
            "failed": counts.get("failed", 0),
            "blocked": counts.get("blocked", 0),
            "error": counts.get("error", 0),
            "pending": counts.get("pending", 0),
        },
        "banners": [b.to_dict() for b in banners],
        "evidence": [e.to_dict() for e in evidence],
        "trail": trail,
        "invariant_violations": violations,
        "ui_alerts": ui_alerts,
        "metrics": _build_metrics_summary(summary.get("metrics")),
    }


def build_diagnostic_model(record: dict[str, Any]) -> dict[str, Any]:
    """Build the canonical read-only view model for a crash/interrupt diagnostic record."""
    phase = clean_str(record.get("phase"), "unknown")
    last_ev = record.get("last_evidence") if isinstance(record.get("last_evidence"), dict) else None
    raw_entry = {
        **(
            last_ev
            if last_ev is not None
            else {
                "obs_id": None,
                "screenshot": None,
                "screenshot_status": "unavailable",
                "screenshot_reason": "异常中断前尚未产生观测截图",
            }
        ),
        "role": f"diagnostic:{phase}",
        "result": "error",
        "verdict": "error",
        "reason": f"{clean_str(record.get('error_type'), 'unknown')} @ phase={phase} step={clean_str(record.get('step'), '—')}",
    }
    evidence = _normalize_evidence([raw_entry])
    banners: list[Banner] = [_local_retention_banner()]
    corrupt_b = _corrupt_fallback_banner(evidence)
    if corrupt_b is not None:
        banners.append(corrupt_b)
    safety = record.get("safety") if isinstance(record.get("safety"), dict) else {}
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "diagnostic",
        "run_id": clean_str(record.get("run_id")),
        "state": clean_str(record.get("state"), "tool_error"),
        "error_type": clean_str(record.get("error_type"), "unknown"),
        "phase": clean_str(record.get("phase"), "—"),
        "step": clean_str(record.get("step"), "—"),
        "safety_hold": safety.get("safety_hold"),
        "motion_armed": safety.get("motion_armed"),
        "last_obs_id": clean_str((last_ev or {}).get("obs_id"), "无"),
        "last_screenshot_status": clean_str((last_ev or {}).get("screenshot_status"), "unavailable"),
        "banners": [b.to_dict() for b in banners],
        "evidence": [e.to_dict() for e in evidence],
        "raw_record": record,
    }
