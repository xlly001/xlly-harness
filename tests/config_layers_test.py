# -*- coding: utf-8 -*-
"""``core/config_layers.py`` 契约回归（纯标准库、离线、不碰磁盘）。

运行：
    python tests/config_layers_test.py
    python -m unittest tests.config_layers_test -v

本文件不登记进 ``tests/run_quick.py``（该文件属禁改清单，由集成 owner 决定）。

覆盖的不变量
------------
- 四层优先级 ``DEFAULT < FILE < ENV < CLI`` 逐层成立，``shadowed`` 按优先级
  从低到高排列；
- ``MISSING`` / 显式 ``None`` / 空容器三态互不兼任；``treat_empty_as_missing``
  「未传」与「显式 ``False``」行为等价但留痕不同；
- ``merge`` 必填；``replace`` 整值覆盖、``deep`` 递归合并；``deep`` 下
  ``list`` / ``tuple`` 整体替换，绝不拼接；
- ``"1"`` 与 ``1`` 不会被合并成一个值，冲突双方原值都保留；
- ``a`` 与 ``a.b`` 共存、标量前缀、最长前缀规则；
- 环境键名三种映射、前缀可配、无前缀忽略；
- ``explain()`` 给全四层链路；
- 两种 ``PYTHONHASHSEED`` 下输出逐字节一致；
- 模块不 import ``os`` / ``sys`` / ``platform``，不做平台分支；
- i18n 10 语种齐全、占位符一致，辅助函数首形参叫 ``msg_key``。
"""
import ast
import dataclasses
import inspect
import json
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402

ROOT = _testpath.ROOT
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import config_layers as C  # noqa: E402
from xlly_harness.i18n import LANGS  # noqa: E402


# ── 构造辅助 ───────────────────────────────────────────────────
def _one(layer, mapping, **kw):
    return C.resolve({layer: mapping}, merge="replace", **kw)


def _all_four(value="v"):
    return {
        C.Layer.DEFAULT: {"k": value + "-default"},
        C.Layer.FILE: {"k": value + "-file"},
        C.Layer.ENV: {"k": value + "-env"},
        C.Layer.CLI: {"k": value + "-cli"},
    }


_HASHSEED_SCRIPT = r"""
import json, sys
sys.path.insert(0, %r)
from xlly_harness.core import config_layers as C
layers = {
    C.Layer.CLI: [
        {"b": 2, "a.b": {"z": 1, "y": 2}},
        {"a": {"b": 0, "c": [1, 2]}},
    ],
    C.Layer.ENV: {"a.b": {"z": 9}, "a": {"b": 5, "c": [3, 4]}},
    C.Layer.FILE: {"a": {"c": [7]}, "a.b": {"z": 7}},
    C.Layer.DEFAULT: {"a": {"d": 1}},
}
print(json.dumps(C.resolve(layers, merge="deep").to_dict(),
                 ensure_ascii=False, sort_keys=True))
"""


def _run_with_hashseed(seed):
    env = os.environ.copy()
    env["PYTHONHASHSEED"] = seed
    proc = subprocess.run(
        [sys.executable, "-c", _HASHSEED_SCRIPT % ROOT],
        cwd=ROOT, env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
    )
    if proc.returncode != 0:
        raise AssertionError("hashseed=%s 子进程失败：%s" % (seed, proc.stderr))
    return proc.stdout


# ── 优先级 ─────────────────────────────────────────────────────
class PriorityTestCase(unittest.TestCase):
    def test_full_ladder_cli_wins(self):
        result = C.resolve(_all_four(), merge="replace")
        self.assertEqual(result.get("k"), "v-cli")
        self.assertEqual(result.values["k"].source, C.Layer.CLI)

    def test_losers_ordered_low_to_high(self):
        result = C.resolve(_all_four(), merge="replace")
        shadowed = result.values["k"].shadowed
        self.assertEqual([item.layer for item in shadowed],
                         [C.Layer.DEFAULT, C.Layer.FILE, C.Layer.ENV])
        self.assertEqual([item.value for item in shadowed],
                         ["v-default", "v-file", "v-env"])

    def test_file_beats_default(self):
        result = C.resolve({
            C.Layer.DEFAULT: {"k": 1},
            C.Layer.FILE: {"k": 2},
        }, merge="replace")
        self.assertEqual(result.get("k"), 2)
        self.assertEqual(result.values["k"].source, C.Layer.FILE)

    def test_env_beats_file(self):
        result = C.resolve({
            C.Layer.FILE: {"k": 2},
            C.Layer.ENV: {"k": 3},
        }, merge="replace")
        self.assertEqual(result.get("k"), 3)
        self.assertEqual(result.values["k"].source, C.Layer.ENV)

    def test_cli_beats_env(self):
        result = C.resolve({
            C.Layer.ENV: {"k": 3},
            C.Layer.CLI: {"k": 4},
        }, merge="replace")
        self.assertEqual(result.get("k"), 4)
        self.assertEqual(result.values["k"].source, C.Layer.CLI)

    def test_source_is_enum_not_bare_string(self):
        result = _one(C.Layer.FILE, {"k": 1})
        self.assertIsInstance(result.values["k"].source, C.Layer)
        self.assertEqual(result.values["k"].source.rank, 1)

    def test_each_single_layer_resolves(self):
        for layer in C.LAYERS:
            result = _one(layer, {"only": layer.value})
            self.assertEqual(result.get("only"), layer.value)
            self.assertEqual(result.values["only"].source, layer)
            self.assertEqual(result.values["only"].shadowed, ())

    def test_absent_layers_are_absent_not_empty(self):
        result = _one(C.Layer.ENV, {"k": 1})
        trace = result.explain("k")
        self.assertEqual(len(trace.candidates), 4)
        self.assertFalse(trace.candidates[0].present)
        self.assertEqual(trace.candidates[0].outcome, C.OUTCOME_ABSENT)
        self.assertTrue(trace.candidates[2].present)
        self.assertEqual(trace.candidates[2].outcome, C.OUTCOME_WINNER)


