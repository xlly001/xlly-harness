# -*- coding: utf-8 -*-
"""DAG 静态分析器（纯标准库，零第三方依赖，无平台分支）。

定位
----
本模块只做**只读静态分析**：输入一张 JSON 原生描述的图，输出 JSON 原生结果。
不执行节点、不写盘、不建事件、不认识业务；与 ``core/task_graph.py``（执行引擎）
是「看」与「跑」的关系，两者可以互相对照但互不调用。

输入契约（全部 JSON 原生类型，禁止图对象）
------------------------------------------
::

    {
      "nodes": ["a", "b"],                    # 或 [{"id": "a", "weight": 2.5}, ...]
      "edges": [["a", "b"]]                   # 有向边 a -> b（b 依赖 a）
    }

* ``nodes`` 必填、非空；条目可以是字符串 id，也可以是含 ``id`` 与可选
  ``weight``（默认 ``1.0``）的对象。``bool`` 不算数值权重。
* ``edges`` 可省略（等价于 ``[]``）；每条边必须是两个非空字符串。
* 节点顺序就是**稳定性基准**：同一层内按 ``nodes`` 的先后输出，同一输入两次
  调用结果逐项相同（不使用 ``set`` / ``dict`` 的哈希顺序做排序依据）。

输出契约（统一信封）
--------------------
六个入口都返回 ``dict``，字段固定：``ok`` / ``code`` / 以及各自载荷。
``ok`` 的含义是「本次操作产出了主产物」，不是「图为 DAG」：

* 空图、非对象输入、重边、重复节点、悬空依赖 → ``ok=False``，``code`` 见下；
* 有环 → 除 ``detect_cycle`` 外的入口 ``ok=False``（没有拓扑序可给），
  ``detect_cycle`` 本身 ``ok=True``（它要给的正是环路），``code`` 说明环的形态；
* 单点图 → ``code=ok_single_node`` 且 ``degenerate=True``，不抛异常也不报错。

状态码
------
=========================  ============================================
``ok``                     正常（且非单点退化图）
``ok_single_node``         单点图：合法但退化
``e_bad_input``            输入结构不合法（非对象 / 节点非字符串 / 权重非法…）
``e_empty_graph``          空图（``nodes`` 为空）
``e_duplicate_node``       同一 id 出现多次
``e_unknown_node``         边指向 ``nodes`` 里不存在的节点
``e_duplicate_edge``       同一对 ``(u, v)`` 出现多次（重边）
``e_self_loop``            自环 ``u == v``
``e_cycle``                长度 >= 2 的有向环
=========================  ============================================

任何输入都**不抛异常**：非法输入走上面的结构化错误码，调用方按 ``code`` 分支。

用户可见文案
------------
一条文本一个 key（``dag.analysis.input.*``），不把六种英文句子塞进同一个
``e_bad_input`` 词条；模块内只留英文兜底串。缺词条时 ``i18n.t`` 返回 key
本身，本模块据此退回兜底串（与 ``core/task_graph.py::_tr`` 同一套写法），
因此不依赖语种文件是否已补齐。``message_key`` 给 UI 侧二次翻译用，
``code`` 保持粗粒度供程序分支。

复杂度均为 O(V + E)；``_cycle_of`` 用显式栈迭代 DFS，深链不会触发
``RecursionError``。
"""
from __future__ import annotations

import math

__all__ = [
    "OK", "OK_SINGLE_NODE",
    "E_BAD_INPUT", "E_EMPTY_GRAPH", "E_DUPLICATE_NODE", "E_UNKNOWN_NODE",
    "E_DUPLICATE_EDGE", "E_SELF_LOOP", "E_CYCLE",
    "topo_sort", "detect_cycle", "critical_path", "width_profile",
    "find_hot_nodes",
]

# ── 状态码 ────────────────────────────────────────────────────────

OK = "ok"
OK_SINGLE_NODE = "ok_single_node"
E_BAD_INPUT = "e_bad_input"
E_EMPTY_GRAPH = "e_empty_graph"
E_DUPLICATE_NODE = "e_duplicate_node"
E_UNKNOWN_NODE = "e_unknown_node"
E_DUPLICATE_EDGE = "e_duplicate_edge"
E_SELF_LOOP = "e_self_loop"
E_CYCLE = "e_cycle"

#: i18n key 前缀：具体词条形如 ``dag.analysis.input.<name>``。
_I18N_PREFIX = "dag.analysis"


# ── i18n ─────────────────────────────────────────────────────────

def _tr(key: str, fallback: str, **kw) -> str:
    """取词；缺 key（``t`` 原样返回 key）时退回英文兜底串。"""
    try:
        from ..i18n import t as _t
        text = _t(key, **kw)
        if text != key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return fallback.format(**kw)
    except (KeyError, IndexError, ValueError):
        return fallback


