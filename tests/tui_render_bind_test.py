# -*- coding: utf-8 -*-
"""[2026-11-10 渲染接线] 适配层 ``tui_render_bind`` 契约测试。

覆盖十五件事：
  1. 三主题（dark/light/high-contrast）绑定后，``ui_spec`` 真实取色表与
     ``tui_palette`` 同源；浅色主题的 canvas 不会被深色底表盖掉（回归守卫）。
  2. 真彩档 3 主题 × 15 角色对比度 0 条不达标。
  3. 16 档降级：正文级角色恰好 3 条低于 WCAG AA 4.5，数值与已知值一致，
     且阈值仍是 4.5（不允许改阈值抹平）。
  4. 几何：``split_columns`` 与 ``tui_layout`` 的 ``cols - side - gap`` 逐档等值。
  5. 提问卡片：像素区间与 ``Dialog`` 命中同源，按钮文案即 ``ask_value`` 的答案。
  6. 两个半开关各自回退：``XLLY_TUI_BIND_COLOR=0`` 回旧取色（65 角色去重
     dark/HC 58、light 57）、``XLLY_TUI_BIND_GEOM=0`` 回旧面板与旧列宽算式。
  7. 未知主题名回落、``_sel_candidates`` 不再 KeyError。
  8. 双写点优先级：``XLLY_TUI_BIND_COLOR=1`` 时 ``ui_spec.ROLES`` 基表常量
     **不参与**取色，只有颜色开关关闭才回落基表（``OverridePriorityTest``）。
  9. 两个开关的默认值各只有一个出口：默认值只从 ``COLOR_DEFAULT`` /
     ``GEOM_DEFAULT`` 出（``DefaultValueTest``）。全包出现这两个 env 字面量的
     文件也必须恰好等于 ``ENV_READ_ALLOWLIST``——探针为读数用途在表内，注文
     写明它不提供默认值、不参与产品决策。
 10. 输入源不可变：``U.ROLES`` / ``U.BG_ROLES`` 绑定前后逐值快照相同
     （``BaseTableImmutableTest``；比「连绑两次相同」更强，能抓住别人写坏基表）。
 11. 旧整包开关存在时必须提示而非静默忽略（``test_legacy_env_warns_instead_of_silent_ignore``）。
 12. 按钮选中态只改**自己那几列**的背景：文字内容/文字颜色/属性逐列不变、
    两态可见宽度相同；底色不得越过 ``]`` 刷到分隔空格、相邻按钮或行尾留白
     （``AskCardTest.test_selected_only_changes_own_background``，D-01）。
 13. 白名单的三条牙（``ThemeProbeReadOnlyTest``）：探针模块内没有
     ``COLOR_ENV`` 的默认值字面量 / 正常返回也逐项还原 ``os.environ`` /
     被强制开启时输出里必须标出 ``forced_env=``。
 14. 256 档同槽去重（``DedupSlotTest``，§28.4）：三主题唯一槽真值表
     （dark 42 / light 29 / HC 45）、light ≥ 翻默认前的 27、dark 逐角色等于
     基表、挪动色相 ≤2° 且对比度 ≥ 下限×1.10；反向把等比缩放压成 0，light
     必须掉回 27 以下——不然 29 就不是去重挣来的；再加一条**能红**的用例，
     证明「≥ 下限×1.10」不是恒真摆设（候选 5.59→4.89 必须被拒，余量降到
     1.00 则必须接受）。
 15. HC 基表（``HcBaseTableTest``，§29）：8 条覆盖的字面值——键是真基色且
     不碰胶囊、右值在拖选底上过各自地板且不落焦点底死区、覆盖后仍 58 唯一色
     且单射、端到端四底零违例；三档分开量：真彩唯一 58 / 256 唯一槽 45 /
     16 档正文违例与已知集合**逐条相等**（canvas 1 条 ``mode.build`` 4.40、
     聚焦底 4 条，都是 16 色量化上限，dark 同样有）；反向把一条右值改回
     左值，判据必须拒绝。

运行（在 xlly-harness 下）::

    python tests/tui_render_bind_test.py
"""
from __future__ import annotations

import ast
import atexit
import copy
import io
import os
import re
import shutil
import sys
import tempfile
import unicodedata
import unittest

_TMP = tempfile.mkdtemp(prefix="xlly-bind-test-")
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_LANG"] = "zh"
os.environ["XLLY_CLI_COLOR"] = "truecolor"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_frame as F           # noqa: E402
from xlly_harness.cli import tui_layout as L          # noqa: E402
from xlly_harness.cli import tui_palette as P        # noqa: E402
from xlly_harness.cli import tui_render_bind as B    # noqa: E402
from xlly_harness.cli import tui_theme_probe as PROBE  # noqa: E402
from xlly_harness.cli import ui_spec as U            # noqa: E402
from xlly_harness.cli import widths as W             # noqa: E402

THEMES = ("dark", "light", "high-contrast")

#: 16 档已知低于 WCAG AA 4.5 的正文级角色。2026-11-10 换表后重测：
#: 旧基线的 ``dark.ok`` / ``high-contrast.ok`` 已不再低于 4.5（暗档 ``ok``
#: 回到基表 ``6EE7A0``），只剩 light 三条——**集合缩小**要写在这里，
#: 不能靠「测试还绿着」推断。
KNOWN_16_BAD = {
    ("light", "warn"): 4.20,
    ("light", "muted"): 3.95,
    ("light", "text_dim"): 3.95,
}

#: 真彩档已知低于阈值：**当前为空**（2026-11-10 修基表短fall 后清零）。
#:
#: 换表当天这里登记了 4 条：``size.muted`` 走 ``text.faint``（dark 3.69 /
#: light 3.01 / HC 4.04）、``border`` 走 ``table.border``（dark 2.56 < 3.0
#: deco 地板）。那 4 条是**基表短fall**，不是换表引入——换表前
#: ``LEGACY_FG_MAP`` 把它们投到调色板 muted 7.5 / border 3.0+，基表原色
#: 从未被真正量到（与 §27.5.1 同类：塌陷替基表挡了枪）。
#:
#: 清零靠的是改基表本身（见 ``ui_spec.ROLES`` 两条 2026-11-10 注）：
#: ``text.faint`` #5F6E82→#6F8198（dark 4.82）、``table.border``
#: #46566B→#566980（dark 3.41）；light 另同步 ``_LIGHT_FG`` 覆盖。
#: **没有放宽阈值、没有单点豁免**——``test_threshold_not_flattened``
#: 仍在旁边钉着 4.5。
KNOWN_TRUECOLOR_BAD = {}

#: 旧取色路径的暗色 ok（回退开关的哨兵值）。
LEGACY_DARK_OK = (110, 231, 160)


class BindBase(unittest.TestCase):
    """两个开关都先清空：用例自己决定开哪一半（默认值由常量测试钉住）。"""

    def setUp(self):
        self._old_color = os.environ.get(B.COLOR_ENV)
        self._old_geom = os.environ.get(B.GEOM_ENV)
        os.environ.pop(B.COLOR_ENV, None)
        os.environ.pop(B.GEOM_ENV, None)
        U.set_theme("dark")

    def tearDown(self):
        for env, old in ((B.COLOR_ENV, self._old_color),
                         (B.GEOM_ENV, self._old_geom)):
            if old is None:
                os.environ.pop(env, None)
            else:
                os.environ[env] = old
        U.set_theme("dark")


class ColorOnBase(BindBase):
    """取色接线显式开启（默认已是 "1"，但仍显式置位：默认值由常量测试钉住，
    行为测试不靠「默认恰好是 1」这条隐式前提）。"""

    def setUp(self):
        super().setUp()
        os.environ[B.COLOR_ENV] = "1"


class ColorBindingTest(ColorOnBase):
    def test_bound_fg_table_keeps_base_roles(self):
        """换表后：65 个 ui 角色各自保留基表色，不再塌到调色板 15 槽。

        旧契约「绑定后 == ``P.role_rgb``」随 ``LEGACY_FG_MAP`` 退化为 chrome
        别名而作废（§26.4.1）。这里钉三件事：dark 逐值等于基表（A1 恒等）、
        三主题唯一色数 58（65 角色 / 7 组同值，A4 保注入）、绑定确实发生。
        """
        for theme in THEMES:
            got = B.bind_theme(theme)
            self.assertTrue(got["bound"])
            self.assertEqual(U.theme_name(), theme)
            bound = {n: U.role_spec(n)[0] for n in U.ROLES}
            self.assertEqual(len(bound), 65)
            self.assertEqual(len(set(bound.values())), 58,
                             "%s 唯一色数变了（65 角色 / 7 组同值）" % theme)
            if theme == "dark":
                for name, rgb in bound.items():
                    self.assertEqual(rgb, tuple(U.ROLES[name]["rgb"]),
                                     "dark.%s 不是基表恒等" % name)

    def test_light_canvas_not_overwritten_by_dark_base(self):
        """回归守卫：浅色 canvas 不许回落到深色底表（快照曾抓到整帧变黑）。"""
        B.bind_theme("light")
        self.assertEqual(U.role_spec("canvas", bg=True)[0], (0xE6, 0xEB, 0xF2))
        self.assertEqual(U.role_spec("surface", bg=True)[0], (0xFA, 0xFB, 0xFD))

    def test_bind_is_idempotent(self):
        B.bind_theme("dark")
        first = B.bind_theme("dark")
        self.assertTrue(first["cached"])
        self.assertEqual(U.role_spec("ok")[0], tuple(U.ROLES["ok"]["rgb"]))

    def test_theme_aliases(self):
        for raw in ("HIGH_CONTRAST", "highcontrast", "hc", "contrast"):
            self.assertEqual(B.palette_theme(raw), "high-contrast")
        self.assertEqual(B.palette_theme("nope"), "dark")
        self.assertTrue(B.is_light("light"))
        self.assertFalse(B.is_light("dark"))


class BaseTableImmutableTest(ColorOnBase):
    """输入源没被写坏：``U.ROLES`` / ``U.BG_ROLES`` 绑定前后逐值快照必须相同。

    为什么这条比「连绑两次逐值相同」（A7）更强：A7 只能证明**当前实现**没
    叠加；本用例证明的是**输入源**没被改写，包括以后别人顺手往
    ``ROLES[role]`` 塞字段、改单值的情况——症状会是「反复绑定颜色越来越
    偏」，且极难归因。模块级 dict 谁都能改，只能靠快照守。

    只做 ``deepcopy`` 前后比较，不假设表结构；新增字段也一并纳入。
    """

    def test_binding_leaves_base_tables_byte_identical(self):
        before_roles = copy.deepcopy(U.ROLES)
        before_bg = copy.deepcopy(U.BG_ROLES)
        for _round in range(2):
            for theme in THEMES:
                B.bind_theme(theme)
        self.assertEqual(U.ROLES, before_roles,
                         "bind_theme 改写了 U.ROLES：变换的输入源被污染")
        self.assertEqual(U.BG_ROLES, before_bg,
                         "bind_theme 改写了 U.BG_ROLES：变换的输入源被污染")

    def test_binding_leaves_base_tables_identical_with_color_off(self):
        """颜色关闭态也必须不动基表（回退路径同样不许写 ``ROLES``）。"""
        os.environ[B.COLOR_ENV] = "0"
        try:
            before_roles = copy.deepcopy(U.ROLES)
            before_bg = copy.deepcopy(U.BG_ROLES)
            for theme in THEMES:
                B.bind_theme(theme)
        finally:
            os.environ.pop(B.COLOR_ENV, None)
        self.assertEqual(U.ROLES, before_roles)
        self.assertEqual(U.BG_ROLES, before_bg)