# ── 三种「空」与开关 ───────────────────────────────────────────
class EmptyStateTestCase(unittest.TestCase):
    def test_missing_returns_sentinel(self):
        result = _one(C.Layer.FILE, {"k": 1})
        self.assertTrue(C.is_missing(result.get("nope")))
        self.assertNotIn("nope", result)
        self.assertEqual(len(result), 1)

    def test_explicit_none_is_a_value(self):
        result = _one(C.Layer.FILE, {"k": None})
        self.assertIn("k", result)
        self.assertIsNone(result.get("k"))
        self.assertEqual(result.values["k"].source, C.Layer.FILE)
        self.assertFalse(C.is_missing(result.get("k")))

    def test_empty_string_and_containers_are_valid_by_default(self):
        result = _one(C.Layer.FILE, {"s": "", "l": [], "d": {}})
        self.assertEqual(result.get("s"), "")
        self.assertEqual(result.get("l"), [])
        self.assertEqual(result.get("d"), {})
        self.assertEqual(result.values["s"].source, C.Layer.FILE)
        self.assertFalse(result.treat_empty_as_missing)

    def test_treat_empty_as_missing_true_drops_empty(self):
        result = _one(C.Layer.FILE, {"s": "", "l": [], "d": {}},
                      treat_empty_as_missing=True)
        self.assertTrue(result.treat_empty_as_missing)
        self.assertTrue(result.treat_empty_as_missing_explicit)
        self.assertEqual(len(result), 0)
        trace = result.explain("s")
        self.assertIsNone(trace.resolved)
        self.assertEqual(trace.candidates[1].outcome, C.OUTCOME_IGNORED_EMPTY)
        self.assertTrue(C.is_missing(result.get("s")))

    def test_flag_not_passed_equals_explicit_false(self):
        default_result = _one(C.Layer.FILE, {"s": "", "n": 1})
        explicit_result = _one(C.Layer.FILE, {"s": "", "n": 1},
                               treat_empty_as_missing=False)
        self.assertEqual(default_result.values, explicit_result.values)
        self.assertFalse(default_result.treat_empty_as_missing_explicit)
        self.assertTrue(explicit_result.treat_empty_as_missing_explicit)
        left = default_result.to_dict()
        right = explicit_result.to_dict()
        left.pop("treat_empty_as_missing_explicit")
        right.pop("treat_empty_as_missing_explicit")
        self.assertEqual(left, right)

    def test_none_is_not_empty_even_when_flag_on(self):
        result = _one(C.Layer.FILE, {"k": None},
                      treat_empty_as_missing=True)
        self.assertIn("k", result)
        self.assertIsNone(result.get("k"))
        self.assertEqual(result.values["k"].source, C.Layer.FILE)

    def test_all_empty_layers_return_empty_result(self):
        result = C.resolve({}, merge="replace")
        self.assertEqual(len(result), 0)
        self.assertEqual(result.issues, ())
        self.assertEqual(result.paths, ())

    def test_none_layers_accepted_as_empty(self):
        result = C.resolve(None, merge="deep")
        self.assertEqual(len(result), 0)
        self.assertEqual(result.paths, ())

    def test_only_default_layer(self):
        result = _one(C.Layer.DEFAULT, {"k": "d"})
        self.assertEqual(result.get("k"), "d")
        self.assertEqual(result.values["k"].source, C.Layer.DEFAULT)

    def test_invalid_flag_value_rejected(self):
        with self.assertRaises(C.ConfigError) as ctx:
            _one(C.Layer.FILE, {"k": 1}, treat_empty_as_missing=1)
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_FLAG)


