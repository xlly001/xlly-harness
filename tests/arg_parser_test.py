# -*- coding: utf-8 -*-
"""声明式 CLI 参数解析器回归（2026-11-10 新增）。

本文件把 `xlly_harness/cli/arg_parser.py` 的七条验收点逐条钉成可证伪的断言：

  1. 声明即规格：kind 六种，flag 不接受 `--flag=value`；
  2. `--k v` / `--k=v` / 合并短选项 `-abc` 三种写法等价，`--` 之后不再解析；
  3. `None` / `0` / `""` / `False` 四态不可互换（有「不给」与「给空」的对照）；
  4. 未知参数 fail-closed 且带 argv 下标；值缺失报 missing_value；
  5. repeat 四态（error/last/first/append）语义分开，bool 不算 int；
  6. 一次解析拿全部错误，错误四字段固定、code 走 `cli.arg.*` i18n key；
  7. usage()/help_text() 由声明推导，列宽按最长 --long 对齐，choice 列出可选值。

数据根隔离：本模块不落盘，但 i18n 取词会走 config，故在导入包之前把
`XLLY_DATA` 强制指向私有临时根，并在进程退出时清理，避免污染真实 data/。
"""
import atexit
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

# 必须在 import xlly_harness 之前落定（i18n.current() 会读 config）。
_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-arg-parser-")
os.environ["XLLY_DATA"] = _DATA_ROOT
atexit.register(shutil.rmtree, _DATA_ROOT, True)

from xlly_harness import i18n  # noqa: E402
from xlly_harness.cli.arg_parser import (  # noqa: E402
    POSITIONAL_KEY, ArgParser, Option, error_text)


def _p():
    """常用的那组声明。"""
    return ArgParser("demo", [
        Option("key", "k", kind="str"),
        Option("num", "n", kind="int"),
        Option("verbose", "v", kind="flag"),
        Option("a", "a", kind="flag"),
        Option("b", "b", kind="flag"),
    ])


class DeclarationTest(unittest.TestCase):
    """声明期的编程错误应当立即炸，不该拖到解析期。"""

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            Option("x", kind="bool")

    def test_choice_needs_choices(self):
        with self.assertRaises(ValueError):
            Option("x", kind="choice")

    def test_required_with_default(self):
        with self.assertRaises(ValueError):
            Option("x", "x", kind="int", default=1, required=True)

    def test_append_with_default(self):
        with self.assertRaises(ValueError):
            Option("x", kind="int", repeat="append", default=[1])

    def test_default_type_mismatch(self):
        with self.assertRaises(ValueError):
            Option("x", kind="int", default="1")
        with self.assertRaises(ValueError):
            Option("x", kind="flag", default=1)   # bool 才算 flag 默认值

    def test_reserved_positional_name(self):
        with self.assertRaises(ValueError):
            Option("positional")

    def test_bad_short(self):
        with self.assertRaises(ValueError):
            Option("x", "xy")
        with self.assertRaises(ValueError):
            Option("x", "-")

    def test_duplicate_long(self):
        with self.assertRaises(ValueError):
            ArgParser("p", [Option("a"), Option("a")])

    def test_duplicate_short(self):
        with self.assertRaises(ValueError):
            ArgParser("p", [Option("a", "a"), Option("b", "a")])

    def test_long_dashes_normalized(self):
        self.assertEqual(Option("--verbose", "v", kind="flag").long, "--verbose")


class FormsTest(unittest.TestCase):
    """三种取值写法等价；`--` 之后全部当位置参数。"""

    def test_long_space(self):
        values, errors = _p().parse(["--key", "v"])
        self.assertEqual(values["key"], "v")
        self.assertEqual(errors, [])

    def test_long_equals(self):
        values, errors = _p().parse(["--key=v"])
        self.assertEqual(values["key"], "v")
        self.assertEqual(errors, [])

    def test_long_equals_empty(self):
        values, errors = _p().parse(["--key="])
        self.assertEqual(values["key"], "")
        self.assertIsNotNone(values["key"])
        self.assertEqual(errors, [])

    def test_short_space(self):
        values, errors = _p().parse(["-k", "v"])
        self.assertEqual(values["key"], "v")
        self.assertEqual(errors, [])

    def test_short_attached(self):
        values, errors = _p().parse(["-kv"])
        self.assertEqual(values["key"], "v")
        self.assertEqual(errors, [])

    def test_short_merge_flags(self):
        values, errors = _p().parse(["-ab"])
        self.assertTrue(values["a"])
        self.assertTrue(values["b"])
        self.assertEqual(errors, [])

    def test_short_merge_attached_value(self):
        values, errors = _p().parse(["-abn5"])
        self.assertTrue(values["a"])
        self.assertTrue(values["b"])
        self.assertEqual(values["num"], 5)
        self.assertEqual(errors, [])

    def test_short_merge_value_from_next(self):
        values, errors = _p().parse(["-abn", "7"])
        self.assertEqual(values["num"], 7)
        self.assertEqual(errors, [])

    def test_double_dash_stops_parsing(self):
        values, errors = _p().parse(["--", "--key", "x", "-ab"])
        self.assertEqual(values[POSITIONAL_KEY], ["--key", "x", "-ab"])
        self.assertIsNone(values["key"])
        self.assertEqual(errors, [])

    def test_single_dash_is_positional(self):
        values, errors = _p().parse(["-"])
        self.assertEqual(values["positional"], ["-"])
        self.assertEqual(errors, [])


