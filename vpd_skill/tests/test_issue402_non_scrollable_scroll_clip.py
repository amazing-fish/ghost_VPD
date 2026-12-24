"""#402: Fail-closed per-side effective clip for CLIP_TYPES containers using origBounds.

Reconstructs the real-device HOP-AL00 (OpenHarmony 7.0, unfolded 1828x2584) qiankun_hm
password login UI tree (`login-20261223-163103-f631`) and verifies:
1. CLIP_TYPES containers (`Scroll`, `List`, etc.) with strictly larger `origBounds`, no covering
   sibling/later-overlay/IME keyboard box on an expanded strip, no enclosing-ancestor cap on that
   side, and a consistent descendant inside that strip recover that side to `origBounds ∩ inherited`,
   resolving `qk_number_input` (`idx 102`, `visible_fraction == 1.0`, `point == [950, 624]`),
   passing `touch_target`/`touch_check` (hitting `idx 102`, not prior-page `idx 18 Image`),
   and unblocking `login_app` end-to-end.
2. All fail-closed safety invariants hold: normal scrolled containers (`origBounds == bounds`),
   covering siblings or later ancestor-siblings (including IME keyboard boxes and key-less opaque IME),
   missing/equal/smaller/malformed `origBounds`, overflow outside `origBounds`, nested
   `CLIP_TYPES`/`scrollable` containers, hidden lineage, offscreen containers (`vis_rect is None`),
   and `MODAL_TYPES` (`Dialog`) remain strictly gated.
"""
from __future__ import annotations

import copy
import json
from typing import Optional

import pytest

from vpdtest.devices.replay import ReplayDevice
from vpdtest.locate import resolve
from vpdtest.login import login_app
from vpdtest.outcomes import DeviceResult
from vpdtest.tree import UiTree
from vpdtest.util import write_json

BUNDLE = "com.yinwang.qiankunapp.hm"


def _raw_node(
    node_type: str,
    bounds: Optional[tuple[int, int, int, int]],
    *,
    orig_bounds: Optional[str | tuple[int, int, int, int]] = None,
    text: str = "",
    hint: str = "",
    clickable: bool = False,
    scrollable: bool = False,
    visible: Optional[str | bool] = True,
    clip: Optional[bool] = None,
    bundle: str = BUNDLE,
    extra: Optional[dict] = None,
    children: Optional[list] = None,
) -> dict:
    attrs: dict[str, str] = {
        "type": node_type,
        "text": text,
        "id": "",
        "description": "",
        "bounds": "" if bounds is None else f"[{bounds[0]},{bounds[1]}][{bounds[2]},{bounds[3]}]",
        "clickable": "true" if clickable else "false",
        "enabled": "true",
        "selected": "false",
        "scrollable": "true" if scrollable else "false",
    }
    if bundle:
        attrs["bundleName"] = bundle
    if visible is False:
        attrs["visible"] = "false"
    elif visible is True:
        attrs["visible"] = "true"
    elif isinstance(visible, str):
        attrs["visible"] = visible
    if orig_bounds is not None:
        if isinstance(orig_bounds, tuple):
            attrs["origBounds"] = (
                f"[{orig_bounds[0]},{orig_bounds[1]}][{orig_bounds[2]},{orig_bounds[3]}]"
            )
        else:
            attrs["origBounds"] = orig_bounds
    if hint:
        attrs["hint"] = hint
    if clip is not None:
        attrs["clip"] = "true" if clip else "false"
    if extra:
        attrs.update({k: str(v) for k, v in extra.items()})
    return {"attributes": attrs, "children": list(children or [])}