# ── 合并模式 ───────────────────────────────────────────────────
class MergeModeTestCase(unittest.TestCase):
    def test_merge_is_required_and_keyword_only(self):
        with self.assertRaises(TypeError):
            C.resolve({})
        with self.assertRaises(TypeError):
            C.resolve({}, "replace")

    def test_invalid_merge_rejected(self):
        with self.assertRaises(C.ConfigError) as ctx:
            C.resolve({}, merge="shallow")
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_MERGE)

    def test_merge_none_is_invalid_not_omitted(self):
        # 三态必须不同：漏传 -> TypeError；None -> invalid_merge_mode；
        # 非法字符串 -> invalid_merge_mode。None 不许悄悄等同「没传」。
        with self.assertRaises(C.ConfigError) as ctx:
            C.resolve({}, merge=None)
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_MERGE)
        with self.assertRaises(TypeError):
            C.resolve({})

    def test_replace_overwrites_whole_dict(self):
        result = C.resolve({
            C.Layer.FILE: {"db": {"host": "a", "port": 1}},
            C.Layer.ENV: {"db": {"port": 2}},
        }, merge="replace")
        self.assertEqual(result.get("db"), {"port": 2})

    def test_deep_merges_dict_recursively(self):
        result = C.resolve({
            C.Layer.FILE: {"db": {"host": "a", "port": 1}},
            C.Layer.ENV: {"db": {"port": 2}},
        }, merge="deep")
        self.assertEqual(result.get("db"), {"host": "a", "port": 2})
        self.assertEqual(result.values["db"].source, C.Layer.ENV)
        self.assertEqual(result.values["db"].shadowed[0].value,
                         {"host": "a", "port": 1})

    def test_deep_list_is_replaced_not_concatenated(self):
        result = C.resolve({
            C.Layer.FILE: {"tags": [1, 2]},
            C.Layer.CLI: {"tags": [3]},
        }, merge="deep")
        self.assertEqual(result.get("tags"), [3])
        self.assertNotEqual(result.get("tags"), [1, 2, 3])

    def test_deep_tuple_is_replaced_not_concatenated(self):
        result = C.resolve({
            C.Layer.FILE: {"tags": (1, 2)},
            C.Layer.CLI: {"tags": (3,)},
        }, merge="deep")
        self.assertEqual(result.get("tags"), (3,))

    def test_deep_merge_sorts_nested_string_keys(self):
        result = C.resolve({
            C.Layer.FILE: {"db": {"z": 1, "a": 2}},
            C.Layer.CLI: {"db": {"m": 3}},
        }, merge="deep")
        self.assertEqual(list(result.get("db").keys()), ["a", "m", "z"])

    def test_deep_mixed_types_does_not_merge(self):
        result = C.resolve({
            C.Layer.FILE: {"db": {"host": "a"}},
            C.Layer.CLI: {"db": "oops"},
        }, merge="deep")
        self.assertEqual(result.get("db"), "oops")
        self.assertIsNotNone([i for i in result.issues
                              if i.code == C.ERR_TYPE_CONFLICT][0])


# ── 类型冲突 ───────────────────────────────────────────────────
class TypeConflictTestCase(unittest.TestCase):
    def test_str_one_is_not_int_one(self):
        self.assertNotEqual("1", 1)
        self.assertFalse("1" == 1)
        self.assertNotEqual(type("1"), type(1))

    def test_conflict_keeps_both_values(self):
        result = C.resolve({
            C.Layer.FILE: {"n": 1},
            C.Layer.CLI: {"n": "1"},
        }, merge="replace")
        issues = [i for i in result.issues if i.code == C.ERR_TYPE_CONFLICT]
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assertEqual(issue.path, "n")
        self.assertEqual(issue.high_layer, C.Layer.CLI)
        self.assertEqual(issue.high_value, "1")
        self.assertEqual(issue.low_layer, C.Layer.FILE)
        self.assertEqual(issue.low_value, 1)
        self.assertIsInstance(issue.high_value, str)
        self.assertIsInstance(issue.low_value, int)

    def test_conflict_winner_is_high_value_no_coercion(self):
        result = C.resolve({
            C.Layer.FILE: {"n": 1},
            C.Layer.CLI: {"n": "1"},
        }, merge="replace")
        self.assertEqual(result.get("n"), "1")
        self.assertIs(type(result.get("n")), str)
        self.assertEqual(result.values["n"].source, C.Layer.CLI)

    def test_bool_and_int_conflict(self):
        result = C.resolve({
            C.Layer.FILE: {"n": 1},
            C.Layer.CLI: {"n": True},
        }, merge="replace")
        codes = [i.code for i in result.issues]
        self.assertIn(C.ERR_TYPE_CONFLICT, codes)
        self.assertIs(type(result.get("n")), bool)

    def test_none_high_does_not_conflict(self):
        result = C.resolve({
            C.Layer.FILE: {"n": 1},
            C.Layer.CLI: {"n": None},
        }, merge="replace")
        self.assertEqual(result.issues, ())
        self.assertIsNone(result.get("n"))
        self.assertEqual(result.values["n"].shadowed[0].value, 1)

    def test_none_low_does_not_conflict(self):
        result = C.resolve({
            C.Layer.FILE: {"n": None},
            C.Layer.CLI: {"n": 1},
        }, merge="replace")
        self.assertEqual(result.issues, ())
        self.assertEqual(result.get("n"), 1)
        self.assertIsNone(result.values["n"].shadowed[0].value)


