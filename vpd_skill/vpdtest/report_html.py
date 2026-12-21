"""单文件离线 HTML 报告渲染器（纯内联 CSS/JS，零外部 CDN 依赖）。

设计边界：
- 仅读取已落盘的 run / diagnostic（及后续 suite / explore / session）记录与本地截图，不重新判定结论。
- 关键结论依据截图（verdict_evidence）在文件存在且不超过上限时内联为 base64 data URI，单文件拷贝也可离线查看。
- 顶部与页脚醒目标注「含本地截图，严禁上传 GitHub」。
"""
from __future__ import annotations

import base64
import html
import json
from pathlib import Path, PurePosixPath
import re
from typing import Optional

from .evidence import safe_rel_evidence_path
from .verdict import LABEL as VERDICT_LABEL

_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_SUITE_SHOT_RE = re.compile(r"^run-[^/]+/obs/obs-[0-9]{4,}/[^/]+\.(?:png|jpe?g|webp)$", re.IGNORECASE)

MAX_INLINE_IMAGE_BYTES = 4 * 1024 * 1024  # 4 MiB safeguard per conclusive screenshot

_TONE = {
    "passed": "ok",
    "pass": "ok",
    "failed": "danger",
    "fail": "danger",
    "error": "danger",
    "blocked": "warn",
    "pending": "muted",
    "not_applicable": "muted",
    "alert": "warn",
}

_CSS = """
:root {
  --bg: #f6f8fa; --surface: #ffffff; --surface-2: #f1f5f9; --border: #d8dee4;
  --text: #1f2328; --muted: #59636e; --accent: #0969da;
  --ok: #1a7f37; --ok-bg: #dafbe1; --warn: #9a6700; --warn-bg: #fff8c5;
  --danger: #cf222e; --danger-bg: #ffebe9; --muted-bg: #eaeef2;
  --shadow: 0 1px 3px rgba(31,35,40,.08);
}
[data-theme="dark"] {
  --bg: #0d1117; --surface: #161b22; --surface-2: #21262d; --border: #30363d;
  --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff;
  --ok: #3fb950; --ok-bg: #12261e; --warn: #d29922; --warn-bg: #2e2412;
  --danger: #f85149; --danger-bg: #31171a; --muted-bg: #21262d;
  --shadow: 0 1px 4px rgba(0,0,0,.35);
}
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
       background: var(--bg); color: var(--text); line-height: 1.5; font-size: 14px; }
.topbar { position: sticky; top: 0; z-index: 20; background: var(--surface); border-bottom: 1px solid var(--border);
          padding: 12px 20px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
          box-shadow: var(--shadow); }
.topbar-title { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.topbar h1 { margin: 0; font-size: 17px; font-weight: 650; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
.badge { display: inline-flex; align-items: center; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; }
.badge.ok { background: var(--ok-bg); color: var(--ok); }
.badge.warn { background: var(--warn-bg); color: var(--warn); }
.badge.danger { background: var(--danger-bg); color: var(--danger); }
.badge.muted { background: var(--muted-bg); color: var(--muted); }
.btn { background: var(--surface-2); color: var(--text); border: 1px solid var(--border); border-radius: 6px;
       padding: 5px 11px; cursor: pointer; font-size: 12px; }
.btn:hover { border-color: var(--accent); }
.wrap { max-width: 1240px; margin: 0 auto; padding: 18px 20px 44px; }
.notice { background: var(--warn-bg); color: var(--warn); border: 1px solid var(--border); border-radius: 8px;
          padding: 10px 14px; margin-bottom: 16px; font-size: 13px; }
.alert-box { background: var(--danger-bg); color: var(--danger); border: 1px solid var(--danger); border-radius: 8px;
             padding: 10px 14px; margin-bottom: 14px; font-weight: 600; }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 18px; }
.kpi { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 14px; box-shadow: var(--shadow); }
.kpi-label { font-size: 12px; color: var(--muted); margin-bottom: 4px; }
.kpi-val { font-size: 20px; font-weight: 700; }
.kpi-sub { font-size: 12px; color: var(--muted); margin-top: 4px; word-break: break-word; }
.section { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 16px;
           margin-bottom: 16px; box-shadow: var(--shadow); }
.section h2 { margin: 0 0 12px; font-size: 15px; border-bottom: 1px solid var(--border); padding-bottom: 8px; }
.gallery { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 14px; }
.ev-card { border: 1px solid var(--border); border-radius: 8px; background: var(--surface-2); overflow: hidden;
           display: flex; flex-direction: column; }
.ev-head { padding: 8px 10px; display: flex; justify-content: space-between; align-items: center; gap: 8px;
           border-bottom: 1px solid var(--border); background: var(--surface); }
.ev-img-wrap { background: #11161d; min-height: 180px; max-height: 360px; display: flex; align-items: center;
               justify-content: center; overflow: hidden; cursor: zoom-in; }
.ev-img-wrap img { max-width: 100%; max-height: 360px; object-fit: contain; display: block; }
.ev-placeholder { padding: 18px 14px; text-align: center; color: var(--muted); font-size: 12px; background: var(--surface-2);
                  min-height: 120px; display: flex; flex-direction: column; justify-content: center; gap: 6px; }
.ev-body { padding: 10px; font-size: 12px; display: flex; flex-direction: column; gap: 4px; }
.tbl-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { border-bottom: 1px solid var(--border); padding: 7px 9px; text-align: left; vertical-align: top; }
th { background: var(--surface-2); font-weight: 600; white-space: nowrap; }
code { background: var(--surface-2); padding: 1px 5px; border-radius: 4px; font-size: 12px; }
.meta-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 8px 18px; font-size: 13px; }
.meta-row span { color: var(--muted); margin-right: 6px; }
.footer { margin-top: 22px; text-align: center; color: var(--muted); font-size: 12px; }
.lightbox { display: none; position: fixed; inset: 0; z-index: 99; background: rgba(0,0,0,.85);
            align-items: center; justify-content: center; padding: 20px; }
.lightbox.open { display: flex; }
.lightbox img { max-width: 95vw; max-height: 92vh; border-radius: 6px; box-shadow: 0 8px 32px rgba(0,0,0,.6); }
@media print { .topbar .btn, .lightbox { display: none !important; } body { background: #fff; } }
"""