def _build_hop_al00_raw_tree(
    *,
    scroll_scrollable: bool = False,
    scroll_orig_bounds: Optional[str | tuple[int, int, int, int]] = (0, 261, 1828, 2507),
    scroll_bounds: tuple[int, int, int, int] = (0, 642, 1828, 2507),
    common_bounds: tuple[int, int, int, int] = (44, 107, 1828, 261),
    common_visible: bool | str = True,
    extra_common_children: Optional[list] = None,
    extra_scroll_siblings: Optional[list] = None,
    extra_nav_later_siblings: Optional[list] = None,
    extra_root_later_siblings: Optional[list] = None,
    extra_scroll_children: Optional[list] = None,
    phone_text: str = "",
    pwd_text: str = "",
) -> dict:
    """Faithful synthetic reconstruction of HOP-AL00 `login-20261223-163103-f631`.

    Preserves exact indices (`1..9`, `18`, `87`, `91`, `92`, `93`, `101`, `102`, `105`, `111`),
    depths (`1..14`), window bounds (`[0,107][1509,2584]`), and non-intersection of `idx > 102`
    with `[392,580][1509,668]`.
    """
    win = (0, 107, 1509, 2584)
    full_orig = (0, 0, 1828, 2584)

    # Prior NavDestination: idx 8 (NavDestination), idx 9 (NavDestinationContent),
    # idx 10..17 fillers, idx 18 clickable Image covering the form area, idx 19..84 fillers.
    prior_children = [_raw_node("Column", (0, 107, 100, 200)) for _ in range(8)]  # idx 10..17
    prior_children.append(
        _raw_node(
            "Image",
            (0, 107, 1509, 2584),
            orig_bounds=full_orig,
            clickable=True,
        )
    )  # idx 18
    prior_children.extend(_raw_node("Column", (0, 107, 100, 200)) for _ in range(66))  # idx 19..84
    prior_nav_dest = _raw_node(
        "NavDestination",
        win,
        orig_bounds=full_orig,
        children=[_raw_node("NavDestinationContent", win, orig_bounds=full_orig, children=prior_children)],
    )

    # Active login NavDestination: idx 85 -> idx 86 (NavDestinationContent)
    #   -> idx 87 (__Common__, only default sibling of Scroll, with 3 children idx 88..90)
    #   -> idx 91 (Scroll) -> idx 92 (Column) -> idx 93 (Row) -> idx 94..100 + idx 101 (Column)
    #      -> idx 102 (TextInput phone, depth 14)
    #   -> idx 103..104 labels, idx 105 (TextInput pwd), idx 106..110 protocol/spacers, idx 111 (Button 登录)
    common_children = [
        _raw_node("Row", (44, 120, 400, 240)),  # idx 88
        _raw_node("Image", (44, 140, 120, 220), clickable=True),  # idx 89
        _raw_node("Text", (140, 140, 380, 220), text=""),  # idx 90
    ]
    if extra_common_children:
        common_children.extend(extra_common_children)
    common_node = _raw_node(
        "__Common__",
        common_bounds,
        orig_bounds=common_bounds,
        visible=common_visible,
        children=common_children,
    )

    row_children = [_raw_node("Text", (44, 580, 360, 690), text="+86" if i == 0 else "") for i in range(7)]  # idx 94..100
    row_children.append(
        _raw_node(
            "Column",
            (392, 580, 1509, 690),
            orig_bounds=(392, 580, 1784, 690),
            children=[
                _raw_node(
                    "TextInput",
                    (392, 580, 1509, 668),
                    orig_bounds=(392, 580, 1784, 668),
                    text=phone_text,
                    hint="请输入手机号",
                    clickable=True,
                    scrollable=True,
                ),  # idx 102, depth 14
            ],
        )
    )  # idx 101

    form_children = [
        _raw_node("Row", (44, 558, 1509, 712), orig_bounds=(44, 558, 1784, 712), children=row_children),  # idx 93
        _raw_node("Text", (44, 675, 360, 705), text="欢迎登录华为乾崑"),  # idx 103 (y1 > 668)
        _raw_node("Text", (44, 675, 360, 705), text="验证码登录"),  # idx 104 (y1 > 668)
        _raw_node(
            "TextInput",
            (44, 712, 1784, 822),
            orig_bounds=(44, 712, 1784, 822),
            text=pwd_text,
            hint="请输入密码",
            clickable=True,
            scrollable=True,
        ),  # idx 105
        _raw_node(
            "Row",
            (44, 840, 1509, 910),
            children=[
                _raw_node(
                    "Checkbox",
                    (44, 850, 100, 906),
                    text="userProtocol",
                    clickable=True,
                    extra={"checked": "true"},
                ),  # idx 107
                _raw_node("Text", (120, 850, 900, 906), text="我已阅读并同意用户协议"),  # idx 108
            ],
        ),  # idx 106
        _raw_node("Text", (44, 912, 100, 920), text=""),  # idx 109
        _raw_node("Text", (44, 922, 100, 930), text=""),  # idx 110
        _raw_node(
            "Button",
            (44, 932, 1784, 1053),
            orig_bounds=(44, 932, 1784, 1053),
            text="登录",
            clickable=True,
        ),  # idx 111
    ]
    if extra_scroll_children:
        form_children.extend(extra_scroll_children)

    scroll_node = _raw_node(
        "Scroll",
        scroll_bounds,
        orig_bounds=scroll_orig_bounds,
        scrollable=scroll_scrollable,
        clip=True,
        children=[
            _raw_node(
                "Column",
                scroll_bounds,
                orig_bounds=scroll_orig_bounds,
                scrollable=False,
                children=form_children,
            ),  # idx 92
        ],
    )

    page_children = [common_node, scroll_node]
    if extra_scroll_siblings:
        page_children.extend(extra_scroll_siblings)

    active_nav_dest = _raw_node(
        "NavDestination",
        win,
        orig_bounds=full_orig,
        children=[_raw_node("NavDestinationContent", win, orig_bounds=full_orig, children=page_children)],
    )

    nav_content_children = [prior_nav_dest, active_nav_dest]
    if extra_nav_later_siblings:
        nav_content_children.extend(extra_nav_later_siblings)

    app_root = _raw_node(
        "root",
        win,
        orig_bounds=full_orig,
        children=[
            _raw_node(
                "Navigation",
                win,
                orig_bounds=full_orig,
                children=[
                    _raw_node(
                        "NavigationContent",
                        win,
                        orig_bounds=full_orig,
                        children=[
                            _raw_node(
                                "NavDestination",
                                win,
                                orig_bounds=full_orig,
                                children=[
                                    _raw_node(
                                        "NavDestinationContent",
                                        win,
                                        orig_bounds=full_orig,
                                        children=[
                                            _raw_node(
                                                "Navigation",
                                                win,
                                                orig_bounds=full_orig,
                                                children=[
                                                    _raw_node(
                                                        "NavigationContent",
                                                        win,
                                                        orig_bounds=full_orig,
                                                        children=nav_content_children,
                                                    )
                                                ],
                                            )
                                        ],
                                    )
                                ],
                            )
                        ],
                    )
                ],
            )
        ],
    )

    root_children = [app_root]
    if extra_root_later_siblings:
        root_children.extend(extra_root_later_siblings)

    return _raw_node("orgRoot", (0, 0, 0, 0), bundle="", children=root_children)


