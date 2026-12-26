"""Explicit run-only scalar fixtures; never selectors, policy, or measured facts."""
from copy import deepcopy
import re
import unicodedata

REF = re.compile(r"\$\{(?:var|secret):([A-Za-z0-9_.-]+)\}")
_VIN_TAIL_RE = re.compile(r"^[A-Za-z0-9]{1,6}$")
_POI_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_XPATH_UNSAFE_RE = re.compile(r"[\"'\\\[\]<>]")
_POSITIVE_INDEX_RE = re.compile(r"^[1-9][0-9]?$")
_INDEX_PARAMS = frozenset({"spot_index", "waypoint_index"})
_VIN_CAPABILITIES = frozenset({"vehicle_vin", "vpd_ready", "search_spot", "start_plan"})
_FLOW_RUNTIME_PARAMS = {
    "switch_vehicle": frozenset({"vin_tail"}),
    "restore_k89_a207_stair": frozenset({"vin_tail", "spot_query", "spot_title", "poi_id"}),
}
_TARGET_RUNTIME_PARAMS = frozenset({"parking_area", "spot_title", "poi_id", "target_floor", "spot_index", "waypoint_index"})


def declarations(case):
    return {k: v for k, v in (case.get("test_data") or {}).items()
            if isinstance(v, dict) and "runtime" in v}


def defaults(case) -> dict[str, str]:
    return {k: v["default"] for k, v in declarations(case).items() if "default" in v}


def _target_has_param(app, target_id, param_name: str) -> bool:
    target = app.targets.get(target_id) if (app is not None and isinstance(target_id, str)) else None
    if not isinstance(target, dict):
        return False
    token = f"${{param:{param_name}}}"
    return any(isinstance(st, dict) and token in str(st.get("value") or "")
               for st in (target.get("strategies") or ()))


def _vin_tail_slots(case) -> set[tuple]:
    slots: set[tuple] = set()
    for phase in ("steps", "cleanup"):
        for i, step in enumerate(case.get(phase, [])):
            if not isinstance(step, dict):
                continue
            if step.get("action") == "flow" and "vin_tail" in _FLOW_RUNTIME_PARAMS.get(step.get("flow"), ()):
                slots.add((phase, i, "params", "vin_tail"))
            if step.get("action") == "capability" and step.get("capability") in _VIN_CAPABILITIES:
                slots.add((phase, i, "vin_tail"))
    for i, req in enumerate(case.get("requires_capabilities") or []):
        if isinstance(req, dict) and req.get("capability") in _VIN_CAPABILITIES:
            slots.add(("requires_capabilities", i, "vin_tail"))
    return slots


def _poi_id_slots(case) -> set[tuple]:
    slots: set[tuple] = set()
    for phase in ("steps", "cleanup"):
        for i, step in enumerate(case.get(phase, [])):
            if not isinstance(step, dict):
                continue
            if step.get("action") == "flow" and "poi_id" in _FLOW_RUNTIME_PARAMS.get(step.get("flow"), ()):
                slots.add((phase, i, "params", "poi_id"))
            if isinstance(step.get("target_params"), dict) and "poi_id" in step["target_params"]:
                slots.add((phase, i, "target_params", "poi_id"))
    return slots


def _xpath_param_slots(case) -> set[tuple]:
    slots: set[tuple] = set()
    for phase in ("steps", "cleanup"):
        for i, step in enumerate(case.get(phase, [])):
            if not isinstance(step, dict):
                continue
            if step.get("action") == "flow":
                for pname in _FLOW_RUNTIME_PARAMS.get(step.get("flow"), ()):
                    if pname not in ("vin_tail", "poi_id"):
                        slots.add((phase, i, "params", pname))
            if isinstance(step.get("target_params"), dict):
                for pname in step["target_params"]:
                    if pname in _TARGET_RUNTIME_PARAMS and pname != "poi_id":
                        slots.add((phase, i, "target_params", pname))
    return slots


