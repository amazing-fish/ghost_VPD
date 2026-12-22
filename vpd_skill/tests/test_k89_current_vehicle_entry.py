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
    step = next((s for s in case["steps"] if s["id"] == "S4"), None)
    if step is None:
        assert any(
            isinstance(cap, dict)
            and cap.get("capability") in ("vpd_ready", "vehicle_vin")
            and cap.get("vin_tail")
            for cap in (case.get("requires_capabilities") or [])
        )
        step = next(s for s in app.flows["switch_vehicle"]["steps"] if s.get("target") == "qk_car_select")
    elif step["action"] == "flow":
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


def _floating_stack_204_obs0004(
    *,
    nested_row=False,
    use_text=False,
    logo_clickable="true",
    arrow_clickable="true",
    empty_first_col=True,
):
    """Issue #343 comment-3 实机 obs-0004 拓扑：vehicleListBgImg 在 Stack[1]/Column[1]，车名条在兄弟悬浮 Stack[2]。"""
    if use_text:
        header_items = [
            _node("Text", text="问界 F3", clickable=logo_clickable, bounds="[46,141][243,208]"),
            _node("Image", clickable=arrow_clickable, bounds="[250,160][278,180]"),
        ]
    else:
        header_items = [
            _node("Image", clickable=logo_clickable, bounds="[46,152][388,198]"),
            _node("Image", clickable=arrow_clickable, bounds="[399,166][426,184]"),
        ]
    if nested_row:
        header_row = _node("Row", [
            _node("Row", header_items, bounds="[46,152][847,198]"),
            _node("Row", [_node("Text", text="99+"), _node("Image", clickable="true", bounds="[900,150][950,200]")],
                  bounds="[893,140][962,209]"),
        ], bounds="[0,95][1008,255]")
    else:
        header_row = _node("Row", header_items, bounds="[0,95][1008,255]")

    floating_cols = ([_node("Column", [], bounds="[0,95][1008,255]")] if empty_first_col else []) + [
        _node("Column", [header_row], bounds="[0,95][1008,255]"),
    ]
    return _node("Stack", [
        _node("Stack", [
            _node("Column", [
                _node("__Common__", id="vehicleListBgImg", bounds="[0,368][1008,1058]"),
            ], bounds="[0,95][1008,1127]"),
            _node("Column", [
                _node("Row", [_node("Text", text="1368 km")], bounds="[0,266][1008,375]"),
                _node("Row", [_node("Text", text="58%")], bounds="[0,375][1008,439]"),
            ], bounds="[0,95][1008,439]"),
            _node("Column", [
                _node("Row", [_node("Image", clickable="true", bounds="[337,1043][400,1087]")],
                      clickable="true", bounds="[337,1043][671,1087]"),
            ], bounds="[0,1043][1008,1173]"),
        ], bounds="[0,95][1008,1173]"),
        _node("Column", [], bounds="[0,255][1008,485]"),
        _node("Stack", floating_cols, bounds="[0,95][1008,254]"),
    ], bounds="[0,95][1008,1996]")


@pytest.mark.parametrize("nested_row", [False, True])
@pytest.mark.parametrize("empty_first_col", [True, False])
@pytest.mark.parametrize("container_modal", [False, True])
def test_picker_matches_204_floating_sibling_stack_image_header(ws, nested_row, empty_first_col, container_modal):
    """Issue #343 obs-0004: 车名条在 vehicleListBgImg 所在 Stack 的兄弟悬浮 Stack 内，唯一命中车标 Image。"""
    app = ws.app("qiankun_hm")
    inner = _floating_stack_204_obs0004(nested_row=nested_row, empty_first_col=empty_first_col)
    tree = UiTree(_wrap_204_nav(inner, container_modal=container_modal))
    found = resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [46, 152, 388, 198]


@pytest.mark.parametrize("nested_row", [False, True])
def test_picker_matches_204_floating_sibling_stack_text_header_over_arrow(ws, nested_row):
    """悬浮 Stack 下 Text(clickable) + Image(clickable) 共存时唯一命中 Text。"""
    app = ws.app("qiankun_hm")
    inner = _floating_stack_204_obs0004(nested_row=nested_row, use_text=True)
    tree = UiTree(_wrap_204_nav(inner, container_modal=True))
    found = resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [46, 141, 243, 208]


@pytest.mark.parametrize("nested_row", [False, True])
def test_picker_rejects_non_clickable_floating_sibling_stack_images(ws, nested_row):
    """悬浮 Stack 下非 clickable Image 仍须返回 not_found。"""
    app = ws.app("qiankun_hm")
    inner = _floating_stack_204_obs0004(nested_row=nested_row, logo_clickable="false", arrow_clickable="false")
    tree = UiTree(_wrap_204_nav(inner, container_modal=True))
    found = resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)
    assert found["status"] == "not_found"


def test_picker_floating_sibling_stack_fails_closed_on_duplicate_headers(ws):
    """双悬浮 Stack header 并存须 fail-closed 报 ambiguous。"""
    app = ws.app("qiankun_hm")
    dual = _node("Column", [_floating_stack_204_obs0004(nested_row=False), _floating_stack_204_obs0004(nested_row=True)])
    assert resolve("qk_car_select", app.targets["qk_car_select"], UiTree(dual), None, app.dir)["status"] == "ambiguous"


