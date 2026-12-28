"""把 run.json / exploration.json / suite_summary.json / session_report.json 渲染为人可读的 Markdown 报告。报告只读取 report_model 视图，不重新判定。"""
from __future__ import annotations

from typing import Any, Optional

from .report_model import (
    CONDITION,
    EvidenceItem,
    OUTCOME,
    RESULT,
    build_exploration_model,
    build_run_model,
    build_session_model,
    build_suite_model,
    clean_str,
    compact_json,
    group_evidence_items,
    safe_rel_href,
    safe_suite_child_report_href,
)

__all__ = [
    "CONDITION",
    "OUTCOME",
    "RESULT",
    "render_run",
    "render_exploration",
    "render_suite",
    "render_session",
]


def _esc(v: Any) -> str:
    return clean_str(v).replace("|", "\\|").replace("\n", " ")


def _json(value: Any) -> str:
    return _esc(compact_json(value))


def _render_banners_md(banners: list[dict[str, Any]], *, skip_codes: tuple[str, ...] = ()) -> list[str]:
    out: list[str] = []
    for b in banners:
        code = b.get("code")
        if code in skip_codes:
            continue
        title = _esc(b.get("title"))
        msg = _esc(b.get("message"))
        if code == "local_retention_notice":
            out.append(f"> **{title}**：{msg}\n")
        elif code in ("handoff_alert", "safety_stop_unconfirmed", "experience_error"):
            out.append(f"> **{title}：{msg}**\n")
        elif code == "asset_review":
            state = _esc((b.get("details") or {}).get("state"))
            if state and f"资产审核：{state}" in msg:
                msg = msg.replace(f"资产审核：{state}", f"资产审核：`{state}`", 1)
            out.append(f"> {title}：{msg}\n")
        else:
            out.append(f"> {title}：{msg}\n")
    return out


def _md_link(rel_path: Optional[str], label: str) -> str:
    href = safe_rel_href(rel_path)
    if not href:
        return _esc(label)
    return f"[{_esc(label)}]({href})"


def _render_evidence_md_table(entries: list[Any]) -> list[str]:
    if not entries:
        return []
    groups = group_evidence_items(entries)
    if not groups:
        return []
    out = [
        "", "## 结论依据截图", "",
        "本地截图仅限工作机留存核查，严禁上传至 GitHub。", "",
    ]
    skipped_all: list[str] = []
    any_fallback = False
    for grp in groups:
        skipped_list = grp["corrupt_observations_skipped"]
        if grp["fallback_from_corrupt"] or skipped_list:
            any_fallback = True
            for sid in skipped_list:
                if sid not in skipped_all:
                    skipped_all.append(sid)
    if any_fallback:
        skipped_txt = ", ".join(skipped_all) if skipped_all else "未知"
        out += [
            f"> **已从损坏观测回退**：跳过不可读观测（{_esc(skipped_txt)}），以下证据包含先前有效观测。",
            "",
        ]
    out += [
        "| 证据角色 | 结果 | 观测 | 页面 | 截图状态 | 截图与说明 |",
        "|---|---|---|---|---|---|",
    ]
    for grp in groups:
        st = grp["screenshot_status"]
        rel = grp["screenshot"]
        if st == "ok" and rel:
            shot_cell = _md_link(rel, rel) + (f" (`{_esc(grp['sha256'])}`)" if grp["sha256"] else "")
        else:
            cover = grp["screen_cover"]
            cov_note = f"；整屏诊断 `{_esc(cover.get('matched') or cover.get('screen_tree'))}`" if cover else ""
            shot_cell = f"无图（{_esc(grp['screenshot_reason'] or st)}{cov_note}）"
        skipped_list = grp["corrupt_observations_skipped"]
        fb_note = ""
        if grp["fallback_from_corrupt"] or skipped_list:
            fb_note = f"；已从损坏观测回退（跳过：{', '.join(_esc(s) for s in skipped_list) or '未知'}）"
        reason_list = grp["unique_reasons"]
        reason = f"；{' / '.join(_esc(x) for x in reason_list)}" if reason_list else ""
        res_labels = " / ".join(_esc(x) for x in grp["result_labels"]) if grp["result_labels"] else _esc(grp["result_label"])
        role_cell = " · ".join(f"`{_esc(r)}`" for r in grp["roles"]) if len(grp["roles"]) <= 5 else (
            f"`{_esc(grp['roles'][0])}` · `{_esc(grp['roles'][1])}` 等 {len(grp['roles'])} 项"
        )
        out.append(
            f"| {role_cell} | {res_labels} "
            f"| `{_esc(grp['obs_id'])}` | `{_esc(grp['state'] or '—')}` "
            f"| `{_esc(st)}` | {shot_cell}{fb_note}{reason} |"
        )
    return out