def _err(code: str, name: str, fallback: str, detail=None, **kw) -> dict:
    """结构化错误信封：不抛异常，调用方只看 ``code``。

    ``name`` 是词条名（完整 key = ``dag.analysis.`` + ``name``），与 ``code``
    分工：``code`` 粗粒度供分支，``name`` 一条文本一个 key 供翻译。
    """
    key = "%s.%s" % (_I18N_PREFIX, name)
    out = {"ok": False, "code": code, "message_key": key,
           "message": _tr(key, fallback, **kw)}
    if detail is not None:
        out["detail"] = detail
    return out


# ── 输入解析（一次性完成结构校验，后续入口只读解析结果）───────────

def _node_entry(item, pos: int):
    """归一一个节点条目 → ``(id, weight, error)``。"""
    if isinstance(item, dict):
        nid, weight = item.get("id"), item.get("weight", 1.0)
    else:
        nid, weight = item, 1.0
    if not isinstance(nid, str) or not nid:
        return None, None, _err(
            E_BAD_INPUT, "input.node_id",
            "node at position {pos} needs a non-empty string id",
            detail={"position": pos}, pos=pos)
    if isinstance(weight, bool) or not isinstance(weight, (int, float)):
        return None, None, _err(
            E_BAD_INPUT, "input.node_weight",
            "node {node} weight must be a finite number",
            detail={"node": nid}, node=nid)
    value = float(weight)
    if not math.isfinite(value):
        return None, None, _err(
            E_BAD_INPUT, "input.node_weight",
            "node {node} weight must be a finite number",
            detail={"node": nid}, node=nid)
    return nid, value, None


def _edge_pair(edge, pos: int):
    """归一一条边 → ``((u, v), error)``。"""
    if isinstance(edge, (list, tuple)) and len(edge) == 2:
        src, dst = edge[0], edge[1]
        if isinstance(src, str) and src and isinstance(dst, str) and dst:
            return (src, dst), None
    return None, _err(
        E_BAD_INPUT, "input.edge_shape",
        "edge at position {pos} must be [from, to] strings",
        detail={"position": pos}, pos=pos)


def _parse_nodes(nodes):
    """解析 ``nodes``：返回 ``(order, weights, index, error)``。"""
    order, weights, index = [], {}, {}
    for pos, item in enumerate(nodes):
        nid, weight, bad = _node_entry(item, pos)
        if bad is not None:
            return None, None, None, bad
        if nid in weights:
            return None, None, None, _err(
                E_DUPLICATE_NODE, "input.duplicate_node",
                "duplicate node id: {node}",
                detail={"node": nid}, node=nid)
        order.append(nid)
        weights[nid] = weight
        index[nid] = pos
    return order, weights, index, None


def _parse_edges(raw_edges, order, index):
    """建邻接表；重边 / 悬空 / 结构非法都在这里返回结构化错误。"""
    succ = {nid: [] for nid in order}
    preds = {nid: [] for nid in order}
    indeg = {nid: 0 for nid in order}
    seen = set()
    for pos, edge in enumerate(raw_edges):
        pair, bad = _edge_pair(edge, pos)
        if bad is not None:
            return None, bad
        src, dst = pair
        for end in (src, dst):
            if end not in index:
                return None, _err(
                    E_UNKNOWN_NODE, "input.unknown_node",
                    "edge at position {pos} points to unknown node: {node}",
                    detail={"position": pos, "node": end, "edge": [src, dst]},
                    pos=pos, node=end)
        if pair in seen:
            return None, _err(
                E_DUPLICATE_EDGE, "input.duplicate_edge",
                "duplicate edge: {src} -> {dst}",
                detail={"edge": [src, dst]}, src=src, dst=dst)
        seen.add(pair)
        succ[src].append(dst)
        preds[dst].append(src)
        indeg[dst] += 1
    for nid in order:                       # DFS / 拓扑的稳定性基准
        succ[nid].sort(key=index.__getitem__)
        preds[nid].sort(key=index.__getitem__)
    return {"succ": succ, "preds": preds, "indeg": indeg,
            "edge_count": len(seen)}, None


