"""#402: Generalized per-side fail-closed effective clip for scrollable List/CLIP_TYPES containers.

Reconstructs real-device HOP-AL00 (OpenHarmony 7.0.0.130, unfolded 1828x2584) trees from:
- `TC-QK-230-SPOT-NAME` (`run-20261224-094131-1abd`, `obs-0029`, `SearchPoiPage`)
- `TC-QK-245` (`run-20261224-093631-fbe2`, `obs-0026`, `CitySelectPage`)

Verifies per-side `origBounds` recovery unblocks both regressions cleanly while preserving all
fail-closed safety invariants (normal scrolled lists with `origBounds == bounds`, overflow above
`origBounds.y1`, nested clipping containers, key-less opaque IME, non-`CLIP_TYPES` scrollable nodes,
and single-side covering siblings).
"""
from __future__ import annotations

import copy
from typing import Optional

from vpdtest.knowledge import KnowledgeStore
from vpdtest.locate import resolve
from vpdtest.tree import UiTree
from vpdtest.verdict import evaluate_assertion

BUNDLE = "com.yinwang.qiankunapp.hm"
IME_BUNDLE = "com.huawei.hmos.inputmethod"


def _node(
    node_type: str,
    bounds: tuple[int, int, int, int],
    *,
    node_id: str = "",
    orig_bounds: Optional[tuple[int, int, int, int]] = None,
    text: str = "",
    clickable: bool = False,
    scrollable: bool = False,
    visible: bool = True,
    clip: Optional[bool] = None,
    bundle: str = BUNDLE,
    children: Optional[list] = None,
) -> dict:
    attrs = {
        "type": node_type,
        "id": node_id,
        "text": text,
        "description": "",
        "bounds": f"[{bounds[0]},{bounds[1]}][{bounds[2]},{bounds[3]}]",
        "clickable": "true" if clickable else "false",
        "enabled": "true",
        "selected": "false",
        "scrollable": "true" if scrollable else "false",
        "visible": "true" if visible else "false",
    }
    if bundle:
        attrs["bundleName"] = bundle
    if orig_bounds is not None:
        attrs["origBounds"] = (
            f"[{orig_bounds[0]},{orig_bounds[1]}][{orig_bounds[2]},{orig_bounds[3]}]"
        )
    if clip is not None:
        attrs["clip"] = "true" if clip else "false"
    return {"attributes": attrs, "children": list(children or [])}


