"""Read-only inventory and the existing promotion gates; no new maturity or coverage rules."""
from collections import Counter
import json
from pathlib import Path
import traceback
from typing import Optional

from . import cases as C
from .knowledge import KnowledgeStore, item_status


SCOPE = {"missing_sources": "only_explicitly_requested_ids", "runtime_applicability": "not_checked",
         "evidence_packages": "not_checked", "coverage": "not_assessed"}


class _SourceShapeError(ValueError):
    pass


def _validate_source(case):
    """Check collection shapes before helpers dereference nested rows; not a new promotion gate."""
    def objects(value, where, nullable=False):
        if value is None and nullable:
            return []
        if not isinstance(value, list):
            raise _SourceShapeError(f"{where} 须为对象列表")
        for index, row in enumerate(value):
            if not isinstance(row, dict):
                raise _SourceShapeError(f"{where}[{index}] 须为对象")
        return value

    for key in ("steps", "cleanup", "assertions", "sources", "history", "knowledge_used", "replays"):
        if key in case:
            objects(case[key], key)
    for key in ("test_data", "safety"):
        if key in case and case[key] is not None and not isinstance(case[key], dict):
            raise _SourceShapeError(f"{key} 须为对象")
    if isinstance(case.get("safety"), dict) and "safe_stop" in case["safety"]:
        objects(case["safety"]["safe_stop"], "safety.safe_stop")
    for index, replay in enumerate(case.get("replays", [])):
        prefix = f"replays[{index}]"
        if "assertions" in replay:
            objects(replay["assertions"], prefix + ".assertions", nullable=True)
        for key in ("facts", "oracle_facts", "coverage"):
            value = replay.get(key)
            if value is not None and not isinstance(value, dict):
                raise _SourceShapeError(f"{prefix}.{key} 须为对象")
        coverage = replay.get("coverage") or {}
        if "assertions" in coverage:
            objects(coverage["assertions"], prefix + ".coverage.assertions", nullable=True)


def _review(info):
    binding = (info.get("record") or {}).get("binding")
    current = info["current"]
    available = isinstance(binding, dict)
    return {k: info[k] for k in ("required", "valid", "state", "origin_signals")} | {
        "binding_available": available,
        "changed_binding_fields": sorted(k for k, value in current.items()
                                         if available and binding.get(k) != value),
        "unexpected_binding_field_count": len(set(binding) - set(current)) if available else 0,
        "engine_changes": info.get("engine_changes"),
        "current": current,
        **({"revocation": info.get("revocation")} if info["state"] == "revoked" else {})}


def _current_review(info):
    """Explain the existing review result without inventing execution eligibility."""
    state = info["state"]
    message = {
        "approved": "资产审核在当前上下文有效；不等于所有重放原件完整或当前现场可执行。",
        "not_required": "当前资产无需该审核；这不是已审核、原件齐全或可执行的证明。",
        "stale": "当前审核已失效；记录成熟度与历史重放不能替代当前有效审核。",
        "pending": "尚无当前有效审核；记录成熟度与历史重放不能替代审核。",
        "revoked": "审核已撤销；保留历史成熟度不代表恢复资格。",
    }.get(state, "请核对当前审核状态；本输出不证明现场执行资格。")
    return {"scope": "asset_review_only", "state": state,
            "required": info["required"], "valid": info["valid"],
            "execution_eligibility": "not_evaluated", "message": message}


def _load_case_roles(ws):
    path = ws.root / "case_roles.json"
    if not path.is_file():
        return {}, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("case_roles.json 须为对象")
    return dict(data.get("roles") or {}), dict(data.get("cases") or {})


def _is_approved_regression(row: dict) -> bool:
    review = row.get("review")
    if not isinstance(review, dict) or "required" not in review:
        return False
    return row.get("status") == "regression" and (review["required"] is False or bool(review.get("valid")))


