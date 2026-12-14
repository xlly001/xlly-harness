# -*- coding: utf-8 -*-
"""capability_matrix 回归：四态判定 / 两种「没有」/ 未知策略 / 排序确定性 / 无浮点。

运行：
    python -m unittest tests.capability_matrix_test -v
    python tests/capability_matrix_test.py
    python -O -m unittest tests.capability_matrix_test -v     # 复核没有裸 assert

覆盖：
  · ``EXACT`` / ``DEGRADED`` / ``IMPOSSIBLE`` / ``UNKNOWN`` 各至少两条；
  · ``None``（未声明）与 ``frozenset()``（确定没有）导出相反结论；
  · ``unknown_policy`` 必填（缺参 TypeError）、非法值 ValueError、三态各一条；
  · ``IMPOSSIBLE`` 候选照样返回，且能被 ``feasible()`` 过滤；
  · 空需求对任何设备都是 ``EXACT``（含全部维度为 ``None`` 的设备）、空设备列表
    返回空列表；
  · 排序键 ``(-score, len(missing), device_id)`` 与入参顺序无关；两次调用相等、
    两个 ``PYTHONHASHSEED`` 子进程在「输入顺序打乱」后输出逐字节一致；
  · 评分是整数且源码里没有 ``round()`` / 浮点常量（AST 扫 ``Call`` 与 ``Constant``，
    不用字符串搜索）；
  · 词条块 10 语种齐全、占位符跨语种一致、渲染入口首参不叫 ``key``。

纯离线：模块本身不做 I/O，测试只写 ``XLLY_DATA`` 隔离根（供 i18n 兜底路径使用）。
"""
import ast
import atexit
import inspect
import json
import os
import shutil
import string
import subprocess
import sys
import tempfile
import textwrap
import unittest

# 数据根隔离：模块不写盘，但 i18n 兜底路径可能读配置，统一指向临时根。
_TMP = tempfile.mkdtemp(prefix="xlly-capmatrix-")
atexit.register(shutil.rmtree, _TMP, True)
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_LANG"] = "zh"

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _testpath import ROOT  # noqa: E402

from xlly_harness.core import capability_matrix as CM  # noqa: E402

LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")


def dev(device_id, exact=None, degraded=None, label=""):
    """构建设备声明的简写；``None`` 与 ``frozenset()`` 原样透传。"""
    return CM.Device(device_id, exact, degraded, label)


def matches(candidates):
    """候选的 ``match`` 序列，便于整体断言顺序。"""
    return [one.match for one in candidates]


def _source():
    """读本模块源码（只用于 AST 检查，不做字符串搜索）。"""
    with open(CM.__file__, "r", encoding="utf-8") as handle:
        return handle.read()


class NormalizationTest(unittest.TestCase):
    """输入归一：字符串不拆字符、None 不收敛成空集、脏类型显式报错。"""

    def test_bare_string_is_one_tag(self):
        one = dev("d", "camera", "")
        self.assertEqual(one.capabilities, frozenset({"camera"}))
        self.assertNotIn("c", one.capabilities)
        self.assertIsInstance(one.capabilities, frozenset)

    def test_none_stays_none(self):
        one = dev("d", None, None)
        self.assertIsNone(one.capabilities)
        self.assertIsNone(one.degraded)
        self.assertFalse(one.declared)

    def test_empty_set_is_not_none(self):
        one = dev("d", frozenset(), frozenset())
        self.assertIsNotNone(one.capabilities)
        self.assertEqual(len(one.capabilities), 0)
        self.assertNotEqual(one.capabilities, None)
        self.assertTrue(one.declared)

    def test_whitespace_and_duplicates_collapse(self):
        one = dev("d", [" gpu ", "gpu", "net"])
        self.assertEqual(one.capabilities, frozenset({"gpu", "net"}))
        self.assertEqual(len(one.capabilities), 2)

    def test_non_string_element_rejected(self):
        self.assertRaises(TypeError, dev, "d", [1])

    def test_need_none_rejected(self):
        self.assertRaises(TypeError, CM.evaluate, dev("d"), None,
                          unknown_policy=CM.POLICY_ASK)

    def test_device_not_device_rejected(self):
        self.assertRaises(TypeError, CM.evaluate, {"device_id": "x"},
                          frozenset({"a"}), unknown_policy=CM.POLICY_ASK)