def _build_search_poi_obs0029_tree(
    *,
    include_ime: bool,
    ime_keys: bool = True,
    list_orig_bounds: Optional[tuple[int, int, int, int]] = (0, 415, 1828, 2357),
    extra_overflow_only: bool = False,
    nested_list_child: bool = False,
    top_blocking_sibling: Optional[tuple[int, int, int, int]] = None,
    root_bounds: tuple[int, int, int, int] = (0, 0, 1828, 2584),
    app_page_height: int = 1745,
) -> dict:
    """Reconstruct `obs-0029` (`SearchPoiPage`) geometry on HOP-AL00."""
    park_group_header = _node(
        "Column",
        (135, 415, 1509, 610),
        orig_bounds=(135, 415, 1784, 610),
        children=[
            _node(
                "Row",
                (135, 448, 1509, 610),
                orig_bounds=(135, 448, 1784, 610),
                clickable=True,
                children=[
                    _node(
                        "Column",
                        (135, 448, 1509, 610),
                        orig_bounds=(135, 448, 1691, 610),
                        children=[
                            _node(
                                "__Common__",
                                (135, 448, 1691, 500),
                                children=[
                                    _node("Text", (135, 448, 443, 500), text="金桥出口加工区"),
                                ],
                            ),
                            _node(
                                "Row",
                                (135, 511, 1691, 550),
                                children=[_node("Text", (135, 511, 225, 550), text="145米")],
                            ),
                            _node(
                                "Row",
                                (135, 561, 277, 610),
                                children=[_node("Text", (135, 561, 277, 610), text="当前园区")],
                            ),
                        ],
                    ),
                ],
            )
        ],
    )

    spot_row = _node(
        "__Common__",
        (135, 610, 1509, 796),
        node_id="searchPoiSpot_748150354",
        orig_bounds=(135, 610, 1784, 796),
        clickable=True,
        children=[
            _node(
                "Row",
                (135, 610, 1509, 796),
                orig_bounds=(135, 610, 1784, 796),
                children=[
                    _node("Image", (135, 680, 179, 724)),
                    _node(
                        "Column",
                        (218, 610, 1509, 795),
                        orig_bounds=(218, 610, 1680, 795),
                        children=[
                            _node(
                                "__Common__",
                                (218, 654, 1680, 699),
                                children=[_node("Text", (218, 654, 356, 699), text="4号车位")],
                            ),
                            _node(
                                "Row",
                                (218, 705, 398, 751),
                                children=[
                                    _node("Text", (218, 706, 294, 750), text="默认"),
                                    _node(
                                        "Row",
                                        (305, 705, 398, 751),
                                        children=[_node("Text", (316, 710, 387, 749), text="L1层")],
                                    ),
                                ],
                            ),
                        ],
                    ),
                    _node(
                        "Column",
                        (1718, 642, 1784, 794),
                        orig_bounds=(1718, 612, 1784, 794),
                        clickable=True,
                        children=[
                            _node("Stack", (1718, 645, 1784, 711)),
                            _node("Text", (1718, 717, 1784, 761), text="路线"),
                        ],
                    ),
                ],
            )
        ],
    )

    hidden_behind_ime = _node(
        "__Common__",
        (135, 1800, 1509, 1980),
        clickable=True,
        children=[_node("Text", (218, 1840, 600, 1890), text="键盘遮挡隐藏项")],
    )

    if extra_overflow_only:
        list_children = [
            _node("Text", (135, 250, 443, 450), text="越界项"),
            _node("Text", (135, 700, 443, 760), text="可视项"),
        ]
    elif nested_list_child:
        list_children = [
            _node(
                "List",
                (0, 642, 1509, 1200),
                orig_bounds=(0, 415, 1509, 1200),
                scrollable=True,
                clip=True,
                children=[
                    _node("Text", (135, 448, 443, 500), text="嵌套列表顶项"),
                ],
            )
        ]
    else:
        list_children = [
            _node(
                "__Common__",
                (0, 415, 1509, 831),
                orig_bounds=(0, 415, 1828, 831),
                children=[
                    _node(
                        "Row",
                        (44, 415, 1509, 831),
                        orig_bounds=(44, 415, 1784, 831),
                        children=[
                            _node("Image", (44, 472, 110, 538)),
                            _node(
                                "Column",
                                (124, 415, 1509, 831),
                                orig_bounds=(124, 415, 1784, 831),
                                children=[
                                    _node(
                                        "Stack",
                                        (124, 415, 1509, 796),
                                        orig_bounds=(124, 415, 1784, 796),
                                        children=[
                                            _node(
                                                "Column",
                                                (135, 415, 1509, 796),
                                                orig_bounds=(135, 415, 1784, 796),
                                                children=[park_group_header, spot_row],
                                            )
                                        ],
                                    )
                                ],
                            ),
                        ],
                    )
                ],
            ),
            hidden_behind_ime,
        ]

    search_list_children = []
    if top_blocking_sibling is not None:
        search_list_children.append(_node("Row", top_blocking_sibling, text="遮挡条"))
    search_list_children.append(
        _node(
            "List",
            (0, 642, 1828, 1745),
            orig_bounds=list_orig_bounds,
            scrollable=True,
            clip=True,
            children=list_children,
        )
    )

    app_page = _node(
        "RelativeContainer",
        (0, 107, 1509, app_page_height),
        node_id="SearchPoiPage",
        orig_bounds=(0, 0, 1828, 2357),
        children=[
            _node(
                "Search",
                (44, 150, 1509, 260),
                node_id="search_input",
                children=[
                    _node(
                        "SearchField",
                        (44, 150, 1509, 260),
                        node_id="__SearchField__search_input",
                        text="4号车位",
                        clickable=True,
                    )
                ],
            ),
            _node(
                "Column",
                (0, 642, 1828, 1745),
                node_id="search_list",
                orig_bounds=(0, 415, 1828, 2357),
                children=search_list_children,
            ),
        ],
    )

    root_children = [app_page]
    if include_ime:
        ime_children = (
            [
                _node(
                    "Column",
                    (0, 1745, 1828, 2584),
                    bundle=IME_BUNDLE,
                    children=[
                        _node("Button", (80, 1820, 260, 1960), text="q", clickable=True, bundle=IME_BUNDLE),
                        _node("Button", (1560, 2400, 1760, 2560), text="完成", clickable=True, bundle=IME_BUNDLE),
                    ],
                )
            ]
            if ime_keys
            else []
        )
        root_children.append(
            _node(
                "root",
                (0, 107, 1828, 2584),
                bundle=IME_BUNDLE,
                clickable=True,
                children=ime_children,
            )
        )

    return _node("root", root_bounds, children=root_children)


