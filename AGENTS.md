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
- Ratchet baselines (`main @ b67ddb1`): `SCCs = 0`, `deferred_internal <= 43`, `app_literals <= 20`, `screen_literals = 0`, `dead_configs = 0`. Never relax ceilings.

## Scope & Platform Boundaries

- **Platform roadmap**: **Harmony-first** (OpenHarmony / HarmonyOS NEXT), then **iOS / Android** via backend-neutral contracts (`FRAME_SOURCE_FACTORIES`, `<backend>:<serial>`).
- **v0.4 vs v0.5 / NK3 `PR-W3`**:
  - **v0.4 acceptance scope**: Qiankun (`qiankun_hm`) non-motion regression + exploration loop (`#390`, `#343`, `#376`, `#377`, `#344`), `TC-QK-242` v7, Wave 1 `B1`, and `motor_hm` basic smoke (`TC-HM-S01`, `TC-MOTOR-HM-002`). Keep `__version__ = "0.1.0"` and `v0.1` headers until v0.4 tag cut (`W0-DEC-3`).
  - **v0.5 / NK3 `PR-W3` boundary**: Console stays read-only on runs/handoffs today; authenticated `POST /api/handoffs/<id>/claim|resolve`, raw `/api/input` `Dispatcher`/`policy` safety interlock, cancellable stream shutdown, `motor_hm` login (`#247/#332/#333`), and hotspot CC decomposition belong to v0.5 / `PR-W3`.
  - **Stop-Doing frozen**: hybrid gesture issues (`#54/#58/#82/#134/#142`), WeLink external notification (`#254` → external `welink-local-agent-bridge`), `#109`, real-vehicle motion (`TC-QK-103`), and 15-min long tasks (`TC-QK-228`).
- **Console scope**: `vpdtest console` is device/workspace-scoped (`runs/`) and intentionally does **not** accept `--app`.

## Hard Safety, Redaction & Report Separation Rules

1. **Vehicle-agnostic runtime assets**: Never hardcode specific vehicles, VIN tails, parking areas, cities, spots, or pixel coordinates into runtime engine logic or new regression cases; parameterize via runtime `test_data` / `target_params`.
2. **Minimal redaction (personal project)**: Never upload local screenshots/images (`screen.png`, inline `report.html`) or secrets (`VPD_SECRET_*`, `config.local.json`) to GitHub Issues/PRs. Text summaries, structured UI tree diagnostics, and plain-text logs are allowed when needed for debugging.
3. **Report separation redline**: `vpd_skill` local execution reports (`report.md`, `report.html`, `diagnostic_report.html`, single-source via `report_model.py`) are offline machine evidence ONLY — never upload to GitHub and never mix with `report-for-human@v2.1.0` human decision/handoff HTML reports.
4. **Never fabricate verdicts or bypass gates**: Only confirmed, in-scope knowledge items (`status == "confirmed"`) produce product `passed`/`failed`; never relax assertions, skip `Dispatcher`/`policy`, or touch `vpd_skill/data/knowledge/items.json` confirmation state without explicit human sign-off.
