"""Harmony `uitest dumpLayout` JSON 的归一化与查询。

XPath 语义与 hmdriver2 `_XPath._json2xml` 一致（type 作标签、attributes 作属性），
因此仓库 app/config/*.py 里的 xpath 可以原样复用。与原实现不同：空树、解析失败
会显式报告状态，不再返回 {} 让上层误以为"元素不存在"。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
_ATTR_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
# 这些容器会裁剪子节点：滚出列表边界的条目在树里仍有 bounds，但实际不可见，也点不到
CLIP_TYPES = {"List", "Scroll", "Grid", "WaterFlow", "Swiper", "Refresh"}
# 横向翻页容器不作为"上下滑动查找"的滚动容器
HORIZONTAL_SCROLL_TYPES = {"Swiper", "Tabs", "TabBar"}
# 模态层：ArkUI 的 Dialog 节点带全窗口蒙层，先序在它之前、被它盖住的页面节点用户看得到轮廓，但点击会被蒙层吞掉
MODAL_TYPES = {"Dialog"}
# 系统输入法窗口常将 root bounds 上报为整屏（含上方 APP 可见区），需裁剪到真实键盘区域
_KNOWN_IME_BUNDLES = frozenset({
    "com.huawei.hmos.inputmethod",
    "com.ohos.inputmethod",
    "com.baidu.input_huawei",
})
_SYSTEM_CHROME_BUNDLES = frozenset({
    "com.ohos.sceneboard",
    "com.huawei.hmos.sceneboard",
})


def _is_ime_bundle(bundle: str) -> bool:
    b = (bundle or "").strip().lower()
    return bool(b) and (".inputmethod" in b or b in _KNOWN_IME_BUNDLES)


def intersect(a: Optional[tuple], b: Optional[tuple]) -> Optional[tuple]:
    if a is None or b is None:
        return None
    r = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return r if r[2] > r[0] and r[3] > r[1] else None


def parse_bounds(raw: str) -> Optional[tuple]:
    m = _BOUNDS_RE.match(raw or "")
    return tuple(int(g) for g in m.groups()) if m else None


@dataclass
class Node:
    idx: int
    parent: Optional[int]
    depth: int
    type: str
    text: str
    id: str
    description: str
    bounds: Optional[tuple]
    clickable: bool
    enabled: bool
    selected: bool
    visible: bool
    scrollable: bool = False
    attrs: dict = field(repr=False, default_factory=dict)
    children: list = field(default_factory=list)

    @property
    def center(self) -> Optional[tuple]:
        if not self.bounds:
            return None
        x1, y1, x2, y2 = self.bounds
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def area(self) -> int:
        if not self.bounds:
            return 0
        x1, y1, x2, y2 = self.bounds
        return max(0, x2 - x1) * max(0, y2 - y1)

    def brief(self) -> dict:
        return {"idx": self.idx, "type": self.type, "text": self.text, "id": self.id,
                "bounds": list(self.bounds) if self.bounds else None,
                "clickable": self.clickable, "selected": self.selected}


def _flag(attrs: dict, key: str, default: bool) -> bool:
    v = str(attrs.get(key, "")).strip().lower()
    if v in ("true", "1"):
        return True
    if v in ("false", "0"):
        return False
    return default


class UiTree:
    def __init__(self, raw: Optional[dict]):
        self.raw = raw or {}
        self.nodes: list = []
        self._xml = None
        self._vis = None
        self._flatten(self.raw, None, 0)

    def _flatten(self, raw: dict, parent: Optional[int], depth: int) -> None:
        attrs = raw.get("attributes", {}) or {}
        b = parse_bounds(str(attrs.get("bounds", "")))
        node = Node(
            idx=len(self.nodes), parent=parent, depth=depth,
            type=str(attrs.get("type", "")), text=str(attrs.get("text", "")),
            id=str(attrs.get("id", "")), description=str(attrs.get("description", "")),
            bounds=b, clickable=_flag(attrs, "clickable", False), enabled=_flag(attrs, "enabled", True),
            selected=_flag(attrs, "selected", False),
            visible=_flag(attrs, "visible", True) and b is not None and (b[2] - b[0]) > 0 and (b[3] - b[1]) > 0,
            scrollable=_flag(attrs, "scrollable", False), attrs=attrs)
        self.nodes.append(node)
        if parent is not None:
            self.nodes[parent].children.append(node.idx)
        for child in raw.get("children", []) or []:
            self._flatten(child, node.idx, depth + 1)

    # ---- 状态 ----
    @property
    def status(self) -> str:
        """ok：有可用内容；empty：调用成功但只有占位根节点（例如目标窗口不在前台）。"""
        meaningful = [n for n in self.nodes[1:] if n.visible]
        return "ok" if meaningful else "empty"

    def shown(self, n: "Node") -> bool:
        """用户实际看得到：visible 且可见矩形非空（被列表/滚动容器裁到可视区外的条目不算）。"""
        return n.visible and self._visibility()[n.idx] is not None

    def visible_lineage(self, node: Node) -> bool:
        """显式隐藏的非裁剪祖先也不能为子树提供可见证据；不改变 shown 的既有几何语义。"""
        return all(str(n.attrs.get("visible", "")).strip().lower() not in ("false", "0")
                   for n in [node, *self.ancestors(node)])

    def visible_texts(self) -> list:
        seen, out = set(), []
        for n in self.nodes:
            for t in (n.text, n.description):
                t = t.strip()
                if t and self.shown(n) and t not in seen:
                    seen.add(t)
                    out.append(t)
        return out

    def screen_size(self) -> Optional[tuple]:
        best = max((n for n in self.nodes if n.bounds), key=lambda n: n.area, default=None)
        if not best or best.area == 0:
            return None
        return best.bounds[2], best.bounds[3]

    # ---- 查询 ----
    def find_text(self, text: str, exact: bool = True, include_clipped: bool = False) -> list:
        """include_clipped=True 时也返回被列表裁到可视区外的节点（定位用它判断"滑动后可能出现"）；
        断言与状态识别用默认值，只认用户看得到的节点。"""
        ok = (lambda n: n.visible) if include_clipped else self.shown
        return [n for n in self.nodes if ok(n) and
                ((n.text == text or n.description == text) if exact else (text in n.text or text in n.description))]

    def find_id(self, value: str, include_clipped: bool = False) -> list:
        ok = (lambda n: n.visible) if include_clipped else self.shown
        return [n for n in self.nodes if ok(n) and value in (n.id, n.attrs.get("key", ""))]

    def xpath(self, expr: str) -> list:
        """返回匹配节点；表达式错误会抛出 lxml 异常，由调用方记录为 error 而不是"未找到"。"""
        root = self._xml_root()
        result = root.xpath(expr)
        out = []
        for el in result if isinstance(result, list) else []:
            if hasattr(el, "get") and el.get("_vpd_idx") is not None:
                out.append(self.nodes[int(el.get("_vpd_idx"))])
        return out

    def _xml_root(self):
        if self._xml is None:
            from lxml import etree
            counter = [0]

            def build(raw: dict):
                attrs = {k: str(v) for k, v in (raw.get("attributes", {}) or {}).items() if _ATTR_KEY_RE.match(str(k))}
                attrs["_vpd_idx"] = str(counter[0])
                counter[0] += 1
                el = etree.Element(attrs.get("type") or "orgRoot", attrib=attrs)
                for child in raw.get("children", []) or []:
                    el.append(build(child))
                return el
            self._xml = build(self.raw)
        return self._xml

    # ---- 窗口与可见区域（全部相对当前 UI 树现算，不记像素位置）----
    def window_rect(self) -> Optional[tuple]:
        best = max((n for n in self.nodes if n.bounds), key=lambda n: n.area, default=None)
        return best.bounds if best and best.area else None

    def _ime_keyboard_box(self, ime_root: Node, vis: list) -> tuple:
        """输入法窗口真实键盘矩形：避免整屏透明 root bounds 误遮挡上方 APP 表单与按钮。

        1) 跳过显式隐藏子树（visible=false/0），收集输入法内非整屏背景（可见面积 < 90% 外框）
           的真实内容/可点击节点；仅当祖先容器自身也有键盘区域证据（clickable 面板，
           或位于下半屏且不含顶部空白占位子节点的布局面板）时才一并纳入，防止把键盘上方
           的透明外包容器误当键盘区；
        2) 若输入法子树不含此类节点（仅整屏根框），且同级存在上方非系统 APP 窗口
           (app.y1 <= outer.y1 + 20 且 outer.y1 < app.y2 < outer.y2)，按 APP 下边界裁剪；
        3) 否则保守退回外框（fail-closed）。
        """
        outer = vis[ime_root.idx]
        outer_h = max(1, outer[3] - outer[1])
        outer_area = max(1, outer[2] - outer[0]) * outer_h

        def _non_frame(rect) -> bool:
            if not rect:
                return False
            area = max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])
            return 0 < area and area * 10 < outer_area * 9

        hidden = [False] * len(self.nodes)
        active_leaf = [False] * len(self.nodes)
        ime_nodes = []
        stack = list(ime_root.children)
        while stack:
            idx = stack.pop()
            d = self.nodes[idx]
            if str(d.attrs.get("visible", "")).strip().lower() in ("false", "0"):
                hidden[idx] = True
                continue
            ime_nodes.append(idx)
            r = vis[idx]
            if _non_frame(r) and (d.clickable or bool(d.text.strip() or d.description.strip())):
                active_leaf[idx] = True
            stack.extend(d.children)

        has_active = list(active_leaf)
        for idx in sorted(ime_nodes, reverse=True):
            p = self.nodes[idx].parent
            if p is not None and has_active[idx] and not hidden[p]:
                has_active[p] = True

        def _is_keyboard_panel(p_idx: int) -> bool:
            pr = vis[p_idx]
            if not _non_frame(pr):
                return False
            pnode = self.nodes[p_idx]
            if pnode.clickable:
                return pr[1] > outer[1] + 20 or (pr[3] - pr[1]) * 4 < outer_h * 3
            if pr[1] < outer[1] + outer_h // 3:
                return False
            for c_idx in pnode.children:
                if hidden[c_idx] or not vis[c_idx]:
                    continue
                cr = vis[c_idx]
                if not has_active[c_idx] and cr[1] <= pr[1] + 20 and cr[3] < pr[3] - 40:
                    return False
            return True

        key_rects = []
        for idx in ime_nodes:
            if not active_leaf[idx]:
                continue
            key_rects.append(vis[idx])
            cur = self.nodes[idx].parent
            while cur is not None and cur != ime_root.idx:
                if _is_keyboard_panel(cur):
                    key_rects.append(vis[cur])
                cur = self.nodes[cur].parent
        if key_rects:
            union = (
                min(r[0] for r in key_rects),
                min(r[1] for r in key_rects),
                max(r[2] for r in key_rects),
                max(r[3] for r in key_rects),
            )
            clipped = intersect(union, outer)
            if clipped:
                return clipped
        # 无细粒度按键子节点时，若存在位于上方的被测 APP 同级窗口，取其下边界以下作为键盘区
        peer_bottoms = []
        for p in self.nodes:
            if p.parent != ime_root.parent or p.idx == ime_root.idx or not vis[p.idx]:
                continue
            pb = (p.attrs.get("bundleName") or "").strip().lower()
            if not pb or _is_ime_bundle(pb) or pb in _SYSTEM_CHROME_BUNDLES:
                continue
            pr = vis[p.idx]
            if pr[1] <= outer[1] + 20 and outer[1] < pr[3] < outer[3]:
                peer_bottoms.append(pr[3])
        if peer_bottoms:
            kb_top = min(peer_bottoms)
            clipped = intersect((outer[0], kb_top, outer[2], outer[3]), outer)
            if clipped:
                return clipped
        return outer

    def _content_box(self, modal: Node, vis: list) -> tuple:
        """模态层真正遮挡的矩形：外框可能只是整屏事件拦截层，真正内容卡片在内层。

        仅当模态层恰好有 1 个可见直接子节点且该子节点可见面积严格小于外框 1/4 时，
        采用该内容卡片矩形做视觉遮挡裁剪；空框、多子节点或大面积弹窗一律退回外框。
        注意：Dialog 自身仍保留 outer 可见矩形，因此 touch_target 仍能拦截未关闭弹窗下的点击。
        """
        outer = vis[modal.idx]
        kids = [n for n in self.nodes if n.parent == modal.idx and vis[n.idx]]
        if len(kids) != 1:
            return outer
        card_rect = vis[kids[0].idx]
        if not card_rect:
            return outer
        card_area = max(0, card_rect[2] - card_rect[0]) * max(0, card_rect[3] - card_rect[1])
        if card_area == 0:
            return outer
        outer_area = max(1, outer[2] - outer[0]) * max(1, outer[3] - outer[1])
        if card_area * 4 < outer_area:
            return card_rect
        return outer

    def _effective_clip(self, node: Node, vis_rect: Optional[tuple], inherited: Optional[tuple]) -> Optional[tuple]:
        """非滚动裁剪容器（如 ArkUI 展开态 Scroll）的 fail-closed 有效裁剪区。

        仅当以下四项同时满足时才回退到 ``origBounds ∩ inherited``，否则保守返回 ``vis_rect``：
        1) ``node`` 属于 ``CLIP_TYPES`` 且 ``not node.scrollable``，且 ``vis_rect`` / ``inherited`` 均非空；
        2) ``origBounds`` 合法、严格包含 ``node.bounds``，且 ``orig_vis = intersect(orig, inherited)`` 严格大于 ``vis_rect``；
        3) 扩展条带（``orig_vis \\ vis_rect`` 的至多 4 条精确轴对齐条带）不被 ``node`` 的任何可见兄弟分支、
           或任何祖先的可见后序兄弟分支（排除非 IME 节点视角下的跨窗口 IME；穿过非裁剪零/小框包装节点）覆盖；
        4) 子树一致性证明：不穿过嵌套 ``CLIP_TYPES`` / ``scrollable`` 容器的可见后代中（先检节点自身再停止下钻，
           兼容自带 ``scrollable=true`` 的 ``TextInput``），至少存在一个节点落入扩展条带且不越出 ``orig_vis``。
        """
        if node.type not in CLIP_TYPES or node.scrollable or vis_rect is None or inherited is None or not node.bounds:
            return vis_rect
        raw_orig = str(node.attrs.get("origBounds", "")).strip()
        if not raw_orig or raw_orig == str(node.attrs.get("bounds", "")).strip():
            return vis_rect
        m = _BOUNDS_RE.fullmatch(raw_orig)
        if not m:
            return vis_rect
        orig = tuple(int(g) for g in m.groups())
        b = node.bounds
        if (orig == b or orig[2] <= orig[0] or orig[3] <= orig[1]
                or not (orig[0] <= b[0] and orig[1] <= b[1] and orig[2] >= b[2] and orig[3] >= b[3])):
            return vis_rect
        orig_vis = intersect(orig, inherited)
        if (orig_vis is None or orig_vis == vis_rect
                or not (orig_vis[0] <= vis_rect[0] and orig_vis[1] <= vis_rect[1]
                        and orig_vis[2] >= vis_rect[2] and orig_vis[3] >= vis_rect[3])):
            return vis_rect
        lineage = [node, *self.ancestors(node)]
        if any(str(a.attrs.get("visible", "")).strip().lower() in ("false", "0") for a in lineage):
            return vis_rect

        ox1, oy1, ox2, oy2 = orig_vis
        vx1, vy1, vx2, vy2 = vis_rect
        strips = []
        if oy1 < vy1:
            strips.append((ox1, oy1, ox2, vy1))
        if vy2 < oy2:
            strips.append((ox1, vy2, ox2, oy2))
        if ox1 < vx1:
            strips.append((ox1, vy1, vx1, vy2))
        if vx2 < ox2:
            strips.append((vx2, vy1, ox2, vy2))
        if not strips:
            return vis_rect

        def _blocks_strips(root_idx: int, skip_ime: bool) -> bool:
            pending = [root_idx]
            while pending:
                x = self.nodes[pending.pop()]
                if str(x.attrs.get("visible", "")).strip().lower() in ("false", "0"):
                    continue
                if skip_ime and _is_ime_bundle(x.attrs.get("bundleName", "")):
                    continue
                if x.visible and x.bounds and any(intersect(x.bounds, strip) is not None for strip in strips):
                    return True
                if x.type not in CLIP_TYPES and not x.scrollable:
                    pending.extend(x.children)
            return False

        skip_ime = not any(_is_ime_bundle(a.attrs.get("bundleName", "")) for a in lineage)
        if node.parent is not None:
            for sib_idx in self.nodes[node.parent].children:
                if sib_idx != node.idx and _blocks_strips(sib_idx, False):
                    return vis_rect
            cur = self.nodes[node.parent]
            while cur.parent is not None:
                for other_idx in reversed(self.nodes[cur.parent].children):
                    if other_idx <= cur.idx:
                        break
                    if _blocks_strips(other_idx, skip_ime):
                        return vis_rect
                cur = self.nodes[cur.parent]

        stack = list(node.children)
        while stack:
            d = self.nodes[stack.pop()]
            if str(d.attrs.get("visible", "")).strip().lower() in ("false", "0"):
                continue
            if d.visible and d.bounds and any(intersect(d.bounds, strip) is not None for strip in strips):
                if intersect(d.bounds, orig_vis) == intersect(d.bounds, inherited):
                    return orig_vis
            if d.type not in CLIP_TYPES and not d.scrollable:
                stack.extend(d.children)
        return vis_rect

    def _visibility(self) -> list:
        """每个节点的可见矩形 = 自身 bounds ∩ 窗口 ∩ 祖先中裁剪型容器（List/Scroll 等）的可见区域。"""
        if self._vis is None:
            win = self.window_rect()
            vis, clip = [None] * len(self.nodes), [None] * len(self.nodes)
            for n in self.nodes:  # nodes 为先序，父节点先于子节点
                inherited = win if n.parent is None else clip[n.parent]
                vis[n.idx] = intersect(n.bounds, inherited) if n.visible else None
                if n.scrollable:
                    clip[n.idx] = vis[n.idx]
                elif n.type in CLIP_TYPES:
                    clip[n.idx] = self._effective_clip(n, vis[n.idx], inherited)
                else:
                    clip[n.idx] = inherited
            for w in self.nodes:
                if not vis[w.idx] or not _is_ime_bundle(w.attrs.get("bundleName", "")):
                    continue
                if w.parent is not None and _is_ime_bundle(self.nodes[w.parent].attrs.get("bundleName", "")):
                    continue
                kb = self._ime_keyboard_box(w, vis)
                if kb != vis[w.idx]:
                    stack = [w.idx]
                    while stack:
                        idx = stack.pop()
                        vis[idx] = intersect(vis[idx], kb)
                        stack.extend(self.nodes[idx].children)
            for m in (n for n in self.nodes if n.type in MODAL_TYPES and vis[n.idx]):
                anc = set(self._ancestor_idx(m))
                box = self._content_box(m, vis)
                for n in self.nodes[:m.idx]:
                    r = vis[n.idx]
                    if r and n.idx not in anc and box[0] <= (r[0] + r[2]) // 2 < box[2] \
                            and box[1] <= (r[1] + r[3]) // 2 < box[3]:
                        vis[n.idx] = None  # 被模态层盖住：不算可见、不可定位、状态签名也看不到
            self._vis = vis
        return self._vis

    def _ancestor_idx(self, node: Node) -> list:
        out, cur = [], node.parent
        while cur is not None:
            out.append(cur)
            cur = self.nodes[cur].parent
        return out

    def modal_layers(self) -> list:
        """当前盖在页面上的模态层（Dialog），先序靠后的在上。"""
        vis = self._visibility()
        return [n for n in self.nodes if n.type in MODAL_TYPES and vis[n.idx]]

    def visible_rect(self, node: Node) -> Optional[tuple]:
        return self._visibility()[node.idx]

    def visibility(self, node: Node) -> dict:
        r = self.visible_rect(node)
        frac = round(((r[2] - r[0]) * (r[3] - r[1])) / node.area, 3) if (r and node.area) else 0.0
        return {"rect": r, "fraction": frac, "center": ((r[0] + r[2]) // 2, (r[1] + r[3]) // 2) if r else None}

    def visibility_evidence(self, node: Node) -> dict:
        """解释当前树的可见性计算，不把祖先/窗口矛盾自动修正为可点击。"""
        return {"node": node.brief(), **self.visibility(node), "window_rect": self.window_rect(),
                "window_source": "ui_tree_bounds",
                "clip_ancestors": [a.brief() for a in self.ancestors(node)
                                   if a.type in CLIP_TYPES or a.scrollable]}

    def point_evidence(self, x: int, y: int) -> dict:
        """仅列落点内被裁掉的最多5个候选；候选不是可见接收者，不能用于发送。"""
        def contains(rect):
            return rect and rect[0] <= x < rect[2] and rect[1] <= y < rect[3]

        candidates = [n for n in reversed(self.nodes) if n.parent is not None and n.visible
                      and contains(n.bounds) and not contains(self.visible_rect(n))][:5]
        hit = self.node_at(x, y)
        return {"point": [x, y], "node": hit.brief() if hit else None,
                "window_rect": self.window_rect(), "window_source": "ui_tree_bounds",
                "clipped_candidates": [self.visibility_evidence(n) for n in candidates]}

    def node_at(self, x: int, y: int) -> Optional[Node]:
        """点击点实际落在哪个节点：只看可见矩形，被列表裁掉的条目不算（否则会把底部导航上的点击
        误判为列表项）。"""
        vis = self._visibility()
        hits = [n for n in self.nodes if vis[n.idx] and vis[n.idx][0] <= x < vis[n.idx][2]
                and vis[n.idx][1] <= y < vis[n.idx][3]]
        # 先序靠后 = 绘制在上层（后兄弟盖住前兄弟，子节点盖住父节点）。弹层/底部面板是后加入的兄弟，
        # 按深度取会选中面板下面更深的页面节点（真机上登录面板下的「收藏」就这样被误认成点击对象）
        return max(hits, key=lambda n: n.idx, default=None)

    def touch_target(self, x: int, y: int) -> Optional[Node]:
        """触摸实际交给谁：落点上最上层的可点击节点（透明、不可点击的浮层容器会被穿透）。"""
        vis = self._visibility()
        hits = [n for n in self.nodes if n.clickable and vis[n.idx] and vis[n.idx][0] <= x < vis[n.idx][2]
                and vis[n.idx][1] <= y < vis[n.idx][3]]
        return max(hits, key=lambda n: n.idx, default=None)

    def touch_check(self, x: int, y: int, scope: Node) -> dict:
        """选点和下发共用：无接收节点可穿透；目标子树及其可点击祖先属于同一触摸路径。"""
        actual = self.touch_target(x, y)
        if actual is None:
            allowed, basis = True, "no_clickable_receiver"
        elif self.is_within(actual, scope):
            allowed, basis = True, "receiver_in_target"
        elif self.is_within(scope, actual):
            allowed, basis = True, "receiver_ancestor"
        else:
            allowed, basis = False, "unrelated_receiver"
        return {"allowed": allowed, "basis": basis, "receiver": actual.brief() if actual else None,
                "scope": scope.brief()}

    def is_within(self, node: Node, scope: Node) -> bool:
        cur = node.idx
        while cur is not None:
            if cur == scope.idx:
                return True
            cur = self.nodes[cur].parent
        return False

    def in_scope(self, node: Node, scope: Optional[list]) -> bool:
        return scope is None or any(self.is_within(node, s) for s in scope)

    def texts_in(self, scope: Optional[list]) -> list:
        if scope is None:
            return self.visible_texts()
        return [t for n in self.nodes if self.shown(n) and self.in_scope(n, scope)
                for t in (n.text.strip(), n.description.strip()) if t]

    def scroll_container(self, scope: Optional[list] = None) -> Optional[Node]:
        """上下滑动查找用的容器：范围内可见面积最大的可滚动节点（排除横向翻页容器）。"""
        cands = [n for n in self.nodes if n.scrollable and n.type not in HORIZONTAL_SCROLL_TYPES
                 and self.visible_rect(n) and self.in_scope(n, scope)]

        def area(n):
            r = self.visible_rect(n)
            return (r[2] - r[0]) * (r[3] - r[1])
        return max(cands, key=area, default=None)

    def fingerprint(self) -> str:
        """可见内容指纹：滑动前后相同说明已到底或滑动没有生效。"""
        from .util import short_hash
        vis = self._visibility()
        return short_hash([(n.text, vis[n.idx]) for n in self.nodes if vis[n.idx] and n.text], 12)

    def ancestors(self, node: Node) -> list:
        out, cur = [], node.parent
        while cur is not None:
            out.append(self.nodes[cur])
            cur = self.nodes[cur].parent
        return out

    def clickable_container(self, node: Node) -> Node:
        for n in [node] + self.ancestors(node):
            if n.clickable:
                return n
        return node

    def enabled_state(self, node: Node, rule: Optional[dict] = None) -> tuple:
        """控件是否可用 → (enabled | None, 证据)。节点或其可点击容器任一 enabled=false 即不可用。
        有的 APP 置灰只改透明度（原工程乾崑判断「开始」可用用的是 Button opacity=1）：目标可声明
        enabled_by={"attr": "opacity", "min": 1.0}，两种依据都记入证据；声明的属性缺失或不是数值时返回 None（不可判定）。"""
        holder = self.clickable_container(node)
        enabled = bool(node.enabled and holder.enabled)
        ev = {"enabled_attr": enabled}
        if rule:
            vals = [x.attrs.get(rule["attr"]) for x in (node, holder) if x.attrs.get(rule["attr"]) not in (None, "")]
            if not vals:
                return None, {**ev, "reason": f"节点没有 {rule['attr']} 属性，无法按声明的依据判断可用性"}
            try:
                ok = all(float(v) >= float(rule.get("min", 1.0)) - 1e-6 for v in vals)
            except ValueError:
                return None, {**ev, "reason": f"{rule['attr']} 不是数值：{vals}"}
            ev[rule["attr"]] = vals
            enabled = enabled and ok
        ev["enabled"] = enabled
        return enabled, ev

    def subtree_texts(self, node: Node) -> list:
        out, stack = [], [node.idx]
        while stack:  # 先序遍历，保持与界面阅读顺序一致
            n = self.nodes[stack.pop()]
            out.extend(t for t in (n.text, n.description) if t.strip())
            stack.extend(reversed(n.children))
        return out

    def region_box(self, region: list) -> Optional[tuple]:
        """region 是相对当前窗口的比例 [x1, y1, x2, y2]，不是像素。"""
        win = self.window_rect()
        if not win or not region:
            return None
        x0, y0, w, h = win[0], win[1], win[2] - win[0], win[3] - win[1]
        return (int(x0 + region[0] * w), int(y0 + region[1] * h), int(x0 + region[2] * w), int(y0 + region[3] * h))


def in_box(point: tuple, box: Optional[tuple]) -> bool:
    if box is None:
        return True
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]
