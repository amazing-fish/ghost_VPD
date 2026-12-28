"""v0.4.11 contract tests: Console UX cleanup, smart default selection, and image-free HTML snapshot export."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import vpdtest
from vpdtest.console import server


def test_version_is_v04():
    assert vpdtest.__version__.startswith("0.4.")


def test_console_page_has_v0411_controls_and_security_invariants():
    html = Path(server.PAGE).read_text(encoding="utf-8")
    for token in (
        'id="p-export-html"',
        'id="screen-toggle"',
        'id="screen-body"',
        'id="runs-toggle-console"',
        "function pickDefaultRun(runs)",
        "function buildSanitizedSnapshotHtml(doc, meta)",
        "function serializeSanitizedNode(node, inRawStyle, meta)",
        "snapshot-img-placeholder",
        "snapshot-export-banner",
        "wb-bar-spacer",
        "wb-run-id",
    ):
        assert token in html, f"missing expected token: {token}"

    assert "wb-suite-pills" not in html

    for forbidden in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "<iframe",
        "http://",
        "https://",
        "allow-same-origin",
    ):
        assert forbidden not in html, f"forbidden token in page.html: {forbidden}"

    assert html.count('nonce="{{NONCE}}"') >= 4


def _run_node(script: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js required for Console page JS behavioral tests")
    subprocess.run([node, "-e", script], check=True, capture_output=True, text=True, timeout=15)


def test_pick_default_run_skips_console_sessions():
    page = Path(server.PAGE).read_text(encoding="utf-8")
    start = page.index("  function pickDefaultRun(runs)")
    end = page.index("  let autoSelectedOnce = false;")
    fn_src = page[start:end]
    _run_node(
        fn_src
        + r"""
const assert = require('node:assert/strict');
assert.equal(pickDefaultRun([]), null);
assert.equal(pickDefaultRun(null), null);
assert.equal(pickDefaultRun([
  { run_id: 'console-20261228-142701-a7fe', kind: 'console' },
  { run_id: 'console-20261228-142600-e457', kind: 'console' },
  { run_id: 'suite-20261228-140947-04bd', kind: 'suite' },
  { run_id: 'run-20261228-140813-17ce', kind: 'run' },
]).run_id, 'suite-20261228-140947-04bd');
assert.equal(pickDefaultRun([
  { run_id: 'console-only-1', kind: 'console' },
  { run_id: 'console-only-2', kind: 'console' },
]).run_id, 'console-only-1');
assert.equal(pickDefaultRun([{ run_id: '' }, { run_id: 'run-valid', kind: 'run' }]).run_id, 'run-valid');
"""
    )


def test_runs_loaded_does_not_lock_auto_select_on_hidden_console_session():
    page = Path(server.PAGE).read_text(encoding="utf-8")
    start = page.index("  function pickDefaultRun(runs)")
    end = page.index("  async function wbPost(")
    src = page[start:end]
    _run_node(
        r"""
const assert = require('node:assert/strict');
let activeRun = null;
const listeners = {};
const loaded = [];
const clicked = [];
let visibleIds = [];
const window = { addEventListener: (ev, fn) => { (listeners[ev] ||= []).push(fn); } };
const CSS = { escape: v => v };
const $ = (id) => id === 'runs' ? {
  querySelector: (sel) => {
    const m = /^\[data-id="(.+)"\]$/.exec(sel);
    if (!m || !visibleIds.includes(m[1])) return null;
    return { click: () => clicked.push(m[1]) };
  }
} : null;
const loadView = (id) => { loaded.push(id); activeRun = id; };
"""
        + src
        + r"""
const emit = (runs) => listeners['vpd:runs-loaded'].forEach(fn => fn({ detail: { runs } }));

// Console-only poll while hidden in DOM: must NOT load or consume autoSelectedOnce.
visibleIds = [];
emit([{ run_id: 'console-1', kind: 'console' }]);
assert.equal(autoSelectedOnce, false);
assert.deepEqual(clicked, []);
assert.deepEqual(loaded, []);

