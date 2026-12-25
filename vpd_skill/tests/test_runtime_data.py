"""Run-only scalar binding, with synthetic names unrelated to field fixtures."""
from copy import deepcopy
import pytest
from vpdtest import runtime_data
from vpdtest.cases import content_hash, execution_structure_issues
from vpdtest.params import Params
from vpdtest.runner import run_case
VALUES = {"fav_spot": "Q-test spot", "fav_waypoint": "R-test point", "fav_spot_floor": "L1层", "fav_waypoint_floor": "B2层"}


def _synthetic_runtime_case():
    return {
        "id": "TC-SYN-RT-4",
        "app": "qiankun_hm",
        "test_data": {k: {"runtime": True} for k in VALUES},
        "steps": [
            {"id": "S6", "action": "input", "target": "qk_search_input", "text": "${var:fav_spot}"},
            {"id": "S7", "action": "wait", "duration_s": 0},
            {"id": "S11", "action": "input", "target": "qk_search_input", "text": "${var:fav_waypoint}"},
            {"id": "S12", "action": "wait", "duration_s": 0},
        ],
        "assertions": [
            {"id": "A1-query", "at": "S7", "type": "target_text_equals", "target": "qk_search_input", "expected": "${var:fav_spot}"},
            {"id": "A1", "at": "S7", "type": "text_present", "text": "${var:fav_spot_floor}", "exact": True, "within": "qk_search_name_result_row"},
            {"id": "A2-query", "at": "S12", "type": "target_text_equals", "target": "qk_search_input", "expected": "${var:fav_waypoint}"},
            {"id": "A2", "at": "S12", "type": "text_present", "text": "${var:fav_waypoint_floor}", "exact": True, "within": "qk_search_name_result_row"},
        ],
        "cleanup": [],
    }


def test_missing_fixture_is_rejected_before_any_device(ws, monkeypatch):
    monkeypatch.setattr(ws, 'device', lambda *a, **k: pytest.fail('device must not be created'))
    with pytest.raises(ValueError, match='运行参数'):
        run_case(ws, case=_synthetic_runtime_case())


def test_data_is_run_only_and_does_not_change_case_hash(ws):
    case = _synthetic_runtime_case(); original = deepcopy(case)
    values = runtime_data.prepare(case, VALUES)
    assert execution_structure_issues(case, ws.app(case['app'])) == []
    params = Params(case['test_data'], {}, 'run-synthetic'); params.vars.update(values)
    s6 = next(s for s in case['steps'] if s['id'] == 'S6')
    assert params.subst(s6['text']) == VALUES['fav_spot']
    assertions = {a['id']: runtime_data.bind_assertion(a, values) for a in case['assertions']}
    assert assertions['A1-query']['expected'] == VALUES['fav_spot']
    assert assertions['A1']['text'] == VALUES['fav_spot_floor']
    assert assertions['A1']['within'] == 'qk_search_name_result_row'
    assert case == original and content_hash(case) == content_hash(original)


@pytest.mark.parametrize('bad', ['', '  ', None, 7, {}, '${var:other}', '${read:R1}', 'a\nb', '\x7f', '\u200b', 'a'*513])
def test_invalid_values_rejected(ws, bad):
    with pytest.raises(ValueError): runtime_data.prepare(_synthetic_runtime_case(), {**VALUES, 'fav_spot': bad})


@pytest.mark.parametrize('key', ['target', 'expect_state', 'when', 'side_effect', 'text_suffix'])
def test_cannot_use_runtime_data_to_change_step_semantics(ws, key):
    c = _synthetic_runtime_case(); next(s for s in c['steps'] if s['id'] == 'S6')[key] = '${var:fav_spot}'
    assert runtime_data.structure_issues(c, ws.app(c['app']))


def test_cannot_bind_runtime_data_in_target_strategy(ws):
    c = _synthetic_runtime_case(); app = ws.app(c['app'])
    app.targets['qk_search_input']['strategies'][0]['value'] = '${var:fav_spot}'
    assert runtime_data.structure_issues(c, app)


@pytest.mark.parametrize('change', [{'unknown':'x'}, {'fav_spot':'x'}])
def test_unknown_or_partial_values_are_rejected(ws, change):
    with pytest.raises(ValueError): runtime_data.prepare(_synthetic_runtime_case(), change)


def test_static_data_cannot_be_overridden(ws):
    with pytest.raises(ValueError): runtime_data.prepare({'test_data': {'name':'fixed'}}, {'name':'other'})


def test_existing_non_runtime_cases_require_no_new_data():
    assert runtime_data.prepare({'test_data': {'name':'fixed'}}) == {}


def test_nonexact_text_match_is_not_a_runtime_sink(ws):
    c = _synthetic_runtime_case(); c['assertions'][1]['exact'] = False
    assert runtime_data.structure_issues(c, ws.app(c['app']))

