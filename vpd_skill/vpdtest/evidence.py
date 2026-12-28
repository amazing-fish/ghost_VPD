"""单源结论截图证据索引（verdict_evidence）与轻量维测统计（metrics）。

供回归（run / suite）、探索（explore / session）及异常诊断共享：
- 仅读取已落盘观测目录与运行记录，绝不重判产品结论或调用设备。
- 为 passed / failed / error / blocked / pending / not_applicable 统一产出可核验的截图依据列表；
  当截图因白名单扣留（withheld）或采集失败（error）缺失时，显式保留原因、前台包名与整屏诊断路径。
"""
from __future__ import annotations

from collections import Counter
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import stat
from typing import Optional

from .invariants import detect_session_invariants
from .observe import observation_number
from .util import read_json, read_jsonl

CONCLUSIVE_VERDICTS = ("passed", "failed", "error", "blocked", "pending", "not_applicable")


def _norm_rel(path: Optional[str]) -> Optional[str]:
    if not path or not isinstance(path, str):
        return None
    return path.replace("\\", "/")


def _is_reparse_point(path: Path) -> bool:
    try:
        st = os.lstat(path)
        return bool(
            getattr(st, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        )
    except OSError:
        return False


def _is_link_or_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return bool(
        stat.S_ISLNK(st.st_mode)
        or (getattr(st, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    )


def safe_rel_evidence_path(root: Path, relative: str) -> Path:
    """Validate relative evidence path under root.resolve(), rejecting escapes and links inside root."""
    if not isinstance(relative, str) or not relative or "\x00" in relative:
        raise ValueError("invalid relative evidence path")
    norm = relative.replace("\\", "/")
    pp, wp = PurePosixPath(norm), PureWindowsPath(relative)
    if pp.drive or pp.root or pp.anchor or wp.drive or wp.root or wp.anchor:
        raise ValueError("absolute or drive-relative evidence path is not allowed")
    if ".." in pp.parts or ".." in wp.parts:
        raise ValueError("parent traversal in evidence path is not allowed")
    anchor = Path(os.path.realpath(root))
    current = anchor
    for part in pp.parts:
        if not part or part == ".":
            continue
        current = current / part
        if _is_link_or_reparse(current):
            raise ValueError("evidence links are not allowed")
    if not Path(os.path.realpath(current)).is_relative_to(anchor):
        raise ValueError("evidence path escapes root")
    return current


def read_obs_meta(run_dir: Path, obs_id: Optional[str]) -> Optional[dict]:
    """Read a single observation's screenshot & cover metadata from disk (read-only)."""
    if not obs_id or not isinstance(obs_id, str):
        return None
    if observation_number(obs_id) is None:
        return None
    run_dir = Path(run_dir)
    try:
        obs_path = safe_rel_evidence_path(run_dir, f"obs/{obs_id}/observation.json")
    except (OSError, ValueError):
        return None
    if not obs_path.is_file():
        return None
    try:
        obs = read_json(obs_path, {})
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(obs, dict) or not obs:
        return None
    shot = obs.get("screenshot") if isinstance(obs.get("screenshot"), dict) else {}
    shot_status = shot.get("status") or ("ok" if shot.get("path") else "missing")
    shot_path = _norm_rel(shot.get("path"))
    shot_exists = False
    if shot_path:
        try:
            full_shot = safe_rel_evidence_path(run_dir, shot_path)
            shot_exists = full_shot.is_file()
        except (OSError, ValueError):
            shot_status = "invalid_path"
    if shot_status == "ok" and not shot_exists:
        shot_status = "missing_file"
    cover = obs.get("screen_cover") if isinstance(obs.get("screen_cover"), dict) else {}
    out = {
        "obs_id": obs_id,
        "ts": obs.get("ts"),
        "label": obs.get("label"),
        "state": (obs.get("page") or {}).get("state") if isinstance(obs.get("page"), dict) else None,
        "foreground": obs.get("foreground"),
        "tree_status": (obs.get("tree") or {}).get("status") if isinstance(obs.get("tree"), dict) else None,
        "screenshot": shot_path,
        "screenshot_status": shot_status,
        "screenshot_exists": shot_exists,
        "sha256": shot.get("sha256"),
    }
    if shot_status != "ok":
        out["screenshot_reason"] = shot.get("reason") or shot.get("error") or shot.get("error_class")
    if cover:
        out["screen_cover"] = {
            "matched": cover.get("matched"),
            "screen_tree": _norm_rel(cover.get("screen_tree")),
        }
    if obs.get("ui_alerts"):
        out["ui_alerts"] = obs["ui_alerts"].get("texts") or []
    return out


def list_obs_ids(run_dir: Path) -> list[str]:
    """Return canonical observation IDs in numeric order from run_dir/obs."""
    obs_root = Path(run_dir) / "obs"
    if not obs_root.is_dir() or obs_root.is_symlink() or _is_reparse_point(obs_root):
        return []
    pairs = []
    for child in obs_root.iterdir():
        num = observation_number(child.name)
        if num is not None and child.is_dir() and not child.is_symlink() and not _is_reparse_point(child):
            pairs.append((num, child.name))
    return [name for _, name in sorted(pairs)]


def is_corrupt_obs_entry(run_dir: Path, oid: str) -> bool:
    """Return True when obs/<oid>/observation.json exists (or is a link/unstatable) yet failed read_obs_meta()."""
    obs_file = Path(run_dir) / "obs" / oid / "observation.json"
    try:
        os.lstat(obs_file)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True


def latest_obs_evidence(run_dir: Path, *, prefer_ok: bool = False) -> Optional[dict]:
    """Return metadata for the newest canonical observation on disk (read-only).

    When prefer_ok=True, prefer the newest observation with screenshot_status=='ok'
    (avoiding post-cleanup launcher frames when an in-app screenshot exists).
    If newer observation.json files are unreadable/corrupt and skipped, mark
    fallback_from_corrupt=True and corrupt_observations_skipped explicitly.
    """
    run_dir = Path(run_dir)
    ids = list_obs_ids(run_dir)
    fallback = None
    corrupt_skipped: list[str] = []
    for oid in reversed(ids):
        meta = read_obs_meta(run_dir, oid)
        if meta is None:
            if is_corrupt_obs_entry(run_dir, oid):
                corrupt_skipped.append(oid)
            continue
        if fallback is None:
            fallback = meta
        if not prefer_ok or meta.get("screenshot_status") == "ok":
            if corrupt_skipped:
                meta = {**meta, "fallback_from_corrupt": True, "corrupt_observations_skipped": corrupt_skipped}
            return meta
    if fallback is not None and corrupt_skipped:
        fallback = {**fallback, "fallback_from_corrupt": True, "corrupt_observations_skipped": corrupt_skipped}
    return fallback


def _flatten_steps(steps: list) -> list[dict]:
    out = []
    for st in steps or []:
        if isinstance(st, dict):
            out.append(st)
            out.extend(_flatten_steps(st.get("sub_steps") or []))
    return out


def _step_obs_id(step: Optional[dict]) -> Optional[str]:
    if not isinstance(step, dict):
        return None
    for key in ("final_obs", "terminal_obs"):
        if step.get(key):
            return step[key]
    for att in reversed(step.get("attempts") or []):
        if not isinstance(att, dict):
            continue
        post = att.get("post") if isinstance(att.get("post"), dict) else {}
        for oid in (post.get("obs_id"), att.get("obs_after"), att.get("obs_before")):
            if oid:
                return oid
    return None


def collect_run_verdict_evidence(run: dict, run_dir: Path) -> list[dict]:
    """Collect deduplicated conclusive screenshot evidence entries for a regression run."""
    run_dir = Path(run_dir)
    verdict = run.get("verdict") or {}
    verdict_kind = verdict.get("verdict") or "pending"
    steps_by_id = {
        s["step_id"]: s
        for s in _flatten_steps((run.get("steps") or []) + (run.get("cleanup") or []) + (run.get("capability_preconditions") or []))
        if s.get("step_id")
    }

    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(role: str, result: str, obs_id: Optional[str], reason: Optional[str] = None,
            *, preloaded_meta: Optional[dict] = None) -> None:
        meta = preloaded_meta if preloaded_meta is not None else (read_obs_meta(run_dir, obs_id) if obs_id else None)
        key = (role, obs_id or "")
        if key in seen:
            return
        seen.add(key)
        if meta is not None:
            item = {
                "role": role,
                "result": result,
                "verdict": verdict_kind,
                **meta,
            }
        else:
            item = {
                "role": role,
                "result": result,
                "verdict": verdict_kind,
                "obs_id": obs_id,
                "screenshot": None,
                "screenshot_status": "unavailable",
                "screenshot_exists": False,
                "screenshot_reason": "该阶段未采集到可用观测（可能设备离线、进程未就绪或前置拦截早于观测）",
            }
        if reason:
            item["reason"] = reason
        entries.append(item)

    # 1. Findings directly explaining failed / error / blocked / pending
    for f in verdict.get("findings") or []:
        res = f.get("result")
        if res == "not_verified":
            continue
        ev = f.get("evidence") if isinstance(f.get("evidence"), dict) else {}
        step_id = f.get("step") or ev.get("step")
        obs_id = ev.get("obs") or ev.get("obs_after")
        if not obs_id and step_id and step_id in steps_by_id:
            obs_id = _step_obs_id(steps_by_id[step_id])
        if not obs_id and f.get("kind") in ("preflight", "env_requirement"):
            obs_id = run.get("blocked_observation")
        if not obs_id and f.get("kind") == "assertion" and f.get("id"):
            matched_a = next((a for a in (run.get("assertions") or []) if a.get("id") == f.get("id")), None)
            if matched_a:
                obs_id = (matched_a.get("evidence") or {}).get("obs")
                if not obs_id and matched_a.get("at") in steps_by_id:
                    obs_id = _step_obs_id(steps_by_id[matched_a["at"]])
        role = f"{f.get('kind', 'finding')}:{f.get('id') or step_id or res}"
        add(role, str(res or verdict_kind), obs_id, f.get("reason"))

    # 2. Decisive required assertions (especially for passed / failed / pending)
    for a in run.get("assertions") or []:
        if a.get("advisory"):
            continue
        ares = a.get("result")
        if ares in ("pass", "fail", "error", "pending", "undeterminable"):
            ev = a.get("evidence") if isinstance(a.get("evidence"), dict) else {}
            obs_id = ev.get("obs") or (_step_obs_id(steps_by_id.get(a.get("at"))) if a.get("at") else None)
            if obs_id:
                add(f"assertion:{a.get('id')}", str(ares), obs_id, a.get("desc") or a.get("reason"))

    # 3. Blocked preflight/env observation explicitly retained by runner
    if run.get("blocked_observation") and not any(e.get("obs_id") == run["blocked_observation"] for e in entries):
        add("preflight_blocked", verdict_kind, run["blocked_observation"], "前置检查或环境授权未满足时的现场取证")

    # 4. Page UI alerts (product anomaly candidates)
    for u in (run.get("ui_alerts") or [])[:5]:
        oid = u.get("obs")
        if oid and not any(e.get("obs_id") == oid and e.get("role", "").startswith("ui_alert:") for e in entries):
            add(f"ui_alert:{oid}", "alert", oid, "；".join(u.get("texts") or [])[:120])

    # 5. Guarantee conclusive visual evidence (preferring last in-app step screenshot over post-cleanup launcher)
    if not any(e.get("screenshot_status") == "ok" for e in entries):
        latest = latest_obs_evidence(run_dir, prefer_ok=True)
        picked = False
        for st in reversed(_flatten_steps(run.get("steps") or [])):
            oid = _step_obs_id(st)
            if oid:
                meta = read_obs_meta(run_dir, oid)
                if meta and meta.get("screenshot_status") == "ok":
                    if latest and latest.get("obs_id") == oid and latest.get("fallback_from_corrupt"):
                        meta = latest
                    add(f"last_step:{st.get('step_id')}", verdict_kind, oid, "业务步骤终态截图", preloaded_meta=meta)
                    picked = True
                    break
        if not picked:
            if latest is not None:
                existing = next((e for e in entries if e.get("obs_id") == latest["obs_id"]), None)
                if existing is not None:
                    if latest.get("fallback_from_corrupt"):
                        existing["fallback_from_corrupt"] = True
                        existing["corrupt_observations_skipped"] = list(latest.get("corrupt_observations_skipped") or [])
                else:
                    add("terminal_observation", verdict_kind, latest["obs_id"], "运行终态最新可用观测截图",
                        preloaded_meta=latest)
            elif not entries:
                add("terminal_observation", verdict_kind, None, "本次运行未产生观测截图")

    return entries


def collect_run_metrics(
    run: dict,
    run_dir: Path,
    *,
    phase_ms: Optional[dict] = None,
) -> dict:
    """Compute lightweight local observability metrics (for reports & future Console consumption)."""
    run_dir = Path(run_dir)
    obs_ids = list_obs_ids(run_dir)
    shot_counts: Counter[str] = Counter()
    tree_counts: Counter[str] = Counter()
    corrupt_obs = 0
    for oid in obs_ids:
        try:
            obs_path = safe_rel_evidence_path(run_dir, f"obs/{oid}/observation.json")
            if not obs_path.is_file():
                if obs_path.exists():
                    corrupt_obs += 1
                continue
            obs = read_json(obs_path, {})
        except (OSError, ValueError, RecursionError):
            corrupt_obs += 1
            continue
        if not isinstance(obs, dict) or not obs:
            corrupt_obs += 1
            continue
        shot_st = ((obs.get("screenshot") or {}).get("status") if isinstance(obs.get("screenshot"), dict) else None) or "missing"
        tree_st = ((obs.get("tree") or {}).get("status") if isinstance(obs.get("tree"), dict) else None) or "missing"
        shot_counts[shot_st] += 1
        tree_counts[tree_st] += 1

    all_steps = _flatten_steps((run.get("steps") or []) + (run.get("cleanup") or []))
    attempts_total = sum(len(s.get("attempts") or []) for s in all_steps if not s.get("sub_steps"))
    retries = sum(max(0, len(s.get("attempts") or []) - 1) for s in all_steps if not s.get("sub_steps"))
    recoveries = sum(1 for s in all_steps for r in (s.get("recoveries") or []) if r.get("performed"))

    events = read_jsonl(run_dir / "events.jsonl")
    dispatches = sum(1 for e in events if e.get("event") == "dispatch")
    ev_list = run.get("verdict_evidence") or []
    verdict_shots_ok = sum(1 for e in ev_list if e.get("screenshot_status") == "ok")

    out = {
        "schema_version": 1,
        "obs_count": len(obs_ids),
        "actions": int(run.get("actions") or 0),
        "dispatches": dispatches,
        "attempts": attempts_total,
        "retries": retries,
        "recoveries": recoveries,
        "ui_alerts": len(run.get("ui_alerts") or []),
        "screenshots": {
            "ok": shot_counts.get("ok", 0),
            "withheld": shot_counts.get("withheld", 0),
            "error": shot_counts.get("error", 0),
            "skipped": shot_counts.get("skipped", 0),
        },
        "trees": {
            "ok": tree_counts.get("ok", 0),
            "empty": tree_counts.get("empty", 0),
            "stale": tree_counts.get("stale", 0),
            "unavailable": tree_counts.get("unavailable", 0),
            "error": tree_counts.get("error", 0),
            "not_collected": tree_counts.get("not_collected", 0),
        },
        "verdict_evidence_count": len(ev_list),
        "verdict_screenshots_ok": verdict_shots_ok,
    }
    if corrupt_obs:
        out["corrupt_observations"] = corrupt_obs
    if phase_ms:
        out["phase_ms"] = {k: int(round(v)) for k, v in phase_ms.items() if v is not None}
        if "total" in out["phase_ms"]:
            out["total_ms"] = out["phase_ms"]["total"]
    return out


def classify_explore_verdict(exp: dict) -> dict:
    """Map exploration exit reason, anomalies, and invariant violations into unified four-state verdict."""
    reason = ((exp.get("exit") or {}).get("reason")) or "unknown"
    anomalies = exp.get("anomalies") or []
    violations = [v for v in (exp.get("invariant_violations") or []) if isinstance(v, dict)]
    confirmed_fails = [v for v in violations if v.get("severity") == "failed"]
    pending_viols = [v for v in violations if v.get("severity") == "pending"]
    product_verdict = None
    attribution = None
    if confirmed_fails:
        product_verdict, attribution = "failed", "product"
    elif anomalies:
        product_verdict = "failed"
    elif pending_viols:
        product_verdict, attribution = "pending", "requirement_unclear"
    if reason in ("preflight_blocked", "human_handoff", "reset_failed"):
        v, label = "blocked", "阻塞"
    elif reason in ("tool_error", "error"):
        v, label = "error", "执行错误"
    elif confirmed_fails:
        v, label = "failed", "失败（违反已确认产品不变量）"
    elif anomalies:
        v, label = "failed", "失败（发现异常候选）"
    elif pending_viols:
        v, label = "pending", "待确认（发现未确认不变量异常）"
    else:
        v, label = "passed", "通过（探索完成）"
    return {
        "verdict": v,
        "label": label,
        "exit_reason": reason,
        "anomaly_count": len(anomalies),
        "invariant_violation_count": len(violations),
        "product_verdict": product_verdict,
        "product_failed": product_verdict == "failed",
        "attribution": attribution,
    }


def collect_explore_verdict_evidence(exp: dict, run_dir: Path) -> list[dict]:
    """Collect conclusive screenshots for exploration (preflight block, handoff, anomalies, invariants, unknown states, transitions)."""
    run_dir = Path(run_dir)
    vinfo = exp.get("verdict") if isinstance(exp.get("verdict"), dict) else classify_explore_verdict(exp)
    vkind = vinfo.get("verdict") or "passed"
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(role: str, result: str, obs_id: Optional[str], reason: Optional[str] = None,
            *, preloaded_meta: Optional[dict] = None) -> None:
        key = (role, obs_id or "")
        if key in seen:
            return
        seen.add(key)
        meta = preloaded_meta if preloaded_meta is not None else (read_obs_meta(run_dir, obs_id) if obs_id else None)
        if meta is not None:
            item = {"role": role, "result": result, "verdict": vkind, **meta}
        else:
            item = {
                "role": role,
                "result": result,
                "verdict": vkind,
                "obs_id": obs_id,
                "screenshot": None,
                "screenshot_status": "unavailable",
                "screenshot_exists": False,
                "screenshot_reason": "该阶段未采集到可用观测截图",
            }
        if reason:
            item["reason"] = reason
        entries.append(item)

    ex = exp.get("exit") or {}
    if exp.get("blocked_observation"):
        add("explore_blocked", "blocked", exp["blocked_observation"], f"探索阻塞：{ex.get('reason')}")
    if ex.get("final_obs"):
        add(f"exit:{ex.get('reason', 'exit')}", vkind, ex["final_obs"], exp.get("action_required") or ex.get("reason"))

    for idx, v in enumerate(exp.get("invariant_violations") or [], 1):
        if isinstance(v, dict):
            add(f"invariant:{v.get('rule_id')}:{idx}", v.get("severity") or "failed",
                v.get("obs_after") or v.get("obs_before"), v.get("summary"))

    for idx, a in enumerate(exp.get("anomaly_records") or [], 1):
        add(f"anomaly:{idx}", "failed", a.get("obs"), a.get("message"))

    for st_name, st_info in (exp.get("states") or {}).items():
        if isinstance(st_info, dict) and not st_info.get("declared", True) and st_info.get("obs"):
            add(f"unknown_state:{st_name}", "pending", st_info["obs"], f"未声明页面 {st_name}")

    for t in (exp.get("transitions") or [])[:12]:
        oid = t.get("obs_after") or t.get("obs_before")
        if oid:
            add(f"transition:{t.get('id')}", "passed", oid, f"{t.get('from')} -> 点击「{t.get('label')}」-> {t.get('to')}")

    if not entries:
        latest = latest_obs_evidence(run_dir, prefer_ok=True)
        add("terminal_observation", vkind, latest["obs_id"] if latest else None,
            f"探索终态：{ex.get('reason')}", preloaded_meta=latest)
    elif not any(e.get("screenshot_status") == "ok" for e in entries):
        latest = latest_obs_evidence(run_dir, prefer_ok=True)
        if latest is not None and latest.get("fallback_from_corrupt"):
            existing = next((e for e in entries if e.get("obs_id") == latest["obs_id"]), None)
            if existing is not None:
                existing["fallback_from_corrupt"] = True
                existing["corrupt_observations_skipped"] = list(latest.get("corrupt_observations_skipped") or [])
            else:
                add("terminal_observation", vkind, latest["obs_id"],
                    f"探索终态：{ex.get('reason')}", preloaded_meta=latest)
    return entries


def collect_session_evidence(
    tr: dict,
    session_dir: Path,
    *,
    knowledge=None,
    goal: str = "",
) -> dict:
    """Build four-state counts, enriched trail, invariant violations, and conclusive verdict_evidence for a session."""
    session_dir = Path(session_dir)
    counts = {"passed": 0, "failed": 0, "blocked": 0, "error": 0, "pending": 0, "observe": 0}
    enriched_trail: list[dict] = []
    verdict_evidence: list[dict] = []
    seen_ev: set[tuple[str, str]] = set()
    ui_alerts: list[dict] = []
    violations = detect_session_invariants(tr, session_dir, knowledge=knowledge, goal=goal)
    kgen005_obs = {v.get("obs_after") for v in violations if v.get("rule_id") == "K-GEN-005"}

    def add_ev(role: str, result: str, obs_id: Optional[str], reason: Optional[str] = None,
               *, preloaded_meta: Optional[dict] = None) -> None:
        key = (role, obs_id or "")
        if key in seen_ev:
            return
        seen_ev.add(key)
        meta = preloaded_meta if preloaded_meta is not None else (read_obs_meta(session_dir, obs_id) if obs_id else None)
        if meta is not None:
            item = {"role": role, "result": result, **meta}
        else:
            item = {
                "role": role,
                "result": result,
                "obs_id": obs_id,
                "screenshot": None,
                "screenshot_status": "unavailable",
                "screenshot_exists": False,
                "screenshot_reason": "该步骤无对应截图观测",
            }
        if reason:
            item["reason"] = reason
        verdict_evidence.append(item)

    for it in tr.get("items") or []:
        kind = it.get("kind")
        if kind == "observe":
            counts["observe"] += 1
            oid = it.get("obs")
            meta = read_obs_meta(session_dir, oid)
            enriched_trail.append({
                "kind": "observe",
                "obs": oid,
                "label": it.get("label"),
                "state": it.get("state"),
                "ts": it.get("ts"),
                "screenshot": meta.get("screenshot") if meta else None,
                "screenshot_status": meta.get("screenshot_status") if meta else "unavailable",
            })
            if meta and meta.get("ui_alerts"):
                ui_alerts.append({"obs": oid, "ts": meta.get("ts"), "texts": meta["ui_alerts"],
                                  "screenshot": meta.get("screenshot")})
                if oid not in kgen005_obs:
                    add_ev(f"ui_alert:{oid}", "failed", oid, "；".join(meta["ui_alerts"])[:120])
        elif kind in ("act", "rejected", "error", "incomplete"):
            req = it.get("request") or {}
            outcome = it.get("outcome")
            if kind == "error" or outcome == "error":
                bucket = "error"
            elif kind in ("rejected", "incomplete") or outcome in ("blocked", "not_run"):
                bucket = "blocked"
            elif outcome in ("fail_candidate", "failed"):
                bucket = "failed"
            elif str(outcome).startswith("passed"):
                bucket = "passed"
            else:
                bucket = "pending"
            counts[bucket] += 1
            obs_before = it.get("obs_before")
            obs_after = it.get("obs_after")
            meta_before = read_obs_meta(session_dir, obs_before) if obs_before else None
            meta_after = read_obs_meta(session_dir, obs_after) if obs_after else None
            primary_obs = obs_after or obs_before
            row = {
                "seq": it.get("seq"),
                "step": it.get("step_id"),
                "kind": kind,
                "bucket": bucket,
                "action": req.get("action"),
                "select": req.get("select"),
                "target": req.get("target"),
                "point": req.get("point"),
                "outcome": outcome,
                "dispatched": it.get("dispatched"),
                "effect_unknown": it.get("effect_unknown"),
                "obs": [obs_before, obs_after],
                "screenshot_before": meta_before.get("screenshot") if meta_before else None,
                "screenshot_after": meta_after.get("screenshot") if meta_after else None,
                "screenshot_status": (meta_after or meta_before or {}).get("screenshot_status", "unavailable"),
                "reason": it.get("reason") or ((it.get("record") or {}).get("reason") if isinstance(it.get("record"), dict) else None),
            }
            enriched_trail.append(row)
            if bucket in ("failed", "error", "blocked"):
                fallback_status = outcome if outcome is not None else kind
                add_ev(f"step:{it.get('step_id') or it.get('seq')}", bucket, primary_obs, row["reason"] or f"{req.get('action')} -> {fallback_status}")

    for v in violations:
        if v.get("severity") == "failed":
            counts["failed"] += 1
        else:
            counts["pending"] += 1
        add_ev(
            f"invariant:{v['rule_id']}:{v.get('obs_after') or 'session'}",
            v["severity"],
            v.get("obs_after") or v.get("obs_before"),
            v["summary"],
        )

    has_confirmed_inv_fail = any(v.get("severity") == "failed" for v in violations)
    has_pending_inv = any(v.get("severity") == "pending" for v in violations)
    if has_confirmed_inv_fail:
        product_verdict, attribution = "failed", "product"
    elif counts["failed"]:
        product_verdict, attribution = "failed", None
    elif has_pending_inv:
        product_verdict, attribution = "pending", "requirement_unclear"
    else:
        product_verdict, attribution = None, None

    if counts["error"]:
        overall = ("error", "执行错误")
    elif has_confirmed_inv_fail:
        overall = ("failed", "失败（违反已确认产品不变量）")
    elif counts["failed"]:
        overall = ("failed", "失败（含异常候选）")
    elif counts["blocked"]:
        overall = ("blocked", "阻塞（含受阻/未完成动作）")
    elif has_pending_inv:
        overall = ("pending", "待确认（发现未确认不变量异常）")
    elif counts["passed"] or counts["observe"]:
        overall = ("passed", "通过（会话正常）")
    else:
        overall = ("pending", "待确认（空会话）")

    latest = latest_obs_evidence(session_dir, prefer_ok=True)
    if latest:
        existing = next((e for e in verdict_evidence if e.get("obs_id") == latest["obs_id"]), None)
        if existing is not None:
            if latest.get("fallback_from_corrupt"):
                existing["fallback_from_corrupt"] = True
                existing["corrupt_observations_skipped"] = list(latest.get("corrupt_observations_skipped") or [])
        else:
            add_ev("latest_observation", overall[0], latest["obs_id"], "会话最新观测现场截图", preloaded_meta=latest)
    elif not verdict_evidence:
        add_ev("latest_observation", overall[0], None, "会话暂无观测截图")

    obs_ids = list_obs_ids(session_dir)
    shot_counts: Counter[str] = Counter()
    corrupt_obs = 0
    for oid in obs_ids:
        meta = read_obs_meta(session_dir, oid)
        if meta:
            shot_counts[meta["screenshot_status"]] += 1
        elif is_corrupt_obs_entry(session_dir, oid):
            corrupt_obs += 1

    metrics = {
        "schema_version": 1,
        "obs_count": len(obs_ids),
        "actions": int(tr.get("actions") or 0),
        "screenshots": {
            "ok": shot_counts.get("ok", 0),
            "withheld": shot_counts.get("withheld", 0),
            "error": shot_counts.get("error", 0),
            "skipped": shot_counts.get("skipped", 0),
        },
        "verdict_evidence_count": len(verdict_evidence),
        "verdict_screenshots_ok": sum(1 for e in verdict_evidence if e.get("screenshot_status") == "ok"),
    }
    if corrupt_obs:
        metrics["corrupt_observations"] = corrupt_obs

    return {
        "verdict": overall[0],
        "label": overall[1],
        "product_verdict": product_verdict,
        "product_failed": product_verdict == "failed",
        "attribution": attribution,
        "counts": counts,
        "trail": enriched_trail,
        "ui_alerts": ui_alerts,
        "invariant_violations": violations,
        "verdict_evidence": verdict_evidence,
        "metrics": metrics,
    }
