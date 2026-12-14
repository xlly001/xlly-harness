# -*- coding: utf-8 -*-
"""多设备事件时序对齐：墙钟可跳变，单调钟不能跨设备比较。

立身之本
--------
单调时钟（monotonic）只在本机有意义，**跨设备不可比**：计数原点随设备启动而
定，两台设备的 ``monotonic()`` 之差**没有物理意义**——不是精度问题，是量纲
问题。把 laptop 的 123456 与 cloud 的 123456 拼在一起排序，得到的不是「同时」，
而是两个坐标系被硬拼。因此跨设备单调钟比较一律 ``refused``，不硬排、不换算。

两种时钟与不确定度
------------------
墙钟（``CLOCK_WALL``）可被 NTP 拉回、可手动跳变，跨设备可比较，但必须带每台
设备的 ``offset_ms`` 与 ``uncertainty_ms``；对齐时先加偏移得到校正时刻，若两条
观测的校正时刻差落在不确定度之和以内（**闭区间**，边界相等也算），就不许断言
「A 在 B 之前」，结论标 ``ordering_uncertain``。
``uncertainty_ms=None`` 是「不知道偏多少」，任何涉及它的墙钟比较都只能是不确定；
``0`` 是「声称精确」，只有时间差严格大于 0 才给确定序。
单调钟（``CLOCK_MONOTONIC``）只增不减，只允许**同一设备**内比较大小，不换算
成时间、不跨设备合并。

时间戳三态与「现在」
--------------------
解析**完全复用** :func:`xlly_harness.core.event_replay.parse_ts`，本模块不重复
实现。只有 ``ok`` 能参与跨设备对齐；``tz_naive`` 一律报错并说明「没带时区的
时间不许参与跨设备排序」，不猜本地时区；``ts_invalid`` 同样报错，不回填当前时刻。
本模块不 import ``time``，也不调用任何取当前时刻的函数；所有时刻由调用方传入。

回拨、乱序与确定性
------------------
同设备墙钟后一条早于前一条 -> :class:`ClockStepBack`（观测下标、前后原始时刻、
回拨毫秒数），不排序掩盖；输入顺序里跨设备且校正时刻回退 -> :class:`Disorder`
（输入下标 + 合并位置）。合并排序键是 ``(校正时刻, 输入下标)``，明细按输入
下标升序，同一输入在不同 ``PYTHONHASHSEED`` 下 ``to_dict()`` 逐字节一致。

毫秒与文案
----------
对外毫秒一律 ``int``，由 ``divmod`` 拆分，**不用 ``round()``**；亚毫秒按向下
取整丢弃，回拨另给精确的 ``rollback_us``。面向用户的句子一律走 i18n key，
文件尾部 :data:`I18N_ENTRIES` 是全部词条（十语种，占位符一致）。

零第三方依赖；本批仅在 Windows 实跑。
"""
from __future__ import annotations

import math
import warnings
from collections.abc import Mapping as _MappingABC
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from .event_replay import (
    STATUS_OK,
    STATUS_TZ_NAIVE,
    STATUS_TS_INVALID,
    parse_ts,
)

__all__ = [
    "CLOCK_WALL", "CLOCK_MONOTONIC", "CLOCK_KINDS",
    "ORDER_BEFORE", "ORDER_AFTER", "ORDER_SAME",
    "ORDER_UNCERTAIN", "ORDER_REFUSED", "ORDER_VERDICTS",
    "REASON_EXACT", "REASON_WITHIN_UNCERTAINTY",
    "REASON_UNCERTAINTY_UNKNOWN", "REASON_MONOTONIC_LOCAL",
    "REASON_MONOTONIC_CROSS_DEVICE", "REASON_CLOCK_KIND_MISMATCH",
    "DeviceClock", "Observation", "PairOrder", "ClockStepBack",
    "Disorder", "RefusedObservation", "AlignedEvent", "AlignStats",
    "Alignment", "DeviceClockError",
    "compare_observations", "detect_step_backs", "align",
    "verdict_text", "reason_text", "fallback_hits", "I18N_ENTRIES",
]

# ── 稳定机器码（写进结构体，不随文案改动）─────────────────────
CLOCK_WALL = "wall"
CLOCK_MONOTONIC = "monotonic"
CLOCK_KINDS = (CLOCK_WALL, CLOCK_MONOTONIC)

ORDER_BEFORE = "before"
ORDER_AFTER = "after"
ORDER_SAME = "same"
ORDER_UNCERTAIN = "ordering_uncertain"
ORDER_REFUSED = "refused"
ORDER_VERDICTS = (ORDER_BEFORE, ORDER_AFTER, ORDER_SAME,
                  ORDER_UNCERTAIN, ORDER_REFUSED)

REASON_EXACT = "exact"
REASON_WITHIN_UNCERTAINTY = "within_uncertainty"
REASON_UNCERTAINTY_UNKNOWN = "uncertainty_unknown"
REASON_MONOTONIC_LOCAL = "monotonic_local"
REASON_MONOTONIC_CROSS_DEVICE = "monotonic_cross_device"
REASON_CLOCK_KIND_MISMATCH = "clock_kind_mismatch"

_VERDICT_KEYS = {
    ORDER_BEFORE: "core.device_clock.verdict.before",
    ORDER_AFTER: "core.device_clock.verdict.after",
    ORDER_SAME: "core.device_clock.verdict.same",
    ORDER_UNCERTAIN: "core.device_clock.verdict.uncertain",
    ORDER_REFUSED: "core.device_clock.verdict.refused",
}

_REASON_KEYS = {
    REASON_EXACT: "core.device_clock.reason.exact",
    REASON_WITHIN_UNCERTAINTY: "core.device_clock.reason.within_uncertainty",
    REASON_UNCERTAINTY_UNKNOWN: "core.device_clock.reason.uncertainty_unknown",
    REASON_MONOTONIC_LOCAL: "core.device_clock.reason.monotonic_local",
    REASON_MONOTONIC_CROSS_DEVICE:
        "core.device_clock.reason.monotonic_cross_device",
    REASON_CLOCK_KIND_MISMATCH: "core.device_clock.reason.clock_kind_mismatch",
}

_CONCLUSION_KEYS = {
    ORDER_BEFORE: "core.device_clock.conclusion.before",
    ORDER_AFTER: "core.device_clock.conclusion.after",
    ORDER_SAME: "core.device_clock.conclusion.same",
    ORDER_UNCERTAIN: "core.device_clock.conclusion.uncertain",
    ORDER_REFUSED: "core.device_clock.conclusion.refused",
}

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_US_PER_S = 1_000_000
_US_PER_MS = 1000


# ── 文案：第一个形参必须是 msg_key ─────────────────────────────

_FALLBACK_HITS = 0


def fallback_hits() -> int:
    """累计「``t()`` 未命中、改走本模块 zh 词条」的次数，供 i18n 收口核对。"""
    return int(_FALLBACK_HITS)


def _msg(msg_key: str, **kw: Any) -> str:
    """取当前语言文案；key 尚未并入 ``i18n.py`` 时退回本模块词条的 zh。

    第一个形参刻意叫 ``msg_key`` 而不是 ``key``：调用方常带 ``key=`` 占位符，
    同名会让 ``**kw`` 与位置参数撞车（本项目已多次踩到
    ``TypeError: got multiple values for argument 'key'``）。
    """
    global _FALLBACK_HITS
    text = None
    try:
        from ..i18n import t                      # 延迟导入，避免与配置成环
        got = t(msg_key, **kw)
        if got and got != msg_key:
            text = got
    except Exception:                             # noqa: BLE001 - i18n 故障不能拖垮对齐
        text = None
    if text is None:
        _FALLBACK_HITS += 1
        table = I18N_ENTRIES.get(msg_key) or {}
        text = table.get("zh") or table.get("en") or msg_key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def verdict_text(verdict: Any) -> str:
    """顺序结论 -> 当前语言文案；未知结论原样返回（不吞信息）。"""
    text = verdict if isinstance(verdict, str) else ""
    msg_key = _VERDICT_KEYS.get(text)
    return _msg(msg_key) if msg_key else text


