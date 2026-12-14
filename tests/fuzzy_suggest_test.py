# -*- coding: utf-8 -*-
"""``core.fuzzy_suggest`` 回归：选项名 / 工具名 / 命令名的相近建议。

运行：
    python -m unittest tests.fuzzy_suggest_test -v
    python tests/fuzzy_suggest_test.py

覆盖：
  · 拉丁 / 西里尔走编辑距离，``gettools`` 命中 ``get_tools``；
  · 前缀 / 后缀奖励让 ``tools`` 命中 ``get_tools``，但不抹平 ``get_tool`` / ``get_tools``；
  · CJK 走二元组重合度，Latin 与 CJK 不混用尺子；
  · 阈值按长度自适应，短词（<= 3）最多 1 处差异；
  · 候选为空返回 ``[]`` 且 ``reason == "no_candidate"``；
  · 有候选但都不像时返回 ``[]`` 且 ``reason == "below_threshold"``；
  · 空查询单独标记 ``no_query``，不伪装成上述两种；
  · 大小写 / 分隔符只用于比较，返回的 ``original`` 是候选原字符串；
  · 同分按候选名排序，候选输入顺序无关，两个 ``PYTHONHASHSEED`` 实跑一致；
  · 截断有上限、``truncated=True``、``total`` 保留截断前数量；
  · 不改输入（候选列表 / 查询字符串），建议条目带 distance / score / original；
  · 十语种词条齐全、占位符跨语种一致、``message_key`` 可查表；
  · ``suggest`` 无 IO（patch ``print`` / ``open`` 后仍可运行）。

被测模块无 I/O，仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import atexit
import builtins
import copy
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-fuzzy-suggest-")
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import fuzzy_suggest as FS  # noqa: E402

LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")


class ThresholdTest(unittest.TestCase):
    """阈值表与「短词最多 1 处差异」的硬规则。"""

    def test_short_words_allow_only_one_difference(self):
        self.assertEqual(FS.max_edit_distance(1), 1)
        self.assertEqual(FS.max_edit_distance(2), 1)
        self.assertEqual(FS.max_edit_distance(3), 1)
        self.assertLessEqual(FS.max_edit_distance(len("cat")), 1)

    def test_threshold_table_relaxes_with_length(self):
        self.assertEqual(FS.max_edit_distance(4), 2)
        self.assertEqual(FS.max_edit_distance(6), 2)
        self.assertEqual(FS.max_edit_distance(7), 3)
        self.assertEqual(FS.max_edit_distance(12), 3)
        self.assertEqual(FS.max_edit_distance(13), 4)
        self.assertEqual(
            [FS.max_edit_distance(n) for n in (3, 6, 9, 20)],
            [1, 2, 3, 4],
        )

    def test_short_word_one_difference_is_suggested(self):
        result = FS.suggest("cat", ["car"])
        self.assertEqual([item.original for item in result], ["car"])
        self.assertEqual(result[0].distance, 1)

    def test_short_word_two_or_more_differences_are_rejected(self):
        result = FS.suggest("cat", ["dog"])
        self.assertEqual(list(result), [])
        self.assertEqual(result.reason, FS.REASON_BELOW_THRESHOLD)

    def test_short_word_does_not_reach_long_candidate(self):
        self.assertEqual(list(FS.suggest("cat", ["catalog"])), [])


class EditRulerTest(unittest.TestCase):
    """拉丁 / 西里尔：编辑距离 + 前缀后缀奖励。"""

    def test_separator_normalization_matches_tool_name(self):
        result = FS.suggest("gettools", ["get_tools"])
        self.assertEqual(len(result), 1)
        item = result[0]
        self.assertEqual(item.original, "get_tools")
        # distance 是原始串真编辑距离：gettools -> get_tools 多一个下划线。
        self.assertEqual(item.distance, 1)
        # cost 是归一化后的匹配代价：下划线被归一化掉，代价为 0。
        self.assertEqual(item.cost, 0)
        self.assertEqual(item.score, 1.0)
        self.assertEqual(item.kind, FS.KIND_EDIT)

    def test_distance_zero_iff_strings_equal(self):
        samples = ["", "gettools", "get_tools", "Get-Tools", "get tools",
                   "cat", "car", "工具条", "工具栏"]
        for left in samples:
            for right in samples:
                self.assertEqual(
                    FS.edit_distance(left, right) == 0,
                    left == right,
                    msg=(left, right),
                )

    def test_threshold_uses_cost_not_raw_distance(self):
        item = FS.suggest("tools", ["get_tools"])[0]
        self.assertEqual(item.distance, 4)
        self.assertEqual(item.cost, 2)
        self.assertGreater(item.distance, FS.max_edit_distance(5))
        self.assertLessEqual(item.cost, FS.max_edit_distance(5))

    def test_plain_typo_hits_plural_tool(self):
        result = FS.suggest("get_tool", ["get_tools", "get_users"])
        self.assertEqual([item.original for item in result], ["get_tools"])
        self.assertEqual(result[0].distance, 1)
        self.assertEqual(result[0].cost, 1)

    def test_prefix_suffix_bonus_keeps_tools(self):
        result = FS.suggest("tools", ["get_tools"])
        self.assertEqual(len(result), 1)
        # 原始距离 4（插入 get + 下划线）；归一化后 3，奖励 1 后 cost=2。
        self.assertEqual(result[0].distance, 4)
        self.assertEqual(result[0].cost, 2)
        self.assertAlmostEqual(result[0].score, 0.75)

    def test_bonus_does_not_flatten_real_difference(self):
        self.assertEqual(FS.edit_distance("get_tool", "get_tools"), 1)
        self.assertEqual(FS.edit_distance("tools", "get_tools"), 4)
        self.assertEqual(FS.edit_cost("get_tool", "get_tools"), 1)
        self.assertEqual(FS.edit_cost("tools", "gettools"), 2)
        self.assertEqual(FS.edit_cost("gettools", "gettools"), 0)

    def test_cyrillic_uses_edit_distance(self):
        result = FS.suggest("привет", ["привет", "приветик", "пока"])
        self.assertEqual(result[0].original, "привет")
        self.assertEqual(result[0].distance, 0)
        self.assertIn("приветик", [item.original for item in result])
        self.assertNotIn("пока", [item.original for item in result])

    def test_latin_candidate_not_compared_as_cjk(self):
        result = FS.suggest("工具", ["tool"])
        self.assertEqual(list(result), [])
        self.assertEqual(result.reason, FS.REASON_BELOW_THRESHOLD)


class CjkRulerTest(unittest.TestCase):
    """CJK：二元组重合度，而不是逐字符编辑距离。"""

    def test_exact_cjk_match_first(self):
        result = FS.suggest("命令列", ["命令行", "命令列", "用户命令"])
        self.assertEqual(result[0].original, "命令列")
        self.assertEqual(result[0].kind, FS.KIND_CJK)
        self.assertEqual(result[0].distance, 0)
        self.assertEqual(result[0].score, 1.0)
        self.assertIn("命令行", [item.original for item in result])
        self.assertNotIn("用户命令", [item.original for item in result])

    def test_one_char_difference_in_short_cjk(self):
        result = FS.suggest("工具条", ["工具栏"])
        self.assertEqual([item.original for item in result], ["工具栏"])
        self.assertEqual(result[0].distance, 1)
        self.assertEqual(result[0].cost, 1)
        self.assertGreaterEqual(result[0].score, FS.CJK_SHORT_SCORE)

    def test_same_length_candidate_beats_shorter_prefix(self):
        # 直接按 Dice，工具(0.667) 会压过同长的工具栏(0.5)；长度惩罚后必须反过来。
        result = FS.suggest("工具条", ["工具", "工具栏"])
        self.assertEqual(result[0].original, "工具栏")
        self.assertEqual(result[0].cost, 1)
        self.assertAlmostEqual(result[0].score, 0.5)

    def test_shorter_candidate_can_still_win_with_higher_overlap(self):
        # 长度差 2 的短候选，凭显著更高的重合度仍可压过同长候选：
        # 不是简单「长度优先」。
        result = FS.suggest("命令行工具条码", ["命令行某工具某", "命令行工具"])
        self.assertEqual([item.original for item in result],
                         ["命令行工具", "命令行某工具某"])
        self.assertAlmostEqual(result[0].score, 4 / 7)
        self.assertAlmostEqual(result[1].score, 0.5)

    def test_short_candidate_is_structurally_unreachable(self):
        # score 上限 = 2n(n-1) / (m(m+n-2))，要求 >= CJK_SHORT_SCORE(0.5)。
        # 查询 m=4：n=2 上限 4/16=0.25，n=3 上限 12/20=0.6。
        # 本条红掉说明长度比口径变了，需重新决定是否接受。
        self.assertLess(2 * 2 * 1 / (4 * (4 + 2 - 2)), FS.CJK_SHORT_SCORE)
        self.assertGreaterEqual(2 * 3 * 2 / (4 * (4 + 3 - 2)),
                                FS.CJK_SHORT_SCORE)
        # 3 字查询的 2 字候选上限 4/9 ≈ 0.444：整体排除，不是「排第二」。
        result = FS.suggest("工具条", ["工具"])
        self.assertEqual(list(result), [])
        self.assertEqual(result.reason, FS.REASON_BELOW_THRESHOLD)

    def test_cjk_unrelated_is_rejected(self):
        self.assertEqual(list(FS.suggest("工具", ["工作"])), [])
        self.assertEqual(list(FS.suggest("设置", ["设备"])), [])

    def test_cjk_similarity_and_distance_units(self):
        self.assertEqual(FS.cjk_similarity("工具", "工具"), 1.0)
        self.assertEqual(FS.cjk_similarity("工具", "工作"), 0.0)
        self.assertAlmostEqual(FS.cjk_similarity("工具条", "工具栏"), 0.5)
        self.assertAlmostEqual(FS.cjk_similarity("工具条", "工具"), 4 / 9)
        self.assertEqual(FS.cjk_distance("工具", "工具"), 0)
        self.assertEqual(FS.cjk_distance("工具条", "工具栏"), 1)

    def test_cjk_candidate_not_compared_by_edit(self):
        self.assertEqual(list(FS.suggest("tool", ["工具"])), [])


class CrossKindScoreTest(unittest.TestCase):
    """编辑尺与 CJK 尺的 score 不是同一量纲，排序先按 kind 分组。"""

    def test_cross_kind_scores_are_not_same_ruler(self):
        # 混排查询「工a具」是 CJK 为主，两条候选刚好都过线：
        #   工a具x -> CJK 尺：Dice 4/5 × 3/4 = 0.6
        #   xa具   -> 编辑尺：1 - 1/3 ≈ 0.6667
        # 若跨尺按数值排，编辑候选会排第一；按 (kind_rank, -score) 则 CJK 在前。
        result = FS.suggest("工a具", ["xa具", "工a具x"])
        rows = [(item.original, item.kind, item.distance, item.cost,
                 round(item.score, 4)) for item in result]
        self.assertEqual(rows, [
            ("工a具x", FS.KIND_CJK, 1, 1, 0.6),
            ("xa具", FS.KIND_EDIT, 1, 1, 0.6667),
        ])
        # 两个 score 分别来自「Dice×长度比」与「1-cost/len」，只在同 kind
        # 内部可比；这条断言红掉说明排序又退回了跨量纲比大小。
        self.assertLess(result[0].score, result[1].score)


class NormalizationTest(unittest.TestCase):
    """归一化只用于比较；返回值必须是原始写法。"""

    def test_three_spellings_normalize_to_same_name(self):
        forms = ("Get-Tools", "get tools", "get_tools")
        self.assertEqual({FS.normalize_name(text) for text in forms},
                         {"gettools"})

    def test_case_and_separator_insensitive_match(self):
        result = FS.suggest("Get-Tools", ["get_tools", "get tools"])
        self.assertEqual(len(result), 1)
        self.assertEqual(FS.normalize_name(result[0].original), "gettools")
        self.assertEqual(result[0].cost, 0)

    def test_original_spelling_is_returned_verbatim(self):
        result = FS.suggest("get tools", ["Get-Tools"])
        self.assertEqual(result[0].original, "Get-Tools")

    def test_surrounding_spaces_are_preserved_in_original(self):
        result = FS.suggest("get_tools", ["  get_tools  "])
        self.assertEqual(result[0].original, "  get_tools  ")

    def test_normalize_non_string_and_empty(self):
        self.assertEqual(FS.normalize_name(123), "123")
        self.assertEqual(FS.normalize_name(None), "")
        self.assertEqual(FS.normalize_name("  -_ /  "), "")

    def test_is_cjk_text(self):
        self.assertTrue(FS.is_cjk_text("工具"))
        self.assertTrue(FS.is_cjk_text("こんにちは"))
        self.assertFalse(FS.is_cjk_text("tool"))
        self.assertFalse(FS.is_cjk_text("привет"))
        self.assertFalse(FS.is_cjk_text(""))
        self.assertFalse(FS.is_cjk_text("工具tools"))


class EmptyAndReasonTest(unittest.TestCase):
    """空候选返回 []，reason 区分「没给候选」与「都不像」。"""

    def test_no_candidates_returns_empty_list(self):
        for empty in (None, [], (), set()):
            result = FS.suggest("get_tools", empty)
            self.assertEqual(result, [], msg=repr(empty))
            self.assertEqual(len(result), 0, msg=repr(empty))
            self.assertEqual(result.reason, FS.REASON_NO_CANDIDATE,
                             msg=repr(empty))

    def test_all_invalid_candidates_treated_as_no_candidate(self):
        result = FS.suggest("get_tools", [42, None, {"x": 1}, b"get_tools"])
        self.assertEqual(result, [])
        self.assertEqual(result.reason, FS.REASON_NO_CANDIDATE)

    def test_candidates_but_none_close(self):
        result = FS.suggest("alpha", ["omega", "beta"])
        self.assertEqual(result, [])
        self.assertEqual(result.reason, FS.REASON_BELOW_THRESHOLD)

    def test_empty_query_has_own_reason(self):
        for query in ("", "   ", "-_/"):
            result = FS.suggest(query, ["get_tools"])
            self.assertEqual(result, [], msg=repr(query))
            self.assertEqual(result.reason, FS.REASON_NO_QUERY, msg=repr(query))

    def test_success_reason_is_empty_string(self):
        result = FS.suggest("gettools", ["get_tools"])
        self.assertEqual(result.reason, FS.REASON_MATCHED)
        self.assertEqual(result.reason, "")

    def test_bare_string_is_single_candidate(self):
        result = FS.suggest("gettools", "get_tools")
        self.assertEqual([item.original for item in result], ["get_tools"])

    def test_duplicate_normalized_candidates_collapse(self):
        result = FS.suggest("gettools", ["get_tools", "Get-Tools", "get tools"])
        self.assertEqual(len(result), 1)
        self.assertEqual(FS.normalize_name(result[0].original), "gettools")
        self.assertIn(result[0].original,
                      {"get_tools", "Get-Tools", "get tools"})


class LimitAndTruncationTest(unittest.TestCase):
    """默认 3 条，截断必须显式标记。"""

    CANDIDATES = ["get_tools", "get_tool", "gettools", "get_toolz",
                  "get_toolss", "get_toolsx"]

    def test_default_limit_is_three(self):
        self.assertEqual(FS.DEFAULT_LIMIT, 3)
        result = FS.suggest("get_tools", self.CANDIDATES)
        self.assertEqual(len(result), 3)
        self.assertTrue(result.truncated)
        self.assertGreater(result.total, 3)

    def test_total_counts_before_truncation(self):
        result = FS.suggest("get_tools", self.CANDIDATES)
        self.assertEqual(result.total, 5)
        self.assertEqual(result.limit, 3)

    def test_no_truncation_when_within_limit(self):
        result = FS.suggest("get_tools",
                            ["get_tools", "get_tool", "get_toolz"])
        self.assertEqual(len(result), 3)
        self.assertFalse(result.truncated)
        self.assertEqual(result.total, 3)

    def test_custom_limit(self):
        result = FS.suggest("get_tools", self.CANDIDATES, limit=1)
        self.assertEqual(len(result), 1)
        self.assertTrue(result.truncated)
        self.assertEqual(result[0].original, "get_tools")

    def test_limit_validation(self):
        for bad in (0, -1, True, 2.5, "3", None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                FS.suggest("get_tools", ["get_tools"], limit=bad)


class OrderAndStabilityTest(unittest.TestCase):
    """同分按候选名排序；输出与输入顺序、哈希种子无关。"""

    def test_ties_sorted_by_original_name(self):
        forward = FS.suggest("abcd", ["abcf", "abce"])
        backward = FS.suggest("abcd", ["abce", "abcf"])
        self.assertEqual([item.original for item in forward],
                         ["abce", "abcf"])
        self.assertEqual([item.original for item in forward],
                         [item.original for item in backward])
        self.assertAlmostEqual(forward[0].score, forward[1].score)

    def test_candidate_order_does_not_change_output(self):
        candidates = ["get_tools", "get_tool", "get_toolz", "gettools"]
        first = FS.suggest("get_tools", candidates)
        second = FS.suggest("get_tools", list(reversed(candidates)))
        self.assertEqual([item.to_dict() for item in first],
                         [item.to_dict() for item in second])

    def test_repeated_calls_stable(self):
        candidates = ["工具条", "工具栏", "工具", "用户"]
        first = FS.suggest("工具条", candidates)
        second = FS.suggest("工具条", candidates)
        self.assertEqual([item.to_dict() for item in first],
                         [item.to_dict() for item in second])

    def test_two_hash_seeds_produce_identical_output(self):
        script = r"""