_JS = """
(function() {
  var btn = document.getElementById('theme-toggle');
  if (btn) {
    btn.addEventListener('click', function() {
      var cur = document.documentElement.getAttribute('data-theme') || 'light';
      document.documentElement.setAttribute('data-theme', cur === 'dark' ? 'light' : 'dark');
    });
  }
  var lb = document.getElementById('lightbox');
  var lbImg = document.getElementById('lightbox-img');
  if (lb && lbImg) {
    document.querySelectorAll('[data-zoom-src]').forEach(function(el) {
      el.addEventListener('click', function() {
        lbImg.src = el.getAttribute('data-zoom-src');
        lb.classList.add('open');
      });
    });
    lb.addEventListener('click', function() { lb.classList.remove('open'); lbImg.src = ''; });
    document.addEventListener('keydown', function(e) { if (e.key === 'Escape') { lb.classList.remove('open'); lbImg.src = ''; } });
  }
})();
"""


def _h(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _badge(text: str, tone: str = "muted") -> str:
    cls = _TONE.get(tone, tone if tone in ("ok", "warn", "danger", "muted") else "muted")
    return f'<span class="badge {cls}">{_h(text)}</span>'


def _image_src(rel_path: Optional[str], base_dir: Optional[Path]) -> tuple[Optional[str], bool]:
    """Return (img_src, is_inlined). Inline local PNG/JPG/WEBP when under MAX_INLINE_IMAGE_BYTES."""
    if not rel_path or not isinstance(rel_path, str):
        return None, False
    norm = rel_path.replace("\\", "/")
    if base_dir is not None:
        base = Path(base_dir)
        allowed_root = base
        inner = norm
        if base.name.lower().startswith("suite-") and norm.lower().startswith("../run-"):
            allowed_root = base.parent
            inner = norm[3:]
            if not _SUITE_SHOT_RE.fullmatch(inner):
                return None, False
        mime = _IMAGE_MIME.get(PurePosixPath(inner).suffix.lower())
        if not mime:
            return None, False
        try:
            full = safe_rel_evidence_path(allowed_root, inner)
        except (OSError, ValueError):
            return None, False
        try:
            if full.is_file():
                size = full.stat().st_size
                if 0 < size <= MAX_INLINE_IMAGE_BYTES:
                    raw = full.read_bytes()
                    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}", True
        except OSError:
            return None, False
    return norm, False


def render_evidence_gallery(entries: list[dict], base_dir: Optional[Path] = None) -> str:
    if not entries:
        return '<p class="mono">本次运行未收集到结论依据截图记录。</p>'
    cards = []
    for e in entries:
        role = e.get("role") or "evidence"
        res = e.get("result") or e.get("verdict") or "pending"
        oid = e.get("obs_id") or "—"
        status = e.get("screenshot_status") or "unavailable"
        rel = e.get("screenshot")
        src, inlined = _image_src(rel, base_dir) if status == "ok" and rel else (None, False)
        if src:
            media = (
                f'<div class="ev-img-wrap" data-zoom-src="{_h(src)}" title="点击放大查看">'
                f'<img src="{_h(src)}" alt="{_h(role)} {_h(oid)}"></div>'
            )
        else:
            cover = e.get("screen_cover") or {}
            cover_txt = f" · 整屏诊断：{cover.get('matched') or cover.get('screen_tree')}" if cover else ""
            media = (
                '<div class="ev-placeholder">'
                f'<strong>无可用截图（{_h(status)}）</strong>'
                f'<span>{_h(e.get("screenshot_reason") or "未捕获截图")}{_h(cover_txt)}</span>'
                '</div>'
            )
        meta_bits = [f"观测：<code>{_h(oid)}</code>"]
        if e.get("state"):
            meta_bits.append(f"页面：<code>{_h(e['state'])}</code>")
        if e.get("foreground"):
            meta_bits.append(f"前台：<code>{_h(e['foreground'])}</code>")
        if e.get("sha256"):
            meta_bits.append(f"SHA256：<code>{_h(e['sha256'])}</code>")
        if rel:
            mode_note = "已内联" if inlined else "相对路径"
            meta_bits.append(f"文件：<code>{_h(rel)}</code>（{mode_note}）")
        warn_html = ""
        raw_skipped = e.get("corrupt_observations_skipped")
        skipped_list = [str(x) for x in raw_skipped] if isinstance(raw_skipped, (list, tuple)) else []
        if e.get("fallback_from_corrupt") or skipped_list:
            skipped = ", ".join(skipped_list)
            warn_html = (
                f'<div>{_badge("已从损坏观测回退", "warn")} '
                f'<span class="mono">跳过不可读观测：{ _h(skipped or "未知") }</span></div>'
            )
        reason_html = f'<div><strong>依据说明：</strong>{_h(e.get("reason"))}</div>' if e.get("reason") else ""
        cards.append(
            '<div class="ev-card">'
            f'<div class="ev-head"><code class="mono">{_h(role)}</code>{_badge(str(res), str(res))}</div>'
            f'{media}'
            f'<div class="ev-body">{warn_html}{reason_html}<div>{" · ".join(meta_bits)}</div></div>'
            '</div>'
        )
    return f'<div class="gallery">{"".join(cards)}</div>'


