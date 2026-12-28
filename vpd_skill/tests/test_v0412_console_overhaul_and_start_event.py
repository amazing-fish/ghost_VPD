"""v0.4.12 contract tests: start_event title recovery, suite findings enrichment, and Console overhaul."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import vpdtest
from vpdtest import report_model
from vpdtest.console import progress, server
from vpdtest.util import append_jsonl


def test_version_is_v04():
    assert vpdtest.__version__.startswith("0.4.")


def test_progress_recovers_run_and_suite_titles_after_device_auto_switched(tmp_path):
    rdir = tmp_path / "run-20261228-140813-17ce"
    append_jsonl(
        rdir / "events.jsonl",
        {
            "event": "device_auto_switched",
            "switches": [{"requested": "hdc:OLD", "source": "config", "resolved": "hdc:NEW"}],
        },
    )
    append_jsonl(
        rdir / "events.jsonl",
        {
            "event": "run_start",
            "case": "TC-QK-250",
            "title": "进入 VPD 首页",
            "steps": ["S1", "S2"],
        },
    )
    append_jsonl(rdir / "events.jsonl", {"event": "step_done", "step": "S1", "outcome": "passed"})
    append_jsonl(rdir / "events.jsonl", {"event": "run_end", "verdict": "passed"})

    summary = progress.summarize(rdir)
    assert summary["title"] == "TC-QK-250"
    assert summary["case_title"] == "进入 VPD 首页"
    assert summary["total"] == 2
    assert summary["done"] == 1
    assert summary["verdict"] == "passed"

    sdir = tmp_path / "suite-20261228-140947-04bd"
    append_jsonl(
        sdir / "events.jsonl",
        {
            "event": "device_auto_switched",
            "switches": [{"requested": "hdc:OLD", "source": "config", "resolved": "hdc:NEW"}],
        },
    )
    append_jsonl(
        sdir / "events.jsonl",
        {
            "event": "suite_start",
            "suite": "v04_qiankun_regression",
            "total": 14,
        },
    )
    append_jsonl(sdir / "events.jsonl", {"event": "case_done", "case": "TC-QK-240", "verdict": "passed"})
    append_jsonl(sdir / "events.jsonl", {"event": "suite_end", "completed": True})

    s_sum = progress.summarize(sdir)
    assert s_sum["title"] == "v04_qiankun_regression"
    assert s_sum["total"] == 14
    assert s_sum["done"] == 1


def test_build_suite_model_dedups_findings_and_enriches_passed_rows():
    suite_doc = {
        "suite": "v04_qiankun_regression",
        "completed": True,
        "counts": {"passed": 3, "failed": 1},
        "results": [
            {
                "case": "TC-DUP",
                "verdict": "passed",
                "findings": [
                    {"reason": "实测文本符合声明的空缺占位格式（L1层-车位）"},
                    {"reason": "实测文本符合声明的空缺占位格式（L1层-车位）"},
                ],
            },
            {
                "case": "TC-MEAS",
                "verdict": "passed",
                "measurements": [
                    {"measure": "park_name", "value": "金桥出口加工区"},
                    {"measure": "park_name_dup", "value": "金桥出口加工区"},
                    {"measure": "spots", "value": "748 个"},
                    {"measure": "floors", "value": "L1、B1"},
                    {"measure": "extra", "value": "ignored"},
                ],
            },
            {
                "case": "TC-ASSERT",
                "verdict": "passed",
                "assertions": [
                    {"id": "A1", "result": "pass"},
                    {"id": "A2", "result": "pass"},
                    {"id": "A3", "result": "not_applicable"},
                ],
            },
            {
                "case": "TC-FAIL",
                "verdict": "failed",
                "attribution": "product",
                "findings": [{"reason": "offline err"}],
            },
        ],
    }
    model = report_model.build_suite_model(suite_doc)
    by_case = {r["case"]: r for r in model["results"]}
    assert by_case["TC-DUP"]["findings_summary"] == "实测文本符合声明的空缺占位格式（L1层-车位）"
    assert by_case["TC-MEAS"]["findings_summary"] == "金桥出口加工区 · 748 个 · L1、B1"
    assert by_case["TC-ASSERT"]["findings_summary"] == "2/3 项断言通过"
    assert by_case["TC-FAIL"]["findings_summary"] == "offline err"


def test_page_html_has_v0412_controls_and_security_invariants():
    html = Path(server.PAGE).read_text(encoding="utf-8")
    for token in (
        'id="handoff-banner-ack"',
        "screen-collapsed",
        "wb-footnote",
        "wb-expand-btn",
        "wb-detail-row",
        "function fmtKeepAwake(txt)",
        "function tabsForView(view)",
        "function suiteRowSummary(r)",
        "async function ackAllHandoffs()",
    ):
        assert token in html, f"missing expected token: {token}"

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


def test_console_v0412_formatting_tabs_expandable_rows_footnote_and_gallery():
    page = Path(server.PAGE).read_text(encoding="utf-8")
    wb_start = page.index("  const VERIFIED =")
    wb_end = page.index("  async function loadView(")
    wb_src = page[wb_start:wb_end]
    script = r"""
