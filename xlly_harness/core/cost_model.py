# -*- coding: utf-8 -*-
"""按量付费成本模型：token × 工具调用 × 实际耗时，三轴独立计价、缺价即未测。

为什么需要这个模块
------------------
按量付费的云主机上，「这件事要花多少钱」必须在**动作发生前**就能回答。
现有 ``core/budget_guard.py`` 负责「已经花了多少 / 到没到上限」（记账 + 拦截），
本模块负责它前面那一步：把一次待执行的估算折算成钱，并给出放行/拒绝判定。
两者职责不重叠：``budget_guard`` 看**累计值**，本模块看**单次估算**。

三轴与单价（每轴独立配置，允许只配其中一轴）
============================================
=============  ==========================  ==============
轴             单价字段                    计价单位
=============  ==========================  ==============
``tokens``     ``token_per_1k_usd``        每 1,000 token
``tool_calls`` ``tool_call_usd``            每次工具调用
``wall_time_s`` ``wall_time_per_s_usd``     每秒墙钟耗时
=============  ==========================  ==============

「只配 token」是合法配置：另外两轴进 ``untested_axes``，总价是**下界**，
不是完整成本。模块不会替调用方假设工具调用或耗时是免费的。

``None`` 与 ``0`` 是两件事（本模块的第一原则）
----------------------------------------------
``None`` = 缺价/缺量 → 该轴**从结果里缺席**，进 ``untested_axes``，并带
一个未测原因代码（``price_missing`` / ``quantity_missing`` /
``price_and_quantity_missing``）。``0`` = 调用方**显式声明**该轴零成本
（本地模型、自带配额、不计费的内部工具），此时该轴出现在 ``per_axis`` 里、
值为 ``0.0``。

两者绝不能互相顶替：把缺价补成 ``0`` 会让下游读成「免费」，``precheck``
于是永远放行——这正是本模块要消灭的假安全感。反过来，把显式的 ``0`` 当成
未测，会让「本地零成本」这种真实配置失去意义。测试对两条路径分别断言。

前置拒绝（``precheck``）为什么 fail-closed
------------------------------------------
``precheck`` 只接受**完整**估算：只要有任一轴未测，判定就是 ``unknown``、
``allowed=False``，哪怕已知部分远低于余额。理由很直白——部分**是下界，
不是花费**；拿下界去比余额，等于「先跑了再算钱」。余额只有在本模块能算出
完整成本时才有比较意义，这是本接口存在的全部意义。

反过来，``unknown`` 不等于 ``reject``：``status`` 三态分开，调用方可以把
「钱不够」和「算不出钱」呈现为两种不同的用户提示（对应不同 i18n 词条），
不要合并成一句「预算不足」。

纯度约定
--------
本模块不读时钟、不读配置、不落盘、不 print：耗时由调用方测量后经
``Estimate`` 传入，单价由调用方经 ``PriceBook`` 传入。同一组输入必然得到
同一组输出，判定可重放、可写进测试与审计记录。

用户可见文本
------------
本模块**不产出任何译文**，只产出稳定 key：``cost.reason.<code>``、
``cost.axis.<axis>``、``cost.untested.<code>``。展示层用
``xlly_harness.i18n.t(key)`` 取词，词条块随交付说明提交（10 个预设语种）。

预算
----
本文件受 ``tests/code_budget_test.py`` 的「单文件 ≤1200 行、单函数 ≤120 行
（``end_lineno - lineno``）」约束，当前远低于上限；新增逻辑请另起函数，
不要靠删除注释或压缩空行腾额度。
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Dict, Optional, Tuple

__all__ = [
    "TOKENS",
    "TOOL_CALLS",
    "WALL_TIME_S",
    "AXES",
    "PRICE_MISSING",
    "QUANTITY_MISSING",
    "PRICE_AND_QUANTITY_MISSING",
    "UNTESTED_REASONS",
    "STATUS_ALLOW",
    "STATUS_REJECT",
    "STATUS_UNKNOWN",
    "STATUSES",
    "REASON_WITHIN_BUDGET",
    "REASON_OVER_BUDGET",
    "REASON_UNTESTED",
    "REASON_CODES",
    "REASON_I18N_PREFIX",
    "AXIS_I18N_PREFIX",
    "UNTESTED_I18N_PREFIX",
    "reason_i18n_key",
    "axis_i18n_key",
    "untested_i18n_key",
    "CostModelError",
    "PriceBook",
    "Estimate",
    "CostBreakdown",
    "Decision",
    "estimate_cost",
    "precheck",
    "CostModel",
    "WORKED_EXAMPLES",
]

# ── 轴 ─────────────────────────────────────────────────────────────
#: 三个计价轴。顺序即 ``per_axis`` / ``untested_axes`` 的固定顺序，不随输入变。
#: 名字与 ``core/budget_config.py`` 的 ``DIMENSIONS`` 前三个保持一致，避免
#: 同一概念两套拼写（本模块不 import 它：成本模型不应依赖预算配置层）。
TOKENS = "tokens"
TOOL_CALLS = "tool_calls"
WALL_TIME_S = "wall_time_s"
AXES: Tuple[str, ...] = (TOKENS, TOOL_CALLS, WALL_TIME_S)

#: 轴 -> ``PriceBook`` 字段名。
_PRICE_FIELDS = {
    TOKENS: "token_per_1k_usd",
    TOOL_CALLS: "tool_call_usd",
    WALL_TIME_S: "wall_time_per_s_usd",
}

#: 轴 -> 计价除数（token 按千计价，其余按个/秒）。
_PRICE_UNITS = {TOKENS: 1000.0, TOOL_CALLS: 1.0, WALL_TIME_S: 1.0}

# ── 未测原因（三态，不合并）────────────────────────────────────────
PRICE_MISSING = "price_missing"
QUANTITY_MISSING = "quantity_missing"
PRICE_AND_QUANTITY_MISSING = "price_and_quantity_missing"
UNTESTED_REASONS: Tuple[str, ...] = (
    PRICE_MISSING,
    QUANTITY_MISSING,
    PRICE_AND_QUANTITY_MISSING,
)

# ── 判定状态 ───────────────────────────────────────────────────────
#: 放行：全部轴已测且总价不超过余额。
STATUS_ALLOW = "allow"
#: 拒绝：全部轴已测但总价超过余额。
STATUS_REJECT = "reject"
#: 无法判定：存在未测轴。``allowed`` 为 False（fail-closed），但不是「钱不够」。
STATUS_UNKNOWN = "unknown"
STATUSES: Tuple[str, ...] = (STATUS_ALLOW, STATUS_REJECT, STATUS_UNKNOWN)

#: 判定原因代码（稳定、可跨设备/跨语种记录；展示层按 key 取词）。
REASON_WITHIN_BUDGET = "within_budget"
REASON_OVER_BUDGET = "over_budget"
REASON_UNTESTED = "untested_axes"
REASON_CODES: Tuple[str, ...] = (
    REASON_WITHIN_BUDGET,
    REASON_OVER_BUDGET,
    REASON_UNTESTED,
)

#: i18n key 前缀：``cost.reason.*`` / ``cost.axis.*`` / ``cost.untested.*``。
REASON_I18N_PREFIX = "cost.reason."
AXIS_I18N_PREFIX = "cost.axis."
UNTESTED_I18N_PREFIX = "cost.untested."


class CostModelError(ValueError):
    """成本模型输入不合法（负数、bool、NaN/Inf、未知轴、未知原因代码……）。"""


# ── 校验 ───────────────────────────────────────────────────────────
def _as_amount(value: Any, field_name: str) -> Optional[float]:
    """数量/单价归一：``None`` 原样返回（= 未测），其余必须非负有限数。

    为什么拒绝 ``bool``：``True`` 是 ``int`` 的子类，``float(True) == 1.0``
    会把一个配置开关静默当成「1 美元/1 次调用」。为什么不把负数夹成 0：
    负单价只可能来自单位写错（比如把「每千 token」写成「每 token」再取负），
    夹成 0 等于把配置错误伪装成「免费」。
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CostModelError("%s 必须是数值或 None，得到 %r" % (field_name, value))
    number = float(value)
    if math.isnan(number):
        raise CostModelError("%s 不允许 NaN" % field_name)
    if math.isinf(number):
        raise CostModelError("%s 不允许无穷大" % field_name)
    if number < 0:
        raise CostModelError("%s 必须是非负数，得到 %r" % (field_name, value))
    return number