def _build_city_select_obs0026_tree(
    *,
    list_orig_bounds: Optional[tuple[int, int, int, int]] = (44, 250, 1828, 2496),
) -> dict:
    """Reconstruct `obs-0026` (`CitySelectPage`) geometry on HOP-AL00."""
    return _node(
        "root",
        (0, 0, 1828, 2584),
        children=[
            _node(
                "RelativeContainer",
                (0, 107, 1828, 2584),
                node_id="CitySelectPage",
                children=[
                    _node(
                        "Stack",
                        (0, 250, 1509, 2496),
                        node_id="city_index",
                        children=[
                            _node(
                                "List",
                                (44, 642, 1828, 2496),
                                orig_bounds=list_orig_bounds,
                                scrollable=True,
                                clip=True,
                                children=[
                                    _node(
                                        "ListItemGroup",
                                        (44, 250, 1828, 494),
                                        children=[
                                            _node(
                                                "Text",
                                                (44, 310, 220, 362),
                                                node_id="current_city",
                                                text="当前城市",
                                            ),
                                            _node(
                                                "ListItem",
                                                (44, 362, 1828, 494),
                                                clickable=True,
                                                children=[
                                                    _node(
                                                        "Button",
                                                        (44, 392, 264, 491),
                                                        clickable=True,
                                                        children=[
                                                            _node(
                                                                "Row",
                                                                (44, 414, 264, 469),
                                                                children=[
                                                                    _node(
                                                                        "Text",
                                                                        (148, 419, 226, 464),
                                                                        text="上海",
                                                                    )
                                                                ],
                                                            )
                                                        ],
                                                    )
                                                ],
                                            ),
                                        ],
                                    ),
                                    _node("Text", (44, 700, 320, 760), text="阿坝藏族羌族自治州"),
                                ],
                            ),
                            _node(
                                "Column",
                                (1751, 642, 1828, 1778),
                                orig_bounds=(1751, 514, 1828, 1778),
                                children=[
                                    _node("Text", (1762, 514, 1817, 546), text="顶部"),
                                    _node("AlphabetIndexer", (1751, 642, 1828, 1778), text="A"),
                                    _node("Text", (1762, 642, 1817, 667), text="B"),
                                ],
                            ),
                        ],
                    )
                ],
            )
        ],
    )


def test_obs0029_search_poi_list_recovers_top_and_keeps_bottom_capped(ws):
    app = ws.app("qiankun_hm")
    for include_ime in (True, False):
        tree = UiTree(_build_search_poi_obs0029_tree(include_ime=include_ime))

        header = resolve(
            "qk_search_same_park_result_header",
            app.targets["qk_search_same_park_result_header"],
            tree,
            None,
            app.dir,
            layout={"pane_count": 1},
        )
        assert header["status"] == "found", (include_ime, header)
        assert header["visible_fraction"] == 1.0, (include_ime, header)
        assert header["bounds"] == [135, 448, 443, 500], header

        row = resolve(
            "qk_search_name_result_row",
            app.targets["qk_search_name_result_row"],
            tree,
            None,
            app.dir,
            layout={"pane_count": 1},
        )
        assert row["status"] == "found", (include_ime, row)
        assert row["visible_fraction"] == 1.0, (include_ime, row)

        hidden_nodes = [n for n in tree.nodes if n.text == "键盘遮挡隐藏项"]
        assert len(hidden_nodes) == 1
        assert tree.visible_rect(hidden_nodes[0]) is None
        assert "键盘遮挡隐藏项" not in tree.visible_texts()


def test_obs0026_city_select_list_exposes_current_city_and_shanghai(ws):
    tree = UiTree(_build_city_select_obs0026_tree())
    texts = tree.visible_texts()
    assert "当前城市" in texts, texts
    assert "上海" in texts, texts
    city_hdr = [n for n in tree.nodes if n.text == "当前城市"][0]
    city_val = [n for n in tree.nodes if n.text == "上海"][0]
    assert tree.visibility(city_hdr)["fraction"] == 1.0
    assert tree.visibility(city_val)["fraction"] == 1.0

    # Normal scrolled List (origBounds == bounds) stays strictly clipped.
    clipped_tree = UiTree(_build_city_select_obs0026_tree(list_orig_bounds=(44, 642, 1828, 2496)))
    assert "当前城市" not in clipped_tree.visible_texts()
    assert "上海" not in clipped_tree.visible_texts()