def test_402_hop_al00_unfolded_login_resolves_phone_pwd_and_login_button(ws):
    app = ws.app("qiankun_hm")
    tree = UiTree(_build_hop_al00_raw_tree())

    # Sanity check faithful geometry, indices, and depths of the reconstructed tree.
    assert tree.window_rect() == (0, 107, 1509, 2584)
    assert tree.nodes[18].type == "Image" and tree.nodes[18].clickable is True
    assert tree.nodes[87].type == "__Common__"
    assert tree.nodes[91].type == "Scroll" and tree.nodes[91].scrollable is False
    assert tree.nodes[92].type == "Column"
    assert tree.nodes[93].type == "Row"
    assert tree.nodes[101].type == "Column"
    node_102 = tree.nodes[102]
    assert node_102.type == "TextInput" and node_102.depth == 14
    assert node_102.attrs.get("hint") == "请输入手机号" and node_102.scrollable is True
    assert tree.nodes[105].type == "TextInput" and tree.nodes[105].attrs.get("hint") == "请输入密码"
    assert tree.nodes[111].type == "Button" and tree.nodes[111].text == "登录"

    # Phone TextInput resolves cleanly at [950, 624] with visible_fraction == 1.0.
    phone_loc = resolve("qk_number_input", app.targets["qk_number_input"], tree, None, app.dir)
    assert phone_loc["status"] == "found", phone_loc
    assert phone_loc["visible_fraction"] == 1.0
    assert phone_loc["point"] == [950, 624]
    assert phone_loc["visible"] == [392, 580, 1509, 668]

    # Touch routing hits idx 102 (TextInput), NOT idx 18 (prior NavDestination Image).
    hit = tree.touch_target(950, 624)
    assert hit is not None and hit.idx == 102
    chk = tree.touch_check(950, 624, node_102)
    assert chk["allowed"] is True and chk["receiver"]["idx"] == 102

    # visibility_evidence reflects updated _visibility() while keeping window_rect conservative.
    ev = tree.visibility_evidence(node_102)
    assert ev["rect"] == (392, 580, 1509, 668)
    assert ev["fraction"] == 1.0
    assert ev["window_rect"] == (0, 107, 1509, 2584)

    # Password TextInput and login Button also resolve cleanly.
    pwd_loc = resolve("qk_pwd_input", app.targets["qk_pwd_input"], tree, None, app.dir)
    assert pwd_loc["status"] == "found", pwd_loc
    btn_loc = resolve("qk_login_btn", app.targets["qk_login_btn"], tree, None, app.dir)
    assert btn_loc["status"] == "found", btn_loc


def test_402_scrollable_scroll_recovers_only_when_unblocked_and_orig_larger(ws):
    app = ws.app("qiankun_hm")
    tree = UiTree(_build_hop_al00_raw_tree(scroll_scrollable=True))
    loc = resolve("qk_number_input", app.targets["qk_number_input"], tree, None, app.dir)
    assert loc["status"] == "found", loc
    assert tree.visibility(tree.nodes[102])["fraction"] == 1.0

    # Equal origBounds (normal scrolled container) stays strictly partially_visible.
    tree_eq = UiTree(
        _build_hop_al00_raw_tree(scroll_scrollable=True, scroll_orig_bounds=(0, 642, 1828, 2507))
    )
    loc_eq = resolve("qk_number_input", app.targets["qk_number_input"], tree_eq, None, app.dir)
    assert loc_eq["status"] == "partially_visible", loc_eq
    assert tree_eq.visible_rect(tree_eq.nodes[102]) == (392, 642, 1509, 668)
    assert tree_eq.visibility(tree_eq.nodes[102])["fraction"] < 0.5

    # Covering sibling on the expanded top strip also keeps scrollable Scroll partially_visible.
    tree_cov = UiTree(
        _build_hop_al00_raw_tree(scroll_scrollable=True, common_bounds=(0, 107, 1828, 642))
    )
    loc_cov = resolve("qk_number_input", app.targets["qk_number_input"], tree_cov, None, app.dir)
    assert loc_cov["status"] == "partially_visible", loc_cov
    assert tree_cov.visible_rect(tree_cov.nodes[102]) == (392, 642, 1509, 668)


