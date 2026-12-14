# -*- coding: utf-8 -*-
"""进度条渲染组件（2026-11-10 新建 · 纯渲染）。

职责边界
--------
本模块**只**把 ``(done, total)`` 变成一行文本：不驱动任务、不注册回调、
不做节流、不读系统时钟、不碰终端。重绘频率由调用方决定；这里两次同参
调用必须逐字节相同（纯函数）。

五态（纯文本即可分辨，不依赖颜色）
----------------------------------
================  ==================================  ====================
状态              条件                                纯文本特征
================  ==================================  ====================
``indeterminate`` ``total is None``                    条内 ``▒`` + 后缀 ``???``
``pending``       ``done == 0`` 且 ``total > 0``       空轨道 + ``0%``
``running``       ``0 < done < total``                 按比例填充 + 百分比
``complete``      ``done == total``                    满条 + ``100%``
``over``          ``done > total``                     满条 + ``100%`` + 超出量
================  ==================================  ====================

每态另有 1 列的**状态标记**（``?`` / ``·`` / ``▸`` / ``✔`` / ``!``），
所以「小到四舍五入都看不出来」的进行中（如 ``2/500`` 取整为 ``0%``）
仍与「未开始」可分辨。标记与文案全部走 i18n，本文件不写死用户可见字面量。

宽度口径
--------
显示宽度一律委托 ``xlly_harness.cli.widths.dw``（来源：`cli/widths.py::dw`，
2026-11-10 起按字素簇计量：CJK / 全角 2 列、组合附标 0 列、ANSI 序列
0 列）。本模块**不自建第二套宽度表**：``█`` / ``░`` / ``▒`` 的
``east_asian_width`` 是 ``A``，按 ``dw`` 口径各计 1 列。

``render*`` 任一入参下**每行显示宽度精确等于 ``width``**：先按标记与后缀的
实际显示宽度（不是 ``len``）算出轨道内宽，剩余列全部交给轨道。窄到放不下
后缀时按「丢标记 → 丢后缀 → 只剩轨道」降级，宽度仍然精确。

百分比
------
``pct = (done * 100) // total``（整除，向下取整）；``done >= total`` 时
**强制 100**（避免 ``0.29 / 0.29`` 这类浮点尾差把满进度算成 99）。
**不使用 ``round()``**：``round(99.5) == 100`` 会把「差一点」伪装成「完成」，
``round(0.4) == 0`` 会把「有进展」伪装成「未开始」。

颜色分离
--------
``render`` / ``render_result`` 只产出纯文本，任何状态下都不含 SGR；
只有 ``render_colored`` 才经 `cli.ui_spec.paint` 上色。无色档
（``NO_COLOR`` / 非 TTY / ``XLLY_CLI_COLOR=none``）下 ``render_colored``
与 ``render`` **逐字节相同**。

结构化错误（不抛裸异常）
------------------------
::

    E_DONE_TYPE / E_TOTAL_TYPE / E_WIDTH_TYPE    类型不对
    E_DONE_NOT_FINITE / E_TOTAL_NOT_FINITE       NaN / inf（total=None 合法）
    E_DONE_NEGATIVE / E_TOTAL_NEGATIVE           负数
    E_WIDTH_NONPOSITIVE                          width <= 0
    E_TOTAL_ZERO                                 total == 0

错误不抛异常，由 ``render_result`` 返回 ``ok=False`` + ``code``；``render``
返回错误文案（文案内含错误码，便于日志检索）。

i18n
----
本模块不写用户可见字面量，全部经 ``t()``；词条 key 清单见 ``I18N_KEYS``
（9 条）。语种块由调用方合并进 `xlly_harness.i18n`；合并前 ``t()`` 返回
key 本身——这是既有的「缺 key 显式告警」行为，本模块不吞。

用法::

    from xlly_harness.cli.panels.progress_bar import render, render_result

    line = render(3, 10, 40)            # '▸[████████████░░░░░░░░░░░░░░░] 30%'
    r = render_result(-1, 10, 40)
    r.ok, r.code                        # (False, 'E_DONE_NEGATIVE')

零第三方依赖；仅标准库与包内纯展示模块。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional

from ...i18n import t as _i18n_t
from ..ui_spec import paint
from ..widths import dw, trunc

__all__ = [
    "RenderResult",
    "STATE_INDETERMINATE",
    "STATE_PENDING",
    "STATE_RUNNING",
    "STATE_COMPLETE",
    "STATE_OVER",
    "STATE_ERROR",
    "E_DONE_TYPE",
    "E_TOTAL_TYPE",
    "E_WIDTH_TYPE",
    "E_DONE_NOT_FINITE",
    "E_TOTAL_NOT_FINITE",
    "E_DONE_NEGATIVE",
    "E_TOTAL_NEGATIVE",
    "E_WIDTH_NONPOSITIVE",
    "E_TOTAL_ZERO",
    "I18N_KEYS",
    "GLYPH_FILL",
    "GLYPH_TRACK",
    "GLYPH_UNKNOWN",
    "percent",
    "state_of",
    "render_result",
    "render",
    "render_colored",
]

# ═══════════════════════════════════════════════════════
# 一、状态词表与错误码（渲染与测试共用同一套常量）
# ═══════════════════════════════════════════════════════
STATE_INDETERMINATE = "indeterminate"   # 总量未知：total is None
STATE_PENDING = "pending"               # 未开始：done == 0 且 total > 0
STATE_RUNNING = "running"               # 进行中：0 < done < total
STATE_COMPLETE = "complete"             # 完成：done == total
STATE_OVER = "over"                     # 超限：done > total
STATE_ERROR = "error"                   # 入参非法（仅出现在 RenderResult）

E_DONE_TYPE = "E_DONE_TYPE"
E_TOTAL_TYPE = "E_TOTAL_TYPE"
E_WIDTH_TYPE = "E_WIDTH_TYPE"
E_DONE_NOT_FINITE = "E_DONE_NOT_FINITE"
E_TOTAL_NOT_FINITE = "E_TOTAL_NOT_FINITE"
E_DONE_NEGATIVE = "E_DONE_NEGATIVE"
E_TOTAL_NEGATIVE = "E_TOTAL_NEGATIVE"
E_WIDTH_NONPOSITIVE = "E_WIDTH_NONPOSITIVE"
E_TOTAL_ZERO = "E_TOTAL_ZERO"

#: 轨道字形。三者 east_asian_width 均为 A，按 `dw` 口径各 1 列。
GLYPH_FILL = "█"
GLYPH_TRACK = "░"
GLYPH_UNKNOWN = "▒"                     # 不确定态纹理：不假装是 0% 的空条

#: 状态 -> 标记词条 key（标记本身也是用户可见文本，同样走 i18n）。
_MARK_KEYS = {
    STATE_INDETERMINATE: "progressbar.mark.unknown",
    STATE_PENDING: "progressbar.mark.pending",
    STATE_RUNNING: "progressbar.mark.running",
    STATE_COMPLETE: "progressbar.mark.complete",
    STATE_OVER: "progressbar.mark.over",
}

#: 状态 -> `ui_spec` 语义色角色（仅 ``render_colored`` 使用）。
_STATE_ROLES = {
    STATE_INDETERMINATE: "text.dim",
    STATE_PENDING: "text.faint",
    STATE_RUNNING: "info",
    STATE_COMPLETE: "ok",
    STATE_OVER: "warn",
    STATE_ERROR: "error",
}

#: 本模块用到的全部 i18n key（语种块按此清单合并；测试据此查缺口）。
I18N_KEYS = (
    "progressbar.mark.unknown",
    "progressbar.mark.pending",
    "progressbar.mark.running",
    "progressbar.mark.complete",
    "progressbar.mark.over",
    "progressbar.value.percent",
    "progressbar.value.over",
    "progressbar.value.unknown",
    "progressbar.error",
)


# ═══════════════════════════════════════════════════════
# 二、结果结构与取词
# ═══════════════════════════════════════════════════════
@dataclass(frozen=True)
class RenderResult:
    """一次渲染的结构化结果。

    ``ok=False`` 时 ``code`` 必非空、``state`` 为 ``"error"``、``text`` 是
    含错误码的文案；``ok=True`` 时 ``code`` 为空串。调用方既可以只看
    ``text``（``render`` 的返回值），也可以按 ``code`` / ``state`` 分流。
    """

    ok: bool
    code: str
    state: str
    text: str


def _t(tr, key, **kw) -> str:
    """取词条；翻译器异常不吞成空串，退回 key 本身（与 i18n 口径一致）。"""
    try:
        return tr(key, **kw)
    except Exception:                                        # noqa: BLE001
        return key


def _resolver(tr) -> Callable[..., str]:
    return tr if callable(tr) else _i18n_t


# ═══════════════════════════════════════════════════════
# 三、入参校验与纯计算
# ═══════════════════════════════════════════════════════
def _validate(done, total, width) -> str:
    """返回错误码；合法返回空串。先判类型，避免比较运算抛裸 TypeError。"""
    if isinstance(done, bool) or not isinstance(done, (int, float)):
        return E_DONE_TYPE
    if total is not None and (isinstance(total, bool)
                              or not isinstance(total, (int, float))):
        return E_TOTAL_TYPE
    if isinstance(width, bool) or not isinstance(width, int):
        return E_WIDTH_TYPE
    if isinstance(done, float) and not math.isfinite(done):
        return E_DONE_NOT_FINITE
    if isinstance(total, float) and not math.isfinite(total):
        return E_TOTAL_NOT_FINITE
    if done < 0:
        return E_DONE_NEGATIVE
    if total is not None and total < 0:
        return E_TOTAL_NEGATIVE
    if width <= 0:
        return E_WIDTH_NONPOSITIVE
    if total == 0:
        return E_TOTAL_ZERO
    return ""


def percent(done, total) -> Optional[int]:
    """完成百分比，**整除向下取整**；``total is None``（或 <= 0）返回 None。

    ``done >= total`` 时强制 100：完成态不能因为浮点尾差显示成 99。
    刻意不用 ``round()``——理由见模块 docstring「百分比」。
    """
    if total is None or total <= 0:
        return None
    if done >= total:
        return 100
    return int((done * 100) // total)


def state_of(done, total) -> str:
    """五态判定（调用前须已通过 ``_validate``，``total == 0`` 是错误不是态）。"""
    if total is None:
        return STATE_INDETERMINATE
    if done > total:
        return STATE_OVER
    if done == total:
        return STATE_COMPLETE
    if done == 0:
        return STATE_PENDING
    return STATE_RUNNING


def _filled(inner: int, done, total) -> int:
    """轨道内应填充的格数；整数口径优先，避免 ``int(ratio * inner)`` 的浮点误差。"""
    if inner <= 0:
        return 0
    if total is None or total <= 0:
        return inner
    if done <= 0:
        return 0
    if done >= total:
        return inner
    return int((inner * done) // total)


def _cells_of(inner: int, done, total, state: str) -> str:
    """轨道内容：不确定态用 ``▒`` 纹理，其余按比例铺 ``█`` / ``░``。"""
    if state == STATE_INDETERMINATE:
        return GLYPH_UNKNOWN * max(0, inner)
    n = _filled(inner, done, total)
    return GLYPH_FILL * n + GLYPH_TRACK * (max(0, inner) - n)


def _count(value):
    """超出量展示：整数值的 float 收成 int（3.0 -> 3），其余原样。"""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _suffix(tr, state: str, pct: Optional[int], over) -> str:
    """后缀文本：百分比 / 不确定标记 / 百分比 + 超出量。"""
    if state == STATE_INDETERMINATE:
        return _t(tr, "progressbar.value.unknown")
    if state == STATE_OVER:
        return (_t(tr, "progressbar.value.percent", pct=100) + " "
                + _t(tr, "progressbar.value.over", over=_count(over)))
    return _t(tr, "progressbar.value.percent", pct=pct)


# ═══════════════════════════════════════════════════════
# 四、行装配（每行显示宽度精确等于 width）
# ═══════════════════════════════════════════════════════
def _compose(width: int, mark: str, cells, suffix: str) -> str:
    """把标记 / 轨道 / 后缀装进恰好 ``width`` 列；放不下时按级降级。

    降级阶梯（每步都保持宽度精确）：
      1. 标记 + ``[轨道]`` + 空格 + 后缀
      2. 去掉标记
      3. 去掉空格与后缀
      4. 只留 ``[轨道]``
      5. ``width == 1``：只留 1 列状态标记

    第 3/4 步会牺牲「超出数量」的可见性——这是窄宽下的**显式取舍**，
    宽度 20 起后缀必然放得下（最长后缀见测试 t10）。
    """
    mw = dw(mark)
    tail = dw(suffix)

    need = mw + 2 + 1 + tail
    if width >= need:
        return mark + "[" + cells(width - need) + "] " + suffix

    need = 2 + 1 + tail
    if width >= need:
        return "[" + cells(width - need) + "] " + suffix

    need = mw + 2
    if width >= need:
        return mark + "[" + cells(width - need) + "]"

    if width >= 2:
        return "[" + cells(width - 2) + "]"

    return trunc(mark, 1) or GLYPH_TRACK


# ═══════════════════════════════════════════════════════
# 五、对外渲染
# ═══════════════════════════════════════════════════════
def render_result(done, total, width: int, tr=None) -> RenderResult:
    """渲染并返回结构化结果（含错误码）；纯文本，不含任何 SGR 序列。

    :param done: 已完成量，>= 0（int / float）
    :param total: 总量，> 0（int / float）；``None`` 表示总量未知
    :param width: 整行显示宽度（列），> 0
    :param tr: 词条解析器 ``tr(key, **kw)``，默认 `xlly_harness.i18n.t`
    """
    tr = _resolver(tr)
    code = _validate(done, total, width)
    if code:
        return RenderResult(False, code, STATE_ERROR,
                            _t(tr, "progressbar.error", code=code))

    state = state_of(done, total)
    pct = percent(done, total)
    mark = _t(tr, _MARK_KEYS[state])
    suffix = _suffix(tr, state, pct, (done - total) if total is not None else 0)
    text = _compose(int(width), mark,
                    lambda inner: _cells_of(inner, done, total, state), suffix)
    return RenderResult(True, "", state, text)


def render(done, total, width: int, tr=None) -> str:
    """单行进度条（纯文本）；非法入参返回含错误码的文案，不抛异常。"""
    return render_result(done, total, width, tr=tr).text


def render_colored(done, total, width: int, tr=None) -> str:
    """同 ``render``，但按状态语义色上色（文字内容与 ``render`` 完全一致）。

    无色档下 ``paint`` 是恒等函数，因此输出与 ``render`` 逐字节相同。
    """
    result = render_result(done, total, width, tr=tr)
    role = _STATE_ROLES.get(result.state, "error")
    return paint(result.text, role)