# ── 类型族边界对 ───────────────────────────────────────────────
class TypeFamilyTestCase(unittest.TestCase):
    """六组边界对：值、source、双方原值是否可回取，逐条钉死。"""

    def _pair(self, high, low):
        return C.resolve({
            C.Layer.FILE: {"v": low},
            C.Layer.CLI: {"v": high},
        }, merge="replace")

    def test_family_table_is_explicit(self):
        self.assertEqual(C.TYPE_FAMILIES["number"], ("int", "float"))
        self.assertEqual(C.TYPE_FAMILIES["bool"], ("bool",))
        self.assertNotIn("bool", C.TYPE_FAMILIES["number"])
        self.assertEqual(C.TYPE_FAMILIES["list"], ("list",))
        self.assertEqual(C.TYPE_FAMILIES["tuple"], ("tuple",))
        self.assertNotEqual(C.TYPE_FAMILIES["list"], C.TYPE_FAMILIES["tuple"])
        # 与 list/tuple 同一条原则：可变性优先于表示形态，bytes 与
        # bytearray 也必须异族（一个可原地改且不可哈希，一个全都相反）。
        self.assertEqual(C.TYPE_FAMILIES["bytes"], ("bytes",))
        self.assertEqual(C.TYPE_FAMILIES["bytearray"], ("bytearray",))
        self.assertNotEqual(C.TYPE_FAMILIES["bytes"],
                            C.TYPE_FAMILIES["bytearray"])
        self.assertEqual(C.TYPE_FAMILIES["none"], ("none",))

    def test_true_vs_one_conflicts_and_keeps_both(self):
        result = self._pair(True, 1)
        self.assertEqual(result.get("v"), True)
        self.assertIs(result.get("v"), True)
        self.assertIs(type(result.get("v")), bool)
        self.assertEqual(result.values["v"].source, C.Layer.CLI)
        issue = [i for i in result.issues if i.code == C.ERR_TYPE_CONFLICT][0]
        self.assertIs(issue.high_value, True)
        self.assertEqual(issue.low_value, 1)
        self.assertIs(type(issue.low_value), int)
        self.assertEqual(result.values["v"].shadowed[0].value, 1)

    def test_false_vs_zero_conflicts_and_keeps_both(self):
        result = self._pair(False, 0)
        self.assertIs(result.get("v"), False)
        self.assertIs(type(result.get("v")), bool)
        self.assertEqual(result.values["v"].source, C.Layer.CLI)
        issue = [i for i in result.issues if i.code == C.ERR_TYPE_CONFLICT][0]
        self.assertIs(issue.high_value, False)
        self.assertIs(type(issue.low_value), int)
        self.assertEqual(issue.low_value, 0)
        self.assertEqual(result.values["v"].shadowed[0].value, 0)

    def test_int_vs_float_same_family_no_conflict_high_original_kept(self):
        result = self._pair(1.5, 1)
        self.assertEqual(result.issues, ())
        self.assertEqual(result.get("v"), 1.5)
        self.assertIs(type(result.get("v")), float)
        self.assertEqual(result.values["v"].source, C.Layer.CLI)
        self.assertEqual(result.values["v"].shadowed[0].value, 1)
        self.assertIs(type(result.values["v"].shadowed[0].value), int)
        reverse = self._pair(5, 5.0)
        self.assertEqual(reverse.issues, ())
        self.assertEqual(reverse.get("v"), 5)
        self.assertIs(type(reverse.get("v")), int)
        self.assertEqual(reverse.values["v"].shadowed[0].value, 5.0)
        self.assertIs(type(reverse.values["v"].shadowed[0].value), float)

    def test_tuple_vs_list_conflicts(self):
        result = self._pair((), [])
        self.assertEqual(result.get("v"), ())
        self.assertIs(type(result.get("v")), tuple)
        self.assertEqual(result.values["v"].source, C.Layer.CLI)
        issue = [i for i in result.issues if i.code == C.ERR_TYPE_CONFLICT][0]
        self.assertIs(type(issue.high_value), tuple)
        self.assertIs(type(issue.low_value), list)
        self.assertEqual(result.values["v"].shadowed[0].value, [])

    def test_bytes_vs_bytearray_conflicts(self):
        result = self._pair(b"x", bytearray(b"x"))
        self.assertEqual(result.get("v"), b"x")
        self.assertIs(type(result.get("v")), bytes)
        self.assertEqual(result.values["v"].source, C.Layer.CLI)
        issue = [i for i in result.issues if i.code == C.ERR_TYPE_CONFLICT][0]
        self.assertIs(type(issue.high_value), bytes)
        self.assertIs(type(issue.low_value), bytearray)
        self.assertEqual(bytes(result.values["v"].shadowed[0].value), b"x")
        self.assertIs(type(result.values["v"].shadowed[0].value), bytearray)

    def test_empty_dict_vs_empty_list_conflicts(self):
        result = self._pair({}, [])
        self.assertEqual(result.get("v"), {})
        self.assertIs(type(result.get("v")), dict)
        self.assertEqual(result.values["v"].source, C.Layer.CLI)
        issue = [i for i in result.issues if i.code == C.ERR_TYPE_CONFLICT][0]
        self.assertIs(type(issue.high_value), dict)
        self.assertIs(type(issue.low_value), list)
        self.assertEqual(result.values["v"].shadowed[0].value, [])

    def test_none_vs_str_is_explicit_clear_not_conflict(self):
        result = self._pair(None, "x")
        self.assertEqual(result.issues, ())
        self.assertIsNone(result.get("v"))
        self.assertEqual(result.values["v"].source, C.Layer.CLI)
        self.assertEqual(result.values["v"].shadowed[0].value, "x")
        self.assertEqual(len(result.values["v"].shadowed), 1)