def reason_text(reason: Any) -> str:
    """结论依据 -> 当前语言文案；未知依据原样返回。"""
    text = reason if isinstance(reason, str) else ""
    msg_key = _REASON_KEYS.get(text)
    return _msg(msg_key) if msg_key else text


def _as_text(value: Any, limit: int = 80) -> str:
    """把任意值压成一段短文本；``repr`` 自己炸了也不能让对齐炸掉。"""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = repr(value)
        except Exception:                         # noqa: BLE001
            return "<unrepr-able>"
    if len(text) > limit:
        return text[:limit] + "…"
    return text


def _utc_text(moment: datetime) -> str:
    """UTC 时刻的唯一写法：``...+00:00``，微秒按解析结果保留。"""
    return moment.astimezone(timezone.utc).isoformat()


# ── 整数毫秒口径（禁 round）───────────────────────────────────

def _delta_us(later: datetime, earlier: datetime) -> int:
    """``later - earlier`` 的精确整数微秒数（不经过浮点）。"""
    delta = later - earlier
    return int((delta.days * 86400 + delta.seconds) * _US_PER_S
               + delta.microseconds)


def _signed_ms(total_us: int) -> int:
    """精确微秒 -> 带符号整数毫秒（向零截断）。"""
    negative = total_us < 0
    whole, _rem = divmod(abs(int(total_us)), _US_PER_MS)
    return -whole if negative else whole


def _epoch_ms(moment: datetime) -> int:
    """UTC 时刻 -> epoch 毫秒；仅供展示，不参与比较（比较走精确时刻）。"""
    return _signed_ms(_delta_us(moment, _EPOCH))


def _magnitude_ms(total_us: int) -> Tuple[int, int]:
    """非负微秒 -> ``(整毫秒, 余微秒)``；用 ``divmod``，不用 ``round``。"""
    return divmod(abs(int(total_us)), _US_PER_MS)


# ── 入参校验 ──────────────────────────────────────────────────