// Next poll delivers a real suite run (button visible): auto-selects it cleanly.
visibleIds = ['suite-2'];
emit([{ run_id: 'console-1', kind: 'console' }, { run_id: 'suite-2', kind: 'suite' }]);
assert.equal(autoSelectedOnce, true);
assert.deepEqual(clicked, ['suite-2']);
assert.deepEqual(loaded, []);

// Reset and verify non-console fallback still selects when button isn't rendered.
autoSelectedOnce = false;
visibleIds = [];
emit([{ run_id: 'run-3', kind: 'run' }]);
assert.equal(autoSelectedOnce, true);
assert.deepEqual(loaded, ['run-3']);
"""
    )


def test_recent_runs_hides_console_noise_by_default_and_preserves_history():
    page = Path(server.PAGE).read_text(encoding="utf-8")
    constants = page[page.index("  const STATE ="):page.index("  const reduceMotion")]
    element = page[page.index("  function el("):page.index("  const log =")]
    functions = page[page.index("  const hhmmss ="):page.index("  pollStatus(); pollRuns();")]
    script = r"""
const assert = require('node:assert/strict');
class Node {
  constructor(tag = '') {
    this.tag = tag; this.children = []; this.attributes = {}; this.dataset = {};
    this.listeners = {}; this.value = ''; this.hidden = false; this.disabled = false;
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(k, v) {
    this.attributes[k] = v;
    if (k === 'data-id') this.dataset.id = v;
    if (k === 'value') this.value = v;
  }
  addEventListener(type, cb) { (this.listeners[type] ||= []).push(cb); }
  async dispatch(type) { await Promise.all((this.listeners[type] || []).map(cb => cb({ target: this }))); }
  querySelector() { return null; }
  get textContent() { return this.children.map(x => x instanceof Node ? x.textContent : String(x)).join(' '); }
  set textContent(v) { this.children = [String(v)]; }
}
const nodes = new Map(), $ = id => {
  if (!nodes.has(id)) nodes.set(id, new Node());
  return nodes.get(id);
};
const document = new Node();
document.createElement = tag => new Node(tag);
document.activeElement = null;
const CSS = { escape: v => v };
const TOKEN = 'tok';
let selected = null, lastRuns = '';
const api = async () => ({ runs: [] });
""" + constants + element + functions + r"""
const rows = [
  { run_id: 'console-2', kind: 'console', kind_label: '控制台', state: 'active', updated: 30 },
  { run_id: 'console-1', kind: 'console', kind_label: '控制台', state: 'finished', updated: 20 },
  { run_id: 'suite-1', kind: 'suite', kind_label: '用例集', state: 'finished', updated: 10, verdict: 'passed' },
];
runViews.recent.rows = rows;
renderRuns(rows);
assert.equal($('runs').children.length, 1);
assert.match($('runs').textContent, /suite-1/);
assert.doesNotMatch($('runs').textContent, /console-2/);
assert.equal($('runs-toggle-console').hidden, false);
assert.equal($('runs-toggle-console').attributes['aria-pressed'], 'false');
assert.equal($('runs-toggle-console').textContent, '含控制台会话 (2)');

showConsoleRuns = true;
renderRuns(rows);
assert.equal($('runs').children.length, 3);
assert.equal($('runs-toggle-console').attributes['aria-pressed'], 'true');

showConsoleRuns = false;
const onlyCon = rows.slice(0, 2);
runViews.recent.rows = onlyCon;
renderRuns(onlyCon);
assert.match($('runs').textContent, /当前仅有控制台会话记录/);

runScope = 'all';
runViews.all.rows = rows;
renderRuns(rows);
assert.equal($('runs').children.length, 3);
assert.equal($('runs-toggle-console').hidden, true);
"""
    _run_node(script)


def test_build_sanitized_snapshot_html_strips_scripts_images_tokens_and_inputs():
    page = Path(server.PAGE).read_text(encoding="utf-8")
    start = page.index("  const VOID_TAGS =")
    end = page.index('  if ($("p-export-html")) {')
    serializer_src = page[start:end]
    _run_node(
        'const TOKEN = "SECRET_TOK_ABC";\n'
        + serializer_src
        + r"""
const assert = require('node:assert/strict');
function elem(tag, attrs = {}, kids = [], extra = {}) {
  const attrList = Object.entries(attrs).map(([name, value]) => ({ name, value }));
  return Object.assign({
    nodeType: 1,
    tagName: tag.toUpperCase(),
    attributes: attrList,
    childNodes: kids,
    getAttribute(name) {
      const hit = attrList.find(a => a.name.toLowerCase() === String(name).toLowerCase());
      return hit ? hit.value : null;
    },
  }, extra);
}
const text = (v) => ({ nodeType: 3, nodeValue: v });
const doc = {
  documentElement: elem('html', { lang: 'zh-CN' }, [
    elem('head', {}, [
      elem('meta', { charset: 'utf-8' }),
      elem('style', { nonce: 'n123' }, [text('.box > p { color: #111; } /* ' + TOKEN + ' */')]),
      elem('script', { nonce: 'n123' }, [text('alert("bad")')]),
      elem('noscript', {}, [text('fallback')]),
    ]),
    elem('body', {}, [
      elem('div', { class: 'wrap', onclick: 'evil()' }, [
        elem('img', { src: '/stream?token=' + TOKEN, alt: '实时画面', srcset: '/x.png 2x' }, [], { naturalWidth: 1080, naturalHeight: 2340 }),
        elem('a', { href: '/runs/run-1/report.html?token=QUERY_SECRET_999&foo=1' }, [text('打开报告 <OK> & ' + TOKEN)]),
        elem('input', { type: 'text', value: 'user-typed-secret', placeholder: '输入' }),
        elem('textarea', { value: 'ta-attr' }, [text('ta-body-secret')]),
        elem('br'),
      ]),
    ]),
  ]),
};
const out = buildSanitizedSnapshotHtml(doc, {
  exportedAt: '2026-12-28 15:00:00',
  device: 'hdc:2SR0225303002019',
  selectedRun: 'suite-20261228-140947-04bd',
  token: TOKEN,
});
assert.match(out, /^<!doctype html>\n<html lang="zh-CN">/);
assert.match(out, /<\/html>$/);
assert.match(out, /<meta charset="utf-8">/);
assert.doesNotMatch(out, /<\/meta>/);
assert.match(out, /<br>/);
assert.doesNotMatch(out, /<\/br>/);
assert.doesNotMatch(out, /<script/i);
assert.doesNotMatch(out, /<noscript/i);
assert.doesNotMatch(out, /<img/i);
assert.doesNotMatch(out, /nonce=/i);
assert.doesNotMatch(out, /onclick=/i);
assert.doesNotMatch(out, /srcset=/i);
assert.doesNotMatch(out, /SECRET_TOK_ABC/);
assert.doesNotMatch(out, /QUERY_SECRET_999/);
assert.doesNotMatch(out, /user-typed-secret/);
assert.doesNotMatch(out, /ta-attr/);
assert.doesNotMatch(out, /ta-body-secret/);
assert.match(out, /\.box > p \{ color: #111; \}/);
assert.match(out, /snapshot-export-banner/);
assert.match(out, /suite-20261228-140947-04bd/);
assert.match(out, /snapshot-img-placeholder/);
assert.match(out, /\[图片已脱敏移除 · 实时画面 \(1080×2340\)\]/);
assert.match(out, /href="#"/);
assert.match(out, /data-href-scrubbed="\/runs\/run-1\/report\.html\?token=REDACTED&amp;foo=1"/);
assert.match(out, /打开报告 &lt;OK&gt; &amp; REDACTED/);
assert.match(out, /<\/div><\/body><\/html>$/);
"""
    )
