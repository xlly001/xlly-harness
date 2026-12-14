# -*- coding: utf-8 -*-
"""``core/config_hot_reload.py`` 契约回归（纯标准库、离线、不落盘）。

运行：
    python tests/config_hot_reload_test.py
    python -m unittest tests.config_hot_reload_test -v

覆盖的不变量
------------
- 校验失败保留旧配置，**绝不**回落默认值；
- 值比较按类型严格：``1`` / ``"1"`` / ``True`` 两两不相等（``1 == True`` 是
  Python 的坑，必须显式拦住）；
- 失败路径不允许部分应用：非法的候选不能把任何合法键漏进当前配置；
- 版本回退显式拒绝并给出稳定 code；版本相等允许但带 warning；
- 历史只记已应用变更，默认 8 条，超出 FIFO 丢弃并累计计数；
- mtime / changed 全部由调用方传入，模块不读文件、不读时钟；
- 空配置替换为非空、非空替换为空都是合法整体替换；
- i18n 词条 10 语种齐全、占位符跨语种一致。

本文件不登记进 ``tests/run_quick.py``（该文件属禁改清单，由集成 owner 决定）。
"""
import ast
import json
import os
import re
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402

ROOT = _testpath.ROOT
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import config_hot_reload as C  # noqa: E402
from xlly_harness.i18n import LANGS  # noqa: E402


def _message(text):
    """构造一条「调用方自由文本」问题，用于让校验必然失败。"""
    return C.ConfigIssue(C.ISSUE_VALIDATOR_MESSAGE, {"message": text})


def _reject(text="bad"):
    """返回一个总是拒绝的校验器。"""
    def _validator(_config):
        return [_message(text)]
    return _validator


class StrictEqualityTestCase(unittest.TestCase):
    """``strict_equal``：类型不同的值永不相等。"""

    def test_int_string_bool_are_pairwise_distinct(self):
        self.assertFalse(C.strict_equal(1, "1"))
        self.assertFalse(C.strict_equal(1, True))
        self.assertFalse(C.strict_equal("1", True))
        # Python 原生比较会把前两者判成相等，这里必须反过来。
        self.assertTrue(1 == True)
        self.assertFalse(C.strict_equal(1, True))

    def test_same_type_values_equal(self):
        self.assertTrue(C.strict_equal(1, 1))
        self.assertTrue(C.strict_equal("1", "1"))
        self.assertTrue(C.strict_equal(True, True))
        self.assertTrue(C.strict_equal(None, None))

    def test_int_and_float_are_distinct(self):
        self.assertFalse(C.strict_equal(1, 1.0))
        self.assertFalse(C.strict_equal(0, 0.0))

    def test_nested_containers_compare_recursively(self):
        self.assertTrue(C.strict_equal({"a": [1, {"b": 2}]},
                                       {"a": [1, {"b": 2}]}))
        self.assertFalse(C.strict_equal({"a": [1]}, {"a": [True]}))

    def test_dict_key_order_does_not_matter(self):
        self.assertTrue(C.strict_equal({"a": 1, "b": 2}, {"b": 2, "a": 1}))

    def test_set_elements_are_type_strict(self):
        self.assertTrue(C.strict_equal({1, 2}, {2, 1}))
        self.assertFalse(C.strict_equal({1}, {True}))


class DetectChangeTestCase(unittest.TestCase):
    """变化判定优先级：显式 changed > mtime > 快照严格比较。"""

    def test_explicit_changed_wins_over_snapshots(self):
        self.assertFalse(C.detect_change({"a": 1}, {"a": 2}, changed=False))
        self.assertTrue(C.detect_change({"a": 1}, {"a": 1}, changed=True))

    def test_equal_mtime_means_unchanged(self):
        self.assertFalse(C.detect_change({"a": 1}, {"a": 2},
                                         old_mtime=10.0, new_mtime=10.0))

    def test_different_mtime_means_changed(self):
        self.assertTrue(C.detect_change({"a": 1}, {"a": 1},
                                        old_mtime=10.0, new_mtime=11.0))

    def test_snapshot_fallback_is_type_strict(self):
        self.assertTrue(C.detect_change({"v": 1}, {"v": True}))
        self.assertFalse(C.detect_change({"v": 1}, {"v": 1}))