class OverridePriorityTest(ColorOnBase):
    """收口专用：``ui_spec.ROLES`` 基表常量与令牌覆盖表谁说了算。

    并行线准备改 ``ui_spec.py`` 里三个基表常量（``text.faint`` L57 /
    ``code.num`` L87 / ``diff.del`` L128）。事实是：``bind_theme`` 用
    ``tui_palette.LEGACY_FG_MAP`` 重建 ``_THEME_FG``，覆盖 **64/64** 个角色
    （``U.ROLES`` 与映射表同集）；``role_spec`` 里 ``if ov: spec = dict(
    spec, rgb=ov["rgb"])`` 让覆盖值胜出。所以 BIND=1 时改基表对渲染零影响，
    色值必须改在 ``theme_tokens`` / ``tui_palette``。

    两条路径都钉住：BIND=1 遮蔽、BIND=0 才吃基表——否则收口时两线各改一处，
    会出现「看着都改了、谁都没生效」或「只在一档生效」的互相抵消。
    """

    ROLES_UNDER_TEST = ("text.faint", "code.num", "diff.del")
    SENTINEL = (0x01, 0x02, 0x03)

    def _resolve(self):
        # 渲染器最终读的就是 role_spec；直接取它，不经语义别名换名。
        return {r: U.role_spec(r)[0] for r in self.ROLES_UNDER_TEST}

    def _with_patched_base(self, fn):
        saved = {r: dict(U.ROLES[r]) for r in self.ROLES_UNDER_TEST}
        try:
            for role in self.ROLES_UNDER_TEST:
                U.ROLES[role]["rgb"] = self.SENTINEL
            return fn()
        finally:
            for role, spec in saved.items():
                U.ROLES[role].clear()
                U.ROLES[role].update(spec)

    def test_bound_path_ignores_ui_spec_base_constants(self):
        B.bind_theme("dark")
        before = self._resolve()
        after = self._with_patched_base(self._resolve)
        self.assertEqual(after, before, "BIND=1 时基表常量竟参与了取色")
        for role in self.ROLES_UNDER_TEST:
            self.assertNotEqual(after[role], self.SENTINEL, role)

    def test_unbound_path_does_read_ui_spec_base_constants(self):
        os.environ[B.COLOR_ENV] = "0"
        try:
            B.bind_theme("dark")          # 关闭态：set_theme 清空覆盖表
            got = self._with_patched_base(self._resolve)
        finally:
            os.environ.pop(B.COLOR_ENV, None)
        for role in self.ROLES_UNDER_TEST:
            self.assertEqual(got[role], self.SENTINEL, role)


#: ``test_both_envs_are_read_in_exactly_one_module`` 的**唯一**豁免表：
#: env 名 → {允许出现该字面量的路径: 为什么}。**按 env 分开**：探针只碰
#: 颜色开关，几何开关不该因为这条豁免被顺带放行。
#:
#: 加进来 **≠**「env 允许多处消费」。判据不是「文件里有没有这串字」，而是
#: 「这个读取点会不会提供第二份默认值、会不会参与产品绑定决策」：
#:
#: * ``tui_render_bind``：唯一默认值出口（``COLOR_DEFAULT`` / ``GEOM_DEFAULT``）；
#: * ``tui_theme_probe``（仅颜色开关）：**读数探针**。``_ENV_KEYS`` 只把 env
#:   原样打印进 provenance（不回流任何分支）；``_apply_theme`` 为测 HC 会在
#:   ``try/finally`` 内临时置 ``1`` 并在 finally 还原（``--selftest`` 专门断言
#:   注入异常后也还原），默认值仍取 ``B.color_enabled()`` → ``COLOR_DEFAULT``，
#:   探针自己不写默认字面量。它**不参与产品决策**，退出后环境与主题表都复原。
#:   三条牙（无第二个默认值 / 正常路径全量还原 / 输出标 ``forced_env``）见
#:   ``ThemeProbeReadOnlyTest``——白名单是有条件赦免，不是免检。
ENV_READ_ALLOWLIST = {
    B.COLOR_ENV: {
        "xlly_harness/cli/tui_render_bind.py": "唯一默认值出口",
        "xlly_harness/cli/tui_theme_probe.py":
            "读数探针：只打印 + 测量期临时置位并 finally 还原，不提供默认值",
    },
    B.GEOM_ENV: {
        "xlly_harness/cli/tui_render_bind.py": "唯一默认值出口",
    },
}


class DefaultValueTest(BindBase):
    """默认值与开关拆分：默认值只从常量出口出，env 字面量只出现在豁免表内。

    具体值（``COLOR_DEFAULT="1"`` / ``GEOM_DEFAULT="1"``）是 2026-11-10 的
    裁决，这里**钉值**——它已经不再是「待中央裁」的状态。

    **翻转理由**（0 → 1）：旧值 "0" 是换表前的裁决，那时开=65 角色经
    ``LEGACY_FG_MAP`` 塌到 15 语义槽（实测 dark 11 色），关才是现状。换表后
    开=基表 + 主题变换（dark 58 / light 58 / HC 58 唯一色），关闭态退回旧
    ``ui_spec`` 主题表。代价是 256 档 light 27→21、HC 42→40，已登记为退出
    条件 4 的欠账；开默认不是「四条全绿」的结果，见 ``COLOR_DEFAULT`` 注文
    里的可测差与代码。**只改值不改这句话**会让下一个人以为 0 才是原意。

    判据已从「只准一个文件出现这串字」改为「出现集合 == ``ENV_READ_ALLOWLIST``」：
    原判据把「读数探针打印 env」与「第二处消费默认值」混为一谈，结果是**拦错了
    对象**——真正要防的是第二份默认值，不是第二个打印点。收紧方式见该表注文。
    """

    def test_both_envs_are_read_in_exactly_one_module(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        pkg = os.path.join(root, "xlly_harness")
        for env in (B.COLOR_ENV, B.GEOM_ENV):
            hits = []
            for dirpath, dirnames, filenames in os.walk(pkg):
                dirnames[:] = [d for d in dirnames if d != "__pycache__"]
                for fn in sorted(filenames):
                    if not fn.endswith(".py"):
                        continue
                    path = os.path.join(dirpath, fn)
                    with open(path, "r", encoding="utf-8",
                              errors="ignore") as fh:
                        if env in fh.read():
                            hits.append(os.path.relpath(path, root)
                                        .replace("\\", "/"))
            self.assertEqual(sorted(hits), sorted(ENV_READ_ALLOWLIST[env]),
                             "%s 的出现集合与 ENV_READ_ALLOWLIST[%s] 不符"
                             "（多出/少了/换了文件）：%s" % (env, env, hits))

    def test_split_defaults(self):
        """拆开后的默认值：颜色 1（换表后不再是降级）、几何 1（正确性改进）。"""
        os.environ.pop(B.COLOR_ENV, None)
        os.environ.pop(B.GEOM_ENV, None)
        self.assertEqual(B.COLOR_DEFAULT, "1")
        self.assertEqual(B.GEOM_DEFAULT, "1")
        self.assertTrue(B.color_enabled())
        self.assertTrue(B.geom_enabled())

    def test_defaults_come_from_the_constants_not_literals(self):
        saved = (B.COLOR_DEFAULT, B.GEOM_DEFAULT)
        try:
            # 故意设成与当前默认**相反**的值：默认已是 "1"，若这里还写 "1"
            # 就证明不了「求值真的走常量出口」（等价于恒真断言）。
            B.COLOR_DEFAULT = "0"
            self.assertFalse(B.color_enabled(),
                             "颜色默认值没走 COLOR_DEFAULT：调用点另写了字面量")
            B.GEOM_DEFAULT = "0"
            self.assertFalse(B.geom_enabled(),
                             "几何默认值没走 GEOM_DEFAULT：调用点另写了字面量")
        finally:
            B.COLOR_DEFAULT, B.GEOM_DEFAULT = saved

    def test_legacy_whole_package_env_is_gone(self):
        """旧的整包开关不再被读取：设了它，两个半开关仍各自按默认走。"""
        os.environ.pop(B.COLOR_ENV, None)
        os.environ.pop(B.GEOM_ENV, None)
        os.environ["XLLY_TUI_BIND"] = "1"
        try:
            self.assertTrue(B.color_enabled(),
                            "颜色默认已是 1；旧整包开关不该把它拉回关闭态")
            self.assertTrue(B.geom_enabled())
        finally:
            os.environ.pop("XLLY_TUI_BIND", None)

    def test_legacy_env_warns_instead_of_silent_ignore(self):
        """旧名存在时必须出声：静默忽略 == 缺失基线被当空基线，同一类毛病。

        三件事分开钉：没有旧名时不提示；有旧名时提示文本含新旧名；同一
        进程只提示一次（每帧都写 stderr 会打花全屏界面）。
        """
        os.environ.pop(B.LEGACY_ENV, None)
        saved_warned = B._LEGACY_WARNED
        try:
            B._LEGACY_WARNED = False
            self.assertEqual(B.legacy_env_notice(), "")
            buf = io.StringIO()
            self.assertEqual(B.warn_legacy_env(buf), "", "无旧名竟写了提示")
            self.assertEqual(buf.getvalue(), "")

            os.environ[B.LEGACY_ENV] = "1"
            notice = B.legacy_env_notice()
            self.assertIn(B.LEGACY_ENV, notice)
            self.assertIn(B.COLOR_ENV, notice)
            self.assertIn(B.GEOM_ENV, notice)

            buf = io.StringIO()
            self.assertEqual(B.warn_legacy_env(buf), notice)
            self.assertEqual(buf.getvalue(), notice + "\n")
            # 第二次必须安静（防每帧刷屏），但仍返回空串表示「不再提示」。
            buf2 = io.StringIO()
            self.assertEqual(B.warn_legacy_env(buf2), "")
            self.assertEqual(buf2.getvalue(), "")
        finally:
            os.environ.pop(B.LEGACY_ENV, None)
            B._LEGACY_WARNED = saved_warned

    def test_explicit_words_override_default(self):
        for word in ("0", "off", "no", "false", "disabled",
                     "OFF", " False ", "Disabled"):
            with self.subTest(word=word):
                for env in (B.COLOR_ENV, B.GEOM_ENV):
                    os.environ[env] = word
                try:
                    self.assertFalse(B.color_enabled())
                    self.assertFalse(B.geom_enabled())
                finally:
                    for env in (B.COLOR_ENV, B.GEOM_ENV):
                        os.environ.pop(env, None)


class ThemeProbeReadOnlyTest(BindBase):
    """``ENV_READ_ALLOWLIST`` 的三条牙：探针是**有条件赦免**，不是免检。

    白名单只回答「这个文件为什么允许出现开关字面量」，不回答「它会不会变成
    第二份默认值」。后者由本类守：探针一旦写出自己的默认值、正常返回不还原
    环境、或输出里不标 ``forced_env``，这里立刻红——红的是**具体那一条**，
    不会被白名单条目盖住。
    """

    @staticmethod
    def _probe_path():
        return os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "xlly_harness", "cli", "tui_theme_probe.py")

    def _run_probe(self, argv):
        buf = io.StringIO()
        saved = sys.stdout
        sys.stdout = buf
        try:
            rc = PROBE.main(argv)
        finally:
            sys.stdout = saved
        return rc, buf.getvalue()

    def test_probe_has_no_default_value_for_color_env(self):
        """牙一：探针模块内不得给出第二个默认值。

        可执行形式取「带默认值的读取」：``environ.get(<开关>, <默认>)`` /
        ``getenv(<开关>, <默认>)`` / 引用 ``COLOR_DEFAULT``。三种都能真红；
        不带默认的 ``environ.get(B.COLOR_ENV)``（只为保存原值）与强制置位
        ``os.environ[B.COLOR_ENV] = "1"`` 不算默认值，故不误杀。
        """
        with open(self._probe_path(), "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn(
            "COLOR_DEFAULT", src,
            "探针引用了 COLOR_DEFAULT：默认值必须只有 tui_render_bind 一个出口，"
            "要在探针里读现状请走 B.color_enabled()/B.COLOR_DEFAULT 本身")
        name = r'(?:(?:B\.)?COLOR_ENV|"XLLY_TUI_BIND_COLOR")'
        reads = re.findall(
            r"(?:environ|getenv)\s*(?:\.get)?\(\s*" + name + r"\s*,", src)
        self.assertEqual(
            reads, [],
            "探针出现了带默认值的开关读取（第二份默认值）：%r" % (reads,))

    def test_probe_restores_environ_on_normal_path(self):
        """牙二：正常返回也必须逐项还原 ``os.environ``。

        ``--selftest`` 只覆盖「注入异常 → finally 触发」；正常返回同样走
        finally，但没有断言就只是「应该还原」。这里比**全量快照**，不只比
        那一个变量——顺带抓住探针顺手动别的 env。
        """
        os.environ[B.COLOR_ENV] = "0"   # 显式关闭，确保真的走进强制开启分支
        snap = dict(os.environ)
        try:
            rc, _out = self._run_probe(
                ["--theme", "high-contrast", "--width", "100"])
            after = dict(os.environ)
        finally:
            os.environ.pop(B.COLOR_ENV, None)
        self.assertEqual(rc, 0)
        self.assertEqual(
            after, snap,
            "探针正常返回后 os.environ 未逐项还原（差值=%r）"
            % ({k: (snap.get(k), after.get(k)) for k in set(snap) ^ set(after)}))

    def test_probe_marks_forced_env_in_output(self):
        """牙三：被强制开启时，输出必须标出 ``forced_env``。

        探针跑的是一个**被临时改写过的世界**：用户显式置 0、探针强行置 1
        才测得到 HC。读数必须标明这次置位，否则会被人当作用户屏幕的现状
        引用。默认值已是 1 也不影响这条——它约束的是「改过 env」这个事实。
        """
        os.environ[B.COLOR_ENV] = "0"
        try:
            rc, out = self._run_probe(
                ["--theme", "high-contrast", "--width", "100"])
        finally:
            os.environ.pop(B.COLOR_ENV, None)
        self.assertEqual(rc, 0)
        self.assertIn(
            "forced_env=%s=1" % B.COLOR_ENV, out,
            "探针强制开启后没有在输出里标 forced_env：读数会被误当默认行为")