@pytest.mark.parametrize("mode", ["preceding_header", "following_sibling"])
def test_402_covering_direct_sibling_in_expanded_strip_fails_closed(ws, mode):
    app = ws.app("qiankun_hm")
    if mode == "preceding_header":
        raw = _build_hop_al00_raw_tree(common_bounds=(0, 107, 1828, 642))
    else:
        raw = _build_hop_al00_raw_tree(
            extra_scroll_siblings=[_raw_node("Row", (0, 300, 1828, 500), clickable=False)]
        )
    tree = UiTree(raw)
    loc = resolve("qk_number_input", app.targets["qk_number_input"], tree, None, app.dir)
    assert loc["status"] == "partially_visible", (mode, loc)
    assert tree.visible_rect(tree.nodes[102]) == (392, 642, 1509, 668)


def test_402_covering_later_ancestor_sibling_fails_closed(ws):
    app = ws.app("qiankun_hm")
    # Later sibling of active NavDestination covering the expanded top strip.
    raw = _build_hop_al00_raw_tree(
        extra_nav_later_siblings=[_raw_node("Column", (0, 107, 1509, 642))]
    )
    tree = UiTree(raw)
    loc = resolve("qk_number_input", app.targets["qk_number_input"], tree, None, app.dir)
    assert loc["status"] == "partially_visible", loc

    # Non-IME system overlay window (sceneboard) covering the strip also fails closed.
    raw_sys = _build_hop_al00_raw_tree(
        extra_root_later_siblings=[
            _raw_node("root", (0, 107, 1828, 2584), bundle="com.ohos.sceneboard", clickable=True)
        ]
    )
    tree_sys = UiTree(raw_sys)
    loc_sys = resolve("qk_number_input", app.targets["qk_number_input"], tree_sys, None, app.dir)
    assert loc_sys["status"] == "partially_visible", loc_sys


def test_402_hidden_siblings_and_ime_window_do_not_falsely_block(ws):
    app = ws.app("qiankun_hm")
    # Hidden direct sibling and hidden later ancestor-sibling do not block.
    raw_hidden = _build_hop_al00_raw_tree(
        common_bounds=(0, 107, 1828, 642),
        common_visible=False,
        extra_nav_later_siblings=[_raw_node("Column", (0, 107, 1509, 642), visible=False)],
    )
    tree_hidden = UiTree(raw_hidden)
    assert resolve("qk_number_input", app.targets["qk_number_input"], tree_hidden, None, app.dir)["status"] == "found"

    # Cross-window IME with keys in the lower half does not falsely clip the upper form,
    # while #299 keyboard occlusion remains enforced on the lower area.
    ime_with_keys = _raw_node(
        "root",
        (0, 107, 1828, 2584),
        bundle="com.huawei.hmos.inputmethod",
        clickable=True,
        children=[
            _raw_node(
                "Column",
                (0, 107, 1828, 2584),
                bundle="com.huawei.hmos.inputmethod",
                children=[
                    _raw_node("Button", (80, 1760, 260, 1900), text="1", clickable=True, bundle="com.huawei.hmos.inputmethod"),
                    _raw_node("Button", (1560, 2400, 1760, 2560), text="完成", clickable=True, bundle="com.huawei.hmos.inputmethod"),
                ],
            )
        ],
    )
    tree_ime = UiTree(_build_hop_al00_raw_tree(extra_root_later_siblings=[ime_with_keys]))
    loc_ime = resolve("qk_number_input", app.targets["qk_number_input"], tree_ime, None, app.dir)
    assert loc_ime["status"] == "found" and loc_ime["point"] == [950, 624]
    assert tree_ime.touch_check(950, 624, tree_ime.nodes[102])["allowed"] is True
    assert tree_ime.touch_target(120, 1800).text == "1"

    # Opaque IME without keys on a non-resized app still fails touch_check (#299).
    opaque_ime = _raw_node(
        "root",
        (0, 107, 1828, 2584),
        bundle="com.huawei.hmos.inputmethod",
        clickable=True,
        children=[],
    )
    tree_opaque = UiTree(_build_hop_al00_raw_tree(extra_root_later_siblings=[opaque_ime]))
    assert tree_opaque.touch_check(950, 624, tree_opaque.nodes[102])["allowed"] is False