def _check_mapping(mapping: Any, field_name: str) -> Mapping:
    """映射入参统一校验；非映射显式报错，不按 `dict()` 猜。"""
    if not isinstance(mapping, Mapping):
        raise CostModelError("%s 必须是映射，得到 %s"
                             % (field_name, type(mapping).__name__))
    unknown = sorted(set(str(k) for k in mapping) - set(AXES))
    if unknown:
        raise CostModelError("%s 含未知轴：%s（可选 %s）"
                             % (field_name, ", ".join(unknown), ", ".join(AXES)))
    return mapping


def _check_axis(axis: Any) -> str:
    if axis not in AXES:
        raise CostModelError("未知轴 %r，只接受 %s" % (axis, list(AXES)))
    return axis


def reason_i18n_key(code: str) -> str:
    """判定原因代码 -> 展示层 i18n key（只给键名，不做翻译）。"""
    if code not in REASON_CODES:
        raise CostModelError("未知判定原因 %r，只接受 %s"
                             % (code, list(REASON_CODES)))
    return REASON_I18N_PREFIX + code


def axis_i18n_key(axis: str) -> str:
    """轴名 -> 展示层 i18n key（轴的中文/英文名字由词条决定）。"""
    return AXIS_I18N_PREFIX + _check_axis(axis)


