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


def _imports(path, root=ROOT):
    rel = path.relative_to(root).with_suffix("")
    mod = ".".join(p for p in rel.parts if p != "__init__")
    package = mod.split(".")[:-1] if path.name != "__init__.py" else mod.split(".")
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[:len(package) - (node.level - 1)] if node.level > 1 else package
                target = ".".join([*base, node.module] if node.module else base)
                yield node.lineno, target, [a.name for a in node.names]
            elif node.module and (node.module == "vpdtest" or node.module.startswith("vpdtest.")):
                target = node.module[len("vpdtest."):] if node.module.startswith("vpdtest.") else ""
                yield node.lineno, target, [a.name for a in node.names]
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "vpdtest":
                    yield node.lineno, "", []
                elif alias.name.startswith("vpdtest."):
                    yield node.lineno, alias.name[len("vpdtest."):], []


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


def test_imports_catches_absolute_vpdtest_imports(tmp_path):
    pkg = tmp_path / "vpdtest"
    pkg.mkdir()
    sample = pkg / "dispatch.py"
    sample.write_text(
        "from vpdtest.capability_runtime import run_capability\n"
        "from vpdtest import login\n"
        "import vpdtest.vpd_nav\n",
        encoding="utf-8",
    )
    hits = []
    for line, target, names in _imports(sample, root=pkg):
        targets = [target] + [f"{target}.{n}" if target else n for n in names]
        hits.extend(t.split(".")[0] for t in targets if t.split(".")[0] in UPPER)
    assert sorted(set(hits)) == ["capability_runtime", "login", "vpd_nav"]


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
    for comp in metrics["sccs"]:
        comp_set = set(comp)
        assert any(comp_set <= legacy for legacy in audit.LEGACY_SCCS), (
            f"Unexpected or cross-group dependency cycle: {sorted(comp_set)}"
        )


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


def test_audit_entropy_ast_string_literals(tmp_path):
    """AST literal scanner catches adjacent/escaped strings while ignoring comments and identifiers."""
    audit = _load_audit_module()
    pkg = tmp_path / "vpdtest"
    pkg.mkdir()
    (pkg / "sample.py").write_text(
        'motor_hm_helper = 1  # qiankun_hm VPD_HOME_VIEW\n'
        'A = "qiankun_" "hm"\n'
        'B = "motor\\x5fhm"\n'
        'C = "VPD_HOME_" "VIEW"\n'
        'D = "HOME\\x5fMAP_VIEW"\n',
        encoding="utf-8",
    )
    metrics = audit.collect_entropy(package_root=pkg, data_root=tmp_path / "data")
    assert metrics["app_id_literal_lines"] == 2
    assert metrics["screen_id_literal_lines"] == 2


def test_git_engine_delta_includes_untracked_engine_py(tmp_path):
    """Working-tree engine delta must count both untracked and renamed+edited .py files."""
    audit = _load_audit_module()
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Test"], check=True)
    eng = tmp_path / "vpd_skill" / "vpdtest"
    eng.mkdir(parents=True)
    (eng / "base.py").write_text("x = 1\ny = 2\nz = 3\nw = 4\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "--no-gpg-sign", "-q", "-m", "init"], check=True)

    (eng / "new_untracked.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    delta = audit.git_engine_delta("HEAD", repo_root=tmp_path)
    assert delta == {"files": 1, "added": 3, "deleted": 0, "net_loc": 3, "untracked_files": 1}

    subprocess.run(["git", "-C", str(tmp_path), "mv", "vpd_skill/vpdtest/base.py", "vpd_skill/vpdtest/renamed.py"], check=True)
    (eng / "renamed.py").write_text("x = 1\ny = 2\nz = 3\nw = 4\nv = 5\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "vpd_skill/vpdtest/renamed.py"], check=True)
    delta_with_rename = audit.git_engine_delta("HEAD", repo_root=tmp_path)
    assert delta_with_rename == {"files": 2, "added": 4, "deleted": 0, "net_loc": 4, "untracked_files": 1}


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
    """Verify every ratchet dimension rejects regressions (top/any cycle, deferred imports, literals, dead configs)."""
    audit = _load_audit_module()
    assert audit.MAX_SCC_COUNT == 0 and audit.MAX_SCC_MODULES == 0 and audit.LEGACY_SCCS == ()
    assert audit.MAX_DEAD_CONFIG_KEYS == 0
    base = {
        "top_level_sccs": [],
        "sccs": [],
        "scc_count": 0,
        "scc_module_count": 0,
        "deferred_imports_internal": audit.MAX_DEFERRED_INTERNAL_IMPORTS,
        "app_id_literal_lines": audit.MAX_APP_ID_LITERAL_LINES,
        "screen_id_literal_lines": audit.MAX_SCREEN_ID_LITERAL_LINES,
        "dead_config_keys": [],
    }
    assert audit.check_ratchet(base) == []
    assert audit.check_ratchet({**base, "top_level_sccs": [["vpdtest.a", "vpdtest.b"]]})
    assert audit.check_ratchet({**base, "sccs": [["vpdtest.policy", "vpdtest.verdict"]], "scc_count": 1, "scc_module_count": 2})
    assert audit.check_ratchet({**base, "deferred_imports_internal": audit.MAX_DEFERRED_INTERNAL_IMPORTS + 1})
    assert audit.check_ratchet({**base, "app_id_literal_lines": audit.MAX_APP_ID_LITERAL_LINES + 1})
    assert audit.check_ratchet({**base, "screen_id_literal_lines": audit.MAX_SCREEN_ID_LITERAL_LINES + 1})
    assert audit.check_ratchet({**base, "dead_config_keys": ["policy.json:explore_allows"]})


def test_track2_prb_single_source_helpers_and_zero_dead_configs():
    """Track 2 PR-B: single-source usable/run_summary/project_assertions/labels and zero dead config keys."""
    from types import SimpleNamespace
    from vpdtest import observe, outcomes, report, verdict

    audit = _load_audit_module()
    assert audit.collect_entropy()["dead_config_keys"] == []

    # observe.usable is canonical re-export of outcomes.usable_tree
    assert observe.usable is outcomes.usable_tree
    ok_tree = SimpleNamespace(status="ok")
    assert observe.usable({"fresh": True, "page": {}, "tree": {"status": "ok"}}, ok_tree) is True
    assert observe.usable({"fresh": False, "page": {}, "tree": {"status": "ok"}}, ok_tree) is False
    assert observe.usable({"fresh": True, "page": {"observation_error": "offline"}}, ok_tree) is False
    assert observe.usable({"fresh": True, "page": {}}, SimpleNamespace(status="empty")) is False

    # report.RESULT inherits verdict.LABEL without drift
    for key, label in verdict.LABEL.items():
        assert report.RESULT[key] == label

    # Single-source run_summary & project_assertions
    summary = verdict.run_summary({
        "verdict": {"verdict": "passed", "label": "通过", "attribution": None},
        "validation_level": "real_device",
        "informal": False,
    })
    assert summary == {
        "verdict": "passed",
        "verdict_label": "通过",
        "attribution": None,
        "validation_level": "real_device",
        "informal": False,
    }
    projected = verdict.project_assertions([{"id": "A1", "result": "pass", "extra_ignored": 123}])
    assert projected == [{"id": "A1", "result": "pass"}]

