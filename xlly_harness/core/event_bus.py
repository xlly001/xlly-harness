# -*- coding: utf-8 -*-
"""模块 C：全局事件总线（asyncio 版）。

**能力扩充当前无生产调用方，仅测试覆盖**：``core/superagent_runtime.py``
尚未接入本总线的 session 过滤 / ``publish_sync`` / ``subscribe_drops``；
这三项只有 ``tests/event_bus_test.py`` 直接验证，背压回归
（``event_bus_backpressure_test.py``）**不覆盖**它们。

行数纪律：本文件已贴 1200 行硬上限（``tests/code_budget_test.py``）。新增能力
优先拆到 ``event_bus_drop.py``（丢弃记账与诊断通道）或 ``event_bus_sync.py``
（``publish_sync`` 三态），**不要靠删减注释或吞掉能力腾空间**；剩余行数以
`python tests/code_budget_test.py` 的现算读数为准，文档不钉具体数字——钉死的
数字下一次编辑就变假话。贴线必须当红灯看。

为什么与 `xlly_harness/events/bus.py` 分开
------------------------------------------
旧的 `events/bus.py` 是**同步**（threading + queue.Queue）的触发器总线，
事件模型是 `(kind, data, source)`，服务对象是 HTTP 进程内的 events 子系统。
本模块是内核编排层的**异步**总线，事件必须原样携带
`session_id / task_id / parent_id`，供会话、任务、TUI 在同一个事件循环里
扇出。两者语义不同，因此单独成件，**不改旧总线**。

结构
----
::

    publish(ev) --> _inbound（有界） --> _dispatch 协程
                                          |
                                          +--> 每个订阅者的有界队列
                                                 |
                                                 +--> _consume 协程 --> handler

- `publish` 只做 `put_nowait`，**永不等待**慢订阅者；
- 每个订阅者一条队列 + 一条消费协程，单个慢 handler 不拖住其他订阅者；
- 订阅队列满时按策略丢弃并计数（`stats()` / `dropped_for(token)`）；
- handler 异常就地吞掉并计数（可选 `log_hook`），不影响总线与其他订阅者；
- `subscribe(..., replay=N)` 把最近 N 条历史事件先灌入新订阅者，用于 TUI
  后接入时补画面。

背压与「什么时候会阻塞」
----------------------
本总线的**唯一阻塞条件**是事件循环本身被占死，而不是任何一条队列满：

1. 入口队列有界（`max_inbound`），`publish`/`publish_nowait` 只做
   `put_nowait`，满了按策略丢，**调用方永不被排队**；入口与订阅队列共用
   `event_bus_drop._SubQueue` 的同一套策略，被挤掉的旧事件与拒收的新事件
   **都**计入 `inbound_dropped` 并各发一条 `BusDropEvent`（`token=None`）；
2. 订阅者队列有界（`max_queue`），满时按 `policy` 处理并计入丢弃账本，
   分配事件的 `_dispatch` 协程永不 `await` 队列写入；
3. 因此「永久不消费的订阅者」只会让它自己的队列停在 `max_queue` 并持续
   计入丢弃，发布方仍能跑完；
4. **例外**：同步 handler 里做 `time.sleep` / 长 CPU 计算会阻塞整个事件循环，
   此时所有协程（含发布方）都会被拖住；耗时 handler 必须写成 `async def`
   并 `await`（异步 handler 是协作式的，不阻塞发布方）。这条边界写进
   `tests/event_bus_backpressure_test.py` 的实测里，不靠文档承诺。

丢弃语义（显式，不悄悄丢）
--------------------------
三种策略（`BACKPRESSURE_POLICIES`）：

- ``drop_oldest``：挤掉队列里最旧一条，保留最新（UI 关心「现在」）；
- ``drop_newest``：丢弃新到的一条，保留既有积压（审计关心已收部分）；
- ``coalesce_same_kind``：按 ``(kind, session_id)`` 合并同类事件——同键的旧事件
  被新事件替换（计入丢弃），无同键可合并时**显式回退** ``drop_oldest``，
  回退本身也计入丢弃账本（`reason=coalesce_fallback_oldest`）。

每一条被丢弃的事件都进账本，可查询：

- 计数：`stats()`、`dropped_for(token)`、`drop_stats()`；
- 归因：`by_kind` 分布、最近一次丢弃的 `seq/kind/reason`；
- 序列可验证：`seq` 在入队时单调分配，被丢的事件会在消费侧形成**显式序号空洞**，
  不会伪装成连续流；
- 实时上报：`drop_hook(token_or_None, event, total)`（token=None 表示入口溢出
  或超大事件），日志经 `log_hook` 落 `reason`（入口层为 `drop_oldest` /
  `drop_newest`，与被丢的那条事件对应）。

事件体上限：``max_event_bytes``（0 表示不限）。超限事件在**入入口队列前**丢弃，
计入 `oversized_dropped`，不占用任何队列内存，避免单条巨型 payload 打穿内存上限。

订阅语义
--------
- 按 kind 过滤：精确、``"*"``、``"tool.*"`` 前缀；
- 按 session 过滤：``subscribe(..., session_id="s1")`` 或传入集合，``None``
  表示不限；kind 与 session 两个条件必须**同时**满足；
- 广播：同一事件对每个匹配订阅者各投递一份，绝不「先到先得」；
- 丢弃诊断走**独立通道** ``subscribe_drops(handler)``：每丢一条事件就产出一条
  ``BusDropEvent``（kind=``bus_drop``），**同步**投递给诊断观察者，不混入主事件流。

为什么丢弃诊断不混入主事件流
----------------------------
若把 BusDropEvent 也塞进入口队列或普通订阅队列：

1. 入口满时「丢弃事件本身又被丢弃」会递归触发新的丢弃事件，形成自激循环；
2. 它会被 ``"*"`` 订阅者收到，改变主事件流的 ``delivered/dropped`` 口径，
   让事件守恒无法核对（``tests/event_bus_backpressure_test.py`` B28）；
3. 慢订阅者的积压里混进诊断事件，会进一步挤掉真正的业务事件。

因此丢弃诊断单独成通道：不影响主流程计数、不参与 seq 连续性断言，但同样落账、
同样可订阅，满足「丢弃必须可观测」。

背压策略的选择（为什么是「丢弃 + 记账」而不是「阻塞发布者」）
--------------------------------------------------------------
- 发布方通常是 agent 回合/工具调用线程，阻塞它会直接拖慢用户可感知的推理；
- 阻塞式背压要求所有订阅者持续消费，而 TUI/SSE 客户端随时可能卡住或断开，
  一个坏消费者就会把整个内核挂死（``event_bus_backpressure_test`` B25 锁的
  正是「永久不消费的订阅者不得拖死发布方」）；
- 因此选择**有界队列 + 显式丢弃**：丢多少、丢哪一条、为什么丢，全部有账
  （``stats()`` / ``drop_stats()`` / ``dropped_for()``），并产出一条丢弃事件。

默认容量与依据（四种策略共用同一组默认值）
------------------------------------------
- ``max_inbound=2048``：按「64 个并发会话 × 每轮 32 条突发事件」估算，
  覆盖一次扇出高峰而不让入口成为常态瓶颈；入口满时按 ``policy`` 丢弃。
- ``max_queue=256``：按「16 个最活跃会话 × 16 条待渲染事件」估算——一屏
  约 40 行，16 条增量足够拼出一帧；慢消费者只会卡住自己的 256 条。
- ``history_size=256``：与单订阅队列同量级，回放一屏足够。

三个订阅策略（``drop_oldest`` / ``drop_newest`` / ``coalesce_same_kind``）
**默认容量相同**，差异只在「满时丢谁」。``coalesce_same_kind`` 的合并只发生在
**订阅者队列**内：入口队列是全体订阅者共享的单一队列，不存在「同一订阅者的
同键积压」，因此入口层按 ``drop_newest`` 处理（显式声明，不静默变成别的策略）。
容量可按订阅覆盖：``subscribe(..., max_queue=N)``；不传则继承总线默认值。
``subscribe_drops`` 是同步直投通道，没有队列，因此不接受 ``max_queue``。

同步安全发布
------------
``publish_sync(ev)`` 可在任意线程/任意上下文调用：

- 在总线所属事件循环线程内：与 ``publish_nowait`` 等价（立即入队）；
- 在其它线程且循环正在运行：转投 ``loop.call_soon_threadsafe``；
- 循环尚未启动：进入有界待投递缓冲，由 ``start()``/首次发布时灌入；
- 循环已停止或缓冲已满：返回 ``False`` 并计入 ``deferred_dropped``。

返回值含义：跨线程转投返回 ``True`` 只表示「已交给循环」，最终仍可能因背压被
丢弃（丢弃照样走上面的账本与丢弃事件）。

``deferred_dropped`` 是**唯一**「只计数、不发 BusDropEvent」的丢弃路径
------------------------------------------------------------------
循环尚未启动时，缓冲满（``max_inbound`` 条）的新事件被拒绝，只把
``deferred_dropped`` 加一。理由：此刻既没有事件循环，也没有已注册的订阅者，
不存在可以接收诊断事件的上下文；硬造一条诊断事件只能再进同一个满缓冲。

账本同时给两个口径，二者都出现在 ``stats()`` 与 ``drop_stats()`` 里：

- ``deferred_dropped_total``：**累计值，永不清零**。因此 ``start()`` 之后仍能
  读到启动前丢掉的条数，不是「丢了就永远查不到」；
- ``deferred_dropped_since_start``：**本轮值，每次 ``start()`` 归零**。同一实例
  被 ``aclose()`` 后重新 ``start()`` 时，看日志的人能凭它判断本次运行是否健康，
  而不必拿累计值猜「哪些是上一轮的」；
- ``deferred_dropped``：保留为 ``deferred_dropped_total`` 的**别名**，既有调用方
  零改动。

重启约束（**运维重置 + 测试**，不是恢复语义）
------------------------------------------------
``aclose()`` 之后允许在**同一个事件循环**内重新 ``start()``。它等价于「把总线
清空后重新开机」，**不是**断点恢复/续跑：不恢复订阅关系、不恢复未处理事件、
不复用订阅 token，也不恢复任何计数口径。具体三条，任何一条被改动都要同步改
``tests/event_bus_test.py`` 的 ``test_restart_semantics_and_deferred_counters``：

1. **订阅者不保留**：``aclose()`` 已把 ``_subs`` 清空，重启后 ``subscribers == 0``
   且旧 token 既不复活也不复用（``_next_token`` 只增）。理由：保留订阅者等于让
   已销毁的消费者继续收新事件（队列泄漏 + 悬空 handler）；而重启后的发布在
   没人的时候只进日志/丢弃账本，不会假装「投递成功」。调用方必须重新
   ``subscribe``——这是显式的，不是静默的。
2. **``_pending`` 不保留**：``aclose()`` 已把它清空并记入 ``leftovers``，重启后
   ``stats()["deferred"] == 0``。因此上一轮积压**不会**在新一轮被
   ``_flush_pending()`` 冲出来计成 deferred，``deferred_dropped_since_start``
   开局就是 0。若哪天改成保留 pending，这两条断言会先红。
3. **``_loop`` 保留、跨循环拒绝**：重启必须回到原事件循环，否则
   ``asyncio.Queue`` / 任务会跨循环绑定出难查的运行时错误。

为什么允许这个口子：运维需要「同一进程内重置总线」而不重建所有持有者引用，
测试需要「第二轮账本」可验证；两者都不需要也不允许把它当快照恢复用。启动后
正常投递阶段的所有丢弃都恢复为「计数 + 一条 BusDropEvent」。

优雅关闭与遗留事件
------------------
``aclose()`` 不再静默清队：入口残余、订阅队列残余、已被 handler 取走但未完成
的事件，全部收进 ``leftovers()`` 并计入 ``drop_stats()["shutdown_discarded"]``，
返回值给出分类计数。丢弃诊断通道的残余单独计数，不冒充业务事件。

事件契约
--------
事件模型直接取自 ``xlly_harness/core/events.py``（模块 A 的契约产物），
本模块**不再保留本地 stub**：

- `session_id` / `task_id` / `parent_id` 由事件对象自身携带，总线**原样透传**，
  历史回放返回的也是同一对象，不重建、不改写；
- `seq == 0` 表示“尚未编号”，由总线在入队时单调分配；调用方已编号
  （`seq > 0`）则保持原值，并把总线计数器抬到它之后，保证整条流单调；
- `ts` 缺省由事件类自己取当前时间，总线不覆盖。
"""
from __future__ import annotations

