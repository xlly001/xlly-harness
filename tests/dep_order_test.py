# -*- coding: utf-8 -*-
"""``core/dep_order.py`` 的单测（2026-11-10）。

运行（在 ``xlly-harness`` 下）::

    python -m unittest tests.dep_order_test -v
    python tests/dep_order_test.py

钉住七件事：
  1. **稳定排序**：同进程重复调用一致，且两个不同 ``PYTHONHASHSEED`` 的子进程
     输出**逐字节**相同（这是本项目已验证有效的做法）；
  2. **有环给环本身**：主环是最短环，同长按规范化序列字典序决胜，其余环也列出；
  3. **自依赖是环**（``[n, n]``），不是被忽略；
  4. **未知依赖**默认拒绝并点名，``allow_unknown=True`` 才继续排序；
  5. **空表 / 单节点**退化情形不报错；
  6. **重复依赖**去重但留 ``duplicate_dependency`` 明细；
  7. **结论是数据**，只有参数类型错误抛 :class:`DepOrderConfigError`。

另外做三项静态断言：结果信封字段齐全、10 语种词条块完整且占位符一致、
源码不含 ``os.name`` / ``sys.platform`` / ``platform.system`` 分支且满足
文件/函数行数预算。
"""
import ast
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from xlly_harness.core import dep_order as D  # noqa: E402

_MODULE_PATH = os.path.join(_ROOT, "xlly_harness", "core", "dep_order.py")
_TEST_PATH = os.path.abspath(__file__)
_LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_SAVED_DATA = []


def setUpModule():
    """隔离数据根：模块本身不落盘，但 ``i18n`` 会读配置，按全仓约定隔离。"""
    _SAVED_DATA.append(os.environ.get("XLLY_DATA"))
    os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-deporder-")


def tearDownModule():
    tmp = os.environ.get("XLLY_DATA", "")
    old = _SAVED_DATA.pop() if _SAVED_DATA else None
    if old is None:
        os.environ.pop("XLLY_DATA", None)
    else:
        os.environ["XLLY_DATA"] = old
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)


def positions(order):
    """节点 → 在排序里的下标。"""
    return {name: pos for pos, name in enumerate(order)}


def complete_graph(names):
    """完全有向图（无自环）：每个节点依赖其余所有节点。"""
    return {name: [other for other in names if other != name]
            for name in names}


def complete_cycle_count(size):
    """K_n 初等有向环总数：Σ C(n,k)·(k-1)!，与模块实现无关的独立公式。"""
    return sum(math.comb(size, k) * math.factorial(k - 1)
               for k in range(2, size + 1))


class _Base(unittest.TestCase):
    """共用断言：排序必须真的满足「依赖在前」。"""

    def assert_respects(self, table, result):
        where = positions(result["order"])
        self.assertEqual(sorted(where), sorted(table))
        for node, deps in table.items():
            for dep in deps:
                self.assertLess(where[dep], where[node],
                                "%s 应排在 %s 之前" % (dep, node))

    def assert_envelope(self, result):
        self.assertEqual(set(result), set(D._FIELDS))
        self.assertIsInstance(result["ok"], bool)
        self.assertIsInstance(result["message_key"], str)
        self.assertTrue(result["message_key"].startswith("dep.order."))
        self.assertTrue(result["message"])
        self.assertNotEqual(result["message"], result["message_key"])
        self.assertEqual(result["cycle_count"], len(result["cycles"]))
        # truncated 只表示「没跑完」，原因必须二选一且与布尔值同进退。
        self.assertIn(result["truncated_reason"],
                      ("", D.TRUNCATED_CYCLE_LIMIT, D.TRUNCATED_STEP_BUDGET))
        self.assertEqual(result["truncated"],
                         bool(result["truncated_reason"]))