def render_html_shell(
    *,
    title: str,
    subtitle: str,
    verdict_text: str,
    verdict_tone: str,
    kpis: list[tuple[str, str, str]],
    body_sections: list[str],
    alerts: Optional[list[str]] = None,
    footer_note: str = "",
) -> str:
    kpi_html = "".join(
        '<div class="kpi">'
        f'<div class="kpi-label">{_h(label)}</div>'
        f'<div class="kpi-val">{_h(val)}</div>'
        f'<div class="kpi-sub">{_h(sub)}</div>'
        '</div>'
        for label, val, sub in kpis
    )
    alert_html = "".join(f'<div class="alert-box">{_h(a)}</div>' for a in (alerts or []))
    return (
        '<!DOCTYPE html><html lang="zh-CN" data-theme="light"><head>'
        '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{_h(title)}</title><style>{_CSS}</style></head><body>'
        '<header class="topbar">'
        f'<div class="topbar-title">{_badge(verdict_text, verdict_tone)}<h1>{_h(title)}</h1>'
        f'<span class="mono" style="color:var(--muted)">{_h(subtitle)}</span></div>'
        '<button type="button" class="btn" id="theme-toggle">深浅色切换</button>'
        '</header>'
        '<main class="wrap">'
        '<div class="notice"><strong>本地留存红线：</strong>本报告含真机截图与运行证据，仅供工作机本机查阅与归档，<strong>严禁</strong>上传至 GitHub Issue / PR 或公网仓库。</div>'
        f'{alert_html}'
        f'<section class="kpis">{kpi_html}</section>'
        f'{"".join(body_sections)}'
        f'<footer class="footer">{_h(footer_note or "vpdtest 离线单文件报告 · 零外部资源依赖")}</footer>'
        '</main>'
        '<div class="lightbox" id="lightbox"><img id="lightbox-img" alt="放大预览"></div>'
        f'<script>{_JS}</script></body></html>'
    )


def _format_keep_awake(ka: Optional[dict]) -> str:
    if not isinstance(ka, dict) or not ka:
        return "未启用"
    st = ka.get("status")
    eff = ka.get("effective_ms")
    if st in ("applied", "already_sufficient") and isinstance(eff, int):
        return f"{st}（{eff // 60000} min / {eff} ms）"
    return f"{st}（{ka.get('reason') or ka.get('error') or '—'}）"


def _flatten_steps_for_html(steps: list, phase: str, parent: Optional[str] = None):
    for s in steps or []:
        if not isinstance(s, dict):
            continue
        yield s, phase, parent
        yield from _flatten_steps_for_html(s.get("sub_steps") or [], phase, s.get("step_id"))


