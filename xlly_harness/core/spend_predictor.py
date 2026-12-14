# -*- coding: utf-8 -*-
r"""按量付费花费预测：用已发生的用量点预测接下来会花多少，并在会超预算时给熔断建议。

为什么需要这个模块
------------------
常驻 Agent 跑在按量付费的云主机上，最贵的故障不是崩溃，而是「它自己把自己跑欠费」。
``core/budget_guard.py`` 管的是**已经花掉的累计值**（记账 + 拦截），
本模块管它前面那一步：**根据历史用量点外推未来花费**，并回答「该不该现在停」。

本模块纯计算：不读时钟、不读账单、不调云 API、不落盘、不 print。时间戳与金额全部
由调用方传入，同一组输入在任何设备、任何时刻重放都得到同一组输出。

第一条纪律：钱的类型只能是 ``decimal.Decimal``，单位是「分」
--------------------------------------------------------------
金额参数**只接受** ``Decimal``，且必须是「整分」（``1.5`` 分这种不是钱）。
``float``、``int``、``str``、``bool`` 一律在入口报 :class:`MoneyInputError`：

* 拒 ``float``：``0.1 + 0.2 != 0.3``，浮点误差在钱上是事故，不是精度问题；
* 拒 ``int``：``12`` 到底是 12 分还是 12 元无法从类型判断，收了它等于替调用方
  猜单位，猜错一次就是一百倍账单；
* 拒 ``bool``：``True`` 是 ``int`` 的子类，收下它会静默变成 1 分。

正确写法是 ``Decimal("12.34")`` 或 ``Decimal("1234")``（后者即 1234 分）。
本模块内部所有金额运算都在 ``Decimal`` 上做，乘法与求和没有二进制误差。

第二条纪律：预测必须给区间，不许只给单点
------------------------------------------
``lower`` 取窗口内**逐段速率的最小值**，``upper`` 取**最大值**，``typical`` 取
**窗口整体加权均值**（总增量 / 总时长）。三者乘预测时长后各自量化到「分」，
量化方式固定为 :data:`ROUNDING` = ``ROUND_HALF_UP``（见 :func:`_to_cents`）。
只给一个数字的预测在「防欠费」这件事上是危险的：它把「不确定」藏起来了。

第三条纪律：``INSUFFICIENT`` 不是 ``ALLOW``
-------------------------------------------
样本不足（空数据、按点数取窗但只有 1 个点）时，建议是 ``INSUFFICIENT``，
``status`` 明确表示「不知道」，绝不退化成 ``ALLOW``。不知道不能当安全。

第四条纪律：时间戳必须严格递增，乱序不替调用方排序
--------------------------------------------------
入参 ``(ts, amount)`` 按调用方给的顺序检查，出现回拨或重复立即抛
:class:`TimestampOrderError`，错误里带 ``earlier_index`` / ``later_index`` /
两点时间戳，指出是哪两点出的问题。排序后再算等于把「这批数据有问题」这个事实
悄悄抹掉，欠费事故往往就藏在这类「已经帮你修好了」的善意里。

累计用量同样必须单调不减：金额回退视为数据损坏，抛
:class:`AmountOrderError`，而不是当成「退款」继续预测。

窗口口径必须显式选择
--------------------
:class:`Window` 只有两种：``last_points(n)``（最近 N 个点）与
``last_seconds(t)``（最近 t 秒）。没有默认值，调用方必须写明用哪种——两种口径
在采样不均时给出不同的速率，默认任何一种都是替调用方做业务决定。

单点数据：默认 ``INSUFFICIENT``，只有显式声明窗口起点才外推
------------------------------------------------------------
一个数据点只说明「那一刻累计数是 X」，**不说明 X 是在窗口 T 内花的**：
可能是十分钟一点点累积的，也可能是三秒内暴冲的。因此默认口径是：

* 单点 + ``last_points(n)`` → ``INSUFFICIENT``（没有时间跨度）；
* 单点 + ``last_seconds(t)`` → ``INSUFFICIENT``（不知道 amount 是否在 t 内发生）；
* 单点 + ``last_seconds(t)`` + ``origin_declared=True`` → 调用方显式声明
  「该点覆盖的窗口起点就是 ``ts - t``」，此时速率 = ``amount / t``，区间退化
  为一点（``lower == typical == upper``，``degenerate=True``），且
  ``Prediction.basis == "declared_origin"`` 记录假设来源。

``origin_declared`` 默认 ``False``。不声明就外推，是在证据最少的时候给最乐观
结论；``degenerate=True`` 这个标记救不了它——调用方看到 ``ALLOW`` 就会继续跑。

退款与账单修正：默认拒绝，显式 ``allow_decrease`` 才放行
--------------------------------------------------------
累计金额下降在默认口径下仍抛 :class:`AmountOrderError`：它可能是数据损坏，
也可能只是退款。两种情形无法从数值上区分，所以：

* 默认：调用方必须先把退款/抵扣折算掉再喂进来（严格口径）；
* ``allow_decrease=True``：把下降段记录为 :class:`Adjustment`
  （``code="adjustment_seen"``，带两个下标与负的 ``delta``），并**从速率样本中
  剔除该段**——退款不创造负的花费速率，也不该把未来速率稀释成 0。若剔完后
  没有任何非负段，仍返回 ``INSUFFICIENT``。

本模块选择「显式出口」而不是「要求调用方先折算」：收到退款那天，预测器仍要
可用，且 ``adjustments`` 能让审计看见「这段数据被修正过」，不是悄悄消失。

调用方判断路径（写清楚，免得把报错当成故障去修）：检测到金额下降时，先判断是
退款/账单修正还是数据损坏；**无法判断时保持默认严格口径**，宁可让
:class:`AmountOrderError` 冒出来，也不要在错误假设上继续预测。看到报错就随手
打开 ``allow_decrease``，等于把「可能是退款」当成「已确认是退款」。

建议四态
--------
==============  ==================================================
状态            触发条件（``remaining = budget - spent``）
==============  ==================================================
``ALLOW``       ``remaining >= upper``，最坏情况也花不完
``WARN``        ``lower < remaining < upper``，落在预测区间内
``STOP``        已花超 ``budget``，或 ``remaining <= lower``（最好情况也没余量）
``INSUFFICIENT`` 样本不足，无法预测（``prediction`` 为 ``None``）
==============  ==================================================

``STOP`` 有两种成因，话术必须分开：``already_over`` 是「钱已经花掉了」，
``lower_at_or_over_budget`` 是「还没花完，但按最好情况也剩不下」。二者共用
``core.spend_predictor.status.stop`` 这一条标题，细节由
``Advice.detail_key`` 指向 ``core.spend_predictor.stop.already_over`` 或
``core.spend_predictor.stop.predicted_over``，不要把「已发生」写成「将发生」。

预算恰等于下界 → ``STOP``；恰等于上界 → ``ALLOW``；落在两者之间 → ``WARN``，
三种边界各有一条断言。``remaining == lower`` 判 ``STOP`` 定义的是**零容差**：
下界是「最好情况下的花费」，预算等于下界意味着最好情况也只是把预算花到一分
不剩，任何偏差都超支。这不是保守过头，是零余量的定义，不要为了「刚好花完
也算够」改成 ``WARN``。

用户可见文本
------------
本模块不产出译文，只产出稳定 key：标题用
``core.spend_predictor.status.<status>``（4 条），``STOP`` 的细分事实用
``core.spend_predictor.stop.already_over`` / ``stop.predicted_over``（2 条）。
展示层用 ``xlly_harness.i18n.t(key)`` 取词；词条块见文件末尾
:data:`I18N_ENTRIES`（6 条 × 10 个预设语种：zh/en/ja/ko/es/fr/de/ru/pt/zh-TW）。

预算
----
本文件受 ``tests/code_budget_test.py`` 的「单文件 ≤1200 行、单函数 ≤120 行
（``end_lineno - lineno``）」约束。新增逻辑另起函数，不要靠删注释腾额度。

零第三方依赖，纯标准库；不做操作系统特判，也不按平台分支。
"""
from __future__ import annotations