class OrderTest(_Base):
    """无环路径：空表、单点、链、菱形、稳定并列。"""

    def test_empty_table(self):
        result = D.topo_order({})
        self.assert_envelope(result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["code"], D.OK_EMPTY)
        self.assertEqual(result["order"], [])
        self.assertEqual(result["node_count"], 0)
        self.assertEqual(result["cycles"], [])
        self.assertEqual(result["message_key"], "dep.order.empty")

    def test_single_node(self):
        result = D.topo_order({"solo": []})
        self.assert_envelope(result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["code"], D.OK_SINGLE)
        self.assertEqual(result["order"], ["solo"])
        self.assertEqual(result["message_key"], "dep.order.single")

    def test_chain(self):
        table = {"c": ["b"], "b": ["a"], "a": []}
        result = D.topo_order(table)
        self.assert_envelope(result)
        self.assertEqual(result["code"], D.OK)
        self.assertEqual(result["order"], ["a", "b", "c"])
        self.assert_respects(table, result)

    def test_diamond(self):
        table = {"d": ["b", "c"], "b": ["a"], "c": ["a"], "a": []}
        result = D.topo_order(table)
        self.assertEqual(result["order"], ["a", "b", "c", "d"])
        self.assert_respects(table, result)

    def test_independent_nodes_keep_input_order(self):
        table = {"z": [], "m": [], "a": []}
        self.assertEqual(D.topo_order(table)["order"], ["z", "m", "a"])

    def test_ready_priority_is_input_index(self):
        # 逐步解锁时，就绪节点按下标出队：y 先于 x 就绪，b 先于 y。
        table = {"a": ["y"], "b": ["y"], "x": [], "y": ["x"]}
        self.assertEqual(D.topo_order(table)["order"], ["x", "y", "a", "b"])

    def test_repeated_calls_identical(self):
        table = {"e": ["b", "d"], "d": ["a"], "c": [], "b": ["a"], "a": []}
        first = D.topo_order(table)
        for _ in range(3):
            self.assertEqual(D.topo_order(table), first)

    def test_tuple_dependencies_are_rejected(self):
        # 口径钉死：值是「列表」，``tuple`` 属于参数类型错误而不是列表。
        with self.assertRaises(D.DepOrderConfigError) as caught:
            D.topo_order({"b": ("a",), "a": []})
        self.assertEqual(caught.exception.code, "e_deps_type")

    def test_same_result_under_different_hash_seeds(self):
        snippet = (
            "import json, sys;"
            "sys.path.insert(0, %r);"
            "from xlly_harness.core import dep_order as D;"
            "t1 = {'b': ['a', 'a'], 'a': ['c'], 'e': ['e'],"
            "      'd': ['b', 'b'], 'c': ['b']};"
            "t2 = {'z': [], 'm': ['z'], 'a': [], 'b': ['a', 'm']};"
            "out = [D.topo_order(t1), D.topo_order(t2)];"
            "sys.stdout.write(json.dumps(out, sort_keys=True,"
            "                                ensure_ascii=False))"
            % _ROOT
        )
        blobs = []
        for seed in ("0", "12345"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.run([sys.executable, "-c", snippet],
                                  capture_output=True, env=env,
                                  timeout=120, cwd=_ROOT)
            self.assertEqual(proc.returncode, 0,
                             proc.stderr.decode("utf-8", "replace"))
            blobs.append(proc.stdout)
        self.assertEqual(blobs[0], blobs[1])
        self.assertTrue(blobs[0])


class CycleTest(_Base):
    """环路径：自依赖、最短环、同长决胜、全量列举、截断标记。"""

    def test_self_dependency_is_cycle(self):
        result = D.topo_order({"a": ["a"], "b": []})
        self.assert_envelope(result)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], D.SELF_CYCLE)
        self.assertEqual(result["cycle"], ["a", "a"])
        self.assertEqual(result["cycles"], [["a", "a"]])
        self.assertEqual(result["order"], [])
        self.assertEqual(result["message_key"], "dep.order.self_cycle")

    def test_two_node_cycle_sequence(self):
        result = D.topo_order({"a": ["b"], "b": ["a"]})
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], D.CYCLE)
        self.assertEqual(result["cycle"], ["a", "b", "a"])
        self.assertEqual(result["cycles"], [["a", "b", "a"]])
        self.assertEqual(result["order"], [])

    def test_cycle_starts_at_smallest_name(self):
        forward = {"a": ["b"], "b": ["c"], "c": ["a"]}
        backward = {"c": ["a"], "b": ["c"], "a": ["b"]}
        self.assertEqual(D.topo_order(forward)["cycle"], ["a", "b", "c", "a"])
        self.assertEqual(D.topo_order(backward)["cycle"], ["a", "b", "c", "a"])

    def test_shortest_cycle_preferred(self):
        table = {"a": ["c"], "c": ["b"], "b": ["a"], "x": ["y"], "y": ["x"]}
        result = D.topo_order(table)
        self.assertEqual(result["cycle"], ["x", "y", "x"])
        self.assertEqual(result["cycle_count"], 2)
        self.assertIn(["a", "c", "b", "a"], result["cycles"])
        self.assertEqual(result["cycles"][0], result["cycle"])

    def test_equal_length_tie_break_by_name(self):
        table = {"b": ["a"], "a": ["b"], "c": ["d"], "d": ["c"]}
        result = D.topo_order(table)
        self.assertEqual(result["cycle"], ["a", "b", "a"])
        self.assertEqual(result["cycles"], [["a", "b", "a"], ["c", "d", "c"]])

    def test_cycles_sorted_by_length_then_name(self):
        table = {"e": ["e"], "a": ["b"], "b": ["c"], "c": ["a"],
                 "x": ["y"], "y": ["x"]}
        result = D.topo_order(table)
        self.assertEqual(result["cycle"], ["e", "e"])
        self.assertEqual(result["cycles"],
                         [["e", "e"], ["x", "y", "x"], ["a", "b", "c", "a"]])

    def test_cycle_result_carries_no_order(self):
        result = D.topo_order({"a": ["b"], "b": ["a"]})
        self.assertEqual(result["order"], [])
        self.assertEqual(result["node_count"], 2)

    def test_max_cycles_counts_primary_in_total(self):
        # 恰好 2 个环、上限 2：刚好装满但确实枚举完了 → truncated 必须为假，
        # 证明 truncated 不是由「列表长度 == 上限」反推出来的。
        table = {"a": ["b"], "b": ["a"], "c": ["d"], "d": ["c"]}
        result = D.topo_order(table, max_cycles=2)
        self.assertEqual(result["cycle_count"], 2)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["truncated_reason"], "")

    def test_cycle_limit_truncation_fills_the_list(self):
        table = {"a": ["b"], "b": ["a"], "c": ["d"], "d": ["c"],
                 "e": ["f"], "f": ["e"]}
        result = D.topo_order(table, max_cycles=2)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["truncated_reason"], D.TRUNCATED_CYCLE_LIMIT)
        self.assertEqual(len(result["cycles"]), 2)
        self.assertEqual(result["cycle_count"], 2)
        self.assertEqual(result["cycle"], ["a", "b", "a"])

    def test_dense_graph_truncates_with_full_list(self):
        table = complete_graph(["a", "b", "c", "d", "e", "f"])
        result = D.topo_order(table, max_cycles=7)
        self.assert_envelope(result)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["truncated_reason"], D.TRUNCATED_CYCLE_LIMIT)
        self.assertEqual(result["cycle_count"], 7)
        self.assertEqual(len(result["cycles"]), 7)
        self.assertEqual(result["cycle"], ["a", "b", "a"])
        self.assertEqual(result["cycles"][0], result["cycle"])

    def test_dense_graph_complete_enumeration_control(self):
        # K6 无自环的初等有向环总数 = Σ C(6,k)·(k-1)! = 409，公式独立于实现。
        table = complete_graph(["a", "b", "c", "d", "e", "f"])
        result = D.topo_order(table, max_cycles=500)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["truncated_reason"], "")
        self.assertEqual(result["cycle_count"], complete_cycle_count(6))
        self.assertEqual(result["cycle_count"], 409)

    def test_dense_graph_deterministic_across_hash_seeds(self):
        snippet = (
            "import json, sys;"
            "sys.path.insert(0, %r);"
            "from xlly_harness.core import dep_order as D;"
            "names = ['a', 'b', 'c', 'd', 'e', 'f'];"
            "table = {n: [m for m in names if m != n] for n in names};"
            "out = D.topo_order(table, max_cycles=7);"
            "sys.stdout.write(json.dumps(out, sort_keys=True,"
            "                                ensure_ascii=False))"
            % _ROOT
        )
        blobs = []
        for seed in ("0", "12345"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.run([sys.executable, "-c", snippet],
                                  capture_output=True, env=env,
                                  timeout=180, cwd=_ROOT)
            self.assertEqual(proc.returncode, 0,
                             proc.stderr.decode("utf-8", "replace"))
            self.assertIn(b'"truncated": true', proc.stdout)
            self.assertIn(b'"truncated_reason": "cycle_limit"', proc.stdout)
            blobs.append(proc.stdout)
        self.assertEqual(blobs[0], blobs[1])
        self.assertGreater(len(blobs[0]), 200)

    def test_step_budget_truncation_can_leave_list_short(self):
        # 18 节点完全 DAG（简单路径数爆炸）+ 一个 2 环：环很少，但预算先耗尽。
        names = ["n%02d" % pos for pos in range(18)]
        table = {node: list(names[pos + 1:])
                 for pos, node in enumerate(names)}
        table["zz1"] = ["zz2"]
        table["zz2"] = ["zz1"]
        result = D.topo_order(table, max_cycles=64)
        self.assert_envelope(result)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["truncated_reason"], D.TRUNCATED_STEP_BUDGET)
        self.assertLess(result["cycle_count"], 64)
        self.assertEqual(result["cycle"], ["zz1", "zz2", "zz1"])

    def test_max_cycles_zero_is_rejected(self):
        # 0 等于「检出环但不许列环」，与本模块契约冲突，只能当配置错误。
        with self.assertRaises(D.DepOrderConfigError) as caught:
            D.topo_order({"a": ["a"]}, max_cycles=0)
        self.assertEqual(caught.exception.code, "e_max_cycles")

    def test_max_cycles_one_lists_only_primary(self):
        table = {"a": ["b"], "b": ["a"], "c": ["d"], "d": ["c"]}
        result = D.topo_order(table, max_cycles=1)
        self.assertEqual(result["cycles"], [["a", "b", "a"]])
        self.assertEqual(result["cycle_count"], 1)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["truncated_reason"], D.TRUNCATED_CYCLE_LIMIT)

    def test_max_cycles_negative_is_rejected(self):
        with self.assertRaises(D.DepOrderConfigError) as caught:
            D.topo_order({"a": ["a"]}, max_cycles=-1)
        self.assertEqual(caught.exception.code, "e_max_cycles")