class ClosedPathIsolationTest(BindBase):
    """关闭路径不触达变换式：换表不该影响关闭态的任何一个字节。

    方向是「会不会误进」：把 ``_fg_table`` / ``_bg_table`` 换成炸弹，关闭态
    绑定仍必须正常返回 ``color-disabled``。这条是可重跑的结构判据；
    逐字节比对见 ``2026-11-10/tui-style-rollback/work/verify_closed_path_bytes.py``
    （对任意 git rev 重跑，比对三主题 × 65 角色的取色表哈希）。
    """

    def test_color_off_never_calls_color_tables(self):
        saved = (B._fg_table, B._bg_table)

        def boom(*a, **k):
            raise AssertionError(
                "关闭态调用了取色表：变换式漏进了不该进的分支")

        B._fg_table = boom
        B._bg_table = boom
        os.environ[B.COLOR_ENV] = "0"   # 默认已翻 1，关闭态必须显式声明
        try:
            for theme in THEMES:
                got = B.bind_theme(theme)
                self.assertFalse(got["bound"])
                self.assertEqual(got["reason"], "color-disabled")
                # 关闭态的既有行为：light 用旧 light 表，其余回 dark。这不是
                # 本笔引入的差异，而是「关闭态字节可复现」本身的定义。
                self.assertEqual(
                    U.theme_name(), "light" if theme == "light" else "dark")
        finally:
            os.environ.pop(B.COLOR_ENV, None)
            B._fg_table, B._bg_table = saved


class ContrastTest(ColorOnBase):
    def test_truecolor_failures_are_known(self):
        """15 语义角色真彩档：不达标集合 == ``KNOWN_TRUECOLOR_BAD``（±0.05）。

        换表前这里写的是「0 条」——那是 ``LEGACY_FG_MAP`` 塌陷的结果，不是
        基表的质量。换表后基表原色第一次被真实量到，不达标项如实登记。
        """
        actual = {}
        for theme in THEMES:
            rows = B.contrast_rows(theme, "truecolor")
            self.assertEqual(len(rows), 15)
            for row in rows:
                if not row["ok"]:
                    actual[(theme, row["role"])] = row["ratio"]
        self.assertEqual(set(actual), set(KNOWN_TRUECOLOR_BAD),
                         "真彩档不达标集合发生了变化：%s" % actual)
        for key, want in KNOWN_TRUECOLOR_BAD.items():
            self.assertAlmostEqual(actual[key], want, delta=0.05,
                                   msg="%s 预期 %.2f 实测 %.2f"
                                   % (key, want, actual[key]))

    def test_degrade16_body_failures_are_known(self):
        """16 档正文级：不达标集合 == ``KNOWN_16_BAD``，数值与实测一致（±0.05）。"""
        actual = {}
        for theme in THEMES:
            for row in B.contrast_rows(theme, "16"):
                if row["ok"]:
                    continue
                if P.ROLE_RULE[row["role"]][0] != "body":
                    continue
                actual[(theme, row["role"])] = row["ratio"]
        self.assertEqual(set(actual), set(KNOWN_16_BAD),
                         "16 档正文级不达标集合发生了变化：%s" % actual)
        for key, want in KNOWN_16_BAD.items():
            self.assertAlmostEqual(actual[key], want, delta=0.05,
                                   msg="%s 预期 %.2f 实测 %.2f"
                                   % (key, want, actual[key]))

    def test_base_shortfall_roles_hold_their_floors(self):
        """基表短fall 两角色：``text.faint`` 正文级 4.5、``table.border`` 3.0。

        2026-11-10 修前，dark canvas 上分别是 **3.69 / 2.56**（后者已低于 3.0
        硬地板）。这里**按角色**（不经语义别名）逐主题、逐开关状态判：
        开启态走基表 + 变换，关闭态走 ``ui_spec`` 原表（light 用 ``_LIGHT_FG``），
        两条路径都要过——light 的旧覆盖值 #6B7C91 只有 3.57，正是关闭态漏改点。

        **反向判据**：把 ``ui_spec`` 里这两个值改回 #5F6E82 / #46566B，
        本条与 ``test_truecolor_failures_are_known`` 必须同时红。只验「改完绿」
        等于不知道断言有没有真的在管这两处。
        """
        cases = (("text.faint", 4.5), ("table.border", 3.0))
        for env in ("1", "0"):
            os.environ[B.COLOR_ENV] = env
            for theme in THEMES:
                B.bind_theme(theme)
                canvas = U.role_spec("canvas", bg=True)[0]
                for role, floor in cases:
                    rgb = U.role_spec(role)[0]
                    got = P.contrast(rgb, canvas)
                    self.assertGreaterEqual(
                        got + 1e-9, floor,
                        "COLOR=%s %s / %s 对比度 %.2f < %.1f（rgb=%r）"
                        % (env, theme, role, got, floor, rgb))

    def test_threshold_not_flattened(self):
        """阈值仍是 WCAG AA 4.5：不许为了全绿改判定口径。"""
        for role in ("ok", "warn", "muted", "text_dim"):
            self.assertEqual(P.ROLE_RULE[role], ("body", 4.5))

    def test_degrade16_surface_layers_collapse_is_reported(self):
        """16 档背景层次会量化到同色（ratio=1.00）——如实记录，不抹平。"""
        for theme in THEMES:
            bad = {r["role"] for r in B.contrast_rows(theme, "16")
                   if not r["ok"] and P.ROLE_RULE[r["role"]][0] == "surface"}
            self.assertIn("surface", bad)


class GeometryTest(BindBase):
    def test_split_columns_matches_legacy_formula(self):
        for cols in (40, 60, 80, 100, 120, 160, 200):
            side = L._sidebar_width(cols)
            self.assertEqual(B.split_columns(cols, side),
                             max(0, cols - side - L.SIDEBAR_GAP),
                             "cols=%d 几何不等值" % cols)

    def test_geom_off_returns_legacy_formula(self):
        """GEOM=0：几何回到旧算式（与 side/gap 的每一档逐值相同）。"""
        os.environ[B.GEOM_ENV] = "0"
        try:
            self.assertFalse(B.geom_enabled())
            for cols in (40, 60, 80, 100, 120, 160, 200):
                side = L._sidebar_width(cols)
                want = max(0, cols - side - L.SIDEBAR_GAP)
                self.assertEqual(B.split_columns(cols, side), want,
                                 "cols=%d 关闭几何后未回到旧值" % cols)
                self.assertEqual(B.split_columns(cols, side, 3),
                                 max(0, cols - side - 3))
        finally:
            os.environ.pop(B.GEOM_ENV, None)

    def test_split_columns_never_negative(self):
        self.assertEqual(B.split_columns(0, 0), 0)
        self.assertEqual(B.split_columns(30, 500), 0)