import decimal
from collections.abc import Iterable as IterableABC
from collections.abc import Sequence as SequenceABC
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

__all__ = [
    "WINDOW_COUNT",
    "WINDOW_SECONDS",
    "WINDOW_KINDS",
    "STATUS_ALLOW",
    "STATUS_WARN",
    "STATUS_STOP",
    "STATUS_INSUFFICIENT",
    "STATUSES",
    "REASON_ALREADY_OVER",
    "REASON_UPPER_WITHIN_BUDGET",
    "REASON_INSIDE_BAND",
    "REASON_AT_OR_BELOW_LOWER",
    "REASON_INSUFFICIENT",
    "REASONS",
    "ROUNDING",
    "CENT",
    "STATUS_I18N_PREFIX",
    "STOP_DETAIL_I18N_PREFIX",
    "BASIS_SEGMENTS",
    "BASIS_DECLARED_ORIGIN",
    "ADJUSTMENT_SEEN",
    "SpendPredictorError",
    "MoneyInputError",
    "SampleInputError",
    "TimestampOrderError",
    "AmountOrderError",
    "InsufficientSamplesError",
    "Window",
    "Sample",
    "Adjustment",
    "Prediction",
    "Advice",
    "predict",
    "advise",
    "status_i18n_key",
    "I18N_ENTRIES",
]

# ── 窗口口径 ───────────────────────────────────────────────────────
#: 最近 N 个样本点（按调用方给定的顺序，取尾部）。
WINDOW_COUNT = "count"
#: 最近 T 秒（相对最后一个样本的时间戳，含边界）。
WINDOW_SECONDS = "seconds"
WINDOW_KINDS: Tuple[str, ...] = (WINDOW_COUNT, WINDOW_SECONDS)

# ── 建议四态 ───────────────────────────────────────────────────────
STATUS_ALLOW = "allow"
STATUS_WARN = "warn"
STATUS_STOP = "stop"
STATUS_INSUFFICIENT = "insufficient"
STATUSES: Tuple[str, ...] = (
    STATUS_ALLOW,
    STATUS_WARN,
    STATUS_STOP,
    STATUS_INSUFFICIENT,
)

# ── 判定原因代码（稳定、可断言、可写日志；不是用户文案）────────────
REASON_ALREADY_OVER = "already_over"
REASON_UPPER_WITHIN_BUDGET = "upper_within_budget"
REASON_INSIDE_BAND = "inside_band"
REASON_AT_OR_BELOW_LOWER = "lower_at_or_over_budget"
REASON_INSUFFICIENT = "insufficient_samples"
REASONS: Tuple[str, ...] = (
    REASON_ALREADY_OVER,
    REASON_UPPER_WITHIN_BUDGET,
    REASON_INSIDE_BAND,
    REASON_AT_OR_BELOW_LOWER,
    REASON_INSUFFICIENT,
)

#: 金额量化方式：四舍五入到「分」。不用内置 ``round()``（银行家舍入+浮点语义），
#: 一律走 ``Decimal.quantize(..., rounding=ROUNDING)``，AST 测试会扫描 ``round`` 调用。
ROUNDING = decimal.ROUND_HALF_UP
#: 最小货币单位：1 分。
CENT = decimal.Decimal("1")

#: i18n key 前缀：``core.spend_predictor.status.<status>``。
STATUS_I18N_PREFIX = "core.spend_predictor.status."
#: STOP 细节 key 前缀：``core.spend_predictor.stop.<detail>``。
STOP_DETAIL_I18N_PREFIX = "core.spend_predictor.stop."

#: ``Prediction.basis``：速率来自真实相邻样本段。
BASIS_SEGMENTS = "observed_segments"
#: ``Prediction.basis``：单点且调用方显式声明窗口起点，速率 = amount / window。
BASIS_DECLARED_ORIGIN = "declared_origin"
#: 退款/账单修正事件码（只在 ``allow_decrease=True`` 时出现）。
ADJUSTMENT_SEEN = "adjustment_seen"


# ── 结构化错误 ─────────────────────────────────────────────────────
class SpendPredictorError(ValueError):
    """本模块所有输入错误的基类：带稳定 ``code`` 与结构化字段。

    ``fields`` 是给日志/测试/界面用的机器可读细节（哪个点、哪段区间、收到什么
    类型），``str(err)`` 是给人看的说明。两者都不含译文。
    """

    code = "spend_predictor_error"

    def __init__(self, message: str, **fields: Any) -> None:
        super().__init__(message)
        self.message = message
        self.fields: Dict[str, Any] = dict(fields)

    def as_dict(self) -> Dict[str, Any]:
        """JSON 友好导出（``code`` + ``message`` + ``fields``）。"""
        data: Dict[str, Any] = {"code": self.code, "message": self.message}
        data.update(self.fields)
        return data


