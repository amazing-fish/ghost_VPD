"""Offline regression tests for CLI stdout JSON purity and vendor companion guardrails (#359)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SKILL_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = SKILL_ROOT / "data"


def _run_python_snippet(code: str, *, extra_pythonpath: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    paths = [str(SKILL_ROOT)]
    if extra_pythonpath is not None:
        paths.insert(0, str(extra_pythonpath))
    if env.get("PYTHONPATH"):
        paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=SKILL_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _write_fake_hypium_module(pkg_dir: Path) -> None:
    """Simulate Hypium 26.0.0.300's import-time stdout StreamHandler behavior.

    Reproduces the two verified mechanisms from Issue #359:
    1. `_init_global_logger()` reads `getattr(sys, 'log_mode', None)` once on first import.
    2. Unless `log_mode == 'no_console'`, it binds a `StreamHandler(sys.stdout)` onto an
       unregistered `logging.Logger('HypiumEventManager')` (not present in `loggerDict`).
    """
    (pkg_dir / "fake_hypium_companion.py").write_text(
        "\n".join([
            "import logging",
            "import sys",
            "",
            "def _init_global_logger():",
            "    logger = logging.Logger('HypiumEventManager', level=logging.INFO)",
            "    if getattr(sys, 'log_mode', None) != 'no_console':",
            "        handler = logging.StreamHandler(sys.stdout)",
            "        handler.setFormatter(logging.Formatter('[EnvPool] [INFO] %(message)s'))",
            "        logger.addHandler(handler)",
            "    return logger",
            "",
            "_EVENT_LOGGER = _init_global_logger()",
            "",
            "def connect():",
            "    _EVENT_LOGGER.info('Harmony ui rpc start success (simulated)')",
            "    return True",
        ]) + "\n",
        encoding="utf-8",
    )


def test_vpdtest_cli_stdout_is_strict_single_json_object():
    """Real vpdtest read-only CLI commands must emit pure JSON on stdout."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SKILL_ROOT)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "vpdtest",
            "--workspace",
            str(DATA_DIR),
            "doctor",
            "--device",
            "replay:motor_hm_base.json",
        ],
        cwd=SKILL_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"doctor failed: stderr={proc.stderr!r} stdout={proc.stdout!r}"
    parsed = json.loads(proc.stdout)
    assert isinstance(parsed, dict)
    assert "skill_version" in parsed
    assert "workspace" in parsed


def test_companion_no_console_before_import_preserves_json_stdout(tmp_path: Path):
    """Positive case: setting sys.log_mode='no_console' BEFORE import keeps stdout JSON-clean."""
    _write_fake_hypium_module(tmp_path)
    code = "\n".join([
        "import json, sys",
        "sys.log_mode = 'no_console'",
        "import fake_hypium_companion as companion",
        "companion.connect()",
        "print(json.dumps({'status': 'ok', 'connected': True}))",
    ])
    proc = _run_python_snippet(code, extra_pythonpath=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == ""
    parsed = json.loads(proc.stdout)
    assert parsed == {"status": "ok", "connected": True}


@pytest.mark.parametrize(
    "case_name,snippet",
    [
        (
            "missing_log_mode",
            "\n".join([
                "import json",
                "import fake_hypium_companion as companion",
                "companion.connect()",
                "print(json.dumps({'status': 'ok'}))",
            ]),
        ),
        (
            "late_log_mode_after_import",
            "\n".join([
                "import json, sys",
                "import fake_hypium_companion as companion",
                "sys.log_mode = 'no_console'",
                "companion.connect()",
                "print(json.dumps({'status': 'ok'}))",
            ]),
        ),
        (
            "redirect_stdout_after_import_does_not_intercept_bound_handler",
            "\n".join([
                "import contextlib, io, json",
                "import fake_hypium_companion as companion",
                "with contextlib.redirect_stdout(io.StringIO()):",
                "    companion.connect()",
                "print(json.dumps({'status': 'ok'}))",
            ]),
        ),
    ],
)
def test_companion_stdout_pollution_breaks_json_contract_negative_cases(
    tmp_path: Path, case_name: str, snippet: str
):
    """Negative cases MUST fail json.loads(stdout), proving the guard catches unmitigated leaks."""
    _write_fake_hypium_module(tmp_path)
    proc = _run_python_snippet(snippet, extra_pythonpath=tmp_path)
    assert proc.returncode == 0, f"{case_name} crashed unexpectedly: {proc.stderr}"
    assert "[EnvPool] [INFO]" in proc.stdout, f"{case_name} did not reproduce expected stdout leak"
    with pytest.raises(json.JSONDecodeError):
        json.loads(proc.stdout)


def test_vendor_adapter_contract_docs_and_index_are_wired():
    """Governance docs and SKILL.md index must stay synchronized with Issue #359 contract."""
    vendor_doc = (SKILL_ROOT / "references" / "vendor-adapter-hypium.md").read_text(encoding="utf-8")
    host_doc = (SKILL_ROOT / "references" / "host-integration.md").read_text(encoding="utf-8")
    skill_doc = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")

    assert "26.0.0.300" in vendor_doc
    assert "python -m hypium telemetry disable" in vendor_doc
    assert 'sys.log_mode = "no_console"' in vendor_doc
    assert "def prepare_hypium():" in vendor_doc
    assert "stdout 只承载结构化结果" in host_doc
    assert "vendor-adapter-hypium.md" in host_doc
    assert "references/vendor-adapter-hypium.md" in skill_doc