from test_condition_runner import condition_rig, COMMON_RULE
from test_read_references import _rig, _dispatch
from vpdtest.util import read_json, write_json

@pytest.mark.parametrize('confirmed', [True, False])
def test_real_runner_records_runtime_inputs_without_claiming_measurement(condition_rig, confirmed):
    ws, case, spec = _rig(condition_rig, value='synthetic chosen name')
    case['test_data'] = {'name': {'runtime': True}}
    case['steps'] = [case['steps'][0], {**case['steps'][2], 'text': '${var:name}'}]
    case['assertions'][0].update(text='${var:name}', exact=True)
    if not confirmed:
        path=ws.root / 'knowledge' / 'items.json'; data=read_json(path)
        next(k for k in data['items'] if k['id']==COMMON_RULE)['status']='unconfirmed';write_json(path,data)
    run=run_case(ws, case=case, device_spec=spec, propose=False, runtime_values={'name':'synthetic chosen name'})
    assert len(_dispatch(run)) == 1
    assert run['runtime_data'] == {'values':{'name':'synthetic chosen name'}, 'source':'run_arguments', 'measured':False}
    assert run['test_data']['name'] == 'synthetic chosen name'
    assert run['assertions'][0]['result'] == ('pass' if confirmed else 'pending')
    assert run['case']['hash'] == content_hash(case)


def test_runtime_input_cannot_make_wrong_result_pass(condition_rig):
    ws, case, spec = _rig(condition_rig, value='synthetic chosen name', result='different object')
    case['test_data'] = {'name': {'runtime': True}}
    case['steps'] = [case['steps'][0], {**case['steps'][2], 'text': '${var:name}'}]
    case['assertions'][0].update(text='${var:name}', exact=True)
    run=run_case(ws, case=case, device_spec=spec, propose=False, runtime_values={'name':'synthetic chosen name'})
    assert run['assertions'][0]['result'] == 'fail'

def test_direct_params_cannot_input_a_declaration_or_placeholder():
    params=Params({'name':{'runtime':True}}, {}, 'synthetic')
    with pytest.raises(ValueError, match='尚未设置'):
        params.subst('${var:name}')


def test_cli_duplicate_runtime_values_fail_before_run(ws, monkeypatch):
    from vpdtest.cli import build_parser
    from vpdtest import commands
    args=build_parser().parse_args(['run','TC-QK-230','--data','fav_spot=a','--data','fav_spot=b'])
    monkeypatch.setattr(commands, 'run_case', lambda *a, **k: pytest.fail('no run'))
    with pytest.raises(ValueError, match='重复'):
        commands.cmd_run(ws,args)


def test_truthy_nonboolean_runtime_declaration_is_rejected(ws):
    case = _synthetic_runtime_case(); case['test_data']['fav_spot'] = {'runtime': 1}
    assert runtime_data.structure_issues(case, ws.app(case['app']))


def test_replay_snapshot_retains_runtime_values_and_rejects_same_run_drift(condition_rig):
    from vpdtest.cases import record_replay
    ws, case, spec = _rig(condition_rig, value='synthetic chosen name')
    case['test_data']={'name':{'runtime':True}}
    case['steps']=[case['steps'][0],{**case['steps'][2],'text':'${var:name}'}]
    case['assertions'][0].update(text='${var:name}',exact=True)
    write_json(ws.case_path(case['id']),case)
    run=run_case(ws,case=case,device_spec=spec,propose=False,runtime_values={'name':'synthetic chosen name'})
    saved=record_replay(ws,case['id'],run)
    assert saved['replays'][-1]['runtime_data']==run['runtime_data']
    assert len(record_replay(ws,case['id'],run)['replays'])==1
    changed=deepcopy(run);changed['runtime_data']['values']['name']='another name'
    with pytest.raises(ValueError,match='runtime_data'):
        record_replay(ws,case['id'],changed)
    changed['run_id']+='-other'
    assert len(record_replay(ws,case['id'],changed)['replays'])==2
    absent=deepcopy(run);absent.pop('runtime_data')
    with pytest.raises(ValueError,match='摘要缺失'):
        record_replay(ws,case['id'],absent)


def test_tc242_parameterization_and_injection_guards(ws):
    case = ws.load_case('TC-QK-242')
    app = ws.app(case['app'])
    assert execution_structure_issues(case, app) == []
    good = {'parking_area': '金桥出口加工区', 'spot_title': 'L2层-B012 车位', 'spot_query': 'B012', 'poi_id': 'poi_9988', 'vin_tail': 'S00133'}
    assert runtime_data.prepare(case, good) == good
    for bad_poi in ('4000"1913', 'poi/x', 'poi id'):
        with pytest.raises(ValueError, match='POI'):
            runtime_data.prepare(case, {**good, 'poi_id': bad_poi})
    for bad_xpath in ('park"name', "a'b", 'x[1]', 'y<z'):
        with pytest.raises(ValueError, match='目标定位'):
            runtime_data.prepare(case, {**good, 'parking_area': bad_xpath})
        with pytest.raises(ValueError, match='目标定位'):
            runtime_data.prepare(case, {**good, 'spot_title': bad_xpath})


