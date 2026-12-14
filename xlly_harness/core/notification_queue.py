# -*- coding: utf-8 -*-
"""通知队列：有界 + 三级优先级 + 去重（纯内存）。

定位
----
纯标准库、零第三方依赖、无平台分支的**库层**。它不管通知怎么发、发给谁：
调用方把「一条通知长什么样」交给 :class:`NotificationQueue`，再由上层按
:meth:`NotificationQueue.drain` 取走。本模块不做 IO、不打印、不导入时钟模块
（时间一律由调用方以 ``now`` 传入），因此 Windows / Linux / macOS / Termux
共用同一份代码。

四条不可让渡的语义
------------------
1. **有界**：容量由构造参数 ``capacity`` 决定，绝不超过。满时淘汰「最低
   优先级里最旧」的一条（同级按入队序号），并把 ``dropped`` 加一；被淘汰
   的那条通过 :attr:`EnqueueResult.evicted` **显式交还**调用方，不存在
   「悄悄少了一条但没人知道」。
2. **优先级**：``high`` / ``normal`` / ``low`` 三档；同优先级严格 FIFO。
   ``peek()`` / ``drain()`` 的输出顺序固定为 高 -> 普通 -> 低，同级按入队序。
3. **去重**：同一 ``dedupe_key`` 在 ``dedupe_window`` 内合并为一条，``count``
   累加、``last_ts`` 更新；窗口外视为新通知（旧条目仍留在队列里，去重索引
   改指新条目）。``dedupe_window <= 0`` 表示**不做去重**——0 不是「永远
   合并」，这一点有独立断言。
4. **副本**：``peek()`` / ``drain()`` 返回的都是深拷贝；调用方改返回的列表、
   改 ``payload``（含嵌套结构）都不会穿透到队列内部。

计数
----
:meth:`NotificationQueue.snapshot` 给出三个**互不混算**的累计量：

* ``size``：当前在队条数（``drain()`` 后归零）；
* ``dropped``：因容量满被淘汰的条数；
* ``merged``：命中去重窗口、被合并进去的次数（每合并一次 +1）。

三者的口径彼此独立，不要用减法互相推算：合并进来的通知不占位，也不计
``dropped``；被淘汰的通知既不占位，也不计 ``merged``。

时间口径
--------
``now`` 必须由调用方给：``enqueue(..., now=...)``。设
``delta = now - 该条 last_ts``，仅当 ``0 <= delta <= dedupe_window`` 时合并；
``delta < 0``（时钟回拨）按窗口外处理，避免「时间倒退导致永久合并」。

多语言
------
面向用户的异常与统计摘要只带 i18n key + 参数，由 :func:`_t` 取词；词条未
注册时回落到本文件的 zh/en 最小表（i18n 底座既有约定）。key 见
:data:`MESSAGE_KEYS`，正式十语种词条块由集成方补录，本模块不写任何语种文件。
"""
from __future__ import annotations

import copy
import math
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

__all__ = [
    "SCHEMA",
    "PRIORITY_HIGH",
    "PRIORITY_NORMAL",
    "PRIORITY_LOW",
    "PRIORITIES",
    "DEFAULT_DEDUPE_WINDOW",
    "MESSAGE_KEYS",
    "NotificationQueueError",
    "Notification",
    "QueueStats",
    "EnqueueResult",
    "NotificationQueue",
]

#: 队列口径标识（进统计快照自证，不影响排序与去重）。
SCHEMA = "xlly.notification_queue/1"

#: 三档优先级（高 -> 低）；字符串是稳定协议值，不随界面文案改动。
PRIORITY_HIGH = "high"
PRIORITY_NORMAL = "normal"
PRIORITY_LOW = "low"
PRIORITIES = (PRIORITY_HIGH, PRIORITY_NORMAL, PRIORITY_LOW)

#: 优先级 -> 排序权重（越小越先出队）。
_RANK = {PRIORITY_HIGH: 0, PRIORITY_NORMAL: 1, PRIORITY_LOW: 2}

#: 默认去重窗口：``0`` 表示默认不去重（显式选择，而不是忘了传）。
DEFAULT_DEDUPE_WINDOW = 0.0

#: 面向用户文本的 i18n key（代码只交 key，不在此处写语种文本）。
MESSAGE_KEYS = {
    "config": "core.notification_queue.error.config",
    "summary": "core.notification_queue.stats.summary",
}

#: i18n 尚未合并时的最小回退（zh/en）；正式十语种词条块随批次交付。
_FALLBACK = {
    "core.notification_queue.error.config": {
        "zh": "通知队列参数非法：{field}={value}（期望 {expectation}）",
        "en": "invalid notification queue option: {field}={value} (expected {expectation})",
    },
    "core.notification_queue.stats.summary": {
        "zh": "通知队列：待处理 {size}/{capacity}，因容量淘汰 {dropped}，去重合并 {merged}",
        "en": "notification queue: {size}/{capacity} pending, {dropped} dropped by capacity, {merged} merged by dedupe",
    },
}


def _t(key: str, fallback: str, **kw: Any) -> str:
    """i18n 取词；key 未注册时回落本文件的英文兜底串。"""
    try:
        from ..i18n import t as _translate

        text = _translate(key, **kw)
        if text != key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return fallback.format(**kw)
    except (KeyError, IndexError, ValueError):
        return fallback


class NotificationQueueError(ValueError):
    """队列参数错误（非法容量、优先级、时间戳、载荷或去重键）。"""


def _config_error(field: str, value: Any, expectation: str) -> NotificationQueueError:
    """构造配置类错误；文本只走 i18n key + 参数。"""
    return NotificationQueueError(_t(
        MESSAGE_KEYS["config"],
        "invalid {field}: {value} (expected {expectation})",
        field=field, value=value, expectation=expectation))


def _check_positive_int(field: str, value: Any) -> int:
    """正整数校验（``bool`` 不算整数，避免 ``True`` 被当成 1）。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _config_error(field, value, "a positive integer")
    return int(value)


def _check_finite(field: str, value: Any) -> float:
    """有限数值校验；``NaN`` / ``Inf`` / 非数值一律显式报错。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _config_error(field, value, "a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise _config_error(field, value, "a finite number")
    return number


def _check_priority(value: Any) -> str:
    """优先级归一：大小写不敏感、去首尾空白；未知值显式报错。"""
    if not isinstance(value, str):
        raise _config_error("priority", value, "one of high/normal/low")
    text = value.strip().lower()
    if text not in _RANK:
        raise _config_error("priority", value, "one of high/normal/low")
    return text


def _check_dedupe_key(value: Any) -> str:
    """去重键归一：``None`` 视作空键（不去重）；非字符串显式报错。"""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _config_error("dedupe_key", value, "a string or None")
    return value.strip()


def _copy_payload(value: Any) -> Dict[str, Any]:
    """载荷归一：``None`` 视作空映射；深拷贝后入库，切断外部引用。"""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise _config_error("payload", value, "a mapping or None")
    return copy.deepcopy(dict(value))


# ── 数据模型 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class Notification:
    """一条通知的只读快照（出队/窥视时返回；改动它不影响队列内部）。"""

    notification_id: str
    priority: str
    payload: Dict[str, Any]
    dedupe_key: str
    count: int
    first_ts: float
    last_ts: float
    seq: int

    def as_dict(self) -> Dict[str, Any]:
        """结构化快照（``payload`` 也是深拷贝，避免二次穿透）。"""
        return {
            "notification_id": self.notification_id,
            "priority": self.priority,
            "payload": copy.deepcopy(self.payload),
            "dedupe_key": self.dedupe_key,
            "count": int(self.count),
            "first_ts": float(self.first_ts),
            "last_ts": float(self.last_ts),
            "seq": int(self.seq),
        }


@dataclass(frozen=True)
class QueueStats:
    """某一时刻的计数快照（构造后不变，可安全跨线程传递）。

    ``size`` / ``dropped`` / ``merged`` 三个口径独立，见模块 docstring。
    """

    size: int = 0
    dropped: int = 0
    merged: int = 0
    capacity: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "schema": SCHEMA,
            "size": int(self.size),
            "dropped": int(self.dropped),
            "merged": int(self.merged),
            "capacity": int(self.capacity),
        }

    def describe(self) -> str:
        """一行人类可读摘要（走 i18n，缺词条时回落英文兜底）。"""
        return _t(
            MESSAGE_KEYS["summary"],
            "notification queue: {size}/{capacity} pending, "
            "{dropped} dropped by capacity, {merged} merged by dedupe",
            size=self.size, capacity=self.capacity,
            dropped=self.dropped, merged=self.merged)


@dataclass(frozen=True)
class EnqueueResult:
    """一次入队的结果：``merged`` 说明是否并入既有条目，``evicted`` 说明
    是否因容量满淘汰了别人（被淘汰的那条原样交还，不允许静默丢弃）。
    """

    notification: Notification
    merged: bool = False
    evicted: Optional[Notification] = None


class _Entry:
    """队列内部条目（可变；对外一律以 :class:`Notification` 深拷贝出去）。"""

    __slots__ = ("notification_id", "priority", "payload", "dedupe_key",
                 "count", "first_ts", "last_ts", "seq")

    def __init__(self, notification_id: str, priority: str,
                 payload: Dict[str, Any], dedupe_key: str,
                 moment: float, seq: int) -> None:
        self.notification_id = notification_id
        self.priority = priority
        self.payload = payload
        self.dedupe_key = dedupe_key
        self.count = 1
        self.first_ts = moment
        self.last_ts = moment
        self.seq = seq


def _copy_out(entry: _Entry) -> Notification:
    """内部条目 -> 对外只读快照（载荷深拷贝，杜绝穿透）。"""
    return Notification(
        notification_id=entry.notification_id,
        priority=entry.priority,
        payload=copy.deepcopy(entry.payload),
        dedupe_key=entry.dedupe_key,
        count=entry.count,
        first_ts=entry.first_ts,
        last_ts=entry.last_ts,
        seq=entry.seq)


# ── 队列 ──────────────────────────────────────────────────────

class NotificationQueue:
    """线程安全的有界通知队列（三档优先级 + 去重窗口）。

    参数
    ----
    capacity : int
        容量上限（条数），必须为正整数；满时淘汰「最低优先级里最旧」。
    dedupe_window : float
        去重窗口（时间单位与 ``now`` 一致）；``<= 0`` 表示不去重。
    """

    def __init__(self, capacity: int,
                 dedupe_window: float = DEFAULT_DEDUPE_WINDOW) -> None:
        self._capacity = _check_positive_int("capacity", capacity)
        self._window = _check_finite("dedupe_window", dedupe_window)
        self._lock = threading.RLock()
        self._items: List[_Entry] = []
        self._index: Dict[str, _Entry] = {}
        self._next_seq = 1
        self._dropped = 0
        self._merged = 0

    # ── 只读属性 ──
    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def dedupe_window(self) -> float:
        return self._window

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    # ── 写 ──
    def enqueue(self, priority: str, payload: Optional[Mapping] = None, *,
                now: float, dedupe_key: str = "") -> EnqueueResult:
        """入队一条通知；返回本次结果（是否合并、是否淘汰了别人）。

        ``now`` 必须由调用方传入；本模块不读时钟。
        """
        prio = _check_priority(priority)
        body = _copy_payload(payload)
        moment = _check_finite("now", now)
        key = _check_dedupe_key(dedupe_key)
        with self._lock:
            hit = self._mergeable(key, moment)
            if hit is not None:
                hit.count += 1
                hit.last_ts = moment
                self._merged += 1
                return EnqueueResult(notification=_copy_out(hit), merged=True)
            seq = self._next_seq
            self._next_seq += 1
            entry = _Entry("nq-%d" % seq, prio, body, key, moment, seq)
            evicted = self._make_room()
            self._items.append(entry)
            if key and self._window > 0:
                self._index[key] = entry
            return EnqueueResult(notification=_copy_out(entry), merged=False,
                                 evicted=evicted)

    def _mergeable(self, key: str, moment: float) -> Optional[_Entry]:
        """命中去重窗口则返回既有条目；空键 / 未开窗口 / 窗口外返回 None。"""
        if not key or self._window <= 0:
            return None
        entry = self._index.get(key)
        if entry is None:
            return None
        delta = moment - entry.last_ts
        if 0 <= delta <= self._window:
            return entry
        return None

    def _make_room(self) -> Optional[Notification]:
        """容量已满时淘汰「最低优先级里最旧」的一条并计数。"""
        if len(self._items) < self._capacity:
            return None
        victim = self._lowest_oldest()
        if victim is None:
            return None
        self._items.remove(victim)
        if victim.dedupe_key and self._index.get(victim.dedupe_key) is victim:
            self._index.pop(victim.dedupe_key, None)
        self._dropped += 1
        return _copy_out(victim)

    def _lowest_oldest(self) -> Optional[_Entry]:
        """最低优先级里入队最早的一条；内部列表按 seq 升序，故首次命中即最旧。"""
        victim: Optional[_Entry] = None
        for entry in self._items:
            if victim is None or _RANK[entry.priority] > _RANK[victim.priority]:
                victim = entry
        return victim

    # ── 读 ──
    def _ordered(self) -> List[_Entry]:
        """出队顺序：高 -> 普通 -> 低；同级按入队序号。"""
        return sorted(self._items, key=lambda e: (_RANK[e.priority], e.seq))

    def peek(self, limit: Optional[int] = None) -> List[Notification]:
        """按出队顺序返回快照，**不清空**；``limit`` 可限制条数。"""
        if limit is not None:
            limit = _check_positive_int("limit", limit)
        with self._lock:
            ordered = self._ordered()
            if limit is not None:
                ordered = ordered[:limit]
            return [_copy_out(entry) for entry in ordered]

    def drain(self) -> List[Notification]:
        """清空队列并返回全部快照（按出队顺序）；空队列返回 ``[]``。"""
        with self._lock:
            out = [_copy_out(entry) for entry in self._ordered()]
            self._items = []
            self._index.clear()
            return out

    def snapshot(self) -> QueueStats:
        """取计数快照；``dropped`` / ``merged`` 是累计量，不随 ``drain`` 归零。"""
        with self._lock:
            return QueueStats(
                size=len(self._items),
                dropped=self._dropped,
                merged=self._merged,
                capacity=self._capacity)