def render_run_html(run: dict, run_dir: Optional[Path] = None) -> str:
    """Render a standalone offline HTML5 report for a single regression run."""
    v = run.get("verdict") or {}
    c = run.get("case") or {}
    metrics = run.get("metrics") or {}
    ev_list = run.get("verdict_evidence") or []
    ka = run.get("keep_awake")
    verdict_kind = v.get("verdict") or "pending"
    verdict_label = v.get("label") or VERDICT_LABEL.get(verdict_kind, verdict_kind)

    cov = v.get("coverage") or {}
    verified_n = len(cov.get("verified") or [])
    total_req = len(cov.get("assertions") or [])
    shots_ok = sum(1 for e in ev_list if e.get("screenshot_status") == "ok")
    total_ms = metrics.get("total_ms")
    dur_text = f"{total_ms / 1000:.2f}s" if isinstance(total_ms, (int, float)) else "—"

    kpis = [
        ("执行结论", f"{verdict_label} ({verdict_kind})",
         f"产品结论：{v.get('product_verdict') or '—'} · 归属：{v.get('attribution_label') or '无'}"),
        ("结论截图依据", f"{shots_ok} / {len(ev_list)} 张就绪",
         f"总观测 {metrics.get('obs_count', 0)} 次 · 扣留 {(metrics.get('screenshots') or {}).get('withheld', 0)} · 失败 {(metrics.get('screenshots') or {}).get('error', 0)}"),
        ("断言验证覆盖", f"{verified_n} / {total_req} 已验证",
         f"动作数 {run.get('actions', 0)} · 重试 {metrics.get('retries', 0)} · 恢复 {metrics.get('recoveries', 0)}"),
        ("耗时与息屏保活", dur_text,
         f"息屏保活：{_format_keep_awake(ka)}"),
    ]

    alerts = [
        f"需要人工接管（{al.get('kind')} / {al.get('trigger')}）：{al.get('action_required')}"
        for al in (v.get("alerts") or [])
    ]

    sections: list[str] = []

    # 1. Conclusive screenshot evidence gallery
    sections.append(
        '<section class="section">'
        '<h2>1. 结论依据截图（Success / Failed / Error / Blocked / Pending）</h2>'
        f'{render_evidence_gallery(ev_list, run_dir)}'
        '</section>'
    )

    # 2. Findings & metadata
    meta_rows = [
        ("运行 ID", run.get("run_id")),
        ("验证级别", "离线回放（替身设备）" if run.get("validation_level") == "offline_replay" else "真机"),
        ("设备", f"{(run.get('device') or {}).get('model')} / {(run.get('device') or {}).get('os')} ({run.get('device_spec')})"),
        ("被测 APP", f"{(run.get('app') or {}).get('bundle')} {(run.get('app') or {}).get('version') or ''}"),
        ("用例版本", f"v{c.get('version')} · hash {c.get('hash')}"),
        ("息屏保活", _format_keep_awake(ka)),
        ("时间窗口", f"{run.get('started') or '—'} → {run.get('finished') or '—'}"),
        ("策略 / Overlay", f"{(run.get('policy') or {}).get('version')} / v{(run.get('overlay') or {}).get('version')}"),
    ]
    meta_html = '<div class="meta-grid">' + "".join(
        f'<div class="meta-row"><span>{_h(k)}：</span><code>{_h(val)}</code></div>' for k, val in meta_rows
    ) + '</div>'

    finding_rows = []
    for f in (v.get("findings") or []):
        if f.get("result") == "not_verified":
            continue
        finding_rows.append(
            f'<tr><td>{_badge(str(f.get("result")), str(f.get("result")))}</td>'
            f'<td><code>{_h(f.get("step") or f.get("id") or f.get("kind"))}</code></td>'
            f'<td>{_h(f.get("attribution") or "—")}</td>'
            f'<td>{_h(f.get("reason") or "")}</td></tr>'
        )
    findings_tbl = (
        '<div class="tbl-wrap" style="margin-top:12px"><table><thead><tr>'
        '<th>结果</th><th>定位项</th><th>归属</th><th>说明</th>'
        f'</tr></thead><tbody>{"".join(finding_rows)}</tbody></table></div>'
        if finding_rows else '<p style="margin-top:10px;color:var(--muted)">无附加异常发现。</p>'
    )
    sections.append(f'<section class="section"><h2>2. 运行上下文与判定发现</h2>{meta_html}{findings_tbl}</section>')

    # 3. Assertions table
    a_rows = []
    for a in run.get("assertions") or []:
        ev = a.get("evidence") or {}
        a_rows.append(
            f'<tr><td><code>{_h(a.get("id"))}</code>{_h("（建议）" if a.get("advisory") else "")}</td>'
            f'<td>{_badge(str(a.get("result")), str(a.get("result")))}</td>'
            f'<td>{_h("已验证" if a.get("verified") is True else "未验证")}</td>'
            f'<td><code>{_h(ev.get("obs") or "—")}</code></td>'
            f'<td>{_h(a.get("desc") or "")} · {_h(a.get("reason") or "")}</td></tr>'
        )
    if a_rows:
        sections.append(
            '<section class="section"><h2>3. 断言详情</h2><div class="tbl-wrap"><table><thead><tr>'
            '<th>断言</th><th>结果</th><th>覆盖</th><th>观测</th><th>描述与说明</th>'
            f'</tr></thead><tbody>{"".join(a_rows)}</tbody></table></div></section>'
        )

    # 4. Capability preconditions & Steps
    cap_rows = []
    for cap in run.get("capability_preconditions") or []:
        cap_rows.append(
            f'<tr><td><code>{_h(cap.get("step_id"))}</code></td><td><code>{_h(cap.get("capability"))}</code></td>'
            f'<td>{_badge(str(cap.get("outcome")), "ok" if str(cap.get("outcome")).startswith("passed") else "warn")}</td>'
            f'<td><code>{_h(cap.get("capability_status"))}</code></td>'
            f'<td><code>{_h(cap.get("final_obs") or cap.get("terminal_obs") or "—")}</code></td>'
            f'<td>{_h(cap.get("reason") or "")}</td></tr>'
        )
    if cap_rows:
        sections.append(
            '<section class="section"><h2>4. 前置原子能力</h2><div class="tbl-wrap"><table><thead><tr>'
            '<th>步骤</th><th>能力</th><th>结果</th><th>状态</th><th>观测</th><th>说明</th>'
            f'</tr></thead><tbody>{"".join(cap_rows)}</tbody></table></div></section>'
        )

    step_rows = []
    for s, phase, parent in list(_flatten_steps_for_html(run.get("steps") or [], "执行")) + list(
            _flatten_steps_for_html(run.get("cleanup") or [], "清理")):
        out_val = str(s.get("outcome") or "")
        tone = "ok" if out_val.startswith("passed") else ("danger" if out_val in ("error", "fail_candidate") else "warn")
        step_rows.append(
            f'<tr><td><code>{_h(s.get("step_id"))}</code></td>'
            f'<td>{_h(phase)} / <code>{_h(parent or "—")}</code></td>'
            f'<td><code>{_h(s.get("action"))}</code></td>'
            f'<td>{_badge(out_val, tone)}</td>'
            f'<td>{len(s.get("attempts") or [])}</td>'
            f'<td><code>{_h(s.get("final_obs") or "—")}</code></td>'
            f'<td>{_h(s.get("reason") or "")}</td></tr>'
        )
    if step_rows:
        sections.append(
            '<section class="section"><h2>5. 执行与清理步骤</h2><div class="tbl-wrap"><table><thead><tr>'
            '<th>步骤</th><th>阶段/父级</th><th>动作</th><th>结果</th><th>尝试</th><th>终态观测</th><th>说明</th>'
            f'</tr></thead><tbody>{"".join(step_rows)}</tbody></table></div></section>'
        )

    # 5. Lightweight observability metrics
    if metrics:
        phase_ms = metrics.get("phase_ms") or {}
        phase_txt = " · ".join(f"{k}={val}ms" for k, val in phase_ms.items()) or "—"
        sections.append(
            '<section class="section"><h2>6. 轻量维测摘要（供后续 Console 消费）</h2>'
            f'<p class="mono">阶段耗时：{ _h(phase_txt) }</p>'
            f'<p class="mono">截图统计：{ _h(json.dumps(metrics.get("screenshots") or {}, ensure_ascii=False)) } · '
            f'树统计：{ _h(json.dumps(metrics.get("trees") or {}, ensure_ascii=False)) } · '
            f'下发={metrics.get("dispatches", 0)} · 重试={metrics.get("retries", 0)} · 恢复={metrics.get("recoveries", 0)} · 页面告警={metrics.get("ui_alerts", 0)}</p>'
            '</section>'
        )

    return render_html_shell(
        title=f"回归报告：{c.get('id') or 'unknown'} {c.get('title') or ''}".strip(),
        subtitle=f"run_id={run.get('run_id')}",
        verdict_text=f"{verdict_label}",
        verdict_tone=verdict_kind,
        kpis=kpis,
        body_sections=sections,
        alerts=alerts,
        footer_note=f"vpdtest {run.get('skill_version') or ''} · 离线单文件回归报告 · 原始证据见同目录 run.json / events.jsonl / obs/",
    )