# ── 键路径规则 ─────────────────────────────────────────────────
class PathRuleTestCase(unittest.TestCase):
    def test_dotted_paths_resolve_independently(self):
        result = _one(C.Layer.FILE, {"a.b": 1, "a.c": 2})
        self.assertEqual(result.get("a.b"), 1)
        self.assertEqual(result.get("a.c"), 2)
        self.assertEqual(result.paths, ("a.b", "a.c"))

    def test_ancestor_dict_is_not_dropped(self):
        result = C.resolve({
            C.Layer.FILE: {"a": {"b": 1, "c": 2}},
            C.Layer.CLI: {"a.b": 9},
        }, merge="replace")
        self.assertEqual(result.get("a"), {"b": 1, "c": 2})
        self.assertEqual(result.get("a.b"), 9)
        ancestors = [item for item in result.values["a.b"].shadowed
                     if item.relation == C.RELATION_ANCESTOR]
        self.assertEqual(len(ancestors), 1)
        self.assertEqual(ancestors[0].path, "a")
        self.assertEqual(ancestors[0].layer, C.Layer.FILE)
        self.assertEqual(ancestors[0].value, {"b": 1, "c": 2})
        self.assertEqual([i for i in result.issues
                          if i.code == C.ERR_SCALAR_AS_MAPPING], [])

    def test_scalar_prefix_reports_scalar_as_mapping(self):
        result = C.resolve({
            C.Layer.FILE: {"a": 5},
            C.Layer.CLI: {"a.b": 1},
        }, merge="replace")
        issues = [i for i in result.issues
                  if i.code == C.ERR_SCALAR_AS_MAPPING]
        self.assertEqual(len(issues), 1)
        issue = issues[0]
        self.assertEqual(issue.path, "a.b")
        self.assertEqual(issue.params["blocking_path"], "a")
        self.assertEqual(issue.high_value, 1)
        self.assertEqual(issue.low_value, 5)
        self.assertEqual(result.get("a"), 5)
        self.assertEqual(result.get("a.b"), 1)

    def test_longest_prefix_wins_for_annotation(self):
        result = C.resolve({
            C.Layer.FILE: {"a": {"x": 1}, "a.b": {"y": 2}, "a.b.c": 3},
        }, merge="replace")
        ancestors = [item for item in result.values["a.b.c"].shadowed
                     if item.relation == C.RELATION_ANCESTOR]
        self.assertEqual(len(ancestors), 1)
        self.assertEqual(ancestors[0].path, "a.b")

    def test_invalid_paths_rejected(self):
        for bad in ("", ".a", "a.", "a..b", " a"):
            with self.assertRaises(C.ConfigError) as ctx:
                _one(C.Layer.FILE, {bad: 1})
            self.assertEqual(ctx.exception.code, C.ERR_INVALID_KEY)

    def test_non_string_key_rejected(self):
        with self.assertRaises(C.ConfigError) as ctx:
            _one(C.Layer.FILE, {1: "x"})
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_KEY)