class DiffTestCase(unittest.TestCase):
    """diff 三组：added / removed / changed（含旧值与新值）。"""

    def test_added_only(self):
        diff = C.diff_configs({"a": 1}, {"a": 1, "b": 2})
        self.assertEqual(diff.added, {"b": 2})
        self.assertEqual(diff.removed, {})
        self.assertEqual(diff.changed, {})

    def test_removed_only(self):
        diff = C.diff_configs({"a": 1, "b": 2}, {"a": 1})
        self.assertEqual(diff.removed, {"b": 2})
        self.assertEqual(diff.added, {})
        self.assertEqual(diff.changed, {})

    def test_changed_gives_old_and_new(self):
        diff = C.diff_configs({"a": 1}, {"a": 2})
        self.assertEqual(diff.changed, {"a": (1, 2)})
        self.assertEqual(diff.to_dict()["changed"],
                         {"a": {"old": 1, "new": 2}})

    def test_empty_diff_when_equal(self):
        self.assertTrue(C.diff_configs({"a": [1]}, {"a": [1]}).is_empty())

    def test_nested_change_reports_top_level_key(self):
        diff = C.diff_configs({"n": {"x": 1}}, {"n": {"x": 2}})
        self.assertEqual(diff.changed, {"n": ({"x": 1}, {"x": 2})})
        self.assertEqual(diff.added, {})
        self.assertEqual(diff.removed, {})

    def test_int_to_bool_is_changed_not_equal(self):
        diff = C.diff_configs({"v": 1}, {"v": True})
        self.assertEqual(diff.changed, {"v": (1, True)})
        self.assertFalse(diff.is_empty())


