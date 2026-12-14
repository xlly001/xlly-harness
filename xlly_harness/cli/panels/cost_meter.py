# -*- coding: utf-8 -*-
"""实时花费仪表（R136.101 / 2026-11-10）。

只做三件事，且都必须是**可信**的：
  1. 今日已花费；
  2. 剩余额度（日预算口径，与 `cost.check_budget` / `cost.daily_gate` 同源）；
  3. 按当前速度的预计耗尽时间。

三条硬语义（本模块存在的理由）
------------------------------
1. **「未测」≠「0」**：拿不到单价/花费/速度时返回 ``None`` 并渲染成「未测」，
   绝不补 0。``0.0`` 是"测到了，就是零"（例如 ollama 免费模型、今日还没花钱），
   两者必须占用各自的展示位，且靠**文本**区分，不靠颜色暗示。
2. **额度 0 = 不限**：``daily_limit <= 0`` 表示不限额，剩余额度显示「不限」，
   绝不会画成「余额耗尽」。额度耗尽是 `spent >= limit` 且 `limit > 0`。
3. **纯函数**：``render_panel(snapshot)`` 只把状态变成文本行，不 print、
   不碰终端、不读盘；取数在 ``build_snapshot``，两者可分别测试。

渲染宽度
--------
每行显示宽度严格等于 ``width``（按 `cli.widths` 的 CJK 宽度算），中文/
日文/俄文切换都不会把边框撑歪；标签列最多占一半宽，超宽按显示宽度截断。

i18n
----
本模块不写任何用户可见字面量，全部经 ``t()``。词条 key 清单见
``I18N_KEYS``（31 条），语种块由调用方合并进 `xlly_harness.i18n`；
合并前 ``t()`` 会原样返回 key —— 这是既有的"缺 key 显式告警"行为，
不会被本模块吞掉。

用法::

    from xlly_harness.cli.panels.cost_meter import build_snapshot, render_panel

    snap = build_snapshot(burn_per_hour=0.05)
    for line in render_panel(snap, width=56):
        print(line)

零第三方依赖；仅用标准库与包内纯展示模块。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from ...i18n import t as _i18n_t
from ..ui_spec import paint
from ..widths import dw, pad, trunc

__all__ = [
    "CostSnapshot",
    "STATE_UNMEASURED",
    "STATE_UNLIMITED",
    "STATE_OK",
    "STATE_EXHAUSTED",
    "STATE_NO_BURN",
    "I18N_KEYS",
    "build_snapshot",
    "quota_state",
    "remaining_usd",
    "eta_state",
    "eta_hours",
    "burn_rate",
    "render_gauge",
    "render_panel",
    "render_panel_colored",
]

# ═══════════════════════════════════════════════════════
# 一、状态词表（渲染与测试共用同一套常量）
# ═══════════════════════════════════════════════════════
STATE_UNMEASURED = "unmeasured"   # 未测：没有数据，不是 0
STATE_UNLIMITED = "unlimited"     # 不限：额度 <= 0
STATE_OK = "ok"                   # 有额度、有数据
STATE_EXHAUSTED = "exhausted"     # 已用尽（或超出）
STATE_NO_BURN = "no_burn"         # 速度为 0，不会耗尽

#: 本模块用到的全部 i18n key（语种块按此清单合并；测试据此查缺口）。
I18N_KEYS: Tuple[str, ...] = (
    "costmeter.title",
    "costmeter.label.spent_today",
    "costmeter.label.remaining",
    "costmeter.label.usage",
    "costmeter.label.burn",
    "costmeter.label.eta",
    "costmeter.label.price_header",
    "costmeter.label.price_hit",
    "costmeter.label.price_miss",
    "costmeter.label.price_out",
    "costmeter.label.pricing",
    "costmeter.value.unmeasured",
    "costmeter.value.unlimited",
    "costmeter.value.exhausted",
    "costmeter.value.exhausted_over",
    "costmeter.value.no_burn",
    "costmeter.value.eta_not_applicable",
    "costmeter.value.remaining_of",
    "costmeter.value.percent",
    "costmeter.value.per_hour",
    "costmeter.eta.minutes",
    "costmeter.eta.hours_minutes",
    "costmeter.eta.days_hours",
    "costmeter.tier.exact",
    "costmeter.tier.approx",
    "costmeter.tier.free",
    "costmeter.tier.unknown",
    "costmeter.price.unit",
    "costmeter.note.unmeasured",
    "costmeter.note.unlimited",
    "costmeter.hint.close",
)

#: tier -> i18n key（`cost.pricing_status` 的四种口径）。
_TIER_KEYS = {
    "exact": "costmeter.tier.exact",
    "approx": "costmeter.tier.approx",
    "free": "costmeter.tier.free",
    "unknown": "costmeter.tier.unknown",
}

#: 币种符号；未知币种不猜符号，只把代码缀在前面。
_MONEY_SYMBOL = {
    "USD": "$", "CNY": "¥", "RMB": "¥", "EUR": "€",
    "GBP": "£", "JPY": "¥",
}

#: 面板最小宽度（边框 2 + 空格 2 + 标签列 + 值列）。
_MIN_WIDTH = 34
_GAUGE_W = 10


def _num(value) -> Optional[float]:
    """宽松转 float：None / 非数字 / NaN / inf 一律视为「未测」（None）。"""
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(out):
        return None
    return out


def _t(tr, key, **kw) -> str:
    """取词条；翻译器异常不吞成空串，退回 key 本身（与 i18n 口径一致）。"""
    try:
        return tr(key, **kw)
    except Exception:                                        # noqa: BLE001
        return key


def _resolver(tr) -> Callable[..., str]:
    return tr if callable(tr) else _i18n_t


# ═══════════════════════════════════════════════════════
# 二、状态快照
# ═══════════════════════════════════════════════════════
@dataclass(frozen=True)
class CostSnapshot:
    """仪表的一次读数；``None`` 一律表示「未测」，``0.0`` 表示「测到了零」。

    价格维度同理：``price_hit is None`` 是未测，``price_hit == 0.0`` 是免费。
    """

    spent_today: Optional[float] = None
    daily_limit: Optional[float] = None
    burn_per_hour: Optional[float] = None
    price_hit: Optional[float] = None
    price_miss: Optional[float] = None
    price_out: Optional[float] = None
    model: str = ""
    tier: str = "unknown"
    priced: bool = False
    currency: str = "USD"

    def __post_init__(self):
        for name in ("spent_today", "daily_limit", "burn_per_hour",
                     "price_hit", "price_miss", "price_out"):
            object.__setattr__(self, name, _num(getattr(self, name)))
        cur = str(self.currency or "USD").upper()
        object.__setattr__(self, "currency", cur)
        object.__setattr__(self, "model", str(self.model or ""))
        tier = str(self.tier or "unknown").lower()
        if tier not in _TIER_KEYS:
            tier = "unknown"
        object.__setattr__(self, "tier", tier)


def quota_state(snap: CostSnapshot) -> str:
    """额度状态：未测 / 不限 / 正常 / 已用尽。

    判定顺序是刻意的：``limit <= 0`` **先于**「花费缺失」判断 —— 额度为 0
    时「不限」是无条件的，不应因为花费未测就退化成「未测」。
    """
    limit = snap.daily_limit
    if limit is None:
        return STATE_UNMEASURED
    if limit <= 0:
        return STATE_UNLIMITED
    spent = snap.spent_today
    if spent is None:
        return STATE_UNMEASURED
    return STATE_EXHAUSTED if spent >= limit else STATE_OK


def remaining_usd(snap: CostSnapshot) -> Optional[float]:
    """剩余额度（USD）；未测/不限/耗尽之外的正常态才返回正数。"""
    if quota_state(snap) != STATE_OK:
        return None
    return float(snap.daily_limit) - float(snap.spent_today)


def eta_hours(snap: CostSnapshot) -> Optional[float]:
    """预计耗尽小时数；只有「正常 + 有正速度」才返回数值。"""
    if eta_state(snap) != STATE_OK:
        return 0.0 if quota_state(snap) == STATE_EXHAUSTED else None
    return max(0.0, float(remaining_usd(snap)) / float(snap.burn_per_hour))


def eta_state(snap: CostSnapshot) -> str:
    """预计耗尽的状态：未测 / 不限 / 已用尽 / 速度为 0 / 可估算。"""
    q = quota_state(snap)
    if q != STATE_OK:
        return q
    burn = snap.burn_per_hour
    if burn is None:
        return STATE_UNMEASURED
    if burn <= 0:
        return STATE_NO_BURN
    return STATE_OK


def burn_rate(samples: Optional[Iterable[Sequence[float]]]) -> Optional[float]:
    """由 ``(epoch秒, 累计花费USD)`` 样本估当前速度（USD/小时）。

    少于 2 个有效样本、时间不前进、或账本回滚（跨天重置）时返回 ``None``
    （未测）—— 这三种情况都推不出速度，补 0 会把"不知道"说成"不花钱"。
    """
    pts = []
    for item in samples or ():
        try:
            ts, usd = item[0], item[1]
        except (TypeError, IndexError):
            continue
        ts_n, usd_n = _num(ts), _num(usd)
        if ts_n is None or usd_n is None:
            continue
        pts.append((ts_n, usd_n))
    if len(pts) < 2:
        return None
    pts.sort()
    t0, v0 = pts[0]
    t1, v1 = pts[-1]
    if t1 - t0 <= 0 or v1 < v0:
        return None
    return (v1 - v0) / ((t1 - t0) / 3600.0)


def build_snapshot(cfg=None, model=None, burn_per_hour=None,
                   samples=None) -> CostSnapshot:
    """从现有 `cost` 模块取数；取不到的维度保持 ``None``（未测），不补 0。

    额度口径刻意用 ``cost.daily_gate``（= `check_budget`）：那里 ``limit <= 0``
    就是"未设/不限"，而 ``budget_limits`` 会把 0 兜底成 1.0，用它会把
    「不限」误显示成「$1 上限」，正好踩中本模块要避免的语义错误。
    """
    spent = None
    limit = None
    tier = "unknown"
    prices: Tuple[Optional[float], Optional[float], Optional[float]] = (
        None, None, None)
    priced = False
    try:
        from ... import cost as _cost
        limit, spent = _cost.daily_gate(cfg)
        if model is None:
            try:
                from ... import config as _config
                model = getattr(_config, "MODEL", "") or ""
            except Exception:                                # noqa: BLE001
                model = ""
        status = _cost.pricing_status(model)
        tier = str(status.get("tier") or "unknown").lower()
        priced = bool(status.get("priced"))
        if tier != "unknown":
            # unknown 时 _price_for 返回的是 0.0 占位，不是真单价：
            # 这里必须转成 None，否则「未测」会被渲染成「$0.0000」。
            prices = (_num(status.get("hit")), _num(status.get("miss")),
                      _num(status.get("out")))
    except Exception:                                        # noqa: BLE001
        pass
    if burn_per_hour is None and samples:
        burn_per_hour = burn_rate(samples)
    return CostSnapshot(
        spent_today=spent,
        daily_limit=limit,
        burn_per_hour=burn_per_hour,
        price_hit=prices[0],
        price_miss=prices[1],
        price_out=prices[2],
        model=str(model or ""),
        tier=tier,
        priced=priced,
    )


# ═══════════════════════════════════════════════════════
# 三、值格式化
# ═══════════════════════════════════════════════════════
def _money(value: Optional[float], currency: str) -> Optional[str]:
    """金额文本；``None`` 保持 ``None``，让调用方渲染「未测」而不是 $0。"""
    if value is None:
        return None
    symbol = _MONEY_SYMBOL.get(str(currency or "USD").upper(), "")
    if symbol:
        return "%s%.4f" % (symbol, value)
    return "%.4f %s" % (value, str(currency or "USD").upper())


def _unit_price(value: Optional[float], cur: str, tr) -> str:
    if value is None:
        return _t(tr, "costmeter.value.unmeasured")
    return _money(value, cur) or _t(tr, "costmeter.value.unmeasured")


def _duration(hours: float, tr) -> str:
    """小时 -> 本地化时长；统一四舍五入到分钟，避免 "1h 60m"。"""
    total_min = max(1, int(round(hours * 60.0)))
    if total_min < 60:
        return _t(tr, "costmeter.eta.minutes", m=total_min)
    h, m = divmod(total_min, 60)
    if h < 24:
        return _t(tr, "costmeter.eta.hours_minutes", h=h, m=m)
    d, h = divmod(h, 24)
    return _t(tr, "costmeter.eta.days_hours", d=d, h=h)


def _center(text: str, width: int) -> str:
    return pad(trunc(text, width), width, "center")


def render_gauge(snap: CostSnapshot, width: int = _GAUGE_W,
                 tr=None) -> str:
    """额度条。

    · 未测 → ``[ 未测 ]``（文字占位，不是 0% 的空条）；
    · 不限 → ``[ 不限 ]``（与「耗尽」在全满条之外还有文字差异）；
    · 正常/耗尽 → ``█``/``░`` 条 + 百分比，耗尽时百分比为 ``>100``/``100``。
    """
    tr = _resolver(tr)
    w = max(4, int(width))
    state = quota_state(snap)
    if state == STATE_UNMEASURED:
        return "[" + _center(_t(tr, "costmeter.value.unmeasured"), w) + "]"
    if state == STATE_UNLIMITED:
        return "[" + _center(_t(tr, "costmeter.value.unlimited"), w) + "]"
    limit = float(snap.daily_limit)
    ratio = float(snap.spent_today) / limit if limit > 0 else 1.0
    filled = max(0, min(w, int(round(w * ratio))))
    bar = "█" * filled + "░" * (w - filled)
    if state == STATE_EXHAUSTED and ratio > 1.0:
        pct = _t(tr, "costmeter.value.percent", pct=">100")
    else:
        pct = _t(tr, "costmeter.value.percent",
                 pct=int(round(max(0.0, ratio) * 100.0)))
    return bar + " " + pct


def _tier_text(snap: CostSnapshot, tr) -> str:
    key = _TIER_KEYS.get(snap.tier, "costmeter.tier.unknown")
    if snap.tier == "approx":
        return _t(tr, key, model=snap.model or "?")
    return _t(tr, key)


# ═══════════════════════════════════════════════════════
# 四、渲染（纯函数：快照 -> 文本行）
# ═══════════════════════════════════════════════════════
def _cells(snap: CostSnapshot, tr) -> List[Tuple[str, str, str, str]]:
    """内部行模型：``(类型, 标签, 值, 角色)``；类型 ``row`` / ``sep``。"""
    cur = snap.currency
    q = quota_state(snap)
    unmeasured = _t(tr, "costmeter.value.unmeasured")

    spent = _money(snap.spent_today, cur) or unmeasured
    spent_role = "text" if snap.spent_today is not None else "text.faint"

    if q == STATE_UNMEASURED:
        rem, rem_role = unmeasured, "text.faint"
    elif q == STATE_UNLIMITED:
        rem, rem_role = _t(tr, "costmeter.value.unlimited"), "info"
    elif q == STATE_EXHAUSTED:
        over = max(0.0, float(snap.spent_today) - float(snap.daily_limit))
        if over > 0:
            rem = _t(tr, "costmeter.value.exhausted_over",
                     over=_money(over, cur))
        else:
            rem = _t(tr, "costmeter.value.exhausted")
        rem_role = "error"
    else:
        left = float(snap.daily_limit) - float(snap.spent_today)
        rem = _t(tr, "costmeter.value.remaining_of",
                 left=_money(left, cur), total=_money(snap.daily_limit, cur))
        rem_role = "text"

    if snap.burn_per_hour is None:
        burn, burn_role = unmeasured, "text.faint"
    else:
        burn = _t(tr, "costmeter.value.per_hour",
                  amount=_money(snap.burn_per_hour, cur))
        burn_role = "text" if snap.burn_per_hour > 0 else "text.dim"

    es = eta_state(snap)
    if es == STATE_UNMEASURED:
        eta, eta_role = unmeasured, "text.faint"
    elif es == STATE_UNLIMITED:
        eta = _t(tr, "costmeter.value.eta_not_applicable")
        eta_role = "info"
    elif es == STATE_EXHAUSTED:
        eta = _t(tr, "costmeter.value.exhausted")
        eta_role = "error"
    elif es == STATE_NO_BURN:
        eta = _t(tr, "costmeter.value.no_burn")
        eta_role = "text.dim"
    else:
        hours = eta_hours(snap) or 0.0
        eta = _duration(hours, tr)
        eta_role = "warn" if hours < 1.0 else "text"

    rows: List[Tuple[str, str, str, str]] = [
        ("row", _t(tr, "costmeter.label.spent_today"), spent, spent_role),
        ("row", _t(tr, "costmeter.label.remaining"), rem, rem_role),
        ("row", _t(tr, "costmeter.label.usage"),
         render_gauge(snap, _GAUGE_W, tr), rem_role),
        ("row", _t(tr, "costmeter.label.burn"), burn, burn_role),
        ("row", _t(tr, "costmeter.label.eta"), eta, eta_role),
        ("sep", _t(tr, "costmeter.label.price_header",
                   unit=_t(tr, "costmeter.price.unit")), "", "table.header"),
        ("row", _t(tr, "costmeter.label.price_hit"),
         _unit_price(snap.price_hit, cur, tr),
         "text" if snap.price_hit is not None else "text.faint"),
        ("row", _t(tr, "costmeter.label.price_miss"),
         _unit_price(snap.price_miss, cur, tr),
         "text" if snap.price_miss is not None else "text.faint"),
        ("row", _t(tr, "costmeter.label.price_out"),
         _unit_price(snap.price_out, cur, tr),
         "text" if snap.price_out is not None else "text.faint"),
        ("row", _t(tr, "costmeter.label.pricing"), _tier_text(snap, tr),
         "text.dim" if snap.tier != "unknown" else "text.faint"),
        ("sep", "", "", "table.border"),
        ("row", _t(tr, "costmeter.note.unmeasured"), "", "text.faint"),
    ]
    if q == STATE_UNLIMITED:
        rows.append(("row", _t(tr, "costmeter.note.unlimited"), "",
                     "text.faint"))
    rows.append(("row", _t(tr, "costmeter.hint.close"), "", "text.faint"))
    return rows


def _line_top(title: str, width: int, paint_fn) -> str:
    inner = width - 2
    text = " " + title + " " if title else ""
    if dw(text) > inner - 2:
        text = " " + trunc(title, max(1, inner - 4)) + " "
    fill = max(0, inner - 1 - dw(text))
    line = "╭─" + text + "─" * fill + "╮"
    return paint_fn(line, "table.border") if paint_fn else line


def _line_sep(label: str, width: int, paint_fn, role: str) -> str:
    inner = width - 2
    text = " " + label + " " if label else ""
    if dw(text) > inner - 2:
        text = " " + trunc(label, max(1, inner - 4)) + " "
    fill = max(0, inner - 1 - dw(text))
    line = "├─" + text + "─" * fill + "┤"
    if paint_fn:
        body = paint_fn(text, role) if text else ""
        line = (paint_fn("├─", "table.border") + body
                + paint_fn("─" * fill + "┤", "table.border"))
    return line


def _line_row(label: str, value: str, width: int, lw: int, vw: int,
              role: str, paint_fn) -> str:
    lab = pad(trunc(label, lw), lw)
    val = pad(trunc(value, vw), vw)
    if paint_fn:
        return (paint_fn("│", "table.border") + " "
                + paint_fn(lab, "text.dim") + " "
                + paint_fn(val, role) + " "
                + paint_fn("│", "table.border"))
    return "│ " + lab + " " + val + " │"


def _line_note(text: str, width: int, paint_fn) -> str:
    inner = width - 2
    body = pad(trunc(text, max(1, inner - 2)), max(1, inner - 2))
    if paint_fn:
        return (paint_fn("│", "table.border") + " "
                + paint_fn(body, "text.faint") + " "
                + paint_fn("│", "table.border"))
    return "│ " + body + " │"


def _render(snap: CostSnapshot, width: int, tr, paint_fn) -> List[str]:
    tr = _resolver(tr)
    width = max(_MIN_WIDTH, int(width or 56))
    cells = _cells(snap, tr)
    labels = [c[1] for c in cells
              if c[0] == "row" and c[1] and c[2]]
    lw = min(max([dw(x) for x in labels] or [6]), max(8, (width - 5) // 2))
    vw = width - lw - 5

    out = [_line_top(_t(tr, "costmeter.title"), width, paint_fn)]
    for kind, label, value, role in cells:
        if kind == "sep":
            out.append(_line_sep(label, width, paint_fn, role))
        elif value:
            out.append(_line_row(label, value, width, lw, vw, role, paint_fn))
        else:
            out.append(_line_note(label, width, paint_fn))
    out.append(_line_bottom(width, paint_fn))
    return out


def _line_bottom(width: int, paint_fn) -> str:
    line = "╰" + "─" * (width - 2) + "╯"
    return paint_fn(line, "table.border") if paint_fn else line


def render_panel(snap: CostSnapshot, width: int = 56,
                 tr=None) -> List[str]:
    """纯文本帧（无 ANSI）：每行显示宽度 == ``width``。"""
    return _render(snap, width, tr, None)


def render_panel_colored(snap: CostSnapshot, width: int = 56,
                         tr=None) -> List[str]:
    """同 ``render_panel``，但按 `ui_spec` 角色上色；文字内容完全一致。"""
    return _render(snap, width, tr, paint)
