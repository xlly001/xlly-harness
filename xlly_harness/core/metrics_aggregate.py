# -*- coding: utf-8 -*-
"""指标聚合：计数器 / 仪表 / 直方图（纯内存、可序列化、可分片合并）。

本模块只做一件事：把三类指标在内存里累积、合并、导出成 JSON 友好的字典。
它**不读时钟、不做采样、不上报后端、不 print**。需要时间戳或导出由调用方自己
拼——聚合器偷偷依赖时钟，会让同一份输入在不同机器上产出不同快照，分片合并
也就失去可复现性。

为什么不用现成库
----------------
项目硬约束是零第三方运行时依赖；而且聚合逻辑只有几百行，引入外部库反而把
「分片合并语义」交给它的默认实现，Gauge 的合并歧义就会被悄悄吞掉。

三类语义与边界
--------------
Counter
    只增不减。``add(delta)`` 要求 delta 是有限数且 ``>= 0``，负数抛
    :class:`NegativeCounterDelta`；``merge`` 时相加。

Gauge
    覆盖写：``set(value)`` 直接替换。分片 ``merge`` **默认拒绝**，必须由调用方
    显式给 ``policy``（``take_left`` / ``take_right`` / ``max``）。理由：
    「后写覆盖」在分片合并里没有唯一正确答案——哪一片算「后」，取决于合并顺序
    和时钟，而本模块不读时钟。替调用方猜一个策略，就是把不可复现的结果伪装成
    事实。``max`` 是唯一与顺序无关的候选，所以提供，但同样要求调用方点名。

Histogram
    桶边界必须**严格单调递增**，否则抛 :class:`BucketBoundsInvalid`；桶计数一律
    ``int``。桶区间取上界闭区间（``le`` 语义）：第 i 桶是
    ``(bounds[i-1], bounds[i]]``，末尾固定多一个 ``(+inf)`` 兜底桶，因此
    ``counts`` 的长度恒为 ``len(bounds) + 1``。``merge`` 要求边界完全一致，
    然后按桶相加。

分位数：最近秩，不插值
----------------------
``quantile`` 用 nearest-rank：秩 ``k = ceil(q * N)``，取升序第 k 个**真实样本**。
**不用线性插值**，因为插值会造出样本里根本不存在的值：``[10, 20]`` 的中位数若
插值得到 15，这个 15 从未被观测到，拿去报延迟就是凭空捏造一次没发生过的请求。
nearest-rank 的代价是偶数样本的中位数取「下中位数」，这是可解释的取舍。

浮点秩修正：``0.07 * 100`` 在二进制浮点里是 ``7.000000000000001``，直接
``ceil`` 会把秩抬到 8，多报一个更大的读数。因此先减 ``_RANK_EPS``（1e-9）再取整，
只吸收乘法噪声，不改变真实秩。

空样本的分位数返回 ``None``，**不是 0**：「样本数为 0」与「分位数等于 0」是两件
事，后者是一个真实观测值；混用会让面板把「没有数据」画成「延迟为零」。

内存
----
为了给出精确的最近秩分位数，Histogram 同时保留原始样本列表：桶计数用于看分布，
样本用于算分位数。内存是 O(观测数)，本模块面向**进程内窗口聚合**，不是长期
时序数据库；需要长周期存储时由调用方定期 ``snapshot()`` 后重置。

JSON 约束
---------
快照里只允许有限数：所有入口校验 ``int`` / 有限 ``float``，拒绝 ``NaN`` /
``Infinity``。JSON 规范没有这两个字面量，写出 ``NaN`` 的文件别的语言读不了。
因此 ``snapshot()`` 可以直接 ``json.dumps(..., allow_nan=False)``。

线程安全
--------
本模块**不加锁**：聚合器是值对象，按「单线程/单事件循环内聚合、跨分片最后合并」
使用。多线程共享同一实例时由调用方决定锁粒度，这里不替调用方选。
"""
from __future__ import annotations

import bisect
import math
from typing import Any, Dict, Iterable, List, Optional, Tuple

#: Gauge 分片合并策略：保留左片 / 保留右片 / 取较大值。
POLICY_TAKE_LEFT = "take_left"
POLICY_TAKE_RIGHT = "take_right"
POLICY_MAX = "max"
#: 允许的策略全集（``merge`` 的参数校验直接比对这一元组）。
GAUGE_MERGE_POLICIES = (POLICY_TAKE_LEFT, POLICY_TAKE_RIGHT, POLICY_MAX)