@pytest.mark.parametrize(
    "bad_orig",
    [
        None,
        "",
        (0, 642, 1828, 2507),  # equal to bounds
        "not-a-bounds-string",
        "[0,261][1828,2507]trailing",
        "[1828,2507][0,261]",  # inverted
        "[0,642][0,2507]",  # zero-width degenerate
        (100, 261, 1828, 2507),  # does not contain bounds.x1 == 0
        (0, 642, 2200, 2507),  # expands only beyond inherited.x2 == 1509 (orig_vis == vis_rect)
    ],
)
def test_402_missing_equal_smaller_or_malformed_origbounds_fails_closed(ws, bad_orig):
    app = ws.app("qiankun_hm")
    tree = UiTree(_build_hop_al00_raw_tree(scroll_orig_bounds=bad_orig))
    loc = resolve("qk_number_input", app.targets["qk_number_input"], tree, None, app.dir)
    assert loc["status"] == "partially_visible", (bad_orig, loc)
    assert tree.visible_rect(tree.nodes[102]) == (392, 642, 1509, 668)


def test_402_descendant_overflowing_origbounds_is_clipped_not_unclipped():
    # Case A: ONLY descendant in the expanded strip overflows above origBounds (y1=150 < 261).
    # Condition 4 fails closed -> clipped at Scroll.bounds.y1 == 642, never unclipped to 107.
    tree_only_overflow = UiTree(
        _raw_node(
            "root",
            (0, 107, 1509, 2584),
            children=[
                _raw_node(
                    "Scroll",
                    (0, 642, 1828, 2507),
                    orig_bounds=(0, 261, 1828, 2507),
                    scrollable=False,
                    clip=True,
                    children=[
                        _raw_node("TextInput", (392, 150, 1509, 668), hint="overflow", clickable=True, scrollable=True)
                    ],
                )
            ],
        )
    )
    overflow_only = tree_only_overflow.nodes[2]
    assert tree_only_overflow.visible_rect(overflow_only) == (392, 642, 1509, 668)

    # Case B: A consistent descendant activates origBounds (y1=261), while another descendant
    # overflows above origBounds (y1=150 < 261) -> clipped strictly at origBounds y1=261, NOT 107!
    tree_mixed = UiTree(
        _build_hop_al00_raw_tree(
            extra_scroll_children=[
                _raw_node("Text", (44, 150, 600, 500), text="overflow_banner")
            ]
        )
    )
    banner = next(n for n in tree_mixed.nodes if n.text == "overflow_banner")
    assert tree_mixed.visible_rect(banner) == (44, 261, 600, 500)


def test_402_direct_scrollable_textinput_proves_consistency_and_nested_clip_stops_descent():
    # Direct TextInput (scrollable=True) inside non-scrollable Scroll: evaluated BEFORE stopping descent.
    tree_direct = UiTree(
        _raw_node(
            "root",
            (0, 107, 1509, 2584),
            children=[
                _raw_node(
                    "Scroll",
                    (0, 642, 1828, 2507),
                    orig_bounds=(0, 261, 1828, 2507),
                    scrollable=False,
                    clip=True,
                    children=[
                        _raw_node(
                            "TextInput",
                            (392, 580, 1509, 668),
                            hint="请输入手机号",
                            clickable=True,
                            scrollable=True,
                        )
                    ],
                )
            ],
        )
    )
    ti = tree_direct.nodes[2]
    assert tree_direct.visible_rect(ti) == (392, 580, 1509, 668)
    assert tree_direct.visibility(ti)["fraction"] == 1.0

    # Nested scrollable List inside non-scrollable Scroll: Condition 4 MUST stop descent at List,
    # so an item scrolled out of List cannot unlock the outer Scroll and stays clipped to List.
    tree_nested = UiTree(
        _raw_node(
            "root",
            (0, 107, 1509, 2584),
            children=[
                _raw_node(
                    "Scroll",
                    (0, 642, 1828, 2507),
                    orig_bounds=(0, 261, 1828, 2507),
                    scrollable=False,
                    clip=True,
                    children=[
                        _raw_node(
                            "List",
                            (0, 642, 1828, 2507),
                            scrollable=True,
                            clip=True,
                            children=[
                                _raw_node("Text", (44, 580, 500, 668), text="scrolled_out_item")
                            ],
                        )
                    ],
                )
            ],
        )
    )
    item = next(n for n in tree_nested.nodes if n.text == "scrolled_out_item")
    assert tree_nested.visible_rect(item) == (44, 642, 500, 668)

    # Hidden intermediate Column inside Scroll prevents descendant consistency proof.
    tree_hidden_branch = UiTree(
        _raw_node(
            "root",
            (0, 107, 1509, 2584),
            children=[
                _raw_node(
                    "Scroll",
                    (0, 642, 1828, 2507),
                    orig_bounds=(0, 261, 1828, 2507),
                    scrollable=False,
                    clip=True,
                    children=[
                        _raw_node(
                            "Column",
                            (0, 261, 1509, 700),
                            visible=False,
                            children=[
                                _raw_node("TextInput", (392, 580, 1509, 668), clickable=True, scrollable=True)
                            ],
                        )
                    ],
                )
            ],
        )
    )
    hidden_ti = next(n for n in tree_hidden_branch.nodes if n.type == "TextInput")
    assert tree_hidden_branch.visible_rect(hidden_ti) == (392, 642, 1509, 668)

    # Offscreen non-scrollable Scroll (vis_rect is None due to outer scrollable List) never resurrects.
    tree_offscreen = UiTree(
        _raw_node(
            "root",
            (0, 0, 1509, 2584),
            children=[
                _raw_node(
                    "List",
                    (0, 0, 1509, 600),
                    scrollable=True,
                    children=[
                        _raw_node(
                            "Scroll",
                            (0, 642, 1509, 2507),
                            orig_bounds=(0, 261, 1509, 2507),
                            scrollable=False,
                            children=[
                                _raw_node("TextInput", (392, 500, 1509, 590), clickable=True, scrollable=True)
                            ],
                        )
                    ],
                )
            ],
        )
    )
    offscreen_ti = next(n for n in tree_offscreen.nodes if n.type == "TextInput")
    assert tree_offscreen.visible_rect(offscreen_ti) is None