def _runtime_keys_at_slots(case, slots: set[tuple]) -> set[str]:
    declared = declarations(case)
    if not declared:
        return set()
    keys: set[str] = set()
    for path in slots:
        cur = case
        for seg in path:
            cur = cur[seg] if (isinstance(cur, dict) and seg in cur) or (isinstance(cur, list) and isinstance(seg, int) and 0 <= seg < len(cur)) else None
            if cur is None:
                break
        if isinstance(cur, str):
            m = REF.fullmatch(cur)
            if m and m.group(1) in declared:
                keys.add(m.group(1))
    return keys


def _index_slots(case) -> set[tuple]:
    slots: set[tuple] = set()
    for phase in ("steps", "cleanup"):
        for i, step in enumerate(case.get(phase, [])):
            if not isinstance(step, dict):
                continue
            if isinstance(step.get("target_params"), dict):
                for pname in step["target_params"]:
                    if pname in _INDEX_PARAMS:
                        slots.add((phase, i, "target_params", pname))
    return slots


def structure_issues(case, app):
    declared = declarations(case)
    issues = []
    # Defect 5 fail-closed: assertions referencing ${var:...}/${secret:...} must declare {"runtime": true}.
    for i, assertion in enumerate(case.get("assertions", [])):
        for key_name in ("text", "expected", "any"):
            val = assertion.get(key_name)
            items = val if (key_name == "any" and isinstance(val, list)) else [val] if isinstance(val, str) else []
            for item in items:
                if not isinstance(item, str):
                    continue
                for m in REF.finditer(item):
                    if m.group(1) not in declared:
                        issues.append({
                            "field": f"assertions.{i}.{key_name}",
                            "problem": f'断言引用了未声明为 {{"runtime": true}} 的变量 {m.group(0)}；请保持 {{"runtime": true}} 并通过 --data 传入，勿在 test_data 中写死',
                        })
    if not declared:
        return issues
    allowed = _vin_tail_slots(case)
    for key, spec in declared.items():
        if not (set(spec) <= {"runtime", "default"}) or spec.get("runtime") is not True or not re.fullmatch(r"[A-Za-z0-9_.-]+", key):
            issues.append({"field": f"test_data.{key}", "problem": '运行参数须声明为 {"runtime": true} 或 {"runtime": true, "default": "..."}'})
        elif "default" in spec:
            try:
                _validate_values(case, {key: spec["default"]})
            except ValueError as exc:
                issues.append({"field": f"test_data.{key}.default", "problem": str(exc)})
    for phase in ("steps", "cleanup"):
        for i, step in enumerate(case.get(phase, [])):
            if not isinstance(step, dict):
                continue
            if step.get("action") == "input":
                allowed.add((phase, i, "text"))
            if "expect_text" in step:
                allowed.add((phase, i, "expect_text"))
            if step.get("action") == "flow" and isinstance(step.get("params"), dict):
                for pname in _FLOW_RUNTIME_PARAMS.get(step.get("flow"), ()):
                    allowed.add((phase, i, "params", pname))
            if isinstance(step.get("target_params"), dict):
                for pname in step["target_params"]:
                    if pname in _TARGET_RUNTIME_PARAMS and _target_has_param(app, step.get("target"), pname):
                        allowed.add((phase, i, "target_params", pname))
    for i, assertion in enumerate(case.get("assertions", [])):
        field = {"target_text_equals": "expected", "text_present": "text", "text_absent": "text"}.get(assertion.get("type"))
        if field and (assertion.get("type") == "target_text_equals" or assertion.get("exact") is True):
            allowed.add(("assertions", i, field))
    used = set()

    def walk(value, path):
        if isinstance(value, str):
            found = set(REF.findall(value)) & declared.keys()
            if found:
                used.update(found)
                if path not in allowed or len(found) != 1 or value != "${var:" + next(iter(found)) + "}":
                    issues.append({"field": ".".join(map(str, path)), "problem": "运行参数仅支持顶层 input.text/expect_text、受支持 flow/target_params、vin_tail 或文字等值断言的完整 ${var:name} 引用"})
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(k, path + ("<key>",))
                walk(v, path + (k,))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, path + (i,))
    walk(case, ())
    # No indirect use via targets, flows, recipes, signatures or interrupts.
    walk(app.targets, ("app", "targets"))
    walk(app.flows, ("app", "flows"))
    walk(app.states.recipes, ("app", "recipes"))
    walk(app.states.states, ("app", "states"))
    walk(app.states.interrupts, ("app", "interrupts"))
    for key in declared.keys() - used:
        issues.append({"field": f"test_data.{key}", "problem": "运行参数没有受支持的消费位置"})
    return issues


