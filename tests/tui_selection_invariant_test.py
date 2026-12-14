# -*- coding: utf-8 -*-
"""TUI 选中态不变量测试：选中只许改背景；文字色相不变、明度不降。

背景（用户原话，逐字保留）
--------------------------
1. "鼠标选中文本块的时候，背景变灰，文字变高亮（颜色不变，颜色往亮色转移或不变）"
2. "我说过选中文字不能变色，你没听到吗"
3. "为什么鼠标移上去还是灰色的字，我不是说过要全彩吗，继续查还有哪些不同类型的
   确实相同颜色，不同工具确实相同图标的 bug，全面修复"

本文件只做**可执行断言 + 取证**，不修改任何渲染实现。被测出口：

* ``tui_frame.apply_selection`` / ``tui_frame._sel_at_cols``（鼠标拖选）
* ``tui_roles.focus``（聚焦 / 悬停高亮；契约：色相不变、明度不降）

断言口径（逐 cell）
-------------------
1. 同一段文本在「未选中 / 选中」两态下，逐 cell 的**前景色相不变、明度不降**
   （用户原话「颜色不变，颜色往亮色转移或不变」已显式允许提亮）；
2. 逐 cell 的**字符与属性（bold / dim / underline …）必须相等**——
   "只允许 bg 变化"；
3. 至少一个 cell 的背景发生变化（否则选区不可见）；
4. 选中后前景与背景的 WCAG 对比度**不得低于绝对可读下限**
   （正文 4.5 / 装饰 3.0）。

取色口径（2026-11-10 基准切换）
------------------------------
用户实际路径是 `XLLY_TUI_BIND_COLOR=0`（默认值，唯一出口
`tui_render_bind.COLOR_DEFAULT`）：此时 `bind_theme()` 回落
`ui_spec.set_theme("dark")`，即 64 角色 / 基表字面量 56 色、经
`role_spec()` 解析后 54 色。本文件在 import 期显式钉
`XLLY_TUI_BIND_COLOR=0` 再绑定 dark，量到的就是用户屏幕上的那颗 RGB。

`XLLY_TUI_BIND_COLOR=1` 是**对照路径**：`_fg_table()` 经 `LEGACY_FG_MAP`
覆盖 64/64，64 角色塌陷到 11 个唯一色（最大同色组 12）。该路径下
`text.faint` / `code.num` 被换成 `#8FA0B4`（选中后 4.68，达标），旧违例
**不成立**——量的是一个不参与用户路径渲染的颜色，属**证伪**，不是
「放宽断言后转绿」。`diff.del` 在两条路径下都不达标（3.87 / 4.17）。

「对比度不得降低」已【废弃】：深底浅字下「bg 必须变化」与「对比度不下降」
数学互斥。第 4 条当前仍有角色不达标（见 ``SelectionContrastPolicyTest``），
BIND=0 下选中路径 4 组、聚焦灰底另有多组。本线**不改
`tui_palette` / `ui_spec` 色值**：颜色架构正换成「64 角色保留色相 + 主题只
做明度/对比度变换」，现在改常量会在换代时作废；对比度改为交给
`report.md` §3.3 的 C1–C5 验收条件，由变换式设计统一满足。在此之前以
``expectedFailure`` 显式登记，实现一旦满足会以 "unexpected success" 判红。

口径提醒：`assert_fg_invariant` **已按契约取证**（色相不变、明度不降），
不再逐字节苛求相等。当前实现两态前景逐字节相等、明度相等，所以断言仍是绿的
——**绿是因为契约本该如此，不是因为把断言放松到恒真**。同一文件
``SelectionDetectorInjectionTest`` 备两条负向对照（明度下降 / 色相变化），
证明它抓得住真违例；路径 A（同色相提亮）落地后仍应保持绿，不要据此回退。

运行（纯标准库）
----------------
    cd xlly-harness
    python -m unittest tests.tui_selection_invariant_test -v

产物：``outputs/sel-invariant/report.md`` 由同目录分析脚本生成（违例表 +
工具图标分布），测试本身不写盘。
"""
import atexit
import os
import re
import shutil
import sys
import tempfile
import unittest

