"""A K89 test must open the picker before K89 is the selected vehicle.

The header shape is derived from the real 2026-10-26 failed S4 observation;
these synthetic trees contain no account data and do not replace device runs.
"""
import pytest

from vpdtest.locate import resolve
from vpdtest.tree import UiTree


def _node(kind, children=(), **attributes):
    return {"attributes": {"type": kind, "bounds": "[0,0][1320,2848]", **attributes},
            "children": list(children)}


def _header(name="Different vehicle", *, clickable="true"):
    return [
        _node("Image", id="vehicleListBgImg"),
        _node("Column", [
            _node("Row", [
                _node("Row", [_node("Text", text=name, clickable=clickable,
                                    bounds="[54,186][494,265]"), _node("Image")]),
                _node("Row", [_node("Text", text="99+")]),
            ]),
            _node("Column", [_node("Text", text="问界K89", clickable="true")]),
        ]),
    ]


@pytest.mark.parametrize("cid", [f"TC-QK-{n}" for n in range(240, 250)])
@pytest.mark.parametrize("current_name", ["赛力斯M9 F2A", "问界K89"])
def test_k89_case_opens_header_without_assuming_target_is_selected(ws, cid, current_name):
    app = ws.app("qiankun_hm")
    case = ws.load_case(cid)
    step = next(s for s in case["steps"] if s["id"] == "S4")
    if step["action"] == "flow":
        step = next(s for s in app.flows[step["flow"]]["steps"] if s.get("target") == "qk_car_select")
    target = step["target"] if isinstance(step["target"], dict) else app.targets[step["target"]]
    tree = UiTree(_node("Stack", _header(current_name)))
    found = resolve("case-current-vehicle-entry", target, tree, None, app.dir)
    assert found["status"] == "found"
    assert found["attempts"][0]["node"]["text"] == current_name
    assert found["bounds"] == [54, 186, 494, 265]


def test_shared_picker_rejects_duplicate_header_candidates(ws):
    app = ws.app("qiankun_hm")
    tree = UiTree(_node("Stack", _header("Car A") + _header("Car B")))
    assert resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)["status"] == "ambiguous"


def _legacy_page(with_current_column=False):
    header = _node("Row", [_node("Row", [_node("Text", text="Legacy vehicle", clickable="true")],
                                bounds="[54,186][494,265]")])
    children = [header] + (_header("Current vehicle") if with_current_column else [])
    tree = _node("Stack", children)
    for kind in reversed(["root", "Navigation", "NavigationContent", "NavDestination",
                          "NavDestinationContent", "Navigation", "NavBar", "NavBarContent",
                          "Tabs", "Swiper", "TabContent"]):
        tree = _node(kind, [tree])
    return UiTree(tree)


def test_existing_legacy_layout_still_opens_its_header(ws):
    app = ws.app("qiankun_hm")
    found = resolve("qk_car_select", app.targets["qk_car_select"], _legacy_page(), None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [54, 186, 494, 265]


def test_legacy_and_current_layouts_cannot_hide_each_others_ambiguity(ws):
    app = ws.app("qiankun_hm")
    found = resolve("qk_car_select", app.targets["qk_car_select"], _legacy_page(True), None, app.dir)
    assert found["status"] == "ambiguous"


@pytest.mark.parametrize("variant", ["not_clickable", "body_text_only", "missing_background"])
def test_shared_picker_does_not_use_unrelated_or_inactive_text(ws, variant):
    app = ws.app("qiankun_hm")
    nodes = _header(clickable="false" if variant == "not_clickable" else "true")
    if variant == "body_text_only":
        nodes[1]["children"][0]["children"][0]["children"] = [_node("Image")]
    elif variant == "missing_background":
        nodes = nodes[1:]
    tree = UiTree(_node("Stack", nodes))
    assert resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)["status"] == "not_found"


