# -*- coding: utf-8 -*-
"""插件清单结构化校验（``core/plugin_manifest.py``）契约回归。

运行：
    python -m unittest tests.plugin_manifest_test -v

覆盖契约：
  · 错误是 ``(code, path, message)`` 三元组，``path`` 精确到字段，
    含需求点名的 ``capabilities.translate.params[2]``；
  · 版本按 ``(major, minor, patch)`` 整数元组比较：字符串口径下
    ``"1.10" < "1.9"`` 为真，元组口径下 ``(1, 10, 0) > (1, 9, 0)``；
  · ``None``（未声明）与 ``[]`` / ``{}``（声明为空）不可互换，各一条断言；
  · 未知字段 fail-closed；``allow_extra=True`` 才放行，且原值原样进 ``_unknown``；
  · 六类拒绝项各自的稳定 code：重复 entry_point 名 / 非法标识符 / 0.0.0 /
    负版本号 / 缺必填字段 / 类型不符（另有 bad_version、unknown_field）；
  · 纯函数：不写盘、不 print、不修改入参；
  · 十语种词条完整、占位符跨语种一致。

数据根隔离：被测模块自身不落盘，仍指向临时目录，避免误写真实 ``data/``。
"""

import copy
import io
import os
import shutil
import string
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-plugin-manifest-")
os.environ["XLLY_DATA"] = _DATA_ROOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import plugin_manifest as PM  # noqa: E402


def tearDownModule():
    """清理本文件创建的临时数据根，避免长期残留。"""
    shutil.rmtree(_DATA_ROOT, ignore_errors=True)


ALL_CODES = (
    PM.ERR_MISSING_FIELD,
    PM.ERR_TYPE_MISMATCH,
    PM.ERR_INVALID_IDENTIFIER,
    PM.ERR_DUPLICATE_ENTRY_POINT,
    PM.ERR_ZERO_VERSION,
    PM.ERR_NEGATIVE_VERSION,
    PM.ERR_BAD_VERSION,
    PM.ERR_UNKNOWN_FIELD,
)


def valid_manifest():
    """每次返回一份全新的合法清单（避免用例之间共享可变对象）。"""
    return {
        "name": "translate_plugin",
        "version": "1.10",
        "entry_points": [
            {"name": "translate", "target": "pkg.mod:translate"},
        ],
        "capabilities": {
            "translate": {"params": ["text", "target_lang"]},
        },
    }


def pairs(result):
    """``[(code, path), ...]``：只比对契约字段，不把文案写进断言。"""
    return [(err.code, err.path) for err in result.errors]


class VersionTupleTrapTestCase(unittest.TestCase):
    """版本陷阱：字符串比较是错的，整数元组比较才是对的。"""

    def test_string_compare_is_the_trap(self):
        # 字符串逐字符比：'1' < '9'，于是 "1.10" 被误判为小于 "1.9"。
        self.assertTrue("1.10" < "1.9")

    def test_tuple_compare_is_correct(self):
        self.assertEqual(PM.parse_version("1.10"), (1, 10, 0))
        self.assertEqual(PM.parse_version("1.9"), (1, 9, 0))
        self.assertGreater(PM.parse_version("1.10"), PM.parse_version("1.9"))
        self.assertEqual(PM.compare_versions("1.10", "1.9"), 1)
        self.assertEqual(PM.compare_versions("1.9", "1.10"), -1)
        self.assertEqual(PM.compare_versions("1.9", "1.9.0"), 0)
        self.assertEqual(PM.compare_versions("1.9", (1, 9, 0)), 0)

    def test_parse_edge_cases(self):
        self.assertEqual(PM.parse_version("1"), (1, 0, 0))
        self.assertEqual(PM.parse_version(" 1.2 "), (1, 2, 0))
        self.assertEqual(PM.parse_version("0.0.0"), (0, 0, 0))
        self.assertIsNone(PM.parse_version("1.2.3.4"))
        self.assertIsNone(PM.parse_version("1.x"))
        self.assertIsNone(PM.parse_version("-1.0.0"))
        self.assertIsNone(PM.parse_version(110))
        self.assertIsNone(PM.compare_versions(None, "1.0.0"))


