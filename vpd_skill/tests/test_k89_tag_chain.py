"""Tag selection, empty-query and same-POI counterexamples use the real assertion path."""
import pytest

from vpdtest import runtime_data
from vpdtest.conditions import evaluate_guard
from vpdtest.execute import _measure
from vpdtest.knowledge import KnowledgeStore
from vpdtest.locate import resolve
from vpdtest.params import Params, with_params
from vpdtest.tree import UiTree
from vpdtest.verdict import evaluate_assertion

DEFAULT_RUNTIME = {
    "parking_area": "由度金闽园地下停车场",
    "poi_id": "4000191310",
    "spot_title": "B1层-A207 车位",
    "spot_query": "A207",
    "vin_tail": "000228",
}
ALT_RUNTIME = {
    "parking_area": "金桥出口加工区",
    "poi_id": "99887766",
    "spot_title": "L2层-B012 车位",
    "spot_query": "B012",
    "vin_tail": "S00133",
}


def node(kind, text="", children=(), **attrs):
    return {"attributes": {"type": kind, "text": text, "bounds": "[0,0][1000,900]", **attrs},
            "children": list(children)}


def tree(*, selected=True, query="", park="由度金闽园地下停车场", poi="4000191310", title="B1层-A207 车位"):
    chip=node("Row", children=[node("Text", "楼梯口")], backgroundColor="#FFEFF2F9" if selected else "#FFFFFFFF")
    result=result_group(park, poi, title)
    return UiTree(node("Column", children=[node("RelativeContainer", id="SearchPoiPage", children=[
        node("SearchField",query,id="__SearchField__search_input"),node("Row",id="my_location_and_filter_view",children=[chip]),
        node("Column", id="search_list", children=[node("List", children=[result])])])]))


def result_group(park, poi, title):
    # Actual single-park boundary observed in live obs-0035. Heading and POI are
    # direct siblings within this group, never arbitrary descendants of the list.
    group=node("Column", children=[node("Column", children=[node("Row", children=[node("Text", park)])]),
        node("__Common__", id="searchPoiSpot_"+poi,
             children=[node("Row", children=[node("Text",title),node("Text","路线")])])])
    return node("__Common__", children=[node("Row", children=[node("Image"),node("Stack",children=[group])])])


def _param_target(case, app, step, runtime_values):
    params = Params(case["test_data"], {}, "run-k89-tag")
    params.vars.update(runtime_data.prepare(case, runtime_values))
    local = params.subst(step.get("target_params") or {})
    return with_params(app.targets[step["target"]], params, local)


@pytest.mark.parametrize("selected,query,expected", [(True,"",True),(False,"",False),(True,"A207",False)])
def test_selected_tag_and_blank_query_are_separate_requirements(ws, selected, query, expected):
    case=ws.load_case("TC-QK-242")
    app=ws.app(case["app"])
    ui=tree(selected=selected,query=query)
    observed={"obs_id":"fixture","fresh":True,"tree":{"status":"ok"}}
    knowledge=KnowledgeStore(ws.root).bind({"app":"qiankun_hm","app_version":"1.0.26.100"})
    outcomes=[]
    for aid in ["A_TAG_SELECTED","A_QUERY_EMPTY"]:
        assertion=next(a for a in case["assertions"] if a["id"]==aid)
        r=evaluate_assertion(assertion,{"S_FILTER":{"outcome":"passed","final_obs":"fixture"}},
                             lambda _: (observed,ui),knowledge,app)
        outcomes.append(r["result"]=="pass")
    assert all(outcomes) is expected


@pytest.mark.parametrize("runtime_values", [DEFAULT_RUNTIME, ALT_RUNTIME])
@pytest.mark.parametrize("variant,expected", [({},True),({"park":"其他园区"},False),
    ({"poi":"another-poi"},False),({"title":"L1层-误配 车位"},False)])
