# -*- coding: utf-8 -*-
"""log_levels 回归：级别边界 / 阈值继承 / 深度上限 / 保留字段 / 脱敏钩子 / 排序。

运行：
    python -m unittest tests.log_levels_test -v
    python tests/log_levels_test.py

验收口径（与任务书逐条对应）：
  1. 五级 TRACE/DEBUG/INFO/WARN/ERROR；OFF 与 NOTSET 语义不同，各有断言；
  2. 过滤用 ``>=``：阈值 WARN 时 ERROR 仍然通过；
  3. 记录为单行 JSON，键排序稳定（同内容两种插入顺序逐字节相同）；
  4. ``ensure_ascii`` 两种取值都能渲染，且行为可区分；
  5. 嵌套深度上限默认 6，超限处整棵子树替换为 ``"<depth-exceeded>"``；
  6. 脱敏钩子默认恒等；抛异常时降级为原文并累加失败计数；
  7. 保留字段 ``ts``/``level``/``msg`` 不可被 extras 覆盖，冲突抛结构化错误；
  8. 不读时钟：``ts`` 原样透传（字符串时间戳也不会被改写）。

本测试只读被测模块、不写盘；``XLLY_DATA`` 指向仓库内 ``.selftest`` 私有根，
``XLLY_LANG`` 固定 en，避免共享全局数据根与语言环境导致断言漂移。
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from _testpath import tmpdir  # noqa: E402

os.environ["XLLY_DATA"] = tmpdir("log_levels")
os.environ["XLLY_LANG"] = "en"

from xlly_harness.core import log_levels as LOG  # noqa: E402


def _deep(value, wraps):
    """把 ``value`` 依次包进 ``wraps`` 层 ``{"x": ...}``，返回最外层。"""
    node = value
    for _ in range(wraps):
        node = {"x": node}
    return node


class LevelValuesTest(unittest.TestCase):
    """级别数值、别名与非法值。"""

    def test_record_levels_numeric_order(self):
        self.assertLess(LOG.TRACE, LOG.DEBUG)
        self.assertLess(LOG.DEBUG, LOG.INFO)
        self.assertLess(LOG.INFO, LOG.WARN)
        self.assertLess(LOG.WARN, LOG.ERROR)

    def test_off_and_notset_are_not_synonyms(self):
        # OFF 全关、NOTSET 继承；若两者是同一个数，下面四条必有至少一条不成立。
        self.assertNotEqual(LOG.OFF, LOG.NOTSET)
        self.assertGreater(LOG.OFF, LOG.ERROR)
        self.assertLess(LOG.NOTSET, LOG.TRACE)
        self.assertEqual(LOG.OFF, 100)
        self.assertEqual(LOG.NOTSET, 0)

    def test_levels_tuple_matches_values(self):
        self.assertEqual(LOG.LEVELS, ("TRACE", "DEBUG", "INFO", "WARN", "ERROR"))
        for name in LOG.LEVELS + LOG.THRESHOLDS:
            self.assertEqual(LOG.level_name(LOG.LEVEL_VALUES[name]), name)

    def test_parse_accepts_names_any_case(self):
        self.assertEqual(LOG.parse_level("warn"), LOG.WARN)
        self.assertEqual(LOG.parse_level("  Error  "), LOG.ERROR)
        self.assertEqual(LOG.parse_level("not-set"), LOG.NOTSET)

    def test_parse_accepts_aliases(self):
        self.assertEqual(LOG.parse_level("WARNING"), LOG.WARN)
        self.assertEqual(LOG.parse_level("critical"), LOG.ERROR)
        self.assertEqual(LOG.parse_level("information"), LOG.INFO)

    def test_parse_accepts_known_ints(self):
        for name, value in LOG.LEVEL_VALUES.items():
            self.assertEqual(LOG.parse_level(value), value)
            self.assertEqual(LOG.level_name(value), name)

    def test_parse_rejects_unknown_name(self):
        with self.assertRaises(LOG.LogLevelError) as ctx:
            LOG.parse_level("LOUD")
        self.assertEqual(ctx.exception.value, "LOUD")
        self.assertNotEqual(str(ctx.exception), "core.log_levels.err.bad_level")

    def test_parse_rejects_unknown_int(self):
        with self.assertRaises(LOG.LogLevelError):
            LOG.parse_level(99)

    def test_parse_rejects_bool(self):
        # bool 是 int 子类，True 会悄悄等价于 1；必须显式拒绝。
        with self.assertRaises(LOG.LogLevelError):
            LOG.parse_level(True)

    def test_parse_rejects_float(self):
        with self.assertRaises(LOG.LogLevelError):
            LOG.parse_level(30.0)

    def test_is_record_level(self):
        for name in LOG.LEVELS:
            self.assertTrue(LOG.is_record_level(name))
        self.assertFalse(LOG.is_record_level("OFF"))
        self.assertFalse(LOG.is_record_level("NOTSET"))
        self.assertFalse(LOG.is_record_level("NOPE"))


class ThresholdTest(unittest.TestCase):
    """NOTSET 继承父级；OFF 不继承。"""

    def test_notset_inherits_parent_warn(self):
        self.assertEqual(LOG.resolve_threshold(LOG.NOTSET, LOG.WARN), LOG.WARN)

    def test_notset_without_parent_defaults_info(self):
        self.assertEqual(LOG.resolve_threshold(LOG.NOTSET), LOG.DEFAULT_THRESHOLD)
        self.assertEqual(LOG.resolve_threshold(LOG.NOTSET), LOG.INFO)

    def test_off_does_not_inherit_parent(self):
        # 同样是「子级设阈值」，OFF 与 NOTSET 的结果必须相反。
        self.assertEqual(LOG.resolve_threshold(LOG.OFF, LOG.WARN), LOG.OFF)

    def test_notset_inherits_off_parent(self):
        self.assertEqual(LOG.resolve_threshold(LOG.NOTSET, LOG.OFF), LOG.OFF)

    def test_notset_parent_notset_defaults_info(self):
        self.assertEqual(LOG.resolve_threshold(LOG.NOTSET, LOG.NOTSET), LOG.INFO)


class FilterTest(unittest.TestCase):
    """过滤边界：>= 而不是 ==。"""

    def test_warn_threshold_allows_error(self):
        # 任务书点名的一条：设成 WARN 时 ERROR 仍通过。
        self.assertTrue(LOG.should_log("ERROR", "WARN"))

    def test_warn_threshold_drops_info(self):
        self.assertFalse(LOG.should_log("INFO", "WARN"))

    def test_threshold_is_inclusive(self):
        self.assertTrue(LOG.should_log("WARN", "WARN"))

    def test_trace_threshold_allows_everything(self):
        for name in LOG.LEVELS:
            self.assertTrue(LOG.should_log(name, "TRACE"))

    def test_off_threshold_drops_everything(self):
        for name in LOG.LEVELS:
            self.assertFalse(LOG.should_log(name, "OFF"))
        self.assertFalse(LOG.should_log("ERROR", "OFF"))

    def test_notset_child_inherits_warn(self):
        self.assertFalse(LOG.should_log("INFO", "NOTSET", parent="WARN"))
        self.assertTrue(LOG.should_log("ERROR", "NOTSET", parent="WARN"))

    def test_off_child_blocks_despite_parent_warn(self):
        self.assertFalse(LOG.should_log("ERROR", "OFF", parent="WARN"))

    def test_threshold_levels_never_pass_as_record_levels(self):
        self.assertFalse(LOG.should_log("NOTSET", "TRACE"))
        self.assertFalse(LOG.should_log("OFF", "TRACE"))


class RecordShapeTest(unittest.TestCase):
    """记录形状、保留字段与键归一。"""

    def test_reserved_fields_sorted_and_level_canonical(self):
        rec = LOG.build_record(1, "warning", "hello", {"z": 2, "a": 3})
        self.assertEqual(list(rec), sorted(rec))
        self.assertEqual(rec["level"], "WARN")
        self.assertEqual(rec["msg"], "hello")
        self.assertEqual(rec["ts"], 1)
        # extras 平铺在顶层，不嵌套进 "extras"。
        self.assertEqual(rec["a"], 3)
        self.assertEqual(rec["z"], 2)
        self.assertNotIn("extras", rec)

    def test_ts_passed_through_verbatim(self):
        stamp = "2026-11-10T12:00:00Z"
        rec = LOG.build_record(stamp, "INFO", "m")
        self.assertEqual(rec["ts"], stamp)

    def test_non_str_keys_normalized(self):
        rec = LOG.build_record(0, "INFO", "m", {7: "seven"})
        self.assertEqual(rec["7"], "seven")

    def test_reserved_conflict_single(self):
        with self.assertRaises(LOG.ReservedFieldError) as ctx:
            LOG.build_record(0, "INFO", "m", {"ts": 999})
        self.assertEqual(ctx.exception.fields, ("ts",))
        self.assertIn("ts", str(ctx.exception))

    def test_reserved_conflict_collects_all(self):
        with self.assertRaises(LOG.ReservedFieldError) as ctx:
            LOG.build_record(0, "INFO", "m", {"msg": "x", "ts": 1, "level": "INFO"})
        self.assertEqual(ctx.exception.fields, ("level", "msg", "ts"))

    def test_reserved_error_is_log_error(self):
        with self.assertRaises(LOG.LogError):
            LOG.build_record(0, "INFO", "m", {"msg": "x"})

    def test_msg_must_be_str(self):
        with self.assertRaises(LOG.RecordError):
            LOG.build_record(0, "INFO", {"not": "str"})

    def test_extras_must_be_mapping(self):
        with self.assertRaises(LOG.RecordError):
            LOG.build_record(0, "INFO", "m", ["a", "b"])

    def test_duplicate_key_after_normalization(self):
        # 7 与 "7" 归一后撞键：必须报错，不能静默丢一个。
        with self.assertRaises(LOG.RecordError):
            LOG.build_record(0, "INFO", "m", {7: "a", "7": "b"})

    def test_nested_reserved_key_is_allowed(self):
        # 保留字段只约束顶层；payload 自己的 "level" 字段是业务数据。
        rec = LOG.build_record(0, "INFO", "m", {"outer": {"level": "x"}})
        self.assertEqual(rec["outer"]["level"], "x")

    def test_build_rejects_off(self):
        with self.assertRaises(LOG.LogLevelError):
            LOG.build_record(0, "OFF", "m")

    def test_build_rejects_notset(self):
        with self.assertRaises(LOG.LogLevelError):
            LOG.build_record(0, "NOTSET", "m")


class DepthTest(unittest.TestCase):
    """嵌套深度上限。"""

    def test_depth_within_limit_kept(self):
        value = _deep("leaf", 3)
        rec = LOG.build_record(0, "INFO", "m", {"root": value})
        self.assertEqual(rec["root"], value)

    def test_depth_exceeded_replaces_subtree(self):
        rec = LOG.build_record(0, "INFO", "m",
                               {"root": _deep("leaf", 5)}, max_depth=2)
        self.assertEqual(rec["root"], {"x": {"x": LOG.DEPTH_EXCEEDED}})

    def test_default_max_depth_is_six(self):
        rec = LOG.build_record(0, "INFO", "m", {"root": _deep("leaf", 10)})
        node = rec["root"]
        for _ in range(LOG.DEFAULT_MAX_DEPTH):
            self.assertIsInstance(node, dict)
            node = node["x"]
        self.assertEqual(node, LOG.DEPTH_EXCEEDED)

    def test_depth_list_element_replaced_parent_kept(self):
        rec = LOG.build_record(0, "INFO", "m", {"xs": [1, [2]]}, max_depth=2)
        # 父列表长度不变，只有超限元素被替换，不是把列表截断。
        self.assertEqual(rec["xs"], [1, [LOG.DEPTH_EXCEEDED]])

    def test_max_depth_zero(self):
        rec = LOG.build_record(0, "INFO", "m", {"a": 1}, max_depth=0)
        self.assertEqual(rec["a"], LOG.DEPTH_EXCEEDED)
        self.assertIn("a", rec)

    def test_negative_max_depth_rejected(self):
        with self.assertRaises(LOG.RecordError):
            LOG.build_record(0, "INFO", "m", max_depth=-1)

    def test_bool_max_depth_rejected(self):
        with self.assertRaises(LOG.RecordError):
            LOG.build_record(0, "INFO", "m", max_depth=True)


class RedactionTest(unittest.TestCase):
    """可插拔脱敏钩子。"""

    def test_default_identity(self):
        rec = LOG.build_record(0, "INFO", "secret msg", {"a": "secret"})
        self.assertEqual(rec["msg"], "secret msg")
        self.assertEqual(rec["a"], "secret")

    def test_hook_applies_to_msg_and_string_leaves(self):
        guard = LOG.Redactor(lambda s: s.replace("secret", "***"))
        rec = LOG.build_record(0, "INFO", "secret msg",
                               {"a": "secret", "n": 1}, redactor=guard)
        self.assertEqual(rec["msg"], "*** msg")
        self.assertEqual(rec["a"], "***")
        self.assertEqual(rec["n"], 1)
        self.assertEqual(guard.failures, 0)

    def test_hook_exception_degrades_and_counts(self):
        def hook(text):
            if "boom" in text:
                raise RuntimeError("redactor exploded")
            return text.replace("secret", "***")

        guard = LOG.Redactor(hook)
        rec = LOG.build_record(0, "INFO", "secret msg",
                               {"a": "secret", "b": "boom", "c": "boom2",
                                "d": 5}, redactor=guard)
        self.assertEqual(rec["msg"], "*** msg")
        self.assertEqual(rec["a"], "***")
        # 失败处保留原文，整条日志不能因脱敏失败而丢。
        self.assertEqual(rec["b"], "boom")
        self.assertEqual(rec["c"], "boom2")
        self.assertEqual(rec["d"], 5)
        self.assertEqual(guard.failures, 2)

    def test_hook_non_str_counts_failure(self):
        guard = LOG.Redactor(lambda s: None)
        rec = LOG.build_record(0, "INFO", "msg", {"a": "x"}, redactor=guard)
        self.assertEqual(rec["msg"], "msg")
        self.assertEqual(rec["a"], "x")
        self.assertEqual(guard.failures, 2)

    def test_hook_not_callable_raises(self):
        with self.assertRaises(LOG.LogError):
            LOG.Redactor(123)
        with self.assertRaises(LOG.LogError):
            LOG.build_record(0, "INFO", "m", redactor=123)

    def test_bare_callable_auto_wrapped(self):
        rec = LOG.build_record(0, "INFO", "m", redactor=lambda s: s.upper())
        self.assertEqual(rec["msg"], "M")

    def test_hook_does_not_touch_keys_numbers_or_ts(self):
        guard = LOG.Redactor(lambda s: "REDACTED")
        rec = LOG.build_record("ts-1", "INFO", "m", {"name": "v", "n": 9},
                               redactor=guard)
        self.assertEqual(rec["name"], "REDACTED")
        self.assertEqual(rec["n"], 9)
        self.assertEqual(rec["ts"], "ts-1")
        self.assertIn("name", rec)

    def test_reset_clears_failures(self):
        guard = LOG.Redactor(lambda s: 1 / 0)
        LOG.build_record(0, "INFO", "m", redactor=guard)
        self.assertEqual(guard.failures, 1)
        guard.reset()
        self.assertEqual(guard.failures, 0)


class RenderTest(unittest.TestCase):
    """单行 JSON、键排序、编码开关。"""

    def test_single_line_json(self):
        text = LOG.format_record(0, "INFO", "m", {"a": 1})
        self.assertNotIn("\n", text)
        self.assertEqual(json.loads(text),
                         {"a": 1, "level": "INFO", "msg": "m", "ts": 0})

    def test_render_key_order_sorted(self):
        text = LOG.render({"z": 1, "a": 2, "m": 3})
        self.assertEqual(text, '{"a":2,"m":3,"z":1}')

    def test_stable_bytes_across_insertion_orders(self):
        first = {"ts": 1, "level": "INFO", "msg": "m", "session": "s", "n": 2}
        second = {"n": 2, "session": "s", "msg": "m", "level": "INFO", "ts": 1}
        self.assertEqual(LOG.render(first), LOG.render(second))

    def test_ensure_ascii_true_makes_ascii(self):
        text = LOG.render({"msg": "中文"}, ensure_ascii=True)
        self.assertIn("\\u4e2d", text)
        self.assertTrue(all(ord(ch) < 128 for ch in text))

    def test_ensure_ascii_false_keeps_chinese(self):
        text = LOG.render({"msg": "中文"}, ensure_ascii=False)
        self.assertIn("中文", text)

    def test_newline_in_msg_stays_single_line(self):
        text = LOG.format_record(0, "INFO", "line1\nline2")
        self.assertNotIn("\n", text)
        self.assertEqual(json.loads(text)["msg"], "line1\nline2")

    def test_non_finite_floats_normalized(self):
        rec = LOG.build_record(0, "INFO", "m",
                               {"nan": float("nan"), "inf": float("inf"),
                                "neg": float("-inf")})
        self.assertEqual(rec["nan"], "NaN")
        self.assertEqual(rec["inf"], "Infinity")
        self.assertEqual(rec["neg"], "-Infinity")
        self.assertIn('"nan":"NaN"', LOG.render(rec))

    def test_render_rejects_non_mapping(self):
        with self.assertRaises(LOG.RecordError):
            LOG.render(["not", "a", "record"])

    def test_render_rejects_unserializable(self):
        with self.assertRaises(LOG.RecordError):
            LOG.render({"bad": object()})

    def test_format_record_end_to_end(self):
        guard = LOG.Redactor(lambda s: s.replace("pw", "**"))
        text = LOG.format_record(0, "ERROR", "pw leaked", {"pw": "pw"},
                                 redactor=guard, max_depth=1)
        parsed = json.loads(text)
        self.assertEqual(parsed["level"], "ERROR")
        self.assertEqual(parsed["msg"], "** leaked")
        self.assertEqual(parsed["pw"], "**")
        self.assertEqual(json.loads(text), dict(sorted(parsed.items())))


if __name__ == "__main__":
    unittest.main(verbosity=2)
