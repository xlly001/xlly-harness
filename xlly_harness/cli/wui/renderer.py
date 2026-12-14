"""renderer.py：按能力策略出帧（策略 A / B / C）。

  A（DECSTBM 完整）：设滚动区 [1;body_rows]，UI 区（status+input）在滚动区之外钉死；
                    正文区滚动不影响下方输入区。重绘少，性能最好。
  B（DECSTBM partial / 无备用屏）：不用滚动区，保存光标 -> 清行重绘 -> 恢复光标。
                    手法对齐 repl.py 现有的 Overlay Redraw（ESC[2K + 定位）。
  C（TERM=dumb 等极端情况）：退回行式顺序输出，并打印一行降级告警。

三种策略共用同一套「整屏行缓冲 + 只重绘变化行」的差异计算（Frame 思路），
避免每个 tick 全量重画。

宽度按 Unicode 显示宽度计算（CJK 双宽），边框在 unicode_wide=False 时退化成 ASCII。

颜色：**与 Termux 端（repl.py）完全同一套** —— 直接 import cli/render.py 的
class C 作单一事实源（BOLD+MAGENTA logo / CYAN 边框与标签 / DIM 次要信息）。
Termux 端以后调色，wui 自动跟随，不会出现两端配色分叉。
策略 C（TERM=dumb）不上色；NO_COLOR 由 render.py 的 C 自行处理。
"""
from __future__ import annotations

import re
import sys
import unicodedata

from .screen import SAVE_CURSOR, RESTORE_CURSOR, CSI as _CSI
from ...quiet import note as _qnote

# 单一事实源：Termux 端 repl.py / banner.py 用的就是这套（cli/render.py class C）。
# import 失败时用本地副本兜底（色号逐字对齐 render.py，正常不会走到）。
try:
    from ..render import C as _C
except Exception:  # pragma: no cover
    class _C:
        RESET = "\033[0m"; DIM = "\033[2m"; BOLD = "\033[1m"
        WHITE = "\033[97m"; GREY = "\033[90m"; RED = "\033[91m"
        GREEN = "\033[92m"; YELLOW = "\033[93m"; BLUE = "\033[94m"
        MAGENTA = "\033[95m"; CYAN = "\033[96m"

# [2026-10-05 清理] 原 `_ANSI_RE` + `strip_ansi()` 已删。
# 理由：该函数在本包内**零调用**（只有定义），而它的正则与本项目事实源
# cli/widths.py 的 `_ANSI_RE` 功能等价（本处多一个大写 [a-zA-Z]，实际
# 无差别）。删掉可少一份"第 N 套宽度/ANSI 实现"——widths.py 的模块注释
# 就记着"此前有 9 套各自实现，同一个 bug 要改九处"。
# 需要剥 ANSI 请直接用：from ..widths import sw
CSI = _CSI

# 圆角框：对齐 Termux 端 repl.py 的提示框/思考框（╭─╮ │ ╰─╯，CYAN）。
# ASCII 框仅在 unicode_wide=False 的终端上退化使用。
BOX_UNICODE = {"tl": "╭", "tr": "╮", "bl": "╰", "br": "╯", "h": "─", "v": "│"}
BOX_ASCII = {"tl": "+", "tr": "+", "bl": "+", "br": "+", "h": "-", "v": "|"}

WARN_LINE_MODE = "[wui] 终端能力不足，已降级为行式模式"


# ── 文本宽度工具 ─────────────────────────────────────────

def _char_w(ch: str) -> int:
    """[2026-10-04] 收敛到 cli.widths 单一事实源。"""
    from .. import widths as _w
    return _w.cw(ch)


def disp_width(s) -> int:
    """显示宽度。[2026-10-02] 收敛：委托 cli.widths 单一事实源。"""
    from .. import widths as _widths
    return _widths.dw(s)

def truncate(s: str, width: int) -> str:
    """按显示宽度截断（超宽时末尾留一个省略标记）。"""
    s = str(s)
    if width <= 0:
        return ""
    if disp_width(s) <= width:
        return s
    out, used = [], 0
    limit = max(0, width - 1)
    for ch in s:
        w = _char_w(ch)
        if used + w > limit:
            break
        out.append(ch)
        used += w
    return "".join(out) + "…"


def pad(s: str, width: int) -> str:
    """补齐到指定显示宽度（多了就截断）。"""
    s = truncate(str(s), width)
    fill = width - disp_width(s)
    return s + (" " * fill if fill > 0 else "")


# ── 框线 ─────────────────────────────────────────────────

def _chars(unicode_ok: bool) -> dict:
    return BOX_UNICODE if unicode_ok else BOX_ASCII


def hline(width: int, unicode_ok: bool = True) -> str:
    return _chars(unicode_ok)["h"] * max(0, int(width))


def box_top(title: str, width: int, unicode_ok: bool = True, edge: str = "",
            right: str = "") -> str:
    """带标题的上边框（总宽正好 width）。

    对齐 Termux repl.py 的 _ibox_topline 双信息布局：
      ╭─ 左标题 ─────── 右信息 ──╮
    right 非空时放在顶边右侧（模型/余额/模式那一路信息）。
    edge 非空时整条边框着色（Termux：整条 CYAN）。
    """
    if width < 2:
        return ""
    c = _chars(unicode_ok)
    inner = width - 2
    left_label = f" {title} " if title else ""
    right_label = f" {right} " if right else ""
    if disp_width(left_label) + disp_width(right_label) > inner - 1:
        # 空间不够：右信息优先截断，左标题保底
        right_label = truncate(right_label, max(0, inner - 1 - disp_width(left_label)))
    mid = inner - disp_width(left_label) - disp_width(right_label)
    if mid < 0:
        mid = 0
    line = c["tl"] + c["h"] + left_label + (c["h"] * mid) + right_label + c["tr"]
    return f"{edge}{line}{_C.RESET}" if edge else line


def box_bottom(width: int, unicode_ok: bool = True, edge: str = "") -> str:
    if width < 2:
        return ""
    c = _chars(unicode_ok)
    line = c["bl"] + (c["h"] * (width - 2)) + c["br"]
    return f"{edge}{line}{_C.RESET}" if edge else line


def box(title: str, items, width: int, height: int, unicode_ok: bool = True,
        edge: str = "", right: str = "") -> list:
    """画一个带标题的框，返回恰好 height 行（每行显示宽度 = width）。

    edge：边框色（对齐 Termux 的 CYAN 提示框）。正文保持默认色，
    由调用方在内容里自行着色（与 repl.py 的「框 CYAN、正文各自带色」一致）。
    right：顶边右侧信息（对齐 _ibox_topline 的「模型 · 余额 · 模式」位）。
    """
    height = max(1, int(height))
    width = max(2, int(width))
    c = _chars(unicode_ok)
    e = edge
    rst = _C.RESET if e else ""
    if height == 1:
        return [box_top(title, width, unicode_ok, edge, right)]
    rows = [box_top(title, width, unicode_ok, edge, right)]
    body_h = height - 2
    items = list(items or [])
    inner = width - 2
    for i in range(body_h):
        text = items[i] if i < len(items) else ""
        body = pad(" " + truncate(text, inner - 1), inner)
        rows.append(f"{e}{c['v']}{rst}" + body + f"{e}{c['v']}{rst}" if e
                    else c["v"] + body + c["v"])
    rows.append(box_bottom(width, unicode_ok, edge))
    return rows[:height]


# ── 渲染器 ───────────────────────────────────────────────

class Renderer:
    def __init__(self, cap, layout, stream=None):
        self.cap = cap
        self.layout = layout
        self.out = stream or sys.stdout
        self.unicode_ok = bool(getattr(cap, "unicode_wide", False))
        # 边框色对齐 Termux：整条 CYAN（repl.py 的提示框 _ibox_topline 就是整条 CYAN）。
        # 策略 C（TERM=dumb / 颜色不足）不上色；NO_COLOR 由 render.py 的 C 自行清空。
        self.edge = "" if cap.strategy == "C" else _C.CYAN
        self._prev = {}          # row 索引 -> 上一次内容
        self._warned_c = False
        self._scroll_rows = 0

    # -- 内部 --
    def set_layout(self, layout) -> None:
        self.layout = layout
        self._prev = {}
        self._scroll_rows = 0

    def _write(self, s: str) -> None:
        try:
            self.out.write(s)
            self.out.flush()
        except Exception as _e:
            _qnote(_e, "cli/wui/renderer.py:188")

    def _compose(self, panels: dict) -> list:
        """把各面板贴成整屏 rows 行文本（按显示宽度对齐）。"""
        lay = self.layout
        zones = lay.zones()
        per_row = {}

        # 正文区：main 在最左，右侧三块依次接在右边（追加顺序即从左到右）
        for name in ("main", "plan", "todos", "tasks"):
            z = zones.get(name)
            if not z:
                continue
            r, c, h, w = z
            lines = list(panels.get(name) or [])
            for k in range(h):
                idx = r - 1 + k
                if idx < 0 or idx >= lay.rows:
                    continue
                per_row.setdefault(idx, []).append((lines[k] if k < len(lines) else "", w))

        rows = []
        for i in range(lay.rows):
            segs = per_row.get(i)
            if segs:
                rows.append("".join(pad(t, w) for t, w in segs))
            else:
                rows.append("")
            rows[-1] = pad(rows[-1], lay.cols)

        for name in ("status", "input"):
            z = zones.get(name)
            if not z:
                continue
            r, c, h, w = z
            lines = list(panels.get(name) or [])
            for k in range(h):
                idx = r - 1 + k
                if idx < 0 or idx >= lay.rows:
                    continue
                rows[idx] = pad(lines[k] if k < len(lines) else "", lay.cols)

        return rows[: lay.rows]

    def _redraw(self, rows: list, force: bool = False) -> None:
        """只重绘内容变化的行（差异刷新）。"""
        lay = self.layout
        buf = []
        if self.cap.strategy == "A":
            if self._scroll_rows != lay.body_rows:
                buf.append(f"{CSI}1;{lay.body_rows}r")   # DECSTBM：滚动区 = 正文区
                self._scroll_rows = lay.body_rows
        if self.cap.strategy == "B":
            buf.append(SAVE_CURSOR)
        changed = 0
        for i, line in enumerate(rows):
            if not force and self._prev.get(i) == line:
                continue
            buf.append(f"{CSI}{i + 1};1H" + CSI + "2K" + line)
            changed += 1
        if self.cap.strategy == "B":
            buf.append(RESTORE_CURSOR)
        if buf:
            self._write("".join(buf))
        self._prev = {i: l for i, l in enumerate(rows)}
        return changed

    def _render_line_mode(self, panels: dict) -> None:
        if not self._warned_c:
            self._write(WARN_LINE_MODE + "\n")
            self._warned_c = True
        for name in ("main", "plan", "todos", "tasks", "status", "input"):
            lines = panels.get(name) or []
            if not lines:
                continue
            for ln in lines:
                self._write(str(ln) + "\n")
            self._write("\n")

    # -- 对外 --
    def render(self, panels: dict, force: bool = False) -> int:
        if self.cap.strategy == "C":
            self._render_line_mode(panels)
            return 0
        rows = self._compose(panels)
        return self._redraw(rows, force=force)

    def cleanup(self) -> None:
        """策略 A 用过滚动区，收尾时复位（Screen.cleanup 也会发，双保险）。"""
        if self.cap.strategy == "A" and self._scroll_rows:
            self._write(f"{CSI}r")
            self._scroll_rows = 0