"""经验与 RSI v0.1：候选记录 → 重放/回归验证 → 采纳（版本化 overlay）→ 可回滚。

- 经验可以自动积累为 candidate；AUTO_ADOPTABLE 类型验证通过后可显式 adopt 而无需 reviewer，其余须 reviewer。
  任何类型都不会自动采纳，overlay 只读取已 adopt 的条目。
- 产品断言、关键步骤、安全边界不在经验可改范围：case 变更走 cases.promote（需评审），
  policy.json 不会被任何经验读取或修改。
- 验证必须覆盖产生该经验之外的用例（等待时长绑定单个步骤，改为来源之外的设备），且与基线对比无回退，
  避免只在单一样例上"变好"；基线判出的产品失败在试验组变成阻塞/待确认也算回退。
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from .outcomes import has_execution_error, iter_case_steps
from .locate import locator_fingerprint
from .util import append_jsonl, new_id, now_iso, read_json, read_jsonl, session_lock, write_json

AUTO_ADOPTABLE = {"locator_preference", "wait_timeout"}  # 其余类型（interrupt_rule、state_signature…）adopt 须 --reviewer
FORBIDDEN = {"assertion_change", "step_removal", "policy_change"}


class Overlay:
    def __init__(self, items: list, version: int = 0, trial: Optional[dict] = None):
        self.version, self.trial = version, (trial or {}).get("id")
        self.locator, self.waits, self.bindings = {}, {}, {}
        self.locator_ignored = {}
        for it in items + ([trial] if trial else []):
            ch = it["change"]
            if it["kind"] == "locator_preference":
                # 按窗口形态分组：直板窄屏上学到的偏好不带到折叠屏展开态（旧条目无 layout_key 时对所有形态生效）
                key = _pref_key(ch["target"], ch.get("layout_key"))
                self.locator[key] = ch["prefer_strategy_index"]
                self.bindings[key] = ch.get("locator_fingerprint")
            elif it["kind"] == "wait_timeout":
                self.waits[ch["key"]] = float(ch["timeout_s"])

    def locator_pref(self, target_id: str, layout_key: Optional[str] = None, target: Optional[dict] = None) -> Optional[int]:
        key = _pref_key(target_id, layout_key)
        if key not in self.locator:
            key = target_id
        index = self.locator.get(key)
        if (target is not None and self.bindings.get(key) == locator_fingerprint(target)
                and type(index) is int and 0 <= index < len(target.get("strategies", []))):
            self.locator_ignored.pop(key, None)
            return index
        if key in self.locator:
            self.locator_ignored[key] = "missing_binding" if not self.bindings.get(key) else "definition_changed_or_invalid_index"
        return None  # Legacy/unbound or stale history is preserved, never guessed.

    def wait_for(self, key: str, default: float, cap: float) -> float:
        return min(self.waits.get(key, default), cap)

    def describe(self) -> dict:
        return {"version": self.version, "trial": self.trial, "locator": self.locator, "waits": self.waits, "locator_ignored": self.locator_ignored}


def _is_link(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


class ExperienceStore:
    def __init__(self, root: Path, app_id: str, runs_dir: Optional[Path] = None):
        self.root, self.app_id = Path(root), app_id
        self.runs_dir = (
            Path(runs_dir) if runs_dir is not None
            else (self.root.parent / "runs" if self.root.name == "data" else self.root / "runs")
        )
        # Committed repository storage (written ONLY on explicit adopt / rollback):
        self.dir = self.root / "experience" / app_id
        self._committed_lock_dir = self.root / ".store-locks" / f"experience-{app_id}"
        self.targets_path = self.root / "apps" / app_id / "targets.json"
        self.committed_items_path = self.dir / "items.json"
        self.active_path = self.dir / "active.json"
        self.committed_ledger_path = self.dir / "ledger.jsonl"
        # Gitignored runtime candidate staging (written by propose_from_run / validate / save_item):
        self.staging_root = self.runs_dir / ".experience-candidates"
        self.staging_dir = self.staging_root / app_id
        self._lock_dir = self.staging_root / ".locks" / f"experience-{app_id}"
        self.items_path = self.staging_dir / "items.json"
        self.ledger_path = self.staging_dir / "ledger.jsonl"

    def _assert_safe_staging_path(self, path: Path) -> None:
        if _is_link(self.runs_dir):
            raise ValueError(f"runs 目录不能是符号链接或 junction：{self.runs_dir}")
        if _is_link(self.staging_root):
            raise ValueError(f"经验候选暂存目录不能是符号链接或 junction：{self.staging_root}")
        try:
            rel = path.relative_to(self.staging_root)
        except ValueError as exc:
            raise ValueError(f"经验候选路径越出暂存目录：{path}") from exc
        cur = self.staging_root
        for part in rel.parts:
            cur = cur / part
            if _is_link(cur):
                raise ValueError(f"经验候选路径不能包含符号链接或 junction：{cur}")
        if not path.resolve().is_relative_to(self.staging_root.resolve()):
            raise ValueError(f"经验候选路径越出暂存目录：{path}")

    def _committed_items(self) -> list:
        return read_json(self.committed_items_path, {"items": []})["items"]

    def _staging_items(self) -> list:
        self._assert_safe_staging_path(self.items_path)
        return read_json(self.items_path, {"items": []})["items"]

    def items(self) -> list:
        merged = {it["id"]: it for it in self._committed_items()}
        for it in self._staging_items():
            merged[it["id"]] = it
        return sorted(merged.values(), key=lambda i: i["id"])

    def get(self, xid: str) -> dict:
        for it in self.items():
            if it["id"] == xid:
                return it
        raise ValueError(f"没有经验 {xid}")

    def _save_item_unlocked(self, item: dict) -> None:
        self._assert_safe_staging_path(self.items_path)
        items = [it for it in self._staging_items() if it["id"] != item["id"]] + [item]
        write_json(self.items_path, {"items": sorted(items, key=lambda i: i["id"])})

    def _save_committed_item_unlocked(self, item: dict) -> None:
        items = [it for it in self._committed_items() if it["id"] != item["id"]] + [item]
        write_json(self.committed_items_path, {"items": sorted(items, key=lambda i: i["id"])})

    def _remove_staging_items_unlocked(self, xids: set) -> None:
        if not xids:
            return
        self._assert_safe_staging_path(self.items_path)
        if not self.items_path.exists():
            return
        staged = self._staging_items()
        remaining = [it for it in staged if it["id"] not in xids]
        if len(remaining) != len(staged):
            write_json(self.items_path, {"items": sorted(remaining, key=lambda i: i["id"])})

    def save_item(self, item: dict) -> None:
        self._assert_safe_staging_path(self._lock_dir / ".session.lock")
        with session_lock(self._lock_dir):
            self._save_item_unlocked(item)

    def active(self) -> dict:
        return read_json(self.active_path, {"version": 0, "items": []})

    def overlay(self, trial: Optional[str] = None, baseline_only: bool = False) -> Overlay:
        act = self.active()
        committed_by_id = {it["id"]: it for it in self._committed_items()} if act["items"] else {}
        items = [committed_by_id[x] if x in committed_by_id else self.get(x) for x in act["items"]]
        return Overlay(items, act["version"], None if baseline_only or not trial else self.get(trial))

    def log(self, action: str, *, committed: bool = False, **data) -> None:
        if committed:
            target = self.committed_ledger_path
        else:
            self._assert_safe_staging_path(self.ledger_path)
            target = self.ledger_path
        append_jsonl(target, {"ts": now_iso(), "action": action, **data})

    def ledger(self) -> list:
        self._assert_safe_staging_path(self.ledger_path)
        entries = []
        for idx, row in enumerate(read_jsonl(self.ledger_path)):
            entries.append((str(row.get("ts") or ""), 0, idx, row))
        for idx, row in enumerate(read_jsonl(self.committed_ledger_path)):
            entries.append((str(row.get("ts") or ""), 1, idx, row))
        entries.sort(key=lambda item: (item[0], item[1], item[2]))
        return [item[3] for item in entries]

    # ---- 候选 ----
    def propose_from_run(self, run: dict) -> list:
        created = []
        for step in run.get("steps", []):
            for att in step.get("attempts", []):
                loc = att.get("locate") or {}
                if loc.get("status") == "found" and loc.get("adapted") and loc.get("strategy_index") is not None:
                    change = {"target": loc["target"], "prefer_strategy_index": loc["strategy_index"],
                              "strategy_kind": loc["strategy_kind"],
                              "locator_fingerprint": loc.get("locator_fingerprint")}
                    if loc.get("layout_key"):
                        change["layout_key"] = loc["layout_key"]
                    created.append(self._upsert("locator_preference", change,
                        f"目标 {loc['target']} 的首选策略失败，第 {loc['strategy_index']} 号策略（{loc['strategy_kind']}）成功"
                        + (f"（窗口形态 {loc['layout_key']}）" if loc.get("layout_key") else ""),
                        run, step, att))
                post = att.get("post") or {}
                if post.get("met") and post.get("timeout_s") and post.get("elapsed_s", 0) > 0.7 * post["timeout_s"]:
                    key = f"{run['case']['id']}:{step['step_id']}"
                    created.append(self._upsert("wait_timeout", {"key": key, "timeout_s": round(post["elapsed_s"] * 1.5, 1)},
                                                f"{key} 的后置条件在超时窗口后段才出现", run, step, att))
        return [c for c in created if c]

    def _upsert(self, kind: str, change: dict, desc: str, run: dict, step: dict, att: dict) -> Optional[dict]:
        ev = {"run_id": run["run_id"], "case": run["case"]["id"], "step": step["step_id"],
              "attempt": att["n"], "obs": att.get("obs_before") or att.get("obs_after"), "device": run.get("device_spec")}
        self._assert_safe_staging_path(self._lock_dir / ".session.lock")
        with session_lock(self._lock_dir):
            for it in self.items():
                if it["kind"] != kind or it["status"] not in ("candidate", "validated", "adopted"):
                    continue
                if it["change"] == change:
                    it["evidence"].append(ev)
                    self._save_item_unlocked(it)
                    return None
                if (kind == "wait_timeout"
                        and it["change"].get("key") == change.get("key")
                        and (it["status"] == "candidate"
                             or float(change["timeout_s"]) <= float(it["change"]["timeout_s"]))):
                    if it["status"] == "candidate":
                        it["change"] = {**it["change"],
                                        "timeout_s": max(float(it["change"]["timeout_s"]), float(change["timeout_s"]))}
                    it["evidence"].append(ev)
                    self._save_item_unlocked(it)
                    return None
            item = {"id": new_id("XP"), "kind": kind, "change": change, "description": desc, "status": "candidate",
                    "requires_review": kind not in AUTO_ADOPTABLE, "created": now_iso(), "created_by": "auto:run",
                    "origin_case": run["case"]["id"], "evidence": [ev], "validations": [], "history": []}
            self._save_item_unlocked(item)
            self.log("candidate_created", id=item["id"], kind=kind, change=change, evidence=ev)
            return item

    def _require_locator_binding(self, item: dict, case_ids=None, *, require_exercised=False) -> None:
        if item["kind"] != "locator_preference":
            return
        ch = item["change"]
        if ch["target"].startswith("inline:"):
            from .workspace import App
            app = App(self.root, self.app_id)
            # Resolve authoritative current case files, never a definition or path
            # supplied by a candidate. Exact IDs also avoid candidate path traversal.
            cases_dir = (self.root / "cases").resolve()
            def current_case(cid):
                if not isinstance(cid, str) or not cid or Path(cid).name != cid or any(c in cid for c in "/\\:"):
                    return None
                path = (cases_dir / f"{cid}.json").resolve()
                if path.parent != cases_dir:
                    return None
                case = read_json(path, {})
                return case if case.get("id") == cid and case.get("app") == self.app_id else None
            origin = item.get("origin_case")
            if require_exercised and (not case_ids or not (set(case_ids) - {origin})
                    or not item.get("validations") or item["validations"][-1].get("status") != "validated"):
                raise PermissionError("内联定位经验缺少有效独立验证集合；请重新验证")
            required = {origin} | (set(case_ids or []) if require_exercised else set())
            for cid in {origin, *(case_ids or [])}:
                case = current_case(cid)
                definitions = [step["target"] for step, _, _ in iter_case_steps(case, app, strict=True)
                               if isinstance(step.get("target"), dict)
                               and app.target(step["target"])[0] == ch["target"]] if case else []
                # Parameterized/dynamic definitions do not equal the measured
                # fingerprint: fail closed rather than trusting stored expansion.
                if ((cid in required and not definitions)
                        or any(Overlay([item]).locator_pref(ch["target"], ch.get("layout_key"), t) is None
                               for t in definitions)):
                    raise PermissionError("内联定位经验的当前用例定义缺失或绑定已变化；请重新采集并验证")
            return
        target = read_json(self.targets_path, {}).get("targets", {}).get(ch["target"])
        if target is None or Overlay([item]).locator_pref(ch["target"], ch.get("layout_key"), target) is None:
            raise PermissionError("定位经验缺少当前策略绑定或定义已变化；保留历史，请从当前定位重新采集并验证")

    # ---- 验证 / 采纳 / 回滚 ----
    def validate(self, xid: str, case_ids: list, devices: list, run_case: Callable) -> dict:
        """run_case(case_id, device_spec, overlay) -> run dict。基线 = 当前已采纳 overlay；试验 = 基线 + 该候选。"""
        item = self.get(xid)
        self._require_locator_binding(item)
        rows, regress, improved, exercised = [], False, set(), set()
        incomplete = False
        plan = [(dev, cid, phase) for dev in devices for cid in case_ids for phase in ("baseline", "trial")]
        handoff = None

        def finish(interruption=None):
            gap = _coverage_gap(item, exercised)
            if regress:
                status, reason = "rejected", "试验组相对基线出现回退"
                if interruption:
                    reason += "；后续验证因执行异常或中断而暂停"
                if handoff:
                    reason += "；后续验证因需要人工接管而暂停"
            elif interruption:
                status, reason = "candidate", "验证因执行异常或中断而暂停；未完成比较不计为验证通过"
            elif handoff:
                status, reason = "candidate", "验证因需要人工接管而暂停；未完成比较不计为验证通过"
            elif incomplete:
                status, reason = "candidate", "执行或适用分支证据尚未完成可比的可靠复测；未完成比较不计为验证通过"
            elif gap:
                status, reason = "candidate", gap
            elif not improved:
                status, reason = "candidate", "与基线相比没有可测量的改进"
            elif _improvement_gap(item, improved):
                status, reason = "candidate", _improvement_gap(item, improved)
            else:
                status, reason = "validated", ("无回退，且在来源" + ("设备" if item["kind"] == "wait_timeout" else "用例")
                                               + "之外得到验证并出现改进")
            result = {"ts": now_iso(), "status": status, "reason": reason, "cases": case_ids, "devices": devices,
                      "exercised_cases": sorted({c for c, _ in exercised}),
                      "exercised": sorted(f"{c}@{d}" for c, d in exercised), "rows": rows,
                      "completed": handoff is None and interruption is None, "not_run": []}
            if handoff:
                stopped, run = handoff
                dev, cid, phase = plan[stopped]
                result["action_required"] = run["verdict"]["action_required"]
                result["handoff"] = {"case": cid, "device": dev, "phase": phase, "run_id": run["run_id"],
                                     "report": str(Path(run["dir"]) / "report.md"),
                                     "action_required": result["action_required"]}
                if phase == "trial":
                    result["handoff"]["baseline_run"] = base["run_id"]
                    result["handoff"]["baseline_report"] = str(Path(base["dir"]) / "report.md")
                result["not_run"] = [{"case": c, "device": d, "phase": p} for d, c, p in plan[stopped + 1:]]
            if interruption:
                result["interruption"] = interruption
                result["not_run"] = [{"case": c, "device": d, "phase": p} for d, c, p in plan[next_run:]]
            item["validations"].append(result)
            item["history"].append({"ts": now_iso(), "from": item["status"], "to": status, "why": reason})
            item["status"] = status
            self.save_item(item)
            self.log("validated", id=xid, status=status, reason=reason, rows=len(rows))
            return result

        if item["status"] == "validated":
            item["history"].append({"ts": now_iso(), "from": "validated", "to": "candidate",
                                    "why": "重新验证开始，暂停旧验证的采纳资格"})
            item["status"] = "candidate"
            self.save_item(item)  # Fail closed before any runner invocation.
        try:
            for index in range(0, len(plan), 2):
                dev, cid, _ = plan[index]
                phase, next_run = "baseline", index + 1
                base = run_case(cid, dev, self.overlay(baseline_only=True))
                if base["verdict"].get("action_required"):
                    handoff = (index, base)
                    break
                phase, next_run = "trial", index + 2
                trial = run_case(cid, dev, self.overlay(trial=xid))
                if trial["verdict"].get("action_required"):
                    handoff = (index + 1, trial)
                    break
                phase = "comparison"
                b, t = base["verdict"]["verdict"], trial["verdict"]["verdict"]
                b_ad, t_ad = _adaptations(base), _adaptations(trial)
                row = {"case": cid, "device": dev, "baseline": b, "trial": t,
                       "baseline_run": base["run_id"], "trial_run": trial["run_id"],
                       "baseline_adaptations": b_ad, "trial_adaptations": t_ad}
                b_error, t_error = has_execution_error(base["verdict"]), has_execution_error(trial["verdict"])
                for side, run in (("baseline", base), ("trial", trial)):
                    row.update({f"{side}_{k}": run["verdict"][k]
                                for k in ("execution", "product_verdict", "product_failed", "coverage") if k in run["verdict"]})
                comparable, coverage_reason = _comparable_coverage(base["verdict"], trial["verdict"])
                if not comparable:
                    incomplete, row["incomplete"] = True, True
                    row["coverage_reason"] = coverage_reason
                # 基线能判出的产品失败，试验组却变成阻塞/待确认：执行改动把缺陷藏到了工具问题后面，按回退处理
                # error 不参与产品结论排序；错误被隐藏为待确认也不算改进。
                rank = {"failed": 0, "blocked": 1, "pending": 2, "passed": 3}
                base_failure = b == "failed" or base["verdict"].get("product_failed")
                trial_failure = t == "failed" or trial["verdict"].get("product_failed")
                lost_failure = base_failure and not trial_failure and not (t == "passed" and not t_error)
                if ((not b_error and t_error) or lost_failure
                        or (not b_error and not t_error and t in rank and b in rank and rank[t] < rank[b])):
                    regress, row["regression"] = True, True
                reliable_trial = not t_error and t in ("passed", "failed") and comparable
                if reliable_trial and _exercised(item, trial, cid):
                    exercised.add((cid, dev))
                if t_error or (b_error and not reliable_trial) or t not in rank or b not in {*rank, "error"}:
                    incomplete, row["incomplete"] = True, True
                # 改进只认"试验组真的通过"或"结论不变但少用了自适应"；离开 failed 本身不算改进。
                # 按（用例，设备）分别记：改进必须出现在真正用到这条经验的运行上，不能由别处的改进顶替
                if reliable_trial and ((t == "passed" and (b != "passed" or b_error))
                        or (not b_error and t == b and t_ad < b_ad)) and (cid, dev) in exercised:
                    improved.add((cid, dev))
                rows.append(row)
        except (Exception, KeyboardInterrupt) as error:
            try:
                interruption = {"case": cid, "device": dev, "phase": phase,
                                "error_type": type(error).__name__}
                interruption.update(_diagnostic_reference(error, self.runs_dir))
                finish(interruption)
            except (Exception, KeyboardInterrupt):
                pass  # Evidence persistence must not replace the original failure.
            raise
        return finish()

    def adopt(self, xid: str, reviewer: Optional[str] = None) -> dict:
        self._assert_safe_staging_path(self._lock_dir / ".session.lock")
        self._assert_safe_staging_path(self.items_path)
        with session_lock(self._lock_dir), session_lock(self._committed_lock_dir):
            item = self.get(xid)
            self._require_locator_binding(item, (item.get("validations") or [{}])[-1].get("exercised_cases"),
                                          require_exercised=True)
            if item["kind"] in FORBIDDEN:
                raise PermissionError(f"{item['kind']} 不能通过经验通道变更，请走用例评审")
            if item["status"] != "validated":
                raise PermissionError(f"经验 {xid} 状态为 {item['status']}，只有 validated 才能采纳")
            if item["requires_review"] and not reviewer:
                raise PermissionError(f"{item['kind']} 需要人工评审：请提供 --reviewer")
            act = self.active()
            write_json(self.dir / "snapshots" / f"active_v{act['version']}.json", act)
            next_items = [existing for existing in act["items"] if existing != xid] + [xid]
            act = {"version": act["version"] + 1, "items": next_items, "updated": now_iso()}
            write_json(self.active_path, act)
            item["history"].append({"ts": now_iso(), "from": item["status"], "to": "adopted",
                                    "why": f"reviewer={reviewer or 'auto'}", "overlay_version": act["version"]})
            item["status"] = "adopted"
            self._save_committed_item_unlocked(item)
            self._remove_staging_items_unlocked({xid})
            self.log("adopted", committed=True, id=xid, overlay_version=act["version"], reviewer=reviewer or "auto")
            return act

    def rollback(self, to_version: int, reason: str) -> dict:
        self._assert_safe_staging_path(self._lock_dir / ".session.lock")
        self._assert_safe_staging_path(self.items_path)
        with session_lock(self._lock_dir), session_lock(self._committed_lock_dir):
            snap = self.dir / "snapshots" / f"active_v{to_version}.json"
            if not snap.exists():
                raise ValueError(f"没有 overlay v{to_version} 的快照")
            cur = self.active()
            old = read_json(snap)
            write_json(self.dir / "snapshots" / f"active_v{cur['version']}.json", cur)
            new = {"version": cur["version"] + 1, "items": old["items"], "updated": now_iso(),
                   "rolled_back_to": to_version}
            write_json(self.active_path, new)
            removed = set(cur["items"]) - set(old["items"])
            for xid in sorted(removed):
                it = self.get(xid)
                it["history"].append({"ts": now_iso(), "from": it["status"], "to": "rolled_back", "why": reason})
                it["status"] = "rolled_back"
                self._save_committed_item_unlocked(it)
            self._remove_staging_items_unlocked(removed)
            self.log("rolled_back", committed=True, to_version=to_version, new_version=new["version"], reason=reason)
            return new


def _adaptations(run: dict) -> int:
    return sum(1 for s in run.get("steps", []) for a in s.get("attempts", []) if (a.get("locate") or {}).get("adapted"))


def _comparable_coverage(baseline: dict, trial: dict) -> tuple:
    """An optimization cannot improve by selecting a different or unverified branch.

    Coverage-free historical unconditional examples keep their existing contract;
    once either run records branch evidence both sides must record comparable,
    verified applicable assertions. N/A is preserved but never counts as exercise.
    """
    if "coverage" not in baseline and "coverage" not in trial:
        return True, None
    if not isinstance(baseline.get("coverage"), dict) or not isinstance(trial.get("coverage"), dict):
        return False, "基线与试验组缺少同契约的断言分支证据"

    def branch_sets(verdict):
        rows = verdict["coverage"].get("assertions") or []
        identities = {a.get("id") for a in rows}
        applicable = {a.get("id") for a in rows if a.get("applicable") is True}
        verified = {a.get("id") for a in rows if a.get("verified") is True and a.get("applicable") is True
                    and a.get("result") in ("pass", "fail")}
        unresolved = {a.get("id") for a in rows if not (a.get("applicable") is False and a.get("result") == "not_applicable")
                      and a.get("id") not in verified}
        return identities, applicable, verified, unresolved

    b_ids, b_app, b_verified, b_unresolved = branch_sets(baseline)
    t_ids, t_app, t_verified, t_unresolved = branch_sets(trial)
    if not t_verified:
        return False, "试验组没有适用且已验证的确定断言；不涉及不计改进"
    if (b_ids, b_app, b_verified) != (t_ids, t_app, t_verified):
        return False, "基线与试验组的适用/已验证断言集合不同；分支消失不能计改进"
    if b_unresolved or t_unresolved:
        return False, "存在未知、执行异常或未执行的断言；未完成分支不能计改进"
    return True, None


def _exercised(item: dict, run: dict, case_id: str) -> bool:
    """试验运行是否真正用到了这条经验：定位偏好看目标与窗口形态；等待时长看对应步骤是否走到了后置条件判定。"""
    ch = item["change"]
    if item["kind"] == "locator_preference":
        return any(loc.get("target") == ch["target"]
                   and (ch.get("layout_key") is None or loc.get("layout_key") == ch["layout_key"])
                   and loc.get("locator_fingerprint") == ch.get("locator_fingerprint")
                   and bool(ch.get("locator_fingerprint"))
                   and type(loc.get("overlay_pref")) is int
                   and loc["overlay_pref"] == ch["prefer_strategy_index"]
                   for s in run.get("steps", []) for a in s.get("attempts", [])
                   if (loc := a.get("locate") or {}))
    if item["kind"] == "wait_timeout":
        cid, _, sid = ch["key"].rpartition(":")
        return cid == case_id and any(s.get("step_id") == sid and any(a.get("post") for a in s.get("attempts", []))
                                      for s in run.get("steps", []))
    return False


def _independent(item: dict, keys: set) -> bool:
    """keys 是（用例，设备）集合。定位偏好要有来源用例之外的用例；等待时长绑定在单个用例步骤上，
    只能换设备/世界复现，所以要有来源设备之外的设备（来源设备未记录时要求至少两台）。"""
    if item["kind"] == "locator_preference":
        return bool({c for c, _ in keys} - {item["origin_case"]})
    if item["kind"] == "wait_timeout":
        devs = {d for _, d in keys}
        origin = {ev["device"] for ev in item.get("evidence", []) if ev.get("device")}
        return bool(devs - origin if origin else len(devs) >= 2)
    return True


def _coverage_gap(item: dict, exercised: set) -> Optional[str]:
    """独立覆盖：独立的用例/设备上要真的走到这条经验。"""
    if not _independent(item, exercised):
        return ("除来源用例外没有其他用例覆盖该目标，覆盖不足，暂不晋级" if item["kind"] == "locator_preference"
                else "该等待只在来源设备上走到过，没有独立设备复现，覆盖不足，暂不晋级")
    return None


def _improvement_gap(item: dict, improved: set) -> Optional[str]:
    """独立改进：走到过不等于有改进。改进也要出现在来源用例/设备之外，不能只靠来源上的改进晋级。"""
    if not _independent(item, improved):
        return ("改进只出现在来源用例上，其他用例走到该目标但没有改进，暂不晋级" if item["kind"] == "locator_preference"
                else "改进只出现在来源设备上，其他设备走到该等待但没有改进，暂不晋级")
    return None


def _pref_key(target: str, layout_key: Optional[str]) -> str:
    return f"{target}@{layout_key}" if layout_key else target


def _diagnostic_reference(error, runs: Path) -> dict:
    """Only link a persisted run diagnostic in this workspace; never copy error payloads."""
    try:
        record = getattr(error, "run_diagnostic", None)
        if not isinstance(record, dict) or record.get("persisted") is not True:
            return {}
        run_id = record.get("run_id")
        if not isinstance(run_id, str) or not run_id.startswith("run-") or Path(run_id).name != run_id:
            return {}
        directory = (runs / run_id).resolve()
        if directory.parent != runs.resolve() or Path(record["dir"]).resolve() != directory:
            return {}
        path = directory / "run_diagnostic.json"
        if path.resolve().parent != directory:
            return {}
        saved = read_json(path)
        expected_state = "interrupted" if isinstance(error, KeyboardInterrupt) else "tool_error"
        if (not isinstance(saved, dict) or saved.get("schema_version") != 1
                or saved.get("run_id") != run_id or saved.get("dir") != record["dir"]
                or saved.get("persisted") is not True or saved.get("state") != expected_state
                or saved.get("error_type") != type(error).__name__):
            return {}
        return {"run_diagnostic": {"run_id": run_id, "path": str(path)}}
    except (Exception, KeyboardInterrupt):
        return {}