import asyncio
import inspect
import json
import threading
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from .event_bus_drop import BusDropEvent, DropChannel, _SubQueue
from .event_bus_sync import _running_loop, publish_sync as _publish_sync
from .events import (
    ApprovalRequestEvent,
    Event,
    SessionStateEvent,
    TaskStateEvent,
    TokenEvent,
    ToolCallEvent,
)

__all__ = [
    "Event",
    "TokenEvent",
    "ToolCallEvent",
    "ApprovalRequestEvent",
    "TaskStateEvent",
    "SessionStateEvent",
    "BusDropEvent",
    "REQUIRED_EVENTS",
    "KNOWN_KINDS",
    "validate_kind",
    "EventBus",
    "StdoutEventSink",
    "BACKPRESSURE_POLICIES",
]


#: 契约必须覆盖的 7 类事件语义（总线按 kind 字符串原样透传，不做白名单校验；
#: 本表是「覆盖闸门」的可执行清单，测试按它逐项发布与断言）。括号内为承载方式：
#:   token            -> ``TokenEvent``
#:   tool_call_start  -> ``ToolCallEvent`` + payload["phase"]="start"
#:   tool_call_end    -> ``ToolCallEvent`` + payload["phase"]="end"
#:   approval_request -> ``ApprovalRequestEvent``
#:   session_state    -> ``SessionStateEvent``
#:   error            -> 基类 ``Event(kind="error")``（payload 带 message）
#:   session_end      -> 基类 ``Event(kind="session_end")``（payload 带 reason）
REQUIRED_EVENTS: Tuple[str, ...] = (
    "token",
    "tool_call_start",
    "tool_call_end",
    "approval_request",
    "session_state",
    "error",
    "session_end",
)