import json, os, sys
sys.path.insert(0, os.environ["XLLY_TEST_ROOT"])
from xlly_harness.core import fuzzy_suggest as FS
candidates = ["get_tools", "Get-Tools", "get tools", "get_tool",
              "get_toolz", "set_tools", "gettools"]
queries = ["gettools", "get_tool", "工具条", "cat", ""]
out = []
for query in queries:
    result = FS.suggest(query, candidates)
    out.append({
        "q": query,
        "reason": result.reason,
        "truncated": result.truncated,
        "total": result.total,
        "items": [(item.original, item.distance, item.cost,
                   item.score, item.kind) for item in result],
    })
sys.stdout.write(json.dumps(out, ensure_ascii=False, sort_keys=True))
"""
        outputs = []
        for seed in ("0", "12345"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            env["XLLY_TEST_ROOT"] = ROOT
            env["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-fuzzy-seed-")
            env["PYTHONIOENCODING"] = "utf-8"
            try:
                completed = subprocess.run(
                    [sys.executable, "-c", script],
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=120,
                )
                self.assertEqual(completed.returncode, 0,
                                 msg=completed.stderr)
                outputs.append(completed.stdout)
            finally:
                shutil.rmtree(env["XLLY_DATA"], True)
        self.assertEqual(outputs[0], outputs[1])
        self.assertTrue(json.loads(outputs[0]))


class ShapeAndPurityTest(unittest.TestCase):
    """返回结构、输入不可变、纯函数。"""

    def test_suggestion_has_required_fields(self):
        item = FS.suggest("gettools", ["get_tools"])[0]
        self.assertEqual(item.original, "get_tools")
        self.assertIsInstance(item.distance, int)
        self.assertIsInstance(item.cost, int)
        self.assertIsInstance(item.score, float)
        self.assertGreaterEqual(item.distance, 0)
        self.assertGreaterEqual(item.cost, 0)
        self.assertGreaterEqual(item.score, 0.0)
        self.assertLessEqual(item.score, 1.0)

    def test_to_dict_shapes(self):
        result = FS.suggest("gettools", ["get_tools"])
        self.assertEqual(
            set(result.to_dict()),
            {"suggestions", "reason", "truncated", "query", "limit", "total"},
        )
        self.assertEqual(
            set(result[0].to_dict()),
            {"original", "distance", "cost", "score", "kind"},
        )
        self.assertIsInstance(result.to_dict()["suggestions"], list)

    def test_result_is_a_list_subclass(self):
        result = FS.suggest("gettools", ["get_tools"])
        self.assertIsInstance(result, list)
        self.assertEqual(result.suggestions, list(result))

    def test_inputs_are_not_mutated(self):
        query = "Get-Tools"
        candidates = ["get_tools", "Get-Tools", "get tools", "get_tool"]
        before_query = str(query)
        before_candidates = copy.deepcopy(candidates)
        FS.suggest(query, candidates)
        self.assertEqual(query, before_query)
        self.assertEqual(candidates, before_candidates)
        self.assertEqual(len(candidates), 4)

    def test_no_io_during_suggest(self):
        boom = AssertionError("suggest 不允许做 IO")
        with mock.patch.object(builtins, "print", side_effect=boom):
            with mock.patch.object(builtins, "open", side_effect=boom):
                FS.suggest("gettools", ["get_tools", "get_tool"])
                FS.suggest("cat", ["dog"])
                FS.suggest("工具条", ["工具栏"])
                FS.suggest("", ["get_tools"])
                FS.suggest("get_tools", [])


class I18nTest(unittest.TestCase):
    """用户可见文案只交词条块，十语种齐全、占位符一致。"""

    def test_all_keys_are_registered(self):
        expected = {
            FS.I18N_KEY_DID_YOU_MEAN,
            FS.I18N_KEY_TRUNCATED,
            FS.I18N_KEY_NO_MATCH,
        }
        self.assertEqual(set(FS.I18N_ENTRIES), expected)

    def test_keys_are_machine_readable(self):
        for key in FS.I18N_ENTRIES:
            self.assertRegex(key, r"^[a-z0-9_]+(\.[a-z0-9_]+)+$", msg=key)
            self.assertIsNone(re.search(r"[\u4e00-\u9fff]", key), msg=key)

    def test_every_key_has_all_ten_languages(self):
        for key, entry in FS.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(LANGS), msg=key)
            for lang in LANGS:
                self.assertTrue(entry[lang].strip(), msg=(key, lang))

    def test_placeholders_consistent_across_languages(self):
        formatter = string.Formatter()
        for key, entry in FS.I18N_ENTRIES.items():
            sets = {}
            for lang, text in entry.items():
                sets[lang] = {
                    field
                    for _literal, field, _spec, _conversion
                    in formatter.parse(text)
                    if field is not None
                }
            reference = sets["zh"]
            for lang in LANGS:
                self.assertEqual(sets[lang], reference, msg=(key, lang))

    def test_templates_format_with_expected_params(self):
        FS.I18N_ENTRIES[FS.I18N_KEY_DID_YOU_MEAN]["zh"].format(name="x")
        FS.I18N_ENTRIES[FS.I18N_KEY_TRUNCATED]["zh"].format(shown=1, total=2)
        FS.I18N_ENTRIES[FS.I18N_KEY_NO_MATCH]["zh"].format(query="x")

    def test_message_keys_resolve_to_entries(self):
        item = FS.suggest("gettools", ["get_tools"])[0]
        self.assertIn(item.message_key, FS.I18N_ENTRIES)
        self.assertEqual(item.message_params, {"name": "get_tools"})
        self.assertIn("name", FS.I18N_ENTRIES[item.message_key]["zh"])

        empty = FS.suggest("gettools", [])
        self.assertEqual(empty.message_key, FS.I18N_KEY_NO_MATCH)
        self.assertEqual(empty.message_params, {"query": "gettools"})
        self.assertIn("query", FS.I18N_ENTRIES[empty.message_key]["zh"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