class MoneyInputError(SpendPredictorError):
    """金额入参不是「Decimal 表示的整分」。"""

    code = "money_must_be_decimal_cents"


class SampleInputError(SpendPredictorError):
    """样本结构不合法（不是二元组、时间戳不是 int、金额非法）。"""

    code = "sample_invalid"


class TimestampOrderError(SpendPredictorError):
    """时间戳回拨或重复：指出相邻的两点，绝不排序后继续。"""

    code = "timestamp_out_of_order"

    def __init__(self, message: str, earlier_index: int, later_index: int,
                 earlier_ts: int, later_ts: int, code: str) -> None:
        super().__init__(
            message,
            earlier_index=earlier_index,
            later_index=later_index,
            earlier_ts=earlier_ts,
            later_ts=later_ts,
            order_violation=code,
        )
        self.code = code
        self.earlier_index = earlier_index
        self.later_index = later_index
        self.earlier_ts = earlier_ts
        self.later_ts = later_ts


class AmountOrderError(SpendPredictorError):
    """累计金额回退：累计花费只能单调不减，回退视为数据损坏。"""

    code = "amount_decreased"

    def __init__(self, message: str, earlier_index: int, later_index: int,
                 earlier_amount: decimal.Decimal,
                 later_amount: decimal.Decimal) -> None:
        super().__init__(
            message,
            earlier_index=earlier_index,
            later_index=later_index,
            earlier_amount=str(earlier_amount),
            later_amount=str(later_amount),
        )
        self.earlier_index = earlier_index
        self.later_index = later_index


class InsufficientSamplesError(SpendPredictorError):
    """样本不足以算出速率（空数据、按点数取窗但只有 1 个点……）。"""

    code = "insufficient_samples"

    def __init__(self, message: str, sample_count: int, required: int,
                 window_kind: str) -> None:
        super().__init__(
            message,
            sample_count=sample_count,
            required=required,
            window_kind=window_kind,
        )
        self.sample_count = sample_count
        self.required = required
        self.window_kind = window_kind


# ── 窗口 ───────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Window:
    """取窗口径。**没有默认值**：调用方必须显式选 ``last_points`` 或 ``last_seconds``。

        Window.last_points(12)      # 最近 12 个采样点
        Window.last_seconds(3600)   # 最近 1 小时

    ``value`` 必须是正整数；``bool`` 与 ``float`` 都拒（``True`` 是 ``int`` 子类，
    ``1.5`` 个点没有意义）。两种口径在采样不均时会给出不同速率，因此不能默认。
    """

    kind: str
    value: int

    def __post_init__(self) -> None:
        if self.kind not in WINDOW_KINDS:
            raise SpendPredictorError(
                "window.kind 必须是 %s 之一，得到 %r"
                % ("/".join(WINDOW_KINDS), self.kind),
                window_kind=self.kind,
            )
        if isinstance(self.value, bool) or not isinstance(self.value, int):
            raise SpendPredictorError(
                "window.value 必须是正整数，得到 %r（%s）"
                % (self.value, type(self.value).__name__),
                window_value=repr(self.value),
            )
        if self.value <= 0:
            raise SpendPredictorError(
                "window.value 必须 > 0，得到 %d" % self.value,
                window_value=self.value,
            )

    @classmethod
    def last_points(cls, count: int) -> "Window":
        """最近 ``count`` 个采样点（至少 2 个才能算出速率）。"""
        return cls(WINDOW_COUNT, count)

    @classmethod
    def last_seconds(cls, seconds: int) -> "Window":
        """最近 ``seconds`` 秒（以最后一个样本时间为右端，含边界）。"""
        return cls(WINDOW_SECONDS, seconds)

    def as_dict(self) -> Dict[str, Any]:
        """JSON 友好导出。"""
        return {"kind": self.kind, "value": self.value}


# ── 样本 ───────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Sample:
    """一个用量点：``ts`` 是秒级时间戳（``int``），``amount`` 是累计花费（分）。

    ``amount`` 是**累计值**而不是单次增量：累计值可以跨进程、跨重启核对，
    而且回退（变小）能直接识别出数据损坏。``ts`` 只接受 ``int``，不接受
    ``float``：时间戳的小数位在费率计算里会引入与金额同样的浮点误差。
    """

    ts: int
    amount: decimal.Decimal


@dataclass(frozen=True)
class Adjustment:
    """退款/账单修正事件：累计金额在一段区间内下降。

    只在 ``allow_decrease=True`` 时产生，``code`` 固定为 ``adjustment_seen``。
    ``delta`` 是负数（后点减前点），两个下标指向原始样本位置，便于审计回溯。
    该区间**不参与速率计算**：退款不创造负的花费速率，也不把未来速率稀释成 0。
    """

    code: str
    earlier_index: int
    later_index: int
    earlier_amount: decimal.Decimal
    later_amount: decimal.Decimal
    delta: decimal.Decimal

    def as_dict(self) -> Dict[str, Any]:
        """JSON 友好导出：金额一律字符串。"""
        return {
            "code": self.code,
            "earlier_index": self.earlier_index,
            "later_index": self.later_index,
            "earlier_amount": str(self.earlier_amount),
            "later_amount": str(self.later_amount),
            "delta": str(self.delta),
        }