def test_scrollable_list_fail_closed_controls(ws):
    app = ws.app("qiankun_hm")

    # 1. Normal scrolled List (origBounds == bounds) keeps off-viewport items clipped.
    normal_tree = UiTree(_build_search_poi_obs0029_tree(include_ime=False, list_orig_bounds=(0, 642, 1828, 1745)))
    park_text = [n for n in normal_tree.nodes if n.text == "金桥出口加工区"][0]
    assert normal_tree.visible_rect(park_text) is None
    assert normal_tree.visibility([n for n in normal_tree.nodes if n.id == "searchPoiSpot_748150354"][0])["fraction"] < 1.0

    # 2. Only descendant in expanded top strip overflows above origBounds.y1 -> stays clipped at 642.
    overflow_tree = UiTree(_build_search_poi_obs0029_tree(include_ime=False, extra_overflow_only=True))
    overflow_node = [n for n in overflow_tree.nodes if n.text == "越界项"][0]
    assert overflow_tree.visible_rect(overflow_node) is None

    # 3. Nested List inside outer List never escapes outer clip or proves outer consistency.
    nested_tree = UiTree(_build_search_poi_obs0029_tree(include_ime=False, nested_list_child=True))
    nested_item = [n for n in nested_tree.nodes if n.text == "嵌套列表顶项"][0]
    assert nested_tree.visible_rect(nested_item) is None

    # 4. Opaque key-less full-screen IME over a non-resized app window blocks all expanded strips.
    opaque_ime_tree = UiTree(
        _build_search_poi_obs0029_tree(
            include_ime=True,
            ime_keys=False,
            root_bounds=(0, 107, 1509, 2584),
            app_page_height=2584,
        )
    )
    row = resolve(
        "qk_search_name_result_row",
        app.targets["qk_search_name_result_row"],
        opaque_ime_tree,
        None,
        app.dir,
        layout={"pane_count": 1},
    )
    assert row["status"] == "partially_visible", row

    # 5. Non-CLIP_TYPES scrollable TextInput never expands its own clip.
    ti_tree = UiTree(
        _node(
            "root",
            (0, 0, 1000, 2000),
            children=[
                _node(
                    "TextInput",
                    (100, 500, 900, 700),
                    orig_bounds=(100, 200, 900, 700),
                    scrollable=True,
                    children=[_node("Text", (150, 300, 400, 380), text="越界文本")],
                )
            ],
        )
    )
    ti_child = [n for n in ti_tree.nodes if n.text == "越界文本"][0]
    assert ti_tree.visible_rect(ti_child) is None


def test_per_side_sibling_blocks_only_blocked_side():
    # Top strip blocked by sibling; left strip unblocked with consistent descendant -> recovers left ONLY.
    tree = UiTree(
        _node(
            "root",
            (0, 0, 1000, 1000),
            children=[
                _node(
                    "Column",
                    (0, 0, 1000, 1000),
                    children=[
                        _node("Row", (0, 100, 1000, 300), text="顶部遮挡栏"),
                        _node(
                            "List",
                            (200, 300, 900, 800),
                            orig_bounds=(50, 100, 900, 800),
                            scrollable=True,
                            clip=True,
                            children=[
                                _node("Text", (300, 150, 500, 220), text="顶边被挡项"),
                                _node("Text", (80, 400, 250, 460), text="左边未挡项"),
                            ],
                        ),
                    ],
                )
            ],
        )
    )
    list_node = [n for n in tree.nodes if n.type == "List"][0]
    top_item = [n for n in tree.nodes if n.text == "顶边被挡项"][0]
    left_item = [n for n in tree.nodes if n.text == "左边未挡项"][0]
    assert tree.visible_rect(list_node) == (200, 300, 900, 800)
    assert tree.visible_rect(top_item) is None
    assert tree.visible_rect(left_item) == (80, 400, 250, 460)