#: 角色计数欠账登记。字段口径**沿用既有两套**（``tests/contrast_matrix_test.py``
#: 的 ``_STATIC_DEFECTS`` 与 ``tests/fixtures/contrast_focus_body_debt.json``）：
#: observed / origin / remove_when，不新开一套格式。
#:
#: 为什么要有它：``ROLES_N`` 的 64→65 原先只写进 ``LegacyDistinctTest`` 的
#: docstring——那是一句**解释**，不是一条能被机器读到的**委托**。本表把它变成
#: ``test_role_count_debt_is_self_announcing`` 的输入：改坏 ``DISTINCT_N`` 的
#: 形状、或让 ``ROLES_N`` 与 ``U.ROLES`` 脱节，这条守卫当场红并点名本表。
#:
#: 行号按项目纪律绑提交（无提交号的行号不进记录）：``@80237024`` 是加本表之前
#: 的最后一笔，从该提交内容读数。
ROLE_COUNT_DEBT = {
    "roles-n-and-single-distinct-n": {
        "location": "tests/tui_render_bind_test.py::LegacyDistinctTest "
                    "(@80237024:392)、ROLES_N (@80237024:409)、"
                    "DISTINCT_N (@80237024:410)",
        "observed": "ROLES_N 曾写 64，而 U.ROLES 实际 65（sel.solid.text 早已"
                    "进基表、断言没跟上）；三主题共用单一 DISTINCT_N 使断言"
                    "**结构上不可能同时成立**（light 本就 56，dark/HC 57）。"
                    "2026-11-10 第一笔起：ROLES_N=65、DISTINCT_N 改为按主题"
                    "映射（dark/HC 58、light 56）。",
        "origin": "历史遗留（早于本轮）。第一笔只是让断言追上基表、把单常量"
                  "换成按主题真值表；64→65 不是第一笔引入的色数变化。",
        "remove_when": "三主题各自计数（DISTINCT_N 为按主题映射）且三表读数"
                       "连续两轮不变后删除。若有人把 DISTINCT_N 改回单一 65，"
                       "守卫必须红——那是本表存在的唯一理由；拆除本表前先删"
                       "守卫，不许只删记录留断言。",
    },
}


def _class_assignments(cls_name, names):
    """取本文件内 ``class <cls_name>`` 类体中 ``NAME = <expr>`` 的 AST 表达式。

    为什么不用运行时 ``getattr``：要判的是「这个常量**还是不是手写字面量**」。
    派生写法（``len(U.ROLES)``）与字面量（``65``）在运行时都是 ``int``，只有
    看源码 AST 才分得开——这正是欠账登记「必要性」判据的落点。
    """
    with open(os.path.abspath(__file__), "r", encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            found = {}
            for stmt in node.body:
                if not isinstance(stmt, ast.Assign):
                    continue
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name) and tgt.id in names:
                        found[tgt.id] = stmt.value
            return found
    return {}


class LegacyDistinctTest(BindBase):
    """COLOR=0 / GEOM=1：65 角色去重，dark/HC **58** 色、light **57** 色。

    这组数字是「拆开关没有顺手改到颜色表」的机械证据：
    颜色接线关闭时，取色必须逐值等于旧 ``ui_spec`` 表。
    同时钉住事实：旧路径下 high-contrast 不可达（``theme_name`` 回 ``dark``）。

    2026-11-10 订正（本笔 = 修基表 ``tool.memory == block.thinking``）：

    * ``ROLES_N`` 64→65：``sel.solid.text`` 早前加入基表、断言没跟上。这是**既有
      欠账**，不是本笔引起——本笔之前单独跑本类就得到 ``65 != 64``。
    * 唯一色数不能再用单一常量：三主题本来就**不相等**（light 的 ``_LIGHT_FG``
      覆盖值不同，例如 light 下 ``block.thinking==heading3``、``info==link``）。
      故改成按主题的真值表：dark/HC 58、light 57；同值组 dark/HC 7、light 8。
    * light 56→57 是**修基表短fall** 的直接结果：``_LIGHT_FG["text.faint"]``
      从 #6B7C91（与另一角色同值）改成 #4F6176（唯一），同值组 9→8。
      dark 58 / HC 58 不受影响——那两个值在关闭态根本不走 light 覆盖表。
    * dark 57→58 与同值组 8→7，才是本笔的直接结果（``#B296FF`` 那组被拆开）。

    上述「既成事实」不再只活在本 docstring 里：``ROLE_COUNT_DEBT`` 登记了
    现状 / 来源 / 删除条件与绑提交的位置，``test_role_count_debt_is_self_announcing``
    是它的执行器——改坏 ``DISTINCT_N`` 的形状或让 ``ROLES_N`` 与基表脱节，
    守卫立即红并点名该登记。
    """

    ROLES_N = 65
    DISTINCT_N = {"dark": 58, "light": 57, "high-contrast": 58}
    DUP_PAIRS = {"dark": 7, "light": 8, "high-contrast": 7}

    def setUp(self):
        super().setUp()
        # 本类测的是**旧路径**（``ui_spec`` 基表字面量），必须显式关闭取色。
        # 2026-11-10 默认翻成 "1" 之后，若继续依赖「默认恰好是 0」，翻默认
        # 那一刻整类会悄悄变成在测新路径——正是本类要防的那类无感漂移。
        os.environ[B.COLOR_ENV] = "0"

    def test_role_count_debt_is_self_announcing(self):
        """欠账委托的机器判据：改坏形状必须红，且点名 ``ROLE_COUNT_DEBT``。

        判据不是「docstring 记了一句」，而是三条可执行断言：

        1. ``DISTINCT_N`` 必须是**按主题映射**——改回单一 ``65`` 立刻红
           （三主题期望值不相等，单一常量结构上不可能同时成立，这正是原欠账）；
        2. ``ROLES_N`` 必须等于 ``len(U.ROLES)``——基表增删角色而断言没跟上时红，
           避免 64→65 那种「数字比基表晚一步」再次无声发生；
        3. 登记四字段齐全、``location`` 指向本文件本类——记录被搬走或改成
           另一处符号时红，保证「改断言必须看见记录」。

        **反向判据（登记必要性）**：本登记存在的唯一理由是「计数期望值仍是
        手写字面量、需要一条守卫把它绑回基表」。一旦 ``ROLES_N`` / ``DISTINCT_N``
        被改成派生写法（例如 ``ROLES_N = len(U.ROLES)``），豁免理由消失，本条
        **必须红**并提示删除登记——否则它会静默地一直绿下去，变成又一句解释。
        判据看源码 AST 而非运行时值：``65`` 与 ``len(U.ROLES)`` 在运行时同型。
        """
        reg = ROLE_COUNT_DEBT["roles-n-and-single-distinct-n"]
        self.assertIsInstance(
            self.DISTINCT_N, dict,
            "DISTINCT_N 又变回单值了：dark/HC 与 light 的期望值不相等，"
            "单一 65 不可能同时成立（见 ROLE_COUNT_DEBT"
            "['roles-n-and-single-distinct-n']）")
        self.assertEqual(sorted(self.DISTINCT_N), sorted(THEMES),
                         "DISTINCT_N 的主题集合与 THEMES 不一致")
        self.assertEqual(
            self.ROLES_N, len(U.ROLES),
            "ROLES_N 与 U.ROLES 实际条数不一致：欠账登记已过期，先改 "
            "ROLE_COUNT_DEBT 再改这里的常量")
        for field in ("location", "observed", "origin", "remove_when"):
            self.assertTrue(str(reg.get(field) or "").strip(),
                            "ROLE_COUNT_DEBT 缺字段 %s" % field)
        self.assertIn("tests/tui_render_bind_test.py::LegacyDistinctTest",
                      reg["location"],
                      "欠账记录的 location 不再指向本类：记录与断言已脱钩")

        # 反向：登记必要性。手写字面量是「需要豁免」的唯一理由。
        exprs = _class_assignments(
            "LegacyDistinctTest", ("ROLES_N", "DISTINCT_N", "DUP_PAIRS"))
        self.assertIsInstance(
            exprs.get("DISTINCT_N"), ast.Dict,
            "DISTINCT_N 在源码里已不是字面量映射（改回单一 65 也走这一支）："
            "形状守卫与欠账登记同时失效，先确认改动再把 ROLE_COUNT_DEBT 删掉")
        derived = [name for name, expr in exprs.items()
                   if not isinstance(expr, (ast.Constant, ast.Dict))]
        self.assertEqual(
            derived, [],
            "本债已清：%s 已改为派生写法，ROLE_COUNT_DEBT 的豁免理由消失——"
            "请删除该登记及本条反向判据（保留正向形状守卫可另立用例）"
            % ", ".join(derived))

    def _table(self, theme):
        B.bind_theme(theme)
        table = {r: U.role_spec(r)[0] for r in U.ROLES}
        return table, U.theme_name()

    def test_color_off_keeps_legacy_distinct(self):
        for theme in ("dark", "light", "high-contrast"):
            with self.subTest(theme=theme):
                table, tname = self._table(theme)
                self.assertEqual(len(table), self.ROLES_N)
                groups = {}
                for rgb in table.values():
                    groups.setdefault(tuple(rgb), []).append(1)
                self.assertEqual(len(groups), self.DISTINCT_N[theme],
                                 "%s 去重色数变了" % theme)
                self.assertEqual(len(groups) - (self.DISTINCT_N[theme]
                                                - self.DUP_PAIRS[theme]),
                                 self.DUP_PAIRS[theme],
                                 "%s 重复组数变了" % theme)
                if theme == "high-contrast":
                    self.assertEqual(tname, "dark",
                                     "旧路径的 HC 应是不可达（回落 dark）")

    def test_geom_on_does_not_touch_color_table(self):
        """COLOR=0（本类 setUp 显式关闭）+ GEOM=1（几何默认）：仍是基表色数。"""
        self.assertTrue(B.geom_enabled())
        self.assertFalse(B.color_enabled())
        table, _ = self._table("dark")
        self.assertEqual(len({tuple(c) for c in table.values()}),
                         self.DISTINCT_N["dark"])
        self.assertNotEqual(len({tuple(c) for c in table.values()}), 11,
                            "拆分后默认态退化成了接线后的 11 色")