def render_diagnostic_html(record: dict, run_dir: Optional[Path] = None) -> str:
    """Render a fallback offline HTML report when a run aborts via uncaught exception / interrupt."""
    state = record.get("state") or "tool_error"
    last_ev = record.get("last_evidence")
    ev_list = [
        {
            "role": f"diagnostic:{record.get('phase') or 'unknown'}",
            "result": "error",
            "verdict": "error",
            **(last_ev if isinstance(last_ev, dict) else {
                "obs_id": None, "screenshot": None, "screenshot_status": "unavailable",
                "screenshot_reason": "异常中断前尚未产生观测截图",
            }),
            "reason": f"{record.get('error_type')} @ phase={record.get('phase')} step={record.get('step')}",
        }
    ]
    kpis = [
        ("诊断状态", state, f"异常类型：{record.get('error_type')}"),
        ("中断阶段", str(record.get("phase") or "—"), f"步骤：{record.get('step') or '—'}"),
        ("安全快照", str((record.get("safety") or {}).get("safety_hold")),
         f"motion_armed={(record.get('safety') or {}).get('motion_armed')}"),
        ("最后观测截图", str((last_ev or {}).get("obs_id") or "无"),
         f"状态：{(last_ev or {}).get('screenshot_status') or 'unavailable'}"),
    ]
    sections = [
        '<section class="section"><h2>1. 异常中断前最新截图依据</h2>'
        f'{render_evidence_gallery(ev_list, run_dir)}</section>',
        '<section class="section"><h2>2. 原始诊断记录</h2>'
        f'<pre class="mono" style="white-space:pre-wrap">{_h(json.dumps(record, ensure_ascii=False, indent=2))}</pre></section>',
    ]
    return render_html_shell(
        title=f"异常诊断报告：{record.get('run_id')}",
        subtitle=f"phase={record.get('phase')} · {record.get('error_type')}",
        verdict_text="执行异常（中断）",
        verdict_tone="error",
        kpis=kpis,
        body_sections=sections,
        footer_note="vpdtest 异常诊断兜底报告 · 详见 run_diagnostic.json",
    )