class NoneVersusEmptyTestCase(unittest.TestCase):
    """None = 未声明；[] / {} = 声明为空。两者不可互换。"""

    def test_capabilities_undeclared_is_none(self):
        manifest = valid_manifest()
        manifest.pop("capabilities")
        result = PM.validate_manifest(manifest)
        self.assertTrue(result.ok)
        self.assertIsNone(result.value["capabilities"])

    def test_capabilities_explicit_none_is_undeclared(self):
        manifest = valid_manifest()
        manifest["capabilities"] = None
        result = PM.validate_manifest(manifest)
        self.assertTrue(result.ok)
        self.assertIsNone(result.value["capabilities"])

    def test_capabilities_empty_dict_is_declared_empty(self):
        manifest = valid_manifest()
        manifest["capabilities"] = {}
        result = PM.validate_manifest(manifest)
        self.assertTrue(result.ok)
        self.assertEqual(result.value["capabilities"], {})
        self.assertIsInstance(result.value["capabilities"], dict)
        self.assertIsNotNone(result.value["capabilities"])

    def test_entry_points_empty_list_is_declared_empty(self):
        manifest = valid_manifest()
        manifest["entry_points"] = []
        result = PM.validate_manifest(manifest)
        self.assertTrue(result.ok)
        self.assertEqual(result.value["entry_points"], ())

    def test_entry_points_undeclared_is_missing(self):
        manifest = valid_manifest()
        manifest.pop("entry_points")
        result = PM.validate_manifest(manifest)
        self.assertFalse(result.ok)
        self.assertEqual(pairs(result), [(PM.ERR_MISSING_FIELD, "entry_points")])

    def test_params_undeclared_versus_empty(self):
        undeclared = valid_manifest()
        undeclared["capabilities"] = {"translate": {}}
        self.assertEqual(PM.validate_manifest(undeclared).value["capabilities"],
                         {"translate": {}})
        empty = valid_manifest()
        empty["capabilities"] = {"translate": {"params": []}}
        self.assertEqual(PM.validate_manifest(empty).value["capabilities"],
                         {"translate": {"params": ()}})


class StructuredErrorTestCase(unittest.TestCase):
    """错误必须是可解包的三元组，且 path 精确到字段。"""

    def test_error_is_exact_triple(self):
        result = PM.validate_manifest({})
        self.assertFalse(result.ok)
        self.assertIsNone(result.value)
        self.assertIsInstance(result.errors, tuple)
        code, path, message = result.errors[0]
        self.assertEqual((code, path), (PM.ERR_MISSING_FIELD, "name"))
        self.assertIsInstance(result.errors[0], tuple)
        self.assertTrue(message)
        self.assertIn(path, message)
        self.assertEqual(result.codes(), result.codes())

    def test_missing_required_fields_order(self):
        result = PM.validate_manifest({})
        self.assertEqual(pairs(result), [
            (PM.ERR_MISSING_FIELD, "name"),
            (PM.ERR_MISSING_FIELD, "version"),
            (PM.ERR_MISSING_FIELD, "entry_points"),
        ])

    def test_none_name_is_undeclared(self):
        manifest = valid_manifest()
        manifest["name"] = None
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_MISSING_FIELD, "name")])

    def test_path_points_to_exact_param(self):
        # 需求点名的路径形态：capabilities.translate.params[2]
        manifest = valid_manifest()
        manifest["capabilities"] = {
            "translate": {"params": ["text", "target_lang", 3]},
        }
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_TYPE_MISMATCH,
                           "capabilities.translate.params[2]")])


class IdentifierTestCase(unittest.TestCase):
    """非法标识符：插件名 / entry point 名 / capability 名各一条。"""

    def test_bad_plugin_name(self):
        manifest = valid_manifest()
        manifest["name"] = "bad name"
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_INVALID_IDENTIFIER, "name")])

    def test_bad_entry_point_name(self):
        manifest = valid_manifest()
        manifest["entry_points"] = [{"name": "9bad", "target": "pkg:fn"}]
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_INVALID_IDENTIFIER, "entry_points[0].name")])

    def test_bad_capability_name(self):
        manifest = valid_manifest()
        manifest["capabilities"] = {"bad name": {"params": []}}
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_INVALID_IDENTIFIER, "capabilities.bad name")])

    def test_empty_name_is_invalid_not_missing(self):
        manifest = valid_manifest()
        manifest["name"] = ""
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_INVALID_IDENTIFIER, "name")])