class DedupSlotTest(ColorOnBase):
    """§28.4 的 256 档同槽去重：三主题真值表 + 三条属性 + 一条双向判据。

    背景：翻默认值那一笔（``6a7df02d``）承认了「256 档 light 27→21、HC 40」
    这笔代价，并把它挂给「256 槽位去重选色」。第四笔就是还这笔账，验收是
    父线给的硬条件：**light 的 256 档唯一色必须回到 ≥ 27（与翻默认前持平）**，
    HC 的 42→40 同样要恢复。

    钉三件事，每件都是可重跑的读法而不是一次性快照：

    1. 真值表 ``UNIQUE_256``：dark 42 / light 29 / high-contrast 45。同一张表
       里 light ≥ ``LIGHT_FLOOR``（27），HC 高于关闭态基线 42——两格分开断言，
       免得将来一个掉到 28、另一个掉回 41 时「总数没超」把红盖住。
    2. 属性：挪动过的颜色**色相偏移 ≤2°**、**对比度 ≥ 角色下限 ×1.10**；
       挪动的**基表色组**数写死在 ``MOVED_GROUPS``（light 8 / HC 5）——数字变
       了就说明选择器口径变了，要重看而不是默默接受。
    3. dark 不参与去重：逐角色等于 ``U.ROLES`` 基表色。「dark 逐字节等于基表」
       是换表那笔的硬约束，去重不许从侧门把它改掉。

    **双向判据**（``test_dedup_is_what_holds_the_count``）：把 ``_DEDUP_MAXDEV``
    临时压成 0（只剩单通道跨边界那一半候选），light 必须掉到 27 以下。只验
    「开着的时候数是 29」等于不知道这条断言有没有在管去重——反向跑一次才说明
    29 这个数**是去重给的**。恢复与清缓存都在 ``finally`` 里做，不留污染。

    另有一条 ``test_margin_rejects_candidate_that_eats_the_floor``：A256-3 的
    「≥ 下限×1.10」在真实表上从不触发，必须造一个能触发的情形，否则它是注释
    而不是判据。构造与两个方向都写在那条用例里。
    """

    #: 去重后每个主题的 256 唯一槽数（2026-11-10 第四笔实测，bg=truecolor）。
    UNIQUE_256 = {"dark": 42, "light": 29, "high-contrast": 45}

    #: 去重实际挪动的「基表色组」数（同色角色共用一次变换，故按组不按角色）。
    MOVED_GROUPS = {"light": 8, "high-contrast": 5}

    #: 父线硬验收：light 256 唯一色不得低于翻默认前的 27。
    LIGHT_FLOOR = 27

    def _table(self, theme):
        B._FG_CACHE.clear()
        B._SENTINEL.clear()
        B.bind_theme(theme)
        return {r: tuple(U.role_spec(r)[0]) for r in U.ROLES}

    @staticmethod
    def _slots(table):
        return {P.rgb_at_level(rgb, "256") for rgb in table.values()}

    @staticmethod
    def _reference(theme):
        """去重**之前**的变换结果：按基表分组、组内取最严下限。

        返回 ``(conv, roles_of)``：``conv`` 是**原始基色** → 变换后色（键必须
        是原始基色，调用方用它查 ``U.ROLES[role]["rgb"]``），``roles_of`` 是
        变换后色 → 该色承载的角色（同一个变换后色可能被多个基表组共用，
        例如高对比的提亮裁剪，故用 ``setdefault`` 合并）。

        「去重之前」= §26.4 变换（HC 另含 §29 的基色覆盖）。不套基色覆盖，
        那 8 个基色会被当成「去重挪动」计进 ``MOVED_GROUPS``，判据就从量去重
        变成了量基表。
        """
        raw = {n: tuple(s["rgb"]) for n, s in U.ROLES.items()}
        fix = ({c: B._HC_BASE_FIX.get(c, c) for c in set(raw.values())}
               if theme == "high-contrast" else {c: c for c in set(raw.values())})
        groups = {}
        for name, rgb in raw.items():
            groups.setdefault(fix[rgb], []).append(name)
        floors = {rgb: max(B._floor_of(r) for r in roles)
                  for rgb, roles in groups.items()}
        lifted = {rgb: B._transform_one(theme, rgb, floors[rgb]) for rgb in groups}
        conv = {c: lifted[fix[c]] for c in fix}
        roles_of = {}
        for rgb, color in conv.items():
            roles_of.setdefault(color, []).extend(groups[fix[rgb]])
        return conv, roles_of

    def test_unique_256_slots_match_truth_table(self):
        for theme in THEMES:
            with self.subTest(theme=theme):
                got = len(self._slots(self._table(theme)))
                self.assertEqual(
                    got, self.UNIQUE_256[theme],
                    "%s 的 256 唯一槽数变了：%d != %d。若确认是有意的选色改动，"
                    "同步改 UNIQUE_256 并在 §28.4 记录读数；若是回退，说明 "
                    "_dedupe_slots 没跑到或候选集被削" % (theme, got,
                                                         self.UNIQUE_256[theme]))

    def test_light_restores_pre_flip_baseline(self):
        """父线硬验收单独成条：light ≥ 27，HC 高于关闭态 42。"""
        light = len(self._slots(self._table("light")))
        self.assertGreaterEqual(
            light, self.LIGHT_FLOOR,
            "light 256 唯一色掉到 %d（< %d）：翻默认前是 27，第四笔的验收条件"
            "是不得低于它。别用「总数没超」说服自己，这条就是那 6 个颜色的账"
            % (light, self.LIGHT_FLOOR))
        hc = len(self._slots(self._table("high-contrast")))
        self.assertGreater(
            hc, 42,
            "high-contrast 256 唯一色 %d 未超过关闭态基线 42：42→40 那笔代价"
            "没有还上" % hc)

    def test_dark_is_not_deduped(self):
        table = self._table("dark")
        for role in U.ROLES:
            self.assertEqual(
                table[role], tuple(U.ROLES[role]["rgb"]),
                "dark 的 %s 被改动了：dark 是恒等变换，去重不许从侧门改它"
                "（§28.4 A256-2：dark 同槽组全是同色相族，不需要动）" % role)

    def test_moves_stay_within_hue_and_floor(self):
        for theme in ("light", "high-contrast"):
            with self.subTest(theme=theme):
                ref, roles_of = self._reference(theme)
                table = self._table(theme)
                moved = {}
                for role, rgb in table.items():
                    old = ref[U.ROLES[role]["rgb"]]
                    if rgb != old:
                        moved.setdefault(old, set()).add(rgb)
                self.assertEqual(
                    len(moved), self.MOVED_GROUPS[theme],
                    "%s 挪动的色组数 %d != %d：选择器口径变了" %
                    (theme, len(moved), self.MOVED_GROUPS[theme]))
                bg = tuple(P.role_rgb(theme, "dbg"))
                for old, new_set in moved.items():
                    self.assertEqual(
                        len(new_set), 1,
                        "%s 的 %s 组被拆到了多个新值 %s：同组角色必须共用"
                        "一次变换" % (theme, old, sorted(new_set)))
                    new = next(iter(new_set))
                    floor = max(B._floor_of(r) for r in roles_of[old])
                    gap = B._hue_gap(B._hue_of(old), B._hue_of(new))
                    self.assertLessEqual(
                        gap, B._DEDUP_HUE,
                        "%s 的 %s→%s 色相偏了 %.2f°（> %.1f°），这不是"
                        "微调而是换色" % (theme, old, new, gap, B._DEDUP_HUE))
                    ratio = U.contrast(new, bg) / floor
                    self.assertGreaterEqual(
                        ratio, B._DEDUP_MARGIN - 1e-9,
                        "%s 的 %s→%s 对比度只剩角色下限的 %.2f 倍（< %.2f），"
                        "去重吃掉了安全余量" % (theme, old, new, ratio,
                                            B._DEDUP_MARGIN))

    def test_margin_rejects_candidate_that_eats_the_floor(self):
        """A256-3 不是恒真的摆设：造一个**会红**的输入。

        `_pick_move` 的拒绝理由是「对比度 ≥ 角色下限 ×1.10」。若这条只在
        真实表上跑、永远没有候选触发，它就只是注释。这里用 light 的真实角色色
        `(18,106,52)`（`rail` / `block.assistant` 共用，canvas 上 5.59）构造：
        只留一个空槽 `(0,135,0)`，该槽里最好的候选是 `(20,116,57)`——对比度
        **4.89**，高于地板 4.5、低于 4.5×1.10=4.95。判据必须拒绝它；把余量
        临时降到 1.00，同一次调用就必须接受它。

        两个方向写在同一用例里：只断言「拒绝」分不清是判据给的还是占用给的。
        """
        bg = tuple(P.role_rgb("light", "dbg"))
        color = (18, 106, 52)
        free = (0, 135, 0)
        floor = 4.5
        free_slot = P.rgb_at_level(free, "256")
        cands = B._cell_moves(color) + B._scale_moves(color)
        occupied = {P.rgb_at_level(c, "256") for c in cands} - {free_slot}
        occupied.add(P.rgb_at_level(color, "256"))
        kwargs = dict(used={color}, occupied=occupied, bg=bg,
                      bg16=P.rgb_at_level(bg, "16"),
                      floor_of={color: floor},
                      roles_of={color: ["rail", "block.assistant"]},
                      orig={color: color}, keep_gain=False)
        self.assertIsNone(
            B._pick_move(color, **kwargs),
            "候选 (20,116,57) 把对比度从 5.59 掉到 4.89，吃掉了 1.10 的余量，"
            "判据却没有拒绝——A256-3 在这里是恒真的")
        saved = B._DEDUP_MARGIN
        try:
            B._DEDUP_MARGIN = 1.0
            moved = B._pick_move(color, **kwargs)
        finally:
            B._DEDUP_MARGIN = saved
        self.assertIsNotNone(
            moved, "余量降到 1.00 后同一个候选仍被拒绝：说明拦住它的不是余量"
                   "判据，这条用例证明不了 A256-3 在管这件事")
        self.assertGreaterEqual(U.contrast(moved, bg), floor - 1e-9)
        self.assertLess(
            U.contrast(moved, bg), floor * B._DEDUP_MARGIN,
            "被接受的颜色 %s 对比度 %.2f 不在「高于地板、低于地板×1.10」"
            "这一带，用例没有测到判据" % (moved, U.contrast(moved, bg)))

    def test_dedup_is_what_holds_the_count(self):
        """反向：压掉等比缩放那一半候选，light 必须掉到 27 以下。"""
        saved = B._DEDUP_MAXDEV
        try:
            B._DEDUP_MAXDEV = 0.0
            got = len(self._slots(self._table("light")))
        finally:
            B._DEDUP_MAXDEV = saved
            B._FG_CACHE.clear()
            B._SENTINEL.clear()
        self.assertLess(
            got, self.LIGHT_FLOOR,
            "关掉等比缩放后 light 仍是 %d 个唯一槽：说明 29 不是去重挣来的，"
            "本条判据对 _dedupe_slots 没有约束力" % got)