class SentinelTest(unittest.TestCase):
    """None / 0 / "" / False 四态不可互换。"""

    def test_absent_is_none(self):
        values, _ = _p().parse([])
        self.assertIsNone(values["key"])
        self.assertIsNone(values["num"])
        self.assertIsNone(values["verbose"])

    def test_empty_string_differs_from_absent(self):
        given, _ = _p().parse(["--key", ""])
        absent, _ = _p().parse([])
        self.assertEqual(given["key"], "")
        self.assertIsNone(absent["key"])
        self.assertNotEqual(given["key"], absent["key"])

    def test_zero_differs_from_absent(self):
        given, _ = _p().parse(["--num", "0"])
        absent, _ = _p().parse([])
        self.assertEqual(given["num"], 0)
        self.assertIsNone(absent["num"])
        self.assertNotEqual(given["num"], absent["num"])
        self.assertIsInstance(given["num"], int)
        self.assertNotIsInstance(given["num"], bool)

    def test_flag_true_and_absent(self):
        given, _ = _p().parse(["--verbose"])
        absent, _ = _p().parse([])
        self.assertIs(given["verbose"], True)
        self.assertIsNone(absent["verbose"])

    def test_flag_default_false(self):
        parser = ArgParser("d", [Option("on", "o", kind="flag", default=False)])
        absent, _ = parser.parse([])
        on, _ = parser.parse(["--on"])
        off, _ = parser.parse(["--no-on"])
        self.assertIs(absent["on"], False)
        self.assertIs(on["on"], True)
        self.assertIs(off["on"], False)


class ErrorTest(unittest.TestCase):
    """fail-closed：错误全部进列表，一次拿全，不抛异常。"""

    def test_unknown_long_index(self):
        _, errors = _p().parse(["--zzz"])
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0]["code"].endswith("unknown_option"))
        self.assertEqual(errors[0]["argv_index"], 0)
        self.assertEqual(errors[0]["name"], "--zzz")

    def test_unknown_short_index(self):
        _, errors = _p().parse(["-z"])
        self.assertEqual(errors[0]["argv_index"], 0)
        self.assertEqual(errors[0]["name"], "-z")

    def test_missing_value_at_end(self):
        values, errors = _p().parse(["--key"])
        self.assertEqual(errors[0]["code"], "cli.arg.missing_value")
        self.assertEqual(errors[0]["argv_index"], 0)
        self.assertIsNone(values["key"])

    def test_missing_value_before_declared_option(self):
        values, errors = _p().parse(["--key", "--verbose"])
        self.assertEqual(errors[0]["code"], "cli.arg.missing_value")
        self.assertEqual(errors[0]["argv_index"], 0)
        self.assertIsNone(values["key"])
        self.assertIs(values["verbose"], True)

    def test_flag_rejects_inline_value(self):
        values, errors = _p().parse(["--verbose=1"])
        self.assertEqual(errors[0]["code"], "cli.arg.flag_takes_no_value")
        self.assertIsNone(values["verbose"])

    def test_bool_word_is_not_int(self):
        values, errors = _p().parse(["--num", "true"])
        self.assertEqual(errors[0]["code"], "cli.arg.invalid_int")
        self.assertEqual(errors[0]["argv_index"], 1)
        self.assertIsNone(values["num"])
        self.assertNotEqual(values["num"], 1)

    def test_invalid_choice(self):
        parser = ArgParser("d", [Option("mode", "m", kind="choice",
                                        choices=("fast", "slow"))])
        _, errors = parser.parse(["--mode", "warp"])
        self.assertEqual(errors[0]["code"], "cli.arg.invalid_choice")
        self.assertEqual(errors[0]["params"]["value"], "warp")
        self.assertIn("fast", errors[0]["params"]["choices"])

    def test_all_errors_in_one_pass(self):
        _, errors = _p().parse(["--zzz", "--num", "true", "--key"])
        self.assertEqual(len(errors), 3)
        reasons = {e["code"].rsplit(".", 1)[1] for e in errors}
        self.assertEqual(reasons, {"unknown_option", "invalid_int",
                                   "missing_value"})
        self.assertEqual([e["argv_index"] for e in errors], [0, 2, 3])

    def test_error_shape_is_fixed(self):
        _, errors = _p().parse(["--zzz"])
        self.assertEqual(set(errors[0]), {"code", "argv_index",
                                          "name", "params"})
        self.assertTrue(errors[0]["code"].startswith("cli.arg."))

    def test_negative_value_inline(self):
        values, errors = _p().parse(["--num=-1"])
        self.assertEqual(values["num"], -1)
        self.assertEqual(errors, [])

    def test_negative_value_attached_short(self):
        values, errors = _p().parse(["-n-1"])
        self.assertEqual(values["num"], -1)
        self.assertEqual(errors, [])

    def test_negative_value_separate(self):
        # -1 不是已声明的短选项，值位优先，按值处理
        values, errors = _p().parse(["--num", "-1"])
        self.assertEqual(values["num"], -1)
        self.assertEqual(errors, [])

    def test_parse_never_raises_on_weird_argv(self):
        values, errors = _p().parse(["--", "-", "--=x", "-z"])
        self.assertIsInstance(values, dict)
        self.assertIsInstance(errors, list)


