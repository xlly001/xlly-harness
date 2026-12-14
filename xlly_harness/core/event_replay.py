# -*- coding: utf-8 -*-
"""会话事件回放：把已解析的事件按时间重排，并如实列出缺口/乱序/异常。

定位
----
纯只读分析。入参是**调用方已经从日志读出来并解析成对象的事件列表**；本模块
不读文件、不写文件、不发事件、不 import ``core/event_bus.py`` 与
``core/session_manager.py``，因此可以离线回放一段历史而不惊动正在跑的总线。

排序契约
--------
1. 排序键是 ``(ts, seq)``：``ts`` 先解析成 UTC 时刻，``seq`` 只接受 ``int``
   且拒绝 ``bool``、拒绝字符串数字；
2. ``ts`` 相同时若某一侧缺 ``seq``（缺键、``None``、字符串数字都算缺），
   **不假装能排序**：保留输入相对顺序，并把这对下标记进 ``order_inferred``；
3. ``seq`` 重复不悄悄去重：两条都保留，重复值进 ``duplicate_seq``。
   去重会让人以为事件丢了，而回放的第一价值是看到全貌。

时间戳三态
----------
- ``ts_status == "ok"``：带时区偏移的 ISO-8601 字符串（``+08:00`` / ``Z``）、
  带时区的 ``datetime``、或数值 epoch。一律先转 UTC 再比较，所以
  ``2026-11-10T11:30:00+08:00`` 与 ``2026-11-10T03:30:00+00:00`` 是同一时刻，
  **不是**按字符串比较；
- ``ts_status == "tz_naive"``：能解析但没有偏移。**不假设本地时区**，不参与
  时间排序，按输入顺序排在所有已定序事件之后，并单独列在 ``tz_naive``；
- ``ts_status == "ts_invalid"``：解析失败，或键缺失。不丢弃、不回填当前时间。
  其中「键缺失」与「键存在但值非法（含 ``None``）」用 ``ts_reason`` 区分：
  ``missing`` 与 ``invalid``——这是两件事，不能合并成一个结论。

乱序两态
--------
按输入顺序检查已定序事件：``ts`` 回退、或同一时刻 ``seq`` 回退，都记进
``out_of_order``。``strict=True`` 时遇到 **ts 回退**立刻抛
:class:`OutOfOrderError`（带出前后两条的下标、UTC 时刻与 seq）；
``strict=False`` 时照常返回：``events`` 仍是按 ``(ts, seq)`` 重排后的回放顺序，
而原始输入顺序通过 :attr:`ReplayEvent.index` 与 :meth:`ReplayResult.input_order`
完整保留——重排不吞掉「输入原本是乱的」这个事实。

缺口
----
``seq_start`` 必须由调用方显式给 0 或 1，**不猜**。缺口按
``[seq_start, max(seq)]`` 计算并给出闭区间（如 ``[3, 4]``）；低于起点的序号
单独列在 ``seq_out_of_range``，不混进缺口。

未知类型
--------
给了 ``known_types`` 才判断未知；未知类型**保留原事件原样**，只累加计数并
按名字排序列出。绝不为「不认识」丢掉一条事件。

确定性
------
不使用 ``set``/``dict`` 的迭代顺序产出任何结果：分组走
``sorted(..., key=index)``、名字走 ``sorted()``、缺口走升序扫描。同一输入在
不同 ``PYTHONHASHSEED`` 下 ``to_dict()`` 逐字节一致。

文案
----
面向用户的句子一律走 i18n key；文件尾部的 :data:`I18N_ENTRIES` 是本模块的
全部词条（``key -> 十语种``），占位符跨语种一致。本批不改任何 i18n 文件。

零第三方依赖；本批仅在 Windows 实跑。
"""
from __future__ import annotations

import itertools
import math
from collections.abc import Mapping as _MappingABC
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

__all__ = [
    "STATUS_OK", "STATUS_TZ_NAIVE", "STATUS_TS_INVALID", "TS_STATUSES",
    "TS_REASON_MISSING", "TS_REASON_INVALID",
    "SEQ_OK", "SEQ_MISSING", "SEQ_INVALID",
    "OO_KIND_TS_REGRESSION", "OO_KIND_SEQ_REGRESSION",
    "TsParse", "TsIssue", "DuplicateSeq", "Gap", "OutOfOrder",
    "InferredOrder", "ReplayEvent", "ReplayStats", "ReplayResult",
    "ReplayError", "OutOfOrderError",
    "parse_ts", "seq_gaps", "replay", "status_text", "reason_text",
    "I18N_ENTRIES",
]

# ── 稳定机器码（写进结构体，不随文案改动）─────────────────────
STATUS_OK = "ok"
STATUS_TZ_NAIVE = "tz_naive"
STATUS_TS_INVALID = "ts_invalid"
TS_STATUSES = (STATUS_OK, STATUS_TZ_NAIVE, STATUS_TS_INVALID)

TS_REASON_MISSING = "missing"
TS_REASON_INVALID = "invalid"

SEQ_OK = "ok"
SEQ_MISSING = "missing"
SEQ_INVALID = "invalid"

OO_KIND_TS_REGRESSION = "ts_regression"
OO_KIND_SEQ_REGRESSION = "seq_regression"

