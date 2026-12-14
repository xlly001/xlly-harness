# -*- coding: utf-8 -*-
"""OSC 52 剪贴板桥回归（纯标准库、离线、不写盘）。

运行：
    python -m unittest tests.clipboard_bridge_test -v

覆盖契约（30 例）：
  · 纯 ASCII / 中文 / emoji / ZWJ 组合 emoji 的 base64 往返；
  · 序列格式精确到 ``ESC ] 52 ; c ; <payload> BEL``，选择目标固定 ``c``；
  · 超限返回 ``TOO_LARGE`` + 实际 UTF-8 字节数，**不截断**（payload 为空）；
  · 控制字符（ESC 注入 / BEL / NUL / C1 / CR）一律拒绝，``\\n`` ``\\t`` 放行；
  · 能力布尔为 False 时返回 ``NOT_SUPPORTED``，且优先于内容检查；
  · 空串 ``EMPTY``、仅空白按正常内容放行（空白不是空）；
  · 孤立代理项无法 UTF-8 编码时返回 ``BAD_ENCODING``；
  · 渲染不写 stdout、不做平台分支、不读环境变量、不暴露任何 ``read_*``；
  · 错误码与 i18n key 映射一一对应。

注意：本套件按任务边界**未登记**进 ``tests/run_quick.py``（该文件本轮禁改），
登记由集成 owner 统一处理；同一模块只能有一个入口，避免同一件事两个值。
"""
import base64
import inspect
import io
import os
import shutil
import sys
import tempfile
import unittest

# 数据根隔离：被测模块不落盘，也避免 import 链路上误写真实 data/
_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-clipboard-bridge-")
os.environ["XLLY_DATA"] = _DATA_ROOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import clipboard_bridge as CB  # noqa: E402


def tearDownModule():
    """清理本文件创建的临时数据根，避免长期残留。"""
    shutil.rmtree(_DATA_ROOT, ignore_errors=True)


def _decode(result):
    """把结果里的 base64 正文解回原始字节（严格校验字母表）。"""
    return base64.b64decode(result.payload.encode("ascii"), validate=True)


class RenderBasicsTest(unittest.TestCase):
    """成功路径：内容往返与序列格式。"""

    def test_ascii_roundtrip(self):
        result = CB.render_osc52("hello", supports_osc52=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.code, CB.CODE_OK)
        self.assertEqual(_decode(result), b"hello")
        self.assertEqual(result.nbytes, 5)

    def test_sequence_format_exact(self):
        result = CB.render_osc52("hello", supports_osc52=True)
        self.assertEqual(result.sequence, "\x1b]52;c;aGVsbG8=\x07")
        self.assertEqual(result.limit, CB.DEFAULT_MAX_BYTES)

    def test_selection_target_is_clipboard(self):
        self.assertEqual(CB.SELECTION, "c")
        result = CB.render_osc52("x", supports_osc52=True)
        self.assertTrue(result.sequence.startswith("\x1b]52;c;"))
        self.assertTrue(result.sequence.endswith("\x07"))
        self.assertEqual(result.sequence.count("\x1b"), 1)
        self.assertEqual(result.sequence.count("\x07"), 1)

    def test_chinese_roundtrip(self):
        text = "你好，世界"
        result = CB.render_osc52(text, supports_osc52=True)
        self.assertTrue(result.ok)
        self.assertEqual(_decode(result).decode("utf-8"), text)
        self.assertEqual(result.nbytes, len(text.encode("utf-8")))

    def test_emoji_roundtrip(self):
        text = "🚀✅"
        result = CB.render_osc52(text, supports_osc52=True)
        self.assertTrue(result.ok)
        self.assertEqual(_decode(result).decode("utf-8"), text)

    def test_emoji_zwj_family_roundtrip(self):
        # 多码位 ZWJ 序列：按码位逐个截断会拆坏它，整段 UTF-8 编码不会。
        text = "👨‍👩‍👧‍👦"
        result = CB.render_osc52(text, supports_osc52=True)
        self.assertTrue(result.ok)
        self.assertEqual(_decode(result).decode("utf-8"), text)
        self.assertEqual(result.nbytes, len(text.encode("utf-8")))

    def test_payload_is_valid_base64(self):
        text = "line1\nline2\t中文"
        result = CB.render_osc52(text, supports_osc52=True)
        # validate=True：正文里不得混入换行、空白或非字母表字符。
        self.assertEqual(_decode(result), text.encode("utf-8"))


