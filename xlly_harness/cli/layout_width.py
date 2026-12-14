# -*- coding: utf-8 -*-
"""终端列宽分配 · 唯一算法（纯标准库，状态 -> 宽度）。

为什么要有这个模块
------------------
会话网格、DAG 图、表格、进度条此前各算各的列宽：同一份内容在 40 / 80 / 120
列下换一种布局，CJK 一进来就右边界参差，超宽时有的截断有的撑破终端。本模块
只回答两个问题，且只回答一次：

  · ``allocate(total, columns)`` —— 给定可用列数，每列各占多少；
  · ``fit(text, width)``         —— 给定预算列数，这段文本能留多少。

终端宽度的**探测**不在这里：调用方拿到 ``shutil.get_terminal_size`` 的结果后
传进来。本模块不自己探终端（也因此在测试里完全确定，不依赖真实 TTY）。

宽度口径（与终端一致）
----------------------
  · ``unicodedata.east_asian_width(ch) in ("W", "F")`` -> 2 列（CJK、全角）；
  · 组合字符 / 零宽格式符（Unicode 类别 ``Mn`` / ``Me`` / ``Cf``）与
    ``U+200B`` -> 0 列；
  · 其余 -> 1 列；
  · ANSI / OSC / APC / DCS 等转义序列 -> 0 列，边界判定委托
    ``cli.widths.seq_end``（全仓唯一的序列边界事实源，见其模块注释）。

注意与本项目 ``cli.widths.dw`` 的**有意差异**：``dw`` 把孤立 ZWSP 记为 1、
把分解谚文逐码点累加；本模块按任务口径把 ``Cf`` / ``U+200B`` 记 0。两者服务
的对象不同（``dw`` 是历史渲染快照的兼容口径，本模块是布局预算），不互相
替代，也不要在调用方之间混用后再比较总宽。

分配算法（可逐条复算）
----------------------
1. ``total`` 为 ``None`` 或 ``<= 0``：不猜默认宽（尤其不把未知宽当 64/80），
   返回 ``widths=None`` + ``reason_code``，由调用方决定是重试探测还是降级。
2. ``total < sum(min_width)``：拒绝布局，返回 ``required`` 与 ``available``
   两个数，调用方据此提示「至少需要多少列」。
3. 先按 ``min_width`` 保底。
4. 余额按 ``flex`` 权重分配：每列份额 = 余额 x flex / 权重和，**向下取整**，
   再把剩下的整数列按「小数部分大者优先、相同则声明顺序优先」逐个补齐。
   全程不用 ``round()``——``round`` 会让总和漂移，而本模块的硬不变量是
   ``sum(widths) <= total``。
5. 达到 ``max_width`` 的列退出分配，余额在同一轮/下一轮继续分给还有空间的
   列；所有列都封顶后余额不再硬塞，如实放进 ``leftover``。

不变量
------
  · ``sum(result.widths) + result.leftover == total``（成功时）；
  · ``min_width <= width_i <= max_width``（``max_width`` 生效时）；
  · 同输入同输出（无随机、无时间、无环境读取）。

国际化
------
错误与提示只走 key，代码里不写死任何一种语言的句子：

  · ``tui.layout.error.width_unknown``       —— 未探测到宽度；
  · ``tui.layout.error.width_nonpositive``   —— 宽度非正数；
  · ``tui.layout.error.too_narrow``          —— 比所有最小宽之和还窄；
  · ``tui.layout.note.leftover``             —— 全部封顶后仍有余额。

10 语种词条块由 i18n owner 合并；合并前 ``t()`` 原样返回 key，界面不会崩。

红线：零第三方依赖；模块内不 print、不读写盘、不探测终端、不判断操作系统。
"""
from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple

from ..i18n import t
from .widths import cluster_end, cw, seq_end

__all__ = [
    "Column",
    "ELLIPSIS",
    "I18N_KEYS",
    "KEY_LEFTOVER",
    "KEY_TOO_NARROW",
    "KEY_WIDTH_NONPOSITIVE",
    "KEY_WIDTH_UNKNOWN",
    "LayoutResult",
    "REASON_TOO_NARROW",
    "REASON_WIDTH_NONPOSITIVE",
    "REASON_WIDTH_UNKNOWN",
    "allocate",
    "char_width",
    "display_width",
    "fit",
]

#: 截断省略标记（本身按 1 列计；CJK 放不下时整字丢弃，绝不切半个）。
ELLIPSIS = "…"

#: 零宽类别：非间距组合（Mn）、包围组合（Me）、格式符（Cf）。
_ZERO_CATS = ("Mn", "Me", "Cf")

#: 显式零宽的码点（``U+200B`` 的类别是 Zs，不在 ``_ZERO_CATS`` 里）。
_ZERO_CODEPOINTS = (0x200B,)