class HcBaseTableTest(ColorOnBase):
    """§29 的 HC 基表：8 条字面值的形状、位置、端到端效果，四个判据。

    为什么专门给这张表建类：``_HC_BASE_FIX`` 是**纯数据**，没有任何代码路径
    会因为某个键写错而报错——键拼错时它静默不生效，右值写回过暗的色时
    焦点/拖选底上又读不出来。两组错都不会让「绑定成功」变红，只会在用户
    屏幕上表现为「高对比不对比」。

    1. ``test_keys_are_real_base_colors``：每个键都能在 ``U.ROLES`` 里找到
       至少一个角色（拼错的键 = 死键），且没有绑到 ``sel.solid.*`` 这类
       不该按四底规则调的角色（胶囊有自己的实底，不参与通用底）；
    2. ``test_lifted_values_clear_their_grounds``：每个右值在**四底**上都要
       达到所属角色的地板（正文 4.5 / 装饰 3.0）——阈值由底本身的相对亮度
       反解（``target*(Y_bg+0.05)-0.05``），不是抄一个 0.34 的魔数。这条同时
       钉住两个前提：把焦点目标改回 3.0，正文组会在 77 灰上掉到 3.1–3.6；
       把右值改回左值，会在 42 灰与拖选底上掉到 3.6 / 3.1；
    3. ``test_bound_table_is_still_injective``：覆盖后仍是 65 角色 / 58
       唯一色，8 个右值互不相同、也不与未覆盖的基色碰撞——否则两个角色
       会并成同色，基表把「同值组」拆坏；
    4. ``test_end_to_end_grounds_are_clean``：HC 绑定后四底（canvas /
       surface / sel / 逐角色 focus）按角色自己的地板零违例，且三档都过
       （truecolor 58、256 45、16 档正文为空）。这条**自己量**，不读
       ``contrast_matrix`` 的 fixture——两处各自取证，基表回退时两边各自红。

    反向（``test_reverting_one_key_is_detected``）：把某个右值改回左值，
    判据 2 与端到端必须同时拒绝。它是「这些断言不是恒真」的证明，做法与
    A256-3 的 ``test_margin_rejects_candidate_that_eats_the_floor`` 同源。
    """

    #: 不该按四底规则调的角色：胶囊（实底单独定色）。
    EXCLUDED = frozenset(("sel.solid", "sel.solid.text"))

    #: 纯装饰（矩阵口径 ``decor``）：没有地板，只登记实测值，不参与「零违例」。
    NO_FLOOR = frozenset(("table.border", "hud.line"))

    #: 16 档 canvas 上的**已知**正文违例（2026-11-10 本笔实测，集合写死）。
    #: ``mode.build`` 基色 (63,203,122) 在 16 档量化到 ANSI 36 青 (0,128,128)，
    #: 压 40 黑只有 4.40；**dark 同一角色也是 4.40**——同一组基色、同一档量化，
    #: 不是本笔引入。16 档只有 8 个前景基色，「≥4.5」与「不撞色号」不可兼得。
    KNOWN_16_CANVAS = (("mode.build", 4.4),)

    #: 16 档**聚焦底**上的已知违例。四条都是「真彩下达标、16 档撞同色号」：
    #: 改前 7 条 → 改后 4 条（``block.meta`` / ``hud.key`` / ``mode.chat``
    #: 因基表提亮离场，接着在 16 档也过线）。剩余四条的真彩读数分别是
    #: 5.09 / 5.47 / 4.81 / 6.86，16 档里前三条量化成 100 灰、第四条成 36 青，
    #: 底统一落 44 深蓝——**这是 16 色档的上限，不是基表的账**。
    KNOWN_16_FOCUS = (("block.assistant", 4.05), ("code.python", 4.05),
                      ("code.shell", 4.05), ("mode.build", 3.35))

    def _roles(self):
        return [r for r in U.ROLES
                if r not in U.BG_ROLES and r not in self.EXCLUDED
                and r not in self.NO_FLOOR]

    def _table(self):
        B._FG_CACHE.clear()
        B._SENTINEL.clear()
        B.bind_theme("high-contrast")
        return {r: tuple(U.role_spec(r)[0]) for r in U.ROLES}

    def _grounds(self):
        """HC 的四底：canvas / surface / sel 共用，focus 逐角色现取。"""
        canvas = U.role_spec("canvas", bg=True)[0]
        surface = U.role_spec("surface", bg=True)[0]
        fgs = {U.role_spec(r)[0] for r in U.ROLES}
        sgr, _score, _degraded = F._pick_sel_bg(fgs, set(), "truecolor")
        return canvas, surface, F._code_rgb(sgr[2:-1])

    def _focus_of(self, role):
        return F._code_rgb(
            ";".join(U.focus_bg_params([U.role_spec(role)], "truecolor")))

    def _focus_of_rgb(self, rgb):
        """按裸 RGB 取焦点底（``_HC_BASE_FIX`` 的右值还没有对应角色）。"""
        return F._code_rgb(
            ";".join(U.focus_bg_params([(tuple(rgb), "")], "truecolor")))

    def test_keys_are_real_base_colors(self):
        base = {tuple(s["rgb"]) for s in U.ROLES.values()}
        shell = {tuple(U.ROLES[r]["rgb"])
                 for r in self.EXCLUDED if r in U.ROLES}
        for key in B._HC_BASE_FIX:
            self.assertIn(key, base,
                          "%r 不是任何角色的基色：这个键在 _fg_table 里是死键" % (key,))
            self.assertNotIn(key, shell,
                             "%r 是胶囊色：胶囊的底是实底、不参与四底规则" % (key,))
        for left, right in B._HC_BASE_FIX.items():
            self.assertNotEqual(left, right, "%r 的右值等于左值：空变换" % (left,))

    def test_lifted_values_clear_their_grounds(self):
        """每个右值在**四个底**上都要达到它所属角色的地板。

        阈值由底本身反解（``target*(Y_bg+0.05)-0.05``），不抄魔数；focus 底
        用 ``focus_bg_params`` 现取——这一条同时钉住「焦点底目标 4.5」与
        「基色补到位」两个前提：把目标改回 3.0，正文组会在 77 灰上掉到
        3.1–3.6；把右值改回左值，会在 42 灰上掉到 3.6。
        """
        self._table()                     # 先绑定：focus 目标是按主题算的
        canvas, surface, sel = self._grounds()
        for left, right in B._HC_BASE_FIX.items():
            roles = [r for r, s in U.ROLES.items() if tuple(s["rgb"]) == left]
            floor = max(B._floor_of(r) for r in roles)
            focus = self._focus_of_rgb(right)
            for label, bg in (("canvas", canvas), ("surface", surface),
                              ("sel", sel), ("focus", focus)):
                got = U.contrast(right, bg)
                self.assertGreaterEqual(
                    got + 1e-9, floor,
                    "%r -> %r（%s）在 %s 上只有 %.2f < %.1f（bg=%r，Y=%.3f）"
                    % (left, right, ",".join(roles), label, got, floor,
                       bg, U.rel_lum(right)))

    def test_bound_table_is_still_injective(self):
        table = self._table()
        self.assertEqual(len(table), 65)
        self.assertEqual(len(set(table.values())), 58,
                         "HC 唯一色数变了（65 角色 / 7 组同值）")
        rights = {B._HC_BASE_FIX[k] for k in B._HC_BASE_FIX}
        self.assertEqual(len(rights), len(B._HC_BASE_FIX),
                         "两个键映射到同一个右值：基表把不同基色并成了同色")
        untouched = {v for k, v in
                     ((n, tuple(s["rgb"])) for n, s in U.ROLES.items())
                     if k not in B._HC_BASE_FIX}
        self.assertFalse(rights & untouched,
                         "右值与未覆盖的基色撞色：%r" % (rights & untouched))

    def test_end_to_end_grounds_are_clean(self):
        table = self._table()
        canvas, surface, sel = self._grounds()
        for role in self._roles():
            floor = B._floor_of(role)
            for label, bg in (("canvas", canvas), ("surface", surface),
                              ("sel", sel), ("focus", self._focus_of(role))):
                got = U.contrast(table[role], bg)
                self.assertGreaterEqual(
                    got + 1e-9, floor,
                    "HC/%s：%s 只有 %.2f < %.1f（fg=%r bg=%r）"
                    % (label, role, got, floor, table[role], bg))
        self.assertEqual(len({P.rgb_at_level(v, "256") for v in table.values()}),
                         45, "256 档唯一槽不是 45（基表把去重打穿了）")
        # 16 档必须量**全部 65 角色里的正文组**，不能走 ``contrast_rows``：
        # 它只迭代 ``tui_palette.ROLES``（15 个语义角色），而 16 档的违例全
        # 落在 ui_spec 的细分角色上——用那 15 个去过滤，断言恒为空，等于没测
        # （2026-11-10 本笔发现：``mode.build`` 在 16 档只有 4.40，旧写法漏了）。
        body = sorted(r for r in self._roles() if B._floor_of(r) >= 4.5)
        canvas16 = P.rgb_at_level(canvas, "16")
        bad_canvas16 = sorted(
            (r, round(P.contrast(P.rgb_at_level(table[r], "16"), canvas16), 2))
            for r in body
            if P.contrast(P.rgb_at_level(table[r], "16"), canvas16) + 1e-9 < 4.5)
        self.assertEqual(
            bad_canvas16, sorted(self.KNOWN_16_CANVAS),
            "16 档 canvas 上的正文违例集合变了：%r（已知 %r）。集合**缩小**就把"
            "已知项删掉并记账，不许留着当「通过」；扩大说明某个基色被抬回了"
            "16 色档的粗格" % (bad_canvas16, sorted(self.KNOWN_16_CANVAS)))
        bad_focus16 = []
        for role in body:
            sgr = U.focus_bg_params([U.role_spec(role)], "16")
            code = sgr[0] if sgr else "40"
            got = P.contrast(P.rgb_at_level(table[role], "16"),
                             U._ANSI16_BG_RGB.get(code, (0, 0, 0)))
            if got + 1e-9 < 4.5:
                bad_focus16.append((role, round(got, 2)))
        self.assertEqual(
            sorted(bad_focus16), sorted(self.KNOWN_16_FOCUS),
            "16 档聚焦底上的正文违例集合变了：%r（已知 %r）"
            % (sorted(bad_focus16), sorted(self.KNOWN_16_FOCUS)))

    def test_reverting_one_key_is_detected(self):
        """反向：把 block.meta 的右值改回左值，判据必须拒绝（不是恒真）。"""
        key = (0x6F, 0x81, 0x99)          # block.meta，Y .214 -> .341
        saved = B._HC_BASE_FIX[key]
        _canvas, _surface, sel = self._grounds()
        try:
            B._HC_BASE_FIX[key] = key
            B._FG_CACHE.clear()
            B._SENTINEL.clear()
            B.bind_theme("high-contrast")
            got = U.contrast(U.role_spec("block.meta")[0], sel)
        finally:
            B._HC_BASE_FIX[key] = saved
            B._FG_CACHE.clear()
            B._SENTINEL.clear()
            B.bind_theme("high-contrast")
        self.assertLess(
            got, 4.5,
            "把右值改回 Y=.214 的基色后 block.meta 在拖选底仍有 %.2f："
            "说明 test_lifted_values_clear_their_grounds 的阈值判据没有约束力"
            % got)