def untested_i18n_key(code: str) -> str:
    """未测原因代码 -> 展示层 i18n key（'缺价' 与 '缺量' 必须能分开说）。"""
    if code not in UNTESTED_REASONS:
        raise CostModelError("未知未测原因 %r，只接受 %s"
                             % (code, list(UNTESTED_REASONS)))
    return UNTESTED_I18N_PREFIX + code


# ── 单价表 ─────────────────────────────────────────────────────────
@dataclass(frozen=True)
class PriceBook:
    """三轴单价表。每个字段 ``None`` = 该轴缺价（未测），与显式 ``0`` 不同。

    ``0`` 是合法单价（本地模型、内部工具、自有配额），它表示「已确认零成本」，
    会正常参与计价并出现在 ``per_axis`` 里；``None`` 表示「不知道多少钱」，
    该轴从结果里缺席。二者在 JSON 里分别是 ``0.0`` 与 ``null``，下游可区分。
    """

    token_per_1k_usd: Optional[float] = None
    tool_call_usd: Optional[float] = None
    wall_time_per_s_usd: Optional[float] = None

    def __post_init__(self) -> None:
        for axis in AXES:
            name = _PRICE_FIELDS[axis]
            object.__setattr__(self, name, _as_amount(getattr(self, name), name))

    @classmethod
    def from_mapping(cls, mapping: Any) -> "PriceBook":
        """按轴名构造：``{"tokens": 0.003, "tool_calls": 0.01}``；缺省轴即缺价。

        只认三个轴名，不做 ``token`` / ``tokens`` 这类模糊兼容——拼错键必须
        在构造时炸掉，不能悄悄变成「缺价」而让判定退化。
        """
        table = _check_mapping(mapping, "prices")
        return cls(**{_PRICE_FIELDS[a]: table[a] for a in AXES if a in table})

    def price_for(self, axis: str) -> Optional[float]:
        """取某轴单价；``None`` 表示缺价（未测），不是 0。"""
        return getattr(self, _PRICE_FIELDS[_check_axis(axis)])

    def priced_axes(self) -> Tuple[str, ...]:
        """已配置单价的轴（可能为空元组）。"""
        return tuple(a for a in AXES if self.price_for(a) is not None)

    def as_dict(self) -> Dict[str, Optional[float]]:
        """三轴全量导出，缺价保留 ``None``（不要 filter 掉）。"""
        return {a: self.price_for(a) for a in AXES}


