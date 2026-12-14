# -*- coding: utf-8 -*-
"""DAG 进度图面板（2026-11-10）。

把任务依赖图渲染成**按拓扑层级分行**的文本图：节点框 + 层间连线 + 箭头，
五种状态（待跑 / 在跑 / 成功 / 失败 / 已熔断）各自取色。纯函数：
``render_panel(graph)`` 只把图变成文本行，不 print、不碰终端、不读盘。

字符宽度契约（必读，别把这条当成不存在）
----------------------------------------
框线 11 字符 ``─│┌┐└┘├┤┬┴┼``、块字符 ``▀▄█``、箭头 ``▼ ▶ →``、``○ ■ …``
在 Unicode ``East_Asian_Width`` 里都是 **A（Ambiguous）**。A 类字符的显示
宽度由终端决定：多数 Latin 终端按 1 列，而开启「CJK 宽度」的终端
（Windows Terminal 的 ambiguous-width 选项、部分 xterm / iTerm2 配置）
按 2 列。

本面板给两套字形，不假装这个问题不存在：

  · ``unicode``（默认）：真框线 + 真箭头，最好看。它**假定终端把 A 类
    字符按 1 列渲染**。在该假定下每行显示宽度严格等于 ``width``；假定
    不成立时不是「整体平移」，而是**越往右越歪**：每个 A 类字符多占一列，
    误差沿行累加，所以右侧边框会逐格右移。渲染时末行会显式打印这条
    假定（``dag.width.ambiguous``），不静默。
  · ``narrow``：全部换成 ASCII（``+ - | v``、``->``、``+ x > o #``），
    EAW 全为 Na/N，宽度恒为 1 列，CJK 宽度终端也不会歪。代价是不好看。

要彻底避开该问题就选 ``narrow``；``unicode`` 是「知情后的显式选择」，
不是默认无脑路径。``PROFILES`` 列出全部可选值。

另：本面板**不用** ``▀▄█``（同属 A 类，且块字符在部分字体里还会错位）。
状态徽标里 ``✓``(U+2713) / ``✗``(U+2717) 的 EAW 是 **N**，不受该问题影响
——失败/成功的对错号是安全的；危险的是框线、箭头和 ``○ ■ ▶``。

布局
----
  · 分层：Kahn 拓扑排序 + 最长路径分层（边 ``u->v`` 让 ``v`` 的层号至少
    为 ``level(u)+1``）。同层内保持 ``Graph.nodes`` 的输入顺序，不重排。
  · 分行：一层一行（4 行高的节点框横向并排）。层宽超出 ``width`` 时按
    ``width`` 折成多段，后续段前打印「已折行」标记。
  · 连线：只在相邻层之间画（父节点竖桩 → 横向走线 → 目标箭头）。走线
    逐边精确：每条边在中间行占一段横线，交汇处按方向集合合成
    ``┼ ├ ┤ ┬ ┴``，不共线就不合并。跨层边（跳层）与折行处的层边界不画
    图形连线，改由底部「边：」清单兜底——几何已经失真时硬画会骗人。

i18n
----
本模块不写用户可见的**句子**（节目标签属于调用方数据）。界面词条全部
经 ``_tr()`` 走 ``i18n.t``，key 清单见 ``I18N_KEYS``；语种块由调用方合并
进 ``xlly_harness.i18n``。合并前 ``t()`` 原样返回 key，这里退回英文兜底
（与 ``core/task_graph.py::_tr`` 同一口径），保证面板在合并前也可读。

用法::

    from xlly_harness.cli.panels.dag_map import demo_graph, render_panel

    for line in render_panel(demo_graph(), width=100):
        print(line)

零第三方依赖；仅用标准库与本包纯展示模块。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ...i18n import t as _i18n_t
from ..ui_spec import paint
from ..widths import dw, pad, trunc, term_width

__all__ = [
    "DagNode",
    "DagGraph",
    "STATES",
    "STATE_PENDING",
    "STATE_RUNNING",
    "STATE_OK",
    "STATE_FAILED",
    "STATE_CIRCUIT",
    "PROFILES",
    "PROFILE_UNICODE",
    "PROFILE_NARROW",
    "AMBIGUOUS_GLYPHS",
    "I18N_KEYS",
    "topo_layers",
    "render_panel",
    "render_panel_colored",
    "demo_graph",
]

# ═══════════════════════════════════════════════════════
# 一、状态词表（渲染与测试共用同一套常量）
# ═══════════════════════════════════════════════════════
STATE_PENDING = "pending"    # 待跑
STATE_RUNNING = "running"    # 在跑
STATE_OK = "ok"              # 成功
STATE_FAILED = "failed"      # 失败
STATE_CIRCUIT = "circuit"    # 被熔断（断路器打开，上游放弃重试）

STATES: Tuple[str, ...] = (
    STATE_PENDING, STATE_RUNNING, STATE_OK, STATE_FAILED, STATE_CIRCUIT,
)

#: 状态 -> i18n key 后缀；``dag.state.<s>``。
_STATE_KEY = {s: "dag.state." + s for s in STATES}

#: 状态 -> 英文兜底（i18n 词条合并前使用；口径同 ``core/task_graph.py::_tr``）。
_STATE_FALLBACK = {
    STATE_PENDING: "pending",
    STATE_RUNNING: "running",
    STATE_OK: "success",
    STATE_FAILED: "failed",
    STATE_CIRCUIT: "circuit open",
}

#: 状态 -> `ui_spec` 颜色角色。
_STATE_ROLE = {
    STATE_PENDING: "text.faint",
    STATE_RUNNING: "info",
    STATE_OK: "ok",
    STATE_FAILED: "error",
    STATE_CIRCUIT: "warn",
}

#: 本模块用到的全部 i18n key（语种块按此清单合并；测试据此查缺口）。
I18N_KEYS: Tuple[str, ...] = (
    "dag.title",
    "dag.layer",
    "dag.legend",
    "dag.wrapped",
    "dag.edges",
    "dag.empty",
    "dag.cycle",
    "dag.width.ambiguous",
    "dag.width.narrow",
    "dag.state.pending",
    "dag.state.running",
    "dag.state.ok",
    "dag.state.failed",
    "dag.state.circuit",
)

# ═══════════════════════════════════════════════════════
# 二、字形表（两套：unicode 好看但依赖「A 类按 1 列」；narrow 恒 1 列）
# ═══════════════════════════════════════════════════════
PROFILE_UNICODE = "unicode"
PROFILE_NARROW = "narrow"
PROFILES: Tuple[str, ...] = (PROFILE_UNICODE, PROFILE_NARROW)

#: ``unicode`` 档里用到的 A 类（Ambiguous）字符。终端按 2 列渲染它们时，
#: 每出现一个就多偏一列——这就是 ``narrow`` 档存在的理由。
AMBIGUOUS_GLYPHS: Tuple[str, ...] = (
    "─", "│", "┌", "┐", "└", "┘", "├", "┤", "┬", "┴", "┼",   # 11 个框线
    "▼", "▶", "→", "○", "■", "…",                              # 箭头 / 徽标 / 省略
)

_GLYPHS: Dict[str, Dict[str, str]] = {
    PROFILE_UNICODE: {
        "tl": "┌", "tr": "┐", "bl": "└", "br": "┘", "h": "─", "v": "│",
        "lt": "├", "rt": "┤", "tt": "┬", "bt": "┴", "x": "┼",
        "down": "▼", "arrow": "→", "ellipsis": "…",
        "pending": "○", "running": "▶", "ok": "✓", "failed": "✗",
        "circuit": "■",
    },
    PROFILE_NARROW: {
        "tl": "+", "tr": "+", "bl": "+", "br": "+", "h": "-", "v": "|",
        "lt": "+", "rt": "+", "tt": "+", "bt": "+", "x": "+",
        "down": "v", "arrow": "->", "ellipsis": "..",
        "pending": "o", "running": ">", "ok": "+", "failed": "x",
        "circuit": "#",
    },
}

#: 走线方向集合 -> 字形名（``u/d/l/r`` = 上/下/左/右需要连接）。
_DIRS: Dict[frozenset, str] = {
    frozenset("ud"): "v", frozenset("lr"): "h",
    frozenset("dr"): "tl", frozenset("dl"): "tr",
    frozenset("ur"): "bl", frozenset("ul"): "br",
    frozenset("udr"): "lt", frozenset("udl"): "rt",
    frozenset("dlr"): "tt", frozenset("ulr"): "bt",
    frozenset("udlr"): "x",
    frozenset("u"): "v", frozenset("d"): "v",
    frozenset("l"): "h", frozenset("r"): "h",
}

_MIN_WIDTH = 40      # 再窄就连一个节点框都放不下
_GAP = 3             # 同层节点框之间的横向间距
_CELL_MAX = 30       # 单个节点框的最大宽度（超出走截断）
_BOX_ROWS = 4        # 上边框 / 标签行 / 状态行 / 下边框


# ═══════════════════════════════════════════════════════
# 三、数据模型
# ═══════════════════════════════════════════════════════
@dataclass(frozen=True)
class DagNode:
    """一个任务节点。``label`` 为空时回退显示 ``id``。"""

    id: str
    label: str = ""
    state: str = STATE_PENDING


@dataclass(frozen=True)
class DagGraph:
    """一张 DAG 快照。``edges`` 为 ``(上游, 下游)`` 有序对。"""

    nodes: Tuple[DagNode, ...] = ()
    edges: Tuple[Tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        known = {n.id for n in self.nodes}
        for src, dst in self.edges:
            if src not in known or dst not in known:
                raise ValueError("edge references unknown node: %s->%s" % (src, dst))


def _norm_state(state: str) -> str:
    return state if state in _STATE_ROLE else STATE_PENDING


# ═══════════════════════════════════════════════════════
# 四、分层（Kahn + 最长路径）
# ═══════════════════════════════════════════════════════
def _kahn(graph: DagGraph) -> Tuple[List[List[DagNode]], List[str]]:
    """返回 ``(分层结果, 卡住的节点)``；卡住为空表示无环。"""
    ids = [n.id for n in graph.nodes]
    indeg = {i: 0 for i in ids}
    adj: Dict[str, List[str]] = {i: [] for i in ids}
    for src, dst in graph.edges:
        adj[src].append(dst)
        indeg[dst] += 1
    level = {i: 0 for i in ids}
    queue = [i for i in ids if indeg[i] == 0]
    done = 0
    while queue:
        cur = queue.pop(0)
        done += 1
        for nxt in adj[cur]:
            if level[cur] + 1 > level[nxt]:
                level[nxt] = level[cur] + 1
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)
    stuck = [i for i in ids if indeg[i] > 0]
    if stuck:
        return [], stuck
    depth = max(level.values()) + 1 if ids else 0
    layers: List[List[DagNode]] = [[] for _ in range(depth)]
    for node in graph.nodes:            # 保持输入顺序，不层内重排
        layers[level[node.id]].append(node)
    return layers, []


def topo_layers(graph: DagGraph) -> List[List[DagNode]]:
    """按拓扑层级分组；成环时抛 ``ValueError``（渲染路径请用 ``_kahn`` 自查）。"""
    layers, stuck = _kahn(graph)
    if stuck:
        raise ValueError("dependency cycle: " + ", ".join(stuck))
    return layers


# ═══════════════════════════════════════════════════════
# 五、取词与尺寸
# ═══════════════════════════════════════════════════════
def _resolver(tr) -> Callable[..., str]:
    return tr if callable(tr) else _i18n_t


def _tr(tr, key: str, fallback: str, **kw) -> str:
    """i18n 取词；本批 i18n 语种文件冻结，缺 key 时退回英文兜底。

    ``i18n.t`` 缺 key 会原样返回 key（既有行为），据此判定。合并语种块后
    自动走真翻译，兜底不再生效。
    """
    text = tr(key, **kw)
    if text != key:
        return text
    return fallback.format(**kw) if kw else fallback


def _cell_width(layers: Sequence[Sequence[DagNode]], tr) -> int:
    """节点框统一宽度：容得下最宽标签与最宽状态词，夹在 ``[_MIN_WIDTH, _CELL_MAX]``。"""
    widest = 0
    for layer in layers:
        for node in layer:
            widest = max(widest, dw(node.label or node.id) + 8)
    for state in STATES:
        widest = max(widest, dw(_tr(tr, _STATE_KEY[state], _STATE_FALLBACK[state])) + 4)
    return max(16, min(_CELL_MAX, widest))


def _chunks(items: Sequence[DagNode], size: int) -> List[Sequence[DagNode]]:
    return [items[i:i + size] for i in range(0, len(items), size)] or [()]


# ═══════════════════════════════════════════════════════
# 六、节点框
# ═══════════════════════════════════════════════════════
def _box(node: DagNode, width: int, g: Dict[str, str], tr,
         paint_fn) -> List[str]:
    """4 行高的节点框：上边框 / 徽标+标签 / 状态词 / 下边框。"""
    state = _norm_state(node.state)
    role = _STATE_ROLE[state]
    inner = max(4, width - 2)
    badge = g[state]
    label = trunc(node.label or node.id, max(1, inner - 4), g["ellipsis"])
    body = " " + badge + " " + pad(label, max(0, inner - 3))
    word = " " + trunc(_tr(tr, _STATE_KEY[state], _STATE_FALLBACK[state]),
                       max(1, inner - 1), g["ellipsis"])
    word = pad(word, inner)
    top = g["tl"] + g["h"] * inner + g["tr"]
    bottom = g["bl"] + g["h"] * inner + g["br"]
    if not paint_fn:
        return [top, g["v"] + body + g["v"], g["v"] + word + g["v"], bottom]
    edge = paint_fn(g["v"], role)
    return [
        paint_fn(top, role),
        edge + paint_fn(" " + badge + " ", role) + paint_fn(body[3:], "text.strong") + edge,
        edge + paint_fn(word, "text.dim") + edge,
        paint_fn(bottom, role),
    ]


def _rows(layer: Sequence[DagNode], cell_w: int, g: Dict[str, str], tr,
          paint_fn) -> List[str]:
    """一层节点框横向并排（同高 4 行，直接按行拼接）。"""
    sep = " " * _GAP
    blocks = [_box(n, cell_w, g, tr, paint_fn) for n in layer]
    return [sep.join(b[k] for b in blocks) for k in range(_BOX_ROWS)]


# ═══════════════════════════════════════════════════════
# 七、层间连线
# ═══════════════════════════════════════════════════════
def _center(index: int, cell_w: int) -> int:
    return index * (cell_w + _GAP) + (cell_w - 1) // 2


def _band(prev: Sequence[DagNode], nxt: Sequence[DagNode],
          edges: Sequence[Tuple[str, str]], cell_w: int,
          g: Dict[str, str], paint_fn) -> List[str]:
    """三行连线带：竖桩行 / 走线行 / 箭头行。逐边精确，不共线不合并。"""
    ip = {n.id: i for i, n in enumerate(prev)}
    inn = {n.id: i for i, n in enumerate(nxt)}
    pairs = [(ip[s], inn[d]) for s, d in edges if s in ip and d in inn]
    if not pairs:
        return []
    stems, drops, mid = set(), set(), {}
    for a, b in pairs:
        xa, xb = _center(a, cell_w), _center(b, cell_w)
        stems.add(xa)
        drops.add(xb)
        mid.setdefault(xa, set()).add("u")
        mid.setdefault(xb, set()).add("d")
        if xa == xb:
            continue
        lo, hi = (xa, xb) if xa < xb else (xb, xa)
        mid[xa].add("r" if xb > xa else "l")
        mid[xb].add("l" if xb > xa else "r")
        for x in range(lo + 1, hi):
            mid.setdefault(x, set()).update(("l", "r"))
    width = max(max(stems), max(drops)) + 1
    top = "".join(g["v"] if x in stems else " " for x in range(width))
    bot = "".join(g["down"] if x in drops else " " for x in range(width))
    body = "".join(g[_DIRS.get(frozenset(mid[x]), "h")] if x in mid else " "
                   for x in range(width))
    if not paint_fn:
        return [top.rstrip(), body.rstrip(), bot.rstrip()]
    return [paint_fn(x.rstrip(), "text.faint") for x in (top, body, bot)]


# ═══════════════════════════════════════════════════════
# 八、图例 / 边清单 / 宽度说明
# ═══════════════════════════════════════════════════════
def _legend(g: Dict[str, str], tr, paint_fn, width: int) -> List[str]:
    """图例按视口宽度**按条目**折行（不把 ``circuit open`` 拆成两半）。"""
    head = _tr(tr, "dag.legend", "Legend") + ": "
    parts = [(g[s] + " " + _tr(tr, _STATE_KEY[s], _STATE_FALLBACK[s]),
              _STATE_ROLE[s]) for s in STATES]
    rows, cur, curw = [], [], dw(head)
    for text, role in parts:
        need = dw(text) + (2 if cur else 0)
        if cur and curw + need > width:
            rows.append(cur)
            cur, curw = [], dw(head)
            need = dw(text)
        cur.append((text, role))
        curw += need
    if cur:
        rows.append(cur)
    out = []
    for i, row in enumerate(rows):
        if not paint_fn:
            body = "  ".join(t for t, _ in row)
            out.append((head if i == 0 else " " * dw(head)) + body)
            continue
        prefix = paint_fn(head, "text.dim") if i == 0 else " " * dw(head)
        out.append(prefix + "  ".join(paint_fn(t, r) for t, r in row))
    return out


def _wrap(text: str, width: int) -> List[str]:
    """按显示宽度折行：优先在空格处断，超长单词再逐字符断。"""
    lines, cur = [], ""
    for word in text.split(" "):
        if not word:
            continue
        cand = word if not cur else cur + " " + word
        if dw(cand) <= width:
            cur = cand
            continue
        if cur:
            lines.append(cur)
        while dw(word) > width:
            cut = ""
            for ch in word:
                if dw(cut + ch) > width:
                    break
                cut += ch
            cut = cut or word[:1]
            lines.append(cut)
            word = word[len(cut):]
        cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def _edge_line(graph: DagGraph, width: int, tr, g: Dict[str, str],
               paint_fn) -> List[str]:
    """精确边清单：跨层边与折行处的边只在这里出现，所以按宽度折行而不是截断。"""
    pairs = ", ".join("%s%s%s" % (s, g["arrow"], d) for s, d in graph.edges)
    text = _tr(tr, "dag.edges", "Edges: {pairs}", pairs=pairs or "-")
    return [paint_fn(x, "text.faint") if paint_fn else x
            for x in _wrap(text, width)]


def _width_note(profile: str, width: int, tr, paint_fn) -> List[str]:
    if profile == PROFILE_NARROW:
        text = _tr(tr, "dag.width.narrow",
                   "Narrow profile: all glyphs are 1-column ASCII, "
                   "so CJK-width terminals stay aligned.")
        role = "text.faint"
    else:
        text = _tr(tr, "dag.width.ambiguous",
                   "Box/arrow glyphs are East_Asian_Width=Ambiguous: this map "
                   "assumes 1 column each; on CJK-width terminals the right "
                   "edge drifts one cell per glyph (use profile=narrow).")
        role = "warn"
    return [paint_fn(x, role) if paint_fn else x for x in _wrap(text, width)]


# ═══════════════════════════════════════════════════════
# 九、渲染
# ═══════════════════════════════════════════════════════
def _render(graph: DagGraph, width: int, profile: str, tr,
            paint_fn) -> List[str]:
    tr = _resolver(tr)
    profile = profile if profile in _GLYPHS else PROFILE_UNICODE
    g = _GLYPHS[profile]
    width = max(_MIN_WIDTH, int(width or term_width(100)))
    title = _tr(tr, "dag.title", "DAG progress map")
    out = [paint_fn(title, "heading2") if paint_fn else title]
    layers, stuck = _kahn(graph)
    if stuck:
        text = _tr(tr, "dag.cycle", "Dependency cycle, cannot layer: {nodes}",
                   nodes=", ".join(stuck))
        out.append(paint_fn(text, "error") if paint_fn else text)
        return out
    if not layers:
        text = _tr(tr, "dag.empty", "(empty graph)")
        out.append(paint_fn(text, "text.dim") if paint_fn else text)
        return out
    cell_w = _cell_width(layers, tr)
    per = max(1, (width + _GAP) // (cell_w + _GAP))
    for idx, layer in enumerate(layers):
        parts = _chunks(layer, per)
        for part_no, part in enumerate(parts):
            if part_no:
                warn = "  " + _tr(tr, "dag.wrapped", "wrapped (part {part}/{total})",
                                  part=part_no + 1, total=len(parts))
                out.append(paint_fn(warn, "warn") if paint_fn else warn)
            head = _tr(tr, "dag.layer", "Layer {index} · {count} nodes",
                       index=idx, count=len(layer))
            out.append(paint_fn(head, "accent") if paint_fn else head)
            out.extend(_rows(part, cell_w, g, tr, paint_fn))
        if idx + 1 < len(layers) and len(parts) == 1 and len(layers[idx + 1]) <= per:
            out.extend(_band(layer, layers[idx + 1], graph.edges, cell_w, g, paint_fn))
    out.extend(_legend(g, tr, paint_fn, width))
    out.extend(_edge_line(graph, width, tr, g, paint_fn))
    out.extend(_width_note(profile, width, tr, paint_fn))
    return out


def render_panel(graph: DagGraph, width: int = 0, profile: str = PROFILE_UNICODE,
                 tr=None) -> List[str]:
    """纯文本帧（无 ANSI）。``width=0`` 取终端实时宽度。"""
    return _render(graph, width, profile, tr, None)


def render_panel_colored(graph: DagGraph, width: int = 0,
                         profile: str = PROFILE_UNICODE, tr=None) -> List[str]:
    """同 ``render_panel``，但按 `ui_spec` 角色上色；可见字符完全一致。"""
    return _render(graph, width, profile, tr, paint)


# ═══════════════════════════════════════════════════════
# 十、示例图（8 节点 / 3 层 / 1 失败 / 1 熔断）
# ═══════════════════════════════════════════════════════
def demo_graph() -> DagGraph:
    """演示图：8 个节点、3 层、1 个失败、1 个被熔断。"""
    nodes = (
        DagNode("fetch", "fetch", STATE_OK),
        DagNode("prepare", "prepare", STATE_OK),
        DagNode("parse", "parse", STATE_OK),
        DagNode("transform", "transform", STATE_RUNNING),
        DagNode("lint", "lint", STATE_FAILED),
        DagNode("render", "render", STATE_CIRCUIT),
        DagNode("pack", "pack", STATE_PENDING),
        DagNode("upload", "upload", STATE_PENDING),
    )
    edges = (
        ("fetch", "parse"),
        ("fetch", "transform"),
        ("prepare", "lint"),
        ("prepare", "render"),
        ("parse", "pack"),
        ("transform", "pack"),
        ("lint", "upload"),
        ("render", "upload"),
    )
    return DagGraph(nodes=nodes, edges=edges)


def _main(argv: Optional[Sequence[str]] = None) -> int:
    """``python -m xlly_harness.cli.panels.dag_map [--width N] [--narrow]``。"""
    import sys

    args = list(sys.argv[1:] if argv is None else argv)
    width = 0
    profile = PROFILE_UNICODE
    for i, arg in enumerate(args):
        if arg == "--width" and i + 1 < len(args) and args[i + 1].isdigit():
            width = int(args[i + 1])
        elif arg == "--narrow":
            profile = PROFILE_NARROW
    for line in render_panel_colored(demo_graph(), width=width, profile=profile):
        sys.stdout.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