def _one(ws, cid, knowledge, policy, to, reviewer, allow_offline, known_issue,
         *, apps=None, contexts=None, engine_files=None, role_defs=None, case_roles=None):
    path = ws.case_path(cid)
    row = {"case": cid, "source": "present" if path.is_file() else "missing", "status": None}
    if row["source"] == "missing":
        return row
    role_entry = (case_roles or {}).get(cid) or {}
    asset_role = role_entry.get("role") or "unclassified"
    role_meta = (role_defs or {}).get(asset_role) or {}
    row["asset_role"] = asset_role
    row["business_coverage"] = bool(role_meta.get("business_coverage", False))
    if role_entry.get("baseline_refs"):
        row["baseline_refs"] = list(role_entry["baseline_refs"])
    stage = "source"
    try:
        case = ws.load_case(cid)
        if not isinstance(case, dict) or not isinstance(case.get("app"), str):
            raise _SourceShapeError("资产须为对象并声明字符串 app")
        _validate_source(case)
        status = case.get("status", "draft")
        row.update(app=case["app"], status=status if isinstance(status, str) else None,
                   scope=dict(SCOPE), recorded_maturity=status if isinstance(status, str) else None)
        stage = "app"
        app_id = case["app"]
        app = apps.get(app_id) if apps is not None else None
        if app is None:
            app = ws.app(app_id)
            if apps is not None:
                apps[app_id] = app
        context = contexts.get(app_id) if contexts is not None else None
        if context is None:
            context = C.review_context(ws, app)
            if contexts is not None:
                contexts[app_id] = context
        stage = "review"
        review = C.review_status(ws, case, knowledge, app=app, policy=policy, context=context,
                                 **({"engine_files": engine_files} if engine_files is not None else {}))
        row["review"] = _review(review)
        row["current_review_validity"] = _current_review(review)
        stage = "definition"
        row["issues"] = C.lint(case, app, knowledge, policy)
        stage = "replay"
        basis = C.replay_basis(case)
        row["replay"] = {k: basis[k] for k in
                         ("ok", "why", "hash", "count", "replays", "ignored", "coverage", "product", "signature", "conflicts", "version_diff")
                         if k in basis}
        row["replay_basis_scope"] = {
            "source": "asset_replay_records_for_current_definition",
            "original_evidence_completeness": "not_evaluated",
            "message": "重放数量和产品结论来自资产记录，不表示本机原件已完整核验。"}
        product = case.get("product_status")
        row["recorded_product_status"] = ({k: product[k] for k in ("status", "issue", "signature", "since_hash")
                                           if k in product} if isinstance(product, dict) else None)
        if row["status"] == "regression" and isinstance(product, dict) and product.get("status") == "known_failure":
            rec = C.known_failure_recovery_basis(case)
            if rec["ok"]:
                try:
                    C._verify_regression_oracles(case, rec["rows"], knowledge, allow_offline)
                except PermissionError as exc:
                    row["known_failure_recovery"] = {"status": "blocked", "reason": str(exc)}
                else:
                    row["known_failure_recovery"] = {
                        "status": "eligible",
                        "replays": rec["replays"],
                        "hash": rec["hash"],
                    }
            else:
                row["known_failure_recovery"] = {"status": "blocked", "reason": rec["why"]}
        row["recorded_validation_levels"] = dict(sorted(Counter(
            r.get("validation_level") if isinstance(r.get("validation_level"), str) else "unspecified"
            for r in case.get("replays", [])).items()))
        stage = "references"
        refs, _, _ = C._condition_references(case, app, knowledge)
        row["oracle_references"] = [
            {"id": kid, "stored_status": item_status(item) if item is not None else "missing",
             "kind": item.get("kind") if item is not None else None}
            for kid in sorted(refs) for item in [knowledge.get(kid)]]
        stage = "promotion"
        target = to if to is not None else C.NEXT.get(row["status"])
        if to is None and row["status"] == "regression":
            row["promotion"] = {"to": None, "status": "no_next_stage"}
        else:
            try:
                preview = C.promote(ws, cid, target, knowledge, reviewer, allow_offline,
                                    known_issue, dry_run=True, app=app, policy=policy,
                                    context=context, engine_files=engine_files)
                row["promotion"] = {"to": target, "status": "eligible", "preview": preview}
            except PermissionError as exc:
                row["promotion"] = {"to": target, "status": "blocked", "reason": str(exc)}
    except Exception as exc:
        # An inventory must keep later rows. Distinguish recognized source errors from
        # unexpected inspection faults, retaining the traceback and CLI failure status.
        source_error = (isinstance(exc, _SourceShapeError) or
                        (stage == "source" and isinstance(exc, (json.JSONDecodeError, OSError))) or
                        (stage == "app" and isinstance(exc, (ValueError, OSError))))
        row["error"] = {"stage": stage, "type": type(exc).__name__, "message": str(exc),
                        "kind": "source_error" if source_error else "inspection_error"}
        if not source_error:
            row["error"]["trace"] = traceback.format_exc()[-2000:]
    return row


ONEBOX_BASELINE_ID = "onebox-10month-20261027"
ONEBOX_BASELINE_REL = Path("docs") / "baselines" / f"{ONEBOX_BASELINE_ID}.json"


def _locate_onebox_baseline(ws) -> Optional[Path]:
    root = Path(ws.root).resolve()
    candidates = []
    if len(root.parents) >= 2:
        candidates.append(root.parents[1] / ONEBOX_BASELINE_REL)
    candidates.append(root.parent / ONEBOX_BASELINE_REL)
    for path in candidates:
        if path.is_file():
            return path
    return None