#: nearest-rank 的浮点噪声修正量：先减再取整，见模块 docstring。
_RANK_EPS = 1e-9


class MetricsError(ValueError):
    """指标聚合的结构化错误基类。

    调用方只认 ``code`` / ``message_key`` 分支，不要去解析 ``message``。
    ``message`` 是给开发者的中文兜底文案；面向用户的展示走 ``message_key``
    对应的词条（由 i18n 层补齐全语种），本模块不改任何 i18n 文件。
    """

    code = "metrics.error"
    message_key = "metrics.err.generic"

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        #: 结构化字段：错误涉及的名字、数值、下标等，值保证可 JSON 序列化。
        self.detail = dict(detail)

    def to_dict(self) -> Dict[str, Any]:
        """导出结构化错误：``code`` + ``message_key`` + 全部 detail 字段。"""
        data = {
            "code": self.code,
            "message_key": self.message_key,
            "message": self.message,
        }
        data.update(self.detail)
        return data


class MetricsValueError(MetricsError):
    """指标名/数值类型非法：空名、布尔、非数字、非有限数、类型不符。"""

    code = "metrics.value_invalid"
    message_key = "metrics.err.value_invalid"


class NegativeCounterDelta(MetricsError):
    """Counter 收到负增量：计数器只允许非负增量。"""

    code = "metrics.counter.negative_delta"
    message_key = "metrics.err.counter_negative_delta"


class MetricsNameMismatch(MetricsError):
    """两个分片的指标名不同，拒绝合并，避免把两条流混成一条。"""

    code = "metrics.name_mismatch"
    message_key = "metrics.err.name_mismatch"


class GaugeMergePolicyRequired(MetricsError):
    """Gauge 合并未指定策略：默认拒绝，策略必须由调用方显式给出。"""

    code = "metrics.gauge.policy_required"
    message_key = "metrics.err.gauge_policy_required"


class GaugeMergePolicyUnknown(MetricsError):
    """Gauge 合并策略不在 :data:`GAUGE_MERGE_POLICIES` 内。"""

    code = "metrics.gauge.policy_unknown"
    message_key = "metrics.err.gauge_policy_unknown"


class BucketBoundsInvalid(MetricsError):
    """直方图桶边界非法：非数字、非有限数、或不是严格单调递增。"""

    code = "metrics.histogram.bounds_invalid"
    message_key = "metrics.err.bounds_invalid"


class BucketBoundsMismatch(MetricsError):
    """两个分片的桶边界不一致，无法按桶相加。"""

    code = "metrics.histogram.bounds_mismatch"
    message_key = "metrics.err.bounds_mismatch"


class QuantileRangeError(MetricsError):
    """分位数参数非法：必须落在 ``(0, 1]`` 且为有限数。"""

    code = "metrics.histogram.quantile_range"
    message_key = "metrics.err.quantile_range"


