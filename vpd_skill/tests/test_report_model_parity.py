"""NK3 PR-W1 parity tests for report_model.py, report.py (MD), and report_html.py (offline HTML)."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import re

from vpdtest import report, report_html, report_model

_EXTERNAL_URL_RE = re.compile(r"(?:https?:)?//", re.IGNORECASE)


def _full_run_fixture(tmp_path: Path) -> dict:
    obs_dir = tmp_path / "obs" / "obs-0001"
    obs_dir.mkdir(parents=True, exist_ok=True)
    (obs_dir / "screen.png").write_bytes(b"\x89PNG\r\n\x1a\nkeypoint")
    return {
        "run_id": "run-parity-001",
        "skill_version": "0.4.0",
        "validation_level": "real_device",
        "goal": "验证报告模型完整对齐",
        "informal": True,
        "device": {"model": "Mate 70", "os": "HarmonyOS 5"},
        "device_spec": "hdc:dev-001",
        "app": {"bundle": "com.example.demo", "version": "3.2.1"},
        "layout": {
            "profile": {"width_vp": 440, "width_class": "compact", "wide": False, "window_px": [1320, 2848], "density": 3},
            "display": {"device_form": "foldable", "fold_status": "FOLDED"},
            "seen": {"compact": 3, "expanded": 1},
        },
        "case": {
            "id": "TC-PARITY-01",
            "title": "全量报告对齐用例",
            "version": 4,
            "hash": "deadbeef1234",
            "status": "draft",
            "spec": {
                "goal": "核验报告顶部用例审阅卡对齐",
                "preconditions": ["已登录测试账号且设备在线"],
                "steps": [{"id": "S1", "action": "wait", "desc": "等待目标首页就绪"}],
                "expected": [{"id": "A1", "at": "S1", "desc": "首页核心入口完整可见"}],
            },
        },
        "policy": {"version": "p1"},
        "overlay": {"version": 7, "trial": "exp-trial-9"},
        "started": "2026-12-21T01:00:00Z",
        "finished": "2026-12-21T01:01:20Z",
        "actions": 5,
        "keep_awake": {"status": "applied", "effective_ms": 900_000},
        "asset_review": {
            "state": "revoked",
            "use": "regression",
            "record": {"reviewer": "alice", "ts": "2026-12-20T00:00:00Z", "basis": "review-1"},
            "lineage_issues": [{"problem": "源码已变更"}],
            "revocation": {"reviewer": "bob", "ts": "2026-12-21T00:00:00Z", "basis": "revoke-reason"},
        },
        "preflight": {
            "ok": False,
            "checks": [{"check": "app_installed", "ok": False, "error_class": "not_found", "value": "missing"}],
        },
        "env": {
            "ok": False,
            "unmet": [
                {"key": "layout.device_form", "required": "bar", "actual": "foldable"},
                {"key": "secret.api_key", "required": "present", "actual": "missing"},
                {"key": "authorize.vehicle_motion", "required": "true", "actual": "false"},
            ],
        },
        "authorized": ["cache_clear", "vehicle_motion"],
        "authorization_sources": {"cache_clear": "task_policy", "vehicle_motion": "cli"},
        "supervision": {"supervisor": "supervisor-lin", "supervised_granted": ["vehicle_motion"]},
        "safety_stops": [
            {
                "trigger": "assertion_timeout",
                "confirmed_stopped": False,
                "armed_since": "2026-12-21T01:00:30Z",
                "elapsed_s": 12.5,
                "steps": [{"id": "STOP-1", "action": "tap_stop", "outcome": "error"}],
            }
        ],
        "measurements": [{"step": "S1", "name": "speed", "value": 42, "unit": "km/h", "raw": "42km/h"}],
        "verdict_evidence": [
            {
                "role": "terminal",
                "result": "failed",
                "obs_id": "obs-0001",
                "state": "home",
                "foreground": "com.example.demo",
                "screenshot": "obs/obs-0001/screen.png",
                "screenshot_status": "ok",
                "sha256": "abc123sha",
                "reason": "终态截图证据",
                "fallback_from_corrupt": True,
                "corrupt_observations_skipped": ["obs-0003", "obs-0002"],
            }
        ],
        "verdict": {
            "verdict": "blocked",
            "label": "阻塞",
            "attribution": "tool",
            "attribution_label": "工具",
            "product_verdict": "failed",
            "product_failed": True,
            "recovered": True,
            "adapted": True,
            "failure_signature": "sig-actual",
            "product_status_stale": {"note": "产品基线已过期，请刷新"},
            "known_issue": {"ref": "BUG-123", "note": "已知问题说明", "expected_signature": "sig-expected"},
            "execution": {
                "status": "error",
                "errors": [
                    {"stage": "experience", "error_class": "io_error", "error": "disk full"},
                    {"kind": "cleanup", "step": "C1.1", "error_class": "timeout", "error": "cleanup hang"},
                ],
            },
            "alerts": [{"kind": "safety_stop", "trigger": "STOP-1", "action_required": "立即现场接管车辆"}],
            "findings": [
                {
                    "result": "error",
                    "step": "S1",
                    "attribution": "tool",
                    "reason": "执行器超时",
                    "stage": "dispatch",
                    "error_class": "timeout",
                    "error": "rpc timed out",
                    "evidence": "obs-0001",
                }
            ],
            "not_verified": [{"id": "A2", "at": "S2", "reason": "前置失败未到达"}],
            "first_anomaly": {
                "step": "S1",
                "attempt": 1,
                "status": "post_mismatch",
                "obs_before": "obs-0001",
                "obs_after": "obs-0002",
                "detail": {
                    "post": {"expected": "detail_page", "observed": "home", "interrupts": [{"id": "INT-1"}]},
                    "locate": {
                        "attempts": [{"index": 0, "kind": "text", "value": "提交", "status": "not_found", "matches": 0}],
                        "blocking_dialogs": [["系统弹窗标题", "关闭"]],
                    },
                    "dispatch": {"executor_ok": False, "error_class": "transport_lost", "error": "socket closed"},
                },
            },
            "coverage": {
                "assertions": [{"id": "A1"}, {"id": "A2"}, {"id": "A3"}],
                "verified": ["A1"],
                "not_applicable": ["A3"],
                "unverified": ["A2"],
            },
            "suggestions": [{"id": "UX-1", "desc": "按钮对比度偏低", "reason": "弱光环境下识别困难"}],
        },
        "capability_preconditions": [
            {
                "step_id": "CAP1",
                "capability": "logged_in",
                "outcome": "passed",
                "capability_status": "ready",
                "actions": 1,
                "final_obs": "obs-0001",
                "reason": "已复用登录态",
            }
        ],
        "steps": [
            {
                "step_id": "S1",
                "action": "flow",
                "outcome": "passed_after_recovery",
                "final_obs": "obs-0001",
                "attempts": [
                    {
                        "locate": {"status": "found", "strategy_kind": "text", "strategy_index": 0},
                        "transient": {
                            "status": "captured",
                            "capture_id": "cap-01",
                            "manifest": "obs/obs-0001/transient.json",
                            "largest_observed_gap_s": 0.25,
                            "dropped_frames": 1,
                            "frames": [{"phase": "after", "t": 0.1, "path": "obs/obs-0001/t1.png", "sha256": "tsha1"}],
                        },
                    }
                ],
                "recoveries": [{"action": "dismiss_dialog", "performed": True}],
                "condition": {
                    "status": "true",
                    "condition": "ready",
                    "source": "obs",
                    "obs": "obs-0001",
                    "ts": "2026-12-21T01:00:05Z",
                    "scope": {"app": "demo"},
                    "reason": "满足前置",
                },
                "sub_steps": [
                    {
                        "step_id": "S1.1",
                        "action": "monitor",
                        "outcome": "passed",
                        "attempts": [{"status": "passed"}],
                        "final_obs": "obs-0001",
                        "monitor": {
                            "samples": 2,
                            "duration_s": 1.0,
                            "stopped_by": "duration",
                            "states": ["home", "detail"],
                            "hits": {"toast": {"count": 1, "first_t": 0.5, "text": "已提交"}},
                            "timeline": [
                                {"t": 0.0, "state": "home", "new_texts": ["初始"], "hits": [], "obs": "obs-0001"},
                                {"t": 0.5, "state": "detail", "new_texts": ["已提交"], "hits": ["toast"], "obs": "obs-0001"},
                            ],
                        },
                    }
                ],
            }
        ],
        "cleanup": [
            {
                "step_id": "C1",
                "action": "restore",
                "outcome": "skipped",
                "required": True,
                "reason": "清理未执行",
                "attempts": [],
                "final_obs": None,
            }
        ],
        "assertions": [
            {
                "id": "A1",
                "advisory": False,
                "desc": "断言已验证",
                "result": "pass",
                "verified": True,
                "oracle": {"items": [{"id": "O-1", "status": "confirmed"}]},
                "evidence": {"obs": "obs-0001", "screenshot": "obs/obs-0001/screen.png"},
                "reason": "匹配成功",
            },
            {
                "id": "A2",
                "advisory": False,
                "desc": "断言未验证",
                "result": "not_run",
                "verified": False,
                "guard": {
                    "records": [
                        {
                            "status": "false",
                            "condition": "flag_a",
                            "source": "obs",
                            "obs": "obs-0001",
                            "ts": "2026-12-21T01:00:10Z",
                            "scope": {},
                            "reason": "未满足",
                        }
                    ]
                },
                "oracle_refs": ["O-2"],
                "evidence": {"obs": None},
                "reason": "跳过",
            },
            {
                "id": "A3",
                "advisory": True,
                "desc": "历史记录缺失verified字段",
                "result": "pending",
                "oracle_refs": [],
                "evidence": {},
                "reason": "legacy",
            },
        ],
        "ui_alerts": [{"ts": "2026-12-21T01:00:40Z", "obs": "obs-0001", "texts": ["网络异常，请重试"]}],
        "knowledge_used": [{"id": "K-1", "use": "oracle", "applicability": "yes", "rationale": "版本匹配"}],
        "knowledge_snapshot": [
            {"id": "K-1", "status": "confirmed", "applicability": {"status": "applicable"}},
            {"id": "K-2", "status": "draft", "applicability": {"status": "unknown"}},
        ],
        "facts": {"app": "demo", "app_version": "3.2.1", "device_form": "foldable", "region": "cn"},
        "experience_candidates": ["exp-cand-001"],
        "system_dialogs": [
            {"ts": "2026-12-21T01:00:02Z", "status": "dismissed", "dialog": "perm_dlg", "reason": "自动关闭", "screen_tree": "obs/obs-0001/cover/screen_tree.json"}
        ],
        "metrics": {
            "total_ms": 80_000,
            "obs_count": 4,
            "verdict_screenshots_ok": 1,
            "verdict_evidence_count": 1,
            "screenshots": {"ok": 1, "withheld": 0, "error": 0, "skipped": 0},
            "trees": {"ok": 4, "empty": 0, "stale": 0, "error": 0},
            "dispatches": 5,
            "retries": 1,
            "recoveries": 1,
            "ui_alerts": 1,
            "phase_ms": {"preflight": 120, "run": 79_000},
            "corrupt_observations": 2,
        },
    }


def test_run_full_section_and_banner_parity_without_mutation(tmp_path):
    run = _full_run_fixture(tmp_path)
    original = deepcopy(run)

    model = report_model.build_run_model(run)
    # JSON-serializable for future Console /api/runs/<id>/view
    serialized = json.dumps(model.to_dict(), ensure_ascii=False)
    assert '"schema_version": 1' in serialized

    assert set(model.section_presence.keys()) == set(report_model.RUN_SECTION_ORDER)
    assert all(model.section_presence.values())
    assert {b.code for b in model.banners} == set(report_model.BANNER_CODES)

    md = report.render_run(run)
    html_out = report_html.render_run_html(run, tmp_path)

    # Input immutability
    assert run == original

    # Every canonical section and banner emitted in HTML
    for sid in report_model.RUN_SECTION_ORDER:
        assert f'data-section="{sid}"' in html_out, f"missing HTML section {sid}"
    for bcode in report_model.BANNER_CODES:
        assert f'data-banner="{bcode}"' in html_out, f"missing HTML banner {bcode}"

    # Key parity checks across BOTH MD and HTML
    shared_tokens = [
        "用例审阅卡（前提 / 步骤 / 预期）",
        "核验报告顶部用例审阅卡对齐",
        "已登录测试账号且设备在线",
        "等待目标首页就绪",
        "首页核心入口完整可见",
        "report-for-human@v2.1.0",
        "严禁上传",
        "立即现场接管车辆",
        "经验候选生成未完成",
        "产品状态",
        "BUG-123",
        "sig-expected",
        "sig-actual",
        "非正式运行",
        "源码已变更",
        "审核已撤销",
        "exp-trial-9",
        "FOLDED",
        "已从损坏观测回退",
        "obs-0003",
        "obs-0002",
        "rpc timed out",
        "前置失败未到达",
        "layout.device_form",
        "cap-01",
        "tsha1",
        "42 km/h",
        "cache_clear",
        "supervisor-lin",
        "未能确认已停止，需现场人工接管",
        "已提交",
        "未登记弹窗遮挡：系统弹窗标题 / 关闭",
        "transport_lost",
        "汇总 1",
        "dismiss_dialog:已执行",
        "text#0",
        "O-1(confirmed)",
        "历史记录未提供",
        "未验证覆盖",
        "网络异常，请重试",
        "K-2",
        "UX-1",
        "exp-cand-001",
        "perm_dlg",
        "跳过损坏观测",
    ]
    for tok in shared_tokens:
        assert tok in md, f"missing MD token: {tok}"
        assert tok in html_out, f"missing HTML token: {tok}"

    # Execution status + product_failed indicator in HTML header/KPI
    assert "执行状态：error" in html_out
    assert "另有产品失败" in html_out
    # 3-state verified_state attribute
    assert 'data-verified-state="verified"' in html_out
    assert 'data-verified-state="unverified"' in html_out
    assert 'data-verified-state="legacy_missing"' in html_out
    # Key-point screenshot inlined once (appears in both src and data-zoom-src on that single card);
    # transient frame is NOT inlined as a data URI.
    assert html_out.count('<img src="data:image/png;base64,') == 1
    assert 'data:image/png;base64,' not in html_out.split('data-section="transient_captures"', 1)[1].split("</section>", 1)[0]
    # Collapsible defaults + print expansion handler
    assert '<section class="section" data-section="metrics" id="sec-metrics"><details class="fold">' in html_out
    assert '<section class="section" data-section="steps" id="sec-steps"><details class="fold" open>' in html_out
    assert "beforeprint" in html_out
    # Zero external URLs
    assert not _EXTERNAL_URL_RE.search(html_out)


def test_run_steps_collapse_when_over_25_and_optional_system_dialogs_omitted():
    steps = [
        {"step_id": f"S{i}", "action": "wait", "outcome": "passed", "attempts": [], "final_obs": None}
        for i in range(26)
    ]
    run = {
        "run_id": "run-sparse",
        "case": {"id": "TC-SPARSE", "hash": "0000"},
        "validation_level": "offline_replay",
        "device": {"model": None, "os": None},
        "device_spec": None,
        "app": {"bundle": "demo", "version": None},
        "policy": {"version": "p1"},
        "overlay": {"version": 0},
        "actions": 0,
        "preflight": {"ok": True, "checks": []},
        "env": {"ok": True, "unmet": []},
        "verdict": {"verdict": "pending", "label": "待确认", "findings": []},
        "steps": steps,
        "cleanup": [],
        "assertions": [],
        "system_dialogs": [],
    }
    md = report.render_run(run)
    html_out = report_html.render_run_html(run)
    assert "system_dialogs" not in html_out
    assert "## 系统弹窗介入记录" not in md
    assert '<section class="section" data-section="steps" id="sec-steps"><details class="fold">' in html_out
    # Zero literal None leaks
    for bad in ("vNone", ">None<", "(None)", "None / None", "None</span>"):
        assert bad not in html_out, f"leaked {bad} in HTML"
        assert bad not in md, f"leaked {bad} in MD"


def test_sibling_modes_parity_and_d4_suite_fields(tmp_path):
    # 1. Explore parity + corrupt fallback + transition screenshot link
    exp = {
        "run_id": "exp-001",
        "app": "demo",
        "start": "home",
        "goal": "探索全量字段",
        "actions": 1,
        "budget": 5,
        "validation_level": "offline_replay",
        "exit": {"reason": "done", "source_step": "E1"},
        "verdict": {"verdict": "passed", "label": "通过"},
        "verdict_evidence": [{
            "role": "terminal", "result": "passed", "obs_id": "obs-0001", "screenshot_status": "unavailable",
            "fallback_from_corrupt": True, "corrupt_observations_skipped": ["obs-0009"],
        }],
        "coverage": {
            "declared": ["home", "settings"],
            "visited_declared": ["home"],
            "unvisited_declared": ["settings"],
            "unknown_states": ["mystery_page"],
            "supervised_entries": [{"state": "home", "label": "开车"}],
            "disclaimer": "仅覆盖已观察范围",
        },
        "transitions": [{"id": "T1", "from": "home", "label": "更多", "to": "mystery_page", "to_declared": False, "obs_before": "obs-0001", "obs_after": "obs-0002"}],
        "skipped": [
            {"state": "home", "label": "开车", "supervised": True, "deny_class": "vehicle_motion"},
            {"state": "home", "label": "退出账号", "supervised": False, "reason": "危险操作"},
        ],
        "anomalies": ["异常文案"],
        "metrics": {"total_ms": 1200, "obs_count": 2, "verdict_screenshots_ok": 0, "verdict_evidence_count": 1, "screenshots": {}, "corrupt_observations": 1},
    }
    exp_md = report.render_exploration(exp)
    exp_html = report_html.render_exploration_html(exp, tmp_path)
    for tok in ("obs-0009", "settings", "mystery_page", "仅覆盖已观察范围", "obs/obs-0002/screen.png", "vehicle_motion", "危险操作", "跳过损坏观测"):
        assert tok in exp_md, f"missing explore MD: {tok}"
        assert tok in exp_html, f"missing explore HTML: {tok}"
    assert not _EXTERNAL_URL_RE.search(exp_html)

    # 2. Suite D4 fields + empty suite pending + neutral not_run heading
    empty_suite = {
        "suite": "empty", "suite_run": "suite-empty", "completed": True,
        "counts": {}, "results": [], "not_run": [],
    }
    assert "空套件（无用例）" in report_html.render_suite_html(empty_suite)
    assert "全部通过" not in report_html.render_suite_html(empty_suite)

    d4_suite = {
        "suite": "d4", "suite_run": "suite-d4", "completed": False,
        "counts": {"passed": 1, "error": 1, "not_run": 1},
        "suite_action_required": {"halt_scope": "fatal_device", "reason_code": "device_offline"},
        "deferred_handovers": [{
            "case": "TC-ISO", "device": "hdc:d2", "run_id": "run-iso", "verdict": "error",
            "reason_code": "step_error_isolated", "action_required": "延后核对单用例",
        }],
        "halted_devices": [{
            "device": "hdc:d1", "reason_code": "device_offline",
            "trigger_case": "TC-OFF", "trigger_run_id": "run-off",
        }],
        "results": [{"case": "TC-OK", "device": "hdc:d2", "run_id": "run-ok", "verdict": "passed", "metrics": {"total_ms": 500}}],
        "not_run": [{"case": "TC-NEXT", "device": "hdc:d1"}],
        "verdict_evidence": [{
            "role": "summary", "result": "error", "obs_id": "obs-0001", "screenshot_status": "unavailable",
            "fallback_from_corrupt": True, "corrupt_observations_skipped": ["obs-0010"],
        }],
    }
    s_md = report.render_suite(d4_suite)
    s_html = report_html.render_suite_html(d4_suite, tmp_path)
    for tok in ("已延后人工核对项", "step_error_isolated", "延后核对单用例", "已熔断设备", "device_offline", "run-off", "obs-0010"):
        assert tok in s_md
        assert tok in s_html
    assert "未执行用例（因人工接管" not in s_html
    assert "未执行用例" in s_html and "未执行用例" in s_md
    assert not _EXTERNAL_URL_RE.search(s_html)

    # 3. Session ui_alerts + before/after screenshots + clean outcome=None/""
    sess = {
        "session": "sess-01", "goal": "交互探索", "verdict": "blocked", "label": "阻塞",
        "identity": {"app": "demo", "bundle": "com.example.demo", "device": "hdc:d1", "validation_level": "offline_replay"},
        "counts": {"observe": 1, "passed": 1, "failed": 0, "blocked": 1, "error": 0},
        "metrics": {"obs_count": 2, "actions": 2},
        "verdict_evidence": [],
        "trail": [
            {"kind": "observe", "obs": "obs-0001", "state": "home", "screenshot": "obs/obs-0001/screen.png", "screenshot_status": "ok"},
            {
                "kind": "blocked", "bucket": "blocked", "outcome": "", "action": "tap", "select": "btn",
                "obs": ["obs-0001", "obs-0002"],
                "screenshot_before": "obs/obs-0001/screen.png",
                "screenshot_after": "obs/obs-0002/screen.png",
                "screenshot_status": "ok", "reason": "blocked reason",
            },
            {
                "kind": "act", "bucket": "passed", "outcome": None, "action": "tap", "select": "ok",
                "obs": ["obs-0002", None], "screenshot_status": "unavailable", "reason": "",
            },
        ],
        "ui_alerts": [{"obs": "obs-0002", "texts": ["会话异常弹窗"], "screenshot": "obs/obs-0002/screen.png"}],
    }
    sess_md = report.render_session(sess)
    sess_html = report_html.render_session_html(sess, tmp_path)
    for tok in ("会话异常弹窗", "obs/obs-0001/screen.png", "obs/obs-0002/screen.png"):
        assert tok in sess_md
        assert tok in sess_html
    assert "(None)" not in sess_md and "(None)" not in sess_html
    assert "()" not in sess_md
    trail_html = sess_html.split('data-section="trail"', 1)[1].split("</section>", 1)[0]
    assert "()" not in trail_html
    assert "blocked</span>" in trail_html
    assert not _EXTERNAL_URL_RE.search(sess_html)

    # 4. Diagnostic fallback banner + zero external URLs
    diag_html = report_html.render_diagnostic_html({
        "run_id": "run-crash", "state": "tool_error", "error_type": "RuntimeError", "phase": "step", "step": "S1",
        "safety": {"safety_hold": None, "motion_armed": False},
        "last_evidence": {
            "obs_id": "obs-0001", "screenshot_status": "unavailable",
            "fallback_from_corrupt": True, "corrupt_observations_skipped": ["obs-0002"],
        },
    }, tmp_path)
    assert 'data-banner="corrupt_evidence_fallback"' in diag_html
    assert "obs-0002" in diag_html
    assert ">None<" not in diag_html
    assert not _EXTERNAL_URL_RE.search(diag_html)


def test_xss_escaping_and_unsafe_href_rejection(tmp_path):
    xss = '<script>alert(1)</script><img src=x onerror=alert(2)>'
    run = _full_run_fixture(tmp_path)
    run["goal"] = xss
    run["verdict"]["alerts"][0]["action_required"] = xss
    run["verdict"]["findings"][0]["reason"] = xss
    run["ui_alerts"][0]["texts"] = [xss]
    run["verdict"]["suggestions"][0]["reason"] = xss
    run["steps"][0]["attempts"][0]["transient"]["manifest"] = "javascript:alert(3)"
    run["assertions"][0]["evidence"]["screenshot"] = "javascript:alert(4)"

    html_out = report_html.render_run_html(run, tmp_path)
    assert "<script>alert(1)</script>" not in html_out
    assert "<img src=x onerror=alert(2)>" not in html_out
    assert 'href="javascript:' not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out

    # Sibling traversal rejection in suite links
    bad_suite = {
        "suite": xss, "suite_run": "s1", "completed": True, "counts": {},
        "results": [{"case": "C1", "run_id": "../evil", "verdict": "passed"}],
        "not_run": [],
    }
    s_html = report_html.render_suite_html(bad_suite, tmp_path)
    assert "<script>alert(1)</script>" not in s_html
    assert 'href="../../evil' not in s_html


def test_report_md_evidence_table_deduplicated():
    src = Path(report.__file__).read_text(encoding="utf-8")
    assert src.count("| 证据角色 | 结果 | 观测 | 页面 | 截图状态 | 截图与说明 |") == 1


def test_reviewer_security_and_edge_case_regressions(tmp_path):
    svg_xss = "<svg/onload=alert(9)>"

    # Finding #1: leading-whitespace URL bypass & strict sibling run_id
    for bad in ("  javascript:alert(1)", "\tjavascript:alert(1)", "  //evil.example/a.png", "   "):
        assert report_model.safe_rel_href(bad) is None
        assert report_html._image_src(bad, None) == (None, False)
        assert "href=" not in report_html._link(bad, "label")
    for bad_rid in ("../evil", "a b", "r?x=1", "r#frag", "%2e%2e", ".", "..", "hdc:dev"):
        assert report_model.safe_sibling_report_href(bad_rid, "report.html") is None
    assert report_model.safe_sibling_report_href("run-20261221_01.ok", "report.html") == "../run-20261221_01.ok/report.html"

    # Finding #2: unescaped numeric-assumed JSON fields
    run = _full_run_fixture(tmp_path)
    run["metrics"].update({
        "obs_count": svg_xss,
        "verdict_screenshots_ok": svg_xss,
        "verdict_evidence_count": svg_xss,
        "dispatches": svg_xss,
        "retries": svg_xss,
        "recoveries": svg_xss,
        "ui_alerts": svg_xss,
    })
    run["steps"][0]["attempts"][0]["transient"]["dropped_frames"] = svg_xss
    run["steps"][0]["sub_steps"][0]["monitor"]["samples"] = svg_xss
    run["steps"][0]["sub_steps"][0]["monitor"]["duration_s"] = svg_xss
    run["capability_preconditions"][0]["actions"] = svg_xss
    run["steps"][0]["attempts"][0]["transient"]["manifest"] = "  javascript:alert(3)"
    run_html = report_html.render_run_html(run, tmp_path)
    run_md = report.render_run(run)
    assert svg_xss not in run_html
    assert "&lt;svg/onload=alert(9)&gt;" in run_html
    assert "javascript:alert(3)" not in run_md
    assert "javascript:alert(3)" not in run_html

    exp_html = report_html.render_exploration_html({
        "run_id": "exp-xss", "app": "demo", "start": "home",
        "actions": svg_xss, "budget": svg_xss, "coverage": {}, "transitions": [], "skipped": [], "anomalies": [],
    }, tmp_path)
    assert svg_xss not in exp_html
    assert "&lt;svg/onload=alert(9)&gt;" in exp_html

    # Finding #3: D4 fatal_device done_text in render_suite_html + Finding #6 keep_awake/findings_summary in MD
    d4_suite = {
        "suite": "d4-dev", "suite_run": "suite-d4-dev", "completed": False,
        "counts": {"passed": 1, "error": 1, "not_run": 1},
        "keep_awake": {"status": "applied", "effective_ms": 900_000},
        "suite_action_required": {"halt_scope": "fatal_device", "reason_code": "device_offline"},
        "halted_devices": [{"device": "hdc:d1", "reason_code": "device_offline", "trigger_case": "C1", "trigger_run_id": "run-1"}],
        "results": [{"case": "C1", "device": "hdc:d1", "run_id": "run-1", "verdict": "error", "findings": [{"reason": "offline err"}]}],
        "not_run": [{"case": "C2", "device": "hdc:d1"}],
    }
    assert "部分设备熔断暂停" in report_html.render_suite_html(d4_suite, tmp_path)
    suite_md = report.render_suite(d4_suite)
    assert "900000 ms" in suite_md
    assert "offline err" in suite_md

    # Finding #4: diagnostic model cannot be spoofed by last_evidence keys
    diag = report_model.build_diagnostic_model({
        "run_id": "r-diag", "phase": "step", "error_type": "RuntimeError",
        "last_evidence": {"role": "spoofed", "result": "passed", "verdict": "passed", "obs_id": "obs-0001"},
    })
    assert diag["evidence"][0]["role"] == "diagnostic:step"
    assert diag["evidence"][0]["result"] == "error"

    # Finding #5: edge-case None leaks
    lay = report_model.layout_line({"profile": {"width_vp": 400, "window_px": [None, None], "density": None, "width_class": None}, "display": {}, "seen": {"compact": 1}})
    assert "None" not in lay and "`" not in lay
    run_none = _full_run_fixture(tmp_path)
    run_none["verdict_evidence"][0]["corrupt_observations_skipped"] = [None, "", "obs-0002"]
    run_none["steps"][0]["attempts"][0]["locate"] = {"status": "found", "strategy_kind": "text", "strategy_index": None}
    run_none["metrics"]["obs_count"] = None
    run_none["metrics"]["phase_ms"] = {"p": None}
    none_md = report.render_run(run_none)
    none_html = report_html.render_run_html(run_none, tmp_path)
    for bad in ("跳过：None", "text#None", "观测 None 次", "p=Nonems", "None×None", "密度 None"):
        assert bad not in none_md, f"MD leaked {bad}"
        assert bad not in none_html, f"HTML leaked {bad}"

    # Finding #6: session corrupt_observations parity
    sess = {
        "session": "s-corrupt", "verdict": "pending",
        "identity": {"app": "demo", "bundle": "demo", "device": "d1", "validation_level": "offline_replay"},
        "counts": {}, "trail": [], "metrics": {"corrupt_observations": 3, "actions": 0},
    }
    assert "跳过损坏观测" in report.render_session(sess)
    assert "跳过损坏观测" in report_html.render_session_html(sess, tmp_path)

    # Finding #7: no literal markdown backticks in Banner messages printed inside HTML
    assert "`" not in "".join(b.message for b in report_model.build_run_model(_full_run_fixture(tmp_path)).banners)

