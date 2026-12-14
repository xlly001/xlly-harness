#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``core/dag_analysis.py`` 的验收测试（纯标准库，不落盘）。

覆盖口径
--------
① 拓扑稳定：同层按输入顺序、两次调用逐项相同、每条边 ``u`` 先于 ``v``；
② 环路：自环 ``[n, n]``、三节点环、二节点环，序列首尾同节点；
③ 最长路径按节点权重，返回路径 + 总权重；
④ 每层并行宽度；
⑤ 热点榜综合分与决胜顺序；
⑥ 空图 / 单点 / 自环 / 重边 / 悬空依赖 / 非法输入各自返回结构化错误码，
   **不抛异常**；
⑦ 全部结果可 ``json.dumps``（证明输入输出都是 JSON 原生类型）；
⑧ 200 节点随机 DAG 的实测性能读数（打印毫秒数，另设宽松上限防退化）。

用法：``python tests/dag_analysis_test.py``；退出码 0 = 全过。
"""
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import dag_analysis as D  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("[ok] " if cond else "[!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _call(fn, *a, **kw):
    """任何输入都不许抛异常：兜成 ``{"_raised": ...}`` 供断言看见。"""
    try:
        return fn(*a, **kw)
    except Exception as exc:                                 # noqa: BLE001
        return {"_raised": "%s: %s" % (type(exc).__name__, exc)}


def test_topo_stability():
    print("\n[1] 拓扑稳定（同层按输入顺序）")
    nodes = ["n0", "n1", "n2"]
    edges = [["n0", "n1"]]
    first = _call(D.topo_sort, {"nodes": nodes, "edges": edges})
    second = _call(D.topo_sort, {"nodes": nodes, "edges": edges})
    check("两次调用逐项相同", first == second, (first, second))
    check("同层按输入顺序（n0, n2 同层）",
          first.get("layers") == [["n0", "n2"], ["n1"]], first)
    check("扁平序 = 层展开", first.get("order") == ["n0", "n2", "n1"], first)
    pos = {n: i for i, n in enumerate(first["order"])}
    check("每条边 u 先于 v", all(pos[u] < pos[v] for u, v in edges), first)

    wide = _call(D.topo_sort, {"nodes": ["c", "a", "b"]})
    check("无边时完全按输入顺序", wide.get("order") == ["c", "a", "b"], wide)
    check("单层宽度 3", wide.get("layers") == [["c", "a", "b"]], wide)


def test_cycles():
    print("\n[2] 环路（具体序列，不是布尔）")
    three = _call(D.detect_cycle,
                  {"nodes": ["a", "b", "c"],
                   "edges": [["a", "b"], ["b", "c"], ["c", "a"]]})
    check("三节点环：a -> b -> c -> a",
          three.get("cycle") == ["a", "b", "c", "a"], three)
    check("三节点环 code=e_cycle", three.get("code") == D.E_CYCLE, three)
    check("三节点环 acyclic=False", three.get("acyclic") is False, three)

    two = _call(D.detect_cycle,
                {"nodes": ["a", "b"], "edges": [["a", "b"], ["b", "a"]]})
    check("二节点环 a -> b -> a", two.get("cycle") == ["a", "b", "a"], two)
    check("二节点环不是自环码", two.get("code") == D.E_CYCLE, two)

    loop = _call(D.detect_cycle, {"nodes": ["x"], "edges": [["x", "x"]]})
    check("自环恰为 [x, x]", loop.get("cycle") == ["x", "x"], loop)
    check("自环 code=e_self_loop", loop.get("code") == D.E_SELF_LOOP, loop)

    clean = _call(D.detect_cycle,
                  {"nodes": ["a", "b"], "edges": [["a", "b"]]})
    check("无环返回空列表", clean.get("cycle") == [] and clean.get("ok"), clean)
    check("无环 code=ok", clean.get("code") == D.OK, clean)

    topo_loop = _call(D.topo_sort, {"nodes": ["x"], "edges": [["x", "x"]]})
    check("topo_sort 遇自环返回结构化错误",
          topo_loop.get("code") == D.E_SELF_LOOP
          and topo_loop.get("ok") is False, topo_loop)
    check("错误里带完整环路",
          (topo_loop.get("detail") or {}).get("cycle") == ["x", "x"], topo_loop)


def test_critical_path():
    print("\n[3] 最长路径（按节点权重）")
    graph = {"nodes": [{"id": "a", "weight": 1}, {"id": "b", "weight": 2},
                       {"id": "c", "weight": 3}, {"id": "d", "weight": 10}],
             "edges": [["a", "b"], ["a", "c"], ["b", "d"], ["c", "d"]]}
    res = _call(D.critical_path, graph)
    check("路径 a -> c -> d", res.get("path") == ["a", "c", "d"], res)
    check("总权重 14", res.get("weight") == 14.0, res)
    check("长度 3", res.get("length") == 3, res)

    single = _call(D.critical_path, {"nodes": [{"id": "s", "weight": 2.5}]})
    check("单点权重即答案",
          single.get("path") == ["s"] and single.get("weight") == 2.5, single)
    check("单点 code=ok_single_node",
          single.get("code") == D.OK_SINGLE_NODE, single)


def test_width_profile():
    print("\n[4] 每层可并行宽度")
    graph = {"nodes": ["a", "b", "c", "d"],
             "edges": [["a", "b"], ["a", "c"], ["b", "d"], ["c", "d"]]}
    res = _call(D.width_profile, graph)
    check("宽度 [1, 2, 1]", res.get("widths") == [1, 2, 1], res)
    check("最大宽度 2", res.get("max_width") == 2, res)
    check("层深 3", res.get("depth") == 3, res)
    topo = _call(D.topo_sort, graph)
    check("分层与 topo_sort 一致", res.get("layers") == topo.get("layers"), res)


def test_hot_nodes():
    print("\n[5] 热点节点")
    graph = {"nodes": ["hub", "x1", "x2", "x3", "y"],
             "edges": [["hub", "x1"], ["hub", "x2"], ["hub", "x3"],
                       ["x1", "y"]]}
    res = _call(D.find_hot_nodes, graph)
    rows = res.get("nodes") or []
    check("榜首是 hub", rows and rows[0].get("node") == "hub", rows[:1])
    check("hub 综合分 3 + 0 + 1 = 4",
          rows and rows[0].get("score") == 4.0, rows[:1])
    check("排名从 1 开始且连续",
          [r.get("rank") for r in rows] == list(range(1, len(rows) + 1)), rows)
    check("x1 第二（1 入 1 出）",
          len(rows) > 1 and rows[1].get("node") == "x1"
          and rows[1].get("score") == 3.0, rows[:2])
    top1 = _call(D.find_hot_nodes, graph, top_n=1)
    check("top_n=1 只留一条",
          top1.get("count") == 1 and top1.get("total") == 5, top1)
    bad = _call(D.find_hot_nodes, graph, top_n=0)
    check("top_n=0 返回 e_bad_input", bad.get("code") == D.E_BAD_INPUT, bad)


def test_structured_errors():
    print("\n[6] 结构化错误码（不抛异常）")
    cases = [
        ("空图", D.topo_sort, {"nodes": []}, D.E_EMPTY_GRAPH),
        ("非对象输入", D.topo_sort, "not-a-graph", D.E_BAD_INPUT),
        ("nodes 非数组", D.topo_sort, {"nodes": "abc"}, D.E_BAD_INPUT),
        ("节点 id 非字符串", D.topo_sort, {"nodes": [123]}, D.E_BAD_INPUT),
        ("权重为 bool", D.topo_sort,
         {"nodes": [{"id": "a", "weight": True}]}, D.E_BAD_INPUT),
        ("权重为 inf", D.topo_sort,
         {"nodes": [{"id": "a", "weight": float("inf")}]}, D.E_BAD_INPUT),
        ("重复节点", D.topo_sort, {"nodes": ["a", "a"]}, D.E_DUPLICATE_NODE),
        ("重边", D.topo_sort,
         {"nodes": ["a", "b"], "edges": [["a", "b"], ["a", "b"]]},
         D.E_DUPLICATE_EDGE),
        ("悬空依赖", D.topo_sort,
         {"nodes": ["a"], "edges": [["a", "ghost"]]}, D.E_UNKNOWN_NODE),
        ("边结构非法", D.topo_sort,
         {"nodes": ["a", "b"], "edges": [["a"]]}, D.E_BAD_INPUT),
    ]
    for name, fn, graph, want in cases:
        res = _call(fn, graph)
        check("%s -> %s" % (name, want),
              res.get("code") == want and res.get("ok") is False, res)
        check("%s 有 message_key" % name, bool(res.get("message_key")), res)

    single = _call(D.topo_sort, {"nodes": ["solo"]})
    check("单点不报错且标退化",
          single.get("code") == D.OK_SINGLE_NODE
          and single.get("degenerate") is True, single)
    check("单点 order=[solo]", single.get("order") == ["solo"], single)

    for name, fn, graph in [("critical_path", D.critical_path,
                             {"nodes": ["a", "b"], "edges": [["a", "b"],
                                                             ["b", "a"]]}),
                            ("width_profile", D.width_profile,
                             {"nodes": []}),
                            ("find_hot_nodes", D.find_hot_nodes,
                             {"nodes": []})]:
        res = _call(fn, graph)
        check("%s 走错误码而非异常" % name,
              res.get("ok") is False and "_raised" not in res, res)


def test_json_native():
    print("\n[7] 输出可 json.dumps（JSON 原生）")
    payloads = [
        _call(D.topo_sort, {"nodes": ["a", "b"], "edges": [["a", "b"]]}),
        _call(D.detect_cycle, {"nodes": ["a"], "edges": [["a", "a"]]}),
        _call(D.critical_path, {"nodes": [{"id": "a", "weight": 1.5}]}),
        _call(D.width_profile, {"nodes": ["a", "b"]}),
        _call(D.find_hot_nodes, {"nodes": ["a"]}),
        _call(D.topo_sort, {"nodes": []}),
    ]
    for pos, payload in enumerate(payloads):
        try:
            text = json.dumps(payload, ensure_ascii=False)
            ok = isinstance(text, str) and text.startswith("{")
        except (TypeError, ValueError) as exc:               # noqa: BLE001
            print("    json 失败 #%d：%s" % (pos, exc))
            ok = False
        check("payload #%d 可序列化" % pos, ok, payload)


def _random_dag(n_nodes, seed):
    """按节点下标只连「后 -> 前」的边，保证无环；权重取 0.5 步进。"""
    rng = random.Random(seed)
    nodes = [{"id": "n%03d" % i, "weight": round(rng.uniform(1, 10), 1)}
             for i in range(n_nodes)]
    edges = []
    for dst in range(1, n_nodes):
        for src in range(dst):
            if rng.random() < 0.04:
                edges.append([nodes[src]["id"], nodes[dst]["id"]])
    return {"nodes": nodes, "edges": edges}


def test_performance():
    print("\n[8] 200 节点随机图实测")
    graph = _random_dag(200, 20261110)
    edge_count = len(graph["edges"])
    results = {}
    for name, fn in (("topo_sort", D.topo_sort),
                     ("detect_cycle", D.detect_cycle),
                     ("critical_path", D.critical_path),
                     ("width_profile", D.width_profile),
                     ("find_hot_nodes", D.find_hot_nodes)):
        started = time.perf_counter()
        res = _call(fn, graph)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        results[name] = elapsed_ms
        detail = ("%.3f ms" % elapsed_ms)
        if name == "topo_sort":
            detail += "，节点 %d，边 %d" % (res.get("count", -1), edge_count)
        if name == "critical_path":
            detail += "，最长路径 %d 节点 / 权重 %s" % (
                res.get("length", -1), res.get("weight"))
        if name == "width_profile":
            detail += "，层深 %d，最大宽度 %d" % (
                res.get("depth", -1), res.get("max_width", -1))
        print("    %-14s %s" % (name, detail))
        check("%s 200 节点在 1000 ms 内完成" % name, elapsed_ms < 1000.0,
              "%.3f ms" % elapsed_ms)
        check("%s ok" % name, res.get("ok") is True, res.get("code"))
    total = sum(results.values())
    print("    合计 %.3f ms（200 节点 / %d 边）" % (total, edge_count))
    again = _call(D.topo_sort, graph)
    check("大图两次拓扑结果一致", again.get("order") == _call(
        D.topo_sort, graph).get("order"), "topo_sort")
    order = again.get("order") or []
    pos = {n: i for i, n in enumerate(order)}
    check("大图边方向全部成立",
          all(pos[u] < pos[v] for u, v in graph["edges"]), "edge order")


def main():
    test_topo_stability()
    test_cycles()
    test_critical_path()
    test_width_profile()
    test_hot_nodes()
    test_structured_errors()
    test_json_native()
    test_performance()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("dag_analysis 测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