def _compute_onebox_coverage(ws, present_rows: list[dict]) -> dict:
    path = _locate_onebox_baseline(ws)
    if path is None:
        return {"available": False, "baseline_id": ONEBOX_BASELINE_ID}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"available": False, "baseline_id": ONEBOX_BASELINE_ID}
    raw_rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(raw_rows, list):
        return {"available": False, "baseline_id": ONEBOX_BASELINE_ID}
    baseline_rows = {
        r["id"]: r for r in raw_rows if isinstance(r, dict) and isinstance(r.get("id"), str)
    }
    approved_refs: set[str] = set()
    all_biz_refs: set[str] = set()
    for row in present_rows:
        if not row.get("business_coverage"):
            continue
        refs = [ref for ref in (row.get("baseline_refs") or []) if isinstance(ref, str) and ref in baseline_rows]
        if not refs:
            continue
        all_biz_refs.update(refs)
        if _is_approved_regression(row):
            approved_refs.update(refs)
    draft_only_refs = all_biz_refs - approved_refs
    l0_ids = {rid for rid, meta in baseline_rows.items() if meta.get("level") == "L0"}
    by_group: dict[str, dict] = {}
    for rid, meta in baseline_rows.items():
        grp = str(meta.get("group") or "未分组")
        bucket = by_group.setdefault(grp, {"total": 0, "total_l0": 0, "covered": 0, "covered_l0": 0, "draft_only": 0})
        bucket["total"] += 1
        is_l0 = rid in l0_ids
        if is_l0:
            bucket["total_l0"] += 1
        if rid in approved_refs:
            bucket["covered"] += 1
            if is_l0:
                bucket["covered_l0"] += 1
        elif rid in draft_only_refs:
            bucket["draft_only"] += 1
    return {
        "available": True,
        "baseline_id": str(data.get("baseline_id") or ONEBOX_BASELINE_ID),
        "total_rows": len(baseline_rows),
        "total_l0_rows": len(l0_ids),
        "covered_rows": len(approved_refs),
        "covered_l0_rows": len(approved_refs & l0_ids),
        "covered_ref_ids": sorted(approved_refs),
        "draft_only_rows": len(draft_only_refs),
        "draft_only_ref_ids": sorted(draft_only_refs),
        "by_group": dict(sorted(by_group.items())),
    }


def readiness(ws, case_ids=None, *, to=None, reviewer=None, allow_offline=False, known_issue=None, role=None):
    """Directory enumeration cannot discover unrequested missing assets or certify field evidence."""
    if role is not None and (not isinstance(role, str) or not role.strip()):
        raise ValueError("role 过滤参数须为非空字符串")
    directory = ws.root / "cases"
    explicit = bool(case_ids)
    ids = list(dict.fromkeys(case_ids)) if explicit else sorted(p.stem for p in directory.glob("*.json"))
    for cid in ids:
        C.validate_case_id(cid)
    role_defs, case_roles = _load_case_roles(ws)
    if role is not None:
        ids = [cid for cid in ids if ((case_roles.get(cid) or {}).get("role") or "unclassified") == role]
    live_knowledge = KnowledgeStore(ws.root)
    try:
        knowledge = live_knowledge.snapshot()
    except Exception:
        knowledge = live_knowledge
    policy = ws.policy()
    apps, contexts = {}, {}
    rows = [_one(ws, cid, knowledge, policy, to, reviewer, allow_offline, known_issue,
                 apps=apps, contexts=contexts, role_defs=role_defs, case_roles=case_roles) for cid in ids]
    source = Counter(r["source"] for r in rows)
    errors = sum("error" in r for r in rows)
    present_rows = [r for r in rows if r.get("source") == "present" and "asset_role" in r]
    by_role = {}
    for role_key in sorted({r["asset_role"] for r in present_rows}):
        group = [r for r in present_rows if r["asset_role"] == role_key]
        by_role[role_key] = {
            "total": len(group),
            "business_coverage": bool((role_defs.get(role_key) or {}).get("business_coverage", False)),
            "maturity": dict(sorted(Counter(r["status"] for r in group if isinstance(r.get("status"), str)).items())),
            "review": dict(sorted(Counter(r["review"]["state"] for r in group if "review" in r).items())),
            "approved_regression": sum(1 for r in group if _is_approved_regression(r)),
        }
    biz_rows = [r for r in present_rows if r.get("business_coverage")]
    summary = {"requested": len(ids), "source": dict(sorted(source.items())), "analysis_errors": errors,
               "inspection_errors": sum(r.get("error", {}).get("kind") == "inspection_error" for r in rows),
               "maturity": dict(sorted(Counter(r["status"] for r in rows if isinstance(r["status"], str)).items())),
               "review": dict(sorted(Counter(r["review"]["state"] for r in rows if "review" in r).items())),
               "promotion": dict(sorted(Counter(r["promotion"]["status"] for r in rows if "promotion" in r).items())),
               "by_role": by_role,
               "business_regression": {
                   "total_business_cases": len(biz_rows),
                   "approved_regression": sum(1 for r in biz_rows if _is_approved_regression(r)),
               },
               "onebox_baseline_coverage": _compute_onebox_coverage(ws, present_rows)}
    return {"schema": 1, "scope": {**SCOPE,
                                   "selection": "role_filter" if (role is not None and not explicit)
                                   else ("explicit_ids" if explicit else "directory"),
                                   "source_directory_exists": directory.is_dir(),
                                   **({"role": role} if role is not None else {})},
            "promotion_options": {"to": to, "reviewer_supplied": bool(reviewer),
                                  "allow_offline": allow_offline, "known_issue_supplied": bool(known_issue)},
            "incomplete": bool(errors or source["missing"] or not directory.is_dir()),
            "summary": summary, "results": rows}