def _validate_values(case, values: dict) -> None:
    vin_keys = _runtime_keys_at_slots(case, _vin_tail_slots(case))
    poi_keys = _runtime_keys_at_slots(case, _poi_id_slots(case))
    xpath_keys = _runtime_keys_at_slots(case, _xpath_param_slots(case))
    index_keys = _runtime_keys_at_slots(case, _index_slots(case))
    for key, value in values.items():
        if not isinstance(value, str) or not value.strip() or len(value) > 512 or "${" in value or any(unicodedata.category(c) in {"Cc", "Cf"} for c in value):
            raise ValueError(f"运行参数 {key} 须为非空、无模板或控制字符的字符串（最多512字符）")
        if key in vin_keys and not _VIN_TAIL_RE.fullmatch(value):
            raise ValueError(f"运行参数 {key} 用于 vin_tail 选车，须为 1-6 位字母数字车架号尾号")
        if key in poi_keys and not _POI_ID_RE.fullmatch(value):
            raise ValueError(f"运行参数 {key} 用于 POI 标识，只允许 1-64 位字母、数字、下划线或短横线")
        if key in index_keys and not _POSITIVE_INDEX_RE.fullmatch(value):
            raise ValueError(f"运行参数 {key} 须为 1-99 的正整数序号")
        if key in xpath_keys and _XPATH_UNSAFE_RE.search(value):
            raise ValueError(f"运行参数 {key} 用于目标定位，不能包含引号、方括号、反斜杠或尖括号")


def prepare(case, values=None):
    """Validate before device creation. Values are declarations, not independent evidence."""
    declared = declarations(case)
    values = {} if values is None else values
    if not isinstance(values, dict):
        raise ValueError("运行参数须为键值对映射")
    unknown = set(values) - set(declared)
    if unknown:
        raise ValueError("运行参数须完整且仅包含声明的字段：" + ", ".join(sorted(declared)))
    merged = {**defaults(case), **values}
    if set(merged) != set(declared):
        raise ValueError("运行参数须完整且仅包含声明的字段：" + ", ".join(sorted(declared)))
    _validate_values(case, merged)
    return dict(merged)


def prepare_suite_entry(case, suite_values: dict | None = None, entry_data: dict | None = None) -> tuple[dict[str, str] | None, str | None]:
    """Resolve one suite case entry's runtime data (suite --data < entry.data over defaults)."""
    decl = declarations(case) if isinstance(case, dict) else {}
    raw_suite = {} if suite_values is None else suite_values
    raw_entry = {} if entry_data is None else entry_data
    if not isinstance(raw_entry, dict):
        raise ValueError("套件条目 data 须为键值对映射")
    unknown_entry = sorted(set(raw_entry) - set(decl))
    if unknown_entry:
        cid = case.get("id") if isinstance(case, dict) else ""
        raise ValueError(f"用例 {cid} 未声明套件条目运行参数：{', '.join(unknown_entry)}")
    subset = {k: raw_suite[k] for k in decl if k in raw_suite}
    subset.update(raw_entry)
    case_defaults = defaults(case) if isinstance(case, dict) else {}
    missing_keys = sorted(set(decl) - set(case_defaults) - set(subset))
    if missing_keys:
        _validate_values(case, subset)
        return None, "缺少运行参数：" + ", ".join(missing_keys)
    return prepare(case, subset), None


