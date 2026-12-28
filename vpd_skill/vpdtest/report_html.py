"""单文件离线 HTML 报告渲染器（纯内联 CSS/JS，零外部 CDN 依赖）。

设计边界：
- 仅消费 report_model 的只读视图数据与本地关键点截图，不重新判定结论。
- 关键结论依据截图（verdict_evidence）在文件存在且不超过上限时内联为 base64 data URI，单文件拷贝也可离线查看。
- 顶部与页脚醒目标注「含本地截图，严禁上传 GitHub 或混入 report-for-human@v2.1.0」。
"""
from __future__ import annotations

import base64
import html
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any, Optional

try:
    import cv2
    import numpy as np
except Exception:  # pragma: no cover - optional fallback
    cv2 = None
    np = None

from .evidence import safe_rel_evidence_path
from .report_model import (
    EvidenceItem,
    LOCAL_RETENTION_MESSAGE,
    LOCAL_RETENTION_TITLE,
    build_diagnostic_model,
    build_exploration_model,
    build_run_model,
    build_session_model,
    build_suite_model,
    clean_str,
    compact_json,
    group_evidence_items,
    safe_rel_href,
    safe_sibling_report_href,
    safe_suite_child_report_href,
)

_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
_SUITE_SHOT_RE = re.compile(r"^run-[^/]+/obs/obs-[0-9]{4,}/[^/]+\.(?:png|jpe?g|webp)$", re.IGNORECASE)
_NESTED_SUITE_SHOT_RE = re.compile(
    r"^cases/[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}/obs/obs-[0-9]{4,}/[^/]+\.(?:png|jpe?g|webp)$",
    re.IGNORECASE,
)

MAX_INLINE_IMAGE_BYTES = 4 * 1024 * 1024  # 4 MiB safeguard per conclusive screenshot
INLINE_COMPRESS_MIN_BYTES = 120 * 1024  # keep small/synthetic PNGs untouched as lossless PNG
INLINE_MAX_EDGE_PX = 960
INLINE_JPEG_QUALITY = 78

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
    "critical": "danger",
    "warn": "warn",
    "info": "info",
}

_CSS = """
:root {
  --bg: #f6f8fa; --surface: #ffffff; --surface-2: #f1f5f9; --border: #d8dee4;
  --text: #1f2328; --muted: #59636e; --accent: #0969da;
  --ok: #1a7f37; --ok-bg: #dafbe1; --warn: #9a6700; --warn-bg: #fff8c5;
  --info: #0969da; --info-bg: #ddf4ff;
  --danger: #cf222e; --danger-bg: #ffebe9; --muted-bg: #eaeef2;
  --shadow: 0 1px 3px rgba(31,35,40,.08);
}
[data-theme="dark"] {
  --bg: #0d1117; --surface: #161b22; --surface-2: #21262d; --border: #30363d;
  --text: #e6edf3; --muted: #8b949e; --accent: #58a6ff;
  --ok: #3fb950; --ok-bg: #12261e; --warn: #d29922; --warn-bg: #2e2412;
  --info: #58a6ff; --info-bg: #13233a;
  --danger: #f85149; --danger-bg: #31171a; --muted-bg: #21262d;
  --shadow: 0 1px 4px rgba(0,0,0,.35);
}
* { box-sizing: border-box; }
body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
       background: var(--bg); color: var(--text); line-height: 1.5; font-size: 14px; }
.topbar { position: sticky; top: 0; z-index: 25; background: var(--surface); border-bottom: 1px solid var(--border);
          padding: 12px 20px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
          box-shadow: var(--shadow); }
.topbar-title { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.topbar h1 { margin: 0; font-size: 17px; font-weight: 650; }
.subnav { position: sticky; top: 56px; z-index: 20; background: var(--surface); border-bottom: 1px solid var(--border);
          padding: 6px 20px; display: flex; flex-wrap: wrap; gap: 6px; font-size: 12px; }
.subnav a { color: var(--text); text-decoration: none; padding: 3px 9px; border-radius: 999px;
            background: var(--surface-2); border: 1px solid var(--border); display: inline-flex; align-items: center; gap: 5px; }
.subnav a:hover { border-color: var(--accent); color: var(--accent); }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
.badge { display: inline-flex; align-items: center; padding: 2px 9px; border-radius: 999px; font-size: 12px; font-weight: 600; }
.badge.ok { background: var(--ok-bg); color: var(--ok); }
.badge.warn { background: var(--warn-bg); color: var(--warn); }
.badge.info { background: var(--info-bg); color: var(--info); }
.badge.danger { background: var(--danger-bg); color: var(--danger); }
.badge.muted { background: var(--muted-bg); color: var(--muted); }
.badge.mini { padding: 0 6px; font-size: 11px; }
.btn { background: var(--surface-2); color: var(--text); border: 1px solid var(--border); border-radius: 6px;
       padding: 5px 11px; cursor: pointer; font-size: 12px; }
.btn:hover { border-color: var(--accent); }
.wrap { max-width: 1240px; margin: 0 auto; padding: 18px 20px 44px; }
.banner { border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; margin-bottom: 12px; font-size: 13px; }
.banner.warn { background: var(--warn-bg); color: var(--warn); border-color: var(--warn); }
.banner.critical { background: var(--danger-bg); color: var(--danger); border-color: var(--danger); font-weight: 600; }
.banner.info { background: var(--info-bg); color: var(--info); border-color: var(--info); }
.kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin: 16px 0 18px; }
.kpi { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 14px; box-shadow: var(--shadow); }
.kpi-label { font-size: 12px; color: var(--muted); margin-bottom: 4px; }
.kpi-val { font-size: 20px; font-weight: 700; }
.kpi-sub { font-size: 12px; color: var(--muted); margin-top: 4px; word-break: break-word; }
.section { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 16px;
           margin-bottom: 16px; box-shadow: var(--shadow); scroll-margin-top: 104px; }
.section h2 { margin: 0 0 12px; font-size: 15px; border-bottom: 1px solid var(--border); padding-bottom: 8px; }
.section.critical-sec { border-color: var(--danger); }
details.fold > summary { cursor: pointer; font-size: 15px; font-weight: 600; list-style: none;
                         display: flex; align-items: center; justify-content: space-between; gap: 8px; }
details.fold > summary::-webkit-details-marker { display: none; }
details.fold > summary::after { content: "展开"; font-size: 12px; font-weight: 400; color: var(--muted); }
details.fold[open] > summary::after { content: "收起"; }
details.fold[open] > summary { border-bottom: 1px solid var(--border); padding-bottom: 8px; margin-bottom: 12px; }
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
tr.sub-err td { background: var(--danger-bg); font-size: 12px; }
code { background: var(--surface-2); padding: 1px 5px; border-radius: 4px; font-size: 12px; }
a { color: var(--accent); }
.meta-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 8px 18px; font-size: 13px; margin-bottom: 12px; }
.meta-row span { color: var(--muted); margin-right: 6px; }
.mon-block { border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 12px; background: var(--surface-2); }
.mon-block h3 { margin: 0 0 8px; font-size: 14px; }
.stop-block { border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 10px; }
.stop-block.unconfirmed { border-color: var(--danger); background: var(--danger-bg); }
.muted-note { color: var(--muted); font-size: 12px; margin: 6px 0; }
.footer { margin-top: 22px; text-align: center; color: var(--muted); font-size: 12px; }
.lightbox { display: none; position: fixed; inset: 0; z-index: 99; background: rgba(0,0,0,.85);
            align-items: center; justify-content: center; padding: 20px; }
.lightbox.open { display: flex; }
.lightbox img { max-width: 95vw; max-height: 92vh; border-radius: 6px; box-shadow: 0 8px 32px rgba(0,0,0,.6); }
.suite-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
                 margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px solid var(--border); }
.filter-group { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.filter-pill { background: var(--surface-2); color: var(--text); border: 1px solid var(--border); border-radius: 999px;
               padding: 4px 12px; cursor: pointer; font-size: 12px; font-weight: 500; }
.filter-pill:hover { border-color: var(--accent); color: var(--accent); }
.filter-pill.active { background: var(--accent); color: #fff; border-color: var(--accent); }
.case-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; margin-bottom: 10px;
             background: var(--surface); scroll-margin-top: 112px; }
.case-card[data-verdict="failed"], .case-card[data-verdict="error"] { border-color: var(--danger); }
.case-card[data-verdict="blocked"] { border-color: var(--warn); }
.case-card > summary { font-size: 14px; align-items: center; }
.case-card-head { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; min-width: 0; }
.case-card-title { color: var(--muted); font-weight: 400; font-size: 13px; }
.case-card-body { display: flex; flex-direction: column; gap: 12px; }
.case-subblock { border-top: 1px dashed var(--border); padding-top: 10px; }
.case-subblock h3 { margin: 0 0 6px; font-size: 13px; color: var(--muted); }
.case-card.hidden-by-filter { display: none; }
.case-links { font-size: 12px; color: var(--muted); }
@media print {
  .topbar .btn, .subnav, .lightbox, .suite-toolbar { display: none !important; }
  body { background: #fff; }
  details.fold > summary::after { display: none; }
  .case-card.hidden-by-filter { display: block !important; }
}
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
  window.addEventListener('beforeprint', function() {
    document.querySelectorAll('details').forEach(function(d) { d.open = true; });
  });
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
  var filterBtns = document.querySelectorAll('[data-suite-filter]');
  var caseCards = document.querySelectorAll('details.case-card');
  if (filterBtns.length && caseCards.length) {
    function applyFilter(mode) {
      filterBtns.forEach(function(b) {
        b.classList.toggle('active', b.getAttribute('data-suite-filter') === mode);
      });
      caseCards.forEach(function(card) {
        var v = card.getAttribute('data-verdict') || '';
        var show = (mode === 'all') || (mode === 'passed' && v === 'passed') || (mode === 'nonpass' && v !== 'passed');
        card.classList.toggle('hidden-by-filter', !show);
      });
    }
    filterBtns.forEach(function(b) {
      b.addEventListener('click', function() { applyFilter(b.getAttribute('data-suite-filter')); });
    });
    document.querySelectorAll('[data-suite-toggle]').forEach(function(b) {
      b.addEventListener('click', function() {
        var expand = b.getAttribute('data-suite-toggle') === 'expand';
        caseCards.forEach(function(card) {
          if (!card.classList.contains('hidden-by-filter')) { card.open = expand; }
        });
      });
    });
    document.querySelectorAll('a[data-case-jump]').forEach(function(a) {
      a.addEventListener('click', function() {
        var targetId = a.getAttribute('data-case-jump');
        var card = targetId ? document.getElementById(targetId) : null;
        if (card) {
          applyFilter('all');
          card.open = true;
        }
      });
    });
  }
})();
"""


