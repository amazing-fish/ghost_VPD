"""Lower layers must not import upper layers, including through function-local imports.

The import graph used to hide a 12-module cycle behind lazy imports: dispatch,
unlock and sysdialog reached into verdict for error attribution. Shared outcome
helpers now live in vpdtest/outcomes.py. This guard keeps the direction fixed.
"""
import ast
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1] / "vpdtest"
AUDIT_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "audit_entropy.py"

# Modules that execute or observe actions; they may not depend on judgement,
# asset lifecycle, sessions, capability orchestration or review routing.
LOWER = ("outcomes", "dispatch", "unlock", "sysdialog", "observe", "tree", "util", "devices")
UPPER = (
    "verdict", "cases", "session", "execute", "runner", "commands", "conditions", "readrefs",
    "capability_runtime", "experience", "review_routing", "login", "vpd_nav", "case_readiness", "runtime_data",
)


def _load_audit_module():
    spec = importlib.util.spec_from_file_location("ghost_audit_entropy", AUDIT_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _module(path):
    rel = path.relative_to(ROOT).with_suffix("")
    return ".".join(p for p in rel.parts if p != "__init__")


def _imports(path):
    package = _module(path).split(".")[:-1] if path.name != "__init__.py" else _module(path).split(".")
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = package[:len(package) - (node.level - 1)] if node.level > 1 else package
            target = ".".join([*base, node.module] if node.module else base)
            yield node.lineno, target, [a.name for a in node.names]


def test_lower_layers_do_not_import_upper_layers():
    violations = []
    for path in ROOT.rglob("*.py"):
        module = _module(path)
        if module.split(".")[0] not in LOWER:
            continue
        for line, target, names in _imports(path):
            targets = [target] + [f"{target}.{n}" if target else n for n in names]
            hits = [t for t in targets if t.split(".")[0] in UPPER]
            if hits:
                violations.append(f"{path.relative_to(ROOT)}:{line} -> {hits[0]}")
    assert violations == []


def test_shared_outcome_names_have_one_definition():
    names = {"PASSED", "error_attribution", "collection_error", "execution_error"}
    defined = []
    for path in ROOT.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in names:
                defined.append(f"{path.name}:{node.name}")
            elif isinstance(node, ast.Assign):
                defined += [f"{path.name}:{t.id}" for t in node.targets if isinstance(t, ast.Name) and t.id in names]
    assert sorted(defined) == sorted(f"outcomes.py:{n}" for n in names)


def test_scc_ratchet_no_new_cycles_or_members():
    """Full-graph AST SCC ratchet (including function-local imports): cycles may shrink, never grow."""
    audit = _load_audit_module()
    metrics = audit.collect_entropy()
    assert metrics["top_level_sccs"] == []
    assert metrics["scc_count"] <= audit.MAX_SCC_COUNT, metrics["sccs"]
    assert metrics["scc_module_count"] <= audit.MAX_SCC_MODULES, metrics["sccs"]
    current = {m for comp in metrics["sccs"] for m in comp}
    unexpected = sorted(current - audit.LEGACY_SCC_MODULES)
    assert unexpected == [], f"New modules entered a dependency cycle: {unexpected}"


def test_deferred_internal_imports_do_not_grow():
    """Prevent function-local relative/internal imports from growing past the debff5c5 ratchet ceiling."""
    audit = _load_audit_module()
    metrics = audit.collect_entropy()
    assert metrics["deferred_imports_internal"] <= audit.MAX_DEFERRED_INTERNAL_IMPORTS, (
        f"Internal deferred imports grew to {metrics['deferred_imports_internal']} "
        f"(ceiling {audit.MAX_DEFERRED_INTERNAL_IMPORTS})"
    )


def test_engine_app_and_screen_literals_do_not_grow():
    """Extend P2 diffusion guard across vpdtest/: hardcoded app/screen literals may shrink, never grow."""
    audit = _load_audit_module()
    metrics = audit.collect_entropy()
    assert metrics["app_id_literal_lines"] <= audit.MAX_APP_ID_LITERAL_LINES
    assert metrics["screen_id_literal_lines"] <= audit.MAX_SCREEN_ID_LITERAL_LINES


def test_audit_entropy_script_passes_ratchet():
    proc = subprocess.run(
        [sys.executable, str(AUDIT_SCRIPT), "--json", "--check-ratchet"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    data = json.loads(proc.stdout)
    assert data["ratchet_ok"] is True
    assert data["ratchet_violations"] == []


def test_audit_entropy_check_ratchet_fails_closed():
    """Verify every ratchet dimension rejects regressions (top cycle, new SCC member, deferred imports, literals)."""
    audit = _load_audit_module()
    base = {
        "top_level_sccs": [],
        "sccs": [sorted(c) for c in audit.LEGACY_SCCS],
        "scc_count": audit.MAX_SCC_COUNT,
        "scc_module_count": audit.MAX_SCC_MODULES,
        "deferred_imports_internal": audit.MAX_DEFERRED_INTERNAL_IMPORTS,
        "app_id_literal_lines": audit.MAX_APP_ID_LITERAL_LINES,
        "screen_id_literal_lines": audit.MAX_SCREEN_ID_LITERAL_LINES,
    }
    assert audit.check_ratchet(base) == []
    assert audit.check_ratchet({**base, "top_level_sccs": [["vpdtest.a", "vpdtest.b"]]})
    assert audit.check_ratchet({**base, "sccs": [*base["sccs"], ["vpdtest.policy", "vpdtest.verdict"]], "scc_count": 3, "scc_module_count": 13})
    assert audit.check_ratchet({**base, "sccs": [["vpdtest.policy", "vpdtest.verdict"]], "scc_count": 1, "scc_module_count": 2})
    assert audit.check_ratchet({**base, "deferred_imports_internal": audit.MAX_DEFERRED_INTERNAL_IMPORTS + 1})
    assert audit.check_ratchet({**base, "app_id_literal_lines": audit.MAX_APP_ID_LITERAL_LINES + 1})
    assert audit.check_ratchet({**base, "screen_id_literal_lines": audit.MAX_SCREEN_ID_LITERAL_LINES + 1})