class ExactMatchTest(unittest.TestCase):
    """``MATCH_EXACT``：全部精确满足；空需求也走这条。"""

    def test_all_satisfied(self):
        one = CM.evaluate(dev("pc", {"net", "gpu"}, frozenset()),
                          frozenset({"net", "gpu"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_EXACT)
        self.assertEqual(one.reason_code, CM.REASON_ALL_SATISFIED)
        self.assertEqual(one.missing, ())
        self.assertEqual(one.degraded, ())
        self.assertEqual(one.unknown, ())
        self.assertTrue(one.feasible)
        self.assertEqual(one.score, 2 * CM.SCORE_EXACT_HIT)

    def test_empty_need_is_exact_for_every_device(self):
        devices = [
            dev("declared", {"gpu"}, frozenset()),
            dev("empty", frozenset(), frozenset()),
            dev("unknown", None, None),
        ]
        got = CM.select(devices, frozenset(), unknown_policy=CM.POLICY_ASK)
        self.assertEqual(matches(got), [CM.MATCH_EXACT] * 3)
        for one in got:
            self.assertEqual(one.reason_code, CM.REASON_NO_REQUIREMENTS)
            self.assertEqual(one.missing, ())
            self.assertEqual(one.degraded, ())
            self.assertEqual(one.unknown, ())
            self.assertEqual(one.score, 0)

    def test_empty_need_all_none_device_is_still_exact(self):
        """契约边界：空需求下「任一维度 None → 未知」不得触发。

        「不知道 ≠ 不可以」的反例边界：没有需求时，「不知道有没有」不构成缺口，
        因此 ``None`` / ``None`` 的设备必须判 ``EXACT``，不能被未知规则拦下。
        """
        one = CM.evaluate(dev("void", None, None), frozenset(),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_EXACT)
        self.assertEqual(one.reason_code, CM.REASON_NO_REQUIREMENTS)
        self.assertTrue(one.feasible)
        self.assertEqual(one.unknown, ())
        self.assertEqual(one.missing, ())
        self.assertEqual(one.degraded, ())
        self.assertEqual(one.score, 0)

    def test_exact_beats_degraded_overlap(self):
        one = CM.evaluate(dev("pc", {"gpu"}, {"gpu"}), frozenset({"gpu"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_EXACT)
        self.assertEqual(one.degraded, ())

    def test_empty_need_rule_is_in_docstring(self):
        self.assertIn("frozenset()", CM.select.__doc__)
        self.assertIn("MATCH_EXACT", CM.select.__doc__)


class DegradedMatchTest(unittest.TestCase):
    """``MATCH_DEGRADED``：能做但降级，降级项逐条列名。"""

    def test_single_degraded_item(self):
        one = CM.evaluate(dev("phone", {"net"}, {"gpu"}),
                          frozenset({"net", "gpu"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_DEGRADED)
        self.assertEqual(one.degraded, ("gpu",))
        self.assertEqual(one.missing, ())
        self.assertTrue(one.feasible)
        self.assertEqual(one.reason_code, CM.REASON_DEGRADED)

    def test_multiple_degraded_items_sorted(self):
        one = CM.evaluate(dev("phone", frozenset(), {"z", "a"}),
                          frozenset({"z", "a"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_DEGRADED)
        self.assertEqual(one.degraded, ("a", "z"))

    def test_degraded_is_not_exact(self):
        one = CM.evaluate(dev("phone", frozenset(), {"gpu"}), frozenset({"gpu"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertNotEqual(one.match, CM.MATCH_EXACT)


class ImpossibleMatchTest(unittest.TestCase):
    """``MATCH_IMPOSSIBLE``：缺硬能力；显式空集等于「确定没有」。"""

    def test_missing_one(self):
        one = CM.evaluate(dev("cloud", {"net"}, frozenset()),
                          frozenset({"net", "camera"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_IMPOSSIBLE)
        self.assertEqual(one.missing, ("camera",))
        self.assertEqual(one.reason_code, CM.REASON_MISSING)
        self.assertFalse(one.feasible)

    def test_declared_empty_is_definitely_none(self):
        one = CM.evaluate(dev("cloud", frozenset(), frozenset()),
                          frozenset({"camera"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_IMPOSSIBLE)
        self.assertEqual(one.missing, ("camera",))
        self.assertNotEqual(one.match, CM.MATCH_UNKNOWN)

    def test_contrast_none_versus_empty_set(self):
        declared = CM.evaluate(dev("declared", frozenset(), frozenset()),
                               frozenset({"camera"}),
                               unknown_policy=CM.POLICY_ASK)
        undeclared = CM.evaluate(dev("undeclared", None, None),
                                 frozenset({"camera"}),
                                 unknown_policy=CM.POLICY_ASK)
        self.assertEqual(declared.match, CM.MATCH_IMPOSSIBLE)
        self.assertEqual(undeclared.match, CM.MATCH_UNKNOWN)
        self.assertNotEqual(declared.match, undeclared.match)


class UnknownPolicyTest(unittest.TestCase):
    """未知项收口：必填、非法值报错、deny/ask/allow 三态。"""

    def test_policy_is_required(self):
        self.assertRaises(TypeError, CM.evaluate, dev("lab"), frozenset({"camera"}))
        self.assertRaises(TypeError, CM.select, [dev("lab")], frozenset({"camera"}))

    def test_invalid_policy_rejected(self):
        self.assertRaises(ValueError, CM.evaluate, dev("lab"),
                          frozenset({"camera"}), unknown_policy="maybe")
        self.assertRaises(ValueError, CM.select, [], frozenset(),
                          unknown_policy="maybe")

    def test_policy_truth_table_on_unknown_device(self):
        """同一输入 × 三策略的真值表：三个不同状态，一个不少。

        输入：``Device("lab", None, None)`` × need ``{"net", "gpu"}``。
        三策略分别落 ``IMPOSSIBLE`` / ``UNKNOWN`` / ``DEGRADED``，不存在两态合并。
        """
        device = dev("lab", None, None)
        need = frozenset({"net", "gpu"})
        table = {policy: CM.evaluate(device, need, unknown_policy=policy)
                 for policy in CM.UNKNOWN_POLICIES}
        self.assertEqual(table[CM.POLICY_DENY].match, CM.MATCH_IMPOSSIBLE)
        self.assertEqual(table[CM.POLICY_ASK].match, CM.MATCH_UNKNOWN)
        self.assertEqual(table[CM.POLICY_ALLOW].match, CM.MATCH_DEGRADED)
        self.assertEqual(len({one.match for one in table.values()}), 3)
        self.assertEqual(table[CM.POLICY_DENY].reason_code,
                         CM.REASON_UNKNOWN_DENIED)
        self.assertEqual(table[CM.POLICY_ASK].reason_code, CM.REASON_UNKNOWN)
        self.assertEqual(table[CM.POLICY_ALLOW].reason_code,
                         CM.REASON_UNKNOWN_ALLOWED)
        self.assertEqual(table[CM.POLICY_DENY].missing, ("gpu", "net"))
        self.assertEqual(table[CM.POLICY_ASK].missing, ())
        self.assertEqual(table[CM.POLICY_ALLOW].missing, ())
        for one in table.values():
            self.assertEqual(one.unknown, ("gpu", "net"))
        self.assertEqual(table[CM.POLICY_DENY].score, -2 * CM.SCORE_MISSING)
        self.assertEqual(table[CM.POLICY_ASK].score, 0)
        self.assertEqual(table[CM.POLICY_ALLOW].score,
                         2 * CM.SCORE_DEGRADED_HIT)

    def test_policy_is_inert_without_unknown_items(self):
        """没有未知项时三策略同态——策略只管辖「不知道」，不重判已知项。"""
        cases = (
            (dev("pc", {"net"}, frozenset()), CM.MATCH_EXACT),
            (dev("bp", frozenset(), frozenset()), CM.MATCH_IMPOSSIBLE),
            (dev("slow", frozenset(), {"net"}), CM.MATCH_DEGRADED),
        )
        for device, expected in cases:
            got = set()
            for policy in CM.UNKNOWN_POLICIES:
                got.add(CM.evaluate(device, frozenset({"net"}),
                                    unknown_policy=policy).match)
            self.assertEqual(got, {expected}, msg=device.device_id)

    def test_deny(self):
        one = CM.evaluate(dev("lab", None, None), frozenset({"camera"}),
                          unknown_policy=CM.POLICY_DENY)
        self.assertEqual(one.match, CM.MATCH_IMPOSSIBLE)
        self.assertEqual(one.missing, ("camera",))
        self.assertEqual(one.unknown, ("camera",))
        self.assertEqual(one.reason_code, CM.REASON_UNKNOWN_DENIED)
        self.assertFalse(one.feasible)

    def test_ask(self):
        one = CM.evaluate(dev("lab", None, None), frozenset({"camera"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_UNKNOWN)
        self.assertEqual(one.unknown, ("camera",))
        self.assertEqual(one.missing, ())
        self.assertEqual(one.reason_code, CM.REASON_UNKNOWN)
        self.assertFalse(one.feasible)

    def test_allow(self):
        one = CM.evaluate(dev("lab", None, None), frozenset({"camera"}),
                          unknown_policy=CM.POLICY_ALLOW)
        self.assertEqual(one.match, CM.MATCH_DEGRADED)
        self.assertEqual(one.degraded, ("camera",))
        self.assertEqual(one.unknown, ("camera",))
        self.assertEqual(one.missing, ())
        self.assertEqual(one.reason_code, CM.REASON_UNKNOWN_ALLOWED)
        self.assertTrue(one.feasible)

    def test_partial_declaration_exact_is_unknown(self):
        one = CM.evaluate(dev("phone", None, {"gpu"}),
                          frozenset({"gpu", "camera"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_UNKNOWN)
        self.assertEqual(one.unknown, ("camera",))
        self.assertEqual(one.degraded, ("gpu",))

    def test_partial_declaration_degraded_is_unknown(self):
        one = CM.evaluate(dev("phone", {"net"}, None),
                          frozenset({"net", "gpu"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.match, CM.MATCH_UNKNOWN)
        self.assertEqual(one.unknown, ("gpu",))


class SelectTest(unittest.TestCase):
    """候选列表：空输入、IMPOSSIBLE 照样返回、排序、确定性与过滤。"""

    def test_empty_devices_returns_empty_list(self):
        self.assertEqual(CM.select([], frozenset(), unknown_policy=CM.POLICY_ASK), [])

    def test_impossible_candidates_are_returned(self):
        """不可行候选照样在列表里，带 ``IMPOSSIBLE`` 与逐条 ``missing``。

        不能被过滤掉：调用方要能回答「哪些设备试过了但不行」，否则会把「试过
        不行」误读成「压根没考虑」。
        """
        devices = [
            dev("exact", {"a"}, frozenset()),
            dev("impossible", frozenset(), frozenset()),
        ]
        got = CM.select(devices, frozenset({"a"}), unknown_policy=CM.POLICY_ASK)
        self.assertEqual(len(got), 2)
        self.assertIn(CM.MATCH_IMPOSSIBLE, matches(got))
        by_id = {one.device_id: one for one in got}
        self.assertIn("impossible", by_id)
        self.assertEqual(by_id["impossible"].match, CM.MATCH_IMPOSSIBLE)
        self.assertEqual(by_id["impossible"].missing, ("a",))
        self.assertFalse(by_id["impossible"].feasible)

    def test_ordering_by_score(self):
        devices = [
            dev("impossible", frozenset(), frozenset()),
            dev("degraded", frozenset(), {"a", "b"}),
            dev("exact", {"a", "b"}, frozenset()),
        ]
        got = CM.select(devices, frozenset({"a", "b"}),
                        unknown_policy=CM.POLICY_ASK)
        self.assertEqual([one.device_id for one in got],
                         ["exact", "degraded", "impossible"])
        self.assertEqual(matches(got),
                         [CM.MATCH_EXACT, CM.MATCH_DEGRADED, CM.MATCH_IMPOSSIBLE])

    def test_tie_uses_device_id_not_input_order(self):
        """同分同缺失数时按 ``device_id`` 字典序，而不是入参顺序。"""
        devices = [
            dev("second", {"a"}, frozenset()),
            dev("first", {"a"}, frozenset()),
        ]
        got = CM.select(devices, frozenset({"a"}), unknown_policy=CM.POLICY_ASK)
        self.assertEqual([one.device_id for one in got], ["first", "second"])

    def test_tie_uses_fewer_missing_before_device_id(self):
        """同分时缺失少者优先，哪怕它的 ``device_id`` 字典序更靠后。

        need 五项：``aaa`` 精确 2 + 缺失 3 → 6−9=−3；``zzz`` 降级 3 + 缺失 2
        → 0+3−6=−3。同分，``zzz`` 缺失更少，必须排前。
        """
        need = frozenset({"n1", "n2", "n3", "n4", "n5"})
        devices = [
            dev("aaa", {"n1", "n2"}, frozenset()),
            dev("zzz", frozenset(), {"n1", "n2", "n3"}),
        ]
        got = CM.select(devices, need, unknown_policy=CM.POLICY_ASK)
        self.assertEqual(got[0].score, got[1].score)
        self.assertEqual(len(got[0].missing), 2)
        self.assertEqual(len(got[1].missing), 3)
        self.assertEqual([one.device_id for one in got], ["zzz", "aaa"])

    def test_feasible_filters_impossible(self):
        devices = [
            dev("exact", {"a"}, frozenset()),
            dev("degraded", frozenset(), {"a"}),
            dev("impossible", frozenset(), frozenset()),
        ]
        got = CM.select(devices, frozenset({"a"}), unknown_policy=CM.POLICY_ASK)
        kept = CM.feasible(got)
        self.assertEqual(len(kept), 2)
        self.assertNotIn(CM.MATCH_IMPOSSIBLE, matches(kept))
        self.assertEqual([one.device_id for one in kept], ["exact", "degraded"])

    def test_two_calls_are_equal(self):
        devices = [
            dev("cloud", {"net"}, {"gpu"}),
            dev("phone", {"net", "gpu"}, frozenset()),
            dev("lab", None, None),
        ]
        need = frozenset({"net", "gpu"})
        first = CM.select(devices, need, unknown_policy=CM.POLICY_ASK)
        second = CM.select(devices, need, unknown_policy=CM.POLICY_ASK)
        self.assertEqual(first, second)
        self.assertEqual([one.to_dict() for one in first],
                         [one.to_dict() for one in second])

    def test_input_order_is_not_mutated(self):
        devices = [dev("b", {"a"}), dev("a", {"a"})]
        before = list(devices)
        CM.select(devices, frozenset({"a"}), unknown_policy=CM.POLICY_ASK)
        self.assertEqual(devices, before)

    def test_input_order_shuffle_and_hashseed_agree(self):
        """输入顺序打乱 + 两个 ``PYTHONHASHSEED``：输出逐字节一致。

        这比只对拍「同序两次调用」更强：它同时否证了「排序键偷偷引用了入参下标」
        和「清单按集合迭代顺序输出」两种不稳定来源。
        """
        script = textwrap.dedent("""
            import json
            from xlly_harness.core.capability_matrix import Device, select
            devices = [
                Device("cloud", ["net"], ["gpu"]),
                Device("phone", ["net", "gpu"], []),
                Device("lab", None, None),
            ]
            reordered = [devices[2], devices[0], devices[1]]

            def rows(items):
                return [
                    [c.device_id, c.match, list(c.missing), list(c.degraded),
                     list(c.unknown), c.reason_code, c.score]
                    for c in select(items, frozenset({"net", "gpu"}),
                                    unknown_policy="ask")
                ]

            print(json.dumps({"original": rows(devices),
                              "reordered": rows(reordered)},
                             ensure_ascii=False, sort_keys=True))
        """)
        first = _run_with_seed(script, 0)
        second = _run_with_seed(script, 1)
        self.assertEqual(first.returncode, 0, msg=first.stderr)
        self.assertEqual(second.returncode, 0, msg=second.stderr)
        self.assertTrue(first.stdout.strip())
        self.assertEqual(first.stdout, second.stdout)
        payload = json.loads(first.stdout)
        self.assertEqual(payload["original"], payload["reordered"])
        self.assertEqual([row[0] for row in payload["original"]],
                         ["phone", "cloud", "lab"])
        self.assertEqual([row[1] for row in payload["original"]],
                         ["exact", "degraded", "unknown"])


def _run_with_seed(script, seed):
    """在指定 ``PYTHONHASHSEED`` 下跑子进程（用于验证跨进程顺序一致）。"""
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = str(seed)
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env["XLLY_DATA"] = _TMP
    env["XLLY_LANG"] = "zh"
    return subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=180)


class ScoreTest(unittest.TestCase):
    """评分只用于排序：整数、公式固定、源码无 round / 浮点。"""

    def test_score_is_plain_int(self):
        got = CM.select([dev("pc", {"a"}, {"b"}), dev("bp", frozenset())],
                        frozenset({"a", "b"}), unknown_policy=CM.POLICY_ASK)
        for one in got:
            self.assertIs(type(one.score), int)

    def test_score_formula(self):
        exact = CM.evaluate(dev("pc", {"a", "b"}, frozenset()),
                            frozenset({"a", "b"}),
                            unknown_policy=CM.POLICY_ASK)
        mixed = CM.evaluate(dev("pc", {"a"}, {"b"}),
                            frozenset({"a", "b", "c"}),
                            unknown_policy=CM.POLICY_ASK)
        self.assertEqual(exact.score, 2 * CM.SCORE_EXACT_HIT)
        self.assertEqual(mixed.score,
                         CM.SCORE_EXACT_HIT + CM.SCORE_DEGRADED_HIT - CM.SCORE_MISSING)

    def test_no_round_call(self):
        tree = ast.parse(_source())
        called = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name):
                called.append(func.id)
            elif isinstance(func, ast.Attribute):
                called.append(func.attr)
        self.assertNotIn("round", called)
        self.assertNotIn("float", called)

    def test_no_float_literals(self):
        tree = ast.parse(_source())
        floats = [node for node in ast.walk(tree)
                  if isinstance(node, ast.Constant) and isinstance(node.value, float)]
        self.assertEqual(floats, [])

    def test_no_float_in_compare(self):
        tree = ast.parse(_source())
        compared = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare):
                operands = [node.left] + list(node.comparators)
                for operand in operands:
                    if isinstance(operand, ast.Constant):
                        compared.append(operand.value)
        self.assertEqual([value for value in compared
                          if isinstance(value, float)], [])


class MessageTest(unittest.TestCase):
    """文案：machine code + i18n key、10 语种齐全、占位符一致、首参不叫 key。"""

    def test_message_key_mapping(self):
        one = CM.evaluate(dev("x", frozenset(), frozenset()),
                          frozenset({"camera"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(one.message_key,
                         "core.capability_matrix.reason.missing_capabilities")

    def test_describe_missing_lists_items(self):
        one = CM.evaluate(dev("x", frozenset(), frozenset()),
                          frozenset({"camera"}),
                          unknown_policy=CM.POLICY_ASK)
        text = CM.describe(one)
        self.assertIn("camera", text)
        self.assertEqual(text, CM.format_message(
            one.message_key, items="camera"))

    def test_describe_exact_has_no_placeholder(self):
        one = CM.evaluate(dev("x", {"a"}, frozenset()), frozenset({"a"}),
                          unknown_policy=CM.POLICY_ASK)
        self.assertEqual(CM.describe(one),
                         CM.I18N_ENTRIES[one.message_key]["zh"])

    def test_describe_rejects_non_candidate(self):
        self.assertRaises(TypeError, CM.describe, {"match": "exact"})

    def test_format_message_unknown_key_raises(self):
        self.assertRaises(KeyError, CM.format_message, "no.such.key")

    def test_format_message_first_param_is_not_key(self):
        params = list(inspect.signature(CM.format_message).parameters)
        self.assertNotEqual(params[0], "key")
        self.assertEqual(params[0], "msg_key")

    def test_all_reason_codes_have_entries(self):
        reasons = (
            CM.REASON_NO_REQUIREMENTS, CM.REASON_ALL_SATISFIED,
            CM.REASON_DEGRADED, CM.REASON_MISSING, CM.REASON_UNKNOWN,
            CM.REASON_UNKNOWN_DENIED, CM.REASON_UNKNOWN_ALLOWED,
        )
        self.assertEqual(len(reasons), 7)
        for reason in reasons:
            key = "core.capability_matrix.reason." + reason
            self.assertIn(key, CM.I18N_ENTRIES, msg=key)

    def test_every_entry_has_ten_languages(self):
        self.assertEqual(len(CM.I18N_ENTRIES), 8)
        for key, entry in CM.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(LANGS), msg=key)
            for lang in LANGS:
                self.assertTrue(entry[lang].strip(), msg=(key, lang))

    def test_placeholders_consistent_across_languages(self):
        formatter = string.Formatter()
        for key, entry in CM.I18N_ENTRIES.items():
            sets = {}
            for lang in LANGS:
                sets[lang] = frozenset(
                    field for _lit, field, _spec, _conv
                    in formatter.parse(entry[lang]) if field is not None)
            for lang in LANGS:
                self.assertEqual(sets[lang], sets["zh"], msg=(key, lang))
            if sets["zh"]:
                self.assertEqual(sets["zh"], frozenset({"items"}), msg=key)
                for lang in LANGS:
                    entry[lang].format(items="X")

    def test_to_dict_is_json_safe(self):
        one = CM.evaluate(dev("pc", {"a"}, {"b"}), frozenset({"a", "b", "c"}),
                          unknown_policy=CM.POLICY_ALLOW)
        payload = json.dumps(one.to_dict(), ensure_ascii=False)
        self.assertIn("\"match\"", payload)
        self.assertIn("\"reason_code\"", payload)
        self.assertIn("\"unknown_policy\"", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