# ── 入参校验 ───────────────────────────────────────────────────────
def _as_money(value: Any, field_name: str) -> decimal.Decimal:
    """金额归一：只认 ``Decimal`` 表示的「整分」。

    拒绝清单（每一种都给出 ``received_type``，便于日志定位）：

    * ``float`` / ``int`` / ``str`` / ``bool`` / ``None`` —— 类型不对；
    * 非有限值（``NaN`` / ``Infinity``）—— 无法比较；
    * 负数 —— 花费不可能为负；
    * 带小数位的分（如 ``Decimal("1.5")``）—— 最小货币单位是分，半分钟不是钱。

    不在这里做任何 ``float`` 转换，也不把 ``int`` 当成分：单位猜错一次就是
    一百倍账单，宁可让调用方显式写 ``Decimal("1234")``。
    """
    if not isinstance(value, decimal.Decimal):
        raise MoneyInputError(
            "%s 必须是 decimal.Decimal（单位：分），得到 %s %r"
            % (field_name, type(value).__name__, value),
            field=field_name,
            received_type=type(value).__name__,
            received=repr(value),
        )
    if not value.is_finite():
        raise MoneyInputError(
            "%s 必须是有限数，得到 %s" % (field_name, value),
            field=field_name,
            received_type="Decimal",
            received=str(value),
        )
    if value < 0:
        raise MoneyInputError(
            "%s 必须 >= 0，得到 %s" % (field_name, value),
            field=field_name,
            received_type="Decimal",
            received=str(value),
        )
    if value != value.to_integral_value():
        raise MoneyInputError(
            "%s 必须是整分（最小单位是分），得到 %s"
            % (field_name, value),
            field=field_name,
            received_type="Decimal",
            received=str(value),
        )
    return value


def _as_ts(value: Any, field_name: str, index: int) -> int:
    """时间戳归一：只认 ``int`` 秒（拒 ``bool`` / ``float`` / ``str``）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise SampleInputError(
            "%s[%d] 必须是 int 秒时间戳，得到 %r"
            % (field_name, index, value),
            field=field_name,
            index=index,
            received_type=type(value).__name__,
            received=repr(value),
        )
    return value


def _as_seconds(value: Any, field_name: str) -> int:
    """预测时长：正整数秒（拒 ``bool`` / ``float``，避免 0.5 秒这类歧义）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise SampleInputError(
            "%s 必须是 int 秒，得到 %r" % (field_name, value),
            field=field_name,
            received_type=type(value).__name__,
            received=repr(value),
        )
    if value <= 0:
        raise SampleInputError(
            "%s 必须 > 0，得到 %d" % (field_name, value),
            field=field_name,
            received=value,
        )
    return value


def _as_flag(value: Any, field_name: str) -> bool:
    """布尔开关：只认真正的 ``bool``，``0/1/"true"`` 一律拒绝（配置歧义）。"""
    if not isinstance(value, bool):
        raise SpendPredictorError(
            "%s 必须是 bool，得到 %s %r"
            % (field_name, type(value).__name__, value),
            field=field_name,
            received_type=type(value).__name__,
            received=repr(value),
        )
    return value


def _coerce_one(pair: Any, index: int) -> Sample:
    """单个样本：必须是长度为 2 的序列 ``(ts, amount)``，不猜 dict 的键名。"""
    if isinstance(pair, (str, bytes)) or not isinstance(pair, SequenceABC):
        raise SampleInputError(
            "samples[%d] 必须是 (ts, amount) 二元组，得到 %s"
            % (index, type(pair).__name__),
            index=index,
            received_type=type(pair).__name__,
        )
    if len(pair) != 2:
        raise SampleInputError(
            "samples[%d] 必须是长度 2 的二元组，得到长度 %d"
            % (index, len(pair)),
            index=index,
            length=len(pair),
        )
    ts = _as_ts(pair[0], "samples", index)
    amount = _as_money(pair[1], "samples[%d].amount" % index)
    return Sample(ts=ts, amount=amount)


def _coerce_samples(samples: Iterable[Tuple[int, decimal.Decimal]],
                    allow_decrease: bool = False
                    ) -> Tuple[Tuple[Sample, ...], Tuple[Adjustment, ...]]:
    """把 ``(ts, amount)`` 序列归一成 ``(样本元组, 修正事件元组)``。

    检查顺序固定：先逐点类型，再时间戳严格递增，最后累计金额不减。时间戳错误
    始终抛 :class:`TimestampOrderError`（带 ``earlier_index`` / ``later_index``）。

    金额下降默认抛 :class:`AmountOrderError`；``allow_decrease=True`` 时改为记
    一条 :class:`Adjustment`（``adjustment_seen``）并继续——退款与账单修正
    在真实账单里存在，不能让整个预测器在那一天不可用。
    """
    if isinstance(samples, (str, bytes)) or not isinstance(samples, IterableABC):
        raise SampleInputError(
            "samples 必须是可迭代的 (ts, amount) 序列，得到 %s"
            % type(samples).__name__,
            received_type=type(samples).__name__,
        )
    rows: List[Sample] = [_coerce_one(pair, i) for i, pair in enumerate(samples)]
    adjustments: List[Adjustment] = []
    for i in range(1, len(rows)):
        prev = rows[i - 1]
        cur = rows[i]
        if cur.ts == prev.ts:
            raise TimestampOrderError(
                "时间戳重复：samples[%d].ts=%d 与 samples[%d].ts=%d 相同；"
                "同一秒不能有两个累计点，请先合并"
                % (i - 1, prev.ts, i, cur.ts),
                i - 1, i, prev.ts, cur.ts, "timestamp_duplicate",
            )
        if cur.ts < prev.ts:
            raise TimestampOrderError(
                "时间戳回拨/乱序：samples[%d].ts=%d 晚于 samples[%d].ts=%d；"
                "不替你排序，请修正上游数据"
                % (i - 1, prev.ts, i, cur.ts),
                i - 1, i, prev.ts, cur.ts, "timestamp_out_of_order",
            )
        if cur.amount < prev.amount:
            if not allow_decrease:
                raise AmountOrderError(
                    "累计金额回退：samples[%d].amount=%s 大于 samples[%d].amount=%s；"
                    "累计花费必须单调不减（如为退款，请传 allow_decrease=True）"
                    % (i - 1, prev.amount, i, cur.amount),
                    i - 1, i, prev.amount, cur.amount,
                )
            adjustments.append(Adjustment(
                code=ADJUSTMENT_SEEN,
                earlier_index=i - 1,
                later_index=i,
                earlier_amount=prev.amount,
                later_amount=cur.amount,
                delta=cur.amount - prev.amount,
            ))
    return tuple(rows), tuple(adjustments)