class ReloadCoreTestCase(unittest.TestCase):
    """三段式的成功与失败路径。"""

    def test_valid_candidate_replaces_atomically(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 1, "b": 2}, version=2, new_mtime=2.0)
        self.assertTrue(result.applied)
        self.assertEqual(result.code, C.CODE_APPLIED)
        self.assertEqual(reloader.current, {"a": 1, "b": 2})
        snapshot = reloader.snapshot()
        self.assertEqual(snapshot.version, 2)
        self.assertEqual(snapshot.mtime, 2.0)
        self.assertEqual(result.diff.added, {"b": 2})

    def test_invalid_candidate_keeps_old_config(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1,
                                       validator=_reject())
        result = reloader.reload({"a": 2, "b": 3}, version=2)
        self.assertFalse(result.applied)
        self.assertEqual(result.code, C.CODE_INVALID)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(reloader.current, {"a": 1})
        self.assertEqual(reloader.snapshot().version, 1)
        # 绝不回落默认值：当前配置既不是 {}，也没有混入候选键。
        self.assertNotEqual(reloader.current, {})
        self.assertNotIn("b", reloader.current)

    def test_invalid_candidate_does_not_partially_apply(self):
        reloader = C.ConfigHotReloader({"a": 1, "z": 9}, version=1,
                                       validator=_reject())
        reloader.reload({"a": 2, "y": 8}, version=2)
        self.assertEqual(reloader.current, {"a": 1, "z": 9})

    def test_validator_exception_keeps_old_config(self):
        def _boom(_config):
            raise RuntimeError("validator exploded")

        reloader = C.ConfigHotReloader({"a": 1}, version=1,
                                       validator=_boom)
        result = reloader.reload({"a": 2}, version=2)
        self.assertFalse(result.applied)
        self.assertEqual(result.code, C.CODE_INVALID)
        self.assertEqual(result.errors[0].code, C.ISSUE_VALIDATOR_RAISED)
        self.assertEqual(reloader.current, {"a": 1})

    def test_uncopyable_candidate_rejected_with_copy_failed(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": threading.Lock()}, version=2)
        self.assertFalse(result.applied)
        self.assertEqual(result.code, C.CODE_COPY_FAILED)
        self.assertEqual(result.errors[0].code, C.CODE_COPY_FAILED)
        self.assertEqual(reloader.current, {"a": 1})

    def test_validator_mutation_does_not_reach_committed_config(self):
        def _mutating(config):
            config["a"] = 999
            return []

        reloader = C.ConfigHotReloader({"a": 1}, version=1,
                                       validator=_mutating)
        result = reloader.reload({"a": 2}, version=2)
        self.assertTrue(result.applied)
        self.assertEqual(reloader.current, {"a": 2})

    def test_full_validation_collects_all_errors(self):
        validator = C.schema_validator(
            {"port": int, "name": str},
            required=("name", "url"),
            allow_unknown=False,
        )
        reloader = C.ConfigHotReloader({}, version=1, validator=validator)
        result = reloader.reload({"port": "8080", "extra": 1}, version=2)
        codes = sorted(issue.code for issue in result.errors)
        self.assertEqual(codes, sorted([
            C.ISSUE_MISSING_KEY, C.ISSUE_MISSING_KEY,
            C.ISSUE_TYPE_MISMATCH, C.ISSUE_UNKNOWN_KEY,
        ]))
        self.assertEqual(reloader.current, {})

    def test_schema_rejects_bool_for_int(self):
        validator = C.schema_validator({"port": int})
        issues = validator({"port": True})
        self.assertEqual(issues[0].code, C.ISSUE_TYPE_MISMATCH)

    def test_non_mapping_candidate_rejected(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload([("a", 2)], version=2)
        self.assertFalse(result.applied)
        self.assertEqual(result.code, C.CODE_NOT_MAPPING)
        self.assertEqual(result.errors[0].code, C.CODE_NOT_MAPPING)
        self.assertEqual(reloader.current, {"a": 1})

    def test_empty_config_can_replace_non_empty(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({}, version=2)
        self.assertTrue(result.applied)
        self.assertEqual(reloader.current, {})
        self.assertEqual(result.diff.removed, {"a": 1})

    def test_non_empty_config_can_replace_empty(self):
        reloader = C.ConfigHotReloader({}, version=0)
        result = reloader.reload({"a": 1}, version=1)
        self.assertTrue(result.applied)
        self.assertEqual(reloader.current, {"a": 1})
        self.assertEqual(result.diff.added, {"a": 1})

    def test_snapshot_is_isolated_from_internal_state(self):
        reloader = C.ConfigHotReloader({"nested": {"x": 1}}, version=1)
        snapshot = reloader.snapshot()
        snapshot.values["nested"]["x"] = 999
        self.assertEqual(reloader.current, {"nested": {"x": 1}})
        current = reloader.current
        current["nested"]["x"] = 5
        self.assertEqual(reloader.current, {"nested": {"x": 1}})

    def test_default_validator_rejects_non_string_key(self):
        reloader = C.ConfigHotReloader({}, version=1)
        result = reloader.reload({1: "x"}, version=2)
        self.assertFalse(result.applied)
        self.assertEqual(result.errors[0].code, C.ISSUE_KEY_NOT_STRING)


class VersionTestCase(unittest.TestCase):
    """版本单调与版本号类型。"""

    def test_version_regression_rejected_with_code(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=3)
        result = reloader.reload({"a": 2}, version=2)
        self.assertFalse(result.applied)
        self.assertEqual(result.code, C.CODE_VERSION_REGRESSION)
        self.assertEqual(result.errors[0].code, C.CODE_VERSION_REGRESSION)
        self.assertEqual(reloader.snapshot().version, 3)
        self.assertEqual(reloader.current, {"a": 1})

    def test_version_equal_allowed_but_warns(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2}, version=1)
        self.assertTrue(result.applied)
        self.assertIn(C.WARNING_VERSION_NOT_ADVANCED, result.warnings)
        self.assertEqual(reloader.snapshot().version, 1)

    def test_version_bool_rejected(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2}, version=True)
        self.assertFalse(result.applied)
        self.assertEqual(result.code, C.CODE_VERSION_INVALID)
        self.assertEqual(reloader.current, {"a": 1})

    def test_version_string_rejected(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2}, version="3")
        self.assertEqual(result.code, C.CODE_VERSION_INVALID)

    def test_negative_version_rejected(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2}, version=-1)
        self.assertEqual(result.code, C.CODE_VERSION_INVALID)

    def test_version_missing_inherits_current(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=5)
        result = reloader.reload({"a": 2})
        self.assertTrue(result.applied)
        self.assertEqual(result.new_version, 5)
        self.assertEqual(reloader.snapshot().version, 5)

    def test_candidate_version_key_used(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2, "version": 4})
        self.assertTrue(result.applied)
        self.assertEqual(reloader.snapshot().version, 4)

    def test_explicit_version_overrides_candidate_key(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2, "version": 99}, version=2)
        self.assertTrue(result.applied)
        self.assertEqual(reloader.snapshot().version, 2)