#: 已知 kind 全集：契约 7 类 + 线上实际 kind（``ToolCallEvent.kind`` 是
#: ``tool_call``，开始/结束由 payload["phase"] 区分）+ 诊断通道自身。
#: 拼接/拼写错误（例如 ``tool-call``）不拒绝发布，但会计入 ``unknown_kinds``
#: 并经 ``log_hook`` 记 warning——沉默的拼写错误是最难排查的 bug。warning 按
#: kind 去重（每个 kind 只记首位一条），计数仍逐次累加。
KNOWN_KINDS: frozenset = (
    frozenset(REQUIRED_EVENTS) | frozenset(("tool_call", "bus_drop"))
)


def validate_kind(kind: Any) -> bool:
    """判断 kind 是否在已知契约内；入口/测试可据此提前发现拼写错误。"""
    return isinstance(kind, str) and kind in KNOWN_KINDS


#: 背压策略（细则见模块 docstring「丢弃语义」）：
#: - ``drop_oldest``：丢订阅者队列里最旧的一条，保留最新（UI 关心“现在”的状态）；
#: - ``drop_newest``：丢弃新到的事件，只做计数与上报（审计场景关心事件完整性）；
#: - ``coalesce_same_kind``：同 ``(kind, session_id)`` 的旧事件被新事件替换，
#:   无同键可合并时显式回退 ``drop_oldest``，回退也计入账本。
BACKPRESSURE_POLICIES: Tuple[str, ...] = (
    "drop_oldest",
    "drop_newest",
    "coalesce_same_kind",
)

Handler = Callable[[Any], Any]


# `_running_loop` 只在 event_bus_sync 里保留一份，这里导入复用。
def _is_async_callable(fn: Any) -> bool:
    """判断 handler 是否需要 await；兼容带 async ``__call__`` 的实例。"""
    if inspect.iscoroutinefunction(fn):
        return True
    call = getattr(fn, "__call__", None)
    return inspect.iscoroutinefunction(call)


def _kind_match(pattern: str, kind: Any) -> bool:
    """订阅模式匹配：``"*"`` 全匹配、精确匹配，以及 ``"tool.*"`` 前缀匹配。"""
    if pattern == "*":
        return True
    if not isinstance(kind, str):
        return False
    if pattern == kind:
        return True
    if pattern.endswith(".*"):
        return kind.startswith(pattern[:-1])
    return False


def _normalize_sessions(session_id: Any) -> Optional[frozenset]:
    """把订阅的 session 过滤条件归一化成 ``frozenset``；``None`` 表示不限。"""
    if session_id is None:
        return None
    if isinstance(session_id, str):
        return frozenset((session_id,))
    if isinstance(session_id, (bytes, bytearray)):
        raise TypeError("session_id 过滤必须是字符串或字符串集合")
    try:
        return frozenset(str(item) for item in session_id)
    except TypeError:
        raise TypeError("session_id 过滤必须是字符串或字符串集合")


def _bump(counter: Dict[Any, int], key: Any) -> None:
    """字典计数 +1 的小工具（避免每处重复 get/put 写法）。"""
    counter[key] = counter.get(key, 0) + 1


def _event_bytes(ev: Any) -> int:
    """事件序列化后的 UTF-8 字节数；无法序列化时返回 -1（不因测量失败误杀）。

    用 ``to_dict()`` 的紧凑 JSON 作为唯一口径，与落盘/跨设备传输的形状一致，
    避免「本地看着小、发出去变大」的两套标准。
    """
    try:
        if hasattr(ev, "to_dict"):
            data = ev.to_dict()
        else:
            data = {
                "kind": getattr(ev, "kind", ""),
                "payload": getattr(ev, "payload", {}),
            }
        blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        return len(blob.encode("utf-8"))
    except Exception:  # noqa: BLE001 - 测量失败不阻断发布
        return -1


class _Subscription:
    """一条订阅：独立队列 + 独立消费协程 + 独立计数 + 丢弃归因账本。

    ``channel``：``"events"`` 主事件流 / ``"drops"`` 丢弃诊断通道；两条通道
    互不投递，避免诊断事件挤占业务事件（理由见模块 docstring）。
    ``sessions``：``None`` 表示不限会话，否则是允许的 session_id 集合。
    """

    __slots__ = (
        "token",
        "kind",
        "channel",
        "sessions",
        "handler",
        "queue",
        "task",
        "is_async",
        "dropped",
        "dropped_by_kind",
        "last_drop",
        "handled",
        "errors",
        "busy",
    )

    def __init__(self, token: int, kind: str, handler: Handler,
                 is_async: bool, maxsize: int, policy: str,
                 *, channel: str = "events",
                 sessions: Optional[frozenset] = None) -> None:
        self.token = token
        self.kind = kind
        self.channel = channel
        self.sessions = sessions
        self.handler = handler
        self.is_async = is_async
        self.queue = _SubQueue(maxsize, policy)
        self.task: Optional[asyncio.Task] = None
        self.dropped = 0
        self.dropped_by_kind: Dict[str, int] = {}
        self.last_drop: Optional[Dict[str, Any]] = None
        self.handled = 0
        self.errors = 0
        self.busy = False