class VersionRuleTestCase(unittest.TestCase):
    """0.0.0 / 负版本号 / 格式非法 / 类型不符，各有稳定 code。"""

    def test_zero_version(self):
        for text in ("0.0.0", "0.0", "0"):
            with self.subTest(version=text):
                manifest = valid_manifest()
                manifest["version"] = text
                self.assertEqual(pairs(PM.validate_manifest(manifest)),
                                 [(PM.ERR_ZERO_VERSION, "version")])

    def test_negative_version(self):
        for text in ("-1.2.3", "1.-2.3", "-0.0.0"):
            with self.subTest(version=text):
                manifest = valid_manifest()
                manifest["version"] = text
                self.assertEqual(pairs(PM.validate_manifest(manifest)),
                                 [(PM.ERR_NEGATIVE_VERSION, "version")])

    def test_bad_version_format(self):
        for text in ("1.2.3.4", "1..2", "v1.2", "1.2 beta", ""):
            with self.subTest(version=text):
                manifest = valid_manifest()
                manifest["version"] = text
                self.assertEqual(pairs(PM.validate_manifest(manifest)),
                                 [(PM.ERR_BAD_VERSION, "version")])

    def test_version_type_mismatch(self):
        for value in (110, True, ["1", "2"]):
            with self.subTest(value=value):
                manifest = valid_manifest()
                manifest["version"] = value
                self.assertEqual(pairs(PM.validate_manifest(manifest)),
                                 [(PM.ERR_TYPE_MISMATCH, "version")])

    def test_version_is_normalized_with_tuple(self):
        result = PM.validate_manifest(valid_manifest())
        self.assertEqual(result.value["version"], "1.10")
        self.assertEqual(result.value["version_tuple"], (1, 10, 0))


class DuplicateEntryPointTestCase(unittest.TestCase):
    """重复 entry_point 名：报在**后出现**的位置。"""

    def test_duplicate_name_reported_at_second_occurrence(self):
        manifest = valid_manifest()
        manifest["entry_points"] = [
            {"name": "translate", "target": "a:b"},
            {"name": "translate", "target": "c:d"},
        ]
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_DUPLICATE_ENTRY_POINT,
                           "entry_points[1].name")])


class UnknownFieldTestCase(unittest.TestCase):
    """未知字段默认拒绝；allow_extra=True 才放行，且原值不丢。"""

    def test_top_level_unknown_rejected_by_default(self):
        manifest = valid_manifest()
        manifest["future_field"] = 1
        result = PM.validate_manifest(manifest)
        self.assertFalse(result.ok)
        self.assertEqual(pairs(result), [(PM.ERR_UNKNOWN_FIELD, "future_field")])
        self.assertIsNone(result.value)

    def test_top_level_unknown_allowed_and_preserved(self):
        payload = {"nested": [1, 2, 3]}
        manifest = valid_manifest()
        manifest["future_field"] = payload
        result = PM.validate_manifest(manifest, allow_extra=True)
        self.assertTrue(result.ok)
        self.assertIs(result.value["_unknown"]["future_field"], payload)
        self.assertEqual(result.value["_unknown"], {"future_field": payload})

    def test_nested_unknown_fields_rejected_by_default(self):
        manifest = valid_manifest()
        manifest["entry_points"][0]["evil"] = 1
        manifest["capabilities"]["translate"]["evil"] = 2
        self.assertEqual(pairs(PM.validate_manifest(manifest)), [
            (PM.ERR_UNKNOWN_FIELD, "entry_points[0].evil"),
            (PM.ERR_UNKNOWN_FIELD, "capabilities.translate.evil"),
        ])

    def test_nested_unknown_fields_allowed_with_paths(self):
        manifest = valid_manifest()
        manifest["entry_points"][0]["evil"] = 1
        manifest["capabilities"]["translate"]["evil"] = 2
        result = PM.validate_manifest(manifest, allow_extra=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.value["_unknown"], {
            "entry_points[0].evil": 1,
            "capabilities.translate.evil": 2,
        })

    def test_no_unknown_bucket_when_nothing_extra(self):
        result = PM.validate_manifest(valid_manifest(), allow_extra=True)
        self.assertTrue(result.ok)
        self.assertNotIn("_unknown", result.value)


