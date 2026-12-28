"""App-agnostic product invariant checks for sessions and explorations.

Only emits ``failed / product`` when the referenced generic invariant rule is
confirmed in ``KnowledgeStore`` (or when called standalone without a store).
Unconfirmed, missing, or out-of-scope rules degrade honestly to ``pending``.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from .util import read_json

_OBS_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_PUNCT_ONLY_RE = re.compile(r"^[\s\W_]+$")
_UNKNOWN_STATES = frozenset({"", "unknown", "ambiguous", "none"})

EMPTY_STATE_TEXTS: tuple[str, ...] = (
    "暂无收藏",
    "暂无数据",
    "暂无内容",
    "暂无记录",
    "暂无结果",
    "暂无常用",
    "空空如也",
)
LOADING_TEXTS: tuple[str, ...] = (
    "加载中",
    "正在加载",
    "请稍候",
    "请稍后",
)
COLLECTION_TRIGGER_HINTS: tuple[str, ...] = (
    "收藏夹",
    "全部收藏",
    "我的收藏",
    "常用地点",
    "全部记录",
    "历史记录",
)
COLLECTION_SECTION_HINTS: tuple[str, ...] = (
    "收藏及常去",
    "我的收藏",
    "常用地点",
    "收藏列表",
)
SECTION_STOP_HINTS: frozenset[str] = frozenset({
    "停泊位置",
    "推荐",
    "更多",
    "设置",
    "帮助",
    "反馈",
})
CHROME_NOISE_TEXTS: frozenset[str] = frozenset({
    "返回",
    "反馈",
    "支持",
    "搜索",
    "编辑",
    "管理",
    "完成",
    "取消",
    "确定",
    "更多",
    "全部",
    "默认",
    "当前位置",
})


def _clean_texts(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str):
            stripped = item.strip()
            if stripped:
                out.append(stripped)
    return out


def _safe_obs_record(run_dir: Path, obs_id: Optional[str]) -> Optional[dict[str, Any]]:
    if (
        not obs_id
        or not isinstance(obs_id, str)
        or obs_id.startswith(".")
        or ".." in obs_id
        or not _OBS_ID_RE.match(obs_id)
    ):
        return None
    base = Path(run_dir).resolve()
    obs_path = (base / "obs" / obs_id / "observation.json").resolve()
    if not obs_path.is_relative_to(base) or not obs_path.is_file():
        return None
    data = read_json(obs_path, None)
    return data if isinstance(data, dict) else None


def _extract_obs_info(run_dir: Path, obs_id: Optional[str], fallback_state: Optional[str] = None) -> dict[str, Any]:
    rec = _safe_obs_record(run_dir, obs_id)
    if rec is None:
        return {"obs_id": obs_id, "texts": [], "ui_alerts": [], "state": fallback_state}
    page = rec.get("page") if isinstance(rec.get("page"), dict) else {}
    raw_alerts = rec.get("ui_alerts")
    if isinstance(raw_alerts, dict):
        raw_alerts = raw_alerts.get("texts")
    elif not isinstance(raw_alerts, list):
        page_alerts = page.get("ui_alerts")
        raw_alerts = page_alerts.get("texts") if isinstance(page_alerts, dict) else page_alerts
    state = page.get("state") or page.get("observed")
    if not isinstance(state, str) or not state.strip():
        state = fallback_state
    return {
        "obs_id": obs_id,
        "texts": _clean_texts(rec.get("texts")),
        "ui_alerts": _clean_texts(raw_alerts),
        "state": state.strip() if isinstance(state, str) and state.strip() else None,
    }


def _find_empty_markers(texts: list[str]) -> list[str]:
    hits: list[str] = []
    for text in texts:
        for marker in EMPTY_STATE_TEXTS:
            if marker in text and marker not in hits:
                hits.append(marker)
    return hits


def _has_loading_marker(texts: list[str]) -> bool:
    return any(marker in text for text in texts for marker in LOADING_TEXTS)


def _has_section_header(texts: list[str]) -> bool:
    return any(hint in text for text in texts for hint in COLLECTION_SECTION_HINTS)


def _match_trigger_hint(candidate: Any) -> Optional[str]:
    if not isinstance(candidate, str):
        return None
    text = candidate.strip()
    if not text:
        return None
    for hint in COLLECTION_TRIGGER_HINTS:
        if hint in text:
            return hint
    return None


def _extract_trigger_label(req: dict[str, Any]) -> Optional[str]:
    if not isinstance(req, dict):
        return None
    hit = _match_trigger_hint(req.get("select")) or _match_trigger_hint(req.get("label"))
    if hit:
        return hit
    target = req.get("target")
    if isinstance(target, dict):
        hit = _match_trigger_hint(target.get("label"))
        if hit:
            return hit
        for strat in target.get("strategies") or []:
            if isinstance(strat, dict):
                hit = _match_trigger_hint(strat.get("value"))
                if hit:
                    return hit
    elif isinstance(target, str):
        hit = _match_trigger_hint(target)
        if hit:
            return hit
    return None


def _is_substantive_item(text: str, excluded_titles: set[str]) -> bool:
    if not text or text in excluded_titles:
        return False
    if text in CHROME_NOISE_TEXTS or text in SECTION_STOP_HINTS:
        return False
    if text in COLLECTION_TRIGGER_HINTS or text in COLLECTION_SECTION_HINTS:
        return False
    if _PUNCT_ONLY_RE.match(text):
        return False
    if "搜索" in text or "设为" in text:
        return False
    if any(m in text for m in EMPTY_STATE_TEXTS) or any(m in text for m in LOADING_TEXTS):
        return False
    return True


def _extract_collection_items(texts: list[str], trigger_label: str) -> list[str]:
    window: list[str] = []
    section_idx: Optional[int] = None
    for idx, text in enumerate(texts):
        if any(hint in text for hint in COLLECTION_SECTION_HINTS):
            section_idx = idx
            break
    if section_idx is not None:
        for text in texts[section_idx + 1:]:
            if text in SECTION_STOP_HINTS:
                break
            window.append(text)
    elif trigger_label:
        trig_idx = next((i for i, t in enumerate(texts) if trigger_label in t), None)
        if trig_idx is not None:
            for text in texts[trig_idx + 1:trig_idx + 9]:
                if text in SECTION_STOP_HINTS:
                    break
                window.append(text)

    excluded = {trigger_label} if trigger_label else set()
    items: list[str] = []
    for text in window:
        if _is_substantive_item(text, excluded) and text not in items:
            items.append(text)
    return items


def _extract_subpage_items(texts: list[str], page_title: str) -> list[str]:
    excluded = {page_title} if page_title else set()
    items: list[str] = []
    for text in texts:
        if _is_substantive_item(text, excluded) and text not in items:
            items.append(text)
    return items


def _resolve_oracle(rule_id: str, knowledge: Any) -> tuple[str, str, str]:
    if knowledge is None:
        return ("failed", "product", "default_builtin")
    st = knowledge.oracle_status([rule_id])
    status = str((st or {}).get("status") or "unconfirmed")
    if status == "confirmed":
        return ("failed", "product", "confirmed")
    return ("pending", "requirement_unclear", status)


def _is_offline_context(facts: Optional[dict[str, Any]], goal: str) -> bool:
    if isinstance(facts, dict):
        if facts.get("offline") or facts.get("airplane_mode"):
            return True
        if str(facts.get("network") or "").strip().lower() == "offline":
            return True
    goal_text = goal or ""
    return any(tok in goal_text for tok in ("断网", "离线", "弱网"))


def _is_specific_state(state: Optional[str]) -> bool:
    if not state:
        return False
    low = state.strip().lower()
    return low not in _UNKNOWN_STATES and not low.startswith("unknown:")


def _make_violation(
    *,
    rule_id: str,
    kind: str,
    knowledge: Any,
    summary: str,
    obs_before: Optional[str] = None,
    obs_after: Optional[str] = None,
    obs_recovered: Optional[str] = None,
    trigger: Optional[str] = None,
    empty_text: str = "",
    before_items: Optional[list[str]] = None,
    after_items: Optional[list[str]] = None,
    alerts: Optional[list[str]] = None,
) -> dict[str, Any]:
    severity, attribution, oracle_status = _resolve_oracle(rule_id, knowledge)
    rec: dict[str, Any] = {
        "rule_id": rule_id,
        "kind": kind,
        "severity": severity,
        "attribution": attribution,
        "oracle_status": oracle_status,
        "summary": summary,
        "obs_before": obs_before,
        "obs_after": obs_after,
    }
    if obs_recovered:
        rec["obs_recovered"] = obs_recovered
    if trigger:
        rec["trigger"] = trigger
    if empty_text:
        rec["empty_text"] = empty_text
    if before_items is not None:
        rec["before_items"] = list(before_items)
    if after_items is not None:
        rec["after_items"] = list(after_items)
    if alerts is not None:
        rec["alerts"] = list(alerts)
    return rec


def _dedupe_violations(violations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str]] = set()
    out: list[dict[str, Any]] = []
    for v in violations:
        key = (
            str(v.get("rule_id") or ""),
            str(v.get("obs_after") or ""),
            str(v.get("empty_text") or ""),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(v)
    return out


def _detect_from_transitions_and_timeline(
    *,
    transitions: list[dict[str, Any]],
    obs_timeline: list[dict[str, Any]],
    run_dir: Path,
    facts: Optional[dict[str, Any]],
    goal: str,
    knowledge: Any,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    empty_subpages: list[dict[str, Any]] = []
    seen_empty_obs: set[str] = set()
    obs_index = {entry["obs_id"]: idx for idx, entry in enumerate(obs_timeline)}

    for trn in transitions:
        obs_before = trn.get("obs_before")
        obs_after = trn.get("obs_after")
        if not obs_before or not obs_after:
            continue
        before = _extract_obs_info(run_dir, obs_before)
        after = _extract_obs_info(run_dir, obs_after)
        trigger_label = trn.get("trigger_label")
        if not trigger_label and _has_section_header(before["texts"]) and not _has_section_header(after["texts"]):
            trigger_label = next(
                (h for h in COLLECTION_TRIGGER_HINTS if any(h in t for t in after["texts"])),
                None,
            )
        if not trigger_label:
            continue
        empty_hits = _find_empty_markers(after["texts"])
        if not empty_hits or _has_loading_marker(after["texts"]):
            continue
        before_items = _extract_collection_items(before["texts"], trigger_label)
        if before_items:
            violations.append(_make_violation(
                rule_id="K-GEN-002",
                kind="cross_page_contradiction",
                knowledge=knowledge,
                summary=(
                    f"跨页数据矛盾（K-GEN-002）：父页 {obs_before} 存在集合项"
                    f"（{'、'.join(before_items[:3])}），点击「{trigger_label}」进入 {obs_after} 后却显示「{empty_hits[0]}」"
                ),
                obs_before=obs_before,
                obs_after=obs_after,
                trigger=trigger_label,
                empty_text=empty_hits[0],
                before_items=before_items[:5],
            ))
        if obs_after not in seen_empty_obs:
            seen_empty_obs.add(obs_after)
            empty_subpages.append({
                "obs_id": obs_after,
                "idx": obs_index.get(obs_after, -1),
                "trigger": trigger_label,
                "state": after["state"],
                "empty_text": empty_hits[0],
            })

    for idx, entry in enumerate(obs_timeline):
        oid = entry["obs_id"]
        if oid in seen_empty_obs:
            continue
        texts = entry["texts"]
        if _has_section_header(texts) or _has_loading_marker(texts):
            continue
        empty_hits = _find_empty_markers(texts)
        if not empty_hits:
            continue
        title = next((h for h in COLLECTION_TRIGGER_HINTS if any(h in t for t in texts)), None)
        if title or _is_specific_state(entry.get("state")):
            seen_empty_obs.add(oid)
            empty_subpages.append({
                "obs_id": oid,
                "idx": idx,
                "trigger": title or "",
                "state": entry.get("state"),
                "empty_text": empty_hits[0],
            })

    for ev in empty_subpages:
        start_idx = ev["idx"]
        if start_idx < 0:
            continue
        for later in obs_timeline[start_idx + 1:]:
            later_texts = later["texts"]
            if _has_section_header(later_texts):
                continue
            same_state = _is_specific_state(ev["state"]) and later.get("state") == ev["state"]
            same_title = bool(ev["trigger"]) and any(ev["trigger"] in t for t in later_texts)
            if not (same_state or same_title):
                continue
            if _find_empty_markers(later_texts) or _has_loading_marker(later_texts):
                continue
            recovered_items = _extract_subpage_items(later_texts, ev["trigger"])
            if recovered_items:
                label = ev["trigger"] or str(ev["state"] or "子页")
                violations.append(_make_violation(
                    rule_id="K-GEN-003",
                    kind="false_empty_state_cold_start",
                    knowledge=knowledge,
                    summary=(
                        f"冷启伪空态（K-GEN-003）：{ev['obs_id']} 在「{label}」先显示「{ev['empty_text']}」（无加载态），"
                        f"随后 {later['obs_id']} 加载出真实内容（{'、'.join(recovered_items[:3])}）"
                    ),
                    obs_after=ev["obs_id"],
                    obs_recovered=later["obs_id"],
                    trigger=ev["trigger"] or None,
                    empty_text=ev["empty_text"],
                    after_items=recovered_items[:5],
                ))
                break

    if not _is_offline_context(facts, goal):
        for entry in obs_timeline:
            if entry["ui_alerts"]:
                joined = "；".join(entry["ui_alerts"])[:120]
                violations.append(_make_violation(
                    rule_id="K-GEN-005",
                    kind="ui_alert_online",
                    knowledge=knowledge,
                    summary=f"正常联网页面异常提示（K-GEN-005）：{entry['obs_id']} 出现「{joined}」",
                    obs_after=entry["obs_id"],
                    alerts=entry["ui_alerts"],
                ))

    return _dedupe_violations(violations)


def detect_session_invariants(
    tr: dict[str, Any],
    session_dir: Path,
    *,
    knowledge: Any = None,
    goal: str = "",
) -> list[dict[str, Any]]:
    """Detect K-GEN-002 / K-GEN-003 / K-GEN-005 violations from an interactive session trail."""
    run_dir = Path(session_dir)
    facts: Optional[dict[str, Any]] = None
    transitions: list[dict[str, Any]] = []
    obs_timeline: list[dict[str, Any]] = []
    seen_obs: dict[str, dict[str, Any]] = {}

    def record_obs(obs_id: Optional[str], fallback_state: Optional[str] = None) -> None:
        if not obs_id or not isinstance(obs_id, str):
            return
        if obs_id in seen_obs:
            if fallback_state and not seen_obs[obs_id].get("state"):
                seen_obs[obs_id]["state"] = fallback_state
            return
        info = _extract_obs_info(run_dir, obs_id, fallback_state=fallback_state)
        seen_obs[obs_id] = info
        obs_timeline.append(info)

    for it in tr.get("items") or []:
        if not isinstance(it, dict):
            continue
        kind = it.get("kind")
        if kind == "facts" and facts is None and isinstance(it.get("facts"), dict):
            facts = it["facts"]
        elif kind == "observe":
            record_obs(it.get("obs"), fallback_state=it.get("state"))
        elif kind in ("act", "rejected", "error", "incomplete"):
            obs_before = it.get("obs_before")
            obs_after = it.get("obs_after")
            record_obs(obs_before)
            record_obs(obs_after)
            req = it.get("request") if isinstance(it.get("request"), dict) else {}
            if kind == "act" and req.get("action") == "tap" and obs_before and obs_after:
                transitions.append({
                    "obs_before": obs_before,
                    "obs_after": obs_after,
                    "trigger_label": _extract_trigger_label(req),
                })

    return _detect_from_transitions_and_timeline(
        transitions=transitions,
        obs_timeline=obs_timeline,
        run_dir=run_dir,
        facts=facts,
        goal=goal,
        knowledge=knowledge,
    )


def detect_explore_invariants(
    exp: dict[str, Any],
    run_dir: Path,
    *,
    knowledge: Any = None,
) -> list[dict[str, Any]]:
    """Detect K-GEN-002 / K-GEN-003 / K-GEN-005 violations from an exploration record."""
    root = Path(run_dir)
    facts = exp.get("facts") if isinstance(exp.get("facts"), dict) else None
    goal = str(exp.get("goal") or "")
    transitions: list[dict[str, Any]] = []
    obs_timeline: list[dict[str, Any]] = []
    seen_obs: dict[str, dict[str, Any]] = {}

    def record_obs(obs_id: Optional[str], fallback_state: Optional[str] = None) -> None:
        if not obs_id or not isinstance(obs_id, str):
            return
        if obs_id in seen_obs:
            if fallback_state and not seen_obs[obs_id].get("state"):
                seen_obs[obs_id]["state"] = fallback_state
            return
        info = _extract_obs_info(root, obs_id, fallback_state=fallback_state)
        seen_obs[obs_id] = info
        obs_timeline.append(info)

    for trn in exp.get("transitions") or []:
        if not isinstance(trn, dict):
            continue
        obs_before = trn.get("obs_before")
        obs_after = trn.get("obs_after")
        record_obs(obs_before, fallback_state=trn.get("from"))
        record_obs(obs_after, fallback_state=trn.get("to"))
        if obs_before and obs_after:
            trigger_label = _match_trigger_hint(trn.get("label")) or _extract_trigger_label({"target": trn.get("target")})
            transitions.append({
                "obs_before": obs_before,
                "obs_after": obs_after,
                "trigger_label": trigger_label,
            })

    for st_name, st_info in (exp.get("states") or {}).items():
        if isinstance(st_info, dict) and st_info.get("obs"):
            record_obs(st_info.get("obs"), fallback_state=st_name)

    def _obs_sort_key(indexed: tuple[int, dict[str, Any]]) -> tuple[int, int, int]:
        idx, entry = indexed
        oid = str(entry.get("obs_id") or "")
        m = re.fullmatch(r"obs-(\d+)", oid)
        return (0, int(m.group(1)), idx) if m else (1, 0, idx)

    obs_timeline = [entry for _, entry in sorted(enumerate(obs_timeline), key=_obs_sort_key)]

    return _detect_from_transitions_and_timeline(
        transitions=transitions,
        obs_timeline=obs_timeline,
        run_dir=root,
        facts=facts,
        goal=goal,
        knowledge=knowledge,
    )