def _h(value: Any) -> str:
    return html.escape(clean_str(value), quote=True)


def _badge(text: str, tone: str = "muted", *, mini: bool = False) -> str:
    cls = _TONE.get(tone, tone if tone in ("ok", "warn", "info", "danger", "muted") else "muted")
    extra = " mini" if mini else ""
    return f'<span class="badge {cls}{extra}">{_h(text)}</span>'


_safe_href = safe_rel_href
_safe_sibling_report_href = safe_sibling_report_href


def _link(rel_path: Optional[str], label: str) -> str:
    href = _safe_href(rel_path)
    if not href:
        return _h(label)
    return f'<a href="{_h(href)}">{_h(label)}</a>'


def _render_banner_html(banner: dict[str, Any]) -> str:
    code = clean_str(banner.get("code"), "notice")
    sev = clean_str(banner.get("severity"), "info")
    if sev not in ("critical", "warn", "info"):
        sev = "info"
    title = clean_str(banner.get("title"))
    msg = clean_str(banner.get("message"))
    head = f"<strong>{_h(title)}：</strong>" if title else ""
    return f'<div class="banner {sev}" data-banner="{_h(code)}">{head}{_h(msg)}</div>'


def _wrap_section(
    section_id: str,
    title: str,
    body_html: str,
    *,
    collapsible: bool = False,
    open_by_default: bool = True,
    critical: bool = False,
) -> str:
    cls = "section critical-sec" if critical else "section"
    if collapsible:
        op = " open" if open_by_default else ""
        return (
            f'<section class="{cls}" data-section="{_h(section_id)}" id="sec-{_h(section_id)}">'
            f'<details class="fold"{op}><summary>{_h(title)}</summary>{body_html}</details>'
            '</section>'
        )
    return (
        f'<section class="{cls}" data-section="{_h(section_id)}" id="sec-{_h(section_id)}">'
        f'<h2>{_h(title)}</h2>{body_html}</section>'
    )


def _encode_inline_image(raw: bytes, mime: str) -> tuple[str, bytes]:
    """Downscale and JPEG-compress large screenshots for HTML embedding only (disk originals stay untouched)."""
    if len(raw) <= INLINE_COMPRESS_MIN_BYTES or cv2 is None or np is None:
        return mime, raw
    try:
        arr = np.frombuffer(raw, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return mime, raw
        h, w = img.shape[:2]
        max_edge = max(h, w)
        if max_edge > INLINE_MAX_EDGE_PX:
            scale = INLINE_MAX_EDGE_PX / float(max_edge)
            nw = max(1, int(round(w * scale)))
            nh = max(1, int(round(h * scale)))
            img = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), INLINE_JPEG_QUALITY])
        if ok:
            compressed = buf.tobytes()
            if len(compressed) < len(raw):
                return "image/jpeg", compressed
    except Exception:  # pragma: no cover - defensive fallback to original bytes
        return mime, raw
    return mime, raw


def _image_src(rel_path: Optional[str], base_dir: Optional[Path]) -> tuple[Optional[str], bool]:
    """Return (img_src, is_inlined). Inline local PNG/JPG/WEBP when under MAX_INLINE_IMAGE_BYTES."""
    if not rel_path or not isinstance(rel_path, str):
        return None, False
    norm = rel_path.replace("\\", "/")
    if base_dir is not None:
        base = Path(base_dir)
        allowed_root = base
        inner = norm
        if base.name.lower().startswith("suite-"):
            if norm.lower().startswith("../run-"):
                allowed_root = base.parent
                inner = norm[3:]
                if not _SUITE_SHOT_RE.fullmatch(inner):
                    return None, False
            elif norm.lower().startswith("cases/"):
                if ".." in PurePosixPath(norm).parts or not _NESTED_SUITE_SHOT_RE.fullmatch(norm):
                    return None, False
                allowed_root = base
                inner = norm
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
                    out_mime, out_bytes = _encode_inline_image(raw, mime)
                    return f"data:{out_mime};base64,{base64.b64encode(out_bytes).decode('ascii')}", True
        except OSError:
            return None, False
    safe = _safe_href(norm)
    return safe, False


