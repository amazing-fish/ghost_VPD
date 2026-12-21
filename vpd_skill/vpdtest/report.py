"""把 run.json / exploration.json 渲染为人可读的 Markdown 报告。报告只读取记录，不重新判定。"""
from __future__ import annotations

import json

from .verdict import LABEL as VERDICT_LABEL

OUTCOME = {"passed": "通过", "passed_after_adaptation": "通过（定位适配）", "passed_after_recovery": "通过（经恢复）",
           "fail_candidate": "失败候选", "error": "执行错误", "blocked": "阻塞", "not_run": "未执行",
           "skipped": "未执行（操作条件不满足）", "pending": "待确认"}
RESULT = {**VERDICT_LABEL, "pass": "通过", "fail": "失败", "undeterminable": "不可判定",
          "not_run": "未执行", "not_verified": "未验证"}
CONDITION = {"true": "满足", "false": "明确不满足", "unknown": "未知", "error": "取证异常"}


def _esc(v) -> str:
    return str(v if v is not None else "").replace("|", "\\|").replace("\n", " ")


def _json(value) -> str:
    return _esc(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _step_records(steps: list, parent: str | None = None):
    """按记录树顺序返回步骤及直接父级，不从命名推断归属。"""
    for step in steps:
        yield step, parent
        yield from _step_records(step.get("sub_steps", []), step["step_id"])


def _steps(steps: list):
    for step, _ in _step_records(steps):
        yield step


def _run_step_records(run: dict):
    for phase, key in (("执行", "steps"), ("清理", "cleanup")):
        for step, parent in _step_records(run.get(key, [])):
            yield step, phase, parent


def _cleanup_steps(steps: list, required: bool = True):
    for step in steps:
        item_required = required and step.get("required", True)
        yield {**step, "required": item_required}
        yield from _cleanup_steps(step.get("sub_steps", []), required=item_required)


def _condition_rows(owner: str, use: str, record: dict) -> list:
    """渲染原始选支记录，不按终态重新评价前置。聚合 guard 保留每个来源。"""
    records = record.get("records") if "records" in record else [record]
    out = []
    for item in records or [record]:
        source = f"{_esc(item.get('source'))} / {_esc(item.get('obs'))} / {_esc(item.get('ts'))}"
        detail = {k: value for k, value in item.items()
                  if k not in ("source", "obs", "ts", "scope", "status", "condition", "reason")}
        out.append(f"| {_esc(owner)} | {use} | {CONDITION.get(item.get('status'), _esc(item.get('status')))} "
                   f"| {_esc(item.get('condition'))} | {source} | {_json(item.get('scope') or {})} "
                   f"| {_esc(item.get('reason'))}；{_json(detail)} |")
    return out


def _layout_line(lay: dict) -> str:
    p, d = lay.get("profile") or {}, lay.get("display") or {}
    if not p.get("width_vp"):
        return "未知（未取得像素密度）"
    form = {"bar": "直板", "foldable": "折叠屏"}.get(d.get("device_form"), d.get("device_form") or "?")
    seen = "、".join(f"`{k}`" for k in (lay.get("seen") or {})) or "无"
    return (f"{form}，{p['window_px'][0]}×{p['window_px'][1]} px ÷ 密度 {p['density']} = {p['width_vp']} vp 宽"
            f"（{p['width_class']}，{'宽屏' if p.get('wide') else '窄屏'}，折叠状态 {_esc(d.get('fold_status'))}）；"
            f"运行中出现的形态：{seen}")


def render_run(run: dict) -> str:
    v, c = run["verdict"], run["case"]
    lvl = "离线回放（替身设备，不代表真实产品行为）" if run["validation_level"] == "offline_replay" else "真机"
    out = [f"# 测试报告：{c['id']} {c.get('title') or ''}", ""]
    for al in v.get("alerts") or []:
        out.append(f"> **需要人工接管：{_esc(al['action_required'])}**（{_esc(al['kind'])}，触发：{_esc(al.get('trigger'))}）\n")
    for error in (v.get("execution") or {}).get("errors") or []:
        if error.get("stage") == "experience":
            out.append("> **经验候选生成未完成**（" + _esc(error.get("error_class"))
                       + "）。候选可能部分写入；以下保留核心产品结果，本次执行为工具错误。\n")
            break
    out += [f"**结论：{v['label']}**" + (f"　问题归属：{v['attribution_label']}" if v.get("attribution_label") else "")
            + ("　（另有产品失败，见下文）" if v["verdict"] != "failed" and v.get("product_failed") else ""), ""]
    if v.get("execution"):
        out.append(f"产品结论：{RESULT.get(v.get('product_verdict'), v.get('product_verdict'))}；"
                   f"执行状态：{v['execution']['status']}。两者独立保留。\n")
    if run.get("goal"):
        out.append(f"> 测试目标（原文）：{_esc(run['goal'])}\n")
    if v.get("product_status_stale"):
        out.append(f"> {v['product_status_stale']['note']}\n")
    ki = v.get("known_issue")
    if ki:
        out.append(f"> 已知缺陷用例（{_esc(ki.get('ref'))}）：{ki['note']}；预期失败特征 `{ki.get('expected_signature')}`，"
                   f"本次 `{v.get('failure_signature')}`\n")
    if run.get("informal"):
        out.append(f"> 本次为非正式运行（用例状态 `{c.get('status')}` 或资产审核未有效），本结论仅供参考。\n")
    review = run.get("asset_review")
    if review:
        record = review.get("record") or {}
        who = (f"审核人 {_esc(record.get('reviewer'))}，时间 {_esc(record.get('ts'))}，依据 {_esc(record.get('basis'))}"
               if record.get("reviewer") else "尚无审核记录")
        out.append(f"> 资产审核：`{review['state']}`；使用入口 `{review['use']}`；{who}。"
                   "审核不代替产品判据确认或本次动作授权。\n")
        if review.get("lineage_issues"):
            reasons = "；".join(_esc(issue.get("problem")) for issue in review["lineage_issues"])
            out.append(f"> 当前来源核对：{reasons}。即使审核指纹仍匹配，既有批准也不能作为当前有效审核。\n")
        if review.get("state") == "revoked":
            revoked = review.get("revocation")
            revoked = revoked if isinstance(revoked, dict) else {}
            out.append(f"> 审核已撤销：{_esc(revoked.get('reviewer')) or '撤销人未完整记录'}；"
                       f"时间 {_esc(revoked.get('ts'))}；依据 {_esc(revoked.get('basis'))}。"
                       "上列审核人为原批准记录，不代表当前仍可复用。\n")
    if v.get("recovered") or v.get("adapted"):
        out.append("> 本次执行包含" + "、".join(x for x, f in (("执行恢复", v.get("recovered")), ("定位适配", v.get("adapted"))) if f)
                   + "，首次异常与处理过程见下文，未改变任何断言。\n")
    out += ["| 项 | 值 |", "|---|---|",
            f"| 运行 | `{run['run_id']}` |", f"| 验证级别 | {lvl} |",
            f"| 设备 | {_esc(run['device'].get('model'))} / {_esc(run['device'].get('os'))} (`{run['device_spec']}`) |",
            f"| APP | `{run['app']['bundle']}` {_esc(run['app'].get('version'))} |",
            f"| 窗口形态 | {_layout_line(run.get('layout') or {})} |",
            f"| 用例版本 | v{c.get('version')} hash `{c['hash']}` |",
            f"| policy / 经验 overlay | {run['policy']['version']} / v{run['overlay']['version']}"
            + (f"（试验 {run['overlay']['trial']}）" if run["overlay"].get("trial") else "") + " |",
            f"| 动作数 | {run['actions']} |"]
    if isinstance(run.get("keep_awake"), dict):
        ka = run["keep_awake"]
        eff = ka.get("effective_ms")
        ka_val = (f"{ka.get('status')}（{eff // 60000} min / {eff} ms）"
                  if ka.get("status") in ("applied", "already_sufficient") and isinstance(eff, int)
                  else f"{ka.get('status')}（{_esc(ka.get('reason') or ka.get('error') or '—')}）")
        out.append(f"| 息屏保活 | {ka_val} |")
    if isinstance((run.get("metrics") or {}).get("total_ms"), (int, float)):
        out.append(f"| 总耗时 | {run['metrics']['total_ms'] / 1000:.2f}s（{run['metrics']['total_ms']} ms） |")
    out.append("")

    if run.get("verdict_evidence"):
        out += ["## 结论依据截图", "",
                "本地截图仅限工作机留存核查，严禁上传至 GitHub。", "",
                "| 证据角色 | 结果 | 观测 | 页面 | 截图状态 | 截图与说明 |",
                "|---|---|---|---|---|---|"]
        for ev in run["verdict_evidence"]:
            st = ev.get("screenshot_status") or "unavailable"
            rel = ev.get("screenshot")
            if st == "ok" and rel:
                shot_cell = f"[{_esc(rel)}]({rel})" + (f" (`{_esc(ev.get('sha256'))}`)" if ev.get("sha256") else "")
            else:
                cover = ev.get("screen_cover") or {}
                cov_note = f"；整屏诊断 `{_esc(cover.get('matched') or cover.get('screen_tree'))}`" if cover else ""
                shot_cell = f"无图（{_esc(ev.get('screenshot_reason') or st)}{cov_note}）"
            reason = f"；{_esc(ev.get('reason'))}" if ev.get("reason") else ""
            out.append(f"| `{_esc(ev.get('role'))}` | {RESULT.get(ev.get('result'), _esc(ev.get('result')))} "
                       f"| `{_esc(ev.get('obs_id') or '—')}` | `{_esc(ev.get('state') or '—')}` "
                       f"| `{_esc(st)}` | {shot_cell}{reason} |")
        out.append("")

    out += ["## 判定依据与发现", ""]
    findings = [f for f in v["findings"] if f["result"] != "not_verified"]
    if not findings:
        # 无 findings 不是全通过证据；全部不适用、未知与历史记录都保留原结论。
        out.append(f"- 无附加发现；结论 `{_esc(v['verdict'])}`，逐项断言与覆盖见下文。")
    for f in findings:
        out.append(f"- [{RESULT.get(f['result'], f['result'])}] {_esc(f.get('step') or f.get('id') or f.get('kind'))}："
                   f"{_esc(f.get('reason'))}" + (f"（归属：{f['attribution']}）" if f.get("attribution") else ""))
        if f["result"] == "error":
            out.append(f"  - 阶段 `{_esc(f.get('stage'))}`；原始错误 `{_esc(f.get('error_class'))}`：{_esc(f.get('error'))}；"
                       f"证据：{_esc(f.get('evidence'))}")
    if v.get("not_verified"):
        out += ["", "## 尚未验证的检查（证据不足或步骤未执行，不能推断检查成立或不成立）", ""]
        out += [f"- `{x['id']}`（步骤 `{_esc(x.get('at'))}`）：{_esc(x.get('reason'))}" for x in v["not_verified"]]
    bad_clean = [c for c in _cleanup_steps(run.get("cleanup", [])) if not str(c["outcome"]).startswith("passed")]
    cleanup_errors = [f for f in (v.get("execution") or {}).get("errors", []) if f.get("kind") == "cleanup"]
    if run.get("cleanup"):
        cleanup_summary = "全部完成"
        if bad_clean or cleanup_errors:
            cleanup_summary = "**未完成**：" + "、".join(
                f"`{c['step_id']}` {OUTCOME.get(c['outcome'], c['outcome'])}{'' if c.get('required', True) else '（非必需）'}"
                f"：{_esc(c.get('reason'))}" for c in bad_clean)
            if cleanup_errors:
                cleanup_summary += "；子步骤执行错误：" + "、".join(f"`{f['step']}`" for f in cleanup_errors)
            cleanup_summary += "。测试数据可能未恢复，请人工核对"
        out += ["", "## 清理", "", "- " + cleanup_summary]
    if not run["preflight"]["ok"]:
        for ch in run["preflight"]["checks"]:
            if not ch["ok"]:
                out.append(f"  - 前置检查 `{ch['check']}` 未通过：{_esc(ch.get('error_class'))} {_esc(ch.get('value'))}")
    if not run["env"]["ok"]:
        for u in run["env"]["unmet"]:
            hint = {"layout": "换用满足该形态的设备或窗口状态", "secret": "设置对应环境变量后重跑，不要写进用例",
                    "authorize": "确认后由人在命令行显式授权"}.get(u["key"].split(".")[0], "可用 --env 声明")
            out.append(f"  - 环境要求 `{u['key']}` 需为 `{u['required']}`，实际 `{u['actual']}`（{hint}）")

    captures = [(step, attempt["transient"]) for step in _steps(run.get("steps", []) + run.get("cleanup", []))
                for attempt in step.get("attempts", []) if attempt.get("transient")]
    if captures:
        out += ["", "## 短暂提示帧证据", "", "触发动作与图片分别留证；未捕获不代表无提示。图片需查语义，手机完成提示不证明后台日志接收。", ""]
        for step, capture in captures:
            out.append(f"- `{_esc(step['step_id'])}`：{_esc(capture['status'])}；清单 [{_esc(capture['capture_id'])}]({capture.get('manifest', '')})；"
                       f"帧数 {len(capture.get('frames', []))}，最大观测间隙 {capture.get('largest_observed_gap_s')}s，丢帧 {capture.get('dropped_frames', 0)}。")
            for frame in capture.get("frames", []):
                out.append(f"  - [{_esc(frame['phase'])} t={frame['t']}s]({frame['path']}) SHA256 `{frame['sha256']}`")
    if run.get("measurements"):
        out += ["", "## 读数", "", "| 步骤 | 名称 | 值 | 原文 |", "|---|---|---|---|"]
        out += [f"| {m['step']} | {_esc(m.get('name'))} | {_esc(m.get('value'))} {_esc(m.get('unit') or '')} | {_esc(m.get('raw'))} |"
                for m in run["measurements"]]
    if run.get("authorized"):
        sup = (run.get("supervision") or {})
        sources = run.get("authorization_sources") or {}
        task = [effect for effect in run["authorized"] if sources.get(effect) == "task_policy"]
        explicit = [effect for effect in run["authorized"] if effect not in task]
        if task:
            out += ["", f"> 任务范围允许的副作用：{'、'.join(task)}（无需逐次授权）。"]
        if explicit:
            out += ["", f"> 本次运行由人授权的副作用：{'、'.join(explicit)}"
                + (f"；在场监护人：{_esc(sup.get('supervisor'))}" if sup.get("supervised_granted") else "")
                + "。不可逆账号变更/升级/支付/清数据任何授权下都禁止。"]
    for s in run.get("safety_stops", []):
        head = "已确认停止" if s.get("confirmed_stopped") else "**未能确认已停止，需现场人工接管**"
        out += ["", f"## 安全停止（{_esc(s['trigger'])}）：{head}", "",
                f"- 运动自 `{_esc(s.get('armed_since'))}` 起 {_esc(s.get('elapsed_s'))}s；首次失败见下文，安全停止不改变它"]
        out += [f"- `{x['id']}` {x.get('action', '')} → {x.get('outcome') or x.get('skipped')}" for x in s["steps"]]
    for st, phase, parent in _run_step_records(run):
        m = st.get("monitor")
        if m:
            out += ["", f"## 监视时间线：{_esc(st['step_id'])}（{phase}；父步骤 `{_esc(parent) if parent is not None else '—'}`；"
                    f"{m['samples']} 次采样，{m['duration_s']}s，结束于 `{m['stopped_by']}`）", "",
                    f"- 状态序列：{' → '.join(m['states'])}",
                    "- 规则命中：" + ("、".join(f"{k}×{h['count']}（首次 t={h['first_t']}s「{_esc(h['text'])}」）"
                                        for k, h in m["hits"].items()) or "无"), "",
                    "| t(s) | 状态 | 新出现的文字 | 命中 | 观测 |", "|---|---|---|---|---|"]
            out += [f"| {e['t']} | {e['state']} | {_esc('；'.join(e.get('new_texts', [])[:6]))} | {_esc(','.join(e.get('hits', [])))} "
                    f"| {e['obs']} |" for e in m["timeline"] if e.get("new_texts") or e.get("hits") or e is m["timeline"][0]]

    fa = v.get("first_anomaly")
    out += ["", "## 首次异常", ""]
    if fa:
        out.append(f"- 步骤 `{fa['step']}` 第 {fa['attempt']} 次尝试：`{fa['status']}`，"
                   f"执行前 `{fa.get('obs_before')}`，执行后 `{fa.get('obs_after')}`")
        d = fa.get("detail", {})
        if d.get("post"):
            out.append(f"  - 预期 `{d['post'].get('expected')}`，观测 `{d['post'].get('observed')}`，"
                       f"中断 {[i['id'] for i in d['post'].get('interrupts') or []]}")
        if d.get("locate"):
            for a in d["locate"].get("attempts", []):
                out.append(f"  - 定位策略 #{a.get('index')} {a['kind']} `{_esc(a.get('value'))}` → {a.get('status')}"
                           + (f"（{a.get('matches')} 个匹配）" if a.get("matches") is not None else ""))
            for dlg in d["locate"].get("blocking_dialogs") or []:
                out.append(f"  - 未登记弹窗遮挡：{_esc(' / '.join(dlg))}")
        if d.get("dispatch") and not d["dispatch"].get("executor_ok"):
            out.append(f"  - 执行器错误 `{d['dispatch'].get('error_class')}`：{_esc(d['dispatch'].get('error'))}")
    else:
        out.append("- 无")

    if run.get("capability_preconditions"):
        out += ["", "## 前置原子能力", "", "| 步骤 | 能力 | 结果 | 能力状态 | 动作数 | 说明 |", "|---|---|---|---|---|---|"]
        for cap in run["capability_preconditions"]:
            out.append(f"| {_esc(cap['step_id'])} | {_esc(cap.get('capability'))} | "
                       f"{OUTCOME.get(cap['outcome'], _esc(cap['outcome']))} | {_esc(cap.get('capability_status'))} | "
                       f"{cap.get('actions', 0)} | {_esc(cap.get('reason') or '')} |")

    out += ["", "## 步骤", "",
            "按原始记录展开执行与清理步骤；父步骤的尝试为子步骤汇总，不能与子步骤相加。结果与观测原样保留，不重新判定。", "",
            "| 步骤 | 阶段 / 父步骤 | 动作 | 结果 | 尝试 | 恢复 | 定位 | 最终观测 |", "|---|---|---|---|---|---|---|---|"]
    for s, phase, parent in _run_step_records(run):
        locs = [a["locate"] for a in s.get("attempts", []) if a.get("locate")]
        loc = locs[-1] if locs else {}
        how = f"{loc.get('strategy_kind')}#{loc.get('strategy_index')}" if loc.get("status") == "found" else (loc.get("status") or "")
        recs = "; ".join(f"{r['action']}:{'已执行' if r['performed'] else '未执行'}" for r in s.get("recoveries", []))
        attempts = len(s.get("attempts", []))
        count = f"汇总 {attempts}" if s.get("sub_steps") else str(attempts)
        out.append(f"| {_esc(s['step_id'])} | {phase} / {_esc(parent) if parent is not None else '—'} | {_esc(s['action'])} "
                   f"| {OUTCOME.get(s['outcome'], _esc(s['outcome']))} | {count} "
                   f"| {_esc(recs)} | {_esc(how)} | {_esc(s.get('final_obs'))} |")

    out += ["", "## 断言", "", "| 断言 | 结果 | 验证覆盖 | 判据 | 证据 | 说明 |", "|---|---|---|---|---|---|"]
    for a in run["assertions"]:
        orc = a.get("oracle", {})
        refs = ", ".join(f"{i['id']}({i['status']})" for i in orc.get("items", [])) or ", ".join(a.get("oracle_refs", []))
        ev = a.get("evidence", {})
        verified = "已验证" if a.get("verified") is True else ("未验证覆盖" if "verified" in a else "历史记录未提供")
        out.append(f"| {a['id']}{'（建议）' if a['advisory'] else ''} {_esc(a['desc'])} | {RESULT.get(a['result'], a['result'])} | {verified} | {_esc(refs)} "
                   f"| {_esc(ev.get('obs'))} {_esc(ev.get('screenshot') or '')} | {_esc(a.get('reason') or '')} |")
    coverage = v.get("coverage")
    if coverage is not None:
        out += ["", "## 断言覆盖", "",
                (f"- 已验证：{_esc(', '.join(coverage.get('verified') or [])) or '无'}；"
                f"不涉及：{_esc(', '.join(coverage.get('not_applicable') or [])) or '无'}；"
                f"未验证覆盖：{_esc(', '.join(coverage.get('unverified') or [])) or '无'}。"),
                "- 不涉及、未知、执行异常与未执行均不能作为该分支已验证的证据。"]
    selection_rows = []
    for s in _steps(run["steps"] + run.get("cleanup", [])):
        if s.get("condition") is not None:
            selection_rows += _condition_rows(s["step_id"], "操作条件", s["condition"])
    for a in run["assertions"]:
        if a.get("guard") is not None:
            selection_rows += _condition_rows(a["id"], "断言前置", a["guard"])
    if selection_rows:
        out += ["", "## 选支证据", "",
                "操作条件决定下一步动作；断言前置决定产品断言是否适用。结果仍按预先定义的断言评价。", "",
                "| 对象 | 用途 | 条件状态 | 条件 | 来源 / 观测 / 时间 | 作用范围 | 原因与检查证据 |",
                "|---|---|---|---|---|---|---|"] + selection_rows
    if run.get("ui_alerts"):
        out += ["", "## 页面内的失败/异常提示（产品问题候选，需人工确认并反馈）", "",
                "| 时间 | 观测 | 文字 |", "|---|---|---|"]
        out += [f"| {_esc(u['ts'])} | {u['obs']} | {_esc('；'.join(u['texts']))} |" for u in run["ui_alerts"]]
    snap ={i["id"]: i for i in run.get("knowledge_snapshot") or []}
    if run.get("knowledge_used") or snap:
        f = run.get("facts") or {}
        out += ["", "## 用到的知识与适用性", "",
                f"本次事实：APP `{_esc(f.get('app'))}` 版本 `{_esc(f.get('app_version'))}`，形态 `{_esc(f.get('device_form'))}`"
                + "".join(f"，{k}=`{_esc(x)}`" for k, x in f.items() if k not in ("app", "app_version", "device_form")), "",
                "| 知识 | 用途 | 用例声明的适用判断 | 执行器按事实判定 |", "|---|---|---|---|"]
        seen = set()
        for k in run.get("knowledge_used") or []:
            kid = k.get("id")
            seen.add(kid)
            s = snap.get(kid) or {}
            out.append(f"| {_esc(kid)} | {_esc(k.get('use'))} | {_esc(k.get('applicability'))}：{_esc(k.get('rationale'))} "
                       f"| {_esc(s.get('status') or '（未作判据）')} {_esc((s.get('applicability') or {}).get('status') or '')} |")
        for kid, s in snap.items():
            if kid not in seen:
                out.append(f"| {kid} | 判据 | （未声明） | {_esc(s.get('status'))} {_esc((s.get('applicability') or {}).get('status') or '')} |")
    if v.get("suggestions"):
        out += ["", "## UI/UX 建议（不构成缺陷结论）", ""] + [f"- {s['id']} {s['desc']}：{s['reason']}" for s in v["suggestions"]]
    if run.get("experience_candidates"):
        out += ["", "## 本次产生的经验候选", ""] + [f"- `{x}`（候选，需 `experience validate` 通过后才会生效）"
                                                   for x in run["experience_candidates"]]
    if isinstance(run.get("metrics"), dict) and run["metrics"]:
        m = run["metrics"]
        pms = " · ".join(f"{k}={val}ms" for k, val in (m.get("phase_ms") or {}).items()) or "—"
        shots = m.get("screenshots") or {}
        trees = m.get("trees") or {}
        out += [
            "", "## 轻量维测摘要", "",
            f"- 观测 {m.get('obs_count', 0)} 次；结论截图就绪 {m.get('verdict_screenshots_ok', 0)}/{m.get('verdict_evidence_count', 0)}；"
            f"截图统计 ok={shots.get('ok', 0)} / withheld={shots.get('withheld', 0)} / error={shots.get('error', 0)} / skipped={shots.get('skipped', 0)}",
            f"- 树统计 ok={trees.get('ok', 0)} / empty={trees.get('empty', 0)} / stale={trees.get('stale', 0)} / error={trees.get('error', 0)}；"
            f"下发={m.get('dispatches', 0)} / 重试={m.get('retries', 0)} / 恢复={m.get('recoveries', 0)} / 阶段耗时：{pms}",
        ]
    out += ["", "原始证据：`events.jsonl`（追加写）、`obs/*/`（独占创建）与同目录 `report.html`（离线单文件报告，严禁上传 GitHub）。", ""]
    return "\n".join(out)


def _render_evidence_md_table(entries: list) -> list[str]:
    if not entries:
        return []
    out = [
        "", "## 结论依据截图", "",
        "本地截图仅限工作机留存核查，严禁上传至 GitHub。", "",
        "| 证据角色 | 结果 | 观测 | 页面 | 截图状态 | 截图与说明 |",
        "|---|---|---|---|---|---|",
    ]
    for ev in entries:
        st = ev.get("screenshot_status") or "unavailable"
        rel = ev.get("screenshot")
        if st == "ok" and rel:
            shot_cell = f"[{_esc(rel)}]({rel})" + (f" (`{_esc(ev.get('sha256'))}`)" if ev.get("sha256") else "")
        else:
            cover = ev.get("screen_cover") or {}
            cov_note = f"；整屏诊断 `{_esc(cover.get('matched') or cover.get('screen_tree'))}`" if cover else ""
            shot_cell = f"无图（{_esc(ev.get('screenshot_reason') or st)}{cov_note}）"
        reason = f"；{_esc(ev.get('reason'))}" if ev.get("reason") else ""
        out.append(f"| `{_esc(ev.get('role'))}` | {RESULT.get(ev.get('result'), _esc(ev.get('result')))} "
                   f"| `{_esc(ev.get('obs_id') or '—')}` | `{_esc(ev.get('state') or '—')}` "
                   f"| `{_esc(st)}` | {shot_cell}{reason} |")
    return out


def render_exploration(exp: dict) -> str:
    cov = exp["coverage"]
    v = exp.get("verdict") if isinstance(exp.get("verdict"), dict) else {}
    out = [f"# 探索报告：{exp['run_id']}", ""]
    if v:
        out.append(f"**结论：{_esc(v.get('label') or v.get('verdict'))}**（`{_esc(v.get('verdict'))}`）")
        out.append("")
    out += [
        f"- 目标：{exp.get('goal') or '（未填写）'}",
        f"- 起点：`{exp['start']}`，退出原因：`{exp['exit']['reason']}`，动作数 {exp['actions']}/{exp['budget']}",
        f"- 验证级别：{'离线回放' if exp['validation_level'] == 'offline_replay' else '真机'}",
    ]
    if isinstance(exp.get("keep_awake"), dict):
        ka = exp["keep_awake"]
        eff = ka.get("effective_ms")
        ka_val = (f"{ka.get('status')}（{eff // 60000} min）"
                  if ka.get("status") in ("applied", "already_sufficient") and isinstance(eff, int)
                  else str(ka.get("status")))
        out.append(f"- 息屏保活：{ka_val}")
    if exp.get("action_required"):
        out.append(f"- 人工接管（{_esc(exp['exit']['source_step'])}）：{_esc(exp['action_required'])}")
    out += _render_evidence_md_table(exp.get("verdict_evidence") or [])
    out += ["", "## 覆盖（仅基于本次实际观察与已声明状态模型）", "",
            f"- 已声明状态 {len(cov['declared'])} 个，本次到达 {len(cov['visited_declared'])} 个：{cov['visited_declared']}",
            f"- 未到达的已声明状态：{cov['unvisited_declared']}",
            f"- 观察到的未声明页面签名：{cov['unknown_states']}", f"- {cov['disclaimer']}", "",
            "## 迁移", "", "| ID | 从 | 动作 | 到 | 证据 |", "|---|---|---|---|---|"]
    for t in exp["transitions"]:
        after_obs = t.get("obs_after")
        after_link = f"[{after_obs}](obs/{after_obs}/screen.png)" if after_obs else "—"
        out.append(f"| {t['id']} | {t['from']} | 点击「{_esc(t['label'])}」 | {t['to']}{'' if t['to_declared'] else '（未声明）'} "
                   f"| {t['obs_before']} → {after_link} |")
    sup = [s for s in exp["skipped"] if s.get("supervised")]
    if sup:
        out += ["", "## 控车/运动入口（自动探索不点，交给有人监护的 act 单步或回归用例）", ""]
        out += [f"- `{s['state']}`「{_esc(s['label'])}」（{s['deny_class']}）" for s in sup]
    out += ["", "## 被策略跳过的动作", ""] + [f"- `{s['state']}`「{_esc(s['label'])}」：{_esc(s['reason'])}"
                                            for s in exp["skipped"] if not s.get("supervised")]
    out += ["", "## 异常 / 未知", ""] + ([f"- {_esc(a)}" for a in exp["anomalies"]] or ["- 无"])
    if isinstance(exp.get("metrics"), dict):
        m = exp["metrics"]
        shots = m.get("screenshots") or {}
        out += ["", "## 轻量维测摘要", "",
                f"- 总耗时 {m.get('total_ms', 0) / 1000:.2f}s；观测 {m.get('obs_count', 0)} 次；"
                f"结论截图就绪 {m.get('verdict_screenshots_ok', 0)}/{m.get('verdict_evidence_count', 0)}；"
                f"截图 ok={shots.get('ok', 0)} / withheld={shots.get('withheld', 0)} / error={shots.get('error', 0)}"]
    out += ["", "原始证据：`exploration.json`、`events.jsonl`、`obs/*/` 与同目录 `report.html`（离线单文件报告，严禁上传 GitHub）。", ""]
    return "\n".join(out)


def render_suite(summary: dict) -> str:
    """Render a Markdown summary report for a suite execution."""
    counts = summary.get("counts") or {}
    deferred = summary.get("deferred_handovers") or []
    halted_devs = summary.get("halted_devices") or []
    suite_ar = summary.get("suite_action_required") or {}
    if summary.get("completed"):
        done_txt = "已完成（含延后人工核对项，其余独立用例已继续执行）" if deferred else "已完成"
    elif halted_devs and suite_ar.get("halt_scope") != "fatal_suite":
        done_txt = "部分设备熔断暂停"
    else:
        done_txt = "因人工接管提前暂停"
    out = [
        f"# 用例集回归报告：{summary.get('suite')}", "",
        f"**运行 ID**：`{summary.get('suite_run')}` · **完成状态**：{done_txt}", "",
    ]
    if summary.get("action_required"):
        out.append(f"> **需要人工接管**：{_esc(summary['action_required'])}\n")
    elif deferred:
        out.append(f"> **延后人工核对**：共 {len(deferred)} 条独立用例已记录核对项，其余独立用例已继续执行。\n")
    out += [
        "| 统计项 | 数量 |", "|---|---|",
        f"| 通过 (`passed`) | {counts.get('passed', 0)} |",
        f"| 失败 (`failed`) | {counts.get('failed', 0)} |",
        f"| 执行错误 (`error`) | {counts.get('error', 0)} |",
        f"| 阻塞 (`blocked`) | {counts.get('blocked', 0)} |",
        f"| 待确认 (`pending`) | {counts.get('pending', 0)} |",
        f"| 不涉及 (`not_applicable`) | {counts.get('not_applicable', 0)} |",
        f"| 未执行 (`not_run`) | {counts.get('not_run', 0)} |",
    ]
    if isinstance((summary.get("metrics") or {}).get("total_ms"), (int, float)):
        out.append(f"| 总耗时 | {summary['metrics']['total_ms'] / 1000:.2f}s |")
    out += [
        "", "## 用例执行明细", "",
        "| # | 用例 | 设备 | 结论 | 归属 | 耗时 | 结论截图 | 子报告 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for idx, row in enumerate(summary.get("results") or [], 1):
        rid = row.get("run_id") or ""
        ev_list = row.get("verdict_evidence") or []
        lead = next((e for e in ev_list if e.get("screenshot_status") == "ok" and e.get("screenshot")),
                    ev_list[0] if ev_list else None)
        if lead and lead.get("screenshot_status") == "ok" and lead.get("screenshot"):
            shot_rel = f"../{rid}/{lead['screenshot']}"
            shot_cell = f"[{_esc(lead.get('obs_id') or 'screen.png')}]({shot_rel})"
        elif lead:
            shot_cell = f"无图（{_esc(lead.get('screenshot_status'))}）"
        else:
            shot_cell = "—"
        dur_ms = (row.get("metrics") or {}).get("total_ms")
        dur_cell = f"{dur_ms / 1000:.2f}s" if isinstance(dur_ms, (int, float)) else "—"
        rep_links = f"[MD](../{rid}/report.md) / [HTML](../{rid}/report.html)" if rid else "—"
        out.append(f"| {idx} | `{_esc(row.get('case'))}` | `{_esc(row.get('device') or '—')}` "
                   f"| **{RESULT.get(row.get('verdict'), _esc(row.get('verdict')))}** "
                   f"| {_esc(row.get('attribution') or '—')} | {dur_cell} | {shot_cell} | {rep_links} |")
    if deferred:
        out += [
            "", "## 已延后人工核对项（未中止其余独立用例）", "",
            "| 用例 | 设备 | run_id | 结论 | 原因码 | 人工核对提示 | 子报告 |",
            "|---|---|---|---|---|---|---|",
        ]
        for item in deferred:
            rid = item.get("run_id") or ""
            links = f"[MD](../{rid}/report.md) / [HTML](../{rid}/report.html)" if rid else "—"
            out.append(
                f"| `{_esc(item.get('case'))}` | `{_esc(item.get('device') or '—')}` | `{_esc(rid or '—')}` "
                f"| `{_esc(item.get('verdict') or '—')}` | `{_esc(item.get('reason_code') or '—')}` "
                f"| {_esc(item.get('action_required') or '—')} | {links} |"
            )
    if halted_devs:
        out += ["", "## 已熔断设备", ""]
        for hd in halted_devs:
            out.append(
                f"- 设备 `{_esc(hd.get('device') or '—')}`：原因码 `{_esc(hd.get('reason_code') or '—')}`"
                f"（触发用例 `{_esc(hd.get('trigger_case') or '—')}` / `{_esc(hd.get('trigger_run_id') or '—')}`）"
            )
    if summary.get("not_run"):
        out += ["", "## 未执行用例", ""]
        out += [f"- `{_esc(x.get('case'))}`（设备 `{_esc(x.get('device') or '—')}`）" for x in summary["not_run"]]
    out += _render_evidence_md_table(summary.get("verdict_evidence") or [])
    out += ["", "原始证据：`suite_summary.json`、`events.jsonl` 与同目录 `report.html`（离线单文件报告，严禁上传 GitHub）。", ""]
    return "\n".join(out)


def render_session(summary: dict) -> str:
    """Render a Markdown exploration report for an interactive observe/act session."""
    ident = summary.get("identity") or {}
    counts = summary.get("counts") or {}
    out = [
        f"# 探索会话报告：{summary.get('session')}", "",
        f"**结论：{_esc(summary.get('label') or summary.get('verdict'))}**（`{_esc(summary.get('verdict'))}`）", "",
    ]
    if summary.get("goal"):
        out.append(f"> 探索目标：{_esc(summary['goal'])}\n")
    out += [
        "| 项 | 值 |", "|---|---|",
        f"| APP | `{_esc(ident.get('app'))}` (`{_esc(ident.get('bundle'))}`) |",
        f"| 设备 | `{_esc(ident.get('device'))}`（{_esc(ident.get('validation_level'))}） |",
        f"| 观测 / 动作统计 | 观测 {counts.get('observe', 0)} · 通过 {counts.get('passed', 0)} · 失败 {counts.get('failed', 0)} · 阻塞 {counts.get('blocked', 0)} · 错误 {counts.get('error', 0)} |",
    ]
    out += _render_evidence_md_table(summary.get("verdict_evidence") or [])
    out += [
        "", "## 探索轨迹", "",
        "| 序号 | 步骤/类型 | 动作与目标 | 状态 | 截图依据 | 说明 |",
        "|---|---|---|---|---|---|",
    ]
    for idx, row in enumerate(summary.get("trail") or [], 1):
        if row.get("kind") == "observe":
            shot = row.get("screenshot")
            shot_cell = f"[{_esc(row.get('obs'))}]({shot})" if shot else f"`{_esc(row.get('obs'))}`（{_esc(row.get('screenshot_status'))}）"
            out.append(f"| {idx} | `observe` | `{_esc(row.get('label') or 'observe')}` → `{_esc(row.get('state'))}` | 观测 | {shot_cell} | — |")
        else:
            tgt = row.get("select") or row.get("target") or row.get("point") or ""
            sa = row.get("screenshot_after") or row.get("screenshot_before")
            obs_pair = row.get("obs") or [None, None]
            oid = obs_pair[1] or obs_pair[0] or "—"
            shot_cell = f"[{_esc(oid)}]({sa})" if sa else f"`{_esc(oid)}`（{_esc(row.get('screenshot_status'))}）"
            outcome_val = row.get("outcome")
            outcome_suffix = f" ({_esc(outcome_val)})" if outcome_val is not None else (
                f" ({_esc(row.get('kind'))})" if row.get("kind") and row.get("kind") != row.get("bucket") else ""
            )
            out.append(f"| {idx} | `{_esc(row.get('step') or row.get('kind'))}` | `{_esc(row.get('action'))}` `{_esc(tgt)}` "
                       f"| `{_esc(row.get('bucket'))}`{outcome_suffix} | {shot_cell} | {_esc(row.get('reason') or '')} |")
    if summary.get("ui_alerts"):
        out += ["", "## 页面内异常提示（产品问题候选）", "", "| 观测 | 提示文字 | 截图 |", "|---|---|---|"]
        for u in summary["ui_alerts"]:
            sc = f"[screen.png]({u['screenshot']})" if u.get("screenshot") else "无图"
            out.append(f"| `{_esc(u.get('obs'))}` | {_esc('；'.join(u.get('texts') or []))} | {sc} |")
    out += ["", "原始证据：`events.jsonl`、`steps.jsonl`、`obs/*/` 与同目录 `report.html`（离线单文件报告，严禁上传 GitHub）。", ""]
    return "\n".join(out)