class UnknownAndDuplicateTest(_Base):
    """未知依赖的两种口径、重复依赖的去重与提示。"""

    def test_unknown_rejected_by_default(self):
        result = D.topo_order({"a": ["b", "zz", "mm"], "b": []})
        self.assert_envelope(result)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], D.UNKNOWN_DEPENDENCY)
        self.assertEqual(result["unknown"], ["mm", "zz"])
        self.assertEqual(result["order"], [])
        self.assertIn("mm", result["message"])
        self.assertEqual(result["message_key"], "dep.order.unknown")

    def test_unknown_names_are_deduped_and_sorted(self):
        result = D.topo_order({"a": ["zz", "zz", "mm", "mm"]})
        self.assertEqual(result["unknown"], ["mm", "zz"])

    def test_unknown_tolerated_keeps_ordering(self):
        table = {"a": ["b", "mm"], "b": []}
        result = D.topo_order(table, allow_unknown=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["code"], D.OK)
        self.assertEqual(result["order"], ["b", "a"])
        self.assertEqual(result["unknown"], ["mm"])

    def test_unknown_tolerated_single_node(self):
        result = D.topo_order({"a": ["mm"]}, allow_unknown=True)
        self.assertEqual(result["code"], D.OK_SINGLE)
        self.assertEqual(result["order"], ["a"])
        self.assertEqual(result["unknown"], ["mm"])

    def test_duplicate_dependency_deduped_with_hint(self):
        table = {"a": ["b", "b"], "b": []}
        result = D.topo_order(table)
        self.assertTrue(result["ok"])
        self.assertEqual(result["order"], ["b", "a"])
        self.assertEqual(result["duplicate_dependency"],
                         [{"node": "a", "dependency": "b", "count": 2}])

    def test_duplicate_hint_order_is_stable(self):
        table = {"c": ["b", "b"], "a": ["c", "c", "c"], "b": []}
        result = D.topo_order(table)
        self.assertEqual(result["duplicate_dependency"],
                         [{"node": "c", "dependency": "b", "count": 2},
                          {"node": "a", "dependency": "c", "count": 3}])
        self.assertEqual(result["order"], ["b", "c", "a"])

    def test_duplicate_does_not_change_order(self):
        once = {"c": ["a"], "a": []}
        twice = {"c": ["a", "a"], "a": []}
        self.assertEqual(D.topo_order(once)["order"],
                         D.topo_order(twice)["order"])

    def test_self_duplicate_is_cycle_and_hint(self):
        result = D.topo_order({"a": ["a", "a"]})
        self.assertEqual(result["code"], D.SELF_CYCLE)
        self.assertEqual(result["cycle"], ["a", "a"])
        self.assertEqual(result["duplicate_dependency"],
                         [{"node": "a", "dependency": "a", "count": 2}])