def _render_metrics_md(metrics: dict[str, Any] | None) -> list[str]:
    if not metrics:
        return []
    pms = " · ".join(f"{k}={clean_str(val, '—')}ms" for k, val in (metrics.get("phase_ms") or {}).items()) or "—"
    shots = metrics.get("screenshots") or {}
    trees = metrics.get("trees") or {}
    lines = [
        "", "## 轻量维测摘要", "",
        f"- 观测 {clean_str(metrics.get('obs_count'), '0')} 次；结论截图就绪 {clean_str(metrics.get('verdict_screenshots_ok'), '0')}/{clean_str(metrics.get('verdict_evidence_count'), '0')}；"
        f"截图统计 ok={clean_str(shots.get('ok'), '0')} / withheld={clean_str(shots.get('withheld'), '0')} / error={clean_str(shots.get('error'), '0')} / skipped={clean_str(shots.get('skipped'), '0')}",
        f"- 树统计 ok={clean_str(trees.get('ok'), '0')} / empty={clean_str(trees.get('empty'), '0')} / stale={clean_str(trees.get('stale'), '0')} / error={clean_str(trees.get('error'), '0')}；"
        f"下发={clean_str(metrics.get('dispatches'), '0')} / 重试={clean_str(metrics.get('retries'), '0')} / 恢复={clean_str(metrics.get('recoveries'), '0')} / 阶段耗时：{pms}",
    ]
    corrupt_n = metrics.get("corrupt_observations", 0)
    if isinstance(corrupt_n, int) and corrupt_n > 0:
        lines.append(f"- 跳过损坏观测：`{corrupt_n}` 个")
    return lines