def render_exploration_html(exp: dict, run_dir: Optional[Path] = None) -> str:
    """Render a standalone offline HTML5 report for an exploration run."""
    v = exp.get("verdict") if isinstance(exp.get("verdict"), dict) else {}
    vkind = v.get("verdict") or "passed"
    vlabel = v.get("label") or VERDICT_LABEL.get(vkind, vkind)
    cov = exp.get("coverage") or {}
    ev_list = exp.get("verdict_evidence") or []
    metrics = exp.get("metrics") or {}
    shots_ok = sum(1 for e in ev_list if e.get("screenshot_status") == "ok")
    dur_ms = metrics.get("total_ms")
    dur_txt = f"{dur_ms / 1000:.2f}s" if isinstance(dur_ms, (int, float)) else "—"

    kpis = [
        ("探索结论", f"{vlabel} ({vkind})", f"退出原因：{(exp.get('exit') or {}).get('reason') or '—'}"),
        ("结论截图依据", f"{shots_ok} / {len(ev_list)} 张就绪",
         f"总观测 {metrics.get('obs_count', 0)} 次 · 异常 {len(exp.get('anomalies') or [])} 条"),
        ("状态覆盖", f"{len(cov.get('visited_declared') or [])} / {len(cov.get('declared') or [])} 已知态",
         f"迁移 {len(exp.get('transitions') or [])} 条 · 未声明页 {len(cov.get('unknown_states') or [])} 个"),
        ("耗时与息屏保活", dur_txt, f"息屏保活：{_format_keep_awake(exp.get('keep_awake'))}"),
    ]
    alerts = ([f"人工接管（{(exp.get('exit') or {}).get('source_step')}）：{exp['action_required']}"]
              if exp.get("action_required") else [])

    sections = [
        '<section class="section"><h2>1. 探索结论依据截图（成功 / 异常 / 阻塞 / 未声明页）</h2>'
        f'{render_evidence_gallery(ev_list, run_dir)}</section>',
    ]
    t_rows = []
    for t in exp.get("transitions") or []:
        t_rows.append(
            f'<tr><td><code>{_h(t.get("id"))}</code></td><td><code>{_h(t.get("from"))}</code></td>'
            f'<td>点击「{_h(t.get("label"))}」</td>'
            f'<td><code>{_h(t.get("to"))}</code>{_h("" if t.get("to_declared") else "（未声明）")}</td>'
            f'<td><code>{_h(t.get("obs_before"))}</code> → <code>{_h(t.get("obs_after"))}</code></td></tr>'
        )
    sections.append(
        '<section class="section"><h2>2. 状态迁移与覆盖</h2>'
        f'<p>目标：<strong>{_h(exp.get("goal") or "（未填写）")}</strong> · 起点：<code>{_h(exp.get("start"))}</code> · '
        f'动作 {exp.get("actions", 0)}/{exp.get("budget", 0)}</p>'
        + ('<div class="tbl-wrap"><table><thead><tr><th>ID</th><th>从</th><th>动作</th><th>到</th><th>前后观测</th></tr></thead>'
           f'<tbody>{"".join(t_rows)}</tbody></table></div>' if t_rows else '<p class="mono">本次探索无已验证迁移。</p>')
        + '</section>'
    )
    anoms = exp.get("anomalies") or []
    anom_html = "".join(f"<li>{_h(a)}</li>" for a in anoms) if anoms else "<li>无</li>"
    sections.append(f'<section class="section"><h2>3. 异常候选与跳过统计</h2><ul>{anom_html}</ul>'
                    f'<p class="mono">被策略跳过 {len(exp.get("skipped") or [])} 项 · '
                    f'受控运动入口 {len(cov.get("supervised_entries") or [])} 项</p></section>')
    return render_html_shell(
        title=f"探索报告：{exp.get('run_id')}",
        subtitle=f"app={exp.get('app')} · start={exp.get('start')}",
        verdict_text=vlabel,
        verdict_tone=vkind,
        kpis=kpis,
        body_sections=sections,
        alerts=alerts,
        footer_note="vpdtest 探索离线单文件报告 · 原始证据见同目录 exploration.json / events.jsonl / obs/",
    )