def test_defect5_fail_closed_hardcoded_test_data_or_unbound_assertion(ws):
    c = _synthetic_runtime_case()
    c['test_data']['fav_spot'] = '20号车位'  # static string instead of {"runtime": true}
    issues = runtime_data.structure_issues(c, ws.app(c['app']))
    assert any('fav_spot' in i['problem'] and 'runtime' in i['problem'] for i in issues), issues

    all_static = deepcopy(c)
    all_static['test_data'] = {'fav_spot': 'a', 'fav_spot_floor': 'B1', 'fav_waypoint': 'b', 'fav_waypoint_floor': 'L1'}
    issues_all = runtime_data.structure_issues(all_static, ws.app(all_static['app']))
    assert any(i['field'].startswith('assertions.') for i in issues_all), issues_all

    with pytest.raises(ValueError, match='未解析变量引用'):
        runtime_data.bind_assertion({'id': 'A1', 'type': 'text_present', 'text': '${var:fav_spot}'}, {})
    with pytest.raises(ValueError, match='未解析变量引用'):
        runtime_data.bind_assertion({'id': 'A_ANY', 'type': 'text_present_any', 'any': ['${var:missing}']}, {})



def test_dec214_knowledge_confirmed_and_tc214_lint_clean(ws):
    from vpdtest import cases as C
    from vpdtest.knowledge import KnowledgeStore
    kn = KnowledgeStore(ws.root)
    assert kn.get('K-QK-014')['status'] == 'confirmed'
    assert kn.get('K-QK-006')['status'] == 'confirmed'
    case = ws.load_case('TC-QK-214')
    issues = C.lint(case, ws.app(case['app']), kn, ws.policy())
    assert issues == [], issues


def test_unresolved_expect_text_and_with_params_local_fallback(ws, tmp_path):
    from vpdtest.params import with_params
    t = {'strategies': [{'kind': 'xpath', 'value': '//*[@text="${param:spot_title}"]'}]}
    resolved = with_params(t, None, {'spot_title': 'B1-001'})
    assert resolved['strategies'][0]['value'] == '//*[@text="B1-001"]'
    assert t['strategies'][0]['value'] == '//*[@text="${param:spot_title}"]'

    from types import SimpleNamespace
    from vpdtest.execute import Executor
    from vpdtest.util import write_json
    world_path = tmp_path / 'w.json'
    write_json(world_path, {
        'bundle': 'com.yinwang.qiankunapp.hm', 'app_version': '2.0.4.100',
        'screen': [1000, 2000], 'initial': {'foreground': 'com.yinwang.qiankunapp.hm'},
        'launch_screen': 's0',
        'screens': {'s0': {'root': {'t': 'Column', 'b': [0, 0, 1000, 2000], 'children': [{'t': 'Text', 'text': 'hello', 'b': [10, 10, 200, 50]}]}}},
    })
    dev = ws.device(f'replay:{world_path}')
    dev.launch('com.yinwang.qiankunapp.hm', 'EntryAbility')
    from vpdtest.observe import RunStore
    store = RunStore(tmp_path / 'runs', 'run-exp-fail')
    app = ws.app('qiankun_hm')
    fake_obs = {
        'obs_id': 'obs-1', 'ts': '2026-12-08T12:00:00+08:00', 'fresh': True,
        'foreground': app.bundle, 'process_alive': True,
        'page': {'state': 'unknown', 'interrupts': [], 'process_alive': True},
        'tree': {'status': 'ok'}, 'texts': ['hello'], 'screenshot': {},
    }
    ex = Executor(SimpleNamespace(
        ws=ws, app=app, device=dev, store=store,
        observe=lambda label, **_kw: (fake_obs, None),
        actions=0, params=None, policy=ws.policy(),
        safety_hold=False, motion=SimpleNamespace(armed=False, locked=lambda: False, record_step=lambda *a, **k: None),
        conditions={}, step_results={}, dispatcher=SimpleNamespace(), recover_enabled=False,
        timeout_margin=0, overlay=None,
    ))
    with pytest.raises(ValueError, match='未解析模板引用'):
        ex._post({'id': 'S_BAD', 'action': 'wait', 'duration_s': 0, 'expect_text': '${var:missing}', 'timeout_s': 0.1}, 1, 'TC-SYNTH', was_in_app=False)