const assert = require('node:assert/strict');
class Node {
  constructor(tag = '') {
    this.tag = tag; this.children = []; this.attributes = {}; this.className = '';
    this.listeners = {}; this.hidden = false; this.textContent_ = null;
  }
  append(...kids) {
    for (const k of kids) if (k != null) this.children.push(k);
  }
  replaceChildren(...kids) {
    this.children = [];
    this.append(...kids);
  }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return this.attributes[k] || null; }
  addEventListener(type, cb) { (this.listeners[type] ||= []).push(cb); }
  click() { (this.listeners.click || []).forEach(cb => cb({ target: this })); }
  get textContent() {
    if (this.textContent_ !== null) return this.textContent_;
    return this.children.map(x => x instanceof Node ? x.textContent : String(x)).join('');
  }
  set textContent(v) { this.textContent_ = String(v); }
}
const nodes = new Map(), $ = (id) => {
  if (!nodes.has(id)) nodes.set(id, new Node('div'));
  return nodes.get(id);
};
const document = { createElement: (t) => new Node(t), addEventListener: () => {} };
const TOKEN = 'synthetic-tok';
function findAll(root, pred, out = []) {
  if (!(root instanceof Node)) return out;
  if (pred(root)) out.push(root);
  for (const c of root.children) findAll(c, pred, out);
  return out;
}
""" + wb_src + r"""
assert.equal(fmtMs(41200), '41.2s');
assert.equal(fmtMs(787020), '13分7秒');
assert.equal(fmtMs(119600), '2分0秒');
assert.equal(fmtKeepAwake('applied（15 min / 900000 ms）'), '已保活 15 分钟');
assert.equal(fmtKeepAwake('disabled'), 'disabled');

const suiteView = {
  run_id: 'suite-1',
  kind: 'suite',
  model_kind: 'suite',
  verify: 'delta',
  has_report_html: true,
  summary: { tail: [] },
  model: {
    suite_name: 'v04_qiankun_regression',
    verdict: 'passed',
    verdict_label: '全部通过',
    counts: { passed: 1, failed: 0, error: 0, blocked: 0, pending: 0, not_run: 0 },
    metrics: { total_ms: 787020 },
    keep_awake_text: 'applied（15 min / 900000 ms）',
    banners: [
      { code: 'local_retention_notice', severity: 'warn', title: '本地留存红线', message: '勿上传' },
      { code: 'deferred_handovers', severity: 'warn', title: '延后人工核对', message: '1 条延后' },
    ],
    results: [
      {
        case: 'TC-QK-240',
        case_title: '停车场名称',
        verdict: 'passed',
        verdict_label: '通过',
        attribution: '',
        duration_ms: 41200,
        findings_summary: '',
        case_spec: { goal: '核验停车场名称', preconditions: ['已登录'], steps: ['S1'], expected: ['A1'] },
        measurements: [{ measure: 'park_name', value: '金桥出口加工区' }],
        assertions: [{ id: 'A1', result: 'pass', result_label: '通过', desc: '非空名称', reason: 'ok' }],
        evidence: [
          {
            role: 'TC-QK-240 (passed)',
            result: 'passed',
            result_label: '通过',
            obs_id: 'obs-0016',
            state: 'unknown',
            foreground: 'com.yinwang.qiankunapp.hm',
            screenshot_status: 'ok',
            screenshot: 'cases/01_TC-QK-240/obs/obs-0016/screen.png',
            screen_cover: { present: true },
          },
        ],
      },
    ],
    evidence: [
      {
        role: 'TC-QK-240 (passed)',
        result: 'passed',
        result_label: '通过',
        obs_id: 'obs-0016',
        state: 'unknown',
        foreground: 'com.yinwang.qiankunapp.hm',
        screenshot_status: 'ok',
        screenshot: 'cases/01_TC-QK-240/obs/obs-0016/screen.png',
        screen_cover: { present: true },
      },
    ],
  },
};

assert.deepEqual(tabsForView(suiteView).map(x => x[0]), ['overview', 'evidence', 'tail']);
assert.equal(tabsForView({ model_kind: 'run' }).length, 6);

renderWorkbench(suiteView);
const wb = $('workbench');

// local_retention_notice sits in .wb-footnote, NOT .wb-banner; real banners stay in .wb-banner
const banners = findAll(wb, n => n.className === 'wb-banner');
assert.equal(banners.length, 1);
assert.equal(banners[0].getAttribute('data-banner'), 'deferred_handovers');
const footnotes = findAll(wb, n => n.className === 'wb-footnote');
assert.equal(footnotes.length, 1);
assert.equal(footnotes[0].getAttribute('data-banner'), 'local_retention_notice');

// Keep-awake and duration formatted human-readably
assert.match(wb.textContent, /13分7秒/);
assert.match(wb.textContent, /已保活 15 分钟/);

// Suite overview hides empty 归因 column and does NOT dump gallery cards below table
const headers = findAll(wb, n => n.tag === 'th').map(n => n.textContent);
assert.ok(!headers.includes('归因'));
assert.ok(headers.includes('详情'));
assert.equal(findAll(wb, n => n.className === 'wb-gallery').length, 0);

// Client fallback populates measurement summary when findings_summary is empty
assert.match(wb.textContent, /金桥出口加工区/);

// Expanding inline detail row reveals goal, measurements, assertions, and cleaned gallery
const expandBtn = findAll(wb, n => n.className === 'wb-expand-btn')[0];
assert.equal(expandBtn.getAttribute('aria-expanded'), 'false');
expandBtn.click();
assert.equal(findAll(wb, n => n.className === 'wb-detail-row').length, 1);
const detailText = findAll(wb, n => n.className === 'wb-detail-row')[0].textContent;
assert.match(detailText, /核验停车场名称/);
assert.doesNotMatch(detailText, /\(passed\)/);
assert.doesNotMatch(detailText, /页面：unknown/);
assert.doesNotMatch(detailText, /前台：/);
assert.doesNotMatch(detailText, /整屏：有/);

// Dedicated evidence tab renders the cleaned gallery
const evTab = findAll(wb, n => n.className === 'wb-tab' && n.textContent.startsWith('关键点截图'))[0];
evTab.click();
assert.equal(findAll(wb, n => n.className === 'wb-gallery').length, 1);
"""
    _run_node(script)
