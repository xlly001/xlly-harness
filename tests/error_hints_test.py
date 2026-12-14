# -*- coding: utf-8 -*-
"""``core.error_hints`` 回归：按错误码给可执行建议的规则引擎。

运行：
    python -m unittest tests.error_hints_test -v
    python tests/error_hints_test.py

覆盖：
  · 已知码命中、空码/纯空白码返回 ``[]``（无匹配即空列表，不是空话）；
  · 未知码走降级项且 ``unknown_code=True``，已知项一律 ``False``；
  · 已知 + 未知混合时降级项不混进结果；
  · ``confidence`` 只能是 high/medium/low，排序按枚举降序；
  · 同分按 ``code`` 字典序，再按 ``hint``，且与输入顺序无关、重复调用稳定；
  · 同一条 hint 只出现一次，多码命中时合并进 ``evidence`` 并取较高档；
  · 原文 ``raw_message`` 在每种分支（命中/未知/字符串 context）都保留；
  · 别名归一、大小写/连字符/空格归一；入参 context 不被改写；
  · i18n 词条 10 语种齐全、占位符跨语种一致、可被 ``{code}`` 直接格式化；
  · 文案里不出现「请联系管理员」「请重试」这类空话；
  · ``suggest`` 无 IO（patch ``open``/``print`` 后仍可运行）。

被测模块无 I/O，仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import atexit
import builtins
import copy
import os
import re
import shutil
import string
import sys
import tempfile
import unittest
from unittest import mock

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-error-hints-")
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import error_hints as EH  # noqa: E402

LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
BANNED = ("请联系管理员", "请重试", "联系管理员", "contact your administrator",
          "try again", "please retry")


def keys_used():
    """规则表里出现的全部 hint key（含未知码降级 key）。"""
    out = set()
    for rules in EH.KNOWN_CODES.values():
        for hint, _conf in rules:
            out.add(hint)
    out.add("error.unknown.collect_and_register")
    return sorted(out)


class HitAndMissTest(unittest.TestCase):
    def test_known_code_hits(self):
        hits = EH.suggest("tool_not_found")
        self.assertEqual([h.hint for h in hits],
                         ["tools.not_found.list_registry",
                          "tools.not_found.alias_lookup"])
        self.assertTrue(all(h.unknown_code is False for h in hits))

    def test_miss_returns_empty_list(self):
        for code in ("", "   ", None):
            self.assertEqual(EH.suggest(code), [], msg=repr(code))

    def test_non_code_types_are_not_treated_as_unknown(self):
        for junk in ([], {}, object(), True):
            self.assertEqual(EH.suggest(junk), [], msg=repr(junk))

    def test_miss_with_context_still_empty(self):
        self.assertEqual(EH.suggest("", {"message": "boom"}), [])

    def test_unknown_code_downgrade_marked(self):
        hits = EH.suggest("brand_new_code")
        self.assertEqual(len(hits), 1)
        only = hits[0]
        self.assertTrue(only.unknown_code)
        self.assertEqual(only.hint, "error.unknown.collect_and_register")
        self.assertEqual(only.confidence, EH.CONFIDENCE_LOW)
        self.assertEqual(only.code, "brand_new_code")
        self.assertEqual(only.evidence, ("brand_new_code",))

    def test_known_codes_never_marked_unknown(self):
        for code in EH.codes():
            for hit in EH.suggest(code):
                self.assertFalse(hit.unknown_code, msg=code)

    def test_mixed_known_and_unknown_drops_downgrade(self):
        hits = EH.suggest("tool_not_found", {"codes": ["brand_new_code"]})
        self.assertTrue(hits)
        self.assertFalse(any(h.unknown_code for h in hits))
        self.assertNotIn("error.unknown.collect_and_register",
                         [h.hint for h in hits])

    def test_all_unknown_merges_codes_into_evidence(self):
        hits = EH.suggest("zzz_new", {"codes": ["aaa_new", "zzz_new"]})
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].evidence, ("aaa_new", "zzz_new"))
        self.assertEqual(hits[0].code, "zzz_new")

    def test_alias_resolves_to_canonical(self):
        hits = EH.suggest("epoch_fenced")
        self.assertTrue(hits)
        self.assertFalse(any(h.unknown_code for h in hits))
        self.assertIn("session.epoch.reload_snapshot",
                      [h.hint for h in hits])
        self.assertTrue(all(h.evidence == ("session_epoch_fenced",)
                            for h in hits))

    def test_code_normalization(self):
        a = [h.hint for h in EH.suggest("  TOOL-Not Found ")]
        b = [h.hint for h in EH.suggest("tool_not_found")]
        self.assertEqual(a, b)


class ConfidenceAndOrderTest(unittest.TestCase):
    def test_confidence_is_enum(self):
        for code in EH.codes():
            for hit in EH.suggest(code):
                self.assertIn(hit.confidence, EH.CONFIDENCE_LEVELS)
                self.assertNotIsInstance(hit.confidence, float)

    def test_confidence_order_weights(self):
        self.assertGreater(EH.CONFIDENCE_ORDER[EH.CONFIDENCE_HIGH],
                           EH.CONFIDENCE_ORDER[EH.CONFIDENCE_MEDIUM])
        self.assertGreater(EH.CONFIDENCE_ORDER[EH.CONFIDENCE_MEDIUM],
                           EH.CONFIDENCE_ORDER[EH.CONFIDENCE_LOW])

    def test_sorted_by_confidence_desc(self):
        hits = EH.suggest("tool_not_found")
        weights = [EH.CONFIDENCE_ORDER[h.confidence] for h in hits]
        self.assertEqual(weights, sorted(weights, reverse=True))

    def test_same_confidence_sorted_by_code(self):
        hits = EH.suggest("tool_not_found", {"codes": ["session_not_found"]})
        self.assertEqual([h.confidence for h in hits],
                         [EH.CONFIDENCE_HIGH, EH.CONFIDENCE_HIGH,
                          EH.CONFIDENCE_MEDIUM])
        self.assertEqual([h.code for h in hits],
                         ["session_not_found", "tool_not_found",
                          "tool_not_found"])

    def test_order_independent_of_input_order(self):
        forward = EH.suggest("approval_denied", {"codes": ["approval_timeout"]})
        backward = EH.suggest("approval_timeout", {"codes": ["approval_denied"]})
        self.assertEqual([h.hint for h in forward], [h.hint for h in backward])
        self.assertEqual([h.evidence for h in forward],
                         [h.evidence for h in backward])

    def test_repeated_calls_stable(self):
        ctx = {"message": "m", "codes": ["session_not_found", "tool_timeout"]}
        self.assertEqual(EH.suggest("tool_not_found", ctx),
                         EH.suggest("tool_not_found", ctx))

    def test_no_duplicate_hints(self):
        for code in EH.codes():
            hints = [h.hint for h in EH.suggest(code)]
            self.assertEqual(len(hints), len(set(hints)), msg=code)


class DedupeAndRawTest(unittest.TestCase):
    def test_shared_hint_merged_once(self):
        hits = EH.suggest("approval_denied", {"codes": ["approval_timeout"]})
        shared = [h for h in hits if h.hint == "approval.denied.review_policy_rules"]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0].evidence,
                         ("approval_denied", "approval_timeout"))
        # 两条码分别给 high / low，合并后取较高档
        self.assertEqual(shared[0].confidence, EH.CONFIDENCE_HIGH)

    def test_raw_message_kept_from_mapping(self):
        hits = EH.suggest("tool_not_found", {"message": "找不到工具 foo"})
        self.assertTrue(hits)
        self.assertTrue(all(h.raw_message == "找不到工具 foo" for h in hits))

    def test_raw_message_kept_from_string_context(self):
        hits = EH.suggest("tool_timeout", "shell 超时 30s")
        self.assertTrue(hits)
        self.assertTrue(all(h.raw_message == "shell 超时 30s" for h in hits))

    def test_raw_message_kept_on_unknown(self):
        hits = EH.suggest("mystery_code", {"error": "socket closed"})
        self.assertEqual(hits[0].raw_message, "socket closed")

    def test_raw_message_empty_when_absent(self):
        hits = EH.suggest("config_invalid")
        self.assertEqual(hits[0].raw_message, "")

    def test_context_not_mutated(self):
        ctx = {"message": "x", "codes": ["tool_timeout"]}
        before = copy.deepcopy(ctx)
        EH.suggest("tool_not_found", ctx)
        self.assertEqual(ctx, before)

    def test_to_dict_flat(self):
        hit = EH.suggest("session_busy", {"message": "busy"})[0]
        data = hit.to_dict()
        self.assertEqual(set(data), {"hint", "confidence", "evidence", "code",
                                     "raw_message", "unknown_code"})
        self.assertIsInstance(data["evidence"], list)
        self.assertEqual(data["raw_message"], "busy")


class TableAndI18nTest(unittest.TestCase):
    def test_hints_are_machine_keys(self):
        for key in keys_used():
            self.assertRegex(key, r"^[a-z0-9_]+(\.[a-z0-9_]+)+$")

    def test_every_hint_has_all_languages(self):
        for key in keys_used():
            self.assertIn(key, EH.I18N_ENTRIES, msg=key)
            entry = EH.I18N_ENTRIES[key]
            self.assertEqual(set(entry), set(LANGS), msg=key)
            for lang in LANGS:
                self.assertTrue(entry[lang].strip(), msg=(key, lang))

    def test_placeholders_consistent_across_languages(self):
        formatter = string.Formatter()
        for key, entry in EH.I18N_ENTRIES.items():
            sets = {}
            for lang, text in entry.items():
                sets[lang] = {
                    field
                    for _lit, field, _spec, _conv in formatter.parse(text)
                    if field is not None
                }
            reference = sets["zh"]
            for lang in LANGS:
                self.assertEqual(sets[lang], reference, msg=(key, lang))
            for lang in LANGS:
                entry[lang].format(code="X")
        self.assertTrue(any("{" in text for text in
                            EH.I18N_ENTRIES["error.unknown.collect_and_register"]
                            .values()))

    def test_no_empty_advice_phrases(self):
        for key, entry in EH.I18N_ENTRIES.items():
            for lang in ("zh", "en"):
                text = entry[lang].lower()
                for phrase in BANNED:
                    self.assertNotIn(phrase.lower(), text, msg=(key, lang))

    def test_no_cjk_in_hint_keys(self):
        for key in keys_used():
            self.assertIsNone(re.search(r"[\u4e00-\u9fff]", key), msg=key)

    def test_known_codes_covered_by_groups(self):
        self.assertEqual(set(EH.GROUPS), set(EH.KNOWN_CODES))
        allowed = {EH.GROUP_TOOLS, EH.GROUP_SESSION, EH.GROUP_BUDGET,
                   EH.GROUP_NETWORK, EH.GROUP_GOAL, EH.GROUP_APPROVAL,
                   EH.GROUP_OTHER}
        self.assertTrue(set(EH.GROUPS.values()) <= allowed)

    def test_codes_helper(self):
        self.assertEqual(EH.codes(), sorted(EH.KNOWN_CODES))
        tools = EH.codes(EH.GROUP_TOOLS)
        self.assertTrue(tools)
        self.assertTrue(all(EH.GROUPS[c] == EH.GROUP_TOOLS for c in tools))
        self.assertEqual(EH.codes("no_such_group"), [])

    def test_groups_returns_copy(self):
        snapshot = EH.groups()
        snapshot["tool_not_found"] = "tampered"
        self.assertEqual(EH.GROUPS["tool_not_found"], EH.GROUP_TOOLS)


class PurityTest(unittest.TestCase):
    def test_no_io_in_suggest(self):
        boom = AssertionError("suggest 不允许做 IO")
        with mock.patch.object(builtins, "print", side_effect=boom):
            with mock.patch.object(builtins, "open", side_effect=boom):
                for code in EH.codes():
                    EH.suggest(code, {"message": "m"})
                EH.suggest("unknown_xyz", "raw")


if __name__ == "__main__":
    unittest.main(verbosity=2)