# ── 待执行估算 ─────────────────────────────────────────────────────
@dataclass(frozen=True)
class Estimate:
    """动作发生前的三轴估算量。``None`` = 该轴量未知（未测），不是 0。

    耗时轴由调用方测量/预估后传入，本模块不读时钟：这样同一份 ``Estimate``
    在任何设备、任何时间重放都得到同一价格。
    """

    tokens: Optional[float] = None
    tool_calls: Optional[float] = None
    wall_time_s: Optional[float] = None

    def __post_init__(self) -> None:
        for axis in AXES:
            object.__setattr__(self, axis, _as_amount(getattr(self, axis), axis))

    @classmethod
    def from_mapping(cls, mapping: Any) -> "Estimate":
        """按轴名构造估算；未出现的轴即「量未知」。"""
        table = _check_mapping(mapping, "estimate")
        return cls(**{a: table[a] for a in AXES if a in table})

    def quantity_for(self, axis: str) -> Optional[float]:
        """取某轴估算量；``None`` 表示未测。"""
        return getattr(self, _check_axis(axis))

    def measured_axes(self) -> Tuple[str, ...]:
        """已知量的轴（可能为空元组）。"""
        return tuple(a for a in AXES if self.quantity_for(a) is not None)

    def as_dict(self) -> Dict[str, Optional[float]]:
        """三轴全量导出，缺量保留 ``None``。"""
        return {a: self.quantity_for(a) for a in AXES}


# ── 计价结果 ───────────────────────────────────────────────────────
@dataclass(frozen=True)
class CostBreakdown:
    """一次估算的计价结果。

    ``per_axis`` **只含已测轴**：缺价的轴不补 0、不补 ``None``，直接缺席，
    改由 ``untested_axes`` + ``untested_reasons`` 说明原因。这是本模块与
    「四舍五入把所有轴都填上」的写法最本质的区别。

    ``total_usd``：全部轴已测时是完整成本；存在未测轴时是**下界**（只累加
    已测轴）；三轴全未测时为 ``None``（不是 0.0——「一分钱没花」与「算不出来」
    是两件事）。调用方拿它做任何「够不够」的比较前，必须先看 ``complete``。
    """

    per_axis: Mapping[str, float]
    untested_axes: Tuple[str, ...]
    untested_reasons: Mapping[str, str]
    total_usd: Optional[float]

    @property
    def complete(self) -> bool:
        """三轴是否全部已测（只有 True 时 ``total_usd`` 才是完整成本）。"""
        return not self.untested_axes

    def as_dict(self) -> Dict[str, Any]:
        """JSON 友好导出；``None`` 原样保留，供下游区分未测与零。"""
        return {
            "per_axis": dict(self.per_axis),
            "untested_axes": list(self.untested_axes),
            "untested_reasons": dict(self.untested_reasons),
            "total_usd": self.total_usd,
            "complete": self.complete,
        }


def _untested_code(price: Optional[float],
                   quantity: Optional[float]) -> Optional[str]:
    """单轴未测原因：两者都缺时给合并码，不丢任何一侧的信息。"""
    if price is None and quantity is None:
        return PRICE_AND_QUANTITY_MISSING
    if price is None:
        return PRICE_MISSING
    if quantity is None:
        return QUANTITY_MISSING
    return None


def estimate_cost(prices: PriceBook, estimate: Estimate) -> CostBreakdown:
    """把估算折算成钱：已测轴进 ``per_axis``，未测轴进 ``untested_axes``。

    不做四舍五入、不做单位猜测、不做「缺价按 0 处理」。总价用
    ``math.fsum`` 累加，减少多轴相加的浮点误差（仍不保证十进制精确，
    需要精确对账的调用方请把单价与数量都放大成整数再除）。
    """
    if not isinstance(prices, PriceBook):
        raise CostModelError("prices 必须是 PriceBook，得到 %s"
                             % type(prices).__name__)
    if not isinstance(estimate, Estimate):
        raise CostModelError("estimate 必须是 Estimate，得到 %s"
                             % type(estimate).__name__)
    per_axis: Dict[str, float] = {}
    reasons: Dict[str, str] = {}
    for axis in AXES:
        price = prices.price_for(axis)
        quantity = estimate.quantity_for(axis)
        code = _untested_code(price, quantity)
        if code is not None:
            reasons[axis] = code
            continue
        per_axis[axis] = quantity / _PRICE_UNITS[axis] * price  # type: ignore[operator]
    untested = tuple(a for a in AXES if a in reasons)
    total = math.fsum(per_axis.values()) if per_axis else None
    return CostBreakdown(
        per_axis=MappingProxyType(per_axis),
        untested_axes=untested,
        untested_reasons=MappingProxyType(reasons),
        total_usd=total,
    )