class TypeMismatchTestCase(unittest.TestCase):
    """类型不符：从整份清单到最深的参数，path 逐层精确。"""

    def test_root_is_not_object(self):
        self.assertEqual(pairs(PM.validate_manifest([])),
                         [(PM.ERR_TYPE_MISMATCH, "")])

    def test_entry_points_not_array(self):
        manifest = valid_manifest()
        manifest["entry_points"] = "nope"
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_TYPE_MISMATCH, "entry_points")])

    def test_entry_point_item_not_object(self):
        manifest = valid_manifest()
        manifest["entry_points"] = [1]
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_TYPE_MISMATCH, "entry_points[0]")])

    def test_entry_point_target_missing_and_bad(self):
        manifest = valid_manifest()
        manifest["entry_points"] = [{"name": "translate"}]
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_MISSING_FIELD, "entry_points[0].target")])
        manifest["entry_points"] = [{"name": "translate", "target": 5}]
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_TYPE_MISMATCH, "entry_points[0].target")])
        manifest["entry_points"] = [{"name": "translate", "target": "   "}]
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_TYPE_MISMATCH, "entry_points[0].target")])

    def test_capabilities_not_object(self):
        manifest = valid_manifest()
        manifest["capabilities"] = []
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_TYPE_MISMATCH, "capabilities")])

    def test_capability_spec_not_object(self):
        manifest = valid_manifest()
        manifest["capabilities"] = {"translate": "x"}
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_TYPE_MISMATCH, "capabilities.translate")])

    def test_params_not_array(self):
        manifest = valid_manifest()
        manifest["capabilities"] = {"translate": {"params": "text"}}
        self.assertEqual(pairs(PM.validate_manifest(manifest)),
                         [(PM.ERR_TYPE_MISMATCH, "capabilities.translate.params")])

    def test_param_item_not_string(self):
        manifest = valid_manifest()
        manifest["capabilities"] = {"translate": {"params": ["", 3]}}
        self.assertEqual(pairs(PM.validate_manifest(manifest)), [
            (PM.ERR_TYPE_MISMATCH, "capabilities.translate.params[0]"),
            (PM.ERR_TYPE_MISMATCH, "capabilities.translate.params[1]"),
        ])


class PurityTestCase(unittest.TestCase):
    """纯函数：不改入参、不 print、不落盘。"""

    def test_input_is_not_mutated(self):
        manifest = valid_manifest()
        manifest["future_field"] = {"nested": [1]}
        snapshot = copy.deepcopy(manifest)
        PM.validate_manifest(manifest, allow_extra=True)
        PM.validate_manifest(manifest)
        self.assertEqual(manifest, snapshot)

    def test_no_stdout(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            PM.validate_manifest(valid_manifest())
            PM.validate_manifest({})
        self.assertEqual(buffer.getvalue(), "")

    def test_no_disk_write(self):
        before = sorted(os.listdir(_DATA_ROOT))
        PM.validate_manifest(valid_manifest(), allow_extra=True)
        self.assertEqual(sorted(os.listdir(_DATA_ROOT)), before)


class I18nCatalogTestCase(unittest.TestCase):
    """十语种词条完整性 + 占位符跨语种一致（不改任何 i18n 文件）。"""

    def test_message_key_shape(self):
        self.assertEqual(PM.message_key(PM.ERR_MISSING_FIELD),
                         "core.plugin_manifest.error.missing_field")

    def test_every_code_has_every_language(self):
        self.assertEqual(len(PM.MESSAGE_LANGS), 10)
        for code in ALL_CODES:
            for lang in PM.MESSAGE_LANGS:
                with self.subTest(code=code, lang=lang):
                    text = PM._MESSAGES[code][lang]
                    self.assertTrue(text.strip())

    def test_placeholders_consistent_across_languages(self):
        allowed = {"path", "expected", "actual", "value"}
        for code in ALL_CODES:
            sets = []
            for lang in PM.MESSAGE_LANGS:
                names = {name for _text, name, _spec, _conv
                         in string.Formatter().parse(PM._MESSAGES[code][lang])
                         if name}
                self.assertTrue(names.issubset(allowed),
                                (code, lang, names))
                self.assertIn("path", names, (code, lang))
                sets.append(names)
            with self.subTest(code=code):
                self.assertEqual(len({frozenset(item) for item in sets}), 1,
                                 (code, sets))

    def test_render_substitutes_path_in_every_language(self):
        path = "capabilities.translate.params[2]"
        for code in ALL_CODES:
            for lang in PM.MESSAGE_LANGS:
                with self.subTest(code=code, lang=lang):
                    text = PM.render_message(code, path, lang=lang)
                    self.assertIn(path, text)
                    self.assertNotIn("{path}", text)


class HappyPathTestCase(unittest.TestCase):
    """合法清单的归一化结果逐字段钉死。"""

    def test_valid_manifest_normalized(self):
        result = PM.validate_manifest(valid_manifest())
        self.assertTrue(result.ok)
        self.assertEqual(result.errors, ())
        self.assertEqual(result.value, {
            "name": "translate_plugin",
            "version": "1.10",
            "version_tuple": (1, 10, 0),
            "entry_points": (
                {"name": "translate", "target": "pkg.mod:translate"},
            ),
            "capabilities": {
                "translate": {"params": ("text", "target_lang")},
            },
        })

    def test_optional_fields_absent(self):
        manifest = {
            "name": "minimal_plugin",
            "version": "0.1",
            "entry_points": [],
        }
        result = PM.validate_manifest(manifest)
        self.assertTrue(result.ok)
        self.assertIsNone(result.value["capabilities"])
        self.assertEqual(result.value["entry_points"], ())
        self.assertEqual(result.value["version_tuple"], (0, 1, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