def render_evidence_gallery(entries: list[Any], base_dir: Optional[Path] = None) -> str:
    if not entries:
        return '<p class="mono">本次运行未收集到结论依据截图记录。</p>'
    groups = group_evidence_items(entries)
    cards = []
    for grp in groups:
        group = grp["items"]
        oid = grp["obs_id"]
        status = grp["screenshot_status"]
        rel = grp["screenshot"]
        src, inlined = _image_src(rel, base_dir) if status == "ok" and rel else (None, False)
        head_parts = []
        for e in group:
            r_name = clean_str(e.get("role"), "evidence")
            r_res = clean_str(e.get("result") or e.get("verdict"), "pending")
            r_label = clean_str(e.get("result_label"), r_res)
            head_parts.append(f'<code class="mono">{_h(r_name)}</code>{_badge(r_label, r_res)}')
        reason_lines = []
        for r_name, r_reason in grp["reasons"]:
            if len(group) == 1:
                reason_lines.append(f'<div><strong>依据说明：</strong>{_h(r_reason)}</div>')
            else:
                reason_lines.append(f'<div><code>{_h(r_name)}</code>：{_h(r_reason)}</div>')
        if len(group) == 1:
            head_html = f'<div class="ev-head">{head_parts[0]}</div>'
        else:
            head_html = f'<div class="ev-head" style="flex-wrap:wrap;gap:6px">{"".join(head_parts)}</div>'
        alt_role = grp["roles"][0] if grp["roles"] else "evidence"
        if src:
            media = (
                f'<div class="ev-img-wrap" data-zoom-src="{_h(src)}" title="点击放大查看">'
                f'<img src="{_h(src)}" alt="{_h(alt_role)} {_h(oid)}"></div>'
            )
        else:
            cover = grp["screen_cover"]
            cover_txt = f" · 整屏诊断：{clean_str(cover.get('matched') or cover.get('screen_tree'))}" if cover else ""
            media = (
                '<div class="ev-placeholder">'
                f'<strong>无可用截图（{_h(status)}）</strong>'
                f'<span>{_h(grp["screenshot_reason"] or "未捕获截图")}{_h(cover_txt)}</span>'
                '</div>'
            )
        meta_bits = [f"观测：<code>{_h(oid)}</code>"]
        if grp["state"]:
            meta_bits.append(f"页面：<code>{_h(grp['state'])}</code>")
        if grp["foreground"]:
            meta_bits.append(f"前台：<code>{_h(grp['foreground'])}</code>")
        if grp["sha256"]:
            meta_bits.append(f"SHA256：<code>{_h(grp['sha256'])}</code>")
        if rel:
            mode_note = "已内联" if inlined else "相对路径"
            meta_bits.append(f"文件：<code>{_h(rel)}</code>（{mode_note}）")
        warn_html = ""
        skipped_list = grp["corrupt_observations_skipped"]
        if grp["fallback_from_corrupt"] or skipped_list:
            skipped = ", ".join(skipped_list)
            warn_html = (
                f'<div>{_badge("已从损坏观测回退", "warn")} '
                f'<span class="mono">跳过不可读观测：{_h(skipped or "未知")}</span></div>'
            )
        cards.append(
            '<div class="ev-card">'
            f'{head_html}'
            f'{media}'
            f'<div class="ev-body">{warn_html}{"".join(reason_lines)}<div>{" · ".join(meta_bits)}</div></div>'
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
    banners: Optional[list[dict[str, Any]]] = None,
    nav_items: Optional[list[tuple[str, str, str, str]]] = None,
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
    banner_list = list(banners or [])
    has_retention = any(b.get("code") == "local_retention_notice" for b in banner_list)
    if not has_retention:
        banner_list.insert(0, {
            "code": "local_retention_notice",
            "severity": "warn",
            "title": LOCAL_RETENTION_TITLE,
            "message": LOCAL_RETENTION_MESSAGE,
        })
    banners_html = "".join(_render_banner_html(b) for b in banner_list)
    alert_html = "".join(
        _render_banner_html({"code": "handoff_alert", "severity": "critical", "title": "", "message": a})
        for a in (alerts or [])
    )
    nav_html = ""
    if nav_items:
        links = []
        for sid, label, badge_txt, badge_tone in nav_items:
            b_html = _badge(badge_txt, badge_tone, mini=True) if badge_txt else ""
            links.append(f'<a href="#sec-{_h(sid)}">{_h(label)}{b_html}</a>')
        nav_html = f'<nav class="subnav" aria-label="章节导航">{"".join(links)}</nav>'
    default_footer = "vpdtest 离线单文件报告 · 零外部资源依赖 · 本地留存严禁上传 GitHub 或混入 report-for-human@v2.1.0"
    final_footer = (
        f"{footer_note} · 本地留存严禁上传 GitHub 或混入 report-for-human@v2.1.0"
        if footer_note else default_footer
    )
    return (
        '<!DOCTYPE html><html lang="zh-CN" data-theme="light"><head>'
        '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{_h(title)}</title><style>{_CSS}</style></head><body>'
        '<header class="topbar">'
        f'<div class="topbar-title">{_badge(verdict_text, verdict_tone)}<h1>{_h(title)}</h1>'
        f'<span class="mono" style="color:var(--muted)">{_h(subtitle)}</span></div>'
        '<button type="button" class="btn" id="theme-toggle">深浅色切换</button>'
        '</header>'
        f'{nav_html}'
        '<main class="wrap">'
        f'{banners_html}{alert_html}'
        f'<section class="kpis">{kpi_html}</section>'
        f'{"".join(body_sections)}'
        f'<footer class="footer">{_h(final_footer)}</footer>'
        '</main>'
        '<div class="lightbox" id="lightbox"><img id="lightbox-img" alt="放大预览"></div>'
        f'<script>{_JS}</script></body></html>'
    )


def _render_metrics_body(metrics: dict[str, Any]) -> str:
    phase_ms = metrics.get("phase_ms") or {}
    phase_txt = " · ".join(f"{k}={clean_str(val, '—')}ms" for k, val in phase_ms.items()) or "—"
    corrupt_n = metrics.get("corrupt_observations", 0)
    corrupt_html = (
        f'<p class="mono">{_badge(f"跳过损坏观测：{corrupt_n}", "warn")}</p>'
        if isinstance(corrupt_n, int) and corrupt_n > 0 else ""
    )
    return (
        f'<p class="mono">观测 {_h(clean_str(metrics.get("obs_count"), "0"))} 次 · '
        f'结论截图就绪 {_h(clean_str(metrics.get("verdict_screenshots_ok"), "0"))}/{_h(clean_str(metrics.get("verdict_evidence_count"), "0"))} · '
        f'阶段耗时：{_h(phase_txt)}</p>'
        f'<p class="mono">截图统计：{_h(json.dumps(metrics.get("screenshots") or {}, ensure_ascii=False))} · '
        f'树统计：{_h(json.dumps(metrics.get("trees") or {}, ensure_ascii=False))} · '
        f'下发={_h(clean_str(metrics.get("dispatches"), "0"))} · 重试={_h(clean_str(metrics.get("retries"), "0"))} · '
        f'恢复={_h(clean_str(metrics.get("recoveries"), "0"))} · 页面告警={_h(clean_str(metrics.get("ui_alerts"), "0"))}</p>'
        f'{corrupt_html}'
    )


def render_run_html(run: dict, run_dir: Optional[Path] = None) -> str:
    """Render a standalone offline HTML5 report for a single regression run from report_model."""
    m = build_run_model(run)
    h = m.header
    metrics = m.metrics or {}
    cov = m.coverage or {}
    verified_n = len(cov.get("verified") or [])
    total_req = len(cov.get("assertions") or [])
    shots_ok = sum(1 for e in m.evidence if e.screenshot_status == "ok")
    total_ms = metrics.get("total_ms")
    dur_text = f"{total_ms / 1000:.2f}s" if isinstance(total_ms, (int, float)) else "—"

    exec_sub = (
        f"产品结论：{h['product_verdict_label']} · 执行状态：{h['execution_status']}"
        if h["has_execution"]
        else f"产品结论：{h['product_verdict_label']}"
    )
    if h["verdict"] != "failed" and h["product_failed"]:
        exec_sub += " · 另有产品失败"
    exec_sub += f" · 归属：{h['attribution_label'] or '无'}"

    kpis = [
        ("执行结论", f"{h['verdict_label']} ({h['verdict']})", exec_sub),
        (
            "结论截图依据",
            f"{shots_ok} / {len(m.evidence)} 张就绪",
            f"总观测 {metrics.get('obs_count', 0)} 次 · 扣留 {(metrics.get('screenshots') or {}).get('withheld', 0)} · 失败 {(metrics.get('screenshots') or {}).get('error', 0)}",
        ),
        (
            "断言验证覆盖",
            f"{verified_n} / {total_req} 已验证",
            f"动作数 {h['actions']} · 重试 {metrics.get('retries', 0)} · 恢复 {metrics.get('recoveries', 0)}",
        ),
        ("耗时与息屏保活", dur_text, f"息屏保活：{h['keep_awake_text']}"),
    ]

    sections: list[str] = []
    nav_items: list[tuple[str, str, str, str]] = []

    def add_section(
        sec_id: str,
        nav_label: str,
        title: str,
        body: str,
        *,
        collapsible: bool = False,
        open_by_default: bool = True,
        critical: bool = False,
        badge_txt: str = "",
        badge_tone: str = "muted",
    ) -> None:
        sections.append(
            _wrap_section(
                sec_id, title, body,
                collapsible=collapsible, open_by_default=open_by_default, critical=critical,
            )
        )
        nav_items.append((sec_id, nav_label, badge_txt, badge_tone))

    # 0. case_spec (human review card: preconditions / steps / expected)
    if m.section_presence["case_spec"] and m.case_spec:
        add_section(
            "case_spec", "用例卡", "用例审阅卡（前提 / 步骤 / 预期）",
            _render_case_spec_html(m.case_spec),
            collapsible=True, open_by_default=True,
        )

    # 1. verdict_evidence
    if m.section_presence["verdict_evidence"]:
        add_section(
            "verdict_evidence", "截图依据", "结论依据截图（关键点留证）",
            render_evidence_gallery(m.evidence, run_dir),
            badge_txt=f"{shots_ok}/{len(m.evidence)}", badge_tone="ok" if shots_ok == len(m.evidence) else "warn",
        )

    # 2. findings + metadata
    meta_html = (
        '<details class="fold" style="margin-top:10px"><summary>运行环境与元数据</summary>'
        '<div class="meta-grid">' + "".join(
            f'<div class="meta-row"><span>{_h(row["label"])}：</span><code>{_h(row["value"])}</code></div>'
            for row in m.meta
        ) + '</div></details>'
    )
    finding_rows = []
    for f in m.findings:
        finding_rows.append(
            f'<tr><td>{_badge(f["result_label"], f["result"])}</td>'
            f'<td><code>{_h(f["locator"])}</code></td>'
            f'<td>{_h(f["attribution"] or "—")}</td>'
            f'<td>{_h(f["reason"])}</td></tr>'
        )
        if f["result"] == "error":
            finding_rows.append(
                '<tr class="sub-err"><td colspan="4">'
                f'阶段 <code>{_h(f.get("stage") or "—")}</code> · '
                f'原始错误 <code>{_h(f.get("error_class") or "—")}</code>：{_h(f.get("error"))} · '
                f'证据：{_h(f.get("evidence") or "—")}</td></tr>'
            )
    findings_tbl = (
        '<div class="tbl-wrap"><table><thead><tr>'
        '<th>结果</th><th>定位项</th><th>归属</th><th>说明</th>'
        f'</tr></thead><tbody>{"".join(finding_rows)}</tbody></table></div>'
        if finding_rows else f'<p class="muted-note">无附加发现；结论 <code>{_h(h["verdict"])}</code>。</p>'
    )
    add_section(
        "findings", "发现", "判定依据与发现", findings_tbl + meta_html,
        collapsible=True, open_by_default=(bool(m.findings) or h["verdict"] != "passed"),
        badge_txt=str(len(m.findings)) if m.findings else "", badge_tone="warn",
    )

    # 3. not_verified
    if m.section_presence["not_verified"]:
        nv_items = "".join(
            f'<li><code>{_h(x["id"])}</code>（步骤 <code>{_h(x["at"])}</code>）：{_h(x["reason"])}</li>'
            for x in m.not_verified
        )
        add_section(
            "not_verified", "未验证", "尚未验证的检查（证据不足或步骤未执行，不能推断检查成立或不成立）",
            f'<ul>{nv_items}</ul>',
            badge_txt=str(len(m.not_verified)), badge_tone="warn",
        )

    # 4. cleanup
    if m.section_presence["cleanup"]:
        cs = m.cleanup_summary
        tone = "ok" if cs["ok"] else "warn"
        body = f'<p>{_badge("全部完成" if cs["ok"] else "未完成", tone)} {_h(cs["summary_plain"])}</p>'
        if cs["bad_steps"]:
            items = "".join(
                f'<li><code>{_h(b["step_id"])}</code> {_h(b["outcome_label"])}'
                f'{"（非必需）" if not b["required"] else ""}：{_h(b["reason"])}</li>'
                for b in cs["bad_steps"]
            )
            body += f'<ul>{items}</ul>'
        if cs["cleanup_errors"]:
            err_items = "".join(
                f'<li>子步骤 <code>{_h(e["step"])}</code>：<code>{_h(e["error_class"])}</code> {_h(e["error"])}</li>'
                for e in cs["cleanup_errors"]
            )
            body += f'<ul>{err_items}</ul>'
        add_section(
            "cleanup", "清理", "清理", body,
            collapsible=True, open_by_default=(not cs["ok"]),
            badge_txt="未完成" if not cs["ok"] else "", badge_tone="warn",
        )

    # 5. preflight_env
    if m.section_presence["preflight_env"]:
        parts = []
        for ch in m.preflight_unmet["preflight_failed"]:
            parts.append(
                f'<li>前置检查 <code>{_h(ch["check"])}</code> 未通过：'
                f'<code>{_h(ch["error_class"])}</code> {_h(ch["value"])}</li>'
            )
        for u in m.preflight_unmet["env_unmet"]:
            parts.append(
                f'<li>环境要求 <code>{_h(u["key"])}</code> 需为 <code>{_h(u["required"])}</code>，'
                f'实际 <code>{_h(u["actual"])}</code>（{_h(u["hint"])}）</li>'
            )
        add_section(
            "preflight_env", "前置/环境", "前置检查与环境要求", f'<ul>{"".join(parts)}</ul>',
            badge_txt=str(len(parts)), badge_tone="warn",
        )

    # 6. transient_captures (collapsible; no full-burst base64 inlining)
    if m.section_presence["transient_captures"]:
        t_parts = [
            '<p class="muted-note">触发动作与图片分别留证；未捕获不代表无提示。图片需查语义，手机完成提示不证明后台日志接收。</p>'
        ]
        for cap in m.transient_captures:
            mf_link = _link(cap["manifest"], cap["capture_id"] or "manifest")
            fr_items = "".join(
                '<li>' + _link(fr["path"], f"{fr['phase']} t={clean_str(fr['t'], '—')}s")
                + f' SHA256 <code>{_h(fr["sha256"])}</code></li>'
                for fr in cap["frames"]
            )
            t_parts.append(
                '<div class="mon-block">'
                f'<div><code>{_h(cap["step_id"])}</code>：{_h(cap["status"])} · 清单 {mf_link} · '
                f'帧数 {cap["frame_count"]} · 最大观测间隙 {_h(clean_str(cap["largest_observed_gap_s"], "—"))}s · '
                f'丢帧 {_h(clean_str(cap["dropped_frames"], "0"))}</div>'
                f'<ul>{fr_items}</ul></div>'
            )
        add_section(
            "transient_captures", "短暂帧", "短暂提示帧证据", "".join(t_parts),
            collapsible=True, open_by_default=False,
        )

    # 7. measurements (collapsible)
    if m.section_presence["measurements"]:
        m_rows = "".join(
            '<tr><td><code>' + _h(meas["step"]) + '</code></td><td>' + _h(meas["name"]) + '</td>'
            '<td>' + _h(f"{clean_str(meas['value'])} {meas['unit']}".strip()) + '</td>'
            '<td>' + _h(meas["raw"]) + '</td></tr>'
            for meas in m.measurements
        )
        add_section(
            "measurements", "读数", "读数",
            '<div class="tbl-wrap"><table><thead><tr><th>步骤</th><th>名称</th><th>值</th><th>原文</th></tr></thead>'
            f'<tbody>{m_rows}</tbody></table></div>',
            collapsible=True, open_by_default=False,
        )

    # 8. authorization (collapsible)
    if m.section_presence["authorization"]:
        auth = m.authorization
        a_parts = []
        if auth["task_allowed"]:
            a_parts.append(
                f'<p>任务范围允许的副作用：<code>{_h("、".join(auth["task_allowed"]))}</code>（无需逐次授权）。</p>'
            )
        if auth["explicit_granted"]:
            sup_txt = (
                f'；在场监护人：<strong>{_h(auth["supervisor"])}</strong>'
                if auth["supervised_granted"] else ""
            )
            a_parts.append(
                f'<p>本次运行由人授权的副作用：<code>{_h("、".join(auth["explicit_granted"]))}</code>'
                f'{sup_txt}。不可逆账号变更/升级/支付/清数据任何授权下都禁止。</p>'
            )
        add_section(
            "authorization", "授权/监护", "授权与监护", "".join(a_parts),
            collapsible=True, open_by_default=False,
        )

    # 9. safety_stops (open, critical when unconfirmed)
    if m.section_presence["safety_stops"]:
        any_unconfirmed = any(not s["confirmed_stopped"] for s in m.safety_stops)
        stop_blocks = []
        for s in m.safety_stops:
            cls = "stop-block" if s["confirmed_stopped"] else "stop-block unconfirmed"
            head_badge = _badge("已确认停止", "ok") if s["confirmed_stopped"] else _badge("未能确认已停止，需现场人工接管", "danger")
            st_items = "".join(
                f'<li><code>{_h(x["id"])}</code> {_h(x["action"])} → <code>{_h(x["result"])}</code></li>'
                for x in s["steps"]
            )
            stop_blocks.append(
                f'<div class="{cls}">'
                f'<div><strong>安全停止（{_h(s["trigger"])}）</strong> {head_badge}</div>'
                f'<p class="muted-note">运动自 <code>{_h(s["armed_since"] or "—")}</code> 起 {_h(clean_str(s["elapsed_s"], "—"))}s；首次失败见下文，安全停止不改变它。</p>'
                f'<ul>{st_items}</ul></div>'
            )
        add_section(
            "safety_stops", "安全停止", "安全停止记录", "".join(stop_blocks),
            critical=any_unconfirmed,
            badge_txt="未确认!" if any_unconfirmed else str(len(m.safety_stops)),
            badge_tone="danger" if any_unconfirmed else "ok",
        )

    # 10. monitor_timelines (collapsible)
    if m.section_presence["monitor_timelines"]:
        mon_blocks = []
        for mt in m.monitor_timelines:
            hits_txt = "、".join(
                f"{mt_h['key']}×{mt_h['count']}（首次 t={clean_str(mt_h['first_t'], '—')}s「{mt_h['text']}」）"
                for mt_h in mt["hits"]
            ) or "无"
            rows_html = "".join(
                f'<tr><td>{_h(clean_str(r["t"]))}</td><td><code>{_h(r["state"])}</code></td>'
                f'<td>{_h("；".join(r["new_texts"]))}</td><td>{_h(",".join(r["hits"]))}</td>'
                f'<td><code>{_h(r["obs"])}</code></td></tr>'
                for r in mt["rows"]
            )
            mon_blocks.append(
                '<div class="mon-block">'
                f'<h3>{_h(mt["step_id"])}（{_h(mt["phase"])}；父步骤 <code>{_h(mt["parent"] or "—")}</code>；'
                f'{_h(clean_str(mt["samples"], "0"))} 次采样，{_h(clean_str(mt["duration_s"], "0"))}s，结束于 <code>{_h(mt["stopped_by"])}</code>）</h3>'
                f'<p class="mono">状态序列：{_h(" → ".join(mt["states"]))}</p>'
                f'<p class="mono">规则命中：{_h(hits_txt)}</p>'
                '<div class="tbl-wrap"><table><thead><tr><th>t(s)</th><th>状态</th><th>新出现的文字</th><th>命中</th><th>观测</th></tr></thead>'
                f'<tbody>{rows_html}</tbody></table></div></div>'
            )
        add_section(
            "monitor_timelines", "监视时间线", f"监视时间线（{len(m.monitor_timelines)}）", "".join(mon_blocks),
            collapsible=True, open_by_default=False,
        )

    # 11. first_anomaly (open)
    fa = m.first_anomaly
    if fa:
        fa_parts = [
            f'<p>步骤 <code>{_h(fa["step"])}</code> 第 {_h(clean_str(fa["attempt"], "—"))} 次尝试：'
            f'{_badge(fa["status"], fa["status"])} · 执行前 <code>{_h(fa["obs_before"] or "—")}</code> · '
            f'执行后 <code>{_h(fa["obs_after"] or "—")}</code></p>'
        ]
        fa_items = []
        if fa["post"]:
            fa_items.append(
                f'<li>预期 <code>{_h(fa["post"]["expected"])}</code>，观测 <code>{_h(fa["post"]["observed"])}</code>，'
                f'中断 <code>{_h(compact_json(fa["post"]["interrupts"]))}</code></li>'
            )
        for a in fa["locate_attempts"]:
            match_txt = f"（{a['matches']} 个匹配）" if a["matches"] is not None else ""
            fa_items.append(
                f'<li>定位策略 #{_h(clean_str(a["index"]))} <code>{_h(a["kind"])}</code> '
                f'<code>{_h(a["value"])}</code> → <code>{_h(a["status"])}</code>{_h(match_txt)}</li>'
            )
        for dlg in fa["blocking_dialogs"]:
            fa_items.append(f'<li>未登记弹窗遮挡：{_h(" / ".join(dlg))}</li>')
        if fa["dispatch_error"]:
            fa_items.append(
                f'<li>执行器错误 <code>{_h(fa["dispatch_error"]["error_class"])}</code>：'
                f'{_h(fa["dispatch_error"]["error"])}</li>'
            )
        if fa_items:
            fa_parts.append(f'<ul>{"".join(fa_items)}</ul>')
        fa_body = "".join(fa_parts)
    else:
        fa_body = '<p class="muted-note">无</p>'
    add_section(
        "first_anomaly", "首次异常", "首次异常", fa_body,
        collapsible=True, open_by_default=bool(fa),
        badge_txt="有" if fa else "", badge_tone="warn",
    )

    # 12. capability_preconditions (collapsible)
    if m.section_presence["capability_preconditions"]:
        cap_rows = "".join(
            f'<tr><td><code>{_h(cap["step_id"])}</code></td><td><code>{_h(cap["capability"])}</code></td>'
            f'<td>{_badge(cap["outcome_label"], "ok" if cap["outcome"].startswith("passed") else "warn")}</td>'
            f'<td><code>{_h(cap["capability_status"])}</code></td>'
            f'<td>{_h(clean_str(cap["actions"], "0"))}</td>'
            f'<td><code>{_h(cap["final_obs"] or "—")}</code></td>'
            f'<td>{_h(cap["reason"])}</td></tr>'
            for cap in m.capability_preconditions
        )
        add_section(
            "capability_preconditions", "前置能力", "前置原子能力",
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>步骤</th><th>能力</th><th>结果</th><th>状态</th><th>动作数</th><th>观测</th><th>说明</th>'
            f'</tr></thead><tbody>{cap_rows}</tbody></table></div>',
            collapsible=True, open_by_default=False,
        )

    # 13. steps (collapsible, default open if <= 25 rows)
    step_rows = []
    for s in m.steps:
        out_val = s["outcome"]
        tone = "ok" if out_val.startswith("passed") else ("danger" if out_val in ("error", "fail_candidate") else "warn")
        step_rows.append(
            f'<tr><td><code>{_h(s["step_id"])}</code></td>'
            f'<td>{_h(s["phase"])} / <code>{_h(s["parent"] or "—")}</code></td>'
            f'<td><code>{_h(s["action"])}</code></td>'
            f'<td>{_badge(s["outcome_label"] or out_val, tone)}</td>'
            f'<td>{_h(s["attempts_display"])}</td>'
            f'<td>{_h(s["recoveries"] or "—")}</td>'
            f'<td><code>{_h(s["locate_summary"] or "—")}</code></td>'
            f'<td><code>{_h(s["final_obs"] or "—")}</code></td>'
            f'<td>{_h(s["reason"])}</td></tr>'
        )
    steps_body = (
        '<p class="muted-note">按原始记录展开执行与清理步骤；父步骤的尝试为子步骤汇总，不能与子步骤相加。结果与观测原样保留，不重新判定。</p>'
        + (
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>步骤</th><th>阶段/父级</th><th>动作</th><th>结果</th><th>尝试</th><th>恢复</th><th>定位</th><th>终态观测</th><th>说明</th>'
            f'</tr></thead><tbody>{"".join(step_rows)}</tbody></table></div>'
            if step_rows else '<p class="muted-note">无步骤记录。</p>'
        )
    )
    add_section(
        "steps", "步骤", f"执行与清理步骤（{len(m.steps)}）", steps_body,
        collapsible=True, open_by_default=(len(m.steps) <= 25),
    )

    # 14. assertions (open)
    a_rows = []
    for a in m.assertions:
        shot_link = _link(a["screenshot"], a["screenshot"]) if a["screenshot"] else ""
        ev_cell = f'<code>{_h(a["obs"] or "—")}</code>' + (f" {shot_link}" if shot_link else "")
        a_rows.append(
            f'<tr><td><code>{_h(a["id"])}</code>{_h("（建议）" if a["advisory"] else "")}</td>'
            f'<td>{_badge(a["result_label"], a["result"])}</td>'
            f'<td data-verified-state="{_h(a["verified_state"])}">{_h(a["verified_label"])}</td>'
            f'<td><code>{_h(a["oracle_refs"] or "—")}</code></td>'
            f'<td>{ev_cell}</td>'
            f'<td>{_h(a["desc"])}{(" · " + _h(a["reason"])) if a["reason"] else ""}</td></tr>'
        )
    assertions_body = (
        '<div class="tbl-wrap"><table><thead><tr>'
        '<th>断言</th><th>结果</th><th>验证覆盖</th><th>判据</th><th>证据</th><th>描述与说明</th>'
        f'</tr></thead><tbody>{"".join(a_rows)}</tbody></table></div>'
        if a_rows else '<p class="muted-note">无断言记录。</p>'
    )
    add_section("assertions", "断言", "断言详情", assertions_body)

    # 15. coverage (open)
    if m.section_presence["coverage"]:
        cov_body = (
            f'<p>已验证：<code>{_h(", ".join(cov.get("verified") or []) or "无")}</code> · '
            f'不涉及：<code>{_h(", ".join(cov.get("not_applicable") or []) or "无")}</code> · '
            f'未验证覆盖：<code>{_h(", ".join(cov.get("unverified") or []) or "无")}</code></p>'
            f'<p class="muted-note">{_h(cov.get("disclaimer") or "")}</p>'
        )
        add_section("coverage", "覆盖", "断言覆盖", cov_body)

    # 16. selection_evidence (collapsible)
    if m.section_presence["selection_evidence"]:
        sel_rows = "".join(
            f'<tr><td><code>{_h(r["owner"])}</code></td><td>{_h(r["use"])}</td>'
            f'<td>{_h(r["status_label"])}</td><td><code>{_h(r["condition"])}</code></td>'
            f'<td class="mono">{_h(r["source"])} / {_h(r["obs"])} / {_h(r["ts"])}</td>'
            f'<td><code>{_h(compact_json(r["scope"]))}</code></td>'
            f'<td>{_h(r["reason"])}；<code>{_h(compact_json(r["detail"]))}</code></td></tr>'
            for r in m.selection_evidence
        )
        add_section(
            "selection_evidence", "选支证据", f"选支证据（{len(m.selection_evidence)}）",
            '<p class="muted-note">操作条件决定下一步动作；断言前置决定产品断言是否适用。结果仍按预先定义的断言评价。</p>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>对象</th><th>用途</th><th>条件状态</th><th>条件</th><th>来源 / 观测 / 时间</th><th>作用范围</th><th>原因与检查证据</th>'
            f'</tr></thead><tbody>{sel_rows}</tbody></table></div>',
            collapsible=True, open_by_default=False,
        )

    # 17. ui_alerts (open)
    if m.section_presence["ui_alerts"]:
        ua_rows = "".join(
            f'<tr><td class="mono">{_h(u["ts"])}</td><td><code>{_h(u["obs"])}</code></td>'
            f'<td>{_h("；".join(u["texts"]))}</td></tr>'
            for u in m.ui_alerts
        )
        add_section(
            "ui_alerts", "页面异常提示", "页面内的失败/异常提示（产品问题候选，需人工确认并反馈）",
            '<div class="tbl-wrap"><table><thead><tr><th>时间</th><th>观测</th><th>文字</th></tr></thead>'
            f'<tbody>{ua_rows}</tbody></table></div>',
            badge_txt=str(len(m.ui_alerts)), badge_tone="warn",
        )

    # 18. knowledge (collapsible)
    if m.section_presence["knowledge"] and m.knowledge is not None:
        kf = m.knowledge["facts"]
        extra_bits = "".join(f'，{_h(k)}=<code>{_h(v)}</code>' for k, v in kf["extra"].items())
        k_rows = "".join(
            f'<tr><td><code>{_h(kr["id"])}</code></td><td>{_h(kr["use"])}</td>'
            f'<td>{_h(kr["declared"])}</td><td>{_h(kr["runtime"])}</td></tr>'
            for kr in m.knowledge["rows"]
        )
        add_section(
            "knowledge", "知识适用性", "用到的知识与适用性",
            f'<p class="mono">本次事实：APP <code>{_h(kf["app"])}</code> 版本 <code>{_h(kf["app_version"])}</code>，'
            f'形态 <code>{_h(kf["device_form"])}</code>{extra_bits}</p>'
            '<div class="tbl-wrap"><table><thead><tr><th>知识</th><th>用途</th><th>用例声明的适用判断</th><th>执行器按事实判定</th></tr></thead>'
            f'<tbody>{k_rows}</tbody></table></div>',
            collapsible=True, open_by_default=False,
        )

    # 19. suggestions (collapsible)
    if m.section_presence["suggestions"]:
        sug_items = "".join(
            f'<li><code>{_h(s["id"])}</code> {_h(s["desc"])}：{_h(s["reason"])}</li>'
            for s in m.suggestions
        )
        add_section(
            "suggestions", "UI/UX 建议", "UI/UX 建议（不构成缺陷结论）", f'<ul>{sug_items}</ul>',
            collapsible=True, open_by_default=False,
        )

    # 20. experience_candidates (collapsible)
    if m.section_presence["experience_candidates"]:
        exp_items = "".join(
            f'<li><code>{_h(x)}</code>（候选，需 <code>experience validate</code> 通过后才会生效）</li>'
            for x in m.experience_candidates
        )
        add_section(
            "experience_candidates", "经验候选", "本次产生的经验候选", f'<ul>{exp_items}</ul>',
            collapsible=True, open_by_default=False,
        )

    # 21. system_dialogs (optional bonus, collapsible)
    if m.section_presence["system_dialogs"]:
        sd_rows = "".join(
            f'<tr><td class="mono">{_h(sd["ts"])}</td><td><code>{_h(sd["status"])}</code></td>'
            f'<td><code>{_h(sd["dialog"] or "—")}</code></td><td>{_h(sd["reason"])}</td>'
            f'<td><code>{_h(sd["screen_tree"] or "—")}</code></td></tr>'
            for sd in m.system_dialogs
        )
        add_section(
            "system_dialogs", "系统弹窗", f"系统弹窗介入记录（{len(m.system_dialogs)}）",
            '<div class="tbl-wrap"><table><thead><tr><th>时间</th><th>状态</th><th>弹窗</th><th>原因</th><th>诊断树</th></tr></thead>'
            f'<tbody>{sd_rows}</tbody></table></div>',
            collapsible=True, open_by_default=False,
        )

    # 22. metrics (collapsible)
    if m.section_presence["metrics"]:
        add_section(
            "metrics", "维测摘要", "轻量维测摘要（供后续 Console 消费）",
            _render_metrics_body(metrics),
            collapsible=True, open_by_default=False,
        )

    return render_html_shell(
        title=f"回归报告：{h['case_id']} {h['case_title']}".strip(),
        subtitle=f"run_id={h['run_id']}",
        verdict_text=h["verdict_label"],
        verdict_tone=h["verdict"],
        kpis=kpis,
        body_sections=sections,
        banners=[b.to_dict() for b in m.banners],
        nav_items=nav_items,
        footer_note=f"vpdtest {h['skill_version']} · 离线单文件回归报告 · 原始证据见同目录 run.json / events.jsonl / obs/",
    )


def render_diagnostic_html(record: dict, run_dir: Optional[Path] = None) -> str:
    """Render a fallback offline HTML report when a run aborts via uncaught exception / interrupt."""
    m = build_diagnostic_model(record)
    kpis = [
        ("诊断状态", m["state"], f"异常类型：{m['error_type']}"),
        ("中断阶段", m["phase"], f"步骤：{m['step']}"),
        ("安全快照", clean_str(m["safety_hold"], "—"), f"motion_armed={clean_str(m['motion_armed'], '—')}"),
        ("最后观测截图", m["last_obs_id"], f"状态：{m['last_screenshot_status']}"),
    ]
    sections = [
        _wrap_section("diagnostic_evidence", "1. 异常中断前最新截图依据", render_evidence_gallery(m["evidence"], run_dir)),
        _wrap_section(
            "raw_record", "2. 原始诊断记录",
            f'<pre class="mono" style="white-space:pre-wrap">{_h(json.dumps(m["raw_record"], ensure_ascii=False, indent=2))}</pre>',
        ),
    ]
    return render_html_shell(
        title=f"异常诊断报告：{m['run_id']}",
        subtitle=f"phase={m['phase']} · {m['error_type']}",
        verdict_text="执行异常（中断）",
        verdict_tone="error",
        kpis=kpis,
        body_sections=sections,
        banners=m["banners"],
        footer_note="vpdtest 异常诊断兜底报告 · 详见 run_diagnostic.json",
    )


def render_exploration_html(exp: dict, run_dir: Optional[Path] = None) -> str:
    """Render a standalone offline HTML5 report for an exploration run from report_model."""
    m = build_exploration_model(exp)
    cov = m["coverage"]
    metrics = m["metrics"] or {}
    shots_ok = sum(1 for e in m["evidence"] if e["screenshot_status"] == "ok")
    dur_ms = metrics.get("total_ms")
    dur_txt = f"{dur_ms / 1000:.2f}s" if isinstance(dur_ms, (int, float)) else "—"

    kpis = [
        ("探索结论", f"{m['verdict_label']} ({m['verdict']})", f"退出原因：{m['exit_reason'] or '—'}"),
        ("结论截图依据", f"{shots_ok} / {len(m['evidence'])} 张就绪",
         f"总观测 {metrics.get('obs_count', 0)} 次 · 异常 {len(m['anomalies'])} 条"),
        ("状态覆盖", f"{len(cov['visited_declared'])} / {len(cov['declared'])} 已知态",
         f"迁移 {len(m['transitions'])} 条 · 未声明页 {len(cov['unknown_states'])} 个"),
        ("耗时与息屏保活", dur_txt, f"息屏保活：{m['keep_awake_text']}"),
    ]

    t_rows = []
    for t in m["transitions"]:
        after_cell = _link(t["obs_after_link"], t["obs_after"]) if t["obs_after_link"] else "—"
        t_rows.append(
            f'<tr><td><code>{_h(t["id"])}</code></td><td><code>{_h(t["from"])}</code></td>'
            f'<td>点击「{_h(t["label"])}」</td>'
            f'<td><code>{_h(t["to"])}</code>{_h("" if t["to_declared"] else "（未声明）")}</td>'
            f'<td><code>{_h(t["obs_before"])}</code> → {after_cell}</td></tr>'
        )
    cov_html = (
        f'<p>已到达：<code>{_h(str(cov["visited_declared"]))}</code></p>'
        f'<p>未到达的已声明状态：<code>{_h(str(cov["unvisited_declared"]))}</code></p>'
        f'<p>观察到的未声明页面签名：<code>{_h(str(cov["unknown_states"]))}</code></p>'
        + (f'<p class="muted-note">{_h(cov["disclaimer"])}</p>' if cov["disclaimer"] else "")
    )
    sup_html = ""
    if m["supervised_skipped"]:
        s_items = "".join(
            f'<li><code>{_h(s["state"])}</code>「{_h(s["label"])}」（{_h(s["deny_class"])}）</li>'
            for s in m["supervised_skipped"]
        )
        sup_html = f'<h3>控车/运动入口（自动探索不点）</h3><ul>{s_items}</ul>'
    pol_items = "".join(
        f'<li><code>{_h(s["state"])}</code>「{_h(s["label"])}」：{_h(s["reason"])}</li>'
        for s in m["policy_skipped"]
    )
    pol_html = f'<h3>被策略跳过的动作（{len(m["policy_skipped"])}）</h3>' + (f'<ul>{pol_items}</ul>' if pol_items else '<p class="muted-note">无</p>')
    anom_html = "".join(f"<li>{_h(a)}</li>" for a in m["anomalies"]) if m["anomalies"] else "<li>无</li>"

    iv_html = ""
    if m.get("invariant_violations"):
        iv_rows = "".join(
            f'<tr><td><code>{_h(iv["rule_id"])}</code></td>'
            f'<td>{_badge(iv["severity"], iv["severity"], mini=True)}</td>'
            f'<td><code>{_h(iv["attribution"] or "—")}</code></td>'
            f'<td><code>{_h(iv["obs_after"] or iv["obs_before"] or "—")}</code></td>'
            f'<td>{_h(iv["summary"])}</td></tr>'
            for iv in m["invariant_violations"]
        )
        iv_html = (
            '<h3>产品不变量违背</h3>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>规则</th><th>判定</th><th>归属</th><th>观测</th><th>说明</th>'
            f'</tr></thead><tbody>{iv_rows}</tbody></table></div>'
        )
    sections = [
        _wrap_section("verdict_evidence", "1. 探索结论依据截图（成功 / 异常 / 阻塞 / 未声明页）",
                      render_evidence_gallery(m["evidence"], run_dir)),
        _wrap_section(
            "transitions", "2. 状态迁移与覆盖",
            f'<p>目标：<strong>{_h(m["goal"] or "（未填写）")}</strong> · 起点：<code>{_h(m["start"])}</code> · '
            f'动作 {_h(clean_str(m["actions"], "0"))}/{_h(clean_str(m["budget"], "0"))}</p>'
            + cov_html
            + (
                '<div class="tbl-wrap"><table><thead><tr><th>ID</th><th>从</th><th>动作</th><th>到</th><th>前后观测</th></tr></thead>'
                f'<tbody>{"".join(t_rows)}</tbody></table></div>'
                if t_rows else '<p class="mono">本次探索无已验证迁移。</p>'
            ),
        ),
        _wrap_section(
            "anomalies_skipped", "3. 异常候选与跳过明细",
            f'{iv_html}<ul>{anom_html}</ul>{sup_html}{pol_html}'
            f'<p class="mono">受控运动入口模型计数：{len(cov["supervised_entries"])} 项</p>',
        ),
    ]
    if m["metrics"]:
        sections.append(_wrap_section("metrics", "4. 轻量维测摘要", _render_metrics_body(m["metrics"]), collapsible=True, open_by_default=False))

    return render_html_shell(
        title=f"探索报告：{m['run_id']}",
        subtitle=f"app={m['app']} · start={m['start']}",
        verdict_text=m["verdict_label"],
        verdict_tone=m["verdict"],
        kpis=kpis,
        body_sections=sections,
        banners=m["banners"],
        footer_note="vpdtest 探索离线单文件报告 · 原始证据见同目录 exploration.json / events.jsonl / obs/",
    )


def _render_case_spec_html(spec: dict[str, Any]) -> str:
    cs_parts: list[str] = []
    if spec.get("goal"):
        cs_parts.append(f'<p><strong>目标：</strong>{_h(spec["goal"])}</p>')
    if spec.get("preconditions"):
        pre_li = "".join(f'<li>{_h(p)}</li>' for p in spec["preconditions"])
        cs_parts.append(f'<div><strong>前置条件</strong><ul>{pre_li}</ul></div>')
    if spec.get("steps"):
        st_li = "".join(
            f'<li><code>{_h(s["id"])}</code> [<code>{_h(s["action"])}</code>]：{_h(s["desc"])}</li>'
            for s in spec["steps"]
        )
        cs_parts.append(f'<div><strong>步骤</strong><ul>{st_li}</ul></div>')
    if spec.get("expected"):
        ex_li = "".join(
            f'<li><code>{_h(a["id"])}</code> @<code>{_h(a["at"])}</code>：{_h(a["desc"])}</li>'
            for a in spec["expected"]
        )
        cs_parts.append(f'<div><strong>预期断言</strong><ul>{ex_li}</ul></div>')
    return "".join(cs_parts)


def _render_suite_case_card(idx: int, row: dict[str, Any], suite_dir: Optional[Path]) -> str:
    verdict = clean_str(row.get("verdict"), "pending")
    op_attr = " open" if verdict != "passed" else ""
    dms = row.get("duration_ms")
    dtxt = f"{dms / 1000:.2f}s" if isinstance(dms, (int, float)) else "—"
    h_href = row.get("report_html_href")
    m_href = row.get("report_md_href")
    links_html = (
        f'<span class="case-links"><a href="{_h(h_href)}">子报告 HTML</a> / <a href="{_h(m_href)}">MD</a></span>'
        if h_href and m_href else ""
    )
    title_html = f'<span class="case-card-title">{_h(row["case_title"])}</span>' if row.get("case_title") else ""
    scenario_html = f' {_badge(row["scenario"], "info", mini=True)}' if row.get("scenario") else ""
    attr_html = f'<code>{_h(row["attribution"])}</code>' if row.get("attribution") else ""
    summary_html = (
        f'<span class="case-card-head">'
        f'<strong>#{idx}</strong> <code>{_h(row["case"])}</code>{scenario_html} {title_html} '
        f'{_badge(row["verdict_label"], verdict)} {attr_html} '
        f'<span class="case-links">{dtxt}</span>'
        f'</span>'
    )
    body_parts: list[str] = []
    meta_bits = []
    if row.get("device"):
        meta_bits.append(f'设备 <code>{_h(row["device"])}</code>')
    if row.get("run_id"):
        meta_bits.append(f'目录 <code>{_h(row.get("run_rel") or row["run_id"])}</code>')
    if links_html:
        meta_bits.append(links_html)
    if meta_bits:
        body_parts.append(f'<div class="muted-note">{" · ".join(meta_bits)}</div>')

    if row.get("findings"):
        fli = "".join(
            f'<li>{_badge(f["result_label"], f["result"], mini=True)} '
            + (f'<code>{_h(f["locator"])}</code> ' if f.get("locator") else "")
            + (f'（归属：<code>{_h(f["attribution"])}</code>） ' if f.get("attribution") else "")
            + f'{_h(f["reason"] or "—")}</li>'
            for f in row["findings"]
        )
        body_parts.append(f'<div class="case-subblock"><h3>判定依据与发现</h3><ul>{fli}</ul></div>')

    if row.get("case_spec"):
        body_parts.append(
            f'<div class="case-subblock"><h3>用例审阅卡（前提 / 步骤 / 预期）</h3>{_render_case_spec_html(row["case_spec"])}</div>'
        )

    if row.get("measurements"):
        mrows = "".join(
            f'<tr><td><code>{_h(x["step"] or "—")}</code></td><td><code>{_h(x["measure"] or "—")}</code></td>'
            f'<td><code>{_h(x["value"] or "—")}</code></td><td>{_h(x["raw"] or "—")}</td></tr>'
            for x in row["measurements"]
        )
        body_parts.append(
            '<div class="case-subblock"><h3>关键实读数据</h3>'
            '<div class="tbl-wrap"><table><thead><tr><th>步骤</th><th>指标</th><th>归一化值</th><th>原始值</th></tr></thead>'
            f'<tbody>{mrows}</tbody></table></div></div>'
        )

    if row.get("assertions"):
        arows = "".join(
            f'<tr><td><code>{_h(a["id"] or "—")}</code></td><td><code>{_h(a["at"] or "—")}</code></td>'
            f'<td>{_badge(a["result_label"], a["result"], mini=True)}'
            + (' <span class="badge muted mini">建议</span>' if a.get("advisory") else "")
            + f'</td><td>{_h(a["reason"] or a["desc"] or "—")}</td></tr>'
            for a in row["assertions"]
        )
        body_parts.append(
            '<div class="case-subblock"><h3>逐条断言结果</h3>'
            '<div class="tbl-wrap"><table><thead><tr><th>断言</th><th>步骤</th><th>结果</th><th>说明</th></tr></thead>'
            f'<tbody>{arows}</tbody></table></div></div>'
        )

    if row.get("evidence"):
        body_parts.append(
            f'<div class="case-subblock"><h3>结论依据截图</h3>{render_evidence_gallery(row["evidence"], suite_dir)}</div>'
        )
    else:
        body_parts.append('<div class="case-subblock"><h3>结论依据截图</h3><p class="muted-note">本条用例无关键点截图记录。</p></div>')

    return (
        f'<details class="fold case-card" id="case-{idx}" data-verdict="{_h(verdict)}"{op_attr}>'
        f'<summary>{summary_html}</summary>'
        f'<div class="case-card-body">{"".join(body_parts)}</div>'
        f'</details>'
    )


def render_suite_html(summary: dict, suite_dir: Optional[Path] = None) -> str:
    """Render a standalone offline HTML5 report for a suite execution from report_model."""
    m = build_suite_model(summary)
    counts = m["counts"]
    metrics = m["metrics"] or {}
    dur_ms = metrics.get("total_ms")
    dur_txt = f"{dur_ms / 1000:.2f}s" if isinstance(dur_ms, (int, float)) else "—"
    shots_ok = sum(1 for e in m["evidence"] if e["screenshot_status"] == "ok")
    nonpass_n = sum(1 for r in m["results"] if r.get("verdict") != "passed")
    passed_n = sum(1 for r in m["results"] if r.get("verdict") == "passed")

    kpis = [
        ("套件总评", m["verdict_label"],
         f"通过 {counts['passed']} · 失败 {counts['failed']} · 错误 {counts['error']} · 阻塞 {counts['blocked']}"),
        ("执行进度", f"{len(m['results'])} / {m['total_cases']} 已跑",
         f"待确认 {counts['pending']} · 不涉及 {counts['not_applicable']} · 未执行 {counts['not_run']}"),
        ("结论截图依据", f"{shots_ok} / {len(m['evidence'])} 张就绪",
         "每条已执行用例保留至少 1 张结论依据截图（或扣留诊断）"),
        ("总耗时与息屏保活", dur_txt, f"息屏保活：{m['keep_awake_text']}"),
    ]

    case_rows = []
    case_cards = []
    for idx, row in enumerate(m["results"], 1):
        rid = row["run_id"]
        dms = row["duration_ms"]
        dtxt = f"{dms / 1000:.2f}s" if isinstance(dms, (int, float)) else "—"
        h_href = row.get("report_html_href") or (
            safe_suite_child_report_href(rid, "report.html", run_rel=row.get("run_rel") or None) if rid else None
        )
        m_href = row.get("report_md_href") or (
            safe_suite_child_report_href(rid, "report.md", run_rel=row.get("run_rel") or None) if rid else None
        )
        sub_links = (
            f'<a href="{_h(h_href)}">HTML</a> / <a href="{_h(m_href)}">MD</a>'
            if h_href and m_href else "—"
        )
        sc_badge = f' {_badge(row["scenario"], "info", mini=True)}' if row.get("scenario") else ""
        case_rows.append(
            f'<tr><td>{idx}</td>'
            f'<td><a href="#case-{idx}" data-case-jump="case-{idx}"><code>{_h(row["case"])}</code></a>{sc_badge}</td>'
            f'<td><code>{_h(row["device"] or "—")}</code></td>'
            f'<td>{_badge(row["verdict_label"], row["verdict"])}</td><td>{_h(row["attribution"] or "—")}</td><td>{dtxt}</td>'
            f'<td>{sub_links}</td><td>{_h(row["findings_summary"] or "—")}</td></tr>'
        )
        case_cards.append(_render_suite_case_card(idx, row, suite_dir))

    toolbar_html = (
        '<div class="suite-toolbar">'
        '<div class="filter-group">'
        f'<button type="button" class="filter-pill active" data-suite-filter="all">全部 ({len(m["results"])})</button>'
        f'<button type="button" class="filter-pill" data-suite-filter="nonpass">仅看异常 ({nonpass_n})</button>'
        f'<button type="button" class="filter-pill" data-suite-filter="passed">通过 ({passed_n})</button>'
        '</div>'
        '<div class="filter-group">'
        '<button type="button" class="btn" data-suite-toggle="expand">全部展开</button>'
        '<button type="button" class="btn" data-suite-toggle="collapse">全部折叠</button>'
        '</div>'
        '</div>'
    )
    if case_cards:
        cards_body = toolbar_html + "".join(case_cards)
    else:
        cards_body = render_evidence_gallery(m["evidence"], suite_dir)

    sections = [
        _wrap_section(
            "suite_results", "1. 用例执行总览",
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>#</th><th>用例</th><th>设备</th><th>结论</th><th>归属</th><th>耗时</th><th>子报告</th><th>摘要发现</th>'
            f'</tr></thead><tbody>{"".join(case_rows)}</tbody></table></div>',
        ),
        _wrap_section("verdict_evidence", "2. 逐例明细审阅与结论截图（异常默认展开）", cards_body),
    ]
    next_sec = 3
    if m["suite_action_required"] or m["human_handoffs"]:
        parts: list[str] = []
        sar = m["suite_action_required"]
        if sar:
            items = [
                f'<li>状态（status）：<code>{_h(sar["status"] or "—")}</code> · '
                f'熔断范围（halt_scope）：<code>{_h(sar["halt_scope"] or "—")}</code> · '
                f'原因码（reason_code）：<code>{_h(sar["reason_code"] or "—")}</code></li>'
            ]
            if sar["trigger_case"] or sar["trigger_run_id"] or sar["trigger_device"]:
                items.append(
                    f'<li>触发来源：用例 <code>{_h(sar["trigger_case"] or "—")}</code> / '
                    f'运行 <code>{_h(sar["trigger_run_id"] or "—")}</code> / '
                    f'设备 <code>{_h(sar["trigger_device"] or "—")}</code></li>'
                )
            if sar.get("halted_count") is not None:
                items.append(f'<li>熔断设备数：{sar["halted_count"]}</li>')
            if sar.get("count") is not None:
                items.append(f'<li>延后核对项数：{sar["count"]}</li>')
            if sar["summary"]:
                items.append(f'<li>摘要：{_h(sar["summary"])}</li>')
            parts.append(f'<ul>{"".join(items)}</ul>')
        if m["human_handoffs"]:
            hrows = []
            for hh in m["human_handoffs"]:
                reg_txt = f"{hh['registration']}（{hh['reason']}）" if hh["reason"] else (hh["registration"] or "—")
                hrows.append(
                    f'<tr><td><code>{_h(hh["event_id"] or "—")}</code></td>'
                    f'<td><code>{_h(hh["source_record"] or "—")}</code></td>'
                    f'<td>{_h(reg_txt)}</td></tr>'
                )
            parts.append(
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th>交接事件 ID (event_id)</th><th>来源运行 (source)</th><th>登记状态</th>'
                f'</tr></thead><tbody>{"".join(hrows)}</tbody></table></div>'
            )
        sections.append(_wrap_section("suite_handoff", f"{next_sec}. 熔断与人工交接摘要", "".join(parts)))
        next_sec += 1
    if m["deferred_handovers"]:
        drows = []
        for item in m["deferred_handovers"]:
            rid = item["run_id"]
            run_rel = item.get("run_rel") or None
            h_href = safe_suite_child_report_href(rid, "report.html", run_rel=run_rel) if (rid or run_rel) else None
            m_href = safe_suite_child_report_href(rid, "report.md", run_rel=run_rel) if (rid or run_rel) else None
            links = (
                f'<a href="{_h(h_href)}">HTML</a> / <a href="{_h(m_href)}">MD</a>'
                if h_href and m_href else "—"
            )
            drows.append(
                f'<tr><td><code>{_h(item["case"])}</code></td><td><code>{_h(item["device"] or "—")}</code></td>'
                f'<td><code>{_h(rid or "—")}</code></td><td>{_badge(item["verdict"], item["verdict"])}</td>'
                f'<td><code>{_h(item["reason_code"] or "—")}</code></td>'
                f'<td>{_h(item["action_required"] or "—")}</td><td>{links}</td></tr>'
            )
        sections.append(_wrap_section(
            "deferred_handovers", f"{next_sec}. 已延后人工核对项（未中止其余独立用例）",
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>用例</th><th>设备</th><th>run_id</th><th>结论</th><th>原因码</th><th>人工核对提示</th><th>子报告</th>'
            f'</tr></thead><tbody>{"".join(drows)}</tbody></table></div>',
        ))
        next_sec += 1
    if m["halted_devices"]:
        hitems = "".join(
            f'<li>设备 <code>{_h(hd["device"] or "—")}</code>：原因码 <code>{_h(hd["reason_code"] or "—")}</code>'
            f'（触发 <code>{_h(hd["trigger_case"] or "—")}</code> / <code>{_h(hd["trigger_run_id"] or "—")}</code>）'
            + (f' · 交接事件 <code>{_h(hd["event_id"])}</code>' if hd.get("event_id") else "")
            + '</li>'
            for hd in m["halted_devices"]
        )
        sections.append(_wrap_section("halted_devices", f"{next_sec}. 已熔断设备", f'<ul>{hitems}</ul>'))
        next_sec += 1
    if m["not_run"]:
        nr = "".join(
            f'<li><code>{_h(x["case"])}</code>（设备 <code>{_h(x["device"] or "—")}</code>）</li>'
            for x in m["not_run"]
        )
        sections.append(_wrap_section("not_run", f"{next_sec}. 未执行用例", f'<ul>{nr}</ul>'))
        next_sec += 1
    if m["metrics"]:
        sections.append(_wrap_section("metrics", f"{next_sec}. 轻量维测摘要", _render_metrics_body(m["metrics"]), collapsible=True, open_by_default=False))

    return render_html_shell(
        title=f"用例集回归报告：{m['suite']}",
        subtitle=f"suite_run={m['suite_run']} · {m['done_text']}",
        verdict_text=m["verdict_label"],
        verdict_tone=m["verdict"],
        kpis=kpis,
        body_sections=sections,
        banners=m["banners"],
        footer_note="vpdtest 用例集离线单文件报告 · 原始证据见 suite_summary.json 及各子 run 目录",
    )


def render_session_html(summary: dict, session_dir: Optional[Path] = None) -> str:
    """Render a standalone offline HTML5 report for an interactive observe/act exploration session."""
    m = build_session_model(summary)
    ident = m["identity"]
    counts = m["counts"]
    metrics = m["metrics"] or {}
    shots_ok = sum(1 for e in m["evidence"] if e["screenshot_status"] == "ok")

    kpis = [
        ("会话结论", f"{m['verdict_label']} ({m['verdict']})",
         f"APP：{ident['app'] or '—'} · 设备：{ident['device'] or '—'}"),
        ("四态动作统计", f"通过 {counts['passed']} · 失败 {counts['failed']}",
         f"阻塞 {counts['blocked']} · 错误 {counts['error']} · 观测 {counts['observe']}"),
        ("结论截图依据", f"{shots_ok} / {len(m['evidence'])} 张就绪",
         f"总观测 {metrics.get('obs_count', 0)} 次 · 页面告警 {len(m['ui_alerts'])} 条"),
        ("物理动作数", str(metrics.get("actions", 0)),
         f"验证级别：{ident['validation_level'] or '—'}"),
    ]

    trail_rows = []
    for idx, row in enumerate(m["trail"], 1):
        if row["kind"] == "observe":
            oid = row["obs"] or "—"
            shot_cell = _link(row["screenshot"], oid) if row["screenshot"] else f'<code>{_h(oid)}</code>'
            trail_rows.append(
                f'<tr><td>{idx}</td><td><code>observe</code></td><td>{_h(row["label"])}</td>'
                f'<td>{_badge("observe", "muted")}</td><td>{shot_cell} ({_h(row["state"] or "—")})</td>'
                f'<td>{_h(row["screenshot_status"] or "—")}</td></tr>'
            )
        else:
            b = row["bucket"]
            badge_txt = f"{b}{row['outcome_suffix']}"
            shot_parts = []
            if row["screenshot_before"]:
                shot_parts.append(_link(row["screenshot_before"], f"前:{row['obs_before'] or 'before'}"))
            else:
                shot_parts.append(f'<code>{_h(row["obs_before"] or "—")}</code>')
            if row["screenshot_after"]:
                shot_parts.append(_link(row["screenshot_after"], f"后:{row['obs_after'] or 'after'}"))
            else:
                shot_parts.append(f'<code>{_h(row["obs_after"] or "—")}</code>')
            trail_rows.append(
                f'<tr><td>{idx}</td><td><code>{_h(row["step"] or row["kind"])}</code></td>'
                f'<td><code>{_h(row["action"])}</code> <code>{_h(row["target"])}</code></td>'
                f'<td>{_badge(badge_txt, b)}</td>'
                f'<td>{shot_parts[0]} → {shot_parts[1]}</td>'
                f'<td>{_h(row["reason"] or "—")}</td></tr>'
            )

    goal_html = f'<p><strong>探索目标：</strong>{_h(m["goal"])}</p>' if m["goal"] else ""
    sections = [
        _wrap_section("verdict_evidence", "1. 探索会话结论依据截图", goal_html + render_evidence_gallery(m["evidence"], session_dir)),
        _wrap_section(
            "trail", "2. 完整探索轨迹",
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>#</th><th>步骤</th><th>动作与目标</th><th>四态结果</th><th>前后观测与截图</th><th>说明</th>'
            f'</tr></thead><tbody>{"".join(trail_rows)}</tbody></table></div>',
        ),
    ]
    if m.get("invariant_violations"):
        iv_rows = "".join(
            f'<tr><td><code>{_h(iv["rule_id"])}</code></td>'
            f'<td>{_badge(iv["severity"], iv["severity"], mini=True)}</td>'
            f'<td><code>{_h(iv["attribution"] or "—")}</code></td>'
            f'<td><code>{_h(iv["obs_after"] or iv["obs_before"] or "—")}</code></td>'
            f'<td>{_h(iv["summary"])}</td></tr>'
            for iv in m["invariant_violations"]
        )
        sections.append(_wrap_section(
            "invariant_violations", "产品不变量违背",
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>规则</th><th>判定</th><th>归属</th><th>观测</th><th>说明</th>'
            f'</tr></thead><tbody>{iv_rows}</tbody></table></div>',
            critical=any(iv["severity"] == "failed" for iv in m["invariant_violations"]),
        ))
    if m["ui_alerts"]:
        ua_rows = "".join(
            f'<tr><td><code>{_h(u["obs"])}</code></td>'
            f'<td>{_h("；".join(u["texts"]))}</td>'
            f'<td>{_link(u["screenshot"], "screen.png") if u["screenshot"] else "无图"}</td></tr>'
            for u in m["ui_alerts"]
        )
        sections.append(_wrap_section(
            "ui_alerts", "3. 页面内异常提示（产品问题候选）",
            '<div class="tbl-wrap"><table><thead><tr><th>观测</th><th>提示文字</th><th>截图</th></tr></thead>'
            f'<tbody>{ua_rows}</tbody></table></div>',
        ))
    corrupt_n = metrics.get("corrupt_observations", 0)
    if isinstance(corrupt_n, int) and corrupt_n > 0:
        sections.append(_wrap_section(
            "metrics", "轻量维测摘要",
            f'<p class="mono">{_badge(f"跳过损坏观测：{corrupt_n}", "warn")}</p>',
            collapsible=True, open_by_default=False,
        ))

    return render_html_shell(
        title=f"探索会话报告：{m['session']}",
        subtitle=f"app={ident['app']} · device={ident['device']}",
        verdict_text=m["verdict_label"],
        verdict_tone=m["verdict"],
        kpis=kpis,
        body_sections=sections,
        banners=m["banners"],
        footer_note="vpdtest 交互探索离线单文件报告 · 原始证据见同目录 events.jsonl / steps.jsonl / obs/",
    )