# ── 前置判定 ───────────────────────────────────────────────────────
@dataclass(frozen=True)
class Decision:
    """``precheck`` 的判定。``allowed`` 只有 ``allow`` 为真（fail-closed）。

    三态的含义必须分开呈现：

    · ``allow``   全轴已测且总价 ≤ 余额；
    · ``reject``  全轴已测但总价 > 余额（``shortfall_usd`` = 超出部分）；
    · ``unknown`` 存在未测轴，**无法证明**够花（``shortfall_usd`` 为 ``None``）。
    """

    status: str
    reason_code: str
    cost_usd: Optional[float]
    remaining_usd: float
    shortfall_usd: Optional[float]
    untested_axes: Tuple[str, ...]
    per_axis: Mapping[str, float]

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise CostModelError("未知判定状态 %r，只接受 %s"
                                 % (self.status, list(STATUSES)))
        if self.reason_code not in REASON_CODES:
            raise CostModelError("未知判定原因 %r，只接受 %s"
                                 % (self.reason_code, list(REASON_CODES)))

    @property
    def allowed(self) -> bool:
        """是否放行。只有 ``allow`` 为 True；``unknown`` 一律不放行。"""
        return self.status == STATUS_ALLOW

    @property
    def reason_key(self) -> str:
        """展示层 i18n key（``cost.reason.<code>``）。"""
        return reason_i18n_key(self.reason_code)

    def as_dict(self) -> Dict[str, Any]:
        """JSON 友好导出，含 ``allowed`` 与 ``reason_key``。"""
        return {
            "status": self.status,
            "allowed": self.allowed,
            "reason_code": self.reason_code,
            "reason_key": self.reason_key,
            "cost_usd": self.cost_usd,
            "remaining_usd": self.remaining_usd,
            "shortfall_usd": self.shortfall_usd,
            "untested_axes": list(self.untested_axes),
            "per_axis": dict(self.per_axis),
        }


def _as_budget(remaining: Any) -> float:
    """余额：必须是有限非负数。

    不接受 ``inf`` 充当「不设上限」：那样任何未测轴都能靠「反正没上限」放行，
    等于把 fail-closed 掏空。没有上限的调用方不应走 ``precheck``。
    """
    if isinstance(remaining, bool) or not isinstance(remaining, (int, float)):
        raise CostModelError("remaining 必须是数值，得到 %r" % (remaining,))
    budget = float(remaining)
    if math.isnan(budget):
        raise CostModelError("remaining 不允许 NaN")
    if math.isinf(budget):
        raise CostModelError("remaining 必须是有限数；没有上限时不要调用 precheck")
    if budget < 0:
        raise CostModelError("remaining 必须是非负数，得到 %r" % (remaining,))
    return budget


def precheck(prices: PriceBook, estimate: Estimate,
             remaining: float) -> Decision:
    """动作前判定：钱够不够。**先判定，再执行**；不允许「先跑了再算钱」。

    判定顺序（不可调换）：

    1. 有任一未测轴 → ``unknown`` / ``untested_axes``，``allowed=False``。
       已知部分只是下界，拿它比余额会系统性低估花费；
    2. 完整成本 > 余额 → ``reject`` / ``over_budget``，给出 ``shortfall_usd``；
    3. 否则 → ``allow`` / ``within_budget``（恰好等于余额也算够）。

    浮点说明：比较用严格 ``>``，不加容差。给本模型喂 ``0.1`` 这类十进制
    小数的调用方，应自行接受浮点表示误差；用容差「放过」超支属于记账错误。
    """
    budget = _as_budget(remaining)
    cost = estimate_cost(prices, estimate)
    if cost.untested_axes:
        return Decision(
            status=STATUS_UNKNOWN,
            reason_code=REASON_UNTESTED,
            cost_usd=cost.total_usd,
            remaining_usd=budget,
            shortfall_usd=None,
            untested_axes=cost.untested_axes,
            per_axis=cost.per_axis,
        )
    total = cost.total_usd
    if total is None:  # pragma: no cover - complete=True 时 total 必为 float
        raise CostModelError("内部不变量被破坏：complete 但 total_usd 为 None")
    if total > budget:
        return Decision(
            status=STATUS_REJECT,
            reason_code=REASON_OVER_BUDGET,
            cost_usd=total,
            remaining_usd=budget,
            shortfall_usd=total - budget,
            untested_axes=(),
            per_axis=cost.per_axis,
        )
    return Decision(
        status=STATUS_ALLOW,
        reason_code=REASON_WITHIN_BUDGET,
        cost_usd=total,
        remaining_usd=budget,
        shortfall_usd=0.0,
        untested_axes=(),
        per_axis=cost.per_axis,
    )


