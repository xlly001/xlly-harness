# -*- coding: utf-8 -*-
"""事件总线的丢弃诊断通道（从 ``event_bus.py`` 拆出）。

为什么单独成件
--------------
``event_bus.py`` 已接近 1200 行硬上限（``tests/code_budget_test.py``），而
丢弃诊断是**可独立验证**的一块：独立序号空间、同步直投、异常隔离。拆开后
主总线只保留一行委托，新增能力继续往本文件加，不靠删减注释腾空间。

职责边界
--------
- ``BusDropEvent``：诊断事件信封（kind=``bus_drop``），**不复用业务序号**；
- ``DropChannel``：为每条被丢弃的业务事件生成一条诊断事件，同步投递给所有
  ``subscribe_drops`` 观察者；观察者异常被隔离并计数。

``DropChannel`` 本身不持有队列、不创建协程、不读写主事件流的
``delivered/dropped`` 口径，因此不会出现「丢弃通知自身被丢弃 → 递归自激」
的问题。``_SubQueue`` 只是一个被总线（订阅者队列 + 入口队列）持有的有界容器，
它不做投递、不记账，丢弃账本仍由总线统一写。
"""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Iterable, List, Optional, Tuple

from .events import Event

__all__ = ["BusDropEvent", "DropChannel", "_SubQueue"]


@dataclass
class BusDropEvent(Event):
    """丢弃诊断事件（独立通道）。

    payload 约定键：``token``（订阅者 token，入口/超限为 None）、
    ``dropped_kind`` / ``dropped_seq``（被丢事件的 kind 与业务序号）、
    ``reason``、``total``（该维度累计丢弃数）。

    ``seq`` 使用**诊断独立序号空间**（从 1 起），不占用业务事件的序号，
    避免主事件流出现「丢包检测」无法解释的空洞。
    """

    kind: str = "bus_drop"


class _SubQueue:
    """有界事件队列（订阅者队列与总线入口队列**共用同一份**实现）。

    为什么不用 ``asyncio.Queue``
    ----------------------------
    ``asyncio.Queue`` 满时只能「拒绝新元素」，无法在满时替换同
    ``(kind, session_id)`` 的旧事件，也无法把「被挤掉的那一条」交还给总线记账。
    这里用 ``deque`` + ``asyncio.Event`` 自建，行为完全可控。

    入口队列（``EventBus._inbound``）也用它，策略由
    ``EventBus._ingress_policy()`` 显式映射（``coalesce_same_kind`` 在入口层
    退化为 ``drop_newest``），因此「满时丢谁」只有这一套代码，不会在主总线
    里再手写一遍后漏掉挤旧记账：

    - ``put_nowait(ev)`` 返回 ``(accepted, dropped_event, reason)``；
      ``accepted`` 表示新事件是否进入队列，``dropped_event`` 是被丢弃/被替换的
      那一条（``drop_newest`` 时就是新事件本身），``reason`` 用于账本归因；
    - 队列容量恒为 ``maxsize``，绝不无限增长；
    - 读端 ``get()`` 是协作式等待（``Event``），不阻塞其他协程。

    接口刻意与 ``asyncio.Queue`` 的子集同名（``qsize/empty/full/get_nowait/
    put_nowait/get/task_done``），既有调用方与测试无需感知替换。
    """

    __slots__ = ("_items", "_maxsize", "_policy", "_wakeup")

    def __init__(self, maxsize: int, policy: str) -> None:
        self._items: Deque[Any] = deque()
        self._maxsize = maxsize
        self._policy = policy
        self._wakeup = asyncio.Event()

    # ── 只读视图 ────────────────────────────────────────────────
    @property
    def capacity(self) -> int:
        """该订阅队列的硬容量（按订阅覆盖时与总线默认值可能不同）。"""
        return self._maxsize

    def qsize(self) -> int:
        return len(self._items)

    def empty(self) -> bool:
        return not self._items

    def full(self) -> bool:
        return len(self._items) >= self._maxsize

    # ── 读端 ────────────────────────────────────────────────────
    async def get(self) -> Any:
        while not self._items:
            self._wakeup.clear()
            await self._wakeup.wait()
        return self._items.popleft()

    def get_nowait(self) -> Any:
        try:
            return self._items.popleft()
        except IndexError:
            raise asyncio.QueueEmpty() from None

    def task_done(self) -> None:
        """对齐 ``asyncio.Queue`` 的接口；本队列不实现 ``join()`` 完成计数。"""
        return None

    # ── 写端 ────────────────────────────────────────────────────
    def put_nowait(self, ev: Any) -> Tuple[bool, Any, str]:
        """入队；满时按策略处理，**永不阻塞**，并返回被丢弃的事件与原因。"""
        if len(self._items) < self._maxsize:
            self._items.append(ev)
            self._wakeup.set()
            return True, None, ""

        policy = self._policy
        if policy == "coalesce_same_kind":
            key = _coalesce_key(ev)
            # 按索引删除而非 deque.remove：事件 dataclass 可能按值相等，
            # remove 会删掉「值相等但并非这一条」的元素，改为下标精确定位。
            for idx in range(len(self._items)):
                old = self._items[idx]
                if _coalesce_key(old) == key:
                    del self._items[idx]
                    self._items.append(ev)
                    self._wakeup.set()
                    return True, old, "coalesced"
            # 没有同键可合并：显式回退 drop_oldest，回退本身也计数
            old = self._items.popleft()
            self._items.append(ev)
            self._wakeup.set()
            return True, old, "coalesce_fallback_oldest"

        if policy == "drop_oldest":
            old = self._items.popleft()
            self._items.append(ev)
            self._wakeup.set()
            return True, old, "drop_oldest"

        # drop_newest：拒收新事件，既有积压原样保留
        return False, ev, "drop_newest"

    def drain_all(self) -> List[Any]:
        """清空并返回剩余事件（退订时放弃积压）。"""
        items = list(self._items)
        self._items.clear()
        return items


def _coalesce_key(ev: Any) -> Tuple[Any, Any]:
    """合并键：同类事件内按会话区分，避免把不同会话的状态揉成一条。"""
    return (getattr(ev, "kind", None), getattr(ev, "session_id", None))


class DropChannel:
    """丢弃诊断的独立序号空间 + 同步直投 + 异常隔离。

    ``observers`` 由总线传入（当前订阅表快照），``alive(sub)`` 用于过滤
    分发过程中已被退订的对象，``log(message)`` 是总线自己的日志钩子。
    """

    __slots__ = ("_next_seq", "emitted", "errors")

    def __init__(self) -> None:
        self._next_seq = 1
        #: 已发出的诊断事件数（不含被过滤掉的观察者）。
        self.emitted = 0
        #: 诊断回调自身抛异常的次数。
        self.errors = 0

    @property
    def next_seq(self) -> int:
        """下一条诊断事件将使用的序号（独立于业务 ``seq``）。"""
        return self._next_seq

    def emit(self, ev: Any, *, token: Optional[int], total: int, reason: str,
             observers: Iterable[Any], alive: Callable[[Any], bool],
             log: Callable[[str], None]) -> None:
        """为一次丢弃生成并同步投递一条 ``BusDropEvent``。

        没有诊断订阅者时直接返回（不构造对象）；构造或投递失败都被隔离，
        计数在 ``errors`` 上，绝不反向打断总线。
        """
        drop_subs = [
            sub for sub in observers
            if getattr(sub, "channel", "") == "drops"
        ]
        if not drop_subs:
            return
        try:
            session = str(getattr(ev, "session_id", "") or "")
            seq = int(getattr(ev, "seq", 0) or 0)
        except Exception:                          # pragma: no cover - 异常对象兜底
            session, seq = "", 0
        notice = BusDropEvent(
            session_id=session,
            task_id=getattr(ev, "task_id", None),
            parent_id=getattr(ev, "parent_id", None),
            seq=self._next_seq,
            payload={
                "token": token,
                "dropped_kind": getattr(ev, "kind", "") or "",
                "dropped_seq": seq,
                "reason": reason,
                "total": total,
            },
        )
        self._next_seq += 1
        self.emitted += 1
        for sub in drop_subs:
            if not alive(sub):
                continue
            if sub.sessions is not None and session not in sub.sessions:
                continue
            try:
                sub.handler(notice)
                sub.handled += 1
            except Exception as exc:               # 诊断回调失败不能打断总线
                sub.errors += 1
                self.errors += 1
                log("丢弃诊断回调异常 token=%s: %r" % (sub.token, exc))