class HistoryTestCase(unittest.TestCase):
    """变更历史：只记已应用、有限条、FIFO 丢弃并计数。"""

    def test_history_records_only_applied(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        reloader.reload({"a": 9}, version=2, validator=_reject())
        self.assertEqual(reloader.history(), ())
        reloader.reload({"a": 2}, version=2)
        self.assertEqual(len(reloader.history()), 1)
        self.assertEqual(reloader.history()[0].new_version, 2)

    def test_history_fifo_truncation_and_counter(self):
        reloader = C.ConfigHotReloader({}, version=0, history_limit=3)
        results = []
        for version in range(1, 6):
            results.append(reloader.reload({"k": version}, version=version))
        entries = reloader.history()
        self.assertEqual([entry.new_version for entry in entries], [3, 4, 5])
        self.assertEqual(reloader.stats()["history_dropped"], 2)
        self.assertNotIn(C.WARNING_HISTORY_TRUNCATED, results[2].warnings)
        self.assertIn(C.WARNING_HISTORY_TRUNCATED, results[3].warnings)
        self.assertIn(C.WARNING_HISTORY_TRUNCATED, results[4].warnings)

    def test_history_limit_must_be_positive(self):
        for bad in (0, -1, True):
            with self.assertRaises(ValueError):
                C.ConfigHotReloader({}, history_limit=bad)

    def test_history_is_isolated_from_caller_mutation(self):
        reloader = C.ConfigHotReloader({}, version=0)
        reloader.reload({"n": {"x": 1}}, version=1)
        entry = reloader.history()[0]
        entry.diff.added["n"]["x"] = 999
        self.assertEqual(reloader.history()[0].diff.added["n"]["x"], 1)


class GateTestCase(unittest.TestCase):
    """changed / mtime 由调用方传入；未变化时连校验都不跑。"""

    def test_changed_false_skips_validation(self):
        calls = []

        def _validator(config):
            calls.append(config)
            return [_message("should not run")]

        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2}, version=2, changed=False,
                                 validator=_validator)
        self.assertFalse(result.applied)
        self.assertEqual(result.code, C.CODE_UNCHANGED)
        self.assertEqual(calls, [])
        self.assertEqual(reloader.current, {"a": 1})

    def test_equal_mtime_skips_validation(self):
        calls = []
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload(
            {"a": 2}, version=2, old_mtime=100.0, new_mtime=100.0,
            validator=lambda cfg: calls.append(cfg) or [_message("no")])
        self.assertEqual(result.code, C.CODE_UNCHANGED)
        self.assertEqual(calls, [])

    def test_changed_true_overrides_equal_mtime(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2}, version=2,
                                 old_mtime=100.0, new_mtime=100.0,
                                 changed=True)
        self.assertTrue(result.applied)
        self.assertEqual(reloader.current, {"a": 2})

    def test_changed_false_with_uncopyable_candidate_stays_unchanged(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": threading.Lock()}, changed=False)
        self.assertEqual(result.code, C.CODE_UNCHANGED)
        self.assertEqual(reloader.current, {"a": 1})


class StatsAndSerializationTestCase(unittest.TestCase):
    """计数口径与结果可序列化。"""

    def test_stats_counters(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        reloader.reload({"a": 2}, version=2)
        reloader.reload({"a": 3}, version=3, validator=_reject())
        reloader.reload({"a": 2}, version=2, changed=False)
        stats = reloader.stats()
        self.assertEqual(stats["applied"], 1)
        self.assertEqual(stats["rejected"], 1)
        self.assertEqual(stats["unchanged"], 1)
        self.assertEqual(stats["history_size"], 1)

    def test_result_to_dict_is_json_serializable(self):
        reloader = C.ConfigHotReloader({"a": 1}, version=1)
        result = reloader.reload({"a": 2, "b": [1, 2]}, version=2)
        text = json.dumps(result.to_dict(), ensure_ascii=False)
        self.assertIn('"added"', text)
        self.assertIn('"message_key"', text)
        self.assertIn("core.config_hot_reload.code.applied", text)


class I18NTestCase(unittest.TestCase):
    """词条块：10 语种齐全、占位符跨语种一致。"""

    _PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")

    def test_all_message_keys_have_ten_langs(self):
        codes = [name for name in C.__all__
                 if name.startswith(("CODE_", "ISSUE_", "WARNING_"))]
        keys = {C.message_key(getattr(C, name)) for name in codes}
        self.assertTrue(keys)
        self.assertNotIn("", keys)
        self.assertEqual(keys, set(C.I18N_ENTRIES))
        for key, langs in C.I18N_ENTRIES.items():
            self.assertEqual(set(langs), set(LANGS), key)
            for lang, text in langs.items():
                self.assertTrue(text.strip(), "%s/%s" % (key, lang))

    def test_placeholders_consistent_across_langs(self):
        for key, langs in C.I18N_ENTRIES.items():
            reference = set(self._PLACEHOLDER.findall(langs["zh"]))
            for lang, text in langs.items():
                self.assertEqual(set(self._PLACEHOLDER.findall(text)),
                                 reference, "%s/%s" % (key, lang))


class SourceHygieneTestCase(unittest.TestCase):
    """模块自身不读文件、不读时钟、不写平台分支。"""

    @classmethod
    def setUpClass(cls):
        cls.path = C.__file__
        with open(cls.path, encoding="utf-8") as handle:
            cls.source = handle.read()
        cls.tree = ast.parse(cls.source)

    def test_no_clock_or_filesystem_imports(self):
        imported = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertFalse(imported & {"os", "time", "pathlib", "datetime",
                                      "platform"})

    def test_no_platform_branch_literals(self):
        attributes = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                attributes.add("%s.%s" % (node.value.id, node.attr))
        self.assertFalse(attributes & {"os.name", "sys.platform",
                                       "platform.system"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