def test_stack_side_overlay_fail_closed_controls():
    def _wrap(parent_type: str, children: list) -> UiTree:
        return UiTree(
            _node(
                "root",
                (0, 0, 1828, 2584),
                children=[_node(parent_type, (0, 250, 1828, 2496), children=children)],
            )
        )

    def _base_list(descendants: Optional[list] = None) -> dict:
        kids = descendants if descendants is not None else [
            _node("Text", (44, 310, 220, 362), text="当前城市"),
            _node("Text", (44, 700, 320, 760), text="阿坝"),
        ]
        return _node(
            "List",
            (44, 642, 1828, 2496),
            orig_bounds=(44, 250, 1828, 2496),
            scrollable=True,
            clip=True,
            children=kids,
        )

    narrow_col = _node(
        "Column",
        (1751, 642, 1828, 1778),
        children=[_node("Text", (1762, 514, 1817, 546), text="顶部")],
    )

    # 1. Preceding narrow sibling in Stack (sib_idx < node.idx).
    t1 = _wrap("Stack", [narrow_col, _base_list()])
    assert "当前城市" not in t1.visible_texts()

    # 2. Narrow later sibling under non-Stack parent (Column).
    t2 = _wrap("Column", [_base_list(), narrow_col])
    assert "当前城市" not in t2.visible_texts()

    # 3. Narrow later sibling in Stack floating purely in the top strip (does not overlap vis_rect).
    floating_col = _node(
        "Column",
        (1762, 514, 1817, 546),
        children=[_node("Text", (1762, 514, 1817, 546), text="顶部")],
    )
    t3 = _wrap("Stack", [_base_list(), floating_col])
    assert "当前城市" not in t3.visible_texts()

    # 4. Wide later sibling in Stack (>15% width).
    wide_col = _node(
        "Column",
        (1200, 642, 1828, 1778),
        children=[_node("Text", (1200, 514, 1817, 546), text="宽浮层")],
    )
    t4 = _wrap("Stack", [_base_list(), wide_col])
    assert "当前城市" not in t4.visible_texts()

    # 5. Narrow later sibling in Stack containing a wide child extending across strip.
    wide_child_col = _node(
        "Column",
        (1751, 642, 1828, 1778),
        children=[_node("Text", (44, 514, 1817, 546), text="宽子项")],
    )
    t5 = _wrap("Stack", [_base_list(), wide_child_col])
    assert "当前城市" not in t5.visible_texts()

    # 6. Only descendant in strip sits directly behind the side overlay.
    only_behind = _base_list(
        descendants=[
            _node("Text", (1762, 514, 1817, 546), text="被盖项"),
            _node("Text", (44, 700, 320, 760), text="正文"),
        ]
    )
    t6 = _wrap("Stack", [only_behind, narrow_col])
    behind_node = [n for n in t6.nodes if n.text == "被盖项"][0]
    assert t6.visible_rect(behind_node) is None

    # 7. Horizontal (right) expansion blocked by a right-margin Stack sibling.
    t7 = UiTree(
        _node(
            "root",
            (0, 0, 1000, 1000),
            children=[
                _node(
                    "Stack",
                    (0, 0, 1000, 1000),
                    children=[
                        _node(
                            "List",
                            (100, 200, 700, 800),
                            orig_bounds=(100, 200, 950, 800),
                            scrollable=True,
                            clip=True,
                            children=[_node("Text", (750, 300, 850, 350), text="右展开项")],
                        ),
                        _node(
                            "Column",
                            (900, 200, 980, 800),
                            children=[_node("Text", (910, 300, 960, 350), text="右")],
                        ),
                    ],
                )
            ],
        )
    )
    right_item = [n for n in t7.nodes if n.text == "右展开项"][0]
    assert t7.visible_rect(right_item) is None


def _eval_row_text(ws, tree: UiTree, text: str) -> dict:
    app = ws.app("qiankun_hm")
    oracle = KnowledgeStore(ws.root).snapshot()
    oracle.bind({"app": "qiankun_hm"})
    obs = {
        "obs_id": "obs-0029",
        "fresh": True,
        "tree": {"status": "ok"},
        "layout": {"pane_count": 1},
        "page": {"state": "qk_spot_search"},
    }
    steps = {"S4": {"outcome": "passed", "final_obs": "obs-0029"}}
    assertion = {
        "id": f"row-{text}",
        "type": "text_present",
        "within": "qk_search_name_result_row",
        "text": text,
        "exact": True,
        "at": "S4",
        "advisory": False,
        "oracle_refs": ["K-QK-TC-059"],
        "strict_visible_text": True,
    }
    return evaluate_assertion(assertion, steps, lambda _: (obs, tree), oracle, app)