# ── i18n key（新增词条，交付给 i18n owner 合并） ──────────────────────
KEY_WIDTH_UNKNOWN = "tui.layout.error.width_unknown"
KEY_WIDTH_NONPOSITIVE = "tui.layout.error.width_nonpositive"
KEY_TOO_NARROW = "tui.layout.error.too_narrow"
KEY_LEFTOVER = "tui.layout.note.leftover"

#: 本模块**新增**的全部 i18n key（顺序即交付顺序）。
I18N_KEYS = (
    KEY_WIDTH_UNKNOWN,
    KEY_WIDTH_NONPOSITIVE,
    KEY_TOO_NARROW,
    KEY_LEFTOVER,
)

# ── 机器可判定的失败原因（界面文案另由 i18n key 提供） ────────────────
REASON_WIDTH_UNKNOWN = "width_unknown"
REASON_WIDTH_NONPOSITIVE = "width_nonpositive"
REASON_TOO_NARROW = "too_narrow"


@dataclass(frozen=True)
class Column:
    """一列的声明。

    ``min_width``  保底列宽（``<0`` 按 0 处理）；
    ``max_width``  封顶列宽（``None`` 表示不封顶；小于 ``min_width`` 时按
                   ``min_width`` 生效，保证保底不被封顶规则吃掉）；
    ``flex``       分配权重（``<=0`` 表示只吃保底、不参与余额分配）；
    ``title``      表头文本，仅供调用方渲染，不参与宽度计算。
    """

    min_width: int = 0
    max_width: Optional[int] = None
    flex: float = 0.0
    title: str = ""


@dataclass(frozen=True)
class LayoutResult:
    """一次分配的结果。

    ``widths``     成功时是每列列宽（``tuple``，长度与输入列数一致）；
                   失败时是 ``None``——**不是**某个编造的默认宽度。
    ``leftover``   成功时未分配的列数（全部封顶或没有可增长列时 > 0）。
    ``reason_code`` 失败原因（``REASON_*`` 常量）；成功时为空串。
    ``message``    面向用户的提示，取自 ``tui.layout.*``；成功且无余额时为空串。
    ``required``   仅 ``too_narrow`` 时给出：所有 ``min_width`` 之和。
    ``available``  已知宽度时给出：调用方传入的 ``total``。
    """

    widths: Optional[Tuple[int, ...]]
    leftover: int = 0
    reason_code: str = ""
    message: str = ""
    required: Optional[int] = None
    available: Optional[int] = None

    @property
    def ok(self) -> bool:
        """是否成功给出了列宽（失败时 ``widths is None``）。"""
        return self.widths is not None


def _as_uint(value, default: int = 0) -> int:
    """把宽度类参数安全转成非负整数（坏值回落 ``default``，不抛异常）。"""
    try:
        num = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return num if num > 0 else 0


def _as_float(value, default: float = 0.0) -> float:
    """把权重安全转成非负浮点（坏值/负数回落 ``default``）。"""
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if num != num:                     # NaN
        return default
    return num if num > 0.0 else default


def _as_total(value) -> Optional[int]:
    """``total`` 归一：``None`` / 不可转 -> ``None``（明确表示「不知道」）。"""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _cap(column: Column) -> Optional[int]:
    """有效封顶：``None`` 继续表示不封顶；否则不得低于 ``min_width``。"""
    if column.max_width is None:
        return None
    return max(_as_uint(column.max_width), _as_uint(column.min_width))


def char_width(ch: str) -> int:
    """单个码点的显示列数（0 / 1 / 2）。

    只处理**一个码点**；ANSI 序列请走 ``display_width`` / ``fit``，它们会
    先用 ``widths.seq_end`` 整段跳过转义。

    [2026-11-10 修] 宽窄判定不再本地查 ``east_asian_width`` / 自建 ``("W","F")``
    集合：W/F 计 2 的判据只有 ``cli.widths.dw`` 一处（``cw`` 即其单码点入口）。
    本模块只保留**零宽策略**（Mn/Me/Cf 与 U+200B 记 0，``dw`` 对 Cf 记 1）——
    那是口径差，不是第二套宽度表。
    """
    if not ch:
        return 0
    if ord(ch) in _ZERO_CODEPOINTS:
        return 0
    if unicodedata.category(ch) in _ZERO_CATS:
        return 0
    return cw(ch)


def display_width(text) -> int:
    """字符串的终端显示宽度（转义序列计 0，CJK 计 2）。"""
    s = "" if text is None else str(text)
    width = 0
    i, n = 0, len(s)
    while i < n:
        end = seq_end(s, i)
        if end is not None and end > i:
            i = end                     # 整段转义：零宽、不参与累计
            continue
        width += char_width(s[i])
        i += 1
    return width