class ConfigErrorTest(unittest.TestCase):
    """参数类型错误才抛结构化配置错误，且带 code / key / detail。"""

    def assert_error(self, code, message_key, call):
        with self.assertRaises(D.DepOrderConfigError) as caught:
            call()
        err = caught.exception
        self.assertEqual(err.code, code)
        self.assertEqual(err.message_key, message_key)
        self.assertTrue(err.message)
        self.assertNotEqual(err.message, err.message_key)
        self.assertIsInstance(err.detail, dict)
        return err

    def test_table_must_be_mapping(self):
        self.assert_error("e_table_type", "dep.order.err.table_type",
                          lambda: D.topo_order([("a", [])]))

    def test_node_name_must_be_string(self):
        err = self.assert_error("e_node_name", "dep.order.err.node_name",
                                lambda: D.topo_order({1: []}))
        self.assertEqual(err.detail["position"], 0)

    def test_dependencies_must_be_list(self):
        err = self.assert_error("e_deps_type", "dep.order.err.deps_type",
                                lambda: D.topo_order({"a": "b"}))
        self.assertEqual(err.detail["node"], "a")

    def test_dependency_name_must_be_string(self):
        err = self.assert_error("e_dep_name", "dep.order.err.dep_name",
                                lambda: D.topo_order({"a": [1]}))
        self.assertEqual(err.detail, {"node": "a", "position": 0})

    def test_max_cycles_must_be_positive_int(self):
        for bad in (0, -1, True, "3", 2.5, None):
            self.assert_error("e_max_cycles", "dep.order.err.max_cycles",
                              lambda value=bad: D.topo_order(
                                  {"a": []}, max_cycles=value))