def render_suite_html(summary: dict, suite_dir: Optional[Path] = None) -> str:
    """Render a standalone offline HTML5 report for a suite execution."""
    counts = summary.get("counts") or {}
    ev_list = summary.get("verdict_evidence") or []
    metrics = summary.get("metrics") or {}
    deferred = summary.get("deferred_handovers") or []
    halted_devs = summary.get("halted_devices") or []
    suite_ar = summary.get("suite_action_required") or {}
    total_cases = len(summary.get("results") or []) + len(summary.get("not_run") or [])
    if counts.get("error"):
        overall, label = "error", "含执行错误"
    elif counts.get("failed"):
        overall, label = "failed", "含产品失败"
    elif counts.get("blocked") or not summary.get("completed", True):
        overall, label = "blocked", "部分设备熔断暂停" if (halted_devs and suite_ar.get("halt_scope") != "fatal_suite") else "含阻塞/暂停"
    elif counts.get("pending") or deferred:
        overall, label = "pending", "含延后人工核对项" if deferred else "含待确认"
    elif total_cases == 0:
        overall, label = "pending", "空套件（无用例）"
    else:
        overall, label = "passed", "全部通过"

    dur_ms = metrics.get("total_ms")
    dur_txt = f"{dur_ms / 1000:.2f}s" if isinstance(dur_ms, (int, float)) else "—"
    shots_ok = sum(1 for e in ev_list if e.get("screenshot_status") == "ok")

    kpis = [
        ("套件总评", label,
         f"通过 {counts.get('passed', 0)} · 失败 {counts.get('failed', 0)} · 错误 {counts.get('error', 0)} · 阻塞 {counts.get('blocked', 0)}"),
        ("执行进度", f"{len(summary.get('results') or [])} / {total_cases} 已跑",
         f"待确认 {counts.get('pending', 0)} · 不涉及 {counts.get('not_applicable', 0)} · 未执行 {counts.get('not_run', 0)}"),
        ("结论截图依据", f"{shots_ok} / {len(ev_list)} 张就绪",
         "每条已执行用例保留至少 1 张结论依据截图（或扣留诊断）"),
        ("总耗时与息屏保活", dur_txt,
         f"息屏保活：{_format_keep_awake(summary.get('keep_awake'))}"),
    ]
    alerts = []
    if summary.get("action_required"):
        alerts.append(f"套件提前暂停，需要人工接管：{summary['action_required']}")
    elif deferred:
        alerts.append(f"已延后 {len(deferred)} 条独立用例人工核对项（其余独立用例已继续执行）")

    case_rows = []
    for idx, row in enumerate(summary.get("results") or [], 1):
        rid = row.get("run_id") or ""
        v = str(row.get("verdict") or "pending")
        dms = (row.get("metrics") or {}).get("total_ms")
        dtxt = f"{dms / 1000:.2f}s" if isinstance(dms, (int, float)) else "—"
        f_txt = "；".join(str(f.get("reason") or f.get("result")) for f in (row.get("findings") or [])[:2]) or "—"
        sub_links = (f'<a href="../{_h(rid)}/report.html">HTML</a> / <a href="../{_h(rid)}/report.md">MD</a>'
                     if rid else "—")
        case_rows.append(
            f'<tr><td>{idx}</td><td><code>{_h(row.get("case"))}</code></td><td><code>{_h(row.get("device") or "—")}</code></td>'
            f'<td>{_badge(v, v)}</td><td>{_h(row.get("attribution") or "—")}</td><td>{dtxt}</td>'
            f'<td>{sub_links}</td><td>{_h(f_txt[:140])}</td></tr>'
        )

    sections = [
        '<section class="section"><h2>1. 用例执行总览</h2><div class="tbl-wrap"><table><thead><tr>'
        '<th>#</th><th>用例</th><th>设备</th><th>结论</th><th>归属</th><th>耗时</th><th>子报告</th><th>摘要发现</th>'
        f'</tr></thead><tbody>{"".join(case_rows)}</tbody></table></div></section>',
        '<section class="section"><h2>2. 逐例结论依据截图汇总</h2>'
        f'{render_evidence_gallery(ev_list, suite_dir)}</section>',
    ]
    next_sec = 3
    if deferred:
        drows = []
        for item in deferred:
            rid = item.get("run_id") or ""
            dv = str(item.get("verdict") or "pending")
            links = (f'<a href="../{_h(rid)}/report.html">HTML</a> / <a href="../{_h(rid)}/report.md">MD</a>'
                     if rid else "—")
            drows.append(
                f'<tr><td><code>{_h(item.get("case"))}</code></td><td><code>{_h(item.get("device") or "—")}</code></td>'
                f'<td><code>{_h(rid or "—")}</code></td><td>{_badge(dv, dv)}</td>'
                f'<td><code>{_h(item.get("reason_code") or "—")}</code></td>'
                f'<td>{_h(item.get("action_required") or "—")}</td><td>{links}</td></tr>'
            )
        sections.append(
            f'<section class="section"><h2>{next_sec}. 已延后人工核对项（未中止其余独立用例）</h2>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>用例</th><th>设备</th><th>run_id</th><th>结论</th><th>原因码</th><th>人工核对提示</th><th>子报告</th>'
            f'</tr></thead><tbody>{"".join(drows)}</tbody></table></div></section>'
        )
        next_sec += 1
    if halted_devs:
        hitems = "".join(
            f'<li>设备 <code>{_h(hd.get("device") or "—")}</code>：原因码 <code>{_h(hd.get("reason_code") or "—")}</code>'
            f'（触发 <code>{_h(hd.get("trigger_case") or "—")}</code> / <code>{_h(hd.get("trigger_run_id") or "—")}</code>）</li>'
            for hd in halted_devs
        )
        sections.append(f'<section class="section"><h2>{next_sec}. 已熔断设备</h2><ul>{hitems}</ul></section>')
        next_sec += 1
    if summary.get("not_run"):
        nr = "".join(f'<li><code>{_h(x.get("case"))}</code>（设备 <code>{_h(x.get("device") or "—")}</code>）</li>'
                     for x in summary["not_run"])
        sections.append(f'<section class="section"><h2>{next_sec}. 未执行用例（因人工接管/熔断暂停）</h2><ul>{nr}</ul></section>')
    return render_html_shell(
        title=f"用例集回归报告：{summary.get('suite')}",
        subtitle=f"suite_run={summary.get('suite_run')}",
        verdict_text=label,
        verdict_tone=overall,
        kpis=kpis,
        body_sections=sections,
        alerts=alerts,
        footer_note="vpdtest 用例集离线单文件报告 · 原始证据见 suite_summary.json 及各子 run 目录",
    )