def render_run(run: dict) -> str:
    """Render a Markdown report for a single regression run from report_model."""
    m = build_run_model(run)
    h = m.header
    title_suffix = f" {h['case_title']}" if h["case_title"] else ""
    out = [f"# 测试报告：{h['case_id']}{title_suffix}", ""]

    banner_dicts = [b.to_dict() for b in m.banners]
    # Header summary line sits right after critical top banners to preserve readability.
    top_codes = ("local_retention_notice", "handoff_alert", "experience_error", "safety_stop_unconfirmed")
    out += _render_banners_md([b for b in banner_dicts if b["code"] in top_codes])

    verdict_line = f"**结论：{h['verdict_label']}**"
    if h["attribution_label"]:
        verdict_line += f"　问题归属：{h['attribution_label']}"
    if h["verdict"] != "failed" and h["product_failed"]:
        verdict_line += "　（另有产品失败，见下文）"
    out += [verdict_line, ""]
    if h["has_execution"]:
        out.append(
            f"产品结论：{h['product_verdict_label']}；"
            f"执行状态：{h['execution_status']}。两者独立保留。\n"
        )
    out += _render_banners_md([b for b in banner_dicts if b["code"] not in top_codes and b["code"] != "corrupt_evidence_fallback"])

    if m.meta:
        meta_by_label = {row["label"]: row for row in m.meta}
        compact_bits = []
        for label in ("运行", "设备", "APP", "总耗时", "息屏保活"):
            row = meta_by_label.get(label)
            if row and row.get("value"):
                val = f"`{_esc(row['value'])}`" if row.get("code") else _esc(row["value"])
                compact_bits.append(f"{label} {val}")
        if compact_bits:
            out += ["> " + " · ".join(compact_bits), ""]

    if m.case_spec:
        spec = m.case_spec
        out += ["", "## 用例审阅卡（前提 / 步骤 / 预期）", ""]
        if spec.get("goal"):
            out.append(f"- **目标**：{_esc(spec['goal'])}")
        if spec.get("preconditions"):
            out.append("- **前置条件**：")
            out += [f"  - {_esc(p)}" for p in spec["preconditions"]]
        if spec.get("steps"):
            out.append("- **步骤**：")
            out += [
                f"  - `{_esc(s['id'])}` [{_esc(s['action'])}]：{_esc(s['desc'])}"
                for s in spec["steps"]
            ]
        if spec.get("expected"):
            out.append("- **预期断言**：")
            out += [
                f"  - `{_esc(a['id'])}` @{_esc(a['at'])}：{_esc(a['desc'])}"
                for a in spec["expected"]
            ]
        out.append("")

    out += _render_evidence_md_table(m.evidence)

    out += ["", "## 判定依据与发现", ""]
    if not m.findings:
        out.append(f"- 无附加发现；结论 `{_esc(h['verdict'])}`。")
    for f in m.findings:
        attr_note = f"（归属：{f['attribution']}）" if f["attribution"] else ""
        out.append(f"- [{f['result_label']}] {_esc(f['locator'])}：{_esc(f['reason'])}{attr_note}")
        if f["result"] == "error":
            out.append(
                f"  - 阶段 `{_esc(f.get('stage'))}`；原始错误 `{_esc(f.get('error_class'))}`：{_esc(f.get('error'))}；"
                f"证据：{_esc(f.get('evidence'))}"
            )

    if m.not_verified:
        out += ["", "## 尚未验证的检查（证据不足或步骤未执行，不能推断检查成立或不成立）", ""]
        out += [f"- `{_esc(x['id'])}`（步骤 `{_esc(x['at'])}`）：{_esc(x['reason'])}" for x in m.not_verified]

    if m.cleanup_summary["present"]:
        prefix = "" if m.cleanup_summary["ok"] else "**未完成**："
        body = m.cleanup_summary["summary_plain"]
        if not m.cleanup_summary["ok"] and body.startswith("未完成："):
            body = body[len("未完成："):]
        out += ["", "## 清理", "", f"- {prefix}{_esc(body)}"]

    if m.preflight_unmet["present"]:
        out += ["", "## 前置检查与环境要求", ""]
        for ch in m.preflight_unmet["preflight_failed"]:
            out.append(f"- 前置检查 `{_esc(ch['check'])}` 未通过：{_esc(ch['error_class'])} {_esc(ch['value'])}")
        for u in m.preflight_unmet["env_unmet"]:
            out.append(f"- 环境要求 `{_esc(u['key'])}` 需为 `{_esc(u['required'])}`，实际 `{_esc(u['actual'])}`（{_esc(u['hint'])}）")

    if m.meta:
        out += ["", "## 运行环境与元数据", "", "| 项 | 值 |", "|---|---|"]
        for row in m.meta:
            val = f"`{_esc(row['value'])}`" if row.get("code") else _esc(row["value"])
            out.append(f"| {_esc(row['label'])} | {val} |")
        out.append("")

    if m.transient_captures:
        out += ["", "## 短暂提示帧证据", "", "触发动作与图片分别留证；未捕获不代表无提示。图片需查语义，手机完成提示不证明后台日志接收。", ""]
        for cap in m.transient_captures:
            mf = _md_link(cap["manifest"], cap["capture_id"] or "manifest")
            out.append(
                f"- `{_esc(cap['step_id'])}`：{_esc(cap['status'])}；清单 {mf}；"
                f"帧数 {cap['frame_count']}，最大观测间隙 {clean_str(cap['largest_observed_gap_s'], '—')}s，丢帧 {clean_str(cap['dropped_frames'], '0')}。"
            )
            for fr in cap["frames"]:
                fl = _md_link(fr["path"], f"{fr['phase']} t={clean_str(fr['t'], '—')}s")
                out.append(f"  - {fl} SHA256 `{_esc(fr['sha256'])}`")

    if m.measurements:
        out += ["", "## 读数", "", "| 步骤 | 名称 | 值 | 原文 |", "|---|---|---|---|"]
        for meas in m.measurements:
            val_txt = f"{clean_str(meas['value'])} {meas['unit']}".strip()
            out.append(f"| {_esc(meas['step'])} | {_esc(meas['name'])} | {_esc(val_txt)} | {_esc(meas['raw'])} |")

    if m.authorization["present"]:
        out += ["", "## 授权与监护", ""]
        if m.authorization["task_allowed"]:
            out.append(f"> 任务范围允许的副作用：{'、'.join(m.authorization['task_allowed'])}（无需逐次授权）。")
        if m.authorization["explicit_granted"]:
            sup_txt = (
                f"；在场监护人：{_esc(m.authorization['supervisor'])}"
                if m.authorization["supervised_granted"] else ""
            )
            out.append(
                f"> 本次运行由人授权的副作用：{'、'.join(m.authorization['explicit_granted'])}{sup_txt}"
                "。不可逆账号变更/升级/支付/清数据任何授权下都禁止。"
            )

    for s in m.safety_stops:
        head = "已确认停止" if s["confirmed_stopped"] else "**未能确认已停止，需现场人工接管**"
        out += [
            "", f"## 安全停止（{_esc(s['trigger'])}）：{head}", "",
            f"- 运动自 `{_esc(s['armed_since'])}` 起 {clean_str(s['elapsed_s'], '—')}s；首次失败见下文，安全停止不改变它",
        ]
        out += [f"- `{_esc(x['id'])}` {_esc(x['action'])} → {_esc(x['result'])}" for x in s["steps"]]

    for mt in m.monitor_timelines:
        parent_txt = _esc(mt["parent"]) if mt["parent"] else "—"
        hits_txt = "、".join(
            f"{_esc(h['key'])}×{h['count']}（首次 t={clean_str(h['first_t'], '—')}s「{_esc(h['text'])}」）"
            for h in mt["hits"]
        ) or "无"
        out += [
            "",
            f"## 监视时间线：{_esc(mt['step_id'])}（{mt['phase']}；父步骤 `{parent_txt}`；"
            f"{mt['samples']} 次采样，{mt['duration_s']}s，结束于 `{_esc(mt['stopped_by'])}`）",
            "",
            f"- 状态序列：{' → '.join(_esc(s) for s in mt['states'])}",
            f"- 规则命中：{hits_txt}",
            "",
            "| t(s) | 状态 | 新出现的文字 | 命中 | 观测 |", "|---|---|---|---|---|",
        ]
        for row in mt["rows"]:
            out.append(
                f"| {clean_str(row['t'])} | {_esc(row['state'])} | {_esc('；'.join(row['new_texts']))} "
                f"| {_esc(','.join(row['hits']))} | {_esc(row['obs'])} |"
            )

    fa = m.first_anomaly
    if fa:
        out += ["", "## 首次异常", ""]
        out.append(
            f"- 步骤 `{_esc(fa['step'])}` 第 {clean_str(fa['attempt'], '—')} 次尝试：`{_esc(fa['status'])}`，"
            f"执行前 `{_esc(fa['obs_before'])}`，执行后 `{_esc(fa['obs_after'])}`"
        )
        if fa["post"]:
            out.append(
                f"  - 预期 `{_esc(fa['post']['expected'])}`，观测 `{_esc(fa['post']['observed'])}`，"
                f"中断 {fa['post']['interrupts']}"
            )
        for a in fa["locate_attempts"]:
            match_txt = f"（{a['matches']} 个匹配）" if a["matches"] is not None else ""
            out.append(
                f"  - 定位策略 #{clean_str(a['index'])} {_esc(a['kind'])} `{_esc(a['value'])}` → {_esc(a['status'])}{match_txt}"
            )
        for dlg in fa["blocking_dialogs"]:
            out.append(f"  - 未登记弹窗遮挡：{_esc(' / '.join(dlg))}")
        if fa["dispatch_error"]:
            out.append(f"  - 执行器错误 `{_esc(fa['dispatch_error']['error_class'])}`：{_esc(fa['dispatch_error']['error'])}")

    if m.capability_preconditions:
        out += ["", "## 前置原子能力", "", "| 步骤 | 能力 | 结果 | 能力状态 | 动作数 | 说明 |", "|---|---|---|---|---|---|"]
        for cap in m.capability_preconditions:
            out.append(
                f"| {_esc(cap['step_id'])} | {_esc(cap['capability'])} | "
                f"{_esc(cap['outcome_label'])} | {_esc(cap['capability_status'])} | "
                f"{cap['actions']} | {_esc(cap['reason'])} |"
            )

    out += [
        "", "## 步骤", "",
        "按原始记录展开执行与清理步骤；父步骤的尝试为子步骤汇总，不能与子步骤相加。结果与观测原样保留，不重新判定。", "",
        "| 步骤 | 阶段 / 父步骤 | 动作 | 结果 | 尝试 | 恢复 | 定位 | 最终观测 |", "|---|---|---|---|---|---|---|---|",
    ]
    for s in m.steps:
        parent_txt = _esc(s["parent"]) if s["parent"] else "—"
        out.append(
            f"| {_esc(s['step_id'])} | {s['phase']} / {parent_txt} | {_esc(s['action'])} "
            f"| {_esc(s['outcome_label'])} | {s['attempts_display']} "
            f"| {_esc(s['recoveries'])} | {_esc(s['locate_summary'])} | {_esc(s['final_obs'])} |"
        )

    out += ["", "## 断言", "", "| 断言 | 结果 | 验证覆盖 | 判据 | 证据 | 说明 |", "|---|---|---|---|---|---|"]
    for a in m.assertions:
        adv = "（建议）" if a["advisory"] else ""
        shot_txt = f" {_esc(a['screenshot'])}" if a["screenshot"] else ""
        out.append(
            f"| {_esc(a['id'])}{adv} {_esc(a['desc'])} | {_esc(a['result_label'])} | {a['verified_label']} "
            f"| {_esc(a['oracle_refs'])} | {_esc(a['obs'])}{shot_txt} | {_esc(a['reason'])} |"
        )

    if m.coverage is not None:
        cov = m.coverage
        out += [
            "", "## 断言覆盖", "",
            f"- 已验证：{_esc(', '.join(cov['verified'])) or '无'}；"
            f"不涉及：{_esc(', '.join(cov['not_applicable'])) or '无'}；"
            f"未验证覆盖：{_esc(', '.join(cov['unverified'])) or '无'}。",
            f"- {cov['disclaimer']}",
        ]

    if m.selection_evidence:
        out += [
            "", "## 选支证据", "",
            "操作条件决定下一步动作；断言前置决定产品断言是否适用。结果仍按预先定义的断言评价。", "",
            "| 对象 | 用途 | 条件状态 | 条件 | 来源 / 观测 / 时间 | 作用范围 | 原因与检查证据 |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in m.selection_evidence:
            source = f"{_esc(row['source'])} / {_esc(row['obs'])} / {_esc(row['ts'])}"
            out.append(
                f"| {_esc(row['owner'])} | {row['use']} | {_esc(row['status_label'])} "
                f"| {_esc(row['condition'])} | {source} | {_json(row['scope'])} "
                f"| {_esc(row['reason'])}；{_json(row['detail'])} |"
            )

    if m.ui_alerts:
        out += ["", "## 页面内的失败/异常提示（产品问题候选，需人工确认并反馈）", "", "| 时间 | 观测 | 文字 |", "|---|---|---|"]
        out += [f"| {_esc(u['ts'])} | {_esc(u['obs'])} | {_esc('；'.join(u['texts']))} |" for u in m.ui_alerts]

    if m.knowledge is not None:
        f = m.knowledge["facts"]
        extra_str = "".join(f"，{k}=`{_esc(x)}`" for k, x in f["extra"].items())
        out += [
            "", "## 用到的知识与适用性", "",
            f"本次事实：APP `{_esc(f['app'])}` 版本 `{_esc(f['app_version'])}`，形态 `{_esc(f['device_form'])}`{extra_str}", "",
            "| 知识 | 用途 | 用例声明的适用判断 | 执行器按事实判定 |", "|---|---|---|---|",
        ]
        for kr in m.knowledge["rows"]:
            out.append(f"| {_esc(kr['id'])} | {_esc(kr['use'])} | {_esc(kr['declared'])} | {_esc(kr['runtime'])} |")

    if m.suggestions:
        out += ["", "## UI/UX 建议（不构成缺陷结论）", ""]
        out += [f"- {_esc(s['id'])} {_esc(s['desc'])}：{_esc(s['reason'])}" for s in m.suggestions]

    if m.experience_candidates:
        out += ["", "## 本次产生的经验候选", ""]
        out += [f"- `{_esc(x)}`（候选，需 `experience validate` 通过后才会生效）" for x in m.experience_candidates]

    if m.system_dialogs:
        out += ["", "## 系统弹窗介入记录", "", "| 时间 | 状态 | 弹窗 | 原因 | 诊断树 |", "|---|---|---|---|---|"]
        for sd in m.system_dialogs:
            out.append(
                f"| {_esc(sd['ts'])} | {_esc(sd['status'])} | {_esc(sd['dialog'] or '—')} "
                f"| {_esc(sd['reason'])} | {_esc(sd['screen_tree'] or '—')} |"
            )

    out += _render_metrics_md(m.metrics)
    out += [
        "",
        "原始证据：`events.jsonl`（追加写）、`obs/*/`（独占创建）与同目录 `report.html`（离线单文件报告，严禁上传 GitHub 或混入 report-for-human@v2.1.0）。",
        "",
    ]
    return "\n".join(out)


def render_exploration(exp: dict) -> str:
    """Render a Markdown report for an exploration run from report_model."""
    m = build_exploration_model(exp)
    cov = m["coverage"]
    out = [f"# 探索报告：{m['run_id']}", ""]
    out += _render_banners_md([b for b in m["banners"] if b["code"] == "local_retention_notice"])
    if m["has_verdict"]:
        out += [f"**结论：{_esc(m['verdict_label'])}**（`{_esc(m['verdict'])}`）", ""]
    out += [
        f"- 目标：{m['goal'] or '（未填写）'}",
        f"- 起点：`{_esc(m['start'])}`，退出原因：`{_esc(m['exit_reason'])}`，动作数 {m['actions']}/{m['budget']}",
        f"- 验证级别：{m['validation_level_label']}",
    ]
    if m["keep_awake_present"]:
        out.append(f"- 息屏保活：{m['keep_awake_compact']}")
    if m["action_required"]:
        out.append(f"- 人工接管（{_esc(m['exit_source_step'])}）：{_esc(m['action_required'])}")
    out += _render_evidence_md_table(m["evidence"])
    out += [
        "", "## 覆盖（仅基于本次实际观察与已声明状态模型）", "",
        f"- 已声明状态 {len(cov['declared'])} 个，本次到达 {len(cov['visited_declared'])} 个：{cov['visited_declared']}",
        f"- 未到达的已声明状态：{cov['unvisited_declared']}",
        f"- 观察到的未声明页面签名：{cov['unknown_states']}",
        f"- {_esc(cov['disclaimer'])}", "",
        "## 迁移", "", "| ID | 从 | 动作 | 到 | 证据 |", "|---|---|---|---|---|",
    ]
    for t in m["transitions"]:
        after_link = _md_link(t["obs_after_link"], t["obs_after"]) if t["obs_after_link"] else "—"
        undecl = "" if t["to_declared"] else "（未声明）"
        out.append(
            f"| {_esc(t['id'])} | {_esc(t['from'])} | 点击「{_esc(t['label'])}」 "
            f"| {_esc(t['to'])}{undecl} | {_esc(t['obs_before'])} → {after_link} |"
        )
    if m["supervised_skipped"]:
        out += ["", "## 控车/运动入口（自动探索不点，交给有人监护的 act 单步或回归用例）", ""]
        out += [f"- `{_esc(s['state'])}`「{_esc(s['label'])}」（{_esc(s['deny_class'])}）" for s in m["supervised_skipped"]]
    out += ["", "## 被策略跳过的动作", ""]
    out += [f"- `{_esc(s['state'])}`「{_esc(s['label'])}」：{_esc(s['reason'])}" for s in m["policy_skipped"]]
    if m.get("invariant_violations"):
        out += ["", "## 产品不变量违背", "", "| 规则 | 判定 | 归属 | 观测 | 说明 |", "|---|---|---|---|---|"]
        for iv in m["invariant_violations"]:
            obs_pair = f"{iv['obs_before']} → {iv['obs_after']}" if iv["obs_before"] and iv["obs_after"] else (iv["obs_after"] or iv["obs_before"] or "—")
            out.append(
                f"| `{_esc(iv['rule_id'])}` | `{_esc(iv['severity'])}` | `{_esc(iv['attribution'] or '—')}` "
                f"| `{_esc(obs_pair)}` | {_esc(iv['summary'])} |"
            )
    out += ["", "## 异常 / 未知", ""]
    out += [f"- {_esc(a)}" for a in m["anomalies"]] or ["- 无"]
    if m["metrics"]:
        mt = m["metrics"]
        shots = mt["screenshots"]
        total_ms = mt["total_ms"] if isinstance(mt.get("total_ms"), (int, float)) else 0
        out += [
            "", "## 轻量维测摘要", "",
            f"- 总耗时 {total_ms / 1000:.2f}s；观测 {clean_str(mt['obs_count'], '0')} 次；"
            f"结论截图就绪 {clean_str(mt['verdict_screenshots_ok'], '0')}/{clean_str(mt['verdict_evidence_count'], '0')}；"
            f"截图 ok={clean_str(shots.get('ok'), '0')} / withheld={clean_str(shots.get('withheld'), '0')} / error={clean_str(shots.get('error'), '0')}",
        ]
        corrupt_n = mt.get("corrupt_observations", 0)
        if isinstance(corrupt_n, int) and corrupt_n > 0:
            out.append(f"- 跳过损坏观测：`{corrupt_n}` 个")
    out += ["", "原始证据：`exploration.json`、`events.jsonl`、`obs/*/` 与同目录 `report.html`（离线单文件报告，严禁上传 GitHub 或混入 report-for-human@v2.1.0）。", ""]
    return "\n".join(out)


def _suite_sibling_links_md(run_id: str, run_rel: str = "") -> str:
    m_href = safe_suite_child_report_href(run_id, "report.md", run_rel=run_rel or None)
    h_href = safe_suite_child_report_href(run_id, "report.html", run_rel=run_rel or None)
    if m_href and h_href:
        return f"[MD]({m_href}) / [HTML]({h_href})"
    return "—"


def render_suite(summary: dict) -> str:
    """Render a Markdown summary report for a suite execution from report_model."""
    m = build_suite_model(summary)
    counts = m["counts"]
    out = [
        f"# 用例集回归报告：{m['suite']}", "",
        f"**运行 ID**：`{_esc(m['suite_run'])}` · **完成状态**：{m['done_text']} · **总评**：{m['verdict_label']} · **息屏保活**：{_esc(m['keep_awake_text'])}", "",
    ]
    out += _render_banners_md([b for b in m["banners"] if b["code"] != "corrupt_evidence_fallback"])
    out += [
        "| 统计项 | 数量 |", "|---|---|",
        f"| 通过 (`passed`) | {counts['passed']} |",
        f"| 失败 (`failed`) | {counts['failed']} |",
        f"| 执行错误 (`error`) | {counts['error']} |",
        f"| 阻塞 (`blocked`) | {counts['blocked']} |",
        f"| 待确认 (`pending`) | {counts['pending']} |",
        f"| 不涉及 (`not_applicable`) | {counts['not_applicable']} |",
        f"| 未执行 (`not_run`) | {counts['not_run']} |",
    ]
    if m["metrics"] and isinstance(m["metrics"].get("total_ms"), (int, float)):
        out.append(f"| 总耗时 | {m['metrics']['total_ms'] / 1000:.2f}s |")
    out += [
        "", "## 用例执行明细", "",
        "| # | 用例 | 设备 | 结论 | 归属 | 耗时 | 结论截图 | 子报告 | 摘要发现 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for idx, row in enumerate(m["results"], 1):
        rid = row["run_id"]
        run_rel = row.get("run_rel") or ""
        lead = row["lead_evidence"]
        if lead and lead.get("screenshot_status") == "ok" and lead.get("screenshot"):
            rel_shot = safe_rel_href(lead["screenshot"])
            base_link = safe_suite_child_report_href(rid, "report.md", run_rel=run_rel or None) if (rid or run_rel) else None
            if rel_shot and base_link:
                shot_prefix = base_link.rsplit("/", 1)[0]
                shot_cell = f"[{_esc(lead.get('obs_id') or 'screen.png')}]({shot_prefix}/{rel_shot})"
            else:
                shot_cell = _esc(lead.get("obs_id") or "screen.png")
        elif lead:
            shot_cell = f"无图（{_esc(lead.get('screenshot_status'))}）"
        else:
            shot_cell = "—"
        dms = row["duration_ms"]
        dur_cell = f"{dms / 1000:.2f}s" if isinstance(dms, (int, float)) else "—"
        rep_links = _suite_sibling_links_md(rid, run_rel) if (rid or run_rel) else "—"
        case_label = f"{row['case']} [{row['scenario']}]" if row.get("scenario") else row["case"]
        out.append(
            f"| {idx} | `{_esc(case_label)}` | `{_esc(row['device'] or '—')}` "
            f"| **{_esc(row['verdict_label'])}** "
            f"| {_esc(row['attribution'] or '—')} | {dur_cell} | {shot_cell} | {rep_links} | {_esc(row['findings_summary'] or '—')} |"
        )
    if m["suite_action_required"] or m["human_handoffs"]:
        out += ["", "## 熔断与人工交接摘要", ""]
        sar = m["suite_action_required"]
        if sar:
            out.append(
                f"- 状态（status）：`{_esc(sar['status'] or '—')}` · 熔断范围（halt_scope）：`{_esc(sar['halt_scope'] or '—')}`"
                f" · 原因码（reason_code）：`{_esc(sar['reason_code'] or '—')}`"
            )
            if sar["trigger_case"] or sar["trigger_run_id"] or sar["trigger_device"]:
                out.append(
                    f"- 触发来源：用例 `{_esc(sar['trigger_case'] or '—')}` / 运行 `{_esc(sar['trigger_run_id'] or '—')}`"
                    f" / 设备 `{_esc(sar['trigger_device'] or '—')}`"
                )
            if sar.get("halted_count") is not None:
                out.append(f"- 熔断设备数：{sar['halted_count']}")
            if sar.get("count") is not None:
                out.append(f"- 延后核对项数：{sar['count']}")
            if sar["summary"]:
                out.append(f"- 摘要：{_esc(sar['summary'])}")
        if m["human_handoffs"]:
            out += [
                "",
                "| 交接事件 ID (event_id) | 来源运行 (source) | 登记状态 |",
                "|---|---|---|",
            ]
            for hh in m["human_handoffs"]:
                reg_txt = f"{hh['registration']}（{hh['reason']}）" if hh["reason"] else (hh["registration"] or "—")
                out.append(
                    f"| `{_esc(hh['event_id'] or '—')}` | `{_esc(hh['source_record'] or '—')}` | {_esc(reg_txt)} |"
                )
    if m["deferred_handovers"]:
        out += [
            "", "## 已延后人工核对项（未中止其余独立用例）", "",
            "| 用例 | 设备 | run_id | 结论 | 原因码 | 人工核对提示 | 子报告 |",
            "|---|---|---|---|---|---|---|",
        ]
        for item in m["deferred_handovers"]:
            rid = item["run_id"]
            links = _suite_sibling_links_md(rid, item.get("run_rel") or "") if (rid or item.get("run_rel")) else "—"
            out.append(
                f"| `{_esc(item['case'])}` | `{_esc(item['device'] or '—')}` | `{_esc(rid or '—')}` "
                f"| `{_esc(item['verdict'])}` | `{_esc(item['reason_code'] or '—')}` "
                f"| {_esc(item['action_required'] or '—')} | {links} |"
            )
    if m["halted_devices"]:
        out += ["", "## 已熔断设备", ""]
        for hd in m["halted_devices"]:
            eid_note = f" · 交接事件 `{_esc(hd['event_id'])}`" if hd.get("event_id") else ""
            out.append(
                f"- 设备 `{_esc(hd['device'] or '—')}`：原因码 `{_esc(hd['reason_code'] or '—')}`"
                f"（触发用例 `{_esc(hd['trigger_case'] or '—')}` / `{_esc(hd['trigger_run_id'] or '—')}`）{eid_note}"
            )
    if m["not_run"]:
        out += ["", "## 未执行用例", ""]
        out += [f"- `{_esc(x['case'])}`（设备 `{_esc(x['device'] or '—')}`）" for x in m["not_run"]]
    out += _render_evidence_md_table(m["evidence"])
    if m["metrics"] and isinstance(m["metrics"].get("corrupt_observations"), int) and m["metrics"]["corrupt_observations"] > 0:
        out += ["", f"- 跳过损坏观测：`{m['metrics']['corrupt_observations']}` 个"]
    out += ["", "原始证据：`suite_summary.json`、`events.jsonl` 与同目录 `report.html`（离线单文件报告，严禁上传 GitHub 或混入 report-for-human@v2.1.0）。", ""]
    return "\n".join(out)


def render_session(summary: dict) -> str:
    """Render a Markdown exploration report for an interactive observe/act session from report_model."""
    m = build_session_model(summary)
    ident = m["identity"]
    counts = m["counts"]
    out = [
        f"# 探索会话报告：{m['session']}", "",
    ]
    out += _render_banners_md([b for b in m["banners"] if b["code"] == "local_retention_notice"])
    out += [
        f"**结论：{_esc(m['verdict_label'])}**（`{_esc(m['verdict'])}`）", "",
    ]
    if m["goal"]:
        out.append(f"> 探索目标：{_esc(m['goal'])}\n")
    out += [
        "| 项 | 值 |", "|---|---|",
        f"| APP | `{_esc(ident['app'])}` (`{_esc(ident['bundle'])}`) |",
        f"| 设备 | `{_esc(ident['device'])}`（{_esc(ident['validation_level'])}） |",
        f"| 观测 / 动作统计 | 观测 {counts['observe']} · 通过 {counts['passed']} · 失败 {counts['failed']} · 阻塞 {counts['blocked']} · 错误 {counts['error']} |",
    ]
    out += _render_evidence_md_table(m["evidence"])
    out += [
        "", "## 探索轨迹", "",
        "| 序号 | 步骤/类型 | 动作与目标 | 状态 | 截图依据 | 说明 |",
        "|---|---|---|---|---|---|",
    ]
    for idx, row in enumerate(m["trail"], 1):
        if row["kind"] == "observe":
            shot = row["screenshot"]
            oid = row["obs"] or "—"
            shot_cell = _md_link(shot, oid) if shot else f"`{_esc(oid)}`（{_esc(row['screenshot_status'])}）"
            out.append(
                f"| {idx} | `observe` | `{_esc(row['label'])}` → `{_esc(row['state'])}` | 观测 | {shot_cell} | — |"
            )
        else:
            shot_parts = []
            if row["screenshot_before"]:
                shot_parts.append(_md_link(row["screenshot_before"], f"前:{row['obs_before'] or 'before'}"))
            if row["screenshot_after"]:
                shot_parts.append(_md_link(row["screenshot_after"], f"后:{row['obs_after'] or 'after'}"))
            if shot_parts:
                shot_cell = " / ".join(shot_parts)
            else:
                oid = row["obs_after"] or row["obs_before"] or "—"
                shot_cell = f"`{_esc(oid)}`（{_esc(row['screenshot_status'])}）"
            out.append(
                f"| {idx} | `{_esc(row['step'] or row['kind'])}` | `{_esc(row['action'])}` `{_esc(row['target'])}` "
                f"| `{_esc(row['bucket'])}`{_esc(row['outcome_suffix'])} | {shot_cell} | {_esc(row['reason'])} |"
            )
    if m.get("invariant_violations"):
        out += ["", "## 产品不变量违背", "", "| 规则 | 判定 | 归属 | 观测 | 说明 |", "|---|---|---|---|---|"]
        for iv in m["invariant_violations"]:
            obs_pair = f"{iv['obs_before']} → {iv['obs_after']}" if iv["obs_before"] and iv["obs_after"] else (iv["obs_after"] or iv["obs_before"] or "—")
            out.append(
                f"| `{_esc(iv['rule_id'])}` | `{_esc(iv['severity'])}` | `{_esc(iv['attribution'] or '—')}` "
                f"| `{_esc(obs_pair)}` | {_esc(iv['summary'])} |"
            )
    if m["ui_alerts"]:
        out += ["", "## 页面内异常提示（产品问题候选）", "", "| 观测 | 提示文字 | 截图 |", "|---|---|---|"]
        for u in m["ui_alerts"]:
            sc = _md_link(u["screenshot"], "screen.png") if u["screenshot"] else "无图"
            out.append(f"| `{_esc(u['obs'])}` | {_esc('；'.join(u['texts']))} | {sc} |")
    if m["metrics"] and isinstance(m["metrics"].get("corrupt_observations"), int) and m["metrics"]["corrupt_observations"] > 0:
        out += ["", f"- 跳过损坏观测：`{m['metrics']['corrupt_observations']}` 个"]
    out += ["", "原始证据：`events.jsonl`、`steps.jsonl`、`obs/*/` 与同目录 `report.html`（离线单文件报告，严禁上传 GitHub 或混入 report-for-human@v2.1.0）。", ""]
    return "\n".join(out)