def prepare_suite(cases, values=None, *, suite_id: str = "") -> dict[str, dict[str, str]]:
    """Validate suite-wide --data declarations before RunStore or device creation."""
    raw = {} if values is None else values
    if not isinstance(raw, dict):
        raise ValueError("运行参数须为键值对映射")
    per_case_decl: list[tuple[str, dict, dict]] = []
    union_declared: set[str] = set()
    for idx, case in enumerate(cases or ()):
        cid = case.get("id") if isinstance(case, dict) and case.get("id") else f"#{idx + 1}"
        decl = declarations(case) if isinstance(case, dict) else {}
        per_case_decl.append((cid, case, decl))
        union_declared.update(decl.keys())
    unknown = sorted(set(raw) - union_declared)
    if unknown:
        label = f"套件 {suite_id} " if suite_id else "该套件"
        raise ValueError(f"{label}中没有任何用例声明运行参数：{', '.join(unknown)}")
    routed: dict[str, dict[str, str]] = {}
    for cid, case, decl in per_case_decl:
        subset = {k: raw[k] for k in decl if k in raw}
        try:
            routed[cid] = prepare(case, subset)
        except ValueError as exc:
            raise ValueError(f"用例 {cid} 运行参数无效：{exc}") from exc
    return routed


def prepare_suite_isolated(cases, values=None, *, suite_id: str = "") -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Route valid per-case --data and isolate partial missing keys instead of aborting the whole suite."""
    raw = {} if values is None else values
    if not isinstance(raw, dict):
        raise ValueError("运行参数须为键值对映射")
    per_case_decl: list[tuple[str, dict, dict]] = []
    union_declared: set[str] = set()
    for idx, case in enumerate(cases or ()):
        cid = case.get("id") if isinstance(case, dict) and case.get("id") else f"#{idx + 1}"
        decl = declarations(case) if isinstance(case, dict) else {}
        per_case_decl.append((cid, case, decl))
        union_declared.update(decl.keys())
    unknown = sorted(set(raw) - union_declared)
    if unknown:
        label = f"套件 {suite_id} " if suite_id else "该套件"
        raise ValueError(f"{label}中没有任何用例声明运行参数：{', '.join(unknown)}")
    routed: dict[str, dict[str, str]] = {}
    missing: dict[str, str] = {}
    required_cids: list[str] = []
    for cid, case, decl in per_case_decl:
        case_defaults = defaults(case) if isinstance(case, dict) else {}
        req_keys = set(decl) - set(case_defaults)
        if req_keys:
            required_cids.append(cid)
        try:
            resolved, miss_msg = prepare_suite_entry(case, raw, None)
        except ValueError as exc:
            raise ValueError(f"用例 {cid} 运行参数无效：{exc}") from exc
        if miss_msg is not None:
            missing[cid] = miss_msg
        else:
            routed[cid] = resolved or {}
    if required_cids and all(cid in missing for cid in required_cids):
        first_cid = required_cids[0]
        raise ValueError(f"用例 {first_cid} 运行参数无效：{missing[first_cid]}（套件中所有需参用例均缺参数，请通过 --data 提供）")
    return routed, missing


def bind_assertion(assertion, values):
    out = deepcopy(assertion)
    field = "expected" if out.get("type") == "target_text_equals" else "text"
    if isinstance(out.get("any"), list):
        out["any"] = [
            next((value for key, value in values.items() if item == "${var:" + key + "}"), item)
            for item in out["any"]
        ]
    for key, value in values.items():
        if out.get(field) == "${var:" + key + "}":
            out[field] = value
    for check_field in ("text", "expected", "any"):
        val = out.get(check_field)
        items = val if (check_field == "any" and isinstance(val, list)) else [val] if isinstance(val, str) else []
        for item in items:
            if isinstance(item, str) and REF.search(item):
                raise ValueError(
                    f'断言 {out.get("id")} 含未解析变量引用 {item!r}；请确认 test_data 声明为 {{"runtime": true}} 并通过 --data 传参'
                )
    return out

