# AGENTS.md — `ghost_VPD` Repository Agent Entrypoint

Start by reading [`vpd_skill/SKILL.md`](vpd_skill/SKILL.md) (execution contract) and the live governance docs [`docs/ISSUES_MASTER_LEDGER.md`](docs/ISSUES_MASTER_LEDGER.md) + [`docs/CONVERGENCE_GOVERNANCE.md`](docs/CONVERGENCE_GOVERNANCE.md).

## Local Verification & Entropy Ratchet (Mandatory)

Use the pinned Python 3.12 venv (`.local-ci/venv/bin/python` on Linux, `vpd_skill/.venv/Scripts/python.exe` on Windows):

```bash
# 1. AST architecture & entropy ratchet (from repo root; ceilings only move down)
python3 scripts/audit_entropy.py --check-ratchet

# 2. Tier-0 fast gate (12 core contract test files, ~45–50s)
python3 scripts/run_local_ci.py --python .local-ci/venv/bin/python --skip-install --fast

# 3. Full suite on Linux (>600s sequential): MUST run with cwd=vpd_skill (3 disjoint shards)
cd vpd_skill && ../.local-ci/venv/bin/python -m pytest -q tests/test_*.py
```

- Always run `pytest` with **`cwd=vpd_skill`** so subprocess tests (e.g., `test_dispatch_regression.py`) resolve `vpdtest` cleanly.
- Ratchet baselines (`main @ 3c8512c`, `v0.4.0` cut incl. PR `#398–#400`): `SCCs = 0`, `deferred_internal <= 43`, `app_literals <= 20`, `screen_literals = 0`, `dead_configs = 0`. Never relax ceilings.

## Scope & Platform Boundaries

- **Platform roadmap**: **Harmony-first** (OpenHarmony / HarmonyOS NEXT), then **iOS / Android** via backend-neutral contracts (`FRAME_SOURCE_FACTORIES`, `<backend>:<serial>`).
- **`v0.4.0` (cut) vs `v0.5` active milestone**:
  - **`v0.4.0` release cut (`__version__ = "0.4.0"`, `v0.4` headers)**: Qiankun (`qiankun_hm`) non-motion regression (`11/32` approved business regression) + exploration loop, `motor_hm` basic smoke (`TC-HM-S01`, `TC-MOTOR-HM-002`), Wave 0 `keep_awake` / `report_model.py` (`PR-W1`) / read-only Console workbench (`PR-W2`) / D4 tiered circuit breaker, plus PR `#398–#400` (`A1` version unlock, `B1` `runs/.experience-candidates/` isolation, `E1`/`E1b` `suite --data` & `v04_qiankun_regression`, `E2` declarative unsupported-park `environment` block, `E3-2` D4 handoff summary, `E3-3` `unlock --status/--clear-guard`, PR `#400` atomic `/api/handoffs` & logged-out/`out_of_app` nav guard).
  - **`v0.5` active next milestone**: slim `PR-W3` (authenticated `POST /api/handoffs/<id>/claim|resolve` + Console queue banner ONLY — keep raw `/api/input` `Dispatcher`/`policy` safety interlock & hotspot CC decomposition cleanly out of slim `PR-W3`), `#343/#376` pure-Image real-device verification (any real device, NOT tied to foldables) + `#377/#344` live hardware sign-offs, `HOP-AL00` unfolded login `Scroll` clipping, `motor_hm` login (`#247/#332/#333`) & logged-out `settings` / `3.0.4.241` logged-in smoke, `TC-QK-242` v7 & Wave 1 `B1` real-device promotion, and OCR `#347`.
  - **Stop-Doing frozen**: hybrid gesture issues (`#54/#58/#82/#134/#142`), WeLink external notification (`#254` → external `welink-local-agent-bridge`), `#109`, real-vehicle motion (`TC-QK-103`), and 15-min long tasks (`TC-QK-228`).
- **Console scope**: `vpdtest console` is device/workspace-scoped (`runs/`) and intentionally does **not** accept `--app`.

## Hard Safety, Redaction & Report Separation Rules

1. **Vehicle-agnostic runtime assets**: Never hardcode specific vehicles, VIN tails, parking areas, cities, spots, or pixel coordinates into runtime engine logic or new regression cases; parameterize via runtime `test_data` / `target_params`.
2. **Minimal redaction (personal project)**: Never upload local screenshots/images (`screen.png`, inline `report.html`) or secrets (`VPD_SECRET_*`, `config.local.json`) to GitHub Issues/PRs. Text summaries, structured UI tree diagnostics, and plain-text logs are allowed when needed for debugging.
3. **Report separation redline**: `vpd_skill` local execution reports (`report.md`, `report.html`, `diagnostic_report.html`, single-source via `report_model.py`) are offline machine evidence ONLY — never upload to GitHub and never mix with `report-for-human@v2.1.0` human decision/handoff HTML reports.
4. **Never fabricate verdicts or bypass gates**: Only confirmed, in-scope knowledge items (`status == "confirmed"`) produce product `passed`/`failed`; never relax assertions, skip `Dispatcher`/`policy`, or touch `vpd_skill/data/knowledge/items.json` confirmation state without explicit human sign-off.