_STATUS_KEYS = {
    STATUS_OK: "core.event_replay.status.ok",
    STATUS_TZ_NAIVE: "core.event_replay.status.tz_naive",
    STATUS_TS_INVALID: "core.event_replay.status.ts_invalid",
}

_REASON_KEYS = {
    TS_REASON_MISSING: "core.event_replay.reason.ts_missing",
    TS_REASON_INVALID: "core.event_replay.reason.ts_invalid",
}

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


# ── 文案：第一个形参必须是 msg_key ─────────────────────────────

def _msg(msg_key: str, **kw: Any) -> str:
    """取当前语言文案；key 尚未并入 ``i18n.py`` 时退回本模块词条的 zh。

    第一个形参刻意叫 ``msg_key`` 而不是 ``key``：调用方常带 ``key=`` 占位符，
    同名会让 ``**kw`` 与位置参数撞车（本项目已两次踩到
    ``TypeError: got multiple values for argument 'key'``）。
    """
    text = None
    try:
        from ..i18n import t                      # 延迟导入，避免与配置成环
        got = t(msg_key, **kw)
        if got and got != msg_key:
            text = got
    except Exception:                             # noqa: BLE001 - i18n 故障不能拖垮回放
        text = None
    if text is None:
        table = I18N_ENTRIES.get(msg_key) or {}
        text = table.get("zh") or table.get("en") or msg_key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def status_text(status: Any) -> str:
    """时间戳状态 -> 当前语言文案；未知状态原样返回（不吞信息）。"""
    text = status if isinstance(status, str) else ""
    msg_key = _STATUS_KEYS.get(text)
    return _msg(msg_key) if msg_key else text


def reason_text(reason: Any) -> str:
    """时间戳异常原因 -> 当前语言文案；未知原因原样返回。"""
    text = reason if isinstance(reason, str) else ""
    msg_key = _REASON_KEYS.get(text)
    return _msg(msg_key) if msg_key else text


def _as_text(value: Any, limit: int = 80) -> str:
    """把任意值压成一段短文本；``repr`` 自己炸了也不能让回放炸掉。"""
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


# ── 时间戳解析（三态显式区分）─────────────────────────────────

@dataclass(frozen=True)
class TsParse:
    """一次时间戳解析的结果。

    ``status`` 三态见模块 docstring；只有 ``STATUS_OK`` 时 ``instant`` 非空，
    且一定是**已转 UTC 的 aware datetime**。``text`` 仅供展示与诊断，不参与
    比较——比较一律走 ``instant``。
    """

    status: str
    instant: Optional[datetime]
    text: str
    reason: str = ""


def _utc_text(moment: datetime) -> str:
    """UTC 时刻的唯一写法：``...+00:00``，微秒按解析结果保留。"""
    return moment.astimezone(timezone.utc).isoformat()


def _invalid_ts(value: Any) -> TsParse:
    return TsParse(STATUS_TS_INVALID, None, _as_text(value), TS_REASON_INVALID)


def parse_ts(value: Any) -> TsParse:
    """把 ``ts`` 解析成三态之一；**绝不**用当前时间回填、**绝不**假设本地时区。

    接受：带偏移或 ``Z`` 的 ISO-8601 字符串、``datetime``、数值 epoch 秒。
    拒绝：``bool``、``NaN``/``∞``、不是 ISO 的字符串（含 ``"1700000000"`` 这类
    字符串数字——要 epoch 请给数字）、其他对象。``None`` 是「值非法」，与
    「键不存在」的区别由调用方（:func:`replay`）用 ``ts_reason`` 表达。
    """
    if isinstance(value, datetime):
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            return TsParse(STATUS_TZ_NAIVE, None, value.isoformat())
        return TsParse(STATUS_OK, value.astimezone(timezone.utc), _utc_text(value))
    if isinstance(value, bool):
        return _invalid_ts(value)
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return _invalid_ts(value)
        try:
            moment = _EPOCH + timedelta(seconds=float(value))
        except (OverflowError, ValueError, OSError):
            return _invalid_ts(value)
        return TsParse(STATUS_OK, moment, _utc_text(moment))
    if not isinstance(value, str):
        return _invalid_ts(value)
    text = value.strip()
    if not text:
        return _invalid_ts(value)
    if text[-1] in ("z", "Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return _invalid_ts(value)
    if moment.tzinfo is None or moment.tzinfo.utcoffset(moment) is None:
        return TsParse(STATUS_TZ_NAIVE, None, moment.isoformat())
    return TsParse(STATUS_OK, moment.astimezone(timezone.utc), _utc_text(moment))


# ── 明细记录 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class TsIssue:
    """一条未参与时间排序的时间戳记录（``tz_naive`` 或 ``ts_invalid``）。"""

    index: int
    status: str
    reason: str
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": int(self.index),
            "status": self.status,
            "reason": self.reason,
            "text": self.text,
        }


@dataclass(frozen=True)
class DuplicateSeq:
    """一个出现多次的 ``seq`` 值，``indices`` 是它出现的全部输入下标（升序）。"""

    seq: int
    indices: Tuple[int, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {"seq": int(self.seq), "indices": list(self.indices)}


@dataclass(frozen=True)
class Gap:
    """一段缺失的序号闭区间 ``[start, end]``。"""

    start: int
    end: int

    @property
    def size(self) -> int:
        return int(self.end) - int(self.start) + 1

    def to_dict(self) -> Dict[str, Any]:
        return {"start": int(self.start), "end": int(self.end),
                "size": int(self.size)}


@dataclass(frozen=True)
class OutOfOrder:
    """一处乱序：输入顺序里 ``curr`` 排在 ``prev`` 之后，但键更小。"""

    prev_index: int
    curr_index: int
    prev_ts_utc: str
    curr_ts_utc: str
    prev_seq: Optional[int]
    curr_seq: Optional[int]
    kind: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "prev_index": int(self.prev_index),
            "curr_index": int(self.curr_index),
            "prev_ts_utc": self.prev_ts_utc,
            "curr_ts_utc": self.curr_ts_utc,
            "prev_seq": self.prev_seq,
            "curr_seq": self.curr_seq,
            "kind": self.kind,
        }


@dataclass(frozen=True)
class InferredOrder:
    """同一时刻、至少一侧没有 ``seq``：这一对的先后只能按输入推断。"""

    left_index: int
    right_index: int
    ts_utc: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "left_index": int(self.left_index),
            "right_index": int(self.right_index),
            "ts_utc": self.ts_utc,
        }


@dataclass(frozen=True)
class ReplayEvent:
    """回放结果里的一条事件；``raw`` 是**调用方原对象**，本模块从不修改它。"""

    index: int
    type: str
    ts_status: str
    ts_reason: str
    ts_text: str
    ts_utc: Optional[str]
    seq: Optional[int]
    seq_status: str
    raw: Any
    unknown_type: bool = False
    duplicate_seq: bool = False

    @property
    def sortable(self) -> bool:
        """是否按 UTC 时刻参与了时间排序。"""
        return self.ts_status == STATUS_OK

    def to_dict(self) -> Dict[str, Any]:
        """不含 ``raw``：原文可能带不可序列化对象，且它已被 index 定位。"""
        return {
            "index": int(self.index),
            "type": self.type,
            "ts_status": self.ts_status,
            "ts_reason": self.ts_reason,
            "ts_text": self.ts_text,
            "ts_utc": self.ts_utc,
            "seq": self.seq,
            "seq_status": self.seq_status,
            "unknown_type": bool(self.unknown_type),
            "duplicate_seq": bool(self.duplicate_seq),
        }


@dataclass(frozen=True)
class ReplayStats:
    """计数字段全部是 ``int``（布尔不计入，见 ``_read_seq``）。

    ``ts_invalid`` 是 ``ts_invalid`` 明细表的总数（含缺失），``ts_missing`` 是
    其中「键不存在」的子集；两个数字同时给出，避免把两件事合并成一个结论。
    """

    total: int = 0
    ordered: int = 0
    tz_naive: int = 0
    ts_invalid: int = 0
    ts_missing: int = 0
    seq_missing: int = 0
    seq_invalid: int = 0
    duplicate_seq: int = 0
    unknown_type: int = 0
    out_of_order: int = 0
    order_inferred: int = 0
    gap_missing: int = 0
    seq_out_of_range: int = 0

    def to_dict(self) -> Dict[str, int]:
        return {k: int(v) for k, v in asdict(self).items()}


@dataclass(frozen=True)
class ReplayResult:
    """回放结果：``events`` 是重排后的回放顺序，全部异常都有明细。"""

    events: Tuple[ReplayEvent, ...] = ()
    stats: ReplayStats = ReplayStats()
    tz_naive: Tuple[TsIssue, ...] = ()
    ts_invalid: Tuple[TsIssue, ...] = ()
    unknown_type: Tuple[str, ...] = ()
    duplicate_seq: Tuple[DuplicateSeq, ...] = ()
    gaps: Tuple[Gap, ...] = ()
    out_of_order: Tuple[OutOfOrder, ...] = ()
    order_inferred: Tuple[InferredOrder, ...] = ()
    seq_out_of_range: Tuple[int, ...] = ()
    seq_start: int = 1
    strict: bool = False

    @property
    def empty(self) -> bool:
        return not self.events

    @property
    def has_order_inferred(self) -> bool:
        """是否存在「同一时刻缺 seq、顺序只能按输入推断」的事件对。"""
        return bool(self.order_inferred)

    @property
    def reordered(self) -> bool:
        """回放顺序是否与输入顺序不同（``input_order()`` 可随时取回原顺序）。"""
        return any(e.index != position for position, e in enumerate(self.events))

    def input_order(self) -> Tuple[ReplayEvent, ...]:
        """按**原始输入顺序**返回事件，用于核对重排前的样子。"""
        return tuple(sorted(self.events, key=lambda e: e.index))

    def summary(self) -> str:
        """一行摘要（走 i18n）。"""
        return _msg("core.event_replay.summary",
                    total=int(self.stats.total),
                    ordered=int(self.stats.ordered),
                    naive=int(self.stats.tz_naive),
                    invalid=int(self.stats.ts_invalid),
                    gap_missing=int(self.stats.gap_missing),
                    out_of_order=int(self.stats.out_of_order))

    def to_dict(self) -> Dict[str, Any]:
        """确定性快照：字段顺序固定，明细全部是升序/输入序列表。"""
        return {
            "seq_start": int(self.seq_start),
            "strict": bool(self.strict),
            "stats": self.stats.to_dict(),
            "events": [e.to_dict() for e in self.events],
            "tz_naive": [x.to_dict() for x in self.tz_naive],
            "ts_invalid": [x.to_dict() for x in self.ts_invalid],
            "unknown_type": list(self.unknown_type),
            "duplicate_seq": [x.to_dict() for x in self.duplicate_seq],
            "gaps": [x.to_dict() for x in self.gaps],
            "out_of_order": [x.to_dict() for x in self.out_of_order],
            "order_inferred": [x.to_dict() for x in self.order_inferred],
            "seq_out_of_range": [int(v) for v in self.seq_out_of_range],
        }


# ── 错误：参数/契约错误要带结构，不能只给一句人话 ──────────────

class ReplayError(ValueError):
    """回放入参的契约错误；消息按当前语言渲染，``msg_key`` 保留机器码。"""

    def __init__(self, msg_key: str, **params: Any) -> None:
        self.msg_key = msg_key
        self.params = dict(params)
        super().__init__(_msg(msg_key, **params))


class OutOfOrderError(ReplayError):
    """``strict=True`` 时遇到 ``ts`` 回退：带出前后两条各自的下标与时刻。"""

    def __init__(self, detail: OutOfOrder) -> None:
        self.detail = detail
        super().__init__(
            "core.event_replay.err.out_of_order",
            prev_index=int(detail.prev_index),
            curr_index=int(detail.curr_index),
            prev_ts=detail.prev_ts_utc,
            curr_ts=detail.curr_ts_utc,
        )

    def to_dict(self) -> Dict[str, Any]:
        return self.detail.to_dict()


# ── 入参解析（边界一律 fail-soft，不改原对象）──────────────────

@dataclass(frozen=True)
class _Parsed:
    index: int
    type: str
    raw: Any
    ts: TsParse
    seq: Optional[int]
    seq_status: str


def _field(event: _MappingABC, name: str) -> Tuple[bool, Any]:
    """读字段：返回 ``(是否存在, 值)``；取值抛错按「不存在」处理。

    「不存在」与「值为 None」必须分开：前者是缺字段，后者是非法值。
    """
    try:
        if name in event:
            return True, event[name]
    except Exception:                             # noqa: BLE001 - 匿名 Mapping 可能抛错
        return False, None
    return False, None


def _read_seq(event: _MappingABC) -> Tuple[Optional[int], str]:
    """``seq`` 只认 ``int``；``bool`` 是 ``int`` 子类但在这里必须拒绝。"""
    present, value = _field(event, "seq")
    if not present:
        return None, SEQ_MISSING
    if isinstance(value, bool) or not isinstance(value, int):
        return None, SEQ_INVALID
    return int(value), SEQ_OK


def _event_type(event: _MappingABC) -> str:
    """事件类型：只有字符串才保留；缺失/非字符串一律归一为空串。

    非字符串不 ``str()``：默认 ``repr`` 带地址，会破坏「同输入同输出」。
    """
    present, value = _field(event, "type")
    if present and isinstance(value, str):
        return value
    return ""


def _parse_all(items: List[Any]) -> List[_Parsed]:
    parsed: List[_Parsed] = []
    for index, event in enumerate(items):
        if not isinstance(event, _MappingABC):
            raise ReplayError("core.event_replay.err.events_type",
                              index=int(index), type=type(event).__name__)
        present, value = _field(event, "ts")
        if present:
            ts = parse_ts(value)
        else:
            ts = TsParse(STATUS_TS_INVALID, None, "", TS_REASON_MISSING)
        seq, seq_status = _read_seq(event)
        parsed.append(_Parsed(index=int(index), type=_event_type(event),
                              raw=event, ts=ts, seq=seq, seq_status=seq_status))
    return parsed


def _known_set(known_types: Optional[Iterable[str]]) -> Optional[frozenset]:
    """``known_types`` 归一为 frozenset；单个字符串是常见误用，直接拒绝。"""
    if known_types is None:
        return None
    if isinstance(known_types, str):
        raise ReplayError("core.event_replay.err.known_types")
    try:
        return frozenset(known_types)
    except TypeError as exc:
        raise ReplayError("core.event_replay.err.known_types") from exc


# ── 排序与乱序 ────────────────────────────────────────────────

def _order_sortable(sortable: List[_Parsed]) -> Tuple[List[_Parsed], Tuple[InferredOrder, ...]]:
    """按 ``(ts, seq)`` 升序；同一时刻缺 seq 的组保留输入相对顺序并记推断。

    先按 ``(instant, index)`` 排序得到「时刻升序 + 组内输入序」，再逐组决定：
    全组都有 seq 才按 seq 排；否则整组不动，并对缺 seq 的相邻对记
    ``order_inferred``——不乱猜。
    """
    ordered: List[_Parsed] = []
    inferred: List[InferredOrder] = []
    keyed = sorted(sortable, key=lambda p: (p.ts.instant, p.index))
    for instant, chunk in itertools.groupby(keyed, key=lambda p: p.ts.instant):
        group = list(chunk)
        if len(group) > 1:
            if all(p.seq is not None for p in group):
                group = sorted(group, key=lambda p: (p.seq, p.index))
            else:
                for left, right in zip(group, group[1:]):
                    if left.seq is None or right.seq is None:
                        inferred.append(InferredOrder(
                            left_index=int(left.index),
                            right_index=int(right.index),
                            ts_utc=_utc_text(instant)))
        ordered.extend(group)
    return ordered, tuple(inferred)


def _out_of_order(prev: _Parsed, curr: _Parsed, kind: str) -> OutOfOrder:
    return OutOfOrder(
        prev_index=int(prev.index), curr_index=int(curr.index),
        prev_ts_utc=_utc_text(prev.ts.instant),
        curr_ts_utc=_utc_text(curr.ts.instant),
        prev_seq=prev.seq, curr_seq=curr.seq, kind=kind)


def _detect_out_of_order(sortable: List[_Parsed], strict: bool) -> Tuple[OutOfOrder, ...]:
    """按输入顺序查回退；``strict`` 只对 ``ts`` 回退抛错（同刻 seq 回退只记录）。"""
    found: List[OutOfOrder] = []
    for prev, curr in zip(sortable, sortable[1:]):
        if curr.ts.instant < prev.ts.instant:
            entry = _out_of_order(prev, curr, OO_KIND_TS_REGRESSION)
            found.append(entry)
            if strict:
                raise OutOfOrderError(entry)
        elif curr.ts.instant == prev.ts.instant:
            if (prev.seq is not None and curr.seq is not None
                    and curr.seq < prev.seq):
                found.append(_out_of_order(prev, curr, OO_KIND_SEQ_REGRESSION))
    return tuple(found)


def seq_gaps(values: Iterable[int], seq_start: int) -> Tuple[Gap, ...]:
    """``[seq_start, max]`` 内缺失的序号，合并成闭区间并按升序返回。

    ``seq_start`` 只接受 0/1（不猜）；空序列返回空元组。``set`` 只做成员判断，
    不参与迭代，因此区间顺序由升序扫描决定、与哈希种子无关。
    """
    if isinstance(seq_start, bool) or not isinstance(seq_start, int) or seq_start not in (0, 1):
        raise ReplayError("core.event_replay.err.seq_start", value=_as_text(seq_start))
    present = sorted(set(int(v) for v in values))
    if not present or present[-1] < seq_start:
        return ()
    have = set(present)
    gaps: List[Gap] = []
    start: Optional[int] = None
    for value in range(seq_start, present[-1] + 1):
        if value not in have:
            if start is None:
                start = value
        elif start is not None:
            gaps.append(Gap(start, value - 1))
            start = None
    if start is not None:
        gaps.append(Gap(start, present[-1]))
    return tuple(gaps)


# ── 主入口 ────────────────────────────────────────────────────

def replay(events: Iterable[Mapping[str, Any]], *, seq_start: int,
           strict: bool = False,
           known_types: Optional[Iterable[str]] = None) -> ReplayResult:
    """回放一段已解析的事件列表（只读）。

    ``seq_start`` 必须显式给 0 或 1；``known_types`` 不给就不判未知；
    ``strict=True`` 遇到 ``ts`` 回退抛 :class:`OutOfOrderError`。空输入返回
    空结果，不报错。原事件对象一律不修改。
    """
    if isinstance(seq_start, bool) or not isinstance(seq_start, int) or seq_start not in (0, 1):
        raise ReplayError("core.event_replay.err.seq_start", value=_as_text(seq_start))
    known = _known_set(known_types)
    try:
        items = list(events)
    except TypeError as exc:
        raise ReplayError("core.event_replay.err.events_type",
                          index=-1, type=type(events).__name__) from exc

    parsed = _parse_all(items)
    sortable = [p for p in parsed if p.ts.status == STATUS_OK]
    naive = [p for p in parsed if p.ts.status == STATUS_TZ_NAIVE]
    invalid = [p for p in parsed if p.ts.status == STATUS_TS_INVALID]

    out_of_order = _detect_out_of_order(sortable, bool(strict))
    ordered, inferred = _order_sortable(sortable)
    ordered_all = tuple(ordered) + tuple(naive) + tuple(invalid)

    duplicate_values = _duplicate_values(parsed)
    events_out = _build_events(parsed, duplicate_values, known)
    ordered_events = tuple(events_out[p.index] for p in ordered_all)

    values = [p.seq for p in parsed if p.seq is not None]
    gaps = seq_gaps(values, seq_start)
    out_of_range = tuple(sorted({v for v in values if v < seq_start}))
    unknown_count, unknown_names = _unknown(parsed, known)
    naive_issues = tuple(_issue(p, STATUS_TZ_NAIVE, "") for p in naive)
    invalid_issues = tuple(_issue(p, STATUS_TS_INVALID, p.ts.reason) for p in invalid)

    stats = ReplayStats(
        total=len(parsed),
        ordered=len(sortable),
        tz_naive=len(naive),
        ts_invalid=len(invalid),
        ts_missing=sum(1 for p in invalid if p.ts.reason == TS_REASON_MISSING),
        seq_missing=sum(1 for p in parsed if p.seq_status == SEQ_MISSING),
        seq_invalid=sum(1 for p in parsed if p.seq_status == SEQ_INVALID),
        duplicate_seq=len(duplicate_values),
        unknown_type=unknown_count,
        out_of_order=len(out_of_order),
        order_inferred=len(inferred),
        gap_missing=sum(g.size for g in gaps),
        seq_out_of_range=len(out_of_range),
    )
    return ReplayResult(
        events=ordered_events, stats=stats,
        tz_naive=naive_issues, ts_invalid=invalid_issues,
        unknown_type=unknown_names, duplicate_seq=_duplicate_details(parsed),
        gaps=gaps, out_of_order=out_of_order, order_inferred=inferred,
        seq_out_of_range=out_of_range, seq_start=int(seq_start),
        strict=bool(strict))


def _duplicate_values(parsed: List[_Parsed]) -> frozenset:
    """出现过不止一次的 seq 值集合（只做成员判断，不迭代输出）。"""
    seen: Dict[int, int] = {}
    for p in parsed:
        if p.seq is not None:
            seen[p.seq] = seen.get(p.seq, 0) + 1
    return frozenset(v for v, n in seen.items() if n > 1)


def _duplicate_details(parsed: List[_Parsed]) -> Tuple[DuplicateSeq, ...]:
    """重复 seq 明细：按 seq 升序，下标按出现顺序（= 升序）。"""
    grouped: Dict[int, List[int]] = {}
    for p in parsed:
        if p.seq is not None:
            grouped.setdefault(p.seq, []).append(int(p.index))
    return tuple(DuplicateSeq(seq=v, indices=tuple(grouped[v]))
                 for v in sorted(grouped) if len(grouped[v]) > 1)


def _unknown(parsed: List[_Parsed], known: Optional[frozenset]) -> Tuple[int, Tuple[str, ...]]:
    """未给 ``known_types`` 时没有「未知」；给了则计数 + 名字排序列出。"""
    if known is None:
        return 0, ()
    names = [p.type for p in parsed if p.type not in known]
    return len(names), tuple(sorted(set(names)))


def _issue(parsed: _Parsed, status: str, reason: str) -> TsIssue:
    return TsIssue(index=int(parsed.index), status=status,
                   reason=reason, text=parsed.ts.text)


def _build_events(parsed: List[_Parsed], duplicate_values: frozenset,
                  known: Optional[frozenset]) -> List[ReplayEvent]:
    """构造结果事件（与 ``parsed`` 同序，下标即输入位置）。"""
    events: List[ReplayEvent] = []
    for p in parsed:
        events.append(ReplayEvent(
            index=int(p.index), type=p.type,
            ts_status=p.ts.status, ts_reason=p.ts.reason, ts_text=p.ts.text,
            ts_utc=_utc_text(p.ts.instant) if p.ts.instant is not None else None,
            seq=p.seq, seq_status=p.seq_status, raw=p.raw,
            unknown_type=(known is not None and p.type not in known),
            duplicate_seq=(p.seq is not None and p.seq in duplicate_values),
        ))
    return events


# ── i18n 词条（十语种，占位符跨语种一致）──────────────────────

I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.event_replay.status.ok": {
        "zh": "已定序（按 UTC 时刻参与排序）",
        "en": "ordered (sorted by UTC instant)",
        "ja": "順序確定（UTC 時刻で整列）",
        "ko": "정렬됨(UTC 시각 기준)",
        "es": "ordenado (ordenado por instante UTC)",
        "fr": "ordonné (trié par instant UTC)",
        "de": "geordnet (nach UTC-Zeitpunkt sortiert)",
        "ru": "упорядочено (сортировка по моменту UTC)",
        "pt": "ordenado (ordenado por instante UTC)",
        "zh-TW": "已定序（依 UTC 時刻參與排序）",
    },
    "core.event_replay.status.tz_naive": {
        "zh": "时间戳无时区（不假设本地时区，未参与排序）",
        "en": "timestamp has no timezone (local time is not assumed; not sorted)",
        "ja": "タイムゾーンなし（ローカル時刻を仮定せず、整列に未参加）",
        "ko": "시간대 없음(로컬 시간대를 가정하지 않으며 정렬에 미참여)",
        "es": "marca de tiempo sin zona horaria (no se asume la zona local; sin ordenar)",
        "fr": "horodatage sans fuseau (le fuseau local n'est pas supposé ; non trié)",
        "de": "Zeitstempel ohne Zeitzone (lokale Zone wird nicht angenommen; nicht sortiert)",
        "ru": "метка времени без часового пояса (локальный пояс не предполагается; не сортируется)",
        "pt": "carimbo de tempo sem fuso horário (o fuso local não é presumido; não ordenado)",
        "zh-TW": "時間戳無時區（不假設本地時區，未參與排序）",
    },
    "core.event_replay.status.ts_invalid": {
        "zh": "时间戳非法或缺失（未参与排序）",
        "en": "timestamp invalid or missing (not sorted)",
        "ja": "タイムスタンプが不正または欠落（整列に未参加）",
        "ko": "타임스탬프가 잘못되었거나 없음(정렬 미참여)",
        "es": "marca de tiempo inválida o ausente (sin ordenar)",
        "fr": "horodatage invalide ou absent (non trié)",
        "de": "Zeitstempel ungültig oder fehlend (nicht sortiert)",
        "ru": "метка времени неверна или отсутствует (не сортируется)",
        "pt": "carimbo de tempo inválido ou ausente (não ordenado)",
        "zh-TW": "時間戳非法或缺失（未參與排序）",
    },
    "core.event_replay.reason.ts_missing": {
        "zh": "事件缺少 ts 字段（字段不存在，不是值为空）",
        "en": "the event has no ts field (the key is absent, not an empty value)",
        "ja": "イベントに ts フィールドがない（キー不在であり、空値ではない）",
        "ko": "이벤트에 ts 필드가 없음(키 부재이며 빈 값이 아님)",
        "es": "el evento no tiene el campo ts (la clave no existe; no es un valor vacío)",
        "fr": "l'événement n'a pas de champ ts (la clé est absente, ce n'est pas une valeur vide)",
        "de": "Das Ereignis hat kein ts-Feld (der Schlüssel fehlt, es ist kein leerer Wert)",
        "ru": "у события нет поля ts (ключ отсутствует, а не пустое значение)",
        "pt": "o evento não tem o campo ts (a chave está ausente; não é um valor vazio)",
        "zh-TW": "事件缺少 ts 欄位（欄位不存在，不是值為空）",
    },
    "core.event_replay.reason.ts_invalid": {
        "zh": "ts 存在但无法解析为时间（含 null）",
        "en": "ts is present but cannot be parsed as a time (including null)",
        "ja": "ts は存在するが時刻として解釈できない（null を含む）",
        "ko": "ts가 있지만 시각으로 해석할 수 없음(null 포함)",
        "es": "ts existe pero no se puede interpretar como hora (incluido null)",
        "fr": "ts est présent mais ne peut pas être interprété comme une heure (y compris null)",
        "de": "ts ist vorhanden, lässt sich aber nicht als Zeit interpretieren (einschließlich null)",
        "ru": "ts присутствует, но не разбирается как время (включая null)",
        "pt": "ts está presente mas não pode ser interpretado como hora (incluindo null)",
        "zh-TW": "ts 存在但無法解析為時間（含 null）",
    },
    "core.event_replay.err.out_of_order": {
        "zh": "时间回退：第 {prev_index} 条（{prev_ts}）之后是第 {curr_index} 条（{curr_ts}）",
        "en": "time went backwards: event {prev_index} ({prev_ts}) is followed by event {curr_index} ({curr_ts})",
        "ja": "時刻が逆行：{prev_index} 番目（{prev_ts}）の後に {curr_index} 番目（{curr_ts}）",
        "ko": "시간 역행: {prev_index}번째({prev_ts}) 뒤에 {curr_index}번째({curr_ts})",
        "es": "el tiempo retrocede: al evento {prev_index} ({prev_ts}) le sigue el evento {curr_index} ({curr_ts})",
        "fr": "le temps recule : l'événement {prev_index} ({prev_ts}) est suivi de l'événement {curr_index} ({curr_ts})",
        "de": "Die Zeit läuft rückwärts: Auf Ereignis {prev_index} ({prev_ts}) folgt Ereignis {curr_index} ({curr_ts})",
        "ru": "время идёт назад: за событием {prev_index} ({prev_ts}) следует событие {curr_index} ({curr_ts})",
        "pt": "o tempo retrocede: o evento {prev_index} ({prev_ts}) é seguido pelo evento {curr_index} ({curr_ts})",
        "zh-TW": "時間回退：第 {prev_index} 條（{prev_ts}）之後是第 {curr_index} 條（{curr_ts}）",
    },
    "core.event_replay.err.seq_start": {
        "zh": "seq_start 必须显式给 0 或 1，收到 {value}",
        "en": "seq_start must be explicitly 0 or 1, got {value}",
        "ja": "seq_start は 0 または 1 を明示する必要があります（受信値 {value}）",
        "ko": "seq_start는 0 또는 1을 명시해야 합니다(수신값 {value})",
        "es": "seq_start debe ser explícitamente 0 o 1; se recibió {value}",
        "fr": "seq_start doit valoir explicitement 0 ou 1 ; reçu {value}",
        "de": "seq_start muss ausdrücklich 0 oder 1 sein, erhalten: {value}",
        "ru": "seq_start должен быть явно 0 или 1, получено {value}",
        "pt": "seq_start deve ser explicitamente 0 ou 1; recebido {value}",
        "zh-TW": "seq_start 必須顯式給 0 或 1，收到 {value}",
    },
    "core.event_replay.err.events_type": {
        "zh": "第 {index} 个事件不是 Mapping：{type}",
        "en": "event {index} is not a Mapping: {type}",
        "ja": "{index} 番目のイベントが Mapping ではない：{type}",
        "ko": "{index}번째 이벤트가 Mapping이 아님: {type}",
        "es": "el evento {index} no es un Mapping: {type}",
        "fr": "l'événement {index} n'est pas un Mapping : {type}",
        "de": "Ereignis {index} ist kein Mapping: {type}",
        "ru": "событие {index} не является Mapping: {type}",
        "pt": "o evento {index} não é um Mapping: {type}",
        "zh-TW": "第 {index} 個事件不是 Mapping：{type}",
    },
    "core.event_replay.err.known_types": {
        "zh": "known_types 必须是字符串集合，不能是单个字符串",
        "en": "known_types must be a collection of strings, not a single string",
        "ja": "known_types は文字列の集合である必要があり、単一の文字列は不可",
        "ko": "known_types는 문자열 컬렉션이어야 하며 단일 문자열은 안 됨",
        "es": "known_types debe ser una colección de cadenas, no una sola cadena",
        "fr": "known_types doit être une collection de chaînes, pas une seule chaîne",
        "de": "known_types muss eine Sammlung von Zeichenketten sein, keine einzelne Zeichenkette",
        "ru": "known_types должен быть набором строк, а не одной строкой",
        "pt": "known_types deve ser uma coleção de strings, não uma única string",
        "zh-TW": "known_types 必須是字串集合，不能是單一字串",
    },
    "core.event_replay.summary": {
        "zh": "共 {total} 条：已定序 {ordered} 条，无时区 {naive} 条，时间戳非法 {invalid} 条；缺口 {gap_missing} 个序号，乱序 {out_of_order} 处",
        "en": "{total} event(s): {ordered} ordered, {naive} without timezone, {invalid} with invalid timestamps; {gap_missing} missing seq value(s), {out_of_order} out-of-order spot(s)",
        "ja": "合計 {total} 件：整列済み {ordered} 件、タイムゾーンなし {naive} 件、タイムスタンプ不正 {invalid} 件；欠番 {gap_missing} 個、順序逆行 {out_of_order} 箇所",
        "ko": "총 {total}건: 정렬 {ordered}건, 시간대 없음 {naive}건, 타임스탬프 오류 {invalid}건; 결번 {gap_missing}개, 순서 역행 {out_of_order}곳",
        "es": "{total} evento(s): {ordered} ordenados, {naive} sin zona horaria, {invalid} con marca de tiempo inválida; {gap_missing} valores de seq faltantes, {out_of_order} puntos fuera de orden",
        "fr": "{total} événement(s) : {ordered} ordonnés, {naive} sans fuseau, {invalid} avec horodatage invalide ; {gap_missing} valeurs de seq manquantes, {out_of_order} points hors ordre",
        "de": "{total} Ereignis(se): {ordered} geordnet, {naive} ohne Zeitzone, {invalid} mit ungültigem Zeitstempel; {gap_missing} fehlende seq-Werte, {out_of_order} Unordnungsstellen",
        "ru": "всего {total}: упорядочено {ordered}, без часового пояса {naive}, с неверной меткой {invalid}; пропущено значений seq {gap_missing}, нарушений порядка {out_of_order}",
        "pt": "{total} evento(s): {ordered} ordenados, {naive} sem fuso horário, {invalid} com carimbo de tempo inválido; {gap_missing} valores de seq ausentes, {out_of_order} pontos fora de ordem",
        "zh-TW": "共 {total} 條：已定序 {ordered} 條，無時區 {naive} 條，時間戳非法 {invalid} 條；缺口 {gap_missing} 個序號，亂序 {out_of_order} 處",
    },
    "core.event_replay.issue.duplicate_seq": {
        "zh": "序号重复：{seq}（出现 {count} 次）",
        "en": "duplicate seq: {seq} (appears {count} times)",
        "ja": "重複した seq：{seq}（{count} 回）",
        "ko": "중복 seq: {seq}({count}회)",
        "es": "seq duplicado: {seq} (aparece {count} veces)",
        "fr": "seq en double : {seq} (apparaît {count} fois)",
        "de": "doppelte seq: {seq} ({count}-mal)",
        "ru": "повторяющийся seq: {seq} (встречается {count} раз)",
        "pt": "seq duplicado: {seq} (aparece {count} vezes)",
        "zh-TW": "序號重複：{seq}（出現 {count} 次）",
    },
    "core.event_replay.issue.gap": {
        "zh": "缺失序号区间 {start}..{end}",
        "en": "missing seq range {start}..{end}",
        "ja": "欠番の範囲 {start}..{end}",
        "ko": "결번 구간 {start}..{end}",
        "es": "rango de seq ausente {start}..{end}",
        "fr": "plage de seq manquante {start}..{end}",
        "de": "fehlender seq-Bereich {start}..{end}",
        "ru": "пропущенный диапазон seq {start}..{end}",
        "pt": "intervalo de seq ausente {start}..{end}",
        "zh-TW": "缺失序號區間 {start}..{end}",
    },
    "core.event_replay.issue.order_inferred": {
        "zh": "同一时刻缺少 seq，顺序按输入推断：第 {left} 与第 {right} 条",
        "en": "same instant with a missing seq; order inferred from input: events {left} and {right}",
        "ja": "同一時刻で seq が欠落、順序は入力から推定：{left} 番目と {right} 番目",
        "ko": "같은 시각에 seq 누락, 순서는 입력에서 추론: {left}번째와 {right}번째",
        "es": "mismo instante con seq ausente; orden inferido de la entrada: eventos {left} y {right}",
        "fr": "même instant avec seq manquant ; ordre déduit de l'entrée : événements {left} et {right}",
        "de": "gleicher Zeitpunkt ohne seq; Reihenfolge aus der Eingabe abgeleitet: Ereignis {left} und {right}",
        "ru": "один момент без seq; порядок выведен из входа: события {left} и {right}",
        "pt": "mesmo instante sem seq; ordem inferida da entrada: eventos {left} e {right}",
        "zh-TW": "同一時刻缺少 seq，順序依輸入推斷：第 {left} 與第 {right} 條",
    },
    "core.event_replay.issue.unknown_type": {
        "zh": "未知事件类型：{type}（{count} 条）",
        "en": "unknown event type: {type} ({count} event(s))",
        "ja": "未知のイベント種別：{type}（{count} 件）",
        "ko": "알 수 없는 이벤트 유형: {type}({count}건)",
        "es": "tipo de evento desconocido: {type} ({count} evento(s))",
        "fr": "type d'événement inconnu : {type} ({count} événement(s))",
        "de": "unbekannter Ereignistyp: {type} ({count} Ereignis(se))",
        "ru": "неизвестный тип события: {type} ({count})",
        "pt": "tipo de evento desconhecido: {type} ({count} evento(s))",
        "zh-TW": "未知事件類型：{type}（{count} 條）",
    },
}