class EventBus:
    """异步发布/订阅总线。

    参数
    ----
    max_inbound : 入口队列上限。发布方只 `put_nowait`，满了按策略丢弃，
        绝不阻塞调用方。
    max_queue : 单个订阅者队列上限。慢消费者只会丢自己的事件。
    policy : 见 `BACKPRESSURE_POLICIES`。
    history_size : 历史环形缓冲条数，供 `subscribe(..., replay=N)` 回放；0 关闭。
    max_event_bytes : 单条事件序列化后（``to_dict()`` 的紧凑 JSON，UTF-8）的
        字节上限；``0`` 表示不限。超限事件在入口队列**之前**丢弃，计入
        ``oversized_dropped``，避免单条巨型 payload 打穿内存上限。
    log_hook : 可选日志钩子 ``fn(message: str)``，用于错误/丢弃诊断；
        钩子自身异常会被忽略（日志不能反向打断总线）。
    drop_hook : 可选丢弃上报钩子 ``fn(token_or_None, event, dropped_total)``。
        token 为 None 表示入口队列溢出或超大事件（没有具体订阅者）。
    """

    def __init__(
        self,
        *,
        max_inbound: int = 2048,
        max_queue: int = 256,
        policy: str = "drop_oldest",
        history_size: int = 256,
        max_event_bytes: int = 0,
        log_hook: Optional[Callable[[str], Any]] = None,
        drop_hook: Optional[Callable[[Optional[int], Any, int], Any]] = None,
        name: str = "xlly-event-bus",
    ) -> None:
        if policy not in BACKPRESSURE_POLICIES:
            raise ValueError(
                "未知背压策略 %r，可选 %s" % (policy, BACKPRESSURE_POLICIES)
            )
        if max_inbound < 1:
            raise ValueError("max_inbound 必须 >= 1")
        if max_queue < 1:
            raise ValueError("max_queue 必须 >= 1")
        if history_size < 0:
            raise ValueError("history_size 必须 >= 0")
        if max_event_bytes < 0:
            raise ValueError("max_event_bytes 必须 >= 0")

        self._name = name
        self._policy = policy
        self._max_inbound = max_inbound
        self._max_queue = max_queue
        self._history_size = history_size
        self._max_event_bytes = max_event_bytes
        self._log_hook = log_hook
        self._drop_hook = drop_hook

        # 入口复用 `_SubQueue`：丢弃策略只有一份实现（含 drop_oldest 挤旧记账）。
        self._inbound: "_SubQueue" = _SubQueue(max_inbound, self._ingress_policy())
        self._subs: Dict[int, _Subscription] = {}
        self._history: Deque[Any] = deque(maxlen=history_size or 1)
        self._next_token = 1
        self._dispatch_task: Optional[asyncio.Task] = None
        self._closed = False

        #: 总线绑定的事件循环（首次 start/publish 时捕获），跨线程发布靠它转投。
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        #: 循环尚未启动时的待投递缓冲；仅由 publish_sync 写入（加锁）。
        self._pending: Deque[Any] = deque()
        self._pending_lock = threading.Lock()
        #: 累计值：``publish_sync`` 在「循环未启动/已停止」丢弃的事件数，永不清零。
        self._deferred_dropped = 0
        #: 本轮值：每次 ``start()`` 归零，便于判断「本次运行是否健康」。
        self._deferred_since_start = 0

        self._published = 0
        self._delivered = 0
        self._dropped = 0
        self._inbound_dropped = 0
        self._oversized_dropped = 0
        self._handler_errors = 0
        self._dropped_by_token: Dict[int, int] = {}
        self._dropped_by_kind: Dict[str, int] = {}
        self._inbound_dropped_by_kind: Dict[str, int] = {}
        self._oversized_by_kind: Dict[str, int] = {}
        #: 丢弃诊断通道：独立序号空间 + 同步直投 + 异常隔离（见 event_bus_drop）。
        self._drops = DropChannel()
        #: 未知 kind 的累计次数（拼写错误等）；键是原样 kind 字符串。
        self._unknown_kinds: Dict[str, int] = {}
        #: 已告警过的未知 kind：每个 kind 只打首次一条，避免并发会话刷屏。
        self._warned_kinds: set = set()
        #: 关闭时未处理事件的明确去处（不是静默丢弃）。
        self._leftovers: List[Any] = []
        self._leftover_reasons: List[str] = []
        self._shutdown_by_kind: Dict[str, int] = {}
        self._shutdown_counts: Dict[str, int] = {
            "inbound": 0, "queued": 0, "inflight": 0,
            "drop_notice": 0, "pending": 0,
        }
        self._last_close_report: Dict[str, int] = {
            "inbound": 0, "queued": 0, "inflight": 0,
            "drop_notice": 0, "pending": 0, "total": 0,
        }
        #: 契约规定 seq 由发布方单调分配；seq==0 的事件在这里编号。
        self._next_seq = 1

    def _ingress_policy(self) -> str:
        """入口层策略：共享入口没有「同键积压」，``coalesce_same_kind`` 显式
        退化为 ``drop_newest``，其余透传（详见 ``_SubQueue``）。"""
        return "drop_oldest" if self._policy == "drop_oldest" else "drop_newest"

    # ── 生命周期 ────────────────────────────────────────────────
    @property
    def policy(self) -> str:
        return self._policy

    @property
    def closed(self) -> bool:
        return self._closed

    def start(self) -> "EventBus":
        """显式启动分发协程（publish 也会按需自动启动）。

        ``aclose()`` 之后可在**同一个事件循环**内重新调用。这是**运维重置 +
        测试**语义，不是恢复：``_subs`` / ``_pending`` 都为空（aclose 已清空），
        旧 token 不复活，调用方必须重新 ``subscribe``；``_loop`` 保留（跨循环
        重启报错），``deferred_dropped_since_start`` 归零、``_total`` 保留。
        细则见模块 docstring「重启约束」。
        """
        if self._closed:
            if self._dispatch_task is not None and not self._dispatch_task.done():
                raise RuntimeError("上一次关闭尚未完成，不能重新启动")
            self._closed = False
            # 旧入口队列里的残余已在 aclose() 记入 leftovers，这里换新队列，
            # 避免复活后的队列继续携带上一轮的积压与唤醒状态。
            self._inbound = _SubQueue(self._max_inbound, self._ingress_policy())
        self._deferred_since_start = 0
        self._ensure_tasks()
        return self

    async def __aenter__(self) -> "EventBus":
        return self.start()

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.aclose()

    async def aclose(self, timeout: float = 5.0) -> Dict[str, int]:
        """停止分发与所有消费协程；重复调用安全。

        返回分类计数（``inbound`` / ``queued`` / ``inflight`` / ``drop_notice``
        / ``pending`` / ``total``）；对应原始事件由 ``leftovers()`` 取回。
        关闭不是「静默清队」：每条没来得及处理的事件都有明确去处。
        """
        if not self._closed:
            self._closed = True
            loop = _running_loop()
            if loop is not None:
                # 先给分发协程一个短预算，把入口积压扇出到各订阅队列；
                # 不等待慢 handler，否则关闭会被一个坏消费者拖死。
                budget = max(0.0, min(float(timeout), 1.0))
                deadline = loop.time() + budget
                while not self._inbound.empty() and loop.time() < deadline:
                    await asyncio.sleep(0)

        tasks: List[asyncio.Task] = []
        if self._dispatch_task is not None:
            tasks.append(self._dispatch_task)
        for sub in list(self._subs.values()):
            if sub.task is not None:
                tasks.append(sub.task)
        self._dispatch_task = None
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        # 入口残余
        while True:
            try:
                ev = self._inbound.get_nowait()
            except asyncio.QueueEmpty:
                break
            self._inbound.task_done()
            self._append_leftover(ev, "inbound")
        # 订阅队列残余（诊断通道单独记，不冒充业务事件）
        for sub in list(self._subs.values()):
            where = "drop_notice" if sub.channel == "drops" else "queued"
            for ev in sub.queue.drain_all():
                self._append_leftover(ev, where)
        self._subs.clear()
        # 循环从未启动时 publish_sync 缓存的待投递事件
        with self._pending_lock:
            pending = list(self._pending)
            self._pending.clear()
        for ev in pending:
            self._append_leftover(ev, "pending")

        report = dict(self._shutdown_counts)
        report["total"] = sum(report.values())
        self._last_close_report = report
        return dict(report)

    def _append_leftover(self, ev: Any, where: str) -> None:
        """登记一条关闭遗留事件（``where`` 说明它卡在哪个阶段）。"""
        self._leftovers.append(ev)
        self._leftover_reasons.append(where)
        self._shutdown_counts[where] = self._shutdown_counts.get(where, 0) + 1
        _bump(self._shutdown_by_kind, getattr(ev, "kind", "") or "")

    def leftovers(self) -> Tuple[Any, ...]:
        """关闭后仍未被处理的事件（与 ``_leftover_reasons`` 一一对应）。"""
        return tuple(self._leftovers)

    def leftover_reasons(self) -> Tuple[str, ...]:
        """每条遗留事件卡住的阶段：inbound / queued / inflight / drop_notice / pending。"""
        return tuple(self._leftover_reasons)

    def _ensure_tasks(self) -> None:
        if self._closed:
            raise RuntimeError("EventBus 已关闭，不能继续发布或订阅")
        loop = _running_loop()
        if loop is None:
            raise RuntimeError(
                "EventBus 需要运行中的 asyncio 事件循环；"
                "请在 async 上下文内调用，或先 await start()"
            )
        if self._loop is None:
            self._loop = loop
        elif self._loop is not loop:
            raise RuntimeError(
                "EventBus 已绑定到另一个事件循环，不能跨循环复用；"
                "请在原循环内使用，或新建总线实例"
            )
        if self._pending:
            self._flush_pending()
        if self._dispatch_task is None or self._dispatch_task.done():
            self._dispatch_task = loop.create_task(
                self._dispatch(), name="%s-dispatch" % self._name
            )
        for sub in self._subs.values():
            if sub.channel != "events":
                continue                      # 诊断通道为同步直投，不建消费协程
            if sub.task is None or sub.task.done():
                sub.task = loop.create_task(
                    self._consume(sub), name="%s-sub-%d" % (self._name, sub.token)
                )

    def _flush_pending(self) -> None:
        """把 ``publish_sync`` 在循环启动前的缓冲灌入入口队列（仅在循环线程调用）。"""
        with self._pending_lock:
            items = list(self._pending)
            self._pending.clear()
        for ev in items:
            try:
                self.publish_nowait(ev)
            except RuntimeError:                  # 关闭竞态：转入遗留账本
                with self._pending_lock:
                    self._note_deferred_drop()
                self._append_leftover(ev, "pending")

    def _note_deferred_drop(self) -> None:
        """记录一次「循环未启动/已停止」的丢弃；调用方必须持有 ``_pending_lock``。

        同时累加两个口径：``_deferred_dropped``（total，永不清零）与
        ``_deferred_since_start``（每次 ``start()`` 归零）。
        """
        self._deferred_dropped += 1
        self._deferred_since_start += 1

    # ── 订阅 ────────────────────────────────────────────────────
    def subscribe(self, kind_or_star: str, handler: Handler,
                  *, replay: int = 0, session_id: Any = None,
                  max_queue: Optional[int] = None) -> int:
        """订阅事件，返回注销 token。

        kind_or_star：精确 kind、``"*"``，或 ``"tool.*"`` 这类前缀模式。
        replay：先补投最近 N 条**匹配**的历史事件（TUI 后接入补画面）。
        session_id：``None`` 不限会话；字符串或字符串集合表示只收这些会话
            的事件（与 kind 条件同时生效）。空集合表示不匹配任何事件。
        max_queue：该订阅的队列容量；``None`` 继承总线默认值（默认 256）。
            按订阅放大用于「短时爆发但必须收全」的审计型观察者。
        """
        return self._register(kind_or_star, handler, replay=replay,
                              session_id=session_id, channel="events",
                              max_queue=max_queue)

    def subscribe_drops(self, handler: Handler, *, session_id: Any = None) -> int:
        """订阅**丢弃诊断**事件（kind=``bus_drop``），返回注销 token。

        每发生一次丢弃（订阅队列满 / 入口溢出 / 事件体超限）就产出一条
        ``BusDropEvent``；该通道独立于主事件流，不影响主流程计数，也不会被
        ``"*"`` 订阅者收到（理由见模块 docstring）。

        诊断回调必须是**同步**可调用：它在分发线程内立即执行，保证「每丢一条
        就有通知」，不会因为诊断观察者自己慢而二次丢通知；因此回调必须快速
        返回。回调抛异常会被隔离，并计入 ``drop_notice_errors``。
        """
        if _is_async_callable(handler):
            raise TypeError(
                "subscribe_drops 只接受同步回调；"
                "异步观察者请用队列自行缓冲，避免拖慢分发线程"
            )
        return self._register("bus_drop", handler, replay=0,
                              session_id=session_id, channel="drops")

    def _register(self, kind_or_star: str, handler: Handler, *,
                  replay: int, session_id: Any, channel: str,
                  max_queue: Optional[int] = None) -> int:
        if not isinstance(kind_or_star, str) or not kind_or_star:
            raise ValueError("订阅模式必须是非空字符串")
        if not callable(handler):
            raise TypeError("handler 必须可调用")
        if replay < 0:
            raise ValueError("replay 必须 >= 0")
        if max_queue is not None and max_queue < 1:
            raise ValueError("max_queue 必须 >= 1")
        if self._closed:
            raise RuntimeError("EventBus 已关闭，不能继续订阅")

        self._warn_kind_pattern(kind_or_star, channel)
        sessions = _normalize_sessions(session_id)
        token = self._next_token
        self._next_token += 1
        is_async = _is_async_callable(handler)
        capacity = self._max_queue if max_queue is None else max_queue
        sub = _Subscription(token, kind_or_star, handler, is_async,
                            capacity, self._policy,
                            channel=channel, sessions=sessions)
        self._subs[token] = sub

        # 没有运行中的循环时延后到首次 publish/start，避免在同步上下文报错
        if _running_loop() is not None:
            self._ensure_tasks()

        if replay > 0 and self._history_size > 0:
            pending = [
                ev for ev in self._history
                if self._matches(sub, ev)
            ][-replay:]
            for ev in pending:
                self._enqueue(sub, ev)
        return token

    def unsubscribe(self, token: int) -> bool:
        """注销订阅；不存在返回 False。"""
        sub = self._subs.pop(token, None)
        if sub is None:
            return False
        if sub.task is not None and not sub.task.done():
            sub.task.cancel()
        # 队列里尚未投递的事件直接放弃（注销即放弃积压）。
        # 这些事件不是「背压丢弃」，不计入丢弃账本，避免把主动退订也算成异常。
        sub.queue.drain_all()
        return True

    # ── 发布 ────────────────────────────────────────────────────
    async def publish(self, ev: Any) -> bool:
        """非阻塞入队；返回是否被入口队列接收（False 表示已按策略丢弃）。

        注意：不等待任何订阅者，也不 await 任何东西。
        """
        return self.publish_nowait(ev)

    def publish_nowait(self, ev: Any) -> bool:
        """同步版发布入口，供 `StdoutEventSink` 这类同步适配器使用。

        入队前先过 ``max_event_bytes`` 闸门：超限事件不进任何队列，直接
        计入 ``oversized_dropped`` 并返回 False（比分完再丢省内存）。入口满时
        交给 ``_SubQueue`` 决策，被挤掉/被拒收的那条都记账（见模块头）。
        """
        if self._closed:
            raise RuntimeError("EventBus 已关闭，不能继续发布")
        self._ensure_tasks()
        self._note_kind(ev)
        self._assign_seq(ev)
        if self._max_event_bytes > 0:
            size = _event_bytes(ev)
            if size > self._max_event_bytes:
                self._oversized_dropped += 1
                _bump(self._oversized_by_kind, getattr(ev, "kind", "") or "")
                self._report_drop(
                    None, ev, self._oversized_dropped,
                    "oversized:%d>%d" % (size, self._max_event_bytes),
                )
                return False
        accepted, dropped, reason = self._inbound.put_nowait(ev)
        if dropped is not None:
            # drop_oldest 挤掉旧事件 / drop_newest 拒收新事件，都是「在入口
            # 丢失」；不记账就会让 published 与「投递+丢弃」对不上（静默丢）。
            self._count_inbound_drop(dropped, reason)
        if not accepted:
            return False
        self._published += 1
        return True

    def publish_sync(self, ev: Any) -> bool:
        """**同步安全**的发布入口：任意线程、任意上下文都可调用。

        四种上下文分派（当前循环内 / 跨线程转投 / 循环未启动缓冲 /
        循环已停止拒绝）与 ``deferred_dropped`` 口径见
        ``event_bus_sync.publish_sync``；本方法只做委托。
        """
        return _publish_sync(self, ev)

    def _count_inbound_drop(self, ev: Any, reason: str = "inbound_full") -> None:
        """入口溢出记账：事件尚未扇出即丢失；``reason`` 区分挤旧 / 拒新。"""
        self._inbound_dropped += 1
        _bump(self._inbound_dropped_by_kind, getattr(ev, "kind", "") or "")
        self._report_drop(None, ev, self._inbound_dropped, reason)

    def _assign_seq(self, ev: Any) -> None:
        """按契约给未编号事件分配单调 seq；已编号事件保持原值。

        只碰 `seq`，`session_id / task_id / parent_id / ts / payload` 一概不动。
        兼容非契约对象（例如会话层的兜底事件类）：没有可写 seq 时静默跳过。
        """
        try:
            current = int(getattr(ev, "seq", 0) or 0)
        except (TypeError, ValueError):
            return
        if current > 0:
            # 调用方自己编号：把总线计数器抬高，保证后续编号仍单调
            if current >= self._next_seq:
                self._next_seq = current + 1
            return
        try:
            ev.seq = self._next_seq
        except (AttributeError, TypeError):  # 不可写对象不强行改写
            return
        self._next_seq += 1

    # ── 分发与消费 ──────────────────────────────────────────────
    async def _dispatch(self) -> None:
        while True:
            ev = await self._inbound.get()
            try:
                if self._history_size > 0:
                    self._history.append(ev)
                for sub in tuple(self._subs.values()):
                    # 分发过程中可能被 unsubscribe，订阅表是唯一事实
                    if self._subs.get(sub.token) is not sub:
                        continue
                    if self._matches(sub, ev):
                        self._enqueue(sub, ev)
            finally:
                self._inbound.task_done()

    @staticmethod
    def _matches(sub: _Subscription, ev: Any) -> bool:
        """kind 与 session 两个条件同时满足才投递。"""
        if sub.channel != "events":
            return False
        if not _kind_match(sub.kind, getattr(ev, "kind", None)):
            return False
        if sub.sessions is None:
            return True
        try:
            session = str(getattr(ev, "session_id", "") or "")
        except Exception:                          # pragma: no cover - 异常对象兜底
            session = ""
        return session in sub.sessions

    def _enqueue(self, sub: _Subscription, ev: Any) -> None:
        """把事件放进订阅者队列；满则按策略处理，绝不阻塞。

        ``_SubQueue.put_nowait`` 返回三元组，总线据此分别记「投递成功」与
        「丢弃归因」：被挤掉的旧事件与拒收的新事件都必须进账本，不悄悄丢。
        """
        accepted, dropped, reason = sub.queue.put_nowait(ev)
        if accepted:
            self._delivered += 1
        if dropped is not None:
            self._count_drop(sub, dropped, reason)

    def _count_drop(self, sub: _Subscription, ev: Any,
                    reason: str = "queue_full") -> None:
        """把一次丢弃完整记账：订阅维度 + 总线维度 + 归因 + 实时上报。"""
        kind = getattr(ev, "kind", "") or ""
        sub.dropped += 1
        _bump(sub.dropped_by_kind, kind)
        sub.last_drop = {
            "seq": int(getattr(ev, "seq", 0) or 0),
            "kind": kind,
            "reason": reason,
        }
        self._dropped += 1
        _bump(self._dropped_by_token, sub.token)
        _bump(self._dropped_by_kind, kind)
        self._report_drop(sub.token, ev, sub.dropped, reason)

    def _report_drop(self, token: Optional[int], ev: Any, total: int,
                     reason: str = "queue_full") -> None:
        self._log(
            "丢弃事件 token=%s kind=%s policy=%s reason=%s 该订阅累计=%d"
            % (token, getattr(ev, "kind", "?"), self._policy, reason, total)
        )
        # 可观测性核心：每丢一条事件，就发一条 BusDropEvent（独立通道）。
        self._emit_drop_event(token, ev, total, reason)
        if self._drop_hook is None:
            return
        try:
            self._drop_hook(token, ev, total)
        except Exception:  # 上报钩子自身失败不能反向打断总线
            pass

    def _emit_drop_event(self, token: Optional[int], ev: Any, total: int,
                         reason: str) -> None:
        """向 ``subscribe_drops`` 订阅者**同步**投递一条丢弃诊断事件。

        实现见 ``event_bus_drop.DropChannel``：不经过入口队列、不建消费协程，
        因此不会递归触发新的丢弃、不影响主事件流计数；诊断回调异常被隔离并
        计入 ``drop_notice_errors``。
        """
        self._drops.emit(
            ev, token=token, total=total, reason=reason,
            observers=tuple(self._subs.values()),
            alive=lambda sub: self._subs.get(sub.token) is sub,
            log=self._log,
        )

    def _note_kind(self, ev: Any) -> None:
        """未知 kind 不拒绝发布，但计数并**按 kind 去重**告警。

        计数每次累加（``unknown_kinds`` 是真实频次）；warning 每个 kind 只打
        首次一条——20 个会话并发时同一条拼写错误会跟着 token 刷满日志，最后
        人只能把日志关掉，等于又回到静默。首条里显式说明「后续只计数」。
        """
        kind = getattr(ev, "kind", None)
        if validate_kind(kind):
            return
        key = str(kind)
        _bump(self._unknown_kinds, key)
        if key in self._warned_kinds:
            return
        self._warned_kinds.add(key)
        self._log(
            "warning: 未知事件 kind=%r，不在 REQUIRED_EVENTS 契约内；"
            "已按未知 kind 计入，后续同类只计数不再告警" % (kind,)
        )

    def _warn_kind_pattern(self, pattern: str, channel: str) -> None:
        """订阅了不存在的 kind 时给一条 warning（否则永远收不到事件）。

        前缀模式（``"tool.*"``）刻意放开，可能与未来 kind 匹配，不告警；
        精确 kind 拼错才是真正收不到事件的情形。
        """
        if channel != "events" or pattern == "*" or pattern.endswith(".*"):
            return
        if validate_kind(pattern):
            return
        _bump(self._unknown_kinds, pattern)
        self._log(
            "warning: 订阅了未知 kind 模式 %r，可能永远收不到事件"
            % (pattern,)
        )

    async def _consume(self, sub: _Subscription) -> None:
        while True:
            ev = await sub.queue.get()
            sub.busy = True
            try:
                if sub.is_async:
                    await sub.handler(ev)
                else:
                    sub.handler(ev)
                sub.handled += 1
            except asyncio.CancelledError:
                # 关闭导致的中断：登记为遗留，不静默吞掉；
                # 主动 unsubscribe 导致的取消不算关闭遗留（用户已明确放弃）。
                if self._closed:
                    self._append_leftover(ev, "inflight")
                raise
            except Exception as exc:
                # handler 抛异常只记在它自己头上，总线继续跑
                sub.errors += 1
                self._handler_errors += 1
                self._log(
                    "handler 异常 token=%s handler=%r: %r"
                    % (sub.token, sub.handler, exc)
                )
            finally:
                sub.busy = False
                sub.queue.task_done()

    def _log(self, message: str) -> None:
        if self._log_hook is None:
            return
        try:
            self._log_hook(message)
        except Exception:  # 日志钩子不能反向打断总线
            pass

    # ── 观测 ────────────────────────────────────────────────────
    def _idle(self) -> bool:
        if not self._inbound.empty():
            return False
        for sub in self._subs.values():
            if sub.busy or not sub.queue.empty():
                return False
        return True

    async def drain(self, timeout: float = 5.0) -> bool:
        """等待入口队列与所有订阅队列排空（测试/关停用）；超时返回 False。"""
        loop = _running_loop()
        if loop is None:
            raise RuntimeError("drain 需要运行中的 asyncio 事件循环")
        deadline = loop.time() + timeout
        while True:
            if self._idle():
                # 再让出一轮，确认没有刚落地的回调仍在排队
                await asyncio.sleep(0)
                if self._idle():
                    return True
            if loop.time() > deadline:
                return False
            await asyncio.sleep(0.001)

    def limits(self) -> Dict[str, Any]:
        """当前生效的硬上限（内存边界的唯一权威读数）。

        ``max_event_bytes == 0`` 表示「不限」，此时单条事件体是唯一可能
        突破内存上限的入口；生产接入应显式设置它。
        """
        return {
            "max_inbound": self._max_inbound,
            "max_queue": self._max_queue,
            "history_size": self._history_size,
            "max_event_bytes": self._max_event_bytes,
            "policy": self._policy,
        }

    def stats(self) -> Dict[str, Any]:
        """统计快照：发布/投递/丢弃/异常/订阅数/历史条数 + 每条订阅明细。

        ``published`` 是入口接收入队数（含后来被挤掉的）；``delivered`` 只表示
        进了订阅者队列，handler 是否跑完看 ``subscriptions[*].handled``。
        ``subscriptions`` 中每条都带 ``channel`` / ``session_filter`` /
        ``queued``（队列水位）——满足「每个订阅者的投递数/丢弃数/水位」可读。
        """
        event_subs = [s for s in self._subs.values() if s.channel == "events"]
        drop_subs = [s for s in self._subs.values() if s.channel == "drops"]
        return {
            "published": self._published,
            "delivered": self._delivered,
            "dropped": self._dropped,
            "inbound_dropped": self._inbound_dropped,
            "oversized_dropped": self._oversized_dropped,
            "handler_errors": self._handler_errors,
            "dropped_by_token": dict(self._dropped_by_token),
            "dropped_by_kind": dict(self._dropped_by_kind),
            "inbound_dropped_by_kind": dict(self._inbound_dropped_by_kind),
            "oversized_by_kind": dict(self._oversized_by_kind),
            "drop_events_emitted": self._drops.emitted,
            "drop_notice_errors": self._drops.errors,
            "unknown_kinds": dict(self._unknown_kinds),
            "subscribers": len(event_subs),
            "drop_subscribers": len(drop_subs),
            "deferred": len(self._pending),
            #: ``deferred_dropped`` 保留为 total 的别名（既有调用方零改动）。
            "deferred_dropped": self._deferred_dropped,
            "deferred_dropped_total": self._deferred_dropped,
            "deferred_dropped_since_start": self._deferred_since_start,
            "shutdown_discarded": sum(self._shutdown_counts.values()),
            "leftovers": len(self._leftovers),
            "closed": self._closed,
            "inbound_qsize": self._inbound.qsize(),
            "history": len(self._history) if self._history_size else 0,
            "policy": self._policy,
            "next_seq": self._next_seq,
            "limits": self.limits(),
            "subscriptions": [
                {
                    "token": sub.token,
                    "kind": sub.kind,
                    "channel": sub.channel,
                    "session_filter": (
                        None if sub.sessions is None else sorted(sub.sessions)
                    ),
                    "handler": repr(sub.handler),
                    "is_async": sub.is_async,
                    "handled": sub.handled,
                    "dropped": sub.dropped,
                    "dropped_by_kind": dict(sub.dropped_by_kind),
                    "last_drop": dict(sub.last_drop) if sub.last_drop else None,
                    "errors": sub.errors,
                    "queued": sub.queue.qsize(),
                    "capacity": sub.queue.capacity,
                    "busy": sub.busy,
                }
                for sub in self._subs.values()
            ],
        }

    def drop_stats(self, token: Optional[int] = None) -> Dict[str, Any]:
        """丢弃账本查询：「丢了多少、丢了什么、最近一次为什么丢」。

        不传 ``token`` 返回总线级汇总（含三种丢弃来源：订阅队列满、入口溢出、
        事件体超限）；传 ``token`` 返回该订阅的归因明细。返回的是快照副本，
        调用方修改不会影响总线。
        """
        if token is not None:
            sub = self._subs.get(token)
            if sub is None:
                return {
                    "token": token,
                    "exists": False,
                    "dropped": self._dropped_by_token.get(token, 0),
                }
            return {
                "token": token,
                "exists": True,
                "dropped": sub.dropped,
                "by_kind": dict(sub.dropped_by_kind),
                "last": dict(sub.last_drop) if sub.last_drop else None,
            }
        return {
            "dropped": self._dropped,
            "by_kind": dict(self._dropped_by_kind),
            "inbound_dropped": self._inbound_dropped,
            "inbound_by_kind": dict(self._inbound_dropped_by_kind),
            "oversized_dropped": self._oversized_dropped,
            "oversized_by_kind": dict(self._oversized_by_kind),
            "drop_events_emitted": self._drops.emitted,
            "drop_notice_errors": self._drops.errors,
            "deferred_dropped": self._deferred_dropped,
            "deferred_dropped_total": self._deferred_dropped,
            "deferred_dropped_since_start": self._deferred_since_start,
            "shutdown_discarded": sum(self._shutdown_counts.values()),
            "shutdown_by_kind": dict(self._shutdown_by_kind),
            "shutdown_detail": dict(self._shutdown_counts),
            "leftovers": len(self._leftovers),
            "per_token": {
                tok: {
                    "dropped": self._dropped_by_token.get(tok, 0),
                    "by_kind": dict(self._subs[tok].dropped_by_kind)
                    if tok in self._subs else {},
                }
                for tok in self._dropped_by_token
            },
            "policy": self._policy,
        }

    def dropped_for(self, token: int) -> int:
        """某个订阅者累计被丢弃的事件条数。"""
        return self._dropped_by_token.get(token, 0)

    def history(self, *, kind: Optional[str] = None,
                limit: Optional[int] = None) -> List[Any]:
        """历史事件副本（受 history_size 环形缓冲限制）。"""
        items = list(self._history)
        if kind is not None:
            items = [
                ev for ev in items
                if _kind_match(kind, getattr(ev, "kind", None))
            ]
        if limit is not None:
            items = items[-limit:] if limit > 0 else []
        return items