def test_402_zero_and_small_bounds_non_clipping_wrappers_fail_closed_with_controls(ws):
    app = ws.app("qiankun_hm")

    # CE1: zero-bounds visible="true" later ancestor-sibling wrapper with visible covering child -> fails closed.
    zero_wrapper = _raw_node(
        "Column",
        (0, 0, 0, 0),
        visible=True,
        children=[_raw_node("Column", (0, 261, 1509, 642), clickable=False)],
    )
    tree_ce1 = UiTree(_build_hop_al00_raw_tree(extra_nav_later_siblings=[zero_wrapper]))
    loc_ce1 = resolve("qk_number_input", app.targets["qk_number_input"], tree_ce1, None, app.dir)
    assert loc_ce1["status"] == "partially_visible", loc_ce1
    assert tree_ce1.visible_rect(tree_ce1.nodes[102]) == (392, 642, 1509, 668)

    # CE2a: small-bounds non-clipping direct sibling (__Common__) whose visible child extends into strip -> fails closed.
    tree_ce2a = UiTree(
        _build_hop_al00_raw_tree(
            extra_common_children=[_raw_node("Row", (0, 261, 1509, 642), clickable=False)]
        )
    )
    loc_ce2a = resolve("qk_number_input", app.targets["qk_number_input"], tree_ce2a, None, app.dir)
    assert loc_ce2a["status"] == "partially_visible", loc_ce2a

    # CE2b: small-bounds later ancestor-sibling container whose visible child extends into strip -> fails closed.
    small_status_wrapper = _raw_node(
        "Column",
        (0, 0, 1828, 107),
        visible=True,
        children=[_raw_node("Row", (0, 261, 1509, 642), clickable=False)],
    )
    tree_ce2b = UiTree(_build_hop_al00_raw_tree(extra_nav_later_siblings=[small_status_wrapper]))
    loc_ce2b = resolve("qk_number_input", app.targets["qk_number_input"], tree_ce2b, None, app.dir)
    assert loc_ce2b["status"] == "partially_visible", loc_ce2b

    # Control 1: explicitly hidden (visible="false") wrapper containing a covering child does NOT block.
    hidden_wrapper = _raw_node(
        "Column",
        (0, 0, 0, 0),
        visible=False,
        children=[_raw_node("Column", (0, 261, 1509, 642), visible=True)],
    )
    tree_ctrl_hidden = UiTree(
        _build_hop_al00_raw_tree(
            extra_scroll_siblings=[copy.deepcopy(hidden_wrapper)],
            extra_nav_later_siblings=[copy.deepcopy(hidden_wrapper)],
        )
    )
    assert resolve("qk_number_input", app.targets["qk_number_input"], tree_ctrl_hidden, None, app.dir)["status"] == "found"

    # Control 2: sibling scrollable List whose own bounds are outside the strip, containing a clipped
    # offscreen child in the strip, does NOT falsely block.
    sibling_list = _raw_node(
        "List",
        (0, 642, 1828, 2507),
        scrollable=True,
        clip=True,
        children=[_raw_node("Row", (0, 300, 1509, 500), text="offscreen_sibling_item")],
    )
    tree_ctrl_list = UiTree(_build_hop_al00_raw_tree(extra_scroll_siblings=[sibling_list]))
    assert resolve("qk_number_input", app.targets["qk_number_input"], tree_ctrl_list, None, app.dir)["status"] == "found"


