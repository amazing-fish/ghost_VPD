#!/usr/bin/env python3
"""Read-only architectural entropy and convergence guardrail audit for ghost_VPD.

Computes first-hand structural metrics directly from vpd_skill/vpdtest/**/*.py AST
and vpd_skill/data/**/*.json without modifying repository state:
- Engine file count & total LOC
- Full-graph Tarjan SCCs (including function-local / deferred imports)
- Internal function-local (deferred) import count
- Engine-wide app-ID & VPD screen-ID hardcoded literal line counts
- Case adoption count for `requires_capabilities` / `action="capability"`
- Known zero-reader dead config keys (`ui_styles`, `explore_allows`)
- Optional `--base <rev>` git diff engine LOC delta

Ratchet ceilings are anchored at main@debff5c5 (2026-12-02) and are intended to
move strictly downward during Track 2 debt-paydown PRs.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VPDTEST_ROOT = ROOT / "vpd_skill" / "vpdtest"
DATA_ROOT = ROOT / "vpd_skill" / "data"

# Frozen baseline ceilings anchored at main@debff5c5 (2026-12-02).
# Lower these constants as Track 2 debt-paydown PRs land; never raise them.
LEGACY_SCCS: tuple[frozenset[str], ...] = (
    frozenset({
        "vpdtest.devices",
        "vpdtest.devices.harmony_hdc",
        "vpdtest.devices.replay",
        "vpdtest.dispatch",
        "vpdtest.unlock",
    }),
    frozenset({
        "vpdtest.capability_runtime",
        "vpdtest.cases",
        "vpdtest.experience",
        "vpdtest.readrefs",
        "vpdtest.review_routing",
        "vpdtest.session",
    }),
)
LEGACY_SCC_MODULES: frozenset[str] = frozenset().union(*LEGACY_SCCS)
MAX_SCC_COUNT = len(LEGACY_SCCS)
MAX_SCC_MODULES = len(LEGACY_SCC_MODULES)
MAX_DEFERRED_INTERNAL_IMPORTS = 104
MAX_APP_ID_LITERAL_LINES = 41
MAX_SCREEN_ID_LITERAL_LINES = 10

_APP_ID_RE = re.compile(r"com\.huawei\.motortravel|motor_hm|qiankun_hm")
_SCREEN_ID_RE = re.compile(r"VPD_HOME_VIEW|HOME_MAP_VIEW|qk_car_select|VPD_SEARCH")


def _path_to_module(path: Path, package_root: Path) -> str:
    rel = path.relative_to(package_root).with_suffix("")
    parts = ["vpdtest", *[p for p in rel.parts if p != "__init__"]]
    return ".".join(parts)


def _match_known(name: str, known_mods: set[str]) -> str | None:
    parts = name.split(".")
    while parts:
        cand = ".".join(parts)
        if cand in known_mods:
            return cand
        parts.pop()
    return None


def _resolve_import(cur_mod: str, is_pkg: bool, node: ast.AST, known_mods: set[str]) -> list[str]:
    targets: list[str] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            name = alias.name
            if name == "vpdtest" or name.startswith("vpdtest."):
                target = _match_known(name, known_mods)
                if target:
                    targets.append(target)
    elif isinstance(node, ast.ImportFrom):
        if node.level and node.level > 0:
            pkg_parts = cur_mod.split(".") if is_pkg else cur_mod.split(".")[:-1]
            up = node.level - 1
            if up >= len(pkg_parts):
                base_parts: list[str] = []
            elif up > 0:
                base_parts = pkg_parts[: len(pkg_parts) - up]
            else:
                base_parts = pkg_parts
            if node.module:
                full = ".".join([*base_parts, *node.module.split(".")])
                target = _match_known(full, known_mods)
                if target:
                    targets.append(target)
                for alias in node.names:
                    sub_t = _match_known(f"{full}.{alias.name}", known_mods)
                    if sub_t and sub_t != target:
                        targets.append(sub_t)
            else:
                for alias in node.names:
                    target = _match_known(".".join([*base_parts, alias.name]), known_mods)
                    if target:
                        targets.append(target)
        elif node.module and (node.module == "vpdtest" or node.module.startswith("vpdtest.")):
            target = _match_known(node.module, known_mods)
            if target:
                targets.append(target)
            for alias in node.names:
                sub_t = _match_known(f"{node.module}.{alias.name}", known_mods)
                if sub_t and sub_t != target:
                    targets.append(sub_t)
    return sorted({t for t in targets if t != cur_mod})


def tarjan_scc(nodes: set[str], edges: dict[str, set[str]]) -> list[list[str]]:
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)
        for w in sorted(edges.get(v, set())):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            sccs.append(sorted(comp))

    for v in sorted(nodes):
        if v not in indices:
            strongconnect(v)
    return sccs


def collect_entropy(package_root: Path = VPDTEST_ROOT, data_root: Path = DATA_ROOT) -> dict[str, Any]:
    py_files = sorted(
        p for p in package_root.rglob("*.py")
        if "__pycache__" not in p.parts
    )
    known_mods = {_path_to_module(p, package_root) for p in py_files}
    top_edges: dict[str, set[str]] = {m: set() for m in known_mods}
    all_edges: dict[str, set[str]] = {m: set() for m in known_mods}
    deferred_internal: list[dict[str, Any]] = []
    deferred_all_count = 0
    total_loc = 0
    app_id_locs: set[tuple[str, int]] = set()
    screen_id_locs: set[tuple[str, int]] = set()
    sources_blob: list[str] = []

    for path in py_files:
        rel = path.relative_to(package_root).as_posix()
        src = path.read_text(encoding="utf-8")
        sources_blob.append(src)
        total_loc += len(src.splitlines())

        mod = _path_to_module(path, package_root)
        is_pkg = path.name == "__init__.py"
        tree = ast.parse(src, filename=rel)

        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if _APP_ID_RE.search(node.value):
                    app_id_locs.add((rel, node.lineno))
                if _SCREEN_ID_RE.search(node.value):
                    screen_id_locs.add((rel, node.lineno))

        def walk(node: ast.AST, in_func: bool) -> None:
            nonlocal deferred_all_count
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for child in ast.iter_child_nodes(node):
                    walk(child, True)
                return
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                targets = _resolve_import(mod, is_pkg, node, known_mods)
                for target in targets:
                    all_edges[mod].add(target)
                    if not in_func:
                        top_edges[mod].add(target)
                if in_func:
                    deferred_all_count += 1
                    if targets:
                        deferred_internal.append({
                            "file": rel,
                            "line": node.lineno,
                            "targets": targets,
                        })
                return
            for child in ast.iter_child_nodes(node):
                walk(child, in_func)

        walk(tree, False)

    top_sccs = [c for c in tarjan_scc(known_mods, top_edges) if len(c) > 1]
    all_sccs = [c for c in tarjan_scc(known_mods, all_edges) if len(c) > 1]

    # Case capability adoption count
    case_files = sorted((data_root / "cases").glob("*.json")) if (data_root / "cases").is_dir() else []
    cap_adopted: list[str] = []
    for cf in case_files:
        try:
            case = json.loads(cf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if case.get("requires_capabilities") or any(
            isinstance(s, dict) and s.get("action") == "capability"
            for s in (case.get("steps") or [])
        ):
            cap_adopted.append(case.get("id", cf.stem))

    # Known dead config keys check
    combined_src = "\n".join(sources_blob)
    dead_configs: list[str] = []
    states_qk = data_root / "apps" / "qiankun_hm" / "states.json"
    if states_qk.is_file() and '"ui_styles"' in states_qk.read_text(encoding="utf-8") and "ui_styles" not in combined_src:
        dead_configs.append("apps/qiankun_hm/states.json:ui_styles")
    policy_path = data_root / "policy.json"
    if policy_path.is_file() and '"explore_allows"' in policy_path.read_text(encoding="utf-8") and "explore_allows" not in combined_src:
        dead_configs.append("policy.json:explore_allows")

    return {
        "engine_files": len(py_files),
        "engine_loc": total_loc,
        "top_level_sccs": top_sccs,
        "sccs": all_sccs,
        "scc_count": len(all_sccs),
        "scc_module_count": sum(len(c) for c in all_sccs),
        "deferred_imports_all": deferred_all_count,
        "deferred_imports_internal": len(deferred_internal),
        "app_id_literal_lines": len(app_id_locs),
        "screen_id_literal_lines": len(screen_id_locs),
        "cases_total": len(case_files),
        "capability_adopted_cases": cap_adopted,
        "dead_config_keys": dead_configs,
    }


def check_ratchet(metrics: dict[str, Any]) -> list[str]:
    violations: list[str] = []
    if metrics["top_level_sccs"]:
        violations.append(f"top-level import cycles forbidden: {metrics['top_level_sccs']}")
    if metrics["scc_count"] > MAX_SCC_COUNT:
        violations.append(
            f"SCC count {metrics['scc_count']} exceeds ratchet ceiling {MAX_SCC_COUNT}: {metrics['sccs']}"
        )
    if metrics["scc_module_count"] > MAX_SCC_MODULES:
        violations.append(
            f"SCC module count {metrics['scc_module_count']} exceeds ratchet ceiling {MAX_SCC_MODULES}"
        )
    for comp in metrics["sccs"]:
        comp_set = set(comp)
        if not any(comp_set <= legacy for legacy in LEGACY_SCCS):
            unexpected = sorted(comp_set - LEGACY_SCC_MODULES)
            if unexpected:
                violations.append(
                    f"new modules entered a dependency cycle outside legacy whitelist: {unexpected}"
                )
            else:
                violations.append(
                    f"legacy SCC groups merged into a cross-group cycle: {sorted(comp_set)}"
                )
    if metrics["deferred_imports_internal"] > MAX_DEFERRED_INTERNAL_IMPORTS:
        violations.append(
            f"deferred internal imports {metrics['deferred_imports_internal']} exceed ratchet ceiling {MAX_DEFERRED_INTERNAL_IMPORTS}"
        )
    if metrics["app_id_literal_lines"] > MAX_APP_ID_LITERAL_LINES:
        violations.append(
            f"app-ID literal lines {metrics['app_id_literal_lines']} exceed ratchet ceiling {MAX_APP_ID_LITERAL_LINES}"
        )
    if metrics["screen_id_literal_lines"] > MAX_SCREEN_ID_LITERAL_LINES:
        violations.append(
            f"VPD screen-ID literal lines {metrics['screen_id_literal_lines']} exceed ratchet ceiling {MAX_SCREEN_ID_LITERAL_LINES}"
        )
    return violations


def git_engine_delta(base_rev: str, repo_root: Path = ROOT) -> dict[str, int]:
    out = subprocess.check_output(
        ["git", "-C", str(repo_root), "diff", "--numstat", "-z", base_rev, "--", "vpd_skill/vpdtest"],
        text=True,
        encoding="utf-8",
    )
    added = deleted = files = 0
    tokens = out.split("\0")
    i = 0
    while i < len(tokens):
        entry = tokens[i]
        i += 1
        if not entry:
            continue
        parts = entry.split("\t", 2)
        if len(parts) < 3:
            continue
        add_s, del_s, path_field = parts
        if path_field == "":
            if i + 1 >= len(tokens):
                break
            old_path, new_path = tokens[i], tokens[i + 1]
            i += 2
            is_py = old_path.endswith(".py") or new_path.endswith(".py")
        else:
            is_py = path_field.endswith(".py")
        if is_py:
            files += 1
            added += 0 if add_s == "-" else int(add_s)
            deleted += 0 if del_s == "-" else int(del_s)
    untracked_out = subprocess.check_output(
        ["git", "-C", str(repo_root), "ls-files", "-z", "--others", "--exclude-standard", "--", "vpd_skill/vpdtest"],
        text=True,
        encoding="utf-8",
    )
    untracked_files = 0
    for rel_path in untracked_out.split("\0"):
        if not rel_path or not rel_path.endswith(".py"):
            continue
        full_path = repo_root / rel_path
        if full_path.is_file():
            untracked_files += 1
            files += 1
            added += len(full_path.read_text(encoding="utf-8").splitlines())
    return {
        "files": files,
        "added": added,
        "deleted": deleted,
        "net_loc": added - deleted,
        "untracked_files": untracked_files,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--check-ratchet", action="store_true", help="Fail non-zero if any entropy ratchet ceiling is exceeded")
    parser.add_argument("--base", help="Optional git revision to compute vpd_skill/vpdtest/**/*.py net LOC delta against working tree")
    args = parser.parse_args(argv)

    metrics = collect_entropy()
    if args.base:
        metrics["git_engine_delta"] = git_engine_delta(args.base)
    violations = check_ratchet(metrics)
    metrics["ratchet_ok"] = not violations
    metrics["ratchet_violations"] = violations

    if args.json:
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
    else:
        print(
            f"engine={metrics['engine_files']} files / {metrics['engine_loc']} LOC | "
            f"SCCs={metrics['scc_count']} ({metrics['scc_module_count']} modules) | "
            f"deferred_internal={metrics['deferred_imports_internal']} (all={metrics['deferred_imports_all']}) | "
            f"app_literals={metrics['app_id_literal_lines']} | screen_literals={metrics['screen_id_literal_lines']} | "
            f"cap_adopted={len(metrics['capability_adopted_cases'])}/{metrics['cases_total']} | "
            f"dead_configs={len(metrics['dead_config_keys'])}"
        )
        if args.base:
            d = metrics["git_engine_delta"]
            print(f"delta vs {args.base}: files={d['files']} +{d['added']}/-{d['deleted']} net={d['net_loc']:+d}")
        for v in violations:
            print(f"RATCHET VIOLATION: {v}", file=sys.stderr)

    return 1 if (args.check_ratchet and violations) else 0


if __name__ == "__main__":
    raise SystemExit(main())