def render_session_html(summary: dict, session_dir: Optional[Path] = None) -> str:
    """Render a standalone offline HTML5 report for an interactive observe/act exploration session."""
    ident = summary.get("identity") or {}
    counts = summary.get("counts") or {}
    ev_list = summary.get("verdict_evidence") or []
    metrics = summary.get("metrics") or {}
    vkind = summary.get("verdict") or "passed"
    vlabel = summary.get("label") or VERDICT_LABEL.get(vkind, vkind)
    shots_ok = sum(1 for e in ev_list if e.get("screenshot_status") == "ok")

    kpis = [
        ("会话结论", f"{vlabel} ({vkind})",
         f"APP：{ident.get('app') or '—'} · 设备：{ident.get('device') or '—'}"),
        ("四态动作统计", f"通过 {counts.get('passed', 0)} · 失败 {counts.get('failed', 0)}",
         f"阻塞 {counts.get('blocked', 0)} · 错误 {counts.get('error', 0)} · 观测 {counts.get('observe', 0)}"),
        ("结论截图依据", f"{shots_ok} / {len(ev_list)} 张就绪",
         f"总观测 {metrics.get('obs_count', 0)} 次 · 页面告警 {len(summary.get('ui_alerts') or [])} 条"),
        ("物理动作数", str(metrics.get("actions", 0)),
         f"验证级别：{ident.get('validation_level') or '—'}"),
    ]

    trail_rows = []
    for idx, row in enumerate(summary.get("trail") or [], 1):
        if row.get("kind") == "observe":
            trail_rows.append(
                f'<tr><td>{idx}</td><td><code>observe</code></td><td>{_h(row.get("label") or "observe")}</td>'
                f'<td>{_badge("observe", "muted")}</td><td><code>{_h(row.get("obs"))}</code> ({_h(row.get("state") or "—")})</td>'
                f'<td>{_h(row.get("screenshot_status") or "—")}</td></tr>'
            )
        else:
            b = str(row.get("bucket") or "pending")
            outcome_val = row.get("outcome")
            kind_val = row.get("kind")
            badge_txt = f"{b} ({outcome_val})" if outcome_val is not None else (
                f"{b} ({kind_val})" if kind_val and kind_val != b else b
            )
            tgt = row.get("select") or row.get("target") or row.get("point") or ""
            obs_pair = row.get("obs") or [None, None]
            trail_rows.append(
                f'<tr><td>{idx}</td><td><code>{_h(row.get("step") or kind_val)}</code></td>'
                f'<td><code>{_h(row.get("action"))}</code> <code>{_h(tgt)}</code></td>'
                f'<td>{_badge(badge_txt, b)}</td>'
                f'<td><code>{_h(obs_pair[0] or "—")}</code> → <code>{_h(obs_pair[1] or "—")}</code></td>'
                f'<td>{_h(row.get("reason") or "—")}</td></tr>'
            )

    goal_html = f'<p><strong>探索目标：</strong>{_h(summary["goal"])}</p>' if summary.get("goal") else ""
    sections = [
        '<section class="section"><h2>1. 探索会话结论依据截图</h2>'
        f'{goal_html}{render_evidence_gallery(ev_list, session_dir)}</section>',
        '<section class="section"><h2>2. 完整探索轨迹</h2><div class="tbl-wrap"><table><thead><tr>'
        '<th>#</th><th>步骤</th><th>动作与目标</th><th>四态结果</th><th>前后观测</th><th>说明</th>'
        f'</tr></thead><tbody>{"".join(trail_rows)}</tbody></table></div></section>',
    ]
    return render_html_shell(
        title=f"探索会话报告：{summary.get('session')}",
        subtitle=f"app={ident.get('app')} · device={ident.get('device')}",
        verdict_text=vlabel,
        verdict_tone=vkind,
        kpis=kpis,
        body_sections=sections,
        footer_note="vpdtest 交互探索离线单文件报告 · 原始证据见同目录 events.jsonl / steps.jsonl / obs/",
    )