# ── 环境层映射 ─────────────────────────────────────────────────
class EnvMappingTestCase(unittest.TestCase):
    def test_single_underscore_becomes_dot(self):
        self.assertEqual(C.env_to_path("XLLY_FOO_BAR"), "foo.bar")

    def test_double_underscore_becomes_literal_underscore(self):
        self.assertEqual(C.env_to_path("XLLY_A__B"), "a_b")

    def test_without_prefix_is_ignored_by_layer(self):
        mapped = C.env_layer({"OTHER_FOO": "x", "XLLY_FOO": "y"})
        self.assertEqual(mapped, {"foo": "y"})

    def test_without_prefix_raises_in_env_to_path(self):
        with self.assertRaises(C.ConfigError) as ctx:
            C.env_to_path("OTHER_FOO")
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_ENV_NAME)

    def test_prefix_is_configurable(self):
        self.assertEqual(C.env_to_path("APP_FOO_BAR", prefix="APP_"), "foo.bar")
        self.assertEqual(C.env_layer({"APP_FOO": "1"}, prefix="APP_"),
                         {"foo": "1"})

    def test_name_is_lowercased(self):
        self.assertEqual(C.env_to_path("XLLY_Foo_Bar"), "foo.bar")

    def test_empty_remainder_rejected(self):
        with self.assertRaises(C.ConfigError) as ctx:
            C.env_to_path("XLLY_")
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_ENV_NAME)

    def test_empty_segment_rejected(self):
        for name in ("XLLY__A", "XLLY_A_"):
            with self.assertRaises(C.ConfigError):
                C.env_to_path(name)

    def test_layer_output_is_sorted(self):
        mapped = C.env_layer({"XLLY_Z": "1", "XLLY_A": "2"})
        self.assertEqual(list(mapped), ["a", "z"])

    def test_duplicate_mapped_path_rejected(self):
        with self.assertRaises(C.ConfigError) as ctx:
            C.env_layer({"XLLY_AB_C": "1", "XLLY_Ab_C": "2"})
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_ENV_NAME)

    def test_env_layer_feeds_resolve(self):
        result = C.resolve({
            C.Layer.FILE: {"db.port": 1},
            C.Layer.ENV: C.env_layer({"XLLY_DB_PORT": "2"}),
        }, merge="replace")
        self.assertEqual(result.get("db.port"), "2")
        self.assertIn(C.ERR_TYPE_CONFLICT, [i.code for i in result.issues])


# ── explain ────────────────────────────────────────────────────
class ExplainTestCase(unittest.TestCase):
    def test_chain_covers_all_four_layers(self):
        result = C.resolve(_all_four(), merge="replace")
        trace = result.explain("k")
        self.assertEqual([c.layer for c in trace.candidates], list(C.LAYERS))
        self.assertEqual([c.outcome for c in trace.candidates], [
            C.OUTCOME_SHADOWED,
            C.OUTCOME_SHADOWED,
            C.OUTCOME_SHADOWED,
            C.OUTCOME_WINNER,
        ])
        self.assertEqual(trace.winner, C.Layer.CLI)

    def test_explain_unknown_path_all_absent(self):
        result = C.resolve({}, merge="replace")
        trace = result.explain("nope")
        self.assertIsNone(trace.resolved)
        self.assertEqual(len(trace.candidates), 4)
        self.assertEqual({c.outcome for c in trace.candidates},
                         {C.OUTCOME_ABSENT})
        self.assertEqual(len(trace.issues), 1)
        self.assertEqual(trace.issues[0].code, C.ERR_KEY_MISSING)
        self.assertEqual(trace.issues[0].params["path"], "nope")
        # explain 是查询，不把「查了不存在的键」写进全局 issues。
        self.assertEqual(result.issues, ())

    def test_explain_matches_resolved_value(self):
        result = C.resolve({
            C.Layer.FILE: {"a": 1},
            C.Layer.CLI: {"a": 2},
        }, merge="replace")
        trace = result.explain("a")
        self.assertEqual(trace.resolved, result.values["a"])
        self.assertEqual(trace.resolved.value, 2)
        self.assertEqual(trace.resolved.shadowed[0].value, 1)

    def test_explain_marks_ignored_empty(self):
        result = _one(C.Layer.FILE, {"s": ""}, treat_empty_as_missing=True)
        trace = result.explain("s")
        self.assertEqual(trace.candidates[1].outcome,
                         C.OUTCOME_IGNORED_EMPTY)
        self.assertTrue(trace.candidates[1].present)

    def test_explain_carries_path_issues(self):
        result = C.resolve({
            C.Layer.FILE: {"n": 1},
            C.Layer.CLI: {"n": "1"},
        }, merge="replace")
        trace = result.explain("n")
        self.assertEqual(len(trace.issues), 1)
        self.assertEqual(trace.issues[0].code, C.ERR_TYPE_CONFLICT)


# ── 确定性 ─────────────────────────────────────────────────────
class DeterminismTestCase(unittest.TestCase):
    def test_entries_sorted_by_path(self):
        result = _one(C.Layer.FILE, {"z": 1, "a": 2, "m": 3})
        self.assertEqual(result.paths, ("a", "m", "z"))
        self.assertEqual(list(result.values), ["a", "m", "z"])
        self.assertEqual(list(result.to_dict()["entries"]), ["a", "m", "z"])

    def test_shadowed_order_stable_across_hashseeds(self):
        first = _run_with_hashseed("0")
        second = _run_with_hashseed("12345")
        self.assertEqual(first, second)

    def test_output_is_json_serializable(self):
        result = C.resolve(_all_four(), merge="replace")
        text = json.dumps(result.to_dict(), ensure_ascii=False, sort_keys=True)
        self.assertIn("v-cli", text)

    def test_issue_order_is_stable(self):
        result = C.resolve({
            C.Layer.FILE: {"b": 1, "a": 1},
            C.Layer.CLI: {"b": "1", "a": "1"},
        }, merge="replace")
        self.assertEqual([issue.path for issue in result.issues], ["a", "b"])