def test_obs0029_strict_visible_text_scope_bounds_passes_name_floor_route(ws):
    for include_ime in (True, False):
        tree = UiTree(_build_search_poi_obs0029_tree(include_ime=include_ime))
        spot_node = [n for n in tree.nodes if n.id == "searchPoiSpot_748150354"][0]
        row_node = tree.nodes[spot_node.children[0]]
        assert row_node.type == "Row" and row_node.bounds == (135, 610, 1509, 796)
        assert tree.scope_bounds(row_node) == (135, 610, 1784, 796), include_ime
        for text in ("4号车位", "L1层", "路线"):
            res = _eval_row_text(ws, tree, text)
            assert res["result"] == "pass", (include_ime, text, res)
            assert res["verified"] is True, (include_ime, text, res)


def test_scope_bounds_fail_closed_controls(ws):
    def _find(raw: dict, predicate):
        for n in [raw, *raw.get("children", [])]:
            if predicate(n):
                return n
        for child in raw.get("children", []):
            hit = _find(child, predicate)
            if hit is not None:
                return hit
        return None

    # 1. Text node outside BOTH bounds AND origBounds -> STILL undeterminable (inside_scope=False).
    raw_out = _build_search_poi_obs0029_tree(include_ime=False)
    row_raw = _find(raw_out, lambda n: n["attributes"].get("id") == "searchPoiSpot_748150354")["children"][0]
    row_raw["children"].append(_node("Text", (1790, 717, 1820, 761), text="彻底越界"))
    res_out = _eval_row_text(ws, UiTree(raw_out), "路线")
    assert res_out["result"] == "undeterminable" and not res_out["verified"], res_out
    assert any(not x["inside_scope"] for x in res_out["evidence"]["strict_visible_text"]["invalid"])

    # 2. Container origBounds extends past parent List clip (1900 > 1828) -> falls back to bounds.
    raw_spill = _build_search_poi_obs0029_tree(include_ime=False)
    row_spill = _find(raw_spill, lambda n: n["attributes"].get("id") == "searchPoiSpot_748150354")["children"][0]
    row_spill["attributes"]["origBounds"] = "[135,610][1900,796]"
    tree_spill = UiTree(raw_spill)
    spot_spill = [n for n in tree_spill.nodes if n.id == "searchPoiSpot_748150354"][0]
    node_spill = tree_spill.nodes[spot_spill.children[0]]
    assert tree_spill.scope_bounds(node_spill) == node_spill.bounds
    assert _eval_row_text(ws, tree_spill, "路线")["result"] == "undeterminable"

    # 3. Covering later sibling overlapping extended right strip (1509..1784) -> falls back to bounds.
    raw_cov = _build_search_poi_obs0029_tree(include_ime=False)
    raw_cov["children"].append(_node("Column", (1550, 610, 1800, 796), text="遮挡"))
    tree_cov = UiTree(raw_cov)
    spot_cov = [n for n in tree_cov.nodes if n.id == "searchPoiSpot_748150354"][0]
    node_cov = tree_cov.nodes[spot_cov.children[0]]
    assert tree_cov.scope_bounds(node_cov) == node_cov.bounds
    assert _eval_row_text(ws, tree_cov, "路线")["result"] == "undeterminable"

    # 4. Hidden text node inside origBounds -> STILL undeterminable.
    raw_hid = _build_search_poi_obs0029_tree(include_ime=False)
    row_hid = _find(raw_hid, lambda n: n["attributes"].get("id") == "searchPoiSpot_748150354")["children"][0]
    row_hid["children"].append(_node("Text", (1718, 650, 1780, 690), text="隐藏项", visible=False))
    assert _eval_row_text(ws, UiTree(raw_hid), "路线")["result"] == "undeterminable"

    # 5. CLIP_TYPES (List) and scrollable=True containers ALWAYS return node.bounds.
    tree_clip = UiTree(_build_search_poi_obs0029_tree(include_ime=False))
    list_node = [n for n in tree_clip.nodes if n.type == "List"][0]
    assert tree_clip.scope_bounds(list_node) == list_node.bounds

    raw_scroll = copy.deepcopy(_build_search_poi_obs0029_tree(include_ime=False))
    row_scroll = _find(raw_scroll, lambda n: n["attributes"].get("id") == "searchPoiSpot_748150354")["children"][0]
    row_scroll["attributes"]["scrollable"] = "true"
    tree_scroll = UiTree(raw_scroll)
    spot_scroll = [n for n in tree_scroll.nodes if n.id == "searchPoiSpot_748150354"][0]
    node_scroll = tree_scroll.nodes[spot_scroll.children[0]]
    assert tree_scroll.scope_bounds(node_scroll) == node_scroll.bounds