# ── 窗口取样与速率 ─────────────────────────────────────────────────
def _select_window(rows: Tuple[Sample, ...], window: Window) -> Tuple[Sample, ...]:
    """按显式口径取参与计算的样本；返回顺序与入参一致（不重排）。

    ``last_points`` 取尾部 N 个；``last_seconds`` 取 ``ts >= 最后一点 - T``
    的点（含边界）。两种口径都**不改写**原始序列。
    """
    if not rows:
        return ()
    if window.kind == WINDOW_COUNT:
        return rows[-window.value:]
    floor_ts = rows[-1].ts - window.value
    return tuple(row for row in rows if row.ts >= floor_ts)


def _interval_rates(rows: Tuple[Sample, ...], window: Window,
                    origin_declared: bool = False
                    ) -> Tuple[Tuple[decimal.Decimal, ...], int, bool, str,
                               decimal.Decimal]:
    """算窗口内逐段速率，返回 ``(rates, span, degenerate, basis, spend_total)``。

    * 至少两个点：逐段 ``Δ金额 / Δ时间``；金额下降段（退款/修正）**跳过**，
      ``span`` 与 ``spend_total`` 只累计非负段；
    * 恰好一个点且按秒取窗、且 ``origin_declared=True``：把该点视为
      「窗口起点是 ``ts - T``，amount 恰好在这 T 秒内发生」，速率 = ``amount / T``；
    * 恰好一个点但按点数取窗、或未声明起点：没有证据证明 amount 的时间跨度，
      抛 ``InsufficientSamplesError``——不知道不能当 0；
    * 空窗口、或所有段都是退款：同样抛 ``InsufficientSamplesError``。
    """
    if not rows:
        raise InsufficientSamplesError(
            "窗口内没有样本，无法计算速率",
            0, 2, window.kind,
        )
    if len(rows) == 1:
        if window.kind != WINDOW_SECONDS or not origin_declared:
            raise InsufficientSamplesError(
                "只有一个样本，且未声明它覆盖的窗口起点；需要至少 2 个点，"
                "或传 origin_declared=True 明确声明 amount 恰好在窗口内发生",
                1, 2, window.kind,
            )
        rate = rows[0].amount / decimal.Decimal(window.value)
        return ((rate,), window.value, True, BASIS_DECLARED_ORIGIN,
                rows[0].amount)
    rates: List[decimal.Decimal] = []
    span = 0
    spend_total = decimal.Decimal("0")
    for i in range(1, len(rows)):
        prev = rows[i - 1]
        cur = rows[i]
        delta = cur.amount - prev.amount
        if delta < 0:
            continue  # 退款/修正段：已记为 Adjustment，不参与速率
        delta_s = decimal.Decimal(cur.ts - prev.ts)
        rates.append(delta / delta_s)
        span += cur.ts - prev.ts
        spend_total += delta
    if not rates:
        raise InsufficientSamplesError(
            "窗口内只有退款/修正段，没有可用于预测的花费速率",
            len(rows), 2, window.kind,
        )
    return tuple(rates), span, False, BASIS_SEGMENTS, spend_total


def _to_cents(rate: decimal.Decimal, seconds: int) -> decimal.Decimal:
    """速率（分/秒）× 预测秒数 → 分，``ROUND_HALF_UP`` 量化到整分。

    量化规则：只在「半分」这个临界点上向数值更大的方向取整（不是 ``ceil``，
    也不是银行家舍入）。三个字段各自的安全含义：

    * ``lower``：临界点抬高 → 下界更保守 → 更容易判 ``WARN/STOP``，不低估花费；
    * ``typical``：临界点抬高 → 不低估典型花费，中性偏保守；
    * ``upper``：临界点抬高 → 上界更保守 → 更不容易判 ``ALLOW``。

    三者用同一函数、同一方向，量化单调，因此 ``lower <= typical <= upper``
    在量化后仍成立。不要单独改成 ``ROUND_HALF_EVEN``：那会在 .5 上把 ``lower``
    或 ``upper`` 压低，等于在预算边界上放宽熔断。
    """
    return (rate * decimal.Decimal(seconds)).quantize(CENT, rounding=ROUNDING)