# ── 同层多份 / 入参校验 ────────────────────────────────────────
class LayersInputTestCase(unittest.TestCase):
    def test_layer_accepts_string_names(self):
        result = C.resolve({"file": {"k": 1}, "cli": {"k": 2}},
                           merge="replace")
        self.assertEqual(result.get("k"), 2)
        self.assertEqual(result.values["k"].source, C.Layer.CLI)

    def test_unknown_layer_rejected(self):
        with self.assertRaises(C.ConfigError) as ctx:
            C.resolve({"bogus": {"k": 1}}, merge="replace")
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_LAYER)

    def test_duplicate_layer_alias_rejected(self):
        with self.assertRaises(C.ConfigError) as ctx:
            C.resolve({"file": {"k": 1}, " file": {"k": 2}}, merge="replace")
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_LAYER)

    def test_non_mapping_layer_rejected(self):
        with self.assertRaises(C.ConfigError) as ctx:
            C.resolve({C.Layer.FILE: "nope"}, merge="replace")
        self.assertEqual(ctx.exception.code, C.ERR_INVALID_LAYER)

    def test_two_dicts_in_one_layer_last_wins(self):
        result = C.resolve({
            C.Layer.FILE: [{"a": {"x": 1, "y": 2}}, {"a": {"x": 3}}],
        }, merge="replace")
        self.assertEqual(result.get("a"), {"x": 3})
        self.assertEqual(len(result.values["a"].shadowed), 1)
        self.assertEqual(result.values["a"].shadowed[0].layer, C.Layer.FILE)

    def test_two_dicts_in_one_layer_deep_merge(self):
        result = C.resolve({
            C.Layer.FILE: [{"a": {"x": 1, "y": 2}}, {"a": {"x": 3}}],
        }, merge="deep")
        self.assertEqual(result.get("a"), {"x": 3, "y": 2})

    def test_two_dicts_in_one_layer_keep_order_in_chain(self):
        result = C.resolve({
            C.Layer.FILE: [{"a": 1}, {"a": 2}],
        }, merge="replace")
        trace = result.explain("a")
        file_candidates = [c for c in trace.candidates
                           if c.layer == C.Layer.FILE]
        self.assertEqual([c.value for c in file_candidates], [1, 2])
        self.assertEqual(trace.candidates.index(file_candidates[0]) + 1,
                         trace.candidates.index(file_candidates[1]))

    def test_none_layer_value_is_empty(self):
        result = C.resolve({C.Layer.FILE: None, C.Layer.CLI: {"k": 1}},
                           merge="replace")
        self.assertEqual(result.get("k"), 1)


# ── 类型化读取与不可变 ─────────────────────────────────────────
class TypedAccessTestCase(unittest.TestCase):
    def test_get_int_accepts_true_int(self):
        result = _one(C.Layer.FILE, {"n": 7})
        self.assertEqual(result.get_int("n"), 7)

    def test_get_int_rejects_bool(self):
        result = _one(C.Layer.FILE, {"n": True})
        with self.assertRaises(C.ConfigError) as ctx:
            result.get_int("n")
        self.assertEqual(ctx.exception.code, C.ERR_EXPECTED_INT)

    def test_get_int_rejects_string(self):
        result = _one(C.Layer.FILE, {"n": "1"})
        with self.assertRaises(C.ConfigError) as ctx:
            result.get_int("n")
        self.assertEqual(ctx.exception.code, C.ERR_EXPECTED_INT)

    def test_get_int_float_winner_raises_and_reports_actual_type(self):
        """FILE 5 (int) + CLI 5.0 (float)：合并期同族不冲突，读取期必须报错。

        同族只影响冲突判定，不承诺类型化读取成功；报错要自带实际类型，
        否则调用方只能回查四层配置。
        """
        result = C.resolve({
            C.Layer.FILE: {"n": 5},
            C.Layer.CLI: {"n": 5.0},
        }, merge="replace")
        self.assertEqual(result.issues, ())
        self.assertEqual(result.get("n"), 5.0)
        self.assertIs(type(result.get("n")), float)
        with self.assertRaises(C.ConfigError) as ctx:
            result.get_int("n")
        self.assertEqual(ctx.exception.code, C.ERR_EXPECTED_INT)
        self.assertEqual(ctx.exception.params["path"], "n")
        self.assertEqual(ctx.exception.params["actual_type"], "float")
        self.assertEqual(ctx.exception.message_key,
                         "core.config_layers.issue.expected_int")
        self.assertEqual(
            result.values["n"].shadowed[0].value, 5)
        self.assertIs(type(result.values["n"].shadowed[0].value), int)

    def test_get_int_succeeds_when_int_winner(self):
        """FILE 5.0 + CLI 5：同一份语义配置，int 赢时读取成功且值是 int。"""
        result = C.resolve({
            C.Layer.FILE: {"n": 5.0},
            C.Layer.CLI: {"n": 5},
        }, merge="replace")
        self.assertEqual(result.issues, ())
        self.assertEqual(result.get_int("n"), 5)
        self.assertIs(type(result.get_int("n")), int)
        self.assertEqual(result.values["n"].shadowed[0].value, 5.0)
        self.assertIs(type(result.values["n"].shadowed[0].value), float)

    def test_get_int_rejects_non_integral_float_too(self):
        """不因为 is_integer() 而放行：5.0 与 5.7 一律 expected_int。"""
        result = _one(C.Layer.FILE, {"n": 5.7})
        with self.assertRaises(C.ConfigError) as ctx:
            result.get_int("n")
        self.assertEqual(ctx.exception.code, C.ERR_EXPECTED_INT)
        self.assertEqual(ctx.exception.params["actual_type"], "float")

    def test_get_int_missing_raises(self):
        result = _one(C.Layer.FILE, {"n": 1})
        with self.assertRaises(C.ConfigError) as ctx:
            result.get_int("absent")
        self.assertEqual(ctx.exception.code, C.ERR_KEY_MISSING)

    def test_get_int_uses_default_when_missing(self):
        result = _one(C.Layer.FILE, {"n": 1})
        self.assertEqual(result.get_int("absent", 42), 42)

    def test_resolution_is_frozen(self):
        result = _one(C.Layer.FILE, {"n": 1})
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.merge = "deep"
        with self.assertRaises(dataclasses.FrozenInstanceError):
            result.values["n"].value = 2