def _unfolded_obs0009_tree(
    *,
    use_text=False,
    logo_clickable="true",
    arrow_clickable="true",
    opacity="0.000000",
    dummy_row_in_zero_mask=False,
    decoy_in_first_stack=False,
    with_bottom_flat_banner=False,
    duplicate_floating_stack=False,
    container_modal=False,
    wrap_column=False,
):
    """Issue #343 c7 obs-0009 (2584x1828 unfolded, 0 non-empty id, no vehicleListBgImg)."""
    if use_text:
        items = [
            _node("Text", text="Sample Vehicle", clickable=logo_clickable, bounds="[44,159][280,203]"),
            _node("Image", clickable=arrow_clickable, bounds="[382,173][408,190]"),
        ]
    else:
        items = [
            _node("Image", clickable=logo_clickable, bounds="[44,159][371,203]"),
            _node("Image", clickable=arrow_clickable, bounds="[382,173][408,190]"),
        ]
    header_row = _node("Row", [
        _node("Row", items, bounds="[44,159][840,203]"),
        _node("Row", [_node("Column", [_node("Badge", [_node("Text", text="99+")])])], bounds="[2440,145][2540,210]"),
    ], bounds="[0,95][2584,254]")
    mask_kids = ([_node("Row", [_node("Row", [_node("Image", clickable="true", bounds="[1,1][2,2]")])])]
                 if dummy_row_in_zero_mask else [])
    mask_attrs = {"opacity": opacity} if opacity is not None else {}
    header_col_attrs = {"opacity": "1.000000"} if opacity is not None else {}
    floating_stack = _node("Stack", [
        _node("Column", mask_kids, bounds="[0,95][2584,254]", **mask_attrs),
        _node("Column", [header_row], bounds="[0,95][2584,254]", **header_col_attrs),
    ], bounds="[0,95][2584,254]", zIndex="4")
    first_stack_kids = [
        _node("Column", [_node("Row", [_node("Text", text="1200 km")])], bounds="[0,266][2584,439]"),
    ]
    if decoy_in_first_stack:
        first_stack_kids.append(_node("Column", [
            _node("Row", [_node("Row", [_node("Image", clickable="true", bounds="[10,500][100,560]")])]),
        ]))
    tab_stack_kids = [
        _node("Rect", bounds="[0,0][2584,1828]"),
        _node("Image", bounds="[0,0][2584,900]"),
        _node("Column", [_node("Refresh", [_node("Scroll", [])])]),
        _node("Stack", first_stack_kids, bounds="[0,95][2584,1173]"),
        _node("Column", [], bounds="[0,255][2584,485]"),
        floating_stack,
    ]
    if duplicate_floating_stack:
        tab_stack_kids.append(floating_stack)
    if with_bottom_flat_banner:
        tab_stack_kids.append(_node("Stack", [
            _node("Column", [
                _node("Row", [_node("Text", text="Banner", clickable="true", bounds="[100,1500][400,1560]")]),
            ]),
        ], bounds="[0,1480][2584,1600]"))
    return _wrap_204_nav(_node("Stack", tab_stack_kids, bounds="[0,95][2584,1828]"),
                         container_modal=container_modal, wrap_column=wrap_column)


@pytest.mark.parametrize("container_modal", [False, True])
@pytest.mark.parametrize("wrap_column", [False, True])
def test_picker_matches_unfolded_obs0009_without_ids(ws, container_modal, wrap_column):
    """Issue #343 c7 obs-0009: 展开态无 id / 无 vehicleListBgImg 拓扑唯一命中悬浮层车标。"""
    app = ws.app("qiankun_hm")
    tree = UiTree(_unfolded_obs0009_tree(
        dummy_row_in_zero_mask=True,
        decoy_in_first_stack=True,
        with_bottom_flat_banner=True,
        container_modal=container_modal,
        wrap_column=wrap_column,
    ))
    found = resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [44, 159, 371, 203]


@pytest.mark.parametrize("opacity", [None, "0.500000"])
def test_picker_matches_unfolded_obs0009_text_header_and_opacity_absent(ws, opacity):
    app = ws.app("qiankun_hm")
    tree = UiTree(_unfolded_obs0009_tree(use_text=True, opacity=opacity, container_modal=True))
    found = resolve("qk_car_select", app.targets["qk_car_select"], tree, None, app.dir)
    assert found["status"] == "found"
    assert found["bounds"] == [44, 159, 280, 203]


def test_picker_unfolded_obs0009_negative_and_ambiguous_guards(ws):
    app = ws.app("qiankun_hm")
    non_click = UiTree(_unfolded_obs0009_tree(logo_clickable="false", arrow_clickable="false"))
    assert resolve("qk_car_select", app.targets["qk_car_select"], non_click, None, app.dir)["status"] == "not_found"

    dup = UiTree(_unfolded_obs0009_tree(duplicate_floating_stack=True))
    assert resolve("qk_car_select", app.targets["qk_car_select"], dup, None, app.dir)["status"] == "ambiguous"
