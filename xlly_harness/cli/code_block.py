# -*- coding: utf-8 -*-
"""代码块渲染：行号栏 + 语言徽标 + 语法高亮。

对应 ``docs/CLI-OUTPUT-SPEC.md`` §5.4「围栏代码块」。

一个代码块的完整形状（正文内，终端 96 列）::

    ▌   ▸ python
    ▌     1 ┆ def render_gutter(lines, first_no=1):
    ▌     2 ┆     # 给代码块加行号栏
    ▌     3 ┆     for i, line in enumerate(lines, first_no):
    ▌     4 ┆         yield f"{i:>4} │ {line}"
    ▌   ╰ 4 行

要点
----
1. **行号栏**：右侧对齐、与代码之间用 ``┆`` 分隔；行号颜色分两档
   （普通 ``code.num`` / 每 5 行 ``code.num.key``），长代码也能扫。
2. **徽标**：语言决定徽标颜色（``code.python`` / ``code.shell`` / …），
   颜色 + 字形双编码，无色终端看 ``>`` 也能分出代码区。
3. **内容保真**：除行号栏与续行标记外，代码字符一个不改；ANSI 只做上色。
   去掉 ANSI、再砍掉行号栏后必须与原文逐字一致（单测钉死）。
4. **折行**：代码不软断（不能重排），超宽按可见宽度硬折，续行用 ``↳``
   且不再重复行号，保证「拿掉行号栏就是原代码」。
"""
from __future__ import annotations

from . import code_hl
from . import tui_roles as R
from . import ui_spec as U

try:                                    # 同一份语言归一逻辑，不另写第二套
    from .code_hl import _norm as _norm_lang
except Exception:                       # pragma: no cover - 防御
    def _norm_lang(lang):
        return (lang or "").strip().lower()