class AskCardTest(BindBase):
    def _card(self, **kw):
        return B.ask_card(kw.get("q", "允许执行写入吗？"),
                          kw.get("labels", ["允许", "拒绝"]),
                          kw.get("sel", 0), kw.get("width", 40),
                          error=kw.get("error"))

    def test_rows_width_and_button_index(self):
        rows, spans, btn_idx = self._card()
        for line in rows:
            self.assertEqual(W.dw(line), 40)
        self.assertEqual(len(spans), 2)
        self.assertEqual(btn_idx, len(rows) - 2)

    def test_spans_first_item_is_answer_text(self):
        """spans[0] 是按钮**文案**，tui_hit.ask_value 按它取答案。"""
        rows, spans, _ = self._card()
        self.assertEqual([s[0] for s in spans], ["允许", "拒绝"])
        self.assertEqual([s[1] for s in spans], [0, 1])

    def test_span_columns_hit_button_glyphs(self):
        """span 的列区间必须落在 ``[ label ]`` 可见字形上（看得见 = 点得中）。"""
        rows, spans, btn_idx = self._card()
        plain = W.plain(rows[btn_idx])
        for label, _idx, x0, x1 in spans:
            got, col = [], 0
            for ch in plain:
                cw = W.cw(ch)
                if col >= x0 and col + cw - 1 <= x1:
                    got.append(ch)
                col += cw
            self.assertEqual("".join(got).strip(), "[ %s ]" % label)

    def test_disabled_falls_back_to_legacy_path(self):
        """两个半开关都关闭：取色回旧表、面板回旧实现（字节可复现）。"""
        os.environ[B.COLOR_ENV] = "0"
        os.environ[B.GEOM_ENV] = "0"
        try:
            B.bind_theme("dark")
            self.assertEqual(U.theme_name(), "dark")
            self.assertEqual(U.role_spec("ok")[0], LEGACY_DARK_OK)
            rows, spans, btn_idx = self._card()
        finally:
            os.environ.pop(B.COLOR_ENV, None)
            os.environ.pop(B.GEOM_ENV, None)
        self.assertTrue(W.plain(rows[0]).startswith("? "))
        self.assertNotIn("╭", W.plain("".join(rows)))
        self.assertEqual(spans[0][0], "允许")
        self.assertEqual(btn_idx, len(rows) - 1)

    def test_error_row_is_rendered(self):
        rows, _spans, _idx = self._card(error="写入被拒绝")
        self.assertIn("写入被拒绝", W.plain("".join(rows)))

    # ── [2026-11-11 修·提问卡片空按钮 / 尾部选项消失] ────────────────
    NINE_LABELS = ["选项%s" % c for c in "一二三四五六七八九"]
    SIX_LABELS = ["允许", "拒绝", "总是允许", "总是拒绝", "本次会话", "取消"]
    PERM_LABELS = ["批准一次", "拒绝并暂停", "总是允许该工具",
                   "总是拒绝该工具", "跳过此问"]

    @staticmethod
    def _span_text(plain, x0, x1):
        """按显示列从无颜色行里切出 ``[x0, x1]`` 区间的可见字符。"""
        got, col = [], 0
        for ch in plain:
            cw = W.cw(ch)
            if col >= x0 and col + cw - 1 <= x1:
                got.append(ch)
            col += cw
        return "".join(got)

    def test_nine_options_all_painted_but_truncated_inert(self):
        """9 个选项（ask_user 上限）在 width=80 必须全部画出（旧版面只画前 7 枚）。

        [2026-11-12 修·截断不可点] 紧凑档仍放不下时九枚都会被压成前缀
        （``[选项…]``）。它们是「明确省略」，照画但不进 spans——鼠标点它等于
        盲选一个看不全的选项；键盘 ←→ 仍可选中并高亮，提交路径不受影响。"""
        rows, spans, btn_idx = B.ask_card("选一个", self.NINE_LABELS, 8, 80)
        for line in rows:
            self.assertEqual(W.dw(line), 80)
        plain = W.plain(rows[btn_idx])
        self.assertEqual(plain.count("["), 9)      # 九枚全部可见
        self.assertNotIn("[  ]", plain)
        self.assertEqual(spans, [])

    def test_medium_labels_never_degrade_to_empty_button(self):
        """6 个中长标签在 65/66 列下旧逻辑会画出 ``[  ]``：看不出点的是什么，
        键盘却仍能选中并提交整条标签（用户可见的「空按钮」缺陷）。"""
        for width in (65, 66):
            rows, spans, btn_idx = B.ask_card("要不要", self.SIX_LABELS, 0, width)
            for line in rows:
                self.assertEqual(W.dw(line), width)
            self.assertEqual(len(spans), 6)
            self.assertNotIn("[  ]", W.plain(rows[btn_idx]))

    def test_compact_buttons_keep_width_under_mono_focus(self):
        """无色档聚焦标记是「替换段首空格」，宽度不变；压缩按钮段必须保留
        段首空格，否则标记变前置、整行宽度与 span 命中区一起错位。"""
        old = os.environ.get("XLLY_CLI_COLOR")
        os.environ["XLLY_CLI_COLOR"] = "none"
        try:
            rows, spans, btn_idx = B.ask_card("选一个", self.NINE_LABELS, 4, 80)
        finally:
            if old is None:
                os.environ.pop("XLLY_CLI_COLOR", None)
            else:
                os.environ["XLLY_CLI_COLOR"] = old
        for line in rows:
            self.assertEqual(W.dw(line), 80)
        # 80 列下九枚都被压成前缀 → 按契约不进 spans（截断不可点）。
        self.assertEqual(spans, [])
        self.assertIn("[", W.plain(rows[btn_idx]))

    # ── [2026-11-12 修·同名前缀无法区分] 截断态补序号 ──────────────
    LONG_NINE = ["允许本次执行", "允许并记住选择", "总是允许该工具",
                 "拒绝本次执行", "拒绝并暂停会话", "跳过此问题继续",
                 "查看完整命令", "查看风险说明", "取消本次操作"]

    @staticmethod
    def _cells(labels, width, sel):
        """按 ``ask_card`` 的同一组参数建 Dialog，取按钮单元格。"""
        dlg = B.W.Dialog("", "", buttons=[(str(i), lab)
                                          for i, lab in enumerate(labels)],
                         focused_button=sel, fit_buttons=True, width=width)
        return dlg._button_cells(width - 4)

    def test_nine_long_labels_stay_pairwise_distinct_at_80(self):
        """80 列 + 9 枚长选项：旧实现有两枚都是 ``[查…]``（逐字节相同）。

        §30.7 曾把这条登记为「已知限制」；补序号后九枚两两不同，断言回收。"""
        rows, _spans, btn_idx = B.ask_card("选一个", self.LONG_NINE, 0, 80)
        for line in rows:
            self.assertEqual(W.dw(line), 80)
        labels = re.findall(r"\[([^\[\]]+)\]", W.plain(rows[btn_idx]))
        self.assertEqual(len(labels), 9, labels)
        self.assertEqual(len(set(labels)), 9, labels)

    def test_ordinal_prefix_follows_keyboard_order(self):
        """第 i 枚的序号 == i+1，且 ←→ 选中第 i 枚时高亮的就是带 i+1 的那枚。

        序号与键盘同源不能只写在注释里：这里按 ``focused_button`` 逐值扫一遍，
        高亮位置与序号前缀必须逐枚对齐。"""
        for i, cell in enumerate(self._cells(self.LONG_NINE, 80, 0)):
            visible = W.plain(cell["seg"])
            self.assertTrue(visible.startswith(" [%d" % (i + 1)),
                            "第 %d 枚序号错：%r" % (i, visible))
        for sel in range(9):
            cells = self._cells(self.LONG_NINE, 80, sel)
            self.assertEqual(cells[sel]["id"], str(sel))
            self.assertTrue(
                W.plain(cells[sel]["seg"]).startswith(" [%d" % (sel + 1)),
                "选中第 %d 枚，高亮的不是带 %d 的那枚" % (sel, sel + 1))

    def test_legacy_button_row_respects_width(self):
        """GEOM 关闭时旧实现按 ``"[ 标签 ]"`` 原样拼接、不看 width：实测
        width=40 时按钮行 68 列（溢出 +28），width=80 时 82 列（+2）。"""
        os.environ[B.GEOM_ENV] = "0"
        try:
            # width=40 时五个标签全被压成``[批…]``→ 截断即不可点，spans 为空；
            # width=80 时紧凑档放得下完整文案 → 五枚全部可点。
            for width, want_spans in ((40, 0), (80, 5)):
                rows, spans, btn_idx = B.ask_card(
                    "确认执行？", self.PERM_LABELS, 0, width)
                for line in rows:
                    self.assertLessEqual(W.dw(line), width)
                self.assertEqual(btn_idx, len(rows) - 1)
                self.assertEqual(len(spans), want_spans, "width=%d" % width)
                self.assertNotIn("[  ]", W.plain("".join(rows)))
        finally:
            os.environ.pop(B.GEOM_ENV, None)


_SGR_LINE = re.compile(r"\x1b\[([0-9;]*)m")
_ATTR_ON = {"1": "bold", "2": "dim", "3": "italic", "4": "underline",
            "7": "reverse", "9": "strike"}
_ATTR_OFF = {"22": ("bold", "dim"), "23": ("italic",), "24": ("underline",),
             "27": ("reverse",), "29": ("strike",)}


def _styled_cells(line):
    """把一行拆成逐显示列的 ``(字符, 前景, 背景, 属性)``。

    接受本构件会产生的 SGR：``0`` 重置、粗体/暗色等属性开关、``38/48;5;n``
    （256 色）与 ``38/48;2;r;g;b``（真彩），以及 16 色的 ``30-37/90-97``
    （前景）与 ``40-47/100-107``（背景）。出现未登记参数直接判失败——静默
    忽略等于给以后「顺手加个下划线/反显」开后门，测试会假绿。
    """
    fg = bg = None
    attrs = frozenset()
    cells = []

    def emit(text):
        for ch in text:
            cell = (ch, fg, bg, attrs)
            for _ in range(W.cw(ch)):      # 中文占两列：每列都带同一份样式
                cells.append(cell)

    def rgb(parts, i):
        if parts[i:i + 1] == ["2"]:
            vals = tuple(int(x) for x in parts[i + 1:i + 4])
            if len(vals) != 3:
                raise AssertionError("SGR RGB 不完整：%r" % (parts,))
            return ("rgb",) + vals, i + 4
        if parts[i:i + 1] == ["5"]:
            return ("256", int(parts[i + 1])), i + 2
        raise AssertionError("未登记的扩展色格式：%r" % (parts,))

    pos = 0
    for m in _SGR_LINE.finditer(line):
        emit(line[pos:m.start()])
        pos = m.end()
        parts = [p for p in m.group(1).split(";") if p != ""] or ["0"]
        i = 0
        while i < len(parts):
            p = parts[i]
            n = int(p)
            if p == "0":
                fg = bg = None
                attrs = frozenset()
                i += 1
            elif p in _ATTR_ON:
                attrs = attrs | {_ATTR_ON[p]}
                i += 1
            elif p in _ATTR_OFF:
                attrs = attrs - set(_ATTR_OFF[p])
                i += 1
            elif p in ("38", "48"):
                val, i = rgb(parts, i + 1)
                if p == "38":
                    fg = val
                else:
                    bg = val
            elif p == "39":
                fg = None
                i += 1
            elif p == "49":
                bg = None
                i += 1
            elif 30 <= n <= 37 or 90 <= n <= 97:
                fg = ("ansi", n)
                i += 1
            elif 40 <= n <= 47 or 100 <= n <= 107:
                bg = ("ansi", n)
                i += 1
            else:
                raise AssertionError("按钮行出现未登记 SGR 参数：%r" % m.group(1))
    emit(line[pos:])
    return cells