def _grow(widths: List[int], columns: Sequence[Column], budget: int) -> None:
    """把余额按 flex 分配进 ``widths``（原地修改，最多花掉 ``budget``）。

    每轮：在「flex > 0 且未封顶」的列之间按权重求份额 -> 向下取整 ->
    封顶裁剪 -> 用「小数部分大者优先、相同按声明顺序」补余数。封顶挤出的
    余额留给下一轮；没有可增长列时立刻返回，余额由调用方记入 ``leftover``。
    """
    count = len(columns)
    flexes = [_as_float(column.flex) for column in columns]
    caps = [_cap(column) for column in columns]

    while budget > 0:
        active = []
        for i in range(count):
            if flexes[i] <= 0.0:
                continue
            cap = caps[i]
            if cap is None or widths[i] < cap:
                active.append(i)
        if not active:
            return
        total_flex = 0.0
        for i in active:
            total_flex += flexes[i]

        shares = {}
        gains = {}
        for i in active:
            share = budget * flexes[i] / total_flex
            shares[i] = share
            gain = int(math.floor(share))
            cap = caps[i]
            if cap is not None:
                gain = min(gain, cap - widths[i])
            gains[i] = gain

        spent = 0
        for i in active:
            widths[i] += gains[i]
            spent += gains[i]
        budget -= spent

        # 余数补齐：小数部分大者优先；小数部分相同则声明顺序在前者优先。
        order = sorted(active, key=lambda i: (-(shares[i] - math.floor(shares[i])), i))
        for i in order:
            if budget <= 0:
                break
            cap = caps[i]
            if cap is None or widths[i] < cap:
                widths[i] += 1
                budget -= 1


def _refuse(reason: str, key: str, required=None, available=None,
            **kw) -> LayoutResult:
    """构造一个明确的「无法布局」结果（``widths`` 恒为 ``None``）。"""
    return LayoutResult(
        widths=None,
        leftover=0,
        reason_code=reason,
        message=t(key, **kw),
        required=required,
        available=available,
    )


def allocate(total, columns: Iterable[Column]) -> LayoutResult:
    """给定可用列数 ``total`` 与列声明，返回每列实际宽度。

    ``total`` 未知（``None``）或非正数时**不编造默认宽度**，返回
    ``widths=None`` 与对应 ``reason_code``；``total`` 小于所有 ``min_width``
    之和时同样拒绝，并同时给出 ``required`` / ``available``。

    成功时保证 ``sum(widths) + leftover == total``；没有可增长列或全部封顶
    后剩下的列数进 ``leftover``，不会被硬塞给任何一列。
    """
    cols = tuple(columns or ())
    mins = [_as_uint(column.min_width) for column in cols]

    advertised = _as_total(total)
    if advertised is None:
        return _refuse(REASON_WIDTH_UNKNOWN, KEY_WIDTH_UNKNOWN)
    if advertised <= 0:
        return _refuse(
            REASON_WIDTH_NONPOSITIVE, KEY_WIDTH_NONPOSITIVE,
            required=sum(mins), available=advertised, total=advertised,
        )

    required = sum(mins)
    if required > advertised:
        return _refuse(
            REASON_TOO_NARROW, KEY_TOO_NARROW,
            required=required, available=advertised,
        )

    widths = list(mins)
    budget = advertised - required
    if budget > 0:
        _grow(widths, cols, budget)

    used = sum(widths)
    leftover = advertised - used
    message = t(KEY_LEFTOVER, leftover=leftover) if leftover > 0 else ""
    return LayoutResult(
        widths=tuple(widths),
        leftover=leftover,
        message=message,
        available=advertised,
    )


def fit(text, width) -> Tuple[str, int]:
    """按显示宽度截断文本，返回 ``(截断后文本, 实际列宽)``。

    规则：

      · 不超宽：原样返回（含 ANSI 序列），实际宽度即显示宽度；
      · 超宽：预留 1 列给 ``…``，逐**字素簇**累加，遇到放不下的整簇丢弃
        （CJK 不会被切成半个；旗标 / 组合符 / ZWJ 序列也不会被劈开）；
      · 转义序列整段跳过、不计宽；只保留「后面确实有字符被保留」的序列，
        不会把开头色码留在没有正文的位置；
      · ``width <= 0`` 返回 ``("", 0)``。

    省略标记本身也走 ``display_width`` 计量，保证「实际列宽」与返回文本
    的显示宽度严格一致。
    """
    s = "" if text is None else str(text)
    limit = _as_total(width)
    if limit is None or limit <= 0:
        return "", 0
    if display_width(s) <= limit:
        return s, display_width(s)

    budget = limit - display_width(ELLIPSIS)
    if budget < 0:
        return "", 0

    out: List[str] = []
    pending: List[str] = []            # 已读到的零宽序列，等下一个字符落地才输出
    used = 0
    i, n = 0, len(s)
    while i < n:
        end = seq_end(s, i)
        if end is not None and end > i:
            pending.append(s[i:end])
            i = end
            continue
        j = cluster_end(s, i)
        piece = s[i:j]
        step = display_width(piece)
        if used + step > budget:
            break                       # 放不下：整簇丢弃，pending 一并作废
        out.extend(pending)
        pending = []
        out.append(piece)
        used += step
        i = j

    result = "".join(out) + ELLIPSIS
    return result, display_width(result)