class RepeatTest(unittest.TestCase):
    """repeat 四态语义分开。"""

    def test_error_reports_both_indices(self):
        parser = ArgParser("d", [Option("out", "o", kind="str")])
        values, errors = parser.parse(["--out", "a", "--out", "b"])
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["code"], "cli.arg.duplicate_option")
        self.assertEqual(errors[0]["argv_index"], 3)      # 第二次的值
        self.assertEqual(errors[0]["params"], {"first": 0, "second": 2})
        self.assertEqual(values["out"], "a")              # 保留第一次

    def test_last(self):
        parser = ArgParser("d", [Option("out", "o", repeat="last")])
        values, errors = parser.parse(["--out", "a", "--out", "b"])
        self.assertEqual(values["out"], "b")
        self.assertEqual(errors, [])

    def test_first(self):
        parser = ArgParser("d", [Option("out", "o", repeat="first")])
        values, errors = parser.parse(["--out", "a", "--out", "b"])
        self.assertEqual(values["out"], "a")
        self.assertEqual(errors, [])

    def test_append_order(self):
        parser = ArgParser("d", [Option("tag", "t", repeat="append")])
        values, errors = parser.parse(["-t", "a", "-t", "b", "-t", "c"])
        self.assertEqual(values["tag"], ["a", "b", "c"])
        self.assertEqual(errors, [])

    def test_append_absent_is_none(self):
        parser = ArgParser("d", [Option("tag", "t", repeat="append")])
        values, _ = parser.parse([])
        self.assertIsNone(values["tag"])

    def test_duplicate_flag_under_error(self):
        values, errors = _p().parse(["--verbose", "--verbose"])
        self.assertEqual(errors[0]["code"], "cli.arg.duplicate_option")
        self.assertIs(values["verbose"], True)


class RequiredTest(unittest.TestCase):

    def test_missing_required(self):
        parser = ArgParser("d", [Option("input", "i", kind="path",
                                        required=True)])
        values, errors = parser.parse([])
        self.assertEqual(errors[0]["code"], "cli.arg.missing_required")
        self.assertEqual(errors[0]["argv_index"], -1)
        self.assertEqual(errors[0]["name"], "--input")
        self.assertIsNone(values["input"])

    def test_required_satisfied(self):
        parser = ArgParser("d", [Option("input", "i", kind="path",
                                        required=True)])
        values, errors = parser.parse(["-i", "x"])
        self.assertEqual(values["input"], "x")
        self.assertEqual(errors, [])