def _parse_graph(graph):
    """整图解析 → ``(parsed, error)``；``parsed`` 含 order/weights/index 等。"""
    if not isinstance(graph, dict):
        return None, _err(E_BAD_INPUT, "input.graph_object",
                          "graph must be a JSON object")
    nodes = graph.get("nodes")
    if not isinstance(nodes, (list, tuple)):
        return None, _err(E_BAD_INPUT, "input.nodes_array",
                          "graph.nodes must be a JSON array")
    if not nodes:
        return None, _err(E_EMPTY_GRAPH, "input.empty", "graph has no nodes")
    order, weights, index, bad = _parse_nodes(nodes)
    if bad is not None:
        return None, bad
    raw_edges = graph.get("edges")
    if raw_edges is None:
        raw_edges = []
    if not isinstance(raw_edges, (list, tuple)):
        return None, _err(E_BAD_INPUT, "input.edges_array",
                          "graph.edges must be a JSON array")
    layout, bad = _parse_edges(raw_edges, order, index)
    if bad is not None:
        return None, bad
    parsed = {"order": order, "weights": weights, "index": index}
    parsed.update(layout)
    return parsed, None


# ── 图算法 ───────────────────────────────────────────────────────

def _cycle_of(parsed) -> list:
    """迭代 DFS 找一条具体环路；无环返回 ``[]``，自环返回 ``[n, n]``。

    环路序列首尾同节点（``a -> b -> c -> a`` 记作 ``["a", "b", "c", "a"]``），
    起点取「按输入顺序第一个进入 DFS 且落在环上」的节点 → 同一输入必得同一序列。
    """
    succ = parsed["succ"]
    state = {nid: 0 for nid in parsed["order"]}      # 0 白 / 1 灰 / 2 黑
    for root in parsed["order"]:
        if state[root] != 0:
            continue
        state[root] = 1
        path, pos = [root], {root: 0}
        stack = [(root, iter(succ[root]))]
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:                          # 该节点出边耗尽 → 黑
                state[node] = 2
                stack.pop()
                pos.pop(node, None)
                path.pop()
                continue
            if state[nxt] == 1:                      # 撞回灰色 → 环
                return path[pos[nxt]:] + [nxt]
            if state[nxt] == 0:
                state[nxt] = 1
                pos[nxt] = len(path)
                path.append(nxt)
                stack.append((nxt, iter(succ[nxt])))
    return []


def _check_dag(parsed):
    """无环校验 → ``None`` 或结构化错误（自环与多节点环分开编码）。"""
    cycle = _cycle_of(parsed)
    if not cycle:
        return None
    self_loop = len(cycle) == 2
    detail = {"cycle": cycle, "self_loop": self_loop}
    if self_loop:
        return _err(E_SELF_LOOP, "input.self_loop", "self-loop at node: {node}",
                    detail=detail, node=cycle[0])
    return _err(E_CYCLE, "input.cycle", "graph contains a cycle: {path}",
                detail=detail, path=" -> ".join(cycle))


def _layers(parsed) -> list:
    """Kahn 分层：每层是「上一层全部完成后同时可跑」的节点，层内按输入顺序。

    一个节点首次入度归零即进下一层，所以层号 = 从源点到它的最长路径长度；
    这与 ``width_profile`` 的「可并行宽度」是同一个口径。
    """
    indeg = dict(parsed["indeg"])
    index, succ = parsed["index"], parsed["succ"]
    current = [nid for nid in parsed["order"] if indeg[nid] == 0]
    layers = []
    while current:
        layers.append(list(current))
        nxt = []
        for nid in current:
            for child in succ[nid]:
                indeg[child] -= 1
                if indeg[child] == 0:
                    nxt.append(child)
        nxt.sort(key=index.__getitem__)
        current = nxt
    return layers


def _ok_code(count: int) -> str:
    """单点图给退化码，其余给 ``ok``。"""
    return OK_SINGLE_NODE if count == 1 else OK


# ── 公开入口 ─────────────────────────────────────────────────────

def topo_sort(graph) -> dict:
    """稳定拓扑序（Kahn 分层）：层内按 ``nodes`` 输入顺序，两次调用逐项相同。

    返回 ``order``（扁平序列）与 ``layers``（分层视图）；有环时不给序，返回
    ``e_cycle`` / ``e_self_loop`` 并带 ``detail.cycle``。
    """
    parsed, bad = _parse_graph(graph)
    if bad is not None:
        return bad
    cycle_err = _check_dag(parsed)
    if cycle_err is not None:
        return cycle_err
    layers = _layers(parsed)
    order = [nid for layer in layers for nid in layer]
    return {"ok": True, "code": _ok_code(len(order)), "order": order,
            "layers": layers, "count": len(order),
            "degenerate": len(order) == 1}