def _json_number(value: Any) -> Any:
    """把错误 detail 里的数值转成可 JSON 序列化的形式（非有限数落成 repr）。"""
    if isinstance(value, bool):
        return repr(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    return repr(value)


def _as_name(value: Any) -> str:
    """指标名必须是非空字符串；否则抛结构化错误。"""
    if not isinstance(value, str) or not value.strip():
        raise MetricsValueError(
            "指标名必须是非空字符串",
            field="name",
            value_repr=repr(value),
        )
    return value


def _as_finite_number(value: Any, field: str) -> Any:
    """接受 ``int``（含大整数）或有限 ``float``，拒绝布尔与 NaN/Infinity。"""
    if isinstance(value, bool):
        raise MetricsValueError(
            "%s 不接受布尔值" % field,
            field=field,
            value_repr=repr(value),
        )
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise MetricsValueError(
                "%s 必须是有限数（JSON 不支持 NaN/Infinity）" % field,
                field=field,
                value_repr=repr(value),
            )
        return value
    raise MetricsValueError(
        "%s 必须是数字，得到 %r" % (field, value),
        field=field,
        value_repr=repr(value),
    )


def _as_quantile(value: Any) -> float:
    """分位数参数必须是 ``(0, 1]`` 内的有限数。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise QuantileRangeError(
            "分位数 q 必须是数字",
            q=_json_number(value),
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise QuantileRangeError(
            "分位数 q 必须是有限数",
            q=_json_number(value),
        )
    if not 0 < value <= 1:
        raise QuantileRangeError(
            "分位数 q 必须落在 (0, 1] 区间",
            q=_json_number(value),
        )
    return float(value)


def _as_bounds(bounds: Iterable[Any]) -> Tuple[Any, ...]:
    """校验并冻结桶边界：每项是数字，且整体严格单调递增。"""
    if isinstance(bounds, (str, bytes)) or not isinstance(bounds, Iterable):
        raise BucketBoundsInvalid(
            "桶边界必须是可迭代的数字序列",
            index=-1,
            value_repr=repr(bounds),
        )
    frozen: List[Any] = []
    previous: Optional[Any] = None
    for index, raw in enumerate(bounds):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise BucketBoundsInvalid(
                "桶边界必须是数字",
                index=index,
                value_repr=repr(raw),
            )
        if isinstance(raw, float) and not math.isfinite(raw):
            raise BucketBoundsInvalid(
                "桶边界必须是有限数（JSON 不支持 NaN/Infinity）",
                index=index,
                value_repr=repr(raw),
            )
        if previous is not None and raw <= previous:
            raise BucketBoundsInvalid(
                "桶边界必须严格单调递增",
                index=index,
                previous=_json_number(previous),
                current=_json_number(raw),
            )
        previous = raw
        frozen.append(raw)
    return tuple(frozen)


def nearest_rank(values: Iterable[Any], q: Any) -> Optional[Any]:
    """最近秩分位数：返回升序第 ``ceil(q * N)`` 个真实样本，不插值。

    - 空样本返回 ``None``（不是 ``0``）；
    - ``q`` 必须落在 ``(0, 1]``；
    - 不修改入参序列，内部排序一份拷贝。

    浮点噪声修正见模块 docstring 的 ``_RANK_EPS`` 说明。
    """
    qv = _as_quantile(q)
    ordered = sorted(_as_finite_number(item, "values") for item in values)
    total = len(ordered)
    if total == 0:
        return None
    rank = int(math.ceil(qv * total - _RANK_EPS))
    if rank < 1:
        rank = 1
    elif rank > total:
        rank = total
    return ordered[rank - 1]


class Counter(object):
    """单调递增计数器。``add`` 只接受非负增量，``merge`` 相加。"""

    kind = "counter"

    def __init__(self, name: str, initial: Any = 0) -> None:
        self.name = _as_name(name)
        start = _as_finite_number(initial, "initial")
        if start < 0:
            raise MetricsValueError(
                "Counter 初值不能为负",
                name=self.name,
                field="initial",
                value=_json_number(start),
            )
        self._value = start

    @property
    def value(self) -> Any:
        """当前累计值。"""
        return self._value

    def add(self, delta: Any = 1) -> Any:
        """累加一个非负增量并返回新值；负增量抛 :class:`NegativeCounterDelta`。"""
        step = _as_finite_number(delta, "delta")
        if step < 0:
            raise NegativeCounterDelta(
                "计数器只允许非负增量",
                name=self.name,
                delta=_json_number(step),
                current=_json_number(self._value),
            )
        new_value = self._value + step
        if isinstance(new_value, float) and not math.isfinite(new_value):
            raise MetricsValueError(
                "累加结果溢出为无穷，拒绝写入",
                name=self.name,
                field="value",
                value_repr=repr(new_value),
            )
        self._value = new_value
        return self._value

    def merge(self, other: "Counter") -> "Counter":
        """分片合并：返回新 Counter，值为两片之和；入参保持不变。"""
        if not isinstance(other, Counter):
            raise MetricsValueError(
                "只能与同类 Counter 合并",
                field="other",
                value_repr=repr(type(other).__name__),
            )
        if other.name != self.name:
            raise MetricsNameMismatch(
                "分片指标名不一致，拒绝合并",
                left=self.name,
                right=other.name,
            )
        return Counter(self.name, self._value + other._value)

    def snapshot(self) -> Dict[str, Any]:
        """JSON 友好快照：``kind`` + ``name`` + ``value``。"""
        return {"kind": self.kind, "name": self.name, "value": self._value}


class Gauge(object):
    """瞬时值仪表：``set`` 覆盖写；``merge`` 必须显式指定策略。"""

    kind = "gauge"

    def __init__(self, name: str, value: Any) -> None:
        self.name = _as_name(name)
        self._value = _as_finite_number(value, "value")

    @property
    def value(self) -> Any:
        """当前值。"""
        return self._value

    def set(self, value: Any) -> Any:
        """覆盖写入并返回新值。"""
        self._value = _as_finite_number(value, "value")
        return self._value

    def merge(self, other: "Gauge", policy: Optional[str] = None) -> "Gauge":
        """按显式策略合并两个分片，返回新 Gauge；``policy`` 缺省即拒绝。"""
        if not isinstance(other, Gauge):
            raise MetricsValueError(
                "只能与同类 Gauge 合并",
                field="other",
                value_repr=repr(type(other).__name__),
            )
        if other.name != self.name:
            raise MetricsNameMismatch(
                "分片指标名不一致，拒绝合并",
                left=self.name,
                right=other.name,
            )
        if policy is None:
            raise GaugeMergePolicyRequired(
                "Gauge 合并没有唯一答案，必须显式指定策略",
                name=self.name,
                left=_json_number(self._value),
                right=_json_number(other._value),
                policies=list(GAUGE_MERGE_POLICIES),
            )
        if policy not in GAUGE_MERGE_POLICIES:
            raise GaugeMergePolicyUnknown(
                "未知的 Gauge 合并策略",
                name=self.name,
                policy=repr(policy),
                policies=list(GAUGE_MERGE_POLICIES),
            )
        if policy == POLICY_TAKE_LEFT:
            return Gauge(self.name, self._value)
        if policy == POLICY_TAKE_RIGHT:
            return Gauge(self.name, other._value)
        return Gauge(self.name, max(self._value, other._value))

    def snapshot(self) -> Dict[str, Any]:
        """JSON 友好快照：``kind`` + ``name`` + ``value``。"""
        return {"kind": self.kind, "name": self.name, "value": self._value}


class Histogram(object):
    """分桶直方图：上界闭区间分桶，``merge`` 按桶相加，分位数用最近秩。"""

    kind = "histogram"

    def __init__(self, name: str, bounds: Iterable[Any]) -> None:
        self.name = _as_name(name)
        self.bounds: Tuple[Any, ...] = _as_bounds(bounds)
        # 桶数恒为 len(bounds) + 1（末尾 (+inf) 兜底桶）。
        self._counts: List[int] = [0] * (len(self.bounds) + 1)
        self._samples: List[Any] = []

    @property
    def counts(self) -> Tuple[int, ...]:
        """各桶计数（不含累计，最后一项是 ``> bounds[-1]`` 的兜底桶）。"""
        return tuple(self._counts)

    @property
    def count(self) -> int:
        """观测总数。"""
        return sum(self._counts)

    def observe(self, value: Any) -> int:
        """记录一个观测值，返回落入的桶下标（``0..len(bounds)``）。"""
        observed = _as_finite_number(value, "value")
        index = bisect.bisect_left(self.bounds, observed)
        self._counts[index] += 1
        self._samples.append(observed)
        return index

    def quantile(self, q: Any) -> Optional[Any]:
        """最近秩分位数；空样本返回 ``None``。"""
        return nearest_rank(self._samples, q)

    def merge(self, other: "Histogram") -> "Histogram":
        """分片合并：边界必须一致，桶计数相加，样本拼接；入参保持不变。"""
        if not isinstance(other, Histogram):
            raise MetricsValueError(
                "只能与同类 Histogram 合并",
                field="other",
                value_repr=repr(type(other).__name__),
            )
        if other.name != self.name:
            raise MetricsNameMismatch(
                "分片指标名不一致，拒绝合并",
                left=self.name,
                right=other.name,
            )
        if self.bounds != other.bounds:
            raise BucketBoundsMismatch(
                "分片桶边界不一致，无法按桶相加",
                name=self.name,
                left=list(self.bounds),
                right=list(other.bounds),
            )
        merged = Histogram(self.name, self.bounds)
        merged._counts = [
            left + right for left, right in zip(self._counts, other._counts)
        ]
        merged._samples = self._samples + other._samples
        return merged

    def snapshot(self) -> Dict[str, Any]:
        """JSON 友好快照：``bounds`` 与 ``counts`` 一一对应，后者长 1。"""
        return {
            "kind": self.kind,
            "name": self.name,
            "count": self.count,
            "bounds": list(self.bounds),
            "counts": list(self._counts),
        }