class KindTest(unittest.TestCase):

    def test_float(self):
        parser = ArgParser("d", [Option("ratio", "r", kind="float")])
        values, errors = parser.parse(["--ratio", "1"])
        self.assertEqual(values["ratio"], 1.0)
        self.assertIsInstance(values["ratio"], float)
        self.assertEqual(errors, [])

    def test_float_rejects_words(self):
        parser = ArgParser("d", [Option("ratio", "r", kind="float")])
        _, errors = parser.parse(["--ratio", "nan"])
        self.assertEqual(errors[0]["code"], "cli.arg.invalid_float")

    def test_path_expands_home(self):
        parser = ArgParser("d", [Option("out", "o", kind="path")])
        values, errors = parser.parse(["--out", "~/x"])
        self.assertNotEqual(values["out"], "~/x")
        self.assertTrue(values["out"].startswith(os.path.expanduser("~")))
        self.assertEqual(errors, [])

    def test_path_plain_unchanged(self):
        parser = ArgParser("d", [Option("out", "o", kind="path")])
        values, _ = parser.parse(["--out", os.path.join("a", "b")])
        self.assertEqual(values["out"], os.path.join("a", "b"))

    def test_choice_ok(self):
        parser = ArgParser("d", [Option("mode", "m", kind="choice",
                                        choices=("fast", "slow"))])
        values, errors = parser.parse(["--mode", "fast"])
        self.assertEqual(values["mode"], "fast")
        self.assertEqual(errors, [])


class HelpTest(unittest.TestCase):
    """帮助文本由声明推导，而不是另写一份。"""

    def _parser(self):
        return ArgParser("demo", [
            Option("input", "i", kind="path", required=True,
                   help_key="probe.input"),
            Option("mode", "m", kind="choice", choices=("fast", "slow"),
                   help_key="probe.mode"),
            Option("verbose", "v", kind="flag", help_key="probe.verbose"),
        ])

    def test_usage_lists_required(self):
        text = self._parser().usage()
        self.assertIn("demo", text)
        self.assertIn("--input <path>", text)

    def test_help_columns_aligned(self):
        lines = self._parser().help_text().splitlines()
        alpha = next(l for l in lines if "probe.input" in l)
        beta = next(l for l in lines if "probe.mode" in l)
        gamma = next(l for l in lines if "probe.verbose" in l)
        positions = {alpha.index("probe.input"), beta.index("probe.mode"),
                     gamma.index("probe.verbose")}
        self.assertEqual(len(positions), 1)

    def test_help_lists_choice_values(self):
        text = self._parser().help_text()
        self.assertIn("fast|slow", text)

    def test_help_mentions_required(self):
        lines = self._parser().help_text().splitlines()
        line = next(l for l in lines if "probe.input" in l)
        self.assertIn("--input", line)      # help_key 取不到译文时显示 key

    def test_help_without_options(self):
        text = ArgParser("solo").help_text()
        self.assertIn("solo", text)
        self.assertGreaterEqual(len(text.splitlines()), 2)

    def test_errors_text_batch(self):
        parser = self._parser()
        _, errors = parser.parse(["--zzz", "--mode", "warp"])
        texts = parser.errors_text(errors)
        self.assertEqual(len(texts), len(errors))
        self.assertTrue(all(isinstance(t, str) and t for t in texts))


class I18nTest(unittest.TestCase):
    """错误/帮助文案必须走 i18n key，不许在代码里写死句子。"""

    KEY = "cli.arg.probe.template"

    def setUp(self):
        self._old = i18n._MESSAGES.get(self.KEY)
        i18n._MESSAGES[self.KEY] = {"en": "PROBE {name} @ {index}"}

    def tearDown(self):
        if self._old is None:
            i18n._MESSAGES.pop(self.KEY, None)
        else:
            i18n._MESSAGES[self.KEY] = self._old
        i18n.reset_override()

    def test_error_text_uses_i18n_key(self):
        i18n.set_language("en", persist=False)
        err = {"code": self.KEY, "argv_index": 3, "name": "--x", "params": {}}
        self.assertEqual(error_text(err), "PROBE --x @ 3")

    def test_error_text_fallback_when_key_missing(self):
        i18n.set_language("de", persist=False)
        err = {"code": "cli.arg.unknown_option", "argv_index": 0,
               "name": "--zzz", "params": {"argv": "--zzz"}}
        text = error_text(err)
        self.assertIn("--zzz", text)
        self.assertNotEqual(text, err["code"])

    def test_every_code_has_english_fallback(self):
        codes = [
            "cli.arg.unknown_option", "cli.arg.missing_value",
            "cli.arg.flag_takes_no_value", "cli.arg.invalid_int",
            "cli.arg.invalid_float", "cli.arg.invalid_choice",
            "cli.arg.duplicate_option", "cli.arg.missing_required",
            "cli.arg.usage.line", "cli.arg.usage.options",
            "cli.arg.usage.args", "cli.arg.help.options",
            "cli.arg.help.double_dash", "cli.arg.help.required",
            "cli.arg.help.none",
        ]
        from xlly_harness.cli import arg_parser as mod
        for code in codes:
            self.assertIn(code, mod._EN)
            self.assertTrue(mod._EN[code])


if __name__ == "__main__":
    unittest.main(verbosity=2)