class AskCardSelectionStyleTest(BindBase):
    """D-01：选中态只允许改按钮自己那几列背景（文件头第 12 条）。

    回归现场：``Dialog._button_cells`` 把**已上色文本**交给 ``focus()``，
    ``focus()`` 在每个 ``\\x1b[0m`` 后补回背景序列，尾部补回越过 ``]``，
    把分隔空格和下一个按钮一起刷成选中底色——屏幕上看就是 ``[ 批准 ]``
    外面套了个框、里面还有按钮，读成两个按钮。
    """

    LABELS = ["批准", "拒绝", "跳过此问"]

    def _button_line(self, sel):
        rows, spans, idx = B.ask_card("允许执行写入吗？", self.LABELS, sel, 60)
        return rows[idx], spans

    def test_selected_only_changes_own_background(self):
        for lv in ("truecolor", "16"):
            os.environ["XLLY_CLI_COLOR"] = lv
            try:
                self._check_level(lv)
            finally:
                os.environ["XLLY_CLI_COLOR"] = "truecolor"

    def _check_level(self, lv):
        for geom in ("1", "0"):
            os.environ[B.GEOM_ENV] = geom
            try:
                states = {sel: self._button_line(sel)
                          for sel in range(len(self.LABELS))}
            finally:
                os.environ.pop(B.GEOM_ENV, None)

            parsed = {}
            for sel, (line, spans) in states.items():
                cells = _styled_cells(line)
                self.assertEqual(len(cells), W.dw(line),
                                 "%s GEOM=%s sel=%d 逐列解析长度 != dw" % (lv, geom, sel))
                # ① 底色必须恰好落在选中按钮自己的可见列区间，不多一列
                label, _idx, x0, x1 = spans[sel]
                bg_cols = {col for col, cell in enumerate(cells) if cell[2] is not None}
                self.assertEqual(bg_cols, set(range(x0, x1 + 1)),
                                 "%s GEOM=%s sel=%d 底色越界：%r"
                                 % (lv, geom, sel, sorted(bg_cols)))
                # ② 被底色覆盖的字形必须正好是 ``[ label ]``，不能带尾随空格
                got, col = [], 0
                for ch in W.plain(line):
                    cw = W.cw(ch)
                    if col >= x0 and col + cw - 1 <= x1:
                        got.append(ch)
                    col += cw
                self.assertEqual("".join(got), "[ %s ]" % label,
                                 "%s GEOM=%s sel=%d 底色覆盖的文案不是按钮本身" % (lv, geom, sel))
                parsed[sel] = cells

            # ③ 两态对比：文字内容、可见宽度、前景色、属性逐列一致，只有背景可不同
            for a in range(len(self.LABELS)):
                for b in range(a + 1, len(self.LABELS)):
                    line_a = states[a][0]
                    line_b = states[b][0]
                    self.assertEqual(W.plain(line_a), W.plain(line_b),
                                     "%s GEOM=%s sel=%d/%d 文字内容不同" % (lv, geom, a, b))
                    self.assertEqual(W.dw(line_a), W.dw(line_b),
                                     "%s GEOM=%s sel=%d/%d 可见宽度不同" % (lv, geom, a, b))
                    span_a = set(range(states[a][1][a][2], states[a][1][a][3] + 1))
                    span_b = set(range(states[b][1][b][2], states[b][1][b][3] + 1))
                    for col, (ca, cb) in enumerate(zip(parsed[a], parsed[b])):
                        tag = "%s GEOM=%s sel=%d/%d 第 %d 列" % (lv, geom, a, b, col)
                        self.assertEqual(ca[0], cb[0], tag + " 字形被改")
                        self.assertEqual(ca[1], cb[1], tag + " 文字颜色被改")
                        self.assertEqual(ca[3], cb[3], tag + " 文字属性被改")
                        if col not in span_a and col not in span_b:
                            self.assertEqual(ca[2], cb[2], tag + " 非选中列背景被改")


class FrameEntryTest(ColorOnBase):
    def test_render_frame_binds_theme(self):
        """主渲染入口自身完成绑定：调完 render_frame 后取色表就是新令牌。"""
        from xlly_harness.cli.tui_frame import render_frame
        from xlly_harness.cli.tui_mock import build_mock
        st = build_mock("chat")
        st.theme = "light"
        U.set_theme("dark")
        render_frame(st, 80, 24)
        self.assertEqual(U.theme_name(), "light")
        # 换表后 light 不再等于调色板投影：应是基表 ``text`` 经明度镜像的结果。
        self.assertEqual(U.role_spec("text")[0], B._fg_table("light")["text"]["rgb"])
        self.assertNotEqual(U.role_spec("text")[0],
                            tuple(U.ROLES["text"]["rgb"]))

    def test_set_theme_rejects_unregistered_theme(self):
        """高对比度没有 ui_spec 色表：必须显式失败，不许静默回退 dark。"""
        from xlly_harness.cli import tui_frame as F
        with self.assertRaises(ValueError):
            U.set_theme("high-contrast")
        U.set_theme("dark")
        cands = F._sel_candidates("truecolor")
        self.assertTrue(cands)


#: C6 上界的签字带（§28.1.4 / §28.1.5）：下限 1.05，纯极值上界 1.09–1.20。
C6_FLOOR = 1.05
C6_UPPER_MAX = 1.20
#: 「朝 canvas 收」的纯色极值对 canvas 的实测可见度（dark 取 #000000、light 取 #FFFFFF）。
C6_RAW_UPPER = {"dark": 1.09, "light": 1.20}


class C6UpperBoundTest(unittest.TestCase):
    """「对比度不是单调指标，上下都要有界」——上界必须是可断言的数，不是态度。

    构造法：canvas 给定后，底色的**纯色极值只有两个**（``#000000`` /
    ``#FFFFFF``）。只有「朝 canvas 收」的那一侧可实现——另一侧对比度更高，
    但 64 个前景会从该底上全部失读（C3/C4），属于不可行解，不是「更清楚」。
    """

    BLACK = (0, 0, 0)
    WHITE = (255, 255, 255)

    @classmethod
    def _raw_upper(cls, theme):
        canvas = P.role_rgb(theme, "dbg")
        return min(P.contrast(cls.BLACK, canvas),
                   P.contrast(cls.WHITE, canvas))

    def test_dark_light_raw_upper_bound_stays_in_band(self):
        for theme in ("dark", "light"):
            upper = self._raw_upper(theme)
            with self.subTest(theme=theme):
                self.assertGreaterEqual(
                    upper, C6_FLOOR,
                    "%s 的 c6 纯极值上界 %.4f:1 低于下限 %.2f:1：底与 canvas "
                    "分不开，面板边界会消失" % (theme, upper, C6_FLOOR))
                self.assertLessEqual(
                    upper, C6_UPPER_MAX,
                    "%s 的 c6 纯极值上界 %.4f:1 超过上限 %.2f:1：这不是「更清楚」，"
                    "而是把面板刷成一块（light 的 #000000 对 canvas 是 17.53:1，"
                    "正是这个形态）" % (theme, upper, C6_UPPER_MAX))
                self.assertAlmostEqual(upper, C6_RAW_UPPER[theme], places=2)

    def test_hc_canvas_is_itself_the_extreme(self):
        """HC 的 canvas 就是 ``#000000``：纯极值口径对它退化，必须单列。

        §28.1.5 表里 HC 的两个数是 1.00（不豁免）/ 1.14（分隔线豁免），
        后者来自「前景全达标」的**约束解**，不是纯色极值。本条把退化本身
        钉死：canvas 一变，1.00 / 1.14 就必须重算，不许沿用。
        """
        canvas = P.role_rgb("high-contrast", "dbg")
        self.assertEqual(
            canvas, self.BLACK,
            "HC canvas 不再是纯黑：§28.1.5 的 1.00 / 1.14 两个数必须重算")
        # 不跳过、不降成 almostEqual：把 1.00 精确钉住。跳过等于这个主题
        # 以后怎么漂都没人知道；HC canvas 就是纯色极值本身，上界只能是 1.00。
        upper = self._raw_upper("high-contrast")
        self.assertEqual(
            upper, 1.0,
            "HC canvas 即极值（#000000），本主题不适用纯极值带判据；"
            "1.14 来自约束解而非纯色极值")
        # 白色一侧是 21:1——不是「更好」，是白块；上界只认朝 canvas 收的一侧，
        # 这条断言防止有人把「对比度越大越好」重新引进来。
        self.assertGreater(
            P.contrast(self.WHITE, canvas), C6_UPPER_MAX,
            "白色方向若也落进带内，说明 HC canvas 已不是纯黑，1.00/1.14 需重算")


#: §28.1.6 选定的 focus 标记字形（U+007C，EAW=Na）。接入渲染时从这里迁进
#: ``tui_roles``；在此之前它只是「选定」的决定守卫，不改任何渲染行为。
FOCUS_MARKER = "|"


class FocusMarkerGlyphTest(unittest.TestCase):
    """C6-2 非颜色提示的字形前提：``dw()`` 与终端列数必须一致。

    ``▌``（U+258C）EAW=Ambiguous：CJK 宽度终端画 2 列，而 ``widths.dw()``
    按 1 列算——「替换 1 个空格、总宽不变」在这类终端上不成立，右边界会被
    推出屏幕。故选定 Narrow 字形。**只断言 ``U.plain()`` 宽度相等不算过**：
    它剥的是转义序列，抓不到字形占几列。
    """

    def test_marker_is_narrow(self):
        eaw = unicodedata.east_asian_width(FOCUS_MARKER)
        self.assertNotIn(
            eaw, ("A", "W", "F"),
            "marker %r 的 EAW=%s：CJK 宽度终端与 dw() 会不一致" % (FOCUS_MARKER, eaw))
        self.assertTrue(FOCUS_MARKER.strip(), "marker 不能是空白字符")

    def test_marker_is_one_column_by_dw(self):
        self.assertEqual(W.dw(FOCUS_MARKER), 1)

    def test_replacement_preserves_width_measured_by_dw(self):
        line = " 预算摘要 · 12 项待办"
        replaced = FOCUS_MARKER + line[1:]
        self.assertEqual(
            W.dw(replaced), W.dw(line),
            "替换后 dw() 宽度变了：%r -> %r" % (line, replaced))

    def test_ambiguous_glyph_is_rejected_with_reason(self):
        # 反证钉在这里：U+258C 在 dw() 里是 1 列，但 EAW 是 A（CJK 终端 2 列）。
        # 若哪天有人把它换回来，这条会连同上面的断言一起失败。
        self.assertEqual(unicodedata.east_asian_width("\u258c"), "A")
        self.assertEqual(W.dw("\u258c"), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