def test_result_must_match_same_park_floor_and_poi_not_just_a207_text(ws, runtime_values, variant, expected):
    case=ws.load_case("TC-QK-242")
    app=ws.app(case["app"])
    ui_kwargs = {
        "park": variant.get("park", runtime_values["parking_area"]),
        "poi": variant.get("poi", runtime_values["poi_id"]),
        "title": variant.get("title", runtime_values["spot_title"]),
    }
    ui=tree(**ui_kwargs)
    step=next(s for s in case["steps"] if s["id"]=="S_RESULT")
    target = _param_target(case, app, step, runtime_values)
    loc=resolve(step["target"],target,ui,None,app.dir)
    measurement=_measure(ui,loc,step) if loc["status"]=="found" else {"value":None}
    knowledge=KnowledgeStore(ws.root).bind({"app":"qiankun_hm","app_version":"2.0.4.100"})
    values=runtime_data.prepare(case, runtime_values)
    observed={"obs_id":"fixture","fresh":True,"tree":{"status":"ok"},"screenshot":{},"page":{"state":"qk_spot_search"}}
    step_res={"outcome":"passed","measurement":measurement,"final_obs":"fixture"}
    for aid in ("A_SAME_POI", "A_SAME_PARK_TEXT", "A_SAME_SPOT_TEXT"):
        assertion=runtime_data.bind_assertion(next(a for a in case["assertions"] if a["id"]==aid), values)
        result=evaluate_assertion(assertion,{"S_RESULT":step_res},lambda _:(observed,ui),knowledge,app)
        if expected:
            assert result["result"] == "pass", (aid, result)
    same_poi_res=evaluate_assertion(runtime_data.bind_assertion(next(a for a in case["assertions"] if a["id"]=="A_SAME_POI"), values),
                                    {"S_RESULT":step_res},lambda _:(observed,ui),knowledge,app)
    assert (same_poi_res["result"]=="pass") is expected


@pytest.mark.parametrize("variant", ["split_parks", "split_same_park_name", "wrapper_only", "duplicate_groups"])
def test_result_group_cannot_combine_heading_and_poi_across_boundaries(ws, variant):
    case=ws.load_case("TC-QK-242")
    app=ws.app(case["app"])
    groups=[result_group("由度金闽园地下停车场", "different-poi", "B1层-A208 车位"),
            result_group("其他园区", "4000191310", "B1层-A207 车位")]
    if variant == "split_same_park_name":
        groups[1]=result_group("其他园区", "4000191310", "B1层-A207 车位")
        groups[0]=node("Column",children=[node("Text","由度金闽园地下停车场"),groups[0]])
    elif variant == "wrapper_only":
        groups=[node("Column",children=[node("Text","由度金闽园地下停车场"),groups[1]])]
    elif variant == "duplicate_groups":
        groups=[result_group("由度金闽园地下停车场", "4000191310", "B1层-A207 车位") for _ in range(2)]
    ui=UiTree(node("RelativeContainer",id="SearchPoiPage",children=[
        node("Column",id="search_list",children=[node("List",children=groups)])]))
    step=next(s for s in case["steps"] if s["id"]=="S_RESULT")
    target = _param_target(case, app, step, DEFAULT_RUNTIME)
    loc=resolve(step["target"],target,ui,None,app.dir)
    assert loc["status"] == ("ambiguous" if variant == "duplicate_groups" else "not_found")
    measurement=_measure(ui,loc,step) if loc["status"]=="found" else {"value":None}
    assertion=next(a for a in case["assertions"] if a["id"]=="A_SAME_POI")
    knowledge=KnowledgeStore(ws.root).bind({"app":"qiankun_hm","app_version":"1.0.26.100"})
    result=evaluate_assertion(assertion,{"S_RESULT":{"outcome":"passed","measurement":measurement}},lambda _:None,knowledge,app)
    assert result["result"] != "pass"


@pytest.mark.parametrize("selected,expected_status", [(True, "true"), (False, "false")])
def test_parameterized_condition_a207_stair_selected(ws, selected, expected_status):
    case=ws.load_case("TC-QK-242")
    app=ws.app(case["app"])
    bg = "#1A4EA2FF" if selected else "#1AAFBEDC"
    ui=UiTree(node("Column", children=[
        node("Text", "添加标签"),
        node("Text", ALT_RUNTIME["spot_title"]),
        node("Row", clickable="true", backgroundColor=bg, children=[node("Text", "楼梯口")]),
    ]))
    obs={"obs_id":"obs-1","fresh":True,"ts":"2026-12-08T12:00:00+08:00","clock_s":10.0,"action_epoch":1,
         "scope":{"app":"qiankun_hm","app_version":"2.0.4.100"},"tree":{"status":"ok"},"page":{"state":"unknown"}}
    params=Params(case["test_data"], {}, "run-cond")
    params.vars.update(runtime_data.prepare(case, ALT_RUNTIME))
    res=evaluate_guard({"condition":"a207_stair_selected","equals":True}, case["conditions"], {},
                       lambda _: (obs, ui), app, obs, ui, params=params, local={"spot_title": ALT_RUNTIME["spot_title"]})
    assert res["status"] == expected_status, res