# ── 国际化与规模契约 ───────────────────────────────────────────
class I18nAndSizeTestCase(unittest.TestCase):
    def test_ten_languages_present(self):
        for message_key, table in C.I18N_ENTRIES.items():
            self.assertEqual(set(table), set(C.I18N_LANGS), message_key)
            self.assertEqual(len(table), 10, message_key)

    def test_langs_match_project_i18n(self):
        self.assertEqual(tuple(C.I18N_LANGS), tuple(LANGS))

    def test_placeholders_match_across_languages(self):
        pattern = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
        for message_key, table in C.I18N_ENTRIES.items():
            expected = set(pattern.findall(table["zh"]))
            for lang, template in table.items():
                self.assertEqual(set(pattern.findall(template)), expected,
                                 "%s/%s" % (message_key, lang))

    def test_every_error_code_has_message_key(self):
        for code, message_key in C._MESSAGE_KEYS.items():
            self.assertIn(message_key, C.I18N_ENTRIES, code)
        self.assertEqual(set(C._MESSAGE_KEYS),
                         {C.ERR_TYPE_CONFLICT, C.ERR_SCALAR_AS_MAPPING,
                          C.ERR_INVALID_LAYER, C.ERR_INVALID_KEY,
                          C.ERR_INVALID_MERGE, C.ERR_INVALID_FLAG,
                          C.ERR_INVALID_ENV_NAME, C.ERR_EXPECTED_INT,
                          C.ERR_KEY_MISSING})

    def test_helper_first_parameter_is_msg_key(self):
        params = list(inspect.signature(C.format_message).parameters)
        self.assertEqual(params[0], "msg_key")
        self.assertNotEqual(params[0], "key")

    def test_format_message_accepts_key_kwarg(self):
        text = C.format_message(
            "core.config_layers.issue.key_missing",
            path="server.port", key="should-not-collide")
        self.assertIn("server.port", text)

    def test_format_message_renders_all_languages(self):
        for lang in C.I18N_LANGS:
            text = C.format_message(
                "core.config_layers.issue.type_conflict", lang=lang,
                path="n", high_layer="cli", high_type="str",
                low_layer="file", low_type="int")
            self.assertIn("n", text)

    def test_format_message_rejects_unknown_key(self):
        with self.assertRaises(KeyError):
            C.format_message("no.such.key")
        with self.assertRaises(KeyError):
            C.format_message("core.config_layers.issue.key_missing",
                             lang="xx", path="a")

    def test_format_message_missing_placeholder_raises(self):
        with self.assertRaises(KeyError):
            C.format_message("core.config_layers.issue.type_conflict",
                             path="n")

    def test_module_has_no_os_or_platform_imports(self):
        with open(os.path.abspath(C.__file__), encoding="utf-8") as handle:
            source = handle.read()
        tree = ast.parse(source)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertTrue(imported <= {"__future__", "dataclasses", "enum",
                                     "typing"}, imported)
        touched = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Name)
                    and node.value.id in ("os", "sys", "platform")):
                touched.add(node.value.id + "." + node.attr)
        self.assertEqual(touched, set())

    def test_functions_stay_within_line_budget(self):
        with open(os.path.abspath(C.__file__), encoding="utf-8") as handle:
            source = handle.read()
        self.assertLessEqual(len(source.splitlines()), 1200)
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = node.end_lineno - node.lineno
                self.assertLessEqual(span, 120, node.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
