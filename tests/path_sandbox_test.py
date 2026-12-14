# -*- coding: utf-8 -*-
"""path_sandbox 回归：判定顺序 + 每条反例 + 软链逃逸 + 两个边界。

运行：
    python -m unittest tests.path_sandbox_test -v
    python tests/path_sandbox_test.py

覆盖口径（与任务书逐条对应）：
  1. 反例逐条断言：``a/../../etc/passwd``、``/etc/passwd``、``C:\\Windows``、
     ``//server/share``、``\\\\?\\C:\\x``、``a/b:stream``、``a./b``、
     ``CON`` / ``NUL`` / ``COM1`` / ``LPT9``、段尾空格与段尾点；
  2. 软链逃逸用**真实临时目录 + 真符号链接**构造，涵盖「指向根外目录」与
     「指向根外父目录」两种形态，并核对 ``resolved`` 给的是根外落点；
  3. 两个边界：根目录自身（``.`` / 带尾分隔符）、根目录的同级兄弟目录；
  4. 判定顺序：``..`` 先于形态检查、绝对路径先于形态检查、设备名先于备用数据流；
  5. 无副作用：连续判定前后目录树逐项相同；
  6. 大小写口径：只看 ``os.path.normcase`` 的实际行为（探针判定，不读 ``os.name``）；
  7. 契约：任何输入都不抛异常、返回值恒为三元组、码恒在 ``REASON_CODES`` 内、
     i18n key 与 zh/en 兜底齐备、模块 docstring 写明「硬链接不检测」。

临时目录用 ``tempfile.TemporaryDirectory`` 且 ``addClassCleanup`` 清理，不往
仓库 ``.selftest`` 留残留。本测试不写业务数据，不需要 ``XLLY_DATA``。
"""
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from _testpath import ROOT  # noqa: E402

from xlly_harness.core import path_sandbox as PS  # noqa: E402

#: 大小写折叠探针：只问 ``normcase`` 的实际行为，不读 ``os.name``。
CASE_FOLDING = os.path.normcase("A") == os.path.normcase("a")


def _link_dir(target, link):
    """尽力建目录符号链接；环境不允许时返回 False（由用例 skip）。"""
    try:
        os.symlink(target, link, target_is_directory=True)
        return os.path.isdir(link) or os.path.islink(link)
    except (OSError, NotImplementedError, AttributeError):
        return False


class SandboxFixture(unittest.TestCase):
    """公共夹具：一个根、一个同级兄弟、一个根外目录，以及三条软链。"""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="xlly-path-sandbox-")
        cls.addClassCleanup(cls._tmp.cleanup)
        base = cls._tmp.name
        cls.root = os.path.join(base, "root")
        cls.root_real = os.path.realpath(cls.root)
        cls.sibling = os.path.join(base, "sibling")
        cls.outside = os.path.join(base, "outside")
        for d in (cls.root, cls.sibling, cls.outside,
                  os.path.join(cls.root, "sub"),
                  os.path.join(cls.outside, "deep")):
            os.makedirs(d, exist_ok=True)
        with open(os.path.join(cls.outside, "secret.txt"), "w",
                  encoding="utf-8") as f:
            f.write("outside\n")
        cls.link_escape = os.path.join(cls.root, "esc")
        cls.link_up = os.path.join(cls.root, "up")
        cls.link_inner = os.path.join(cls.root, "inner")
        cls.link_sibling = os.path.join(cls.root, "sib")
        cls.links_ok = (
            _link_dir(cls.outside, cls.link_escape)
            & _link_dir(base, cls.link_up)
            & _link_dir(os.path.join(cls.root, "sub"), cls.link_inner)
            & _link_dir(cls.sibling, cls.link_sibling)
        )

    def call(self, candidate, root=None):
        return PS.resolve_within(self.root if root is None else root, candidate)

    def assert_reject(self, candidate, code, root=None):
        ok, resolved, reason = self.call(candidate, root)
        self.assertFalse(ok, "%r 不该放行" % (candidate,))
        self.assertEqual(reason, code, "%r 的原因码" % (candidate,))
        self.assertIn(reason, PS.REASON_CODES)
        return resolved

    def assert_ok(self, candidate, root=None):
        ok, resolved, reason = self.call(candidate, root)
        self.assertTrue(ok, "%r 应放行，实得 %s" % (candidate, reason))
        self.assertEqual(reason, PS.OK)
        self.assertTrue(os.path.isabs(resolved), resolved)
        self.assertEqual(resolved, os.path.normpath(resolved))
        return resolved