def test_402_ime_ancestor_lineage_does_not_skip_same_ime_covering_sibling():
    # CE3: Scroll sits inside an IME window whose root carries bundleName while inner Column/Scroll omit it.
    # A later sibling inside the same IME window covering the expanded strip MUST still fail closed.
    ime_bundle = "com.huawei.hmos.inputmethod"
    tree = UiTree(
        _raw_node(
            "root",
            (0, 107, 1509, 2584),
            bundle=ime_bundle,
            children=[
                _raw_node(
                    "Column",
                    (0, 107, 1509, 2584),
                    bundle="",
                    children=[
                        _raw_node(
                            "Scroll",
                            (0, 642, 1509, 2507),
                            orig_bounds=(0, 261, 1509, 2507),
                            scrollable=False,
                            clip=True,
                            bundle="",
                            children=[
                                _raw_node(
                                    "TextInput",
                                    (392, 580, 1509, 668),
                                    clickable=True,
                                    scrollable=True,
                                    bundle="",
                                )
                            ],
                        )
                    ],
                ),
                _raw_node("Column", (0, 261, 1509, 642), bundle=ime_bundle, clickable=False),
            ],
        )
    )
    ti = next(n for n in tree.nodes if n.type == "TextInput")
    assert tree.visible_rect(ti) == (392, 642, 1509, 668)


def test_402_hidden_ancestor_above_scroll_and_nested_non_scrollable_scroll_fail_closed():
    # Hidden non-clipping ancestor above Scroll -> visible_lineage(node) is False -> stays clipped.
    tree_hidden_anc = UiTree(
        _raw_node(
            "root",
            (0, 107, 1509, 2584),
            children=[
                _raw_node(
                    "Column",
                    (0, 107, 1509, 2584),
                    visible=False,
                    children=[
                        _raw_node(
                            "Scroll",
                            (0, 642, 1828, 2507),
                            orig_bounds=(0, 261, 1828, 2507),
                            scrollable=False,
                            clip=True,
                            children=[
                                _raw_node("TextInput", (392, 580, 1509, 668), clickable=True, scrollable=True)
                            ],
                        )
                    ],
                )
            ],
        )
    )
    ti_hidden_anc = next(n for n in tree_hidden_anc.nodes if n.type == "TextInput")
    assert tree_hidden_anc.visible_rect(ti_hidden_anc) == (392, 642, 1509, 668)

    # Nested non-scrollable Scroll inside non-scrollable Scroll: outer Scroll stops Condition 4
    # descent at inner CLIP_TYPES container, preventing cascade across nested CLIP_TYPES.
    tree_nested_scroll = UiTree(
        _raw_node(
            "root",
            (0, 107, 1509, 2584),
            children=[
                _raw_node(
                    "Scroll",
                    (0, 642, 1828, 2507),
                    orig_bounds=(0, 261, 1828, 2507),
                    scrollable=False,
                    clip=True,
                    children=[
                        _raw_node(
                            "Scroll",
                            (0, 642, 1828, 2507),
                            orig_bounds=(0, 261, 1828, 2507),
                            scrollable=False,
                            clip=True,
                            children=[
                                _raw_node("TextInput", (392, 580, 1509, 668), clickable=True, scrollable=True)
                            ],
                        )
                    ],
                )
            ],
        )
    )
    ti_nested = next(n for n in tree_nested_scroll.nodes if n.type == "TextInput")
    assert tree_nested_scroll.visible_rect(ti_nested) == (392, 642, 1509, 668)


@pytest.mark.parametrize(
    "dialog_node",
    [
        _raw_node("Dialog", (0, 107, 1509, 2584), clickable=True),
        _raw_node(
            "Dialog",
            (0, 107, 1509, 2584),
            clickable=True,
            children=[_raw_node("Column", (300, 500, 1500, 750))],
        ),
        _raw_node("Dialog", (300, 550, 1500, 700), clickable=True),
    ],
)
def test_402_modal_dialog_covering_textinput_still_hides_it(ws, dialog_node):
    app = ws.app("qiankun_hm")
    tree = UiTree(_build_hop_al00_raw_tree(extra_nav_later_siblings=[copy.deepcopy(dialog_node)]))
    assert tree.visible_rect(tree.nodes[102]) is None
    loc = resolve("qk_number_input", app.targets["qk_number_input"], tree, None, app.dir)
    assert loc["status"] != "found", loc