# ── 预测结果 ───────────────────────────────────────────────────────
@dataclass(frozen=True)
class Prediction:
    """预测时长内的花费区间，单位「分」。

    ``lower`` / ``typical`` / ``upper`` 都是**整分** ``Decimal``：
    ``lower`` = 窗口最小逐段速率外推（临界点朝大取整 → 下界更保守，
    更容易判 ``WARN/STOP``，不低估花费），``upper`` = 最大逐段速率外推
    （临界点朝大取整 → 上界更保守，更不容易判 ``ALLOW``），
    ``typical`` = 窗口整体加权均值（总增量 / 总时长）外推（临界点朝大取整 →
    不低估典型花费，中性偏保守）。三者同为 ``ROUND_HALF_UP``，量化单调，
    序关系保持。

    ``degenerate=True`` 表示窗口只有一个样本且调用方显式声明了窗口起点；
    这不是「预测很准」，而是「只有一个点，区间信息为零」，展示层应据此
    降低置信度提示。``basis`` 记录速率来源：``observed_segments``（真实相邻段）
    或 ``declared_origin``（单点 + 声明）。``adjustments`` 是本次输入中被识别为
    退款/修正的段（不受窗口裁剪影响，便于全量审计）；这些段不参与速率计算。
    """

    lower: decimal.Decimal
    typical: decimal.Decimal
    upper: decimal.Decimal
    horizon_seconds: int
    window: Window
    used_samples: int
    span_seconds: int
    degenerate: bool
    basis: str
    adjustments: Tuple[Adjustment, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        """JSON 友好导出：金额用字符串，避免下游 ``float`` 化丢精度。"""
        return {
            "lower": str(self.lower),
            "typical": str(self.typical),
            "upper": str(self.upper),
            "horizon_seconds": self.horizon_seconds,
            "window": self.window.as_dict(),
            "used_samples": self.used_samples,
            "span_seconds": self.span_seconds,
            "degenerate": self.degenerate,
            "basis": self.basis,
            "adjustments": [event.as_dict() for event in self.adjustments],
        }


def _predict_rows(rows: Tuple[Sample, ...], window: Window, horizon: int,
                  origin_declared: bool = False,
                  adjustments: Tuple[Adjustment, ...] = ()) -> Prediction:
    """已归一化样本上的预测内核（``predict`` 与 ``advise`` 共用，避免二次归一）。"""
    selected = _select_window(rows, window)
    rates, span, degenerate, basis, spend_total = _interval_rates(
        selected, window, origin_declared)
    typical_rate = spend_total / decimal.Decimal(span)
    return Prediction(
        lower=_to_cents(min(rates), horizon),
        typical=_to_cents(typical_rate, horizon),
        upper=_to_cents(max(rates), horizon),
        horizon_seconds=horizon,
        window=window,
        used_samples=len(selected),
        span_seconds=span,
        degenerate=degenerate,
        basis=basis,
        adjustments=adjustments,
    )


def predict(samples: Iterable[Tuple[int, decimal.Decimal]],
            window: Window,
            horizon_seconds: int,
            *,
            origin_declared: bool = False,
            allow_decrease: bool = False) -> Prediction:
    """按显式窗口外推 ``horizon_seconds`` 秒内的花费区间。

    参数全部必填：``window`` 没有默认值，``horizon_seconds`` 也没有。
    样本不足时抛 :class:`InsufficientSamplesError`；时间戳乱序抛
    :class:`TimestampOrderError`；金额类型不对抛 :class:`MoneyInputError`；
    累计金额下降默认抛 :class:`AmountOrderError`，传 ``allow_decrease=True``
    则记 :class:`Adjustment` 并跳过该段。

    ``origin_declared=True`` 只对「单点 + 按秒取窗」生效：声明该点的 amount
    恰好发生在 ``ts - window`` 到 ``ts`` 之间，才按 ``amount / window`` 外推；
    不声明时单点一律 ``INSUFFICIENT``。

    返回的三个金额都满足 ``lower <= typical <= upper``（含相等）。
    """
    if not isinstance(window, Window):
        raise SpendPredictorError(
            "window 必须是 Window，得到 %s" % type(window).__name__,
            received_type=type(window).__name__,
        )
    horizon = _as_seconds(horizon_seconds, "horizon_seconds")
    origin_flag = _as_flag(origin_declared, "origin_declared")
    decrease_flag = _as_flag(allow_decrease, "allow_decrease")
    rows, adjustments = _coerce_samples(samples, decrease_flag)
    return _predict_rows(rows, window, horizon, origin_flag, adjustments)


# ── 建议结果 ───────────────────────────────────────────────────────
@dataclass(frozen=True)
class Advice:
    """熔断建议。四态与原因的对应关系见模块 docstring 的表。

    ``prediction`` 在 ``INSUFFICIENT`` 时为 ``None``——不是零，也不是空区间；
    「不知道」与「预测为 0」在类型上就必须能分开。

    ``shortfall_cents`` 是「按预测上限还差多少分」，``ALLOW`` 时为 0；
    它只在 ``prediction`` 非空时有意义。``adjustments`` 保留本次输入中的退款/
    修正事件，即使判定为 ``INSUFFICIENT`` 或 ``already_over`` 也不丢审计线索。
    """

    status: str
    reason_code: str
    prediction: Optional[Prediction]
    budget: decimal.Decimal
    spent: decimal.Decimal
    remaining: decimal.Decimal
    shortfall_cents: decimal.Decimal
    sample_count: int
    horizon_seconds: int
    adjustments: Tuple[Adjustment, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise SpendPredictorError(
                "未知建议状态 %r，只接受 %s"
                % (self.status, list(STATUSES)),
                status=self.status,
            )
        if self.reason_code not in REASONS:
            raise SpendPredictorError(
                "未知建议原因 %r，只接受 %s"
                % (self.reason_code, list(REASONS)),
                reason_code=self.reason_code,
            )

    @property
    def message_key(self) -> str:
        """展示层 i18n key（``core.spend_predictor.status.<status>``）。"""
        return status_i18n_key(self.status)

    @property
    def detail_key(self) -> Optional[str]:
        """``STOP`` 的细分话术 key；其他状态返回 ``None``。

        ``STOP`` 有两种事实，不能共用一条模板：

        * ``already_over`` → ``core.spend_predictor.stop.already_over``
          （钱已经花掉了，句子里是「已花 / 已超」的过去事实）；
        * ``lower_at_or_over_budget`` →
          ``core.spend_predictor.stop.predicted_over``
          （还没花完，但按最好情况也零余量，句子里是「将超 / 剩不下」）。
        """
        if self.status != STATUS_STOP:
            return None
        if self.reason_code == REASON_ALREADY_OVER:
            return STOP_DETAIL_I18N_PREFIX + "already_over"
        return STOP_DETAIL_I18N_PREFIX + "predicted_over"

    def as_dict(self) -> Dict[str, Any]:
        """JSON 友好导出；``prediction`` 为 ``None`` 时保留 ``None``。"""
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "message_key": self.message_key,
            "detail_key": self.detail_key,
            "prediction": None if self.prediction is None
            else self.prediction.as_dict(),
            "budget": str(self.budget),
            "spent": str(self.spent),
            "remaining": str(self.remaining),
            "shortfall_cents": str(self.shortfall_cents),
            "sample_count": self.sample_count,
            "horizon_seconds": self.horizon_seconds,
            "adjustments": [event.as_dict() for event in self.adjustments],
        }


def status_i18n_key(status: str) -> str:
    """建议状态 -> 展示层 i18n key；只给键名，不做翻译。"""
    if status not in STATUSES:
        raise SpendPredictorError(
            "未知建议状态 %r，只接受 %s" % (status, list(STATUSES)),
            status=status,
        )
    return STATUS_I18N_PREFIX + status


def _insufficient_advice(rows: Tuple[Sample, ...],
                         budget: decimal.Decimal, spent: decimal.Decimal,
                         horizon: int,
                         adjustments: Tuple[Adjustment, ...]) -> Advice:
    """样本不足时的建议：``INSUFFICIENT`` + 保留预算事实，绝不降级为 ``ALLOW``。"""
    return Advice(
        status=STATUS_INSUFFICIENT,
        reason_code=REASON_INSUFFICIENT,
        prediction=None,
        budget=budget,
        spent=spent,
        remaining=budget - spent,
        shortfall_cents=decimal.Decimal("0"),
        sample_count=len(rows),
        horizon_seconds=horizon,
        adjustments=adjustments,
    )


def advise(samples: Iterable[Tuple[int, decimal.Decimal]],
           window: Window,
           horizon_seconds: int,
           budget: decimal.Decimal,
           spent: decimal.Decimal = decimal.Decimal("0"),
           *,
           origin_declared: bool = False,
           allow_decrease: bool = False) -> Advice:
    """给出四态建议。判定顺序固定，不可调换：

    1. ``spent >= budget`` → ``STOP``（已经花超或刚好花完，事实优先于预测）；
    2. 样本不足 → ``INSUFFICIENT``（``prediction=None``，不是 ``ALLOW``）；
    3. ``remaining >= upper`` → ``ALLOW``（最坏情况也够）；
    4. ``remaining <= lower`` → ``STOP``（最好情况也没余量）；
    5. 其余（``lower < remaining < upper``）→ ``WARN``。

    边界：预算恰等于预测下界 → ``STOP``；恰等于上界 → ``ALLOW``；
    落在两者之间 → ``WARN``。当区间退化（``lower == upper``）且预算恰好等于
    该值时，先命中第 3 步，判 ``ALLOW``——「最坏情况刚好够」不算已经超支。

    ``budget`` / ``spent`` 必须先通过 :func:`_as_money`；``spent`` 允许超过
    ``budget``（那正是要报警的场面），不做截断。``origin_declared`` 与
    ``allow_decrease`` 语义同 :func:`predict`。
    """
    budget_cents = _as_money(budget, "budget")
    spent_cents = _as_money(spent, "spent")
    horizon = _as_seconds(horizon_seconds, "horizon_seconds")
    origin_flag = _as_flag(origin_declared, "origin_declared")
    decrease_flag = _as_flag(allow_decrease, "allow_decrease")
    if not isinstance(window, Window):
        raise SpendPredictorError(
            "window 必须是 Window，得到 %s" % type(window).__name__,
            received_type=type(window).__name__,
        )
    rows, adjustments = _coerce_samples(samples, decrease_flag)
    remaining = budget_cents - spent_cents
    if spent_cents >= budget_cents:
        return Advice(
            status=STATUS_STOP,
            reason_code=REASON_ALREADY_OVER,
            prediction=None,
            budget=budget_cents,
            spent=spent_cents,
            remaining=remaining,
            shortfall_cents=decimal.Decimal("0"),
            sample_count=len(rows),
            horizon_seconds=horizon,
            adjustments=adjustments,
        )
    try:
        prediction = _predict_rows(rows, window, horizon, origin_flag,
                                   adjustments)
    except InsufficientSamplesError:
        return _insufficient_advice(rows, budget_cents, spent_cents,
                                    horizon, adjustments)
    if remaining >= prediction.upper:
        status = STATUS_ALLOW
        reason = REASON_UPPER_WITHIN_BUDGET
        shortfall = decimal.Decimal("0")
    elif remaining <= prediction.lower:
        status = STATUS_STOP
        reason = REASON_AT_OR_BELOW_LOWER
        shortfall = prediction.upper - remaining
    else:
        status = STATUS_WARN
        reason = REASON_INSIDE_BAND
        shortfall = prediction.upper - remaining
    return Advice(
        status=status,
        reason_code=reason,
        prediction=prediction,
        budget=budget_cents,
        spent=spent_cents,
        remaining=remaining,
        shortfall_cents=shortfall,
        sample_count=len(rows),
        horizon_seconds=horizon,
        adjustments=adjustments,
    )


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改语种文件；``message_key`` 与下表 key 一一对应，10 语种齐全。
#: 每条词条内部，占位符集合跨语种必须一致（测试按占位符集合校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.spend_predictor.status.allow": {
        "zh": "预算剩余 {remaining} 分，不低于预测上限 {upper} 分，最坏情况也够用",
        "en": "Remaining budget {remaining} cents covers the upper bound {upper} cents; safe even in the worst case",
        "ja": "残り予算 {remaining} 分は予測上限 {upper} 分以上で、最悪の場合でも足ります",
        "ko": "남은 예산 {remaining}분이 예측 상한 {upper}분 이상이라 최악의 경우에도 충분합니다",
        "es": "El presupuesto restante {remaining} centavos cubre el límite superior {upper} centavos; suficiente incluso en el peor caso",
        "fr": "Le budget restant {remaining} centimes couvre la borne haute {upper} centimes ; suffisant même au pire",
        "de": "Restbudget {remaining} Cent deckt die Obergrenze {upper} Cent ab; selbst im schlechtesten Fall ausreichend",
        "ru": "Остаток бюджета {remaining} центов покрывает верхнюю границу {upper} центов; хватит даже в худшем случае",
        "pt": "O orçamento restante de {remaining} centavos cobre o limite superior de {upper} centavos; suficiente mesmo no pior caso",
        "zh-TW": "預算剩餘 {remaining} 分，不低於預測上限 {upper} 分，最壞情況也夠用",
    },
    "core.spend_predictor.status.warn": {
        "zh": "预算剩余 {remaining} 分落在预测区间 [{lower}, {upper}] 分内，存在超支可能",
        "en": "Remaining budget {remaining} cents falls inside the predicted range [{lower}, {upper}] cents; overspend is possible",
        "ja": "残り予算 {remaining} 分は予測範囲 [{lower}, {upper}] 分に入っており、超過の可能性があります",
        "ko": "남은 예산 {remaining}분이 예측 구간 [{lower}, {upper}]분에 들어 있어 초과 가능성이 있습니다",
        "es": "El presupuesto restante {remaining} centavos está dentro del rango previsto [{lower}, {upper}] centavos; puede haber exceso",
        "fr": "Le budget restant {remaining} centimes se situe dans la plage prévue [{lower}, {upper}] centimes ; un dépassement est possible",
        "de": "Restbudget {remaining} Cent liegt im prognostizierten Bereich [{lower}, {upper}] Cent; eine Überschreitung ist möglich",
        "ru": "Остаток бюджета {remaining} центов попадает в прогнозируемый диапазон [{lower}, {upper}] центов; возможен перерасход",
        "pt": "O orçamento restante de {remaining} centavos está dentro da faixa prevista [{lower}, {upper}] centavos; pode haver estouro",
        "zh-TW": "預算剩餘 {remaining} 分落在預測區間 [{lower}, {upper}] 分內，存在超支可能",
    },
    "core.spend_predictor.status.stop": {
        "zh": "预算剩余 {remaining} 分不高于预测下界 {lower} 分（已花 {spent} 分），建议立即熔断",
        "en": "Remaining budget {remaining} cents is at or below the lower bound {lower} cents (spent {spent} cents); stop now",
        "ja": "残り予算 {remaining} 分は予測下限 {lower} 分以下です（使用済み {spent} 分）。直ちに停止してください",
        "ko": "남은 예산 {remaining}분이 예측 하한 {lower}분 이하입니다(사용 {spent}분). 즉시 중단하세요",
        "es": "El presupuesto restante {remaining} centavos está en o por debajo del límite inferior {lower} centavos (gastado {spent} centavos); detenga ahora",
        "fr": "Le budget restant {remaining} centimes est égal ou inférieur à la borne basse {lower} centimes (dépensé {spent} centimes) ; arrêtez maintenant",
        "de": "Restbudget {remaining} Cent liegt auf oder unter der Untergrenze {lower} Cent (verbraucht {spent} Cent); jetzt stoppen",
        "ru": "Остаток бюджета {remaining} центов не выше нижней границы {lower} центов (потрачено {spent} центов); немедленно остановить",
        "pt": "O orçamento restante de {remaining} centavos está igual ou abaixo do limite inferior de {lower} centavos (gasto {spent} centavos); pare agora",
        "zh-TW": "預算剩餘 {remaining} 分不高於預測下界 {lower} 分（已花 {spent} 分），建議立即熔斷",
    },
    "core.spend_predictor.status.insufficient": {
        "zh": "可用样本仅 {samples} 个，无法可靠预测（至少需要 {required} 个），不要当作安全",
        "en": "Only {samples} sample(s) available; cannot predict reliably (need at least {required}). Do not treat as safe",
        "ja": "利用できるサンプルは {samples} 個のみで、信頼できる予測ができません（最低 {required} 個必要）。安全とみなさないでください",
        "ko": "사용 가능한 샘플이 {samples}개뿐이라 신뢰할 수 있는 예측이 불가능합니다(최소 {required}개 필요). 안전하다고 간주하지 마세요",
        "es": "Solo hay {samples} muestra(s); no se puede predecir con fiabilidad (se necesitan al menos {required}). No lo considere seguro",
        "fr": "Seulement {samples} échantillon(s) disponible(s) ; prédiction fiable impossible (au moins {required} requis). Ne pas considérer comme sûr",
        "de": "Nur {samples} Stichprobe(n) verfügbar; keine zuverlässige Prognose möglich (mindestens {required} nötig). Nicht als sicher einstufen",
        "ru": "Доступно всего {samples} образец(ов); надёжный прогноз невозможен (нужно минимум {required}). Не считать безопасным",
        "pt": "Apenas {samples} amostra(s) disponível(is); previsão confiável impossível (são necessárias pelo menos {required}). Não trate como seguro",
        "zh-TW": "可用樣本僅 {samples} 個，無法可靠預測（至少需要 {required} 個），不要當作安全",
    },
    "core.spend_predictor.stop.already_over": {
        "zh": "已花 {spent} 分，达到或超过预算 {budget} 分；这是已发生的事实，不是预测",
        "en": "Spent {spent} cents, at or above the budget of {budget} cents; this has already happened, not a forecast",
        "ja": "既に {spent} 分を使用し、予算 {budget} 分に達しているか超えています。これは予測ではなく既成事実です",
        "ko": "이미 {spent}분을 사용해 예산 {budget}분에 도달했거나 초과했습니다. 예측이 아니라 이미 발생한 사실입니다",
        "es": "Ya se gastaron {spent} centavos, alcanzando o superando el presupuesto de {budget} centavos; es un hecho consumado, no una predicción",
        "fr": "Déjà dépensé {spent} centimes, égal ou supérieur au budget de {budget} centimes ; c'est un fait accompli, pas une prévision",
        "de": "Bereits {spent} Cent ausgegeben, gleich oder über dem Budget von {budget} Cent; das ist bereits passiert, keine Prognose",
        "ru": "Уже потрачено {spent} центов, что равно или превышает бюджет {budget} центов; это свершившийся факт, а не прогноз",
        "pt": "Já foram gastos {spent} centavos, atingindo ou superando o orçamento de {budget} centavos; é um fato consumado, não uma previsão",
        "zh-TW": "已花 {spent} 分，達到或超過預算 {budget} 分；這是已發生的事實，不是預測",
    },
    "core.spend_predictor.stop.predicted_over": {
        "zh": "预算仅剩 {remaining} 分，不高于预测下界 {lower} 分；钱还没花完，但按最好情况也将零余量，建议现在熔断",
        "en": "Only {remaining} cents remain, at or below the predicted lower bound of {lower} cents; not yet overspent, but even the best case leaves no headroom, so stop now",
        "ja": "残りは {remaining} 分のみで、予測下限 {lower} 分以下です。まだ超過していませんが、最良の場合でも余裕がないため、今すぐ停止してください",
        "ko": "남은 예산은 {remaining}분뿐이며 예측 하한 {lower}분 이하입니다. 아직 초과하지 않았지만 최선의 경우에도 여유가 없으므로 지금 중단하세요",
        "es": "Solo quedan {remaining} centavos, igual o por debajo del límite inferior previsto de {lower} centavos; aún no hay exceso, pero ni el mejor caso deja margen, así que detenga ahora",
        "fr": "Il ne reste que {remaining} centimes, égal ou inférieur à la borne basse prévue de {lower} centimes ; pas encore de dépassement, mais même le meilleur cas ne laisse aucune marge, arrêtez maintenant",
        "de": "Es bleiben nur {remaining} Cent, gleich oder unter der prognostizierten Untergrenze von {lower} Cent; noch kein Überschreiten, aber selbst der beste Fall lässt keinen Spielraum, jetzt stoppen",
        "ru": "Осталось всего {remaining} центов, что равно или ниже прогнозируемой нижней границы {lower} центов; перерасхода ещё нет, но даже лучший случай не оставляет запаса — остановите сейчас",
        "pt": "Restam apenas {remaining} centavos, igual ou abaixo do limite inferior previsto de {lower} centavos; ainda não há estouro, mas nem o melhor cenário deixa margem, pare agora",
        "zh-TW": "預算僅剩 {remaining} 分，不高於預測下界 {lower} 分；錢還沒花完，但按最好情況也將零餘量，建議現在熔斷",
    },
}