class HappyPathTest(SandboxFixture):
    """根内路径：相对、带点前缀、尚不存在的新文件、根自身。"""

    def test_01_relative_nested_ok(self):
        resolved = self.assert_ok(os.path.join("sub", "a.txt"))
        self.assertEqual(os.path.normcase(resolved),
                         os.path.normcase(os.path.join(self.root_real, "sub", "a.txt")))

    def test_02_dot_prefix_ok(self):
        self.assert_ok("./sub/a.txt")

    def test_03_nonexistent_leaf_ok(self):
        resolved = self.assert_ok(os.path.join("sub", "not-created-yet.txt"))
        self.assertFalse(os.path.exists(resolved))

    def test_04_root_itself_is_inside(self):
        resolved = self.assert_ok(".")
        self.assertEqual(os.path.normcase(resolved),
                         os.path.normcase(os.path.realpath(self.root)))

    def test_05_trailing_separator_ok(self):
        self.assert_ok("sub" + os.sep)

    def test_06_inner_dotdot_folds_back(self):
        resolved = self.assert_ok("sub/../sub/a.txt")
        self.assertEqual(os.path.normcase(resolved),
                         os.path.normcase(os.path.join(self.root_real, "sub", "a.txt")))

    def test_07_case_differing_candidate_still_inside(self):
        # 大小写写错的候选在两端都落在根内：Windows 经 realpath 归一到实际名，
        # Linux 则是一个真的新名字；两种都必须「在根内」，不得被误判成逃逸。
        resolved = self.assert_ok("SUB/a.txt")
        self.assertTrue(PS._within(resolved, os.path.realpath(self.root)))