class StaticContractTest(unittest.TestCase):
    """词条块、文案 key、平台分支与行数预算。"""

    def test_message_block_has_ten_languages(self):
        self.assertTrue(D.MESSAGES)
        for msg_key, block in D.MESSAGES.items():
            self.assertTrue(msg_key.startswith("dep.order."), msg_key)
            self.assertEqual(set(block), set(_LANGS), msg_key)
            for lang in _LANGS:
                self.assertTrue(block[lang].strip(), "%s:%s" % (msg_key, lang))
            shapes = {frozenset(_PLACEHOLDER.findall(text))
                      for text in block.values()}
            self.assertEqual(len(shapes), 1, msg_key)

    def test_every_result_message_key_is_declared(self):
        samples = [
            D.topo_order({}),
            D.topo_order({"a": []}),
            D.topo_order({"a": ["b"], "b": []}),
            D.topo_order({"a": ["a"]}),
            D.topo_order({"a": ["b"], "b": ["a"]}),
            D.topo_order({"a": ["zz"]}),
        ]
        for result in samples:
            self.assertIn(result["message_key"], D.MESSAGES)

    def test_source_has_no_platform_branch(self):
        with open(_MODULE_PATH, encoding="utf-8") as handle:
            source = handle.read()
        for needle in ("os.name", "sys.platform", "platform.system"):
            self.assertNotIn(needle, source)
        roots = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        self.assertFalse(roots & {"os", "sys", "platform"})

    def test_file_and_function_line_budget(self):
        with open(_MODULE_PATH, encoding="utf-8") as handle:
            source = handle.read()
        self.assertLessEqual(len(source.splitlines()), 1200)
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = node.end_lineno - node.lineno
                self.assertLessEqual(span, 120,
                                     "%s 有 %d 行" % (node.name, span))

    def test_test_file_line_budget(self):
        with open(_TEST_PATH, encoding="utf-8") as handle:
            source = handle.read()
        self.assertLessEqual(len(source.splitlines()), 1200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