class _HopAl00LoginDevice(ReplayDevice):
    """ReplayDevice subclass serving the exact HOP-AL00 unfolded login tree for login_app tests."""

    def __init__(
        self,
        world_path,
        *,
        scroll_scrollable: bool = False,
        scroll_orig_bounds: Optional[tuple[int, int, int, int]] = (0, 261, 1828, 2507),
        common_bounds: tuple[int, int, int, int] = (44, 107, 1828, 261),
    ):
        super().__init__(world_path)
        self._scroll_scrollable = scroll_scrollable
        self._scroll_orig_bounds = scroll_orig_bounds
        self._common_bounds = common_bounds
        self._screen = "password"
        self.taps: list[tuple[int, int]] = []
        self.inputs: list[tuple[int, int, str]] = []
        self.phone_value = ""
        self.pwd_value = ""

    def _hop_tree(self) -> dict:
        if self._screen == "car":
            return _raw_node(
                "orgRoot",
                (0, 0, 0, 0),
                bundle="",
                children=[
                    _raw_node(
                        "root",
                        (0, 107, 1509, 2584),
                        orig_bounds=(0, 0, 1828, 2584),
                        children=[
                            _raw_node("Text", (44, 150, 300, 220), text="爱车", extra={"selected": "true"}),
                            _raw_node("Text", (320, 150, 520, 220), text="ADS"),
                            _raw_node("Text", (540, 150, 740, 220), text="我的"),
                            _raw_node("Text", (44, 260, 400, 330), text="我的车辆"),
                        ],
                    )
                ],
            )
        return _build_hop_al00_raw_tree(
            scroll_scrollable=self._scroll_scrollable,
            scroll_orig_bounds=self._scroll_orig_bounds,
            common_bounds=self._common_bounds,
            phone_text=self.phone_value,
            pwd_text=self.pwd_value,
        )

    def dump_tree(self, bundle: str, local_path) -> DeviceResult:
        tree = self._hop_tree() if (self._in_app() and bundle == self.bundle) else _raw_node("orgRoot", (0, 0, 0, 0), bundle="")
        write_json(local_path, tree)
        return self._res("dump_tree", raw="DumpLayout saved", data={"tree": tree})

    def tap(self, x: int, y: int) -> DeviceResult:
        self.taps.append((x, y))
        if self._screen == "password" and 44 <= x < 1784 and 932 <= y < 1053 and self.phone_value and self.pwd_value:
            self._screen = "car"
        return self._res("tap", raw=f"click {x} {y}")

    def input_text(self, x: int, y: int, text: str) -> DeviceResult:
        self.inputs.append((x, y, text))
        if 392 <= x < 1509 and 580 <= y < 668:
            self.phone_value = text
        elif 44 <= x < 1784 and 712 <= y < 822:
            self.pwd_value = text
        return self._res("input_text", raw=f"input {x} {y}")


def _write_minimal_hop_world(tmp_path):
    path = tmp_path / "hop_al00_world.json"
    write_json(
        path,
        {
            "bundle": BUNDLE,
            "app_version": "2.0.5.200",
            "screen": [1828, 2584],
            "display": {"density": 3.0, "device_form": "foldable", "fold_status": "expanded"},
            "initial": {"installed": True, "foreground": BUNDLE},
            "launch_screen": "password",
            "screens": {"password": {"root": {"t": "root", "b": [0, 107, 1509, 2584], "children": []}}},
        },
    )
    return path


def test_402_login_app_end_to_end_focuses_and_submits_on_hop_al00_tree(ws, tmp_path, monkeypatch):
    fake_phone = "13900004020"
    fake_pwd = "SyntheticPwd402"
    monkeypatch.setenv("VPD_SECRET_QIANKUN_PHONE", fake_phone)
    monkeypatch.setenv("VPD_SECRET_QIANKUN_PASSWORD", fake_pwd)

    world_path = _write_minimal_hop_world(tmp_path)
    app = ws.app("qiankun_hm")

    # Both non-scrollable and scrollable Scroll with unblocked larger origBounds log in cleanly.
    for scroll_scrollable in (False, True):
        dev = _HopAl00LoginDevice(world_path, scroll_scrollable=scroll_scrollable)
        dev.launch(app.bundle, app.ability)
        res = login_app(ws, app, dev, authorize=["account_state"], sleep=lambda _: None)
        assert res["status"] == "logged_in", (scroll_scrollable, res)
        assert res["method"] == "password"
        assert dev.phone_value == fake_phone
        assert dev.pwd_value == fake_pwd
        assert (950, 624) in dev.taps
        assert any(s.get("step") == "focus_phone" and s.get("status") == "ok" for s in res["steps"])
        # Strict secret hygiene.
        payload_str = json.dumps(res, ensure_ascii=False)
        events_str = (ws.runs_dir / res["run"] / "events.jsonl").read_text(encoding="utf-8")
        assert fake_phone not in payload_str and fake_pwd not in payload_str
        assert fake_phone not in events_str and fake_pwd not in events_str

    # Fail-closed controls: equal origBounds or covering sibling MUST still block at focus_phone.
    for kwargs in (
        {"scroll_scrollable": True, "scroll_orig_bounds": (0, 642, 1828, 2507)},
        {"scroll_scrollable": True, "common_bounds": (0, 107, 1828, 642)},
    ):
        dev_blocked = _HopAl00LoginDevice(world_path, **kwargs)
        dev_blocked.launch(app.bundle, app.ability)
        res_blocked = login_app(ws, app, dev_blocked, authorize=["account_state"], sleep=lambda _: None)
        assert res_blocked["status"] == "blocked", (kwargs, res_blocked)
        assert "partially_visible" in (res_blocked.get("reason") or "")
        assert res_blocked["actions"] == 0
        assert dev_blocked.taps == [] and dev_blocked.inputs == []