class BoundaryContentTest(unittest.TestCase):
    """空串 / 仅空白 / 正常控制字符。"""

    def test_empty_string_returns_empty_code(self):
        result = CB.render_osc52("", supports_osc52=True)
        self.assertFalse(result.ok)
        self.assertEqual(result.code, CB.CODE_EMPTY)
        self.assertEqual(result.sequence, "")
        self.assertEqual(result.nbytes, 0)

    def test_whitespace_only_is_accepted(self):
        # 空白不是空：模块只做机械边界，拒绝「仅空白」需要额外语义判断。
        text = " \t\n "
        result = CB.render_osc52(text, supports_osc52=True)
        self.assertTrue(result.ok)
        self.assertEqual(_decode(result).decode("utf-8"), text)

    def test_newline_and_tab_allowed(self):
        text = "a\nb\tc"
        result = CB.render_osc52(text, supports_osc52=True)
        self.assertTrue(result.ok, result.code)
        self.assertEqual(_decode(result).decode("utf-8"), text)


class ControlCharRejectionTest(unittest.TestCase):
    """转义/控制字符：拒绝而不是静默过滤。"""

    def test_escape_injection_rejected(self):
        # 典型 OSC 标题注入：ESC ] 0 ; evil BEL
        result = CB.render_osc52("\x1b]0;evil\x07", supports_osc52=True)
        self.assertFalse(result.ok)
        self.assertEqual(result.code, CB.CODE_CONTROL_CHARS)
        self.assertEqual(result.sequence, "")
        self.assertEqual(result.payload, "")

    def test_bel_rejected(self):
        self.assertEqual(
            CB.render_osc52("a\x07b", supports_osc52=True).code,
            CB.CODE_CONTROL_CHARS)

    def test_nul_rejected(self):
        self.assertEqual(
            CB.render_osc52("a\x00b", supports_osc52=True).code,
            CB.CODE_CONTROL_CHARS)

    def test_c1_control_rejected(self):
        # U+009B 是 C1 的 CSI，UTF-8 编码后同样可能被终端解释。
        self.assertEqual(
            CB.render_osc52("a\u009bb", supports_osc52=True).code,
            CB.CODE_CONTROL_CHARS)

    def test_carriage_return_rejected(self):
        self.assertEqual(
            CB.render_osc52("a\rb", supports_osc52=True).code,
            CB.CODE_CONTROL_CHARS)

    def test_control_char_checked_before_size(self):
        # 超长 + 含 ESC：应报更严重的 CONTROL_CHARS，而不是 TOO_LARGE。
        text = "a" * CB.DEFAULT_MAX_BYTES + "\x1b"
        result = CB.render_osc52(text, supports_osc52=True)
        self.assertEqual(result.code, CB.CODE_CONTROL_CHARS)


class CapabilityTest(unittest.TestCase):
    """终端能力由调用方传入，不支持时显式失败。"""

    def test_unsupported_terminal_returns_not_supported(self):
        result = CB.render_osc52("hello", supports_osc52=False)
        self.assertFalse(result.ok)
        self.assertEqual(result.code, CB.CODE_NOT_SUPPORTED)
        self.assertEqual(result.sequence, "")
        self.assertEqual(result.nbytes, 0)

    def test_unsupported_wins_over_bad_content(self):
        # 不支持时不应先处理内容：避免把「终端不支持」误报成内容错误。
        result = CB.render_osc52("\x1b]0;evil\x07", supports_osc52=False)
        self.assertEqual(result.code, CB.CODE_NOT_SUPPORTED)