class CostModel:
    """把单价表与判定绑在一起，调用处就是规格里的 ``precheck(estimate, remaining)``。

        model = CostModel(PriceBook.from_mapping({"tokens": 0.003}))
        decision = model.precheck(Estimate(tokens=12000), remaining=0.05)

    本类不缓存、不加锁、不落盘：``PriceBook`` 本身不可变，实例可跨线程共享。
    """

    __slots__ = ("_prices",)

    def __init__(self, prices: PriceBook) -> None:
        if not isinstance(prices, PriceBook):
            raise CostModelError("prices 必须是 PriceBook，得到 %s"
                                 % type(prices).__name__)
        self._prices = prices

    @property
    def prices(self) -> PriceBook:
        return self._prices

    def quote(self, estimate: Estimate) -> CostBreakdown:
        """只算钱，不做判定（供展示/审计用）。"""
        return estimate_cost(self._prices, estimate)

    def precheck(self, estimate: Estimate, remaining: float) -> Decision:
        """动作前判定（详见模块级 :func:`precheck`）。"""
        return precheck(self._prices, estimate, remaining)


# ── 三个算例（可执行，测试直接对账）────────────────────────────────
#: 每项含输入与**期望输出**；测试用 ``estimate_cost`` / ``precheck`` 复算并
#: 逐字段比对，防止文档算例与实际实现漂移。金额为 float，比对用 1e-12 容差。
WORKED_EXAMPLES: Mapping[str, Mapping[str, Any]] = MappingProxyType({
    # 算例 1：只配 token 单价。量都知道，但另两轴缺价 -> 缺席 + 下界总价。
    "token_only": MappingProxyType({
        "title_key": "cost.example.token_only",
        "prices": {TOKENS: 0.003},
        "estimate": {TOKENS: 12000, TOOL_CALLS: 4, WALL_TIME_S: 30.0},
        "per_axis": {TOKENS: 0.036},
        "total_usd": 0.036,
        "untested_axes": (TOOL_CALLS, WALL_TIME_S),
        "untested_reasons": {TOOL_CALLS: PRICE_MISSING,
                             WALL_TIME_S: PRICE_MISSING},
        # 即使已知部分（0.036）低于余额，缺价轴在就不能证明够花。
        "remaining_usd": 0.05,
        "status": STATUS_UNKNOWN,
        "reason_code": REASON_UNTESTED,
    }),
    # 算例 2：三轴全配。0.036 + 0.04 + 0.015 = 0.091，余额 0.10 放行。
    "all_axes": MappingProxyType({
        "title_key": "cost.example.all_axes",
        "prices": {TOKENS: 0.003, TOOL_CALLS: 0.01, WALL_TIME_S: 0.0005},
        "estimate": {TOKENS: 12000, TOOL_CALLS: 4, WALL_TIME_S: 30.0},
        "per_axis": {TOKENS: 0.036, TOOL_CALLS: 0.04, WALL_TIME_S: 0.015},
        "total_usd": 0.091,
        "untested_axes": (),
        "untested_reasons": {},
        "remaining_usd": 0.10,
        "status": STATUS_ALLOW,
        "reason_code": REASON_WITHIN_BUDGET,
    }),
    # 算例 3：一轴缺价（耗时）。已知 0.076 是下界，不能当成完整成本放行。
    "one_axis_unpriced": MappingProxyType({
        "title_key": "cost.example.one_axis_unpriced",
        "prices": {TOKENS: 0.003, TOOL_CALLS: 0.01},
        "estimate": {TOKENS: 12000, TOOL_CALLS: 4, WALL_TIME_S: 30.0},
        "per_axis": {TOKENS: 0.036, TOOL_CALLS: 0.04},
        "total_usd": 0.076,
        "untested_axes": (WALL_TIME_S,),
        "untested_reasons": {WALL_TIME_S: PRICE_MISSING},
        "remaining_usd": 0.10,
        "status": STATUS_UNKNOWN,
        "reason_code": REASON_UNTESTED,
    }),
})
