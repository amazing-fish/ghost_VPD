# Local CI

Daily Ghost checks run on the developer's computer, not GitHub-hosted runners.
No device is required: this is the existing offline pytest suite, not an APP build
or real-device acceptance test.

## Windows (D drive)

Keep the checkout/worktree on D: so `vpd_skill/.venv` is also on D:.
From the repository root, using Python 3.12.x:

```powershell
python scripts/run_local_ci.py
```

The runner executes `install.ps1 -SkipDoctor` (without skill linking), verifies
all exact versions in `vpd_skill/requirements.txt`, and runs the full pytest suite.
The final installer doctor is skipped, so a pre-existing `hdc:` device in local
configuration cannot cause real-device preflight. Your configuration is preserved;
ordinary manual `install.ps1` retains its normal doctor behavior.
It does not change execution policy, paging/virtual-memory settings, install a
self-hosted runner, configure a service, or connect to a real device.

When D: exists, the default state directory is `D:/ghost-ci`: pip cache, temporary
files, pytest cache, logs and JUnit results all go there. On other machines it is
`.local-ci/` under the checkout. Override explicitly when needed:

```powershell
python scripts/run_local_ci.py --state-dir D:/Develop/Cache/ghost-ci --python D:/Develop/Tool/Miniconda/python.exe
```

Each invocation creates a fresh `runs/<UTC-time>-<random>/` directory.
`result.json` records the outcome (unless the output directory cannot be written).
`install.log`, `pytest.log` and `junit.xml` exist only when their respective stages
start/produce them; a blocked or skipped stage is not a pass. The result records HEAD,
dirty working-tree state, OS, Python/package versions, commands and stage exits.
Successful pytest temporary fixtures are discarded by pytest's existing retention
policy; assertion-failure fixtures remain. Previous runs are never deleted by the
runner. Review and remove obsolete run directories manually when disk space is low.

## Already provisioned / offline environment

To use an existing Python environment without changing it:

```powershell
python scripts/run_local_ci.py --skip-install --python D:/path/to/.venv/Scripts/python.exe
```

Every pinned dependency and Python 3.12 are still checked before tests. A mismatch
or missing dependency fails closed. `installer: skipped` explicitly means the
Windows installation flow was not checked. Do not label that run an installer pass.
Default installation needs the configured package index when a pinned wheel is not
already installed/cached. Do not replace pinned versions to work around blocked access.

## Fast Tier-0 gate & entropy ratchet

For rapid iteration on engine/governance changes, run the Tier-0 core gate (`--fast`)
and AST entropy ratchet from the repository root:

```bash
python3 scripts/audit_entropy.py --check-ratchet
python3 scripts/run_local_ci.py --python .local-ci/venv/bin/python --skip-install --fast
```

`--fast` executes the 12 core gate test files (`test_policy.py`, `test_module_layers.py`,
`test_asset_review.py`, capability/nav/CLI contracts, etc., ~45–50s). Before releasing or
after broad refactors, still run the full suite (217+ test files).

## Linux

Use the same command from a Linux checkout with Python 3.12.x; it creates
`vpd_skill/.venv`, installs the same requirements and runs the same full suite.
Specify a local writable `--state-dir` as appropriate. Linux and native Windows
results remain separate evidence: a Windows pass does not imply Linux/WSL passed.
Do not enable WSL or change security settings just to run this command.

Because the full offline suite exceeds 600s sequentially on Linux (~5,100+ tests),
always invoke sharded full-suite pytest runs with **`cwd=vpd_skill`** (matching
`scripts/run_local_ci.py` so child subprocess tests such as `test_dispatch_regression.py`
resolve `vpdtest` on `sys.path`), splitting `tests/test_*.py` into 3 disjoint shards
with isolated `-o cache_dir=/tmp/pt_s<k>` directories.

## Cloud fallback

The GitHub workflow has **no pull_request, push or schedule triggers**. Manual
`workflow_dispatch` remains only as an explicit emergency fallback, and its jobs
are skipped unless `allow_cloud_minutes` is set to true. That option can consume
hosted-runner quota. The local runner never dispatches or reruns Actions.

Before merging changes, attach the applicable local `result.json`/test summary
and `audit_entropy.py --check-ratchet` output to the review and retain failure logs.
No cloud green badge is expected for ordinary pushes/PRs (only **Gemini PR Review**
runs on PRs), and missing Linux/Windows platform evidence must remain visible.