class SizeLimitTest(unittest.TestCase):
    """长度上限：按 UTF-8 字节算，超限不截断。"""

    def test_default_limit_value(self):
        self.assertEqual(CB.DEFAULT_MAX_BYTES, 74994)

    def test_exact_limit_accepted(self):
        text = "a" * CB.DEFAULT_MAX_BYTES
        result = CB.render_osc52(text, supports_osc52=True)
        self.assertTrue(result.ok)
        self.assertEqual(result.nbytes, CB.DEFAULT_MAX_BYTES)

    def test_one_byte_over_limit_rejected_with_actual_bytes(self):
        text = "a" * (CB.DEFAULT_MAX_BYTES + 1)
        result = CB.render_osc52(text, supports_osc52=True)
        self.assertFalse(result.ok)
        self.assertEqual(result.code, CB.CODE_TOO_LARGE)
        self.assertEqual(result.nbytes, CB.DEFAULT_MAX_BYTES + 1)
        self.assertEqual(result.limit, CB.DEFAULT_MAX_BYTES)

    def test_custom_limit_counts_utf8_bytes(self):
        # 两个汉字 = 6 字节；按字符数算会误判成 2。
        self.assertEqual(
            CB.render_osc52("中文", supports_osc52=True, max_bytes=5).code,
            CB.CODE_TOO_LARGE)
        result = CB.render_osc52("中文", supports_osc52=True, max_bytes=6)
        self.assertTrue(result.ok)
        self.assertEqual(result.nbytes, 6)

    def test_failure_never_returns_partial_payload(self):
        result = CB.render_osc52("abcd", supports_osc52=True, max_bytes=3)
        self.assertEqual(result.code, CB.CODE_TOO_LARGE)
        self.assertEqual(result.payload, "")
        self.assertEqual(result.sequence, "")

    def test_bad_limit_raises_value_error(self):
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                CB.render_osc52("x", supports_osc52=True, max_bytes=bad)


class EncodingAndResultTest(unittest.TestCase):
    """编码边界与结果对象语义。"""

    def test_lone_surrogate_returns_bad_encoding(self):
        result = CB.render_osc52("\ud800", supports_osc52=True)
        self.assertFalse(result.ok)
        self.assertEqual(result.code, CB.CODE_BAD_ENCODING)
        self.assertEqual(result.nbytes, -1)

    def test_result_bool_follows_ok(self):
        ok = CB.render_osc52("x", supports_osc52=True)
        bad = CB.render_osc52("", supports_osc52=True)
        self.assertTrue(bool(ok))
        self.assertFalse(bool(bad))

    def test_i18n_key_map_covers_all_codes(self):
        codes = {v for k, v in vars(CB).items()
                 if k.startswith("CODE_") and isinstance(v, str)}
        self.assertEqual(len(codes), 6)
        self.assertEqual(set(CB.CODE_I18N_KEYS), codes)
        for key in CB.CODE_I18N_KEYS.values():
            self.assertTrue(key.startswith("clipboard.osc52."))
        self.assertEqual(CB.CODE_I18N_KEYS[CB.CODE_OK],
                         CB.render_osc52("x", supports_osc52=True).i18n_key())


class ModuleBoundaryTest(unittest.TestCase):
    """模块级边界：只写不读、不写 stdout、不做平台/环境探测。"""

    def test_no_read_api_exposed(self):
        self.assertEqual([n for n in dir(CB) if n.startswith("read")], [])
        self.assertFalse(hasattr(CB, "read_clipboard"))
        self.assertIn("未实现", CB.__doc__)

    def test_render_does_not_write_stdout(self):
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            result = CB.render_osc52("hello", supports_osc52=True)
        finally:
            sys.stdout = old
        self.assertTrue(result.ok)
        self.assertEqual(buf.getvalue(), "")

    def test_source_has_no_platform_branch_or_env_probe(self):
        source = inspect.getsource(CB)
        for banned in ("os.name", "sys.platform", "os.environ", "getenv",
                       "subprocess", "sys.stdout"):
            self.assertNotIn(banned, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