def test_picker_matches_204_stack_column_row_row_layout_without_bg_img(ws):
    app = ws.app("qiankun_hm")
    tree_root = _node("Stack", [
        _node("Column", [
            _node("Row", [
                _node("Row", [
                    _node("Text", text="问界M9EV F2A", clickable="true", bounds="[54,186][508,265]"),
                    _node("Image", clickable="true"),
                ]),
            ]),
        ]),
    ])
    for kind in reversed(["root", "Navigation", "NavigationContent", "NavDestination",
                          "NavDestinationContent", "Navigation", "NavBar", "NavBarContent",
                          "Tabs", "Swiper", "TabContent"]):
        tree_root = _node(kind, [tree_root])
    found = resolve("qk_car_select", app.targets["qk_car_select"], UiTree(tree_root), None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [54, 186, 508, 265]


@pytest.mark.parametrize("wrap_column", [False, True])
def test_picker_matches_oh7_container_modal_204_layout(ws, wrap_column):
    """Issue #339/#340: OH-7 GRL-AL10 wraps Navigation inside root/ContainerModal/Column/Stack."""
    app = ws.app("qiankun_hm")
    inner = _node("Stack", [
        _node("Column", [
            _node("Row", [
                _node("Row", [
                    _node("Text", text="问界 F3", clickable="true", bounds="[46,141][243,208]"),
                    _node("Image", clickable="true"),
                ]),
            ]),
        ]),
    ])
    if wrap_column:
        inner = _node("Column", [inner])
    tree_root = inner
    for kind in reversed([
        "root", "ContainerModal", "Column", "Stack",
        "Navigation", "NavigationContent", "NavDestination", "NavDestinationContent",
        "Navigation", "NavBar", "NavBarContent", "Tabs", "Swiper", "TabContent",
    ]):
        tree_root = _node(kind, [tree_root])
    found = resolve("qk_car_select", app.targets["qk_car_select"], UiTree(tree_root), None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [46, 141, 243, 208]


def _wrap_204_nav(inner, *, container_modal=False, wrap_column=False):
    node = _node("Column", [inner]) if wrap_column else inner
    ancestors = [
        "Navigation", "NavigationContent", "NavDestination", "NavDestinationContent",
        "Navigation", "NavBar", "NavBarContent", "Tabs", "Swiper", "TabContent",
    ]
    if container_modal:
        ancestors = ["root", "ContainerModal", "Column", "Stack", *ancestors]
    else:
        ancestors = ["root", *ancestors]
    for kind in reversed(ancestors):
        node = _node(kind, [node])
    return node


def _qijing_image_header_children(*, logo_clickable="true", arrow_clickable="true", with_bg_img=False):
    col = _node("Column", [
        _node("Row", [
            _node("Row", [
                _node("Image", clickable=logo_clickable, bounds="[46,152][388,198]"),
                _node("Image", clickable=arrow_clickable, bounds="[399,166][426,184]"),
            ], bounds="[46,152][847,198]"),
            _node("Row", [_node("Text", text="99+")], bounds="[893,140][962,209]"),
        ], bounds="[0,95][1008,255]"),
    ])
    return ([_node("Image", id="vehicleListBgImg")] if with_bg_img else []) + [col]


@pytest.mark.parametrize("container_modal", [False, True])
@pytest.mark.parametrize("wrap_column", [False, True])
@pytest.mark.parametrize("with_bg_img", [False, True])
def test_picker_matches_qijing_clickable_image_logo_uniquely(ws, container_modal, wrap_column, with_bg_img):
    """Issue #343: 启境 GX7 等特殊车型 Row[1]/Row[1] 下含 2 个 clickable Image（车标 + 下拉箭头），唯一命中第 1 个车标。"""
    app = ws.app("qiankun_hm")
    stack = _node("Stack", _qijing_image_header_children(with_bg_img=with_bg_img))
    tree = UiTree(_wrap_204_nav(stack, container_modal=container_modal, wrap_column=wrap_column))
    found = resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [46, 152, 388, 198]


def test_picker_matches_bg_img_standalone_clickable_image_header(ws):
    app = ws.app("qiankun_hm")
    tree = UiTree(_node("Stack", _qijing_image_header_children(with_bg_img=True)))
    found = resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [46, 152, 388, 198]


@pytest.mark.parametrize("container_modal", [False, True])
@pytest.mark.parametrize("wrap_column", [False, True])
def test_picker_rejects_non_clickable_image_header(ws, container_modal, wrap_column):
    """Issue #343: 非 clickable Image 绝不可误命中。"""
    app = ws.app("qiankun_hm")
    stack = _node("Stack", _qijing_image_header_children(logo_clickable="false", arrow_clickable="false"))
    tree = UiTree(_wrap_204_nav(stack, container_modal=container_modal, wrap_column=wrap_column))
    found = resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)
    assert found["status"] == "not_found"


def test_picker_prefers_clickable_text_over_clickable_image_sibling(ws):
    """Text(clickable) + Image(clickable) 共存时唯一命中 Text，不报 ambiguous。"""
    app = ws.app("qiankun_hm")
    nodes = [
        _node("Image", id="vehicleListBgImg"),
        _node("Column", [
            _node("Row", [
                _node("Row", [
                    _node("Text", text="问界 F3", clickable="true", bounds="[46,141][243,208]"),
                    _node("Image", clickable="true", bounds="[250,160][278,180]"),
                ]),
            ]),
        ]),
    ]
    found = resolve("qk_car_select", app.targets["qk_car_select"], UiTree(_node("Stack", nodes)), None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [46, 141, 243, 208]


def test_picker_still_fails_closed_when_image_and_text_headers_coexist(ws):
    """多 header 并存（Text + Image 或双 Image）须 fail-closed 报 ambiguous。"""
    app = ws.app("qiankun_hm")
    mixed = _header("Car A") + _qijing_image_header_children(with_bg_img=True)
    assert resolve("qk_car_select", app.targets["qk_car_select"], UiTree(_node("Stack", mixed)), None, app.dir)["status"] == "ambiguous"
    dual_img = _qijing_image_header_children(with_bg_img=True) + _qijing_image_header_children(with_bg_img=True)
    assert resolve("qk_car_select", app.targets["qk_car_select"], UiTree(_node("Stack", dual_img)), None, app.dir)["status"] == "ambiguous"