def detect_cycle(graph) -> dict:
    """返回**具体环路节点序列**（不是布尔值）：自环恰为 ``[n, n]``。

    ``ok`` 表示「输入通过结构校验、检测已完成」；是否有环看 ``acyclic``，
    环路看 ``cycle``（无环为空列表）。``code`` 区分 ``ok`` / ``e_cycle`` /
    ``e_self_loop`` / ``ok_single_node``。
    """
    parsed, bad = _parse_graph(graph)
    if bad is not None:
        return bad
    cycle = _cycle_of(parsed)
    single = len(parsed["order"]) == 1
    if not cycle:
        return {"ok": True, "code": _ok_code(len(parsed["order"])),
                "acyclic": True, "cycle": [], "degenerate": single}
    self_loop = len(cycle) == 2
    code = E_SELF_LOOP if self_loop else E_CYCLE
    name = "input.self_loop" if self_loop else "input.cycle"
    fallback = ("self-loop at node: {node}" if self_loop
                else "graph contains a cycle: {path}")
    kw = {"node": cycle[0]} if self_loop else {"path": " -> ".join(cycle)}
    key = "%s.%s" % (_I18N_PREFIX, name)
    return {"ok": True, "code": code, "acyclic": False, "cycle": cycle,
            "degenerate": False, "message_key": key,
            "message": _tr(key, fallback, **kw)}


def critical_path(graph) -> dict:
    """按**节点权重**求最长路径（DAG 上的 DP，O(V+E)）。

    路径权重 = 路径上所有节点权重之和；并列时取输入顺序更靠前的后继/起点，
    保证同一输入结果稳定。返回 ``path`` / ``weight`` / ``length``。
    """
    parsed, bad = _parse_graph(graph)
    if bad is not None:
        return bad
    cycle_err = _check_dag(parsed)
    if cycle_err is not None:
        return cycle_err
    order, weights = parsed["order"], parsed["weights"]
    index, preds = parsed["index"], parsed["preds"]
    dist, prev = {}, {}
    for layer in _layers(parsed):
        for nid in layer:
            best, best_pred = None, None
            for pred in preds[nid]:
                if (best is None or dist[pred] > best
                        or (dist[pred] == best and index[pred] < index[best_pred])):
                    best, best_pred = dist[pred], pred
            dist[nid] = (0.0 if best is None else best) + weights[nid]
            prev[nid] = best_pred
    end = order[0]
    for nid in order:
        if (dist[nid] > dist[end]
                or (dist[nid] == dist[end] and index[nid] < index[end])):
            end = nid
    path = [end]
    while prev[path[-1]] is not None:
        path.append(prev[path[-1]])
    path.reverse()
    return {"ok": True, "code": _ok_code(len(order)), "path": path,
            "weight": dist[end], "length": len(path)}


def width_profile(graph) -> dict:
    """每层的可并行宽度：``widths[i] = len(layers[i])``，附 ``max_width``。

    层口径与 ``topo_sort`` 的 ``layers`` 完全一致；有环时无层可给，返回错误码。
    """
    parsed, bad = _parse_graph(graph)
    if bad is not None:
        return bad
    cycle_err = _check_dag(parsed)
    if cycle_err is not None:
        return cycle_err
    layers = _layers(parsed)
    widths = [len(layer) for layer in layers]
    return {"ok": True, "code": _ok_code(len(parsed["order"])),
            "layers": layers, "widths": widths,
            "max_width": max(widths), "depth": len(widths)}


def find_hot_nodes(graph, top_n=None) -> dict:
    """综合入度 / 出度 / 权重排序的热点节点榜。

    综合分口径写死为 ``score = in_degree + out_degree + weight``（权重按数值
    直接计入，负权重会拉低）；并列依次按 入度 → 出度 → 权重 → 输入顺序 决胜，
    因此同名分不会出现两次调用顺序漂移。``top_n`` 为正整数时只取前 N 条。
    """
    parsed, bad = _parse_graph(graph)
    if bad is not None:
        return bad
    cycle_err = _check_dag(parsed)
    if cycle_err is not None:
        return cycle_err
    if top_n is not None:
        if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n < 1:
            return _err(E_BAD_INPUT, "input.top_n",
                        "top_n must be a positive integer",
                        detail={"top_n": top_n})
    rows = []
    for pos, nid in enumerate(parsed["order"]):
        in_deg = len(parsed["preds"][nid])
        out_deg = len(parsed["succ"][nid])
        weight = parsed["weights"][nid]
        rows.append({"node": nid, "in_degree": in_deg, "out_degree": out_deg,
                     "weight": weight, "score": in_deg + out_deg + weight,
                     "_pos": pos})
    rows.sort(key=lambda row: (-row["score"], -row["in_degree"],
                               -row["out_degree"], -row["weight"], row["_pos"]))
    for rank, row in enumerate(rows, 1):
        row["rank"] = rank
        row.pop("_pos")
    total = len(rows)
    if top_n is not None:
        rows = rows[:top_n]
    return {"ok": True, "code": _ok_code(total), "nodes": rows,
            "count": len(rows), "total": total}