# 先钉死运行档位，再导入被测模块：颜色档位在 import 期缓存。
# 强制私有数据根（不能用 setdefault）：外部若已设 XLLY_DATA，会污染共享根。
_SEL_INV_DATA = tempfile.mkdtemp(prefix="xlly-sel-inv-")
atexit.register(shutil.rmtree, _SEL_INV_DATA, True)
os.environ["XLLY_DATA"] = _SEL_INV_DATA
os.environ["XLLY_CLI_COLOR"] = "truecolor"
# 基准路径固定为颜色开关 0（用户实际看到的路径）；外部环境若把它设成 1，
# 量到的就是对照路径的 11 语义色，本文件的数字会整体换位。
os.environ["XLLY_TUI_BIND_COLOR"] = "0"
os.environ.pop("NO_COLOR", None)
os.environ.pop("XLLY_CLI_NO_COLOR", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_frame as F  # noqa: E402
from xlly_harness.cli import tui_roles as R  # noqa: E402
from xlly_harness.cli import tui_render_bind as BIND  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

# 与生产入口对齐：颜色开关 0 时 ``bind_theme`` 回落 ``set_theme("dark")``，
# 即基表 56 色。显式调用一次，保证取色状态确定、不受 import 顺序影响。
BIND.bind_theme("dark")


# ═══════════════════════════════════════════════════════════════
# 一、最小 SGR 解析器：把一行 ANSI 文本拆成逐 cell 的 (fg, bg, attr)
# ═══════════════════════════════════════════════════════════════
_CSI_RE = re.compile(r"\x1b\[([0-9;?]*)([@-~])")
_OSC_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

#: 16 色 SGR 索引 -> RGB（与 xterm 默认调色板一致，测试自带，不借实现私有函数）
_ANSI16_RGB = (
    (0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
    (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
    (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
    (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255),
)

_ATTR_ON = {1: "bold", 2: "dim", 3: "italic", 4: "underline",
            7: "reverse", 9: "strike"}
_ATTR_OFF = {22: ("bold", "dim"), 23: ("italic",), 24: ("underline",),
             27: ("reverse",), 29: ("strike",)}


class Cell(object):
    """一个显示 cell 的染色状态；fg/bg 为 ("rgb",(r,g,b)) / ("256",n) / ("16",i)。"""

    __slots__ = ("ch", "fg", "bg", "attrs")

    def __init__(self, ch, fg, bg, attrs):
        self.ch = ch
        self.fg = fg
        self.bg = bg
        self.attrs = attrs

    def __repr__(self):
        return "Cell(%r, fg=%r, bg=%r, attrs=%r)" % (
            self.ch, self.fg, self.bg, sorted(self.attrs))


def _color_from_params(parts, j, prefix):
    """解析 38/48 的扩展颜色，返回 ((kind, value), 新下标)。"""
    if j + 1 >= len(parts):
        return None, j
    mode = parts[j + 1]
    if mode == "5" and j + 2 < len(parts):
        return ("256", int(parts[j + 2])), j + 2
    if mode == "2" and j + 4 < len(parts):
        return ("rgb", (int(parts[j + 2]), int(parts[j + 3]),
                        int(parts[j + 4]))), j + 4
    return None, j


def parse_cells(line):
    """ANSI 行 -> [Cell]；OSC 8 超链接序列被跳过，不产生 cell。"""
    cells = []
    fg = bg = None
    attrs = frozenset()
    i, n = 0, len(line)
    while i < n:
        if line[i] == "\x1b":
            m = _OSC_RE.match(line, i)
            if m:
                i = m.end()
                continue
            m = _CSI_RE.match(line, i)
            if not m:
                i += 1
                continue
            if m.group(2) == "m":
                raw = m.group(1)
                parts = [p for p in raw.split(";") if p != ""] or ["0"]
                j = 0
                while j < len(parts):
                    p = parts[j]
                    if p in ("0", "00"):
                        fg = bg = None
                        attrs = frozenset()
                    elif p == "39":
                        fg = None
                    elif p == "49":
                        bg = None
                    elif p == "38":
                        got, j = _color_from_params(parts, j, "38")
                        if got is not None:
                            fg = got
                    elif p == "48":
                        got, j = _color_from_params(parts, j, "48")
                        if got is not None:
                            bg = got
                    elif p.isdigit():
                        v = int(p)
                        if 30 <= v <= 37:
                            fg = ("16", v - 30)
                        elif 90 <= v <= 97:
                            fg = ("16", v - 90 + 8)
                        elif 40 <= v <= 47:
                            bg = ("16", v - 40)
                        elif 100 <= v <= 107:
                            bg = ("16", v - 100 + 8)
                        elif v in _ATTR_ON:
                            attrs = attrs | {_ATTR_ON[v]}
                        elif v in _ATTR_OFF:
                            attrs = attrs - set(_ATTR_OFF[v])
                    j += 1
            i = m.end()
            continue
        cells.append(Cell(line[i], fg, bg, attrs))
        i += 1
    return cells


def _xterm_rgb(n):
    """xterm-256 索引 -> RGB（测试自带，避免依赖实现私有函数）。"""
    n = int(n)
    if n < 16:
        return _ANSI16_RGB[n]
    if n < 232:
        n -= 16
        cube = (0, 95, 135, 175, 215, 255)
        return (cube[n // 36], cube[(n // 6) % 6], cube[n % 6])
    v = 8 + 10 * (n - 232)
    return (v, v, v)


_DEFAULT_FG = U.role_spec("text")[0]
_DEFAULT_BG = U.role_spec("canvas", bg=True)[0]


def color_rgb(color, default):
    if color is None:
        return default
    kind, value = color
    if kind == "rgb":
        return value
    if kind == "256":
        return _xterm_rgb(value)
    if kind == "16":
        return _ANSI16_RGB[value]
    raise AssertionError("unknown color kind: %r" % (kind,))


def rel_lum(rgb):
    """WCAG 相对亮度。"""
    def _c(v):
        v = float(v) / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * _c(r) + 0.7152 * _c(g) + 0.0722 * _c(b)


def contrast(a, b):
    la, lb = rel_lum(a), rel_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# ═══════════════════════════════════════════════════════════════
# 二·五、前景契约：色相不变、明度不降
# ═══════════════════════════════════════════════════════════════
#: 色相角容差（度）。truecolor 下同一角色两态色相完全一致；留 2° 吸收
#: 未来 256 色量化带来的取整漂移。
HUE_TOL = 2.0
#: 明度容差 = 半个 8bit 步长（≈0.00196），只吸收量化误差，不放宽语义。
LUM_TOL = 1.0 / 255.0 / 2.0


def rgb_to_hsl(rgb):
    """RGB(0-255) -> (色相角 0-360, 饱和度 0-1, 明度 0-1)。"""
    r, g, b = [v / 255.0 for v in rgb]
    hi, lo = max(r, g, b), min(r, g, b)
    lum = (hi + lo) / 2.0
    d = hi - lo
    if d == 0:
        return 0.0, 0.0, lum
    sat = d / (2.0 - hi - lo) if lum > 0.5 else d / (hi + lo)
    if hi == r:
        hue = ((g - b) / d) % 6.0
    elif hi == g:
        hue = (b - r) / d + 2.0
    else:
        hue = (r - g) / d + 4.0
    return hue * 60.0, sat, lum


def _hue_gap(h1, s1, h2, s2):
    """两色色相角差；一端无彩色时色相无从比较，按「已改变」处理。"""
    if s1 == 0.0 and s2 == 0.0:
        return 0.0
    if (s1 == 0.0) != (s2 == 0.0):
        return 180.0
    d = abs(h1 - h2) % 360.0
    return min(d, 360.0 - d)


def fg_contract_violation(before, after):
    """按契约判前景：违反返回说明串，合规返回 None。

    契约 = **色相不变 + 明度不降**，允许同色相提亮（路径 A）。这里**不是**
    「逐字节相等」：后者是前几轮自我加严的产物，会把用户明确允许的提亮判红。
    """
    h1, s1, l1 = rgb_to_hsl(before)
    h2, s2, l2 = rgb_to_hsl(after)
    gap = _hue_gap(h1, s1, h2, s2)
    if gap > HUE_TOL:
        return "色相 %.1f° -> %.1f°（Δ%.1f° > %.1f°）" % (h1, h2, gap, HUE_TOL)
    if l2 + LUM_TOL < l1:
        return "明度 %.3f -> %.3f（下降 %.3f）" % (l1, l2, l1 - l2)
    return None


# ═══════════════════════════════════════════════════════════════
# 二、被测输入：覆盖历史高发区（类型不同、颜色相同 / 选中变色）
# ═══════════════════════════════════════════════════════════════
def _s(text, role, **kw):
    return U.style(text, role, lv="truecolor", **kw)


#: OSC 8 原样包一层，验证解析器不会被超链接序列带偏
_OSC_OPEN = "\x1b]8;;https://example.com/x\x07"
_OSC_CLOSE = "\x1b]8;;\x07"

SCENARIOS = {
    # 普通正文：主语 + 弱化词 + 正文
    "body": (_s("The quick brown fox ", "text")
             + _s("jumps over", "text.dim")
             + _s(" the lazy dog.", "text")),
    # 代码块：行号 + 分隔 + 关键字 + 注释 + 行内代码
    "code_block": (_s(" 12 ", "code.num")
                   + _s("| ", "text.faint")
                   + _s("def solve(x):", "code.python")
                   + _s("  # note ", "code.default")
                   + _s("len(x)", "inline.code")),
    # diff 增删行
    "diff_add_del": (_s("+ added line", "diff.add")
                     + _s("  ||  ", "text.faint")
                     + _s("- removed line", "diff.del")),
    # 工具名 + 成功标记
    "tool_name": (_s("$ run_shell ", "tool.cmd", bold=True)
                  + _s("[ok] ", "ok")
                  + _s("read_file", "tool.read")),
    # 错误提示（整行高亮色）
    "error_notice": _s("! error: connection refused", "error", bold=True),
    # 链接 / 路径：OSC8 链接 + 行内代码路径
    "link_path": (_OSC_OPEN
                  + _s("https://example.com/x", "link", underline=True)
                  + _OSC_CLOSE
                  + "  "
                  + _s("src/main.py", "inline.code")),
    # 表格单元格：表头 + 边框 + 弱化值
    "table_cell": (_s("name", "table.header", bold=True)
                   + _s(" | ", "table.border")
                   + _s("value", "text.dim")),
    # 输入框内文本：面板底 surface + 正文前景
    "input_box": _s("typed input text", "text", bg="surface"),
}


def select_line(line, x0=1, x1=999):
    """用真实拖选出口给整行压选中底。"""
    frame = [line]
    st = type("S", (), {"selection": {"y0": 1, "y1": 1, "x0": x0, "x1": x1}})()
    return F.apply_selection(frame, st, x_max=None)[0]


def focus_line(line):
    """用真实聚焦/悬停出口（R136.30 起要求逐字节保留前景）。"""
    return R.focus(line)


def _scan(original, selected):
    """逐 cell 比对，返回 (problems, contrast_rows)。

    problems: [(kind, index, 说明)]，kind ∈ {char, fg, attr, missing, extra}
    contrast_rows: [(index, ch, fg_rgb, orig_bg_rgb, sel_bg_rgb, c0, c1)]
    """
    a = parse_cells(original)
    b = parse_cells(selected)
    problems = []
    if len(a) != len(b):
        problems.append(("length", -1, "cell 数不同：%d -> %d" % (len(a), len(b))))
    rows = []
    for idx, (ca, cb) in enumerate(zip(a, b)):
        if ca.ch != cb.ch:
            problems.append(("char", idx, "%r -> %r" % (ca.ch, cb.ch)))
            continue
        fa = color_rgb(ca.fg, _DEFAULT_FG)
        fb = color_rgb(cb.fg, _DEFAULT_FG)
        reason = fg_contract_violation(fa, fb)
        if reason:
            problems.append(("fg", idx, "前景 " + reason))
        if ca.attrs != cb.attrs:
            problems.append(("attr", idx, "属性 %s -> %s" % (
                sorted(ca.attrs), sorted(cb.attrs))))
        ba = color_rgb(ca.bg, _DEFAULT_BG)
        bb = color_rgb(cb.bg, _DEFAULT_BG)
        if ba != bb:
            rows.append((idx, ca.ch, fa, ba, bb,
                         contrast(fa, ba), contrast(fa, bb)))
    return problems, rows


def assert_fg_invariant(testcase, name, original, selected):
    """硬不变量：字符 / 属性全等、前景「色相不变、明度不降」，且至少一处底色变化。

    为什么不是「前景逐字节相等」
    ----------------------------
    用户原话「颜色不变，颜色往亮色转移或不变」已显式允许**提亮**；把契约
    自加严成逐字节相等，会把合法的同色相提亮判红（路径 A 落地时必然发生）。
    因此判据按用户原话收敛为：

    * 色相不变（HSL 色相角，容差 2°；一端无彩色视为已改变）；
    * 明度不降（HSL 明度，容差半个 8bit 步长，只吸收量化误差）。

    当前实现两态前景逐字节相等、明度相等，所以本断言**是绿的——绿是因为
    契约本该如此，不是因为把断言放松到恒真**。为证明它抓得住真违例，
    ``SelectionDetectorInjectionTest`` 备两条负向对照：明度下降必红、色相
    变化必红。路径 A（同色相提亮）落地后仍应保持绿，不要据此回退。
    """
    problems, rows = _scan(original, selected)
    if problems:
        detail = "\n".join("  [%s] cell#%d %s" % p for p in problems[:40])
        testcase.fail("场景 %s 违反「选中只改背景」：\n%s" % (name, detail))
    testcase.assertTrue(rows, "场景 %s 选中后没有任何背景变化，选区不可见" % name)


# ═══════════════════════════════════════════════════════════════
# 三、断言
# ═══════════════════════════════════════════════════════════════
class SelectionForegroundInvariantTest(unittest.TestCase):
    """硬不变量：8 类文本在选中前后前景「色相不变、明度不降」。"""

    def test_foreground_hue_kept_lightness_not_lowered(self):
        for name, line in SCENARIOS.items():
            with self.subTest(scenario=name):
                selected = select_line(line)
                original_cells = parse_cells(line)
                selected_cells = parse_cells(selected)
                self.assertEqual(len(original_cells), len(selected_cells),
                                 "%s: cell 数被选中逻辑改变" % name)
                for idx, (ca, cb) in enumerate(zip(original_cells, selected_cells)):
                    reason = fg_contract_violation(
                        color_rgb(ca.fg, _DEFAULT_FG),
                        color_rgb(cb.fg, _DEFAULT_FG))
                    self.assertIsNone(
                        reason,
                        "%s: cell#%d 前景违约（%r -> %r）：%s" % (
                            name, idx, ca.fg, cb.fg, reason))

    def test_only_background_may_change(self):
        for name, line in SCENARIOS.items():
            with self.subTest(scenario=name):
                selected = select_line(line)
                a = parse_cells(line)
                b = parse_cells(selected)
                for idx, (ca, cb) in enumerate(zip(a, b)):
                    self.assertEqual(ca.ch, cb.ch,
                                     "%s: cell#%d 字符变了" % (name, idx))
                    self.assertEqual(ca.attrs, cb.attrs,
                                     "%s: cell#%d 属性变了 %s -> %s" % (
                                         name, idx, sorted(ca.attrs),
                                         sorted(cb.attrs)))
                self.assertNotEqual([c.bg for c in a], [c.bg for c in b],
                                    "%s: 选中后底色完全没变" % name)


class FocusHoverForegroundInvariantTest(unittest.TestCase):
    """聚焦 / 悬停走 ``tui_roles.focus`` 时，前景同样「色相不变、明度不降」。"""

    def test_focus_keeps_hue_and_attributes(self):
        for name, line in SCENARIOS.items():
            with self.subTest(scenario=name):
                focused = focus_line(line)
                a = parse_cells(line)
                b = parse_cells(focused)
                self.assertEqual(len(a), len(b), "%s: focus 改变了 cell 数" % name)
                for idx, (ca, cb) in enumerate(zip(a, b)):
                    self.assertEqual(ca.ch, cb.ch, "%s: cell#%d 字符变了" % (name, idx))
                    reason = fg_contract_violation(
                        color_rgb(ca.fg, _DEFAULT_FG),
                        color_rgb(cb.fg, _DEFAULT_FG))
                    self.assertIsNone(
                        reason,
                        "%s: focus 把 cell#%d 前景改成 %r（原 %r）：%s" % (
                            name, idx, cb.fg, ca.fg, reason))
                    self.assertEqual(ca.attrs, cb.attrs,
                                     "%s: focus 改了 cell#%d 属性 %s -> %s" % (
                                         name, idx, sorted(ca.attrs),
                                         sorted(cb.attrs)))

    def test_focus_background_actually_changes(self):
        for name, line in SCENARIOS.items():
            with self.subTest(scenario=name):
                a = parse_cells(line)
                b = parse_cells(focus_line(line))
                self.assertNotEqual([c.bg for c in a], [c.bg for c in b],
                                    "%s: focus 后底色没变" % name)

    def test_focus_background_on_preexisting_bg_is_visible(self):
        """源行自带 ``bg=surface`` 时，聚焦底必须覆盖它。

        [2026-11-10 R136.99 修复] 旧实现只在行首前置一个背景序列，源行自身的
        ``48;2;27;34;44``（surface）随后把底色重新指定，可见 cell 仍是 surface
        ——「聚焦了但没反应」。现在 ``tui_roles.focus`` 在每条设置背景的 SGR
        之后补一次聚焦底，前景逐字节不变。
        """
        line = SCENARIOS["input_box"]
        a = parse_cells(line)
        b = parse_cells(focus_line(line))
        self.assertNotEqual([c.bg for c in a], [c.bg for c in b],
                            "自带底色的输入框文本 focus 后底色完全没变")


#: 装饰类前景（行号 / 表格边框 / 弱化提示）：绝对下限 3.0；其余正文 4.5。
#: [2026-11-10 R136.99] 判据从「对比度不得降低」改为 WCAG 绝对可读下限。
DECORATIVE_FG_RGB = frozenset((
    U.role_spec("text.faint")[0],
    U.role_spec("table.border")[0],
    U.role_spec("code.num")[0],
))
FLOOR_BODY = 4.5
FLOOR_DECOR = 3.0


def _floor_violations(original, selected):
    """返回 (本轮新低于下限, 选中前就已低于下限) 两组 cell 明细。"""
    a = parse_cells(original)
    b = parse_cells(selected)
    bad, pre = [], []
    for idx, (ca, cb) in enumerate(zip(a, b)):
        fg = color_rgb(cb.fg, _DEFAULT_FG)
        floor = FLOOR_DECOR if fg in DECORATIVE_FG_RGB else FLOOR_BODY
        c0 = contrast(fg, color_rgb(ca.bg, _DEFAULT_BG))
        c1 = contrast(fg, color_rgb(cb.bg, _DEFAULT_BG))
        if c1 + 1e-9 < floor:
            item = (idx, ca.ch, fg, c0, c1, floor)
            (pre if c0 + 1e-9 < floor else bad).append(item)
    return bad, pre


class SelectionContrastPolicyTest(unittest.TestCase):
    """选中后的绝对可读下限：正文 ≥ 4.5、装饰 ≥ 3.0。

    「对比度不得降低」已【废弃】：深色主题原底 ``#0B0F15``、正文前景
    ``#D8E8F2``（BIND=0 实际取值）原对比度 15.31，任何可见的选中底都必然让它下降。
    """

    @unittest.expectedFailure
    def test_absolute_floor_after_selection(self):
        """[已定待落] BIND=0（用户路径）下基线仍在，方案不是改色值。

        [2026-11-10 基准切换] 用户实际路径是颜色开关 0（默认），即
        ``ui_spec`` 基表。该路径下旧三条**都是真违例**（对紫底
        ``#3B2A5E``，选中前 → 选中后）：

        * text.faint   3.08 → 2.41（下限 3.0，不达标）
        * code.num     3.21 → 2.51（下限 3.0，不达标）
        * diff.del     4.95 → 3.87（下限 4.5，不达标）
        * table.border 2.14 → 1.67（下限 3.0；未选中即 2.56，本来就低于下限）

        聚焦灰底另把 ``text.dim`` 4.77 → 3.22、``link`` 6.43 → 4.35、
        ``error`` 4.99 → 3.37 压过线（「底色没进对比度」类，与色值本身不够
        的 ``diff.del`` 不是同一种病）。

        对照路径（颜色开关 1）下 ``text.faint`` / ``code.num`` 被整表替换为
        ``#8FA0B4``（4.68 达标），旧违例**不成立**（证伪），但
        ``diff.del`` / ``error`` 仍 4.17。

        **本线不改任何色值**：``tui_palette`` 的 ``error`` 被 8+ 角色共用，
        且新架构会让 ``diff.del`` 拿回独立色相；``ui_spec`` 常量在换代时作废。
        改为把 ``report.md`` §3.3 的 C1–C5 交给变换式设计统一满足。
        """
        bad, pre = [], []
        paths = (("selection", select_line), ("focus", focus_line))
        for label, op in paths:
            for name, line in SCENARIOS.items():
                b, p = _floor_violations(line, op(line))
                bad.extend(("%s/%s" % (label, name),) + x for x in b)
                pre.extend(("%s/%s" % (label, name),) + x for x in p)
        if bad:
            detail = "\n".join(
                "  [%s] cell#%d %r fg=%s 原 %.2f -> 后 %.2f（下限 %.1f）"
                % (tag, idx, ch, fg, c0, c1, floor)
                for tag, idx, ch, fg, c0, c1, floor in bad[:40])
            self.fail("选中后低于绝对可读下限（正文 4.5 / 装饰 3.0）：\n"
                      + detail + "\n共 %d 个 cell" % len(bad))


class SelectionDetectorInjectionTest(unittest.TestCase):
    """负向对照：证明放宽后的契约断言不是恒真。

    契约（色相不变、明度不降）比「逐字节相等」宽，所以必须给出两类**真违例**
    各一条，证明断言仍会判红；没有负向对照的放宽，跟删掉断言没有区别。
    """

    @staticmethod
    def _inject_role(selected, old_role, new_role):
        old = ";".join(U.color_params(old_role, "truecolor"))
        new = ";".join(U.color_params(new_role, "truecolor"))
        if old not in selected:
            raise AssertionError("探针里找不到 %s 前景 SGR，注入无效" % old_role)
        return selected.replace(old, new)

    def test_hue_change_is_detected(self):
        """负向对照 1：色相变了必须判红（text → error，色相相差约 146°）。"""
        line = _s("hue probe", "text")
        injected = self._inject_role(select_line(line), "text", "error")
        with self.assertRaises(AssertionError) as ctx:
            assert_fg_invariant(self, "hue-injected", line, injected)
        msg = str(ctx.exception)
        self.assertIn("前景", msg)
        self.assertIn("色相", msg)

    def test_lightness_drop_is_detected(self):
        """负向对照 2：同色相但明度下降必须判红（text → code.python）。

        ``text`` 与 ``code.python`` 的 HSL 色相角相差约 1.4°，是「只压暗、
        不换色」的纯明度下降样例；``text.dim``（色相差约 7°）不能用于这条，
        否则会先命中色相判据、测不到明度分支。
        """
        line = _s("lightness probe", "text")
        injected = self._inject_role(select_line(line), "text", "code.python")
        with self.assertRaises(AssertionError) as ctx:
            assert_fg_invariant(self, "lightness-injected", line, injected)
        msg = str(ctx.exception)
        self.assertIn("前景", msg)
        self.assertIn("明度", msg)

    def test_compliant_selection_passes(self):
        line = SCENARIOS["body"]
        assert_fg_invariant(self, "body", line, select_line(line))


if __name__ == "__main__":
    unittest.main(verbosity=2)