class CodeBlock:
    """流式/整块两用的代码块渲染器。

    参数
    ----
    lang          语言名（```python 里的 python）
    cols          终端总列宽（本类自己扣掉正文轨道与行号栏）
    start         起始行号（默认 1）
    show_numbers  是否显示行号栏（``XLLY_CLI_CODE_LINES=off`` 可关）
    theme         语法高亮配色：``bright``（正文）/ ``muted``（思考区）
    num_w         行号栏宽度；None = 固定 4 列（流式时行数未知，宽度必须
                  先定死，否则前后行号对不齐）；整块渲染时可传真实宽度
    """

    def __init__(self, lang="", cols=80, start=1, show_numbers=True,
                 theme="bright", num_w=None, muted=False):
        self.lang = _norm_lang(lang) or ""
        self.cols = max(U.MIN_COLS, int(cols or 80))
        self.start = max(0, int(start or 1))
        self.show_numbers = bool(show_numbers)
        self.theme = "muted" if muted else (theme or "bright")
        self._num_w_fixed = num_w is not None   # 调用方显式指定了行号栏宽度
        self.num_w = int(num_w) if num_w else U.NUM_W_MAX
        self.num_w = max(U.NUM_W_MIN, min(U.NUM_W_MAX, self.num_w))
        self._n = 0                 # 已输出的代码行数
        self._hl_state = {}         # 跨行高亮状态（三引号/块注释）
        self._closed = False

    # ── 尺寸 ────────────────────────────────────────────
    def _body_w(self):
        """行内可用宽度（正文轨道之外）。"""
        return max(8, self.cols - U.RAIL_W)

    def code_width(self):
        """代码本身的可用列宽（扣掉缩进 + 行号栏 + 分隔）。"""
        if not self.show_numbers:
            return max(4, self._body_w() - U.INDENT - 2)
        return max(4, self._body_w() - U.INDENT - (self.num_w + 3))

    # ── 头 / 尾 ─────────────────────────────────────────
    def badge(self):
        """语言徽标文本（不含颜色），如 ``▸ python``。"""
        name = self.lang or "code"
        return "%s %s" % (U.glyph("code_badge"), name)

    def header(self):
        """代码块首行：``  ▸ python``（徽标用语言色，无色终端仍是 ``>``）。"""
        role = U.lang_role(self.lang)
        return " " * U.INDENT + U.paint(self.badge(), role, bold=True)

    def footer(self):
        """代码块收尾行：``  ╰ N 行``；没有内容时不输出。"""
        if not self._n:
            return ""
        role = "text.faint"
        return (" " * U.INDENT + U.paint(U.glyph("bottom"), role) + " "
                + U.paint("%d 行" % self._n, role))

    # ── 行渲染 ──────────────────────────────────────────
    def _gutter(self, no):
        """行号栏：``  12 ┆ ``；关掉行号栏时只留缩进。"""
        if not self.show_numbers:
            return " " * U.INDENT
        # [2026-11-07] 行号/分隔改问语义角色（code.lineno / code.sep），
        # 由 tui_roles 统一映射；默认主题与旧 code.num 角色逐字节一致。
        role = "code.lineno.key" if (no and no % 5 == 0) else "code.lineno"
        num = R.paint(str(no).rjust(self.num_w), role)
        sep = R.paint(U.glyph("gutter_sep"), "code.sep")
        prefix = " " * U.INDENT + num + " " + sep + " "
        return prefix

    def _cont_gutter(self):
        """续行栏：行号位置留空，用 ``↳`` 表示这是折行。

        与 ``_gutter`` 严格等宽：行号栏 → 空格 → ``┆`` → 空格，
        只是把最右一位数字换成 ``↳``（cols: 缩进 2 + num_w + 3）。
        """
        if not self.show_numbers:
            return " " * U.INDENT
        pad = " " * (self.num_w - 1)
        cont = U.paint(U.glyph("cont"), "code.num.key")
        sep = U.paint(U.glyph("gutter_sep"), "code.sep")
        return " " * U.INDENT + pad + cont + " " + sep + " "

    def feed(self, line):
        """渲染一行代码，返回若干显示行（超宽时含续行）。"""
        if self._closed:
            return []
        line = "" if line is None else str(line)
        no = self.start + self._n
        self._n += 1
        if not U.enabled():
            # 无色档（NO_COLOR / 管道 / TERM=dumb）：语法高亮器会硬发 256 色码，
            # 这里必须跳过，否则「无色」输出里仍混进转义序列（会弄脏日志与重定向）。
            colored = line
        else:
            try:
                colored = code_hl.highlight_line(
                    line, self.lang, self.theme, self._hl_state)
            except Exception:           # 高亮失败绝不吞内容：退回原文
                colored = line
        width = self.code_width()
        segs = U.split_visible(colored, width) if U.dw(colored) > width else [colored]
        out = []
        for i, seg in enumerate(segs):
            prefix = self._gutter(no) if i == 0 else self._cont_gutter()
            out.append(prefix + seg)
        return out

    def close(self):
        """结束代码块，返回收尾行（可能为空列表）。"""
        if self._closed:
            return []
        self._closed = True
        return [self.footer()]

    # ── 整块渲染 ────────────────────────────────────────
    def render(self, lines):
        """一次性渲染全部代码行（返回含首尾的完整显示行）。

        整块渲染时行数已知，行号栏按实际位数收窄（5 行 -> 2 列），
        比流式场景的固定 4 列更省横向空间；流式（``feed``）仍固定 4 列，
        因为行数未知、宽度必须提前定死才能对齐。

        [P4] pygments 可用时走库高亮（整块、有词法状态），否则回退自写正则；
        行号栏 / 折行 / 内容保真逻辑两条路径完全一致 —— 只是「上色」换了实现。
        """
        lines = list(lines)
        if not self._num_w_fixed and self.show_numbers:
            self.num_w = U.num_width(self.start + max(0, len(lines) - 1))
            self.num_w = max(U.NUM_W_MIN, min(U.NUM_W_MAX, self.num_w))
        if U.enabled() and lines and code_hl.pygments_available():
            colored = code_hl.pygments_highlight(
                "\n".join(str(x) for x in lines), self.lang, self.theme)
            if colored is not None:
                got = colored.split("\n")
                if len(got) == len(lines):
                    return self._render_colored(lines, got)
        out = [self.header()]
        for ln in lines:
            out.extend(self.feed(ln))
        out.extend(self.close())
        return out

    def _render_colored(self, lines, colored_lines):
        """已上色代码行 -> 完整的行号栏显示行（与 ``feed`` 同形同宽）。"""
        out = [self.header()]
        width = self.code_width()
        for no, colored in zip(range(self.start, self.start + len(lines)),
                               colored_lines):
            if U.dw(colored) > width:
                segs = U.split_visible(colored, width)
            else:
                segs = [colored]
            for i, seg in enumerate(segs):
                prefix = self._gutter(no) if i == 0 else self._cont_gutter()
                out.append(prefix + seg)
        self._n = len(lines)
        out.extend(self.close())
        return out


def render(lines, lang="", cols=80, start=1, show_numbers=True,
           theme="bright", muted=False):
    """便捷函数：整块渲染代码行。"""
    return CodeBlock(lang=lang, cols=cols, start=start,
                     show_numbers=show_numbers, theme=theme,
                     muted=muted).render(list(lines))


def gutterless(row):
    """从一条已渲染的代码行里剥出原始代码（去 ANSI + 去行号栏）。

    单测用它钉住「内容保真」；也方便将来做「复制代码」命令。
    """
    s = U.plain(row)
    sep = U.glyph("gutter_sep")
    # 前缀形如 "   12 ┆ " 或 "      ↳ ┆ "；关掉行号栏时只剩缩进
    idx = s.find(" " + sep + " ")
    if idx >= 0:
        return s[idx + 3:]
    if s.startswith(" " * U.INDENT):
        return s[U.INDENT:]
    return s