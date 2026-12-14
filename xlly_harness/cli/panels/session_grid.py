# -*- coding: utf-8 -*-
"""多会话网格视图：把几十个并发会话排成网格（纯函数，状态 -> 文本帧）。

一格三行
--------
::

    ▀ s-3f9a12ce
      ● 运行中
      最近事件摘要……

  · 第 1 行：状态色块 + 会话 id；
  · 第 2 行：状态图标（特殊字符）+ 状态文案；
  · 第 3 行：最近事件摘要（超宽按显示宽度截断，带省略号）。

状态色块由 ``cli/gfx`` 的 ``Bitmap`` + ``render_blocks`` 生成：一个 1x2 像素的
位图只画上半像素，得到 ``▀`` + 真彩前景——这是 gfx 在本面板里唯一真正复用的
渲染能力。终端编码编不出半块字形（``cp936`` 缺 ``▀``）时自动换成
``ui_glyph.glyph("rail")``（``▌`` / ``|``），不会把方块画成问号。

选中态：只改背景，前景一个字节都不动
------------------------------------
这是本项目反复强调的硬要求（见 ``tui_roles.focus`` 的历次投诉记录）。本模块
与它同一契约，但**没有直接调用** ``tui_roles.focus``：那个公开函数自己解析
``ui_spec.level()``，而本面板需要把色档作为显式参数才能做纯函数断言。因此这里
只复用它的两个公开底座——``ui_spec.role_spec``（取原前景规格）与
``ui_spec.focus_bg_params``（按原前景亮度挑底），再按同一算法叠背景：

  1. 行首前置一次背景序列；
  2. 每个 ``\\x1b[0m`` 之后补回同一背景序列（``0m`` 会把背景也复位）。

前景 SGR（``38;2;…`` / ``38;5;…`` / ``30–37`` / ``90–97``）一个都不新增、不改写。
``tests/session_grid_test.py`` 逐行比对选中前后提取出的前景参数序列，明文也必须
逐字符相同；不是"看着差不多"。无色档（``lv == "none"``）没有背景可用，退化为
行首一个 ``→`` 标记（宽度不变，与 ``tui_roles`` 的单色兜底同一思路）。

窄终端：降级为单列列表，不截成半格
----------------------------------
宽度不足 ``CARD_MIN_WIDTH`` 时整帧切到 ``mode == "list"``：一个会话一整行
（``▀ id 图标 状态 摘要``），仍然按显示宽度截断每个字段、补满到目标列数。
绝不把一张卡片画一半再拼下一张——那种"半格"既读不懂也对不上鼠标命中区。

gfx 缺什么（本轮约束：不许改 ``cli/gfx/*``）
-------------------------------------------
本面板要用、但 gfx 现在没有的能力，逐条登记：

  1. **文本单元的 fg/bg 着色**：gfx 的 ``_fg`` / ``_bg`` 是 ``blocks`` 内部私有，
     只服务位图单元；给任意字符串上色仍必须走 ``ui_spec`` / ``tui_roles``。
  2. **多列布局**：gfx 只输出"逐行文本 + 每行宽度"的帧，没有网格/列宽分配；
     本模块自己算 ``per_row`` / ``card_width``。
  3. **状态图标词表**：gfx 的半块字形只有 ``▀▄█``，没有"运行/等待/失败"这类
     语义字形；图标仍走 ``cli/ui_glyph.GLYPHS``。
  4. **逐字形可编码探测只覆盖 4 个半块**（``REQUIRED_GLYPHS``），本面板用到的
     ``● ▲ ✓ ✗`` 不在其射程内，必须由 ``ui_glyph.glyph`` 逐个字符判定。
  5. **真彩以外的色档**：``capability.detect`` 的 ``ansi_color`` 只在真彩成立，
     没有 256 / 16 档；文本界面的色档权威仍是 ``ui_spec.level()``。

因此 gfx 在这里承担两件事：能力探测（``detect``，证据进 ``GridFrame.evidence``）
与状态色块的半块渲染（``Bitmap`` + ``render_blocks``）；其余刻意不借。

国际化
------
用户可见文案只走 i18n key，本文件不写死任何一种语言的句子：

  · ``tui.session_grid.empty``    —— 没有任何会话时的占位行；
  · ``tui.session_grid.no_event`` —— 会话没有最近事件时的占位词；
  · 状态文案复用既有 ``monitor.state.*``（不另造一套，避免 10 语种重复翻译）。

语种词条块（zh / en / ja / ko / es / fr / de / ru / pt / zh-TW）由 i18n owner
登记，不在本模块内直接改语种文件。

零第三方依赖；纯标准库；不在模块内读终端、不 print、不写盘。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Tuple

from ...i18n import t
from .. import ui_spec as U
from ..gfx import Bitmap, detect, render_blocks
from ..ui_glyph import glyph
from ..widths import dw, plain, trunc

__all__ = [
    "CARD_GAP", "CARD_HEIGHT", "CARD_MAX_WIDTH", "CARD_MIN_WIDTH",
    "GridFrame", "I18N_KEYS", "SessionCell", "render_grid",
]

#: 卡片最小/最大列宽（小于最小宽度就整帧降级为单列列表）。
CARD_MIN_WIDTH = 26
CARD_MAX_WIDTH = 44
#: 卡片之间的横向空隙（不参与选中背景，选中只覆盖卡片自身）。
CARD_GAP = 2
#: 一张卡片固定三行：id / 状态 / 最近事件。
CARD_HEIGHT = 3

#: i18n key：空列表占位 / 无最近事件占位。
EMPTY_KEY = "tui.session_grid.empty"
NO_EVENT_KEY = "tui.session_grid.no_event"

#: 本模块**新增**的 i18n key（状态文案复用既有 ``monitor.state.*``，不在此列）。
#: 语种块由 i18n owner 合并进 ``xlly_harness.i18n``；合并前 ``t()`` 原样返回 key。
I18N_KEYS = (EMPTY_KEY, NO_EVENT_KEY)

#: 状态 -> 语义前景角色（``ui_spec.ROLES`` 下的名字，不写 RGB）。
_STATE_ROLE = {
    "idle": "text.faint",
    "pending": "text.dim",
    "running": "ok",
    "waiting_approval": "warn",
    "paused": "text.dim",
    "success": "ok",
    "done": "info",
    "failed": "error",
    "error": "error",
    "skipped": "text.faint",
    "cancelled": "warn",
}

#: 状态 -> 图标字形名（``ui_glyph.GLYPHS`` 里已有的条目，自带 ASCII 备选）。
_STATE_ICON = {
    "idle": "bullet",
    "pending": "bullet",
    "running": "tool_dot",
    "waiting_approval": "warn",
    "paused": "ellipsis",
    "success": "ok",
    "done": "ok",
    "failed": "cross",
    "error": "cross",
    "skipped": "ellipsis",
    "cancelled": "cross",
}

#: 状态 -> 既有 ``monitor.state.*`` 文案 key（复用，不新造）。
_STATE_KEY = {
    "idle": "monitor.state.idle",
    "pending": "monitor.state.pending",
    "running": "monitor.state.running",
    "waiting_approval": "monitor.state.waiting_approval",
    "paused": "monitor.state.paused",
    "success": "monitor.state.success",
    "done": "monitor.state.done",
    "failed": "monitor.state.failed",
    "error": "monitor.state.failed",
    "skipped": "monitor.state.skipped",
    "cancelled": "monitor.state.cancelled",
}


@dataclass(frozen=True)
class SessionCell:
    """一格的输入：会话 id、状态、最近事件摘要（全部是纯文本）。"""

    session_id: str = ""
    state: str = "idle"
    summary: str = ""


@dataclass(frozen=True)
class GridFrame:
    """一次渲染的结果。``lines`` 与 ``widths`` 一一对应（宽度走 ``cli.widths``）。"""

    lines: Tuple[str, ...]
    widths: Tuple[int, ...]
    mode: str                 # "grid" 或 "list"
    per_row: int              # 网格模式下一行几张卡片；列表模式恒为 1
    card_width: int           # 卡片/列表行的目标列宽
    level: str                # none / 16 / 256 / truecolor（前景色档）
    evidence: Tuple[str, ...]  # gfx 能力探测证据（可回查）
    selected: int
    cells: int

    def text(self) -> str:
        return "\n".join(self.lines)


def _text(value) -> str:
    return "" if value is None else (value if isinstance(value, str) else str(value))


def _state_of(value) -> str:
    """状态归一：字符串 / 枚举 / 大写 / 空值都落到小写字符串，空值按 idle。"""
    raw = getattr(value, "value", value)
    return _text(raw).strip().lower() or "idle"


def _coerce(item) -> SessionCell:
    """把 ``SessionCell`` / dict / 带属性的对象统一成 ``SessionCell``。"""
    if isinstance(item, SessionCell):
        return item
    if isinstance(item, dict):
        sid = item.get("session_id")
        if sid is None:
            sid = item.get("id")
        return SessionCell(_text(sid), _state_of(item.get("state")),
                           _text(item.get("summary")))
    sid = getattr(item, "session_id", None)
    if sid is None:
        sid = getattr(item, "id", "")
    return SessionCell(_text(sid), _state_of(getattr(item, "state", "idle")),
                       _text(getattr(item, "summary", "")))


def _state_label(state: str) -> str:
    return t(_STATE_KEY.get(state, "monitor.state.unknown"))


def _seg(text: str, role: str, lv: str) -> str:
    """按语义角色上色；空串不产生任何 SGR。"""
    return U.style(text, role, lv=lv) if text else ""


def _pad(line: str, width: int) -> str:
    """按显示宽度补空格（超宽不截，调用方必须先在**明文**阶段截好）。"""
    gap = width - dw(line)
    return line + " " * gap if gap > 0 else line


def _swatch(state: str, lv: str, blocks_ok: bool) -> Tuple[str, str]:
    """状态色块：返回 ``(明文字形, 上色后片段)``，宽度恒为 1 列。

    真彩 + 半块可编码时走 gfx 的位图渲染（1x2 像素只画上半像素 -> ``▀``）；
    其余色档/编码走 ``ui_spec`` 的降级前景或 ``ui_glyph`` 的 ASCII 备选。
    """
    role = _STATE_ROLE.get(state, "text.dim")
    if lv != "none" and blocks_ok and lv == "truecolor":
        spec = U.role_spec(role, lv)
        if spec:
            frame = render_blocks(Bitmap.from_rows([[spec[0]]]), color=True)
            if frame.lines:
                return plain(frame.lines[0]), frame.lines[0]
    ch = "▀" if blocks_ok else glyph("rail")
    return ch, (ch if lv == "none" else U.style(ch, role, lv=lv))


def _card_lines(cell: SessionCell, card_w: int, lv: str,
                blocks_ok: bool) -> Tuple[str, str, str]:
    """一张卡片的三行。所有截断都发生在**未上色**的明文上，绝不切 ANSI。"""
    state = _state_of(cell.state)
    role = _STATE_ROLE.get(state, "text.dim")
    sw_plain, sw_out = _swatch(state, lv, blocks_ok)

    sid = trunc(_text(cell.session_id) or "-", max(1, card_w - dw(sw_plain) - 1))
    line0 = _pad(sw_out + " " + _seg(sid, "text.strong", lv), card_w)

    icon = glyph(_STATE_ICON.get(state, "bullet"))
    label = trunc(_state_label(state), max(1, card_w - 2 - dw(icon) - 1))
    line1 = _pad("  " + _seg(icon, role, lv) + " " + _seg(label, role, lv), card_w)

    summary = _text(cell.summary) or t(NO_EVENT_KEY)
    summary = trunc(summary, max(1, card_w - 2))
    line2 = _pad("  " + _seg(summary, "text.dim", lv), card_w)
    return line0, line1, line2


def _bg_seq(state: str, lv: str) -> str:
    """选中底色：按该格实际使用的前景规格挑一个对比度达标的底，只回背景序列。"""
    if lv == "none":
        return ""
    roles = (_STATE_ROLE.get(state, "text.dim"), "text.strong", "text.dim")
    specs = [s for s in (U.role_spec(r, lv) for r in roles) if s]
    params = U.focus_bg_params(specs, lv)
    return ("\x1b[" + ";".join(params) + "m") if params else ""


def _mono_mark(line: str) -> str:
    """无色档的选中标记：行首加一个 ``→``，同时从行尾让出等宽，宽度不变。"""
    mark = glyph("arrow")
    mw = dw(mark)
    body = trunc(line, max(0, dw(line) - mw))
    return _pad(mark + body, dw(line))


def _select(lines: Tuple[str, ...], state: str, lv: str) -> Tuple[str, ...]:
    """选中态：只叠背景，前景 SGR 一个字节都不动（无色档换成等宽行首标记）。"""
    if lv == "none":
        return tuple(_mono_mark(line) for line in lines)
    bg = _bg_seq(state, lv)
    if not bg:
        return lines
    out = []
    for line in lines:
        # ``\\x1b[0m`` 会连背景一起复位，所以每个复位后补回同一背景。
        out.append(bg + line.replace(U._RST, U._RST + bg))
    return tuple(out)


def _layout(width: int) -> Tuple[int, int]:
    """按总宽算每行卡片数与卡片宽：先按最小宽切开，再按最大宽封顶。"""
    per_row = max(1, (width + CARD_GAP) // (CARD_MIN_WIDTH + CARD_GAP))
    card_w = min(CARD_MAX_WIDTH,
                 (width - CARD_GAP * (per_row - 1)) // per_row)
    if card_w < CARD_MIN_WIDTH:
        return 1, width
    return per_row, max(1, card_w)


def _render_cards(cells, per_row: int, card_w: int, width: int, lv: str,
                  blocks_ok: bool, selected: int):
    """网格模式：逐视觉行拼卡片；选中卡片逐行叠背景，缝隙不叠。"""
    lines, widths = [], []
    for start in range(0, len(cells), per_row):
        chunk = cells[start:start + per_row]
        cards = []
        for offset, cell in enumerate(chunk):
            card = _card_lines(cell, card_w, lv, blocks_ok)
            if start + offset == selected:
                card = _select(card, _state_of(cell.state), lv)
            cards.append(card)
        for row in range(CARD_HEIGHT):
            line = _pad((" " * CARD_GAP).join(card[row] for card in cards), width)
            lines.append(line)
            widths.append(dw(line))
    return lines, widths


def _list_line(cell: SessionCell, width: int, lv: str, blocks_ok: bool) -> str:
    """窄终端的一行式摘要：字段各自按明文截断后拼接，最后补满整行。"""
    state = _state_of(cell.state)
    role = _STATE_ROLE.get(state, "text.dim")
    sw_plain, sw_out = _swatch(state, lv, blocks_ok)
    icon = glyph(_STATE_ICON.get(state, "bullet"))
    label = _state_label(state)

    id_budget = min(16, max(6, width // 4))
    fixed = dw(sw_plain) + 1 + dw(icon) + 1 + dw(label) + 1
    id_budget = min(id_budget, max(1, width - fixed - 1))
    sid = trunc(_text(cell.session_id) or "-", id_budget)

    used = dw(sw_plain) + 1 + dw(sid) + 1 + dw(icon) + 1 + dw(label)
    rest = width - used - 1
    out = (sw_out + " " + _seg(sid, "text.strong", lv) + " "
           + _seg(icon, role, lv) + " " + _seg(label, role, lv))
    if rest > 0:
        summary = trunc(_text(cell.summary) or t(NO_EVENT_KEY), rest)
        out += " " + _seg(summary, "text.dim", lv)
    return _pad(out, width)


def _render_list(cells, width: int, lv: str, blocks_ok: bool, selected: int):
    """列表模式：一个会话一行（窄终端降级，绝不出现半格卡片）。"""
    lines, widths = [], []
    for idx, cell in enumerate(cells):
        line = _list_line(cell, width, lv, blocks_ok)
        if idx == selected:
            line = _select((line,), _state_of(cell.state), lv)[0]
        lines.append(line)
        widths.append(dw(line))
    return lines, widths


def render_grid(sessions: Iterable, *, width: Optional[int] = 80,
                selected: int = -1, level: Optional[str] = None,
                env: Optional[dict] = None,
                encoding: Optional[str] = None) -> GridFrame:
    """把会话列表渲染成网格帧。

    参数
    ----
    sessions : ``SessionCell`` / dict（``session_id``|``id``, ``state``,
               ``summary``）/ 带同名属性的对象。
    width    : 目标总列数（显示宽度口径，不是字节数）。
    selected : 选中项下标；越界或负数表示无选中。
    level    : 前景色档 ``none``/``16``/``256``/``truecolor``；``None`` 时读
               ``ui_spec.level()``（即尊重 ``XLLY_CLI_COLOR`` / ``NO_COLOR``）。
               显式传入可让本函数在测试里完全确定，不依赖真实终端。
    env / encoding : 透传给 ``gfx.detect`` 的能力探测输入。只影响半块字形
               是否可用与证据记录，不影响前景色档。
    """
    cells = [_coerce(item) for item in sessions]
    total = max(1, int(width or 80))
    lv = level or U.level()
    cap = detect(env, encoding=encoding)
    blocks_ok = bool(cap.unicode_blocks)

    if total < CARD_MIN_WIDTH:
        lines, widths = _render_list(cells, total, lv, blocks_ok, selected)
        mode, per_row, card_w = "list", 1, total
    else:
        per_row, card_w = _layout(total)
        lines, widths = _render_cards(cells, per_row, card_w, total, lv,
                                      blocks_ok, selected)
        mode = "grid"

    if not cells:
        line = _pad(U.style(t(EMPTY_KEY), "text.dim", lv=lv), total)
        lines, widths = [line], [dw(line)]

    return GridFrame(
        lines=tuple(lines),
        widths=tuple(widths),
        mode=mode,
        per_row=per_row,
        card_width=card_w,
        level=lv,
        evidence=tuple(cap.evidence),
        selected=selected,
        cells=len(cells),
    )