class StdoutEventSink:
    """把 print 级输出转成 `TokenEvent` 投递到总线（适配器，不改任何 print）。

    用法::

        sink = StdoutEventSink(bus, session_id=sid, task_id=tid)
        sink.write("正在读取文件……")   # 等价于一次 print

    接入点 TODO（本轮**不修改**这些位置，留给后续界面改造）
    ------------------------------------------------------
    1. ``xlly_harness/cli/`` 下用户可见的 `print(...)`：替换为
       `sink = StdoutEventSink(bus, session_id=..., task_id=...)` 后
       `sink.write(...)`；
    2. ``xlly_harness/agent/loop.py`` 的流式文本片段：每个片段一次 `write`，
       由 TUI 订阅 ``"token"`` 增量渲染；
    3. 服务端 stdout 转发到 SSE 的桥：在桥内写一次，事件即进入统一总线。

    约束：`write` 必须在运行中的事件循环内调用（同步上下文无循环时会抛
    `RuntimeError`，**不静默丢输出**）。
    """

    def __init__(self, bus: EventBus, *, session_id: Optional[str] = None,
                 task_id: Optional[str] = None,
                 parent_id: Optional[str] = None) -> None:
        if not isinstance(bus, EventBus):
            raise TypeError("bus 必须是 EventBus 实例")
        self._bus = bus
        self._session_id = session_id
        self._task_id = task_id
        self._parent_id = parent_id
        self.written = 0
        self.accepted = 0

    def write(self, text: Any) -> bool:
        """投递一段输出；返回总线是否接收（False 表示按背压策略丢弃）。"""
        payload = {"text": str(text)}
        ev = TokenEvent(
            session_id=self._session_id,
            task_id=self._task_id,
            parent_id=self._parent_id,
            payload=payload,
        )
        self.written += 1
        ok = self._bus.publish_nowait(ev)
        if ok:
            self.accepted += 1
        return ok

    def writelines(self, lines) -> None:
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        """对齐 file-like 接口；总线自己负责异步投递，这里无事可做。"""
        return None