def _check_name(kind: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DeviceClockError("core.device_clock.err.name",
                               field=kind, value=_as_text(value))
    return value


def _check_int(kind: str, value: Any, *, allow_none: bool = False,
               minimum: Optional[int] = None) -> Optional[int]:
    """只认 ``int``；``bool`` 是 ``int`` 子类但在这里必须拒绝。"""
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeviceClockError("core.device_clock.err.int_field",
                               field=kind, value=_as_text(value))
    if minimum is not None and value < minimum:
        raise DeviceClockError("core.device_clock.err.range",
                               field=kind, value=int(value), min=int(minimum))
    return int(value)


def _check_reading(value: Any) -> Any:
    """单调钟读数只认有限数值；``bool``/``NaN``/``∞`` 一律拒绝。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DeviceClockError("core.device_clock.err.monotonic_value",
                               value=_as_text(value))
    if isinstance(value, float) and not math.isfinite(value):
        raise DeviceClockError("core.device_clock.err.monotonic_value",
                               value=_as_text(value))
    return value


# ── 错误 ──────────────────────────────────────────────────────

class DeviceClockError(ValueError):
    """入参/契约错误；消息按当前语言渲染，``msg_key`` 保留机器码。"""

    def __init__(self, msg_key: str, **params: Any) -> None:
        self.msg_key = msg_key
        self.params = dict(params)
        super().__init__(_msg(msg_key, **params))


# ── 设备时钟元数据 ────────────────────────────────────────────

@dataclass(frozen=True)
class DeviceClock:
    """一台设备的时钟估计。

    ``offset_ms``：本机墙钟相对参考时基的估计偏移，可为负。
    ``uncertainty_ms``：**墙钟校正的误差界**（NTP 同步、时钟漂移），因此只对
    墙钟比较有意义；单调钟读数是本机计数器精确值，其不确定性不来自校正，
    同设备比较不使用本字段。``None`` 表示**未知**（不是 0）。
    """

    device: str
    offset_ms: int = 0
    uncertainty_ms: Optional[int] = None

    def __post_init__(self) -> None:
        _check_name("device", self.device)
        _check_int("offset_ms", self.offset_ms)
        _check_int("uncertainty_ms", self.uncertainty_ms,
                   allow_none=True, minimum=0)

    @property
    def uncertainty_known(self) -> bool:
        """是否给出了不确定度；``None`` 与 ``0`` 在这里必须分开。"""
        return self.uncertainty_ms is not None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "device": self.device,
            "offset_ms": int(self.offset_ms),
            "uncertainty_ms": (None if self.uncertainty_ms is None
                               else int(self.uncertainty_ms)),
        }


@dataclass(frozen=True)
class Observation:
    """一条观测：哪台设备、用哪种时钟、读到什么。

    墙钟 ``ts`` 接受 :func:`parse_ts` 的全部形态；单调钟 ``ts`` 只认有限数值，
    且只有**同一设备**内部比较大小才有意义。
    """

    device: str
    clock: str
    ts: Any

    def __post_init__(self) -> None:
        _check_name("device", self.device)
        if self.clock not in CLOCK_KINDS:
            raise DeviceClockError("core.device_clock.err.clock_kind",
                                   value=_as_text(self.clock))

    @property
    def is_wall(self) -> bool:
        return self.clock == CLOCK_WALL

    @property
    def is_monotonic(self) -> bool:
        return self.clock == CLOCK_MONOTONIC

    def to_dict(self) -> Dict[str, Any]:
        return {"device": self.device, "clock": self.clock,
                "ts": _as_text(self.ts)}


# ── 结论结构 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class PairOrder:
    """两个观测的先后结论。

    ``verdict`` 只有五种：``before`` / ``after`` / ``same`` /
    ``ordering_uncertain`` / ``refused``。
    ``delta_ms = (left 校正后时刻) − (right 校正后时刻)``：正值表示 left 更晚，
    负值表示 right 更晚；本字段是**有符号**差值，不是绝对差。
    ``possible_low_ms`` / ``possible_high_ms`` 是「左减右」可能落点的**闭区间**，
    只作展示（精确判定走微秒），亚毫秒按向下取整丢失。
    """

    left_device: str
    right_device: str
    left_ts: str
    right_ts: str
    left_clock: str
    right_clock: str
    verdict: str
    reason: str
    delta_ms: Optional[int] = None
    uncertainty_ms: Optional[int] = None
    possible_low_ms: Optional[int] = None
    possible_high_ms: Optional[int] = None
    left_position: Optional[int] = None
    right_position: Optional[int] = None
    # 派生字段：由 verdict 推出，声明在最末，使 to_dict() 的 key 集合等于字段集合。
    determinate: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "determinate",
            self.verdict in (ORDER_BEFORE, ORDER_AFTER, ORDER_SAME))

    @property
    def label_left(self) -> str:
        return "%s@%s" % (self.left_device, self.left_ts)

    @property
    def label_right(self) -> str:
        return "%s@%s" % (self.right_device, self.right_ts)

    def conclusion(self) -> str:
        """一句人话结论（走 i18n）；不确定/拒绝时把依据一并说清。"""
        tail = _msg_key_for_verdict(self.verdict)
        return _msg(tail, left=self.label_left, right=self.label_right,
                    reason=reason_text(self.reason))

    def to_dict(self) -> Dict[str, Any]:
        """key 顺序即字段声明顺序；``determinate`` 是声明在最末的派生字段。"""
        return asdict(self)


def _msg_key_for_verdict(verdict: str) -> str:
    return _CONCLUSION_KEYS.get(verdict,
                                "core.device_clock.conclusion.refused")


@dataclass(frozen=True)
class ClockStepBack:
    """同一设备墙钟回拨：``index`` 是后一条观测在输入里的下标。

    ``rollback_ms`` 是给人看的整数毫秒，``rollback_us`` 是判定用的精确值；
    亚毫秒回拨在 ``rollback_ms`` 里显示为 0，但 ``rollback_us`` 非零，因此
    「0 毫秒」不等于「没有回拨」。
    """

    device: str
    prev_index: int
    index: int
    prev_ts: str
    curr_ts: str
    rollback_ms: int
    rollback_us: int

    def summary(self) -> str:
        return _msg("core.device_clock.issue.step_back",
                    device=self.device, prev_index=int(self.prev_index),
                    index=int(self.index), prev_ts=self.prev_ts,
                    curr_ts=self.curr_ts, rollback_ms=int(self.rollback_ms))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Disorder:
    """跨设备合并后的乱序：输入里后一条的校正时刻反而更早。

    ``prev_position`` / ``curr_position`` 是两条观测在合并结果里的位置，
    ``prev_index`` / ``curr_index`` 是它们在原始输入里的下标。
    """

    prev_index: int
    curr_index: int
    prev_device: str
    curr_device: str
    prev_ts: str
    curr_ts: str
    prev_position: int
    curr_position: int
    step_ms: int
    step_us: int

    def summary(self) -> str:
        return _msg("core.device_clock.issue.disorder",
                    prev_device=self.prev_device,
                    curr_device=self.curr_device,
                    prev_index=int(self.prev_index),
                    curr_index=int(self.curr_index),
                    prev_ts=self.prev_ts, curr_ts=self.curr_ts,
                    prev_position=int(self.prev_position),
                    curr_position=int(self.curr_position))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RefusedObservation:
    """无法并入墙钟时间轴的观测（目前是单调钟）；保留原样，只说明原因。"""

    index: int
    device: str
    clock: str
    reading: str
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AlignedEvent:
    """合并后时间轴上的一条墙钟观测。"""

    index: int
    position: int
    device: str
    clock: str
    ts_utc: str
    instant_ms: int
    offset_ms: int
    uncertainty_ms: Optional[int]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AlignStats:
    """计数字段全部是 ``int``（布尔不计入）。"""

    total: int = 0
    wall: int = 0
    monotonic: int = 0
    merged: int = 0
    refused: int = 0
    step_backs: int = 0
    out_of_order: int = 0
    adjacent_pairs: int = 0
    uncertain_pairs: int = 0

    def to_dict(self) -> Dict[str, int]:
        return {k: int(v) for k, v in asdict(self).items()}


@dataclass(frozen=True)
class Alignment:
    """一次对齐的完整结果；所有异常都有明细，不吞。"""

    events: Tuple[AlignedEvent, ...] = ()
    adjacent: Tuple[PairOrder, ...] = ()
    uncertain_pairs: Tuple[PairOrder, ...] = ()
    refused: Tuple[RefusedObservation, ...] = ()
    step_backs: Tuple[ClockStepBack, ...] = ()
    out_of_order: Tuple[Disorder, ...] = ()
    stats: AlignStats = AlignStats()

    @property
    def empty(self) -> bool:
        return not self.events

    @property
    def fully_determined(self) -> bool:
        """所有相邻对都给了确定结论，才算是「可以放心排」。"""
        return not self.uncertain_pairs

    def summary(self) -> str:
        """一行摘要（走 i18n）。"""
        return _msg("core.device_clock.summary",
                    total=int(self.stats.total),
                    wall=int(self.stats.wall),
                    monotonic=int(self.stats.monotonic),
                    merged=int(self.stats.merged),
                    step_backs=int(self.stats.step_backs),
                    out_of_order=int(self.stats.out_of_order),
                    uncertain=int(self.stats.uncertain_pairs))

    def to_dict(self) -> Dict[str, Any]:
        """确定性快照：字段顺序固定，明细全部按输入下标升序。"""
        return {
            "stats": self.stats.to_dict(),
            "events": [e.to_dict() for e in self.events],
            "adjacent": [p.to_dict() for p in self.adjacent],
            "uncertain_pairs": [p.to_dict() for p in self.uncertain_pairs],
            "refused": [r.to_dict() for r in self.refused],
            "step_backs": [s.to_dict() for s in self.step_backs],
            "out_of_order": [d.to_dict() for d in self.out_of_order],
        }


# ── 预处理：解析一次，后面都复用 ──────────────────────────────

@dataclass(frozen=True)
class _Prepared:
    index: int
    obs: Observation
    meta: DeviceClock
    ts_text: str
    raw_instant: Optional[datetime]
    instant: Optional[datetime]
    reading: Any


def _clock_of(device: str, clocks: _MappingABC) -> DeviceClock:
    """取设备元数据；缺失或类型不对都显式报错，不默认成「零偏移、精确」。"""
    try:
        meta = clocks.get(device)
    except Exception as exc:                      # noqa: BLE001 - 匿名 Mapping 可能抛错
        raise DeviceClockError("core.device_clock.err.unknown_device",
                               device=device) from exc
    if not isinstance(meta, DeviceClock):
        raise DeviceClockError("core.device_clock.err.unknown_device",
                               device=device)
    return meta


def _prepare_one(index: int, obs: Any, clocks: _MappingABC) -> _Prepared:
    if not isinstance(obs, Observation):
        raise DeviceClockError("core.device_clock.err.observations_type",
                               index=int(index),
                               type=type(obs).__name__)
    meta = _clock_of(obs.device, clocks)
    if obs.is_monotonic:
        if meta.uncertainty_ms:
            warnings.warn(
                _msg("core.device_clock.warn.monotonic_uncertainty",
                     device=obs.device,
                     uncertainty_ms=int(meta.uncertainty_ms)),
                UserWarning, stacklevel=2)
        reading = _check_reading(obs.ts)
        return _Prepared(index=int(index), obs=obs, meta=meta,
                         ts_text=_as_text(reading), raw_instant=None,
                         instant=None, reading=reading)
    parsed = parse_ts(obs.ts)
    if parsed.status == STATUS_TZ_NAIVE:
        raise DeviceClockError("core.device_clock.err.tz_naive",
                               index=int(index), device=obs.device,
                               value=parsed.text)
    if parsed.status == STATUS_TS_INVALID:
        raise DeviceClockError("core.device_clock.err.ts_invalid",
                               index=int(index), device=obs.device,
                               value=parsed.text)
    if parsed.instant is None:
        raise DeviceClockError("core.device_clock.err.ts_invalid",
                               index=int(index), device=obs.device,
                               value=parsed.text)
    corrected = parsed.instant + timedelta(milliseconds=int(meta.offset_ms))
    return _Prepared(index=int(index), obs=obs, meta=meta,
                     ts_text=_utc_text(parsed.instant),
                     raw_instant=parsed.instant, instant=corrected,
                     reading=None)


def _prepare(observations: Any, clocks: Any) -> List[_Prepared]:
    if not isinstance(clocks, _MappingABC):
        raise DeviceClockError("core.device_clock.err.clocks_type",
                               type=type(clocks).__name__)
    if isinstance(observations, (str, bytes)) or not hasattr(
            observations, "__iter__"):
        raise DeviceClockError("core.device_clock.err.observations_type",
                               index=-1, type=type(observations).__name__)
    try:
        items = list(observations)
    except TypeError as exc:
        raise DeviceClockError("core.device_clock.err.observations_type",
                               index=-1,
                               type=type(observations).__name__) from exc
    return [_prepare_one(index, obs, clocks)
            for index, obs in enumerate(items)]


# ── 两两比较 ──────────────────────────────────────────────────

def _wall_pair(left: _Prepared, right: _Prepared) -> PairOrder:
    """墙钟对墙钟：先加偏移，再看时间差是否落在闭区间 ``[-u, +u]`` 内。"""
    diff_us = _delta_us(left.instant, right.instant)
    u_left = left.meta.uncertainty_ms
    u_right = right.meta.uncertainty_ms
    total = None if (u_left is None or u_right is None) else int(u_left + u_right)
    low = high = None
    if total is None:
        verdict = ORDER_UNCERTAIN
        reason = REASON_UNCERTAINTY_UNKNOWN
    else:
        total_us = total * _US_PER_MS
        low = _signed_ms(diff_us - total_us)
        high = _signed_ms(diff_us + total_us)
        if abs(diff_us) <= total_us:
            verdict = ORDER_UNCERTAIN
            reason = REASON_WITHIN_UNCERTAINTY
        elif diff_us < 0:
            verdict = ORDER_BEFORE
            reason = REASON_EXACT
        else:
            verdict = ORDER_AFTER
            reason = REASON_EXACT
    return PairOrder(
        left_device=left.obs.device, right_device=right.obs.device,
        left_ts=left.ts_text, right_ts=right.ts_text,
        left_clock=left.obs.clock, right_clock=right.obs.clock,
        verdict=verdict, reason=reason,
        delta_ms=_signed_ms(diff_us), uncertainty_ms=total,
        possible_low_ms=low, possible_high_ms=high)


def _pair(left: _Prepared, right: _Prepared) -> PairOrder:
    """按时钟种类分流；跨设备单调钟一律 ``refused``，这是本模块的底线。"""
    same_device = left.obs.device == right.obs.device
    both_monotonic = left.obs.is_monotonic and right.obs.is_monotonic
    if both_monotonic and not same_device:
        return PairOrder(
            left_device=left.obs.device, right_device=right.obs.device,
            left_ts=left.ts_text, right_ts=right.ts_text,
            left_clock=left.obs.clock, right_clock=right.obs.clock,
            verdict=ORDER_REFUSED, reason=REASON_MONOTONIC_CROSS_DEVICE)
    if both_monotonic:
        if left.reading < right.reading:
            verdict = ORDER_BEFORE
        elif left.reading > right.reading:
            verdict = ORDER_AFTER
        else:
            verdict = ORDER_SAME
        return PairOrder(
            left_device=left.obs.device, right_device=right.obs.device,
            left_ts=left.ts_text, right_ts=right.ts_text,
            left_clock=left.obs.clock, right_clock=right.obs.clock,
            verdict=verdict, reason=REASON_MONOTONIC_LOCAL)
    if left.obs.is_monotonic or right.obs.is_monotonic:
        return PairOrder(
            left_device=left.obs.device, right_device=right.obs.device,
            left_ts=left.ts_text, right_ts=right.ts_text,
            left_clock=left.obs.clock, right_clock=right.obs.clock,
            verdict=ORDER_REFUSED, reason=REASON_CLOCK_KIND_MISMATCH)
    return _wall_pair(left, right)


def compare_observations(left: Observation, right: Observation,
                         clocks: _MappingABC) -> PairOrder:
    """比较两个观测的先后（只读，不改入参）。

    - 跨设备单调钟：``refused`` / ``monotonic_cross_device``，**不硬排**；
    - 同设备单调钟：只比读数大小，不换算成时间；
    - 墙钟对墙钟：加偏移后比较，时间差落在两条不确定度之和（闭区间）以内
      就是 ``ordering_uncertain``；任一侧 ``uncertainty_ms=None`` 同样不确定；
    - 墙钟与单调钟混比：``refused`` / ``clock_kind_mismatch``。
    """
    prepared_left = _prepare_one(0, left, clocks)
    prepared_right = _prepare_one(1, right, clocks)
    return _pair(prepared_left, prepared_right)


# ── 回拨与乱序 ────────────────────────────────────────────────

def _step_backs(prepared: List[_Prepared]) -> Tuple[ClockStepBack, ...]:
    """按输入顺序逐设备看相邻墙钟观测；后一条更早就是回拨。"""
    last: Dict[str, _Prepared] = {}
    found: List[ClockStepBack] = []
    for item in prepared:
        if not item.obs.is_wall:
            continue
        prev = last.get(item.obs.device)
        if prev is not None and item.raw_instant < prev.raw_instant:
            rollback_us = _delta_us(prev.raw_instant, item.raw_instant)
            rollback_ms, _rem = _magnitude_ms(rollback_us)
            found.append(ClockStepBack(
                device=item.obs.device,
                prev_index=int(prev.index), index=int(item.index),
                prev_ts=prev.ts_text, curr_ts=item.ts_text,
                rollback_ms=int(rollback_ms),
                rollback_us=int(rollback_us)))
        last[item.obs.device] = item
    return tuple(found)


def detect_step_backs(observations: Any,
                      clocks: _MappingABC) -> Tuple[ClockStepBack, ...]:
    """只做回拨检测：返回每一条 ``ClockStepBack``，按输入下标升序。

    只检查墙钟；单调钟按定义不该回退，若调用方给了回退读数，会在
    :func:`align` 里被当作不可并入时间轴的对象列进 ``refused``。
    """
    return _step_backs(_prepare(observations, clocks))


def _disorders(wall: List[_Prepared],
               positions: Dict[int, int]) -> Tuple[Disorder, ...]:
    """按输入顺序看相邻墙钟观测：跨设备且校正时刻回退 -> 乱序。

    同设备的回退属于 :class:`ClockStepBack`，这里跳过，避免同一事实报两遍。
    """
    found: List[Disorder] = []
    for prev, curr in zip(wall, wall[1:]):
        if prev.obs.device == curr.obs.device:
            continue
        if curr.instant < prev.instant:
            step_us = _delta_us(prev.instant, curr.instant)
            step_ms, _rem = _magnitude_ms(step_us)
            found.append(Disorder(
                prev_index=int(prev.index), curr_index=int(curr.index),
                prev_device=prev.obs.device, curr_device=curr.obs.device,
                prev_ts=prev.ts_text, curr_ts=curr.ts_text,
                prev_position=int(positions[prev.index]),
                curr_position=int(positions[curr.index]),
                step_ms=int(step_ms), step_us=int(step_us)))
    return tuple(found)


# ── 主入口 ────────────────────────────────────────────────────

def align(observations: Any, clocks: _MappingABC) -> Alignment:
    """把墙钟观测合并到一条时间轴，并如实列出说不清的地方。

    只有 ``ok`` 的墙钟观测会被合并；``tz_naive`` / ``ts_invalid`` 直接抛
    :class:`DeviceClockError`，不猜本地时区、不回填当前时间。单调钟观测保留
    在 ``refused`` 里并注明 ``monotonic_cross_device``——它们不能与墙钟同轴。
    空输入返回空结果，不报错。
    """
    prepared = _prepare(observations, clocks)
    wall = [item for item in prepared if item.obs.is_wall]
    mono = [item for item in prepared if item.obs.is_monotonic]
    ordered_wall = sorted(wall, key=lambda item: (item.instant, item.index))
    positions = {item.index: pos for pos, item in enumerate(ordered_wall)}

    events = tuple(
        AlignedEvent(
            index=int(item.index), position=int(pos),
            device=item.obs.device, clock=item.obs.clock,
            ts_utc=item.ts_text, instant_ms=_epoch_ms(item.instant),
            offset_ms=int(item.meta.offset_ms),
            uncertainty_ms=item.meta.uncertainty_ms)
        for pos, item in enumerate(ordered_wall))

    adjacent: List[PairOrder] = []
    for left, right in zip(ordered_wall, ordered_wall[1:]):
        adjacent.append(replace(
            _pair(left, right),
            left_position=int(positions[left.index]),
            right_position=int(positions[right.index])))
    uncertain = tuple(pair for pair in adjacent
                      if pair.verdict == ORDER_UNCERTAIN)

    refused = tuple(
        RefusedObservation(
            index=int(item.index), device=item.obs.device,
            clock=item.obs.clock, reading=item.ts_text,
            reason=REASON_MONOTONIC_CROSS_DEVICE)
        for item in mono)
    step_backs = _step_backs(prepared)
    disorders = _disorders(wall, positions)

    stats = AlignStats(
        total=len(prepared), wall=len(wall), monotonic=len(mono),
        merged=len(events), refused=len(refused),
        step_backs=len(step_backs), out_of_order=len(disorders),
        adjacent_pairs=len(adjacent), uncertain_pairs=len(uncertain))
    return Alignment(
        events=events, adjacent=tuple(adjacent),
        uncertain_pairs=uncertain, refused=refused,
        step_backs=step_backs, out_of_order=disorders, stats=stats)


# ── i18n 词条（十语种，占位符跨语种一致）──────────────────────

I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.device_clock.err.name": {
        "zh": "字段 {field} 必须是非空字符串，收到 {value}",
        "en": "field {field} must be a non-empty string, got {value}",
        "ja": "フィールド {field} は空でない文字列である必要があります（受信値 {value}）",
        "ko": "필드 {field}는 비어 있지 않은 문자열이어야 합니다(수신값 {value})",
        "es": "el campo {field} debe ser una cadena no vacía; se recibió {value}",
        "fr": "le champ {field} doit être une chaîne non vide ; reçu {value}",
        "de": "Feld {field} muss eine nicht leere Zeichenkette sein, erhalten: {value}",
        "ru": "поле {field} должно быть непустой строкой, получено {value}",
        "pt": "o campo {field} deve ser uma string não vazia; recebido {value}",
        "zh-TW": "欄位 {field} 必須是非空字串，收到 {value}",
    },
    "core.device_clock.err.int_field": {
        "zh": "字段 {field} 必须是整数，收到 {value}",
        "en": "field {field} must be an integer, got {value}",
        "ja": "フィールド {field} は整数である必要があります（受信値 {value}）",
        "ko": "필드 {field}는 정수여야 합니다(수신값 {value})",
        "es": "el campo {field} debe ser un entero; se recibió {value}",
        "fr": "le champ {field} doit être un entier ; reçu {value}",
        "de": "Feld {field} muss eine ganze Zahl sein, erhalten: {value}",
        "ru": "поле {field} должно быть целым числом, получено {value}",
        "pt": "o campo {field} deve ser um inteiro; recebido {value}",
        "zh-TW": "欄位 {field} 必須是整數，收到 {value}",
    },
    "core.device_clock.err.range": {
        "zh": "字段 {field} 不能小于 {min}，收到 {value}",
        "en": "field {field} must not be less than {min}, got {value}",
        "ja": "フィールド {field} は {min} 未満にできません（受信値 {value}）",
        "ko": "필드 {field}는 {min}보다 작을 수 없습니다(수신값 {value})",
        "es": "el campo {field} no puede ser menor que {min}; se recibió {value}",
        "fr": "le champ {field} ne peut pas être inférieur à {min} ; reçu {value}",
        "de": "Feld {field} darf nicht kleiner als {min} sein, erhalten: {value}",
        "ru": "поле {field} не может быть меньше {min}, получено {value}",
        "pt": "o campo {field} não pode ser menor que {min}; recebido {value}",
        "zh-TW": "欄位 {field} 不能小於 {min}，收到 {value}",
    },
    "core.device_clock.err.monotonic_value": {
        "zh": "单调时钟读数必须是有限数值，收到 {value}",
        "en": "a monotonic reading must be a finite number, got {value}",
        "ja": "単調時計の読み取り値は有限の数値である必要があります（受信値 {value}）",
        "ko": "단조 시계 판독값은 유한한 숫자여야 합니다(수신값 {value})",
        "es": "la lectura de un reloj monótono debe ser un número finito; se recibió {value}",
        "fr": "une lecture d'horloge monotone doit être un nombre fini ; reçu {value}",
        "de": "Der Wert einer monotonen Uhr muss eine endliche Zahl sein, erhalten: {value}",
        "ru": "показание монотонных часов должно быть конечным числом, получено {value}",
        "pt": "a leitura de um relógio monotônico deve ser um número finito; recebido {value}",
        "zh-TW": "單調時鐘讀數必須是有限數值，收到 {value}",
    },
    "core.device_clock.err.clock_kind": {
        "zh": "未知的时钟种类：{value}（只接受 wall / monotonic）",
        "en": "unknown clock kind: {value} (only wall / monotonic)",
        "ja": "未知の時計種別：{value}（wall / monotonic のみ）",
        "ko": "알 수 없는 시계 종류: {value}(wall / monotonic만 허용)",
        "es": "tipo de reloj desconocido: {value} (solo wall / monotonic)",
        "fr": "type d'horloge inconnu : {value} (seulement wall / monotonic)",
        "de": "unbekannte Uhrart: {value} (nur wall / monotonic)",
        "ru": "неизвестный тип часов: {value} (только wall / monotonic)",
        "pt": "tipo de relógio desconhecido: {value} (apenas wall / monotonic)",
        "zh-TW": "未知的時鐘種類：{value}（只接受 wall / monotonic）",
    },
    "core.device_clock.warn.monotonic_uncertainty": {
        "zh": "设备 {device} 的不确定度 {uncertainty_ms} 毫秒只作用于墙钟，对单调钟观测不生效（单调钟读数是本机计数器精确值）",
        "en": "uncertainty {uncertainty_ms} ms on {device} applies to the wall clock only and has no effect on a monotonic observation (monotonic readings are exact local counter values)",
        "ja": "デバイス {device} の不確かさ {uncertainty_ms} ミリ秒は壁時計にのみ適用され、単調時計の観測には効きません（単調時計の読み取り値はローカルカウンターの正確な値です）",
        "ko": "장치 {device}의 불확도 {uncertainty_ms}밀리초는 벽시계에만 적용되며 단조 시계 관측에는 효과가 없습니다(단조 시계 판독값은 로컬 카운터의 정확한 값입니다)",
        "es": "la incertidumbre de {uncertainty_ms} ms de {device} solo se aplica al reloj de pared y no afecta a una observación monótona (las lecturas monótonas son valores exactos del contador local)",
        "fr": "l'incertitude de {uncertainty_ms} ms sur {device} ne s'applique qu'à l'horloge murale et n'a aucun effet sur une observation monotone (les lectures monotones sont des valeurs exactes du compteur local)",
        "de": "Die Unsicherheit von {uncertainty_ms} ms für {device} gilt nur für die Wanduhr und hat keine Wirkung auf eine monotone Beobachtung (monotone Werte sind exakte lokale Zählerstände)",
        "ru": "неопределённость {uncertainty_ms} мс для {device} относится только к настенным часам и не влияет на монотонное наблюдение (показания монотонных часов — точные значения локального счётчика)",
        "pt": "a incerteza de {uncertainty_ms} ms em {device} aplica-se apenas ao relógio de parede e não afeta uma observação monotônica (leituras monotônicas são valores exatos do contador local)",
        "zh-TW": "裝置 {device} 的不確定度 {uncertainty_ms} 毫秒只作用於牆鐘，對單調鐘觀測不生效（單調鐘讀數是本機計數器的精確值）",
    },
    "core.device_clock.err.unknown_device": {
        "zh": "设备 {device} 没有时钟元数据，先给它一个 DeviceClock",
        "en": "device {device} has no clock metadata; provide a DeviceClock first",
        "ja": "デバイス {device} に時計メタデータがありません。先に DeviceClock を渡してください",
        "ko": "장치 {device}에 시계 메타데이터가 없습니다. 먼저 DeviceClock을 주세요",
        "es": "el dispositivo {device} no tiene metadatos de reloj; proporcione primero un DeviceClock",
        "fr": "l'appareil {device} n'a pas de métadonnées d'horloge ; fournissez d'abord un DeviceClock",
        "de": "Gerät {device} hat keine Uhr-Metadaten; zuerst ein DeviceClock angeben",
        "ru": "у устройства {device} нет метаданных часов; сначала передайте DeviceClock",
        "pt": "o dispositivo {device} não tem metadados de relógio; forneça um DeviceClock primeiro",
        "zh-TW": "裝置 {device} 沒有時鐘中繼資料，先給它一個 DeviceClock",
    },
    "core.device_clock.err.observations_type": {
        "zh": "第 {index} 条观测不是 Observation：{type}",
        "en": "observation {index} is not an Observation: {type}",
        "ja": "{index} 番目の観測が Observation ではない：{type}",
        "ko": "{index}번째 관측이 Observation이 아님: {type}",
        "es": "la observación {index} no es una Observation: {type}",
        "fr": "l'observation {index} n'est pas une Observation : {type}",
        "de": "Beobachtung {index} ist kein Observation: {type}",
        "ru": "наблюдение {index} не является Observation: {type}",
        "pt": "a observação {index} não é uma Observation: {type}",
        "zh-TW": "第 {index} 條觀測不是 Observation：{type}",
    },
    "core.device_clock.err.clocks_type": {
        "zh": "clocks 必须是设备名到 DeviceClock 的映射，收到 {type}",
        "en": "clocks must map device names to DeviceClock, got {type}",
        "ja": "clocks はデバイス名から DeviceClock へのマッピングである必要があります（受信値 {type}）",
        "ko": "clocks는 장치 이름에서 DeviceClock으로의 매핑이어야 합니다(수신값 {type})",
        "es": "clocks debe asignar nombres de dispositivo a DeviceClock; se recibió {type}",
        "fr": "clocks doit associer des noms d'appareil à DeviceClock ; reçu {type}",
        "de": "clocks muss Gerätenamen auf DeviceClock abbilden, erhalten: {type}",
        "ru": "clocks должен сопоставлять имена устройств с DeviceClock, получено {type}",
        "pt": "clocks deve mapear nomes de dispositivo para DeviceClock; recebido {type}",
        "zh-TW": "clocks 必須是裝置名到 DeviceClock 的映射，收到 {type}",
    },
    "core.device_clock.err.tz_naive": {
        "zh": "没带时区的时间不许参与跨设备排序：第 {index} 条（{device}，{value}）",
        "en": "a timestamp without a timezone cannot join cross-device ordering: observation {index} ({device}, {value})",
        "ja": "タイムゾーンのない時刻はデバイス間の整列に参加できません：{index} 番目（{device}、{value}）",
        "ko": "시간대가 없는 시각은 장치 간 정렬에 참여할 수 없습니다: {index}번째({device}, {value})",
        "es": "una hora sin zona horaria no puede participar en el orden entre dispositivos: observación {index} ({device}, {value})",
        "fr": "une heure sans fuseau ne peut pas participer à l'ordre entre appareils : observation {index} ({device}, {value})",
        "de": "Eine Zeit ohne Zeitzone darf nicht an der geräteübergreifenden Reihenfolge teilnehmen: Beobachtung {index} ({device}, {value})",
        "ru": "время без часового пояса не может участвовать в упорядочении между устройствами: наблюдение {index} ({device}, {value})",
        "pt": "uma hora sem fuso horário não pode participar da ordenação entre dispositivos: observação {index} ({device}, {value})",
        "zh-TW": "沒帶時區的時間不許參與跨裝置排序：第 {index} 條（{device}，{value}）",
    },
    "core.device_clock.err.ts_invalid": {
        "zh": "第 {index} 条观测的时间戳非法（{device}，{value}）",
        "en": "observation {index} has an invalid timestamp ({device}, {value})",
        "ja": "{index} 番目の観測のタイムスタンプが不正です（{device}、{value}）",
        "ko": "{index}번째 관측의 타임스탬프가 잘못되었습니다({device}, {value})",
        "es": "la observación {index} tiene una marca de tiempo inválida ({device}, {value})",
        "fr": "l'observation {index} a un horodatage invalide ({device}, {value})",
        "de": "Beobachtung {index} hat einen ungültigen Zeitstempel ({device}, {value})",
        "ru": "у наблюдения {index} неверная метка времени ({device}, {value})",
        "pt": "a observação {index} tem um carimbo de tempo inválido ({device}, {value})",
        "zh-TW": "第 {index} 條觀測的時間戳非法（{device}，{value}）",
    },
    "core.device_clock.verdict.before": {
        "zh": "左事件早于右事件",
        "en": "left event is before right event",
        "ja": "左の事象が右の事象より前",
        "ko": "왼쪽 사건이 오른쪽 사건보다 앞섬",
        "es": "el evento izquierdo es anterior al derecho",
        "fr": "l'événement gauche précède l'événement droit",
        "de": "Das linke Ereignis liegt vor dem rechten",
        "ru": "левое событие раньше правого",
        "pt": "o evento esquerdo é anterior ao direito",
        "zh-TW": "左事件早於右事件",
    },
    "core.device_clock.verdict.after": {
        "zh": "左事件晚于右事件",
        "en": "left event is after right event",
        "ja": "左の事象が右の事象より後",
        "ko": "왼쪽 사건이 오른쪽 사건보다 뒤",
        "es": "el evento izquierdo es posterior al derecho",
        "fr": "l'événement gauche suit l'événement droit",
        "de": "Das linke Ereignis liegt nach dem rechten",
        "ru": "левое событие позже правого",
        "pt": "o evento esquerdo é posterior ao direito",
        "zh-TW": "左事件晚於右事件",
    },
    "core.device_clock.verdict.same": {
        "zh": "两个观测指向同一时刻",
        "en": "both observations point to the same instant",
        "ja": "2 つの観測は同じ時点を指す",
        "ko": "두 관측이 같은 시각을 가리킴",
        "es": "ambas observaciones apuntan al mismo instante",
        "fr": "les deux observations désignent le même instant",
        "de": "Beide Beobachtungen zeigen denselben Zeitpunkt",
        "ru": "оба наблюдения указывают на один момент",
        "pt": "as duas observações apontam para o mesmo instante",
        "zh-TW": "兩個觀測指向同一時刻",
    },
    "core.device_clock.verdict.uncertain": {
        "zh": "无法确定先后",
        "en": "ordering cannot be determined",
        "ja": "前後関係を確定できない",
        "ko": "선후 관계를 확정할 수 없음",
        "es": "no se puede determinar el orden",
        "fr": "l'ordre ne peut pas être déterminé",
        "de": "Die Reihenfolge lässt sich nicht bestimmen",
        "ru": "порядок определить нельзя",
        "pt": "a ordem não pode ser determinada",
        "zh-TW": "無法確定先後",
    },
    "core.device_clock.verdict.refused": {
        "zh": "拒绝比较",
        "en": "comparison refused",
        "ja": "比較を拒否",
        "ko": "비교 거부",
        "es": "comparación rechazada",
        "fr": "comparaison refusée",
        "de": "Vergleich abgelehnt",
        "ru": "сравнение отклонено",
        "pt": "comparação recusada",
        "zh-TW": "拒絕比較",
    },
    "core.device_clock.reason.exact": {
        "zh": "时间差严格大于不确定度之和",
        "en": "the time difference is strictly greater than the combined uncertainty",
        "ja": "時間差が不確かさの合計より厳密に大きい",
        "ko": "시간 차가 불확실도 합보다 엄격히 큼",
        "es": "la diferencia de tiempo es estrictamente mayor que la incertidumbre combinada",
        "fr": "l'écart de temps est strictement supérieur à l'incertitude combinée",
        "de": "Der Zeitunterschied ist strikt größer als die gemeinsame Unsicherheit",
        "ru": "разница во времени строго больше суммарной неопределённости",
        "pt": "a diferença de tempo é estritamente maior que a incerteza combinada",
        "zh-TW": "時間差嚴格大於不確定度之和",
    },
    "core.device_clock.reason.within_uncertainty": {
        "zh": "时间差落在两条不确定度之和的闭区间内",
        "en": "the time difference falls inside the closed interval of the combined uncertainty",
        "ja": "時間差が不確かさの合計の閉区間内にある",
        "ko": "시간 차가 불확실도 합의 닫힌 구간 안에 있음",
        "es": "la diferencia de tiempo cae dentro del intervalo cerrado de la incertidumbre combinada",
        "fr": "l'écart de temps tombe dans l'intervalle fermé de l'incertitude combinée",
        "de": "Der Zeitunterschied liegt im abgeschlossenen Intervall der gemeinsamen Unsicherheit",
        "ru": "разница во времени попадает в замкнутый интервал суммарной неопределённости",
        "pt": "a diferença de tempo cai no intervalo fechado da incerteza combinada",
        "zh-TW": "時間差落在兩條不確定度之和的閉區間內",
    },
    "core.device_clock.reason.uncertainty_unknown": {
        "zh": "至少一台设备的不确定度未知（None），不能给出确定序",
        "en": "the uncertainty of at least one device is unknown (None), so no definite order",
        "ja": "少なくとも 1 台の不確かさが不明（None）のため、確定した順序は出せない",
        "ko": "적어도 한 장치의 불확실도를 모르므로(None) 확정 순서를 낼 수 없음",
        "es": "la incertidumbre de al menos un dispositivo es desconocida (None); no hay orden definido",
        "fr": "l'incertitude d'au moins un appareil est inconnue (None) ; pas d'ordre défini",
        "de": "Die Unsicherheit mindestens eines Geräts ist unbekannt (None); keine feste Reihenfolge",
        "ru": "неопределённость хотя бы одного устройства неизвестна (None); порядок не определён",
        "pt": "a incerteza de pelo menos um dispositivo é desconhecida (None); sem ordem definida",
        "zh-TW": "至少一台裝置的不確定度未知（None），不能給出確定序",
    },
    "core.device_clock.reason.monotonic_local": {
        "zh": "同一设备的单调时钟读数，只在本机内比较",
        "en": "monotonic readings from the same device, compared only locally",
        "ja": "同一デバイスの単調時計の読み取り値で、ローカル内のみで比較",
        "ko": "같은 장치의 단조 시계 판독값이며 로컬에서만 비교",
        "es": "lecturas monótonas del mismo dispositivo, comparadas solo localmente",
        "fr": "lectures monotones du même appareil, comparées uniquement en local",
        "de": "Werte der monotonen Uhr desselben Geräts, nur lokal verglichen",
        "ru": "показания монотонных часов одного устройства, сравнение только локально",
        "pt": "leituras monotônicas do mesmo dispositivo, comparadas apenas localmente",
        "zh-TW": "同一裝置的單調時鐘讀數，只在本機內比較",
    },
    "core.device_clock.reason.monotonic_cross_device": {
        "zh": "单调时钟跨设备不可比：两把尺子各有各的起点",
        "en": "monotonic clocks are not comparable across devices: each has its own origin",
        "ja": "単調時計はデバイス間で比較できない：それぞれ起点が異なる",
        "ko": "단조 시계는 장치 간 비교 불가: 각자 다른 기점",
        "es": "los relojes monótonos no son comparables entre dispositivos: cada uno tiene su origen",
        "fr": "les horloges monotones ne sont pas comparables entre appareils : chacune a son origine",
        "de": "Monotone Uhren sind geräteübergreifend nicht vergleichbar: jede hat ihren eigenen Ursprung",
        "ru": "монотонные часы несравнимы между устройствами: у каждых свой отсчёт",
        "pt": "relógios monotônicos não são comparáveis entre dispositivos: cada um tem sua origem",
        "zh-TW": "單調時鐘跨裝置不可比：兩把尺子各有各的起點",
    },
    "core.device_clock.reason.clock_kind_mismatch": {
        "zh": "墙钟与单调钟不是同一个坐标系，不能直接比",
        "en": "wall clock and monotonic clock are different coordinate systems and cannot be compared directly",
        "ja": "壁時計と単調時計は別の座標系であり、直接比較できない",
        "ko": "벽시계와 단조 시계는 다른 좌표계라 직접 비교할 수 없음",
        "es": "el reloj de pared y el monótono son sistemas de coordenadas distintos; no se comparan directamente",
        "fr": "l'horloge murale et l'horloge monotone sont deux systèmes de coordonnées différents ; comparaison directe impossible",
        "de": "Wanduhr und monotone Uhr sind verschiedene Koordinatensysteme und nicht direkt vergleichbar",
        "ru": "настенные и монотонные часы — разные системы координат, напрямую не сравниваются",
        "pt": "relógio de parede e relógio monotônico são sistemas de coordenadas diferentes; comparação direta impossível",
        "zh-TW": "牆鐘與單調鐘不是同一個座標系，不能直接比",
    },
    "core.device_clock.conclusion.before": {
        "zh": "{left} 早于 {right}",
        "en": "{left} is before {right}",
        "ja": "{left} は {right} より前",
        "ko": "{left}이(가) {right}보다 앞섬",
        "es": "{left} es anterior a {right}",
        "fr": "{left} précède {right}",
        "de": "{left} liegt vor {right}",
        "ru": "{left} раньше {right}",
        "pt": "{left} é anterior a {right}",
        "zh-TW": "{left} 早於 {right}",
    },
    "core.device_clock.conclusion.after": {
        "zh": "{left} 晚于 {right}",
        "en": "{left} is after {right}",
        "ja": "{left} は {right} より後",
        "ko": "{left}이(가) {right}보다 뒤",
        "es": "{left} es posterior a {right}",
        "fr": "{left} suit {right}",
        "de": "{left} liegt nach {right}",
        "ru": "{left} позже {right}",
        "pt": "{left} é posterior a {right}",
        "zh-TW": "{left} 晚於 {right}",
    },
    "core.device_clock.conclusion.same": {
        "zh": "{left} 与 {right} 是同一时刻",
        "en": "{left} and {right} are the same instant",
        "ja": "{left} と {right} は同じ時点",
        "ko": "{left}와(과) {right}는 같은 시각",
        "es": "{left} y {right} son el mismo instante",
        "fr": "{left} et {right} sont le même instant",
        "de": "{left} und {right} sind derselbe Zeitpunkt",
        "ru": "{left} и {right} — один и тот же момент",
        "pt": "{left} e {right} são o mesmo instante",
        "zh-TW": "{left} 與 {right} 是同一時刻",
    },
    "core.device_clock.conclusion.uncertain": {
        "zh": "无法确定先后：{left} 与 {right}（{reason}）",
        "en": "order cannot be determined: {left} and {right} ({reason})",
        "ja": "前後関係を確定できない：{left} と {right}（{reason}）",
        "ko": "선후를 확정할 수 없음: {left}와(과) {right}({reason})",
        "es": "no se puede determinar el orden: {left} y {right} ({reason})",
        "fr": "ordre indéterminé : {left} et {right} ({reason})",
        "de": "Reihenfolge nicht bestimmbar: {left} und {right} ({reason})",
        "ru": "порядок не определён: {left} и {right} ({reason})",
        "pt": "ordem não determinável: {left} e {right} ({reason})",
        "zh-TW": "無法確定先後：{left} 與 {right}（{reason}）",
    },
    "core.device_clock.conclusion.refused": {
        "zh": "拒绝比较：{left} 与 {right}（{reason}）",
        "en": "comparison refused: {left} and {right} ({reason})",
        "ja": "比較を拒否：{left} と {right}（{reason}）",
        "ko": "비교 거부: {left}와(과) {right}({reason})",
        "es": "comparación rechazada: {left} y {right} ({reason})",
        "fr": "comparaison refusée : {left} et {right} ({reason})",
        "de": "Vergleich abgelehnt: {left} und {right} ({reason})",
        "ru": "сравнение отклонено: {left} и {right} ({reason})",
        "pt": "comparação recusada: {left} e {right} ({reason})",
        "zh-TW": "拒絕比較：{left} 與 {right}（{reason}）",
    },
    "core.device_clock.issue.step_back": {
        "zh": "设备 {device} 墙钟回拨：第 {prev_index} 条 {prev_ts} → 第 {index} 条 {curr_ts}，回拨 {rollback_ms} 毫秒",
        "en": "wall clock stepped back on {device}: observation {prev_index} {prev_ts} -> observation {index} {curr_ts}, rollback {rollback_ms} ms",
        "ja": "デバイス {device} の壁時計が巻き戻り：{prev_index} 番目 {prev_ts} → {index} 番目 {curr_ts}、巻き戻し {rollback_ms} ミリ秒",
        "ko": "장치 {device}의 벽시계 역행: {prev_index}번째 {prev_ts} → {index}번째 {curr_ts}, 역행 {rollback_ms}밀리초",
        "es": "el reloj de pared de {device} retrocedió: observación {prev_index} {prev_ts} -> observación {index} {curr_ts}, retroceso {rollback_ms} ms",
        "fr": "l'horloge murale de {device} a reculé : observation {prev_index} {prev_ts} -> observation {index} {curr_ts}, recul {rollback_ms} ms",
        "de": "Die Wanduhr von {device} ist zurückgesprungen: Beobachtung {prev_index} {prev_ts} -> Beobachtung {index} {curr_ts}, Rücklauf {rollback_ms} ms",
        "ru": "настенные часы {device} откатились: наблюдение {prev_index} {prev_ts} -> наблюдение {index} {curr_ts}, откат {rollback_ms} мс",
        "pt": "o relógio de parede de {device} recuou: observação {prev_index} {prev_ts} -> observação {index} {curr_ts}, recuo {rollback_ms} ms",
        "zh-TW": "裝置 {device} 牆鐘回撥：第 {prev_index} 條 {prev_ts} → 第 {index} 條 {curr_ts}，回撥 {rollback_ms} 毫秒",
    },
    "core.device_clock.issue.disorder": {
        "zh": "跨设备乱序：第 {prev_index} 条（{prev_device} {prev_ts}，合并位置 {prev_position}）之后出现第 {curr_index} 条（{curr_device} {curr_ts}，合并位置 {curr_position}）",
        "en": "cross-device disorder: observation {prev_index} ({prev_device} {prev_ts}, merged position {prev_position}) followed by observation {curr_index} ({curr_device} {curr_ts}, merged position {curr_position})",
        "ja": "デバイス間の順序乱れ：{prev_index} 番目（{prev_device} {prev_ts}、統合位置 {prev_position}）の後に {curr_index} 番目（{curr_device} {curr_ts}、統合位置 {curr_position}）",
        "ko": "장치 간 순서 뒤바뀜: {prev_index}번째({prev_device} {prev_ts}, 병합 위치 {prev_position}) 뒤에 {curr_index}번째({curr_device} {curr_ts}, 병합 위치 {curr_position})",
        "es": "desorden entre dispositivos: observación {prev_index} ({prev_device} {prev_ts}, posición combinada {prev_position}) seguida de la observación {curr_index} ({curr_device} {curr_ts}, posición combinada {curr_position})",
        "fr": "désordre entre appareils : observation {prev_index} ({prev_device} {prev_ts}, position fusionnée {prev_position}) suivie de l'observation {curr_index} ({curr_device} {curr_ts}, position fusionnée {curr_position})",
        "de": "geräteübergreifende Unordnung: Beobachtung {prev_index} ({prev_device} {prev_ts}, fusionierte Position {prev_position}) gefolgt von Beobachtung {curr_index} ({curr_device} {curr_ts}, fusionierte Position {curr_position})",
        "ru": "нарушение порядка между устройствами: наблюдение {prev_index} ({prev_device} {prev_ts}, позиция {prev_position}), затем наблюдение {curr_index} ({curr_device} {curr_ts}, позиция {curr_position})",
        "pt": "desordem entre dispositivos: observação {prev_index} ({prev_device} {prev_ts}, posição combinada {prev_position}) seguida da observação {curr_index} ({curr_device} {curr_ts}, posição combinada {curr_position})",
        "zh-TW": "跨裝置亂序：第 {prev_index} 條（{prev_device} {prev_ts}，合併位置 {prev_position}）之後出現第 {curr_index} 條（{curr_device} {curr_ts}，合併位置 {curr_position}）",
    },
    "core.device_clock.summary": {
        "zh": "对齐完成：共 {total} 条（墙钟 {wall}、单调钟 {monotonic}），并入时间轴 {merged} 条，回拨 {step_backs} 处，跨设备乱序 {out_of_order} 处，无法确定先后 {uncertain} 对",
        "en": "alignment done: {total} observations (wall {wall}, monotonic {monotonic}), {merged} on the timeline, {step_backs} step-backs, {out_of_order} cross-device disorders, {uncertain} uncertain pairs",
        "ja": "整列完了：全 {total} 件（壁時計 {wall}、単調時計 {monotonic}）、時間軸に {merged} 件、巻き戻り {step_backs} 件、デバイス間の乱れ {out_of_order} 件、前後不明 {uncertain} 組",
        "ko": "정렬 완료: 총 {total}건(벽시계 {wall}, 단조 시계 {monotonic}), 시간축 {merged}건, 역행 {step_backs}건, 장치 간 뒤바뀜 {out_of_order}건, 선후 불명 {uncertain}쌍",
        "es": "alineación completada: {total} observaciones (reloj de pared {wall}, monótono {monotonic}), {merged} en la línea de tiempo, {step_backs} retrocesos, {out_of_order} desórdenes entre dispositivos, {uncertain} pares inciertos",
        "fr": "alignement terminé : {total} observations (horloge murale {wall}, monotone {monotonic}), {merged} sur la ligne de temps, {step_backs} reculs, {out_of_order} désordres entre appareils, {uncertain} paires incertaines",
        "de": "Ausrichtung abgeschlossen: {total} Beobachtungen (Wanduhr {wall}, monoton {monotonic}), {merged} auf der Zeitachse, {step_backs} Rückläufe, {out_of_order} geräteübergreifende Unordnungen, {uncertain} unsichere Paare",
        "ru": "выравнивание завершено: {total} наблюдений (настенные {wall}, монотонные {monotonic}), {merged} на шкале, откатов {step_backs}, нарушений порядка {out_of_order}, неопределённых пар {uncertain}",
        "pt": "alinhamento concluído: {total} observações (relógio de parede {wall}, monotônico {monotonic}), {merged} na linha do tempo, {step_backs} recuos, {out_of_order} desordens entre dispositivos, {uncertain} pares incertos",
        "zh-TW": "對齊完成：共 {total} 條（牆鐘 {wall}、單調鐘 {monotonic}），併入時間軸 {merged} 條，回撥 {step_backs} 處，跨裝置亂序 {out_of_order} 處，無法確定先後 {uncertain} 對",
    },
}