class BadArgumentTest(SandboxFixture):
    """入参与根目录的结构化失败。"""

    def test_08_empty_candidate(self):
        self.assert_reject("", PS.EMPTY)

    def test_09_none_candidate(self):
        self.assert_reject(None, PS.EMPTY)

    def test_10_non_path_candidate(self):
        self.assert_reject(1234, PS.EMPTY)

    def test_11_nul_byte_candidate(self):
        self.assert_reject("a\x00b", PS.NUL_BYTE)

    def test_12_root_missing(self):
        missing = os.path.join(self.root, "no-such-dir")
        self.assert_reject("a.txt", PS.ROOT_MISSING, root=missing)

    def test_13_root_is_file(self):
        path = os.path.join(other_root(), "a-file.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
        self.assert_reject("a.txt", PS.ROOT_NOT_DIR, root=path)

    def test_14_root_invalid(self):
        for bad in (None, "", "   ", 42):
            ok, resolved, reason = PS.resolve_within(bad, "a.txt")
            self.assertFalse(ok)
            self.assertEqual(reason, PS.ROOT_INVALID)
            self.assertEqual(resolved, "")


class AbsoluteAndDriveTest(SandboxFixture):
    """STEP 1 / STEP 2：绝对路径、盘符、UNC、设备命名空间。"""

    def test_15_posix_absolute(self):
        self.assert_reject("/etc/passwd", PS.ABSOLUTE)

    def test_16_leading_backslash(self):
        self.assert_reject("\\Windows", PS.ABSOLUTE)

    def test_17_drive_absolute(self):
        self.assert_reject("C:\\Windows", PS.DRIVE_OR_UNC)

    def test_18_drive_relative(self):
        self.assert_reject("C:foo", PS.DRIVE_OR_UNC)

    def test_19_unc(self):
        self.assert_reject("//server/share", PS.DRIVE_OR_UNC)

    def test_20_device_namespace(self):
        self.assert_reject("\\\\?\\C:\\x", PS.DRIVE_OR_UNC)


class TraversalTest(SandboxFixture):
    """STEP 3：``..`` 穿越；根内折返不误杀。"""

    def test_21_escape_to_etc_passwd(self):
        self.assert_reject("a/../../etc/passwd", PS.TRAVERSAL)

    def test_22_deep_escape(self):
        self.assert_reject("a/b/../../../c", PS.TRAVERSAL)

    def test_23_backslash_traversal(self):
        self.assert_reject("a\\..\\..\\b", PS.TRAVERSAL)

    def test_24_bare_parent(self):
        self.assert_reject("..", PS.TRAVERSAL)

    def test_25_traversal_wins_over_ads(self):
        # 顺序证据：先报 `..` 越界，而不是先报备用数据流。
        self.assert_reject("../a:stream", PS.TRAVERSAL)

    def test_26_sibling_of_root_rejected(self):
        # 边界之一：根目录的同级兄弟目录。
        self.assert_reject(os.path.join("..", "sibling", "x.txt"), PS.TRAVERSAL)


class WindowsFormTest(SandboxFixture):
    """STEP 6：设备名、NTFS 备用数据流、段尾空格/点（四端一致的保守拒绝）。"""

    def test_27_ads_basic(self):
        self.assert_reject("a/b:stream", PS.ALT_DATA_STREAM)

    def test_28_ads_nested_segment(self):
        # 首段单字母 + 冒号会被 STEP 2 当成盘符（Windows 语义），所以用非首段。
        self.assert_reject("sub/a:b", PS.ALT_DATA_STREAM)

    def test_29_device_con(self):
        self.assert_reject("CON", PS.DEVICE_NAME)

    def test_30_device_nul(self):
        self.assert_reject("NUL", PS.DEVICE_NAME)

    def test_31_device_com1(self):
        self.assert_reject("COM1", PS.DEVICE_NAME)

    def test_32_device_lpt9(self):
        self.assert_reject("LPT9", PS.DEVICE_NAME)

    def test_33_device_lowercase_with_ext(self):
        self.assert_reject("sub/con.txt", PS.DEVICE_NAME)

    def test_34_device_beats_ads(self):
        # 顺序证据：``CON:stream`` 同时命中两条，必须报更根本的设备名。
        self.assert_reject("CON:stream", PS.DEVICE_NAME)

    def test_35_trailing_dot(self):
        self.assert_reject("a./b", PS.TRAILING_DOT_OR_SPACE)

    def test_36_trailing_space(self):
        self.assert_reject("name ", PS.TRAILING_DOT_OR_SPACE)

    def test_37_absolute_beats_forms(self):
        # 顺序证据：绝对路径先被 STEP 1 拦下，不进形态检查。
        self.assert_reject("/a:stream", PS.ABSOLUTE)


class SymlinkTest(SandboxFixture):
    """STEP 5：真实临时目录 + 真符号链接的逃逸复核。"""

    def require_links(self):
        if not self.links_ok:
            self.skipTest("当前环境不允许创建目录符号链接")

    def test_38_link_to_outside_dir_escapes(self):
        self.require_links()
        resolved = self.assert_reject("esc/secret.txt", PS.LINK_ESCAPE)
        self.assertTrue(
            os.path.normcase(resolved).startswith(
                os.path.normcase(os.path.realpath(self.outside))))

    def test_39_link_to_outside_itself_escapes(self):
        self.require_links()
        self.assert_reject("esc", PS.LINK_ESCAPE)

    def test_40_link_to_parent_escapes(self):
        self.require_links()
        resolved = self.assert_reject("up/sibling/x.txt", PS.LINK_ESCAPE)
        self.assertTrue(os.path.isabs(resolved))
        self.assertFalse(PS._within(resolved, self.root_real))

    def test_41_link_to_sibling_escapes(self):
        self.require_links()
        self.assert_reject("sib/x.txt", PS.LINK_ESCAPE)

    def test_42_link_inside_root_ok(self):
        self.require_links()
        resolved = self.assert_ok("inner/a.txt")
        self.assertEqual(
            os.path.normcase(resolved),
            os.path.normcase(os.path.join(os.path.realpath(self.root),
                                          "sub", "a.txt")))


class ContractTest(SandboxFixture):
    """无副作用、不抛异常、码表与 i18n key 契约、docstring 契约。"""

    def test_43_no_side_effects(self):
        base = os.path.dirname(self.root)
        before = sorted(
            (dp, sorted(fn), sorted(dn)) for dp, dn, fn in os.walk(base))
        for cand in ("sub/a.txt", "esc/secret.txt", "a/../../etc/passwd",
                     "CON", "a/b:stream", "new-dir/new-file.txt"):
            PS.resolve_within(self.root, cand)
        after = sorted(
            (dp, sorted(fn), sorted(dn)) for dp, dn, fn in os.walk(base))
        self.assertEqual(before, after)

    def test_44_never_raises_and_returns_triple(self):
        nasty = [None, 1, b"x", "", "\x00", "a\x00b", "/", "//", "\\\\",
                 "C:", ":", "..", "a" * 300, "a\\b", "a/./b", "中文/路径",
                 "con", "a.", "a ", "?", "*", "|", "<", ">", os.sep]
        for cand in nasty:
            result = PS.resolve_within(self.root, cand)
            self.assertIsInstance(result, tuple)
            self.assertEqual(len(result), 3)
            ok, resolved, reason = result
            self.assertIsInstance(ok, bool)
            self.assertIsInstance(resolved, str)
            self.assertIn(reason, PS.REASON_CODES)

    def test_45_reason_codes_are_stable_tokens(self):
        self.assertEqual(len(PS.REASON_CODES), len(set(PS.REASON_CODES)))
        for code in PS.REASON_CODES:
            self.assertRegex(code, r"^[a-z][a-z_]*$")
            self.assertEqual(PS.OK, "ok")

    def test_46_message_keys_cover_every_code(self):
        for code in PS.REASON_CODES:
            key = PS.message_key(code)
            self.assertTrue(key.startswith(PS.MESSAGE_PREFIX))
            self.assertEqual(key, PS.MESSAGE_PREFIX + code)
            self.assertTrue(PS.describe(code, "zh"))
            self.assertTrue(PS.describe(code, "en"))
        self.assertEqual(PS.message_key("no_such_code"),
                         PS.MESSAGE_PREFIX + "unknown")

    def test_47_describe_language_switch(self):
        self.assertEqual(PS.describe(PS.TRAVERSAL, "en"),
                         "path escapes the root via ..")
        self.assertNotEqual(PS.describe(PS.TRAVERSAL, "zh"), "")

    def test_48_case_folding_contract(self):
        # 只看 normcase 的实际行为：Windows 折叠 → 同一子树；POSIX 不折叠。
        same = PS._within(os.path.join("A", "B"), "a")
        self.assertEqual(same, CASE_FOLDING)

    def test_49_docstring_documents_limits(self):
        doc = PS.__doc__ or ""
        for token in ("不检测", "硬链接", "normcase", "Windows 折叠", "Linux",
                      "TOCTOU"):
            self.assertIn(token, doc)


def other_root():
    """给「根是文件」用例准备的独立目录（避免污染主夹具）。"""
    d = tempfile.mkdtemp(prefix="xlly-path-sandbox-file-")
    unittest.addModuleCleanup(_rmtree, d)
    return d


def _rmtree(path):
    import shutil
    shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
