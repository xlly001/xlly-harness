# -*- coding: utf-8 -*-
"""Superagent 运行时（集成层）：把契约 / 总线 / DAG / 会话调度装成一个可用内核。

本模块只做「装配与桥接」，不复制任何既有实现：

  · 事件形状        -> ``core.events``（契约层）
  · 事件分发        -> ``core.event_bus.EventBus``
  · DAG 调度        -> ``core.task_graph.TaskGraph``
  · 会话生命周期    -> ``core.session_manager.SessionManager``
  · 工具解析/执行   -> ``tools.registry``（装饰器懒加载，约 600 个工具）
  · 高危裁决        -> ``safety.permission.decide``（复用既有审批链路）
  · 落盘            -> ``SessionManager.save``（``utils.io`` 原子写）
  · 模型入口        -> ``agent.loop.run_agent``（唯一入口，本模块不实现循环）
  · 展示            -> 调用方注入的 CLI writer / ``cli.tui_monitor.Monitor``

为什么要有这一层（对应几个老痛点）：
  1. 输出刷屏：所有事实都以事件形式进总线，运行时不 ``print``；展示侧自行节流。
  2. 几十会话串扰：每个 Session 独立上下文 + 独立审批 Event，互不共享可变状态。
  3. HITL 死锁：审批只挂起触发它的那个 Session 协程（复用
     ``Session.request_approval`` 的单会话 Event），不持全局锁。
  4. 断点不透明：节点边界、审批、暂停都落快照，``snapshot()/restore()`` 可追。

唯一入口约束：需要模型思考的节点一律走 ``run_agent``。本模块不提供第二条
agent 入口，也不在 ``core`` 顶层 import ``agent.loop``（函数内延迟解析），
避免 core 反向常驻依赖 agent。

挂载方式（可选模式/参数）：构造时传 ``mode=`` 或环境变量
``XLLY_SUPERAGENT_MODE``（off/dag/sessions/full，默认 full），并通过
``agent_entry=`` 注入唯一入口；不传时延迟解析为
``xlly_harness.agent.loop.run_agent``。

文件拆分（2026-11-07，公共 API 与实现逐字不变，旧 import 路径照旧）：
  · 错误族          -> ``core.superagent_errors``
  · 工具目录        -> ``core.superagent_tool_catalog.ToolCatalog``
  · 审批策略        -> ``core.superagent_approval_policy.ApprovalPolicy``
本模块保留运行时本体，并把上述名字重导出。
"""
from __future__ import annotations

import asyncio
import functools
import inspect
import itertools
import json
import logging
import os
import socket
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from .. import config as _config
from . import checkpoint as _checkpoint
from . import checkpoint_bundle as _ckpt
from . import events as ev
from . import inflight_tool as _inflight
from .event_bus import EventBus
from .session_manager import (
    Session,
    SessionCancelledError,
    SessionManager,
    SessionState,
    SnapshotError,
    _resume_from as _session_results,
)
# 拆分模块的重导出：保证 `from xlly_harness.core.superagent_runtime import ...`
# 与 `SR.ToolCatalog` / `SR.ApprovalPolicy` 等既有写法逐字可用。
from .superagent_approval_policy import ApprovalPolicy
from .superagent_errors import (
    AgentEntryError,
    ApprovalDenied,
    RuntimeDisabledError,
    SuperagentError,
    ToolCatalogError,
)
from .superagent_tool_catalog import ToolCatalog
from .task_graph import GraphRunResult, NodeSpec, TaskGraph

#: 续跑遇到无法判定完成状态的副作用工具时抛出（公开重导出）。
InflightToolBlocked = _inflight.InflightToolBlocked

_LOG = logging.getLogger(__name__)

__all__ = [
    "MODE_ENV",
    "DEFAULT_MAX_HISTORY_MESSAGES",
    "RuntimeMode",
    "SuperagentError",
    "RuntimeDisabledError",
    "ToolCatalogError",
    "ApprovalDenied",
    "AgentEntryError",
    "SessionPlan",
    "ToolCatalog",
    "ApprovalPolicy",
    "SuperagentRuntime",
    "InflightToolBlocked",
    "format_event_line",
    "resolve_mode",
]

#: 唯一的模式开关；不设置时按 full 运行（保持既有行为不变）。
MODE_ENV = "XLLY_SUPERAGENT_MODE"

#: 单会话喂给 ``run_agent`` 的历史消息默认上限。
#:
#: 为什么必须有上界：``_history[sid]`` 是跨节点复用的同一个 list，``run_agent``
#: 还会往里追加消息；不设上限时同会话多节点会让上下文单调膨胀，最终撞模型
#: 窗口并烧掉大量 token。默认 200 条按「最近优先」保留，system 消息优先保底。
DEFAULT_MAX_HISTORY_MESSAGES = 200


# ══════════════════════════════════════════════════════════════════
# 一、模式（错误族已拆到 ``core.superagent_errors``，此处仅重导出）
# ══════════════════════════════════════════════════════════════════
class RuntimeMode(str, Enum):
    """编排模式：显式 opt-in，默认 full 以兼容既有调用方。"""

    OFF = "off"
    DAG = "dag"
    SESSIONS = "sessions"
    FULL = "full"

    @property
    def allows_dag(self) -> bool:
        return self in (RuntimeMode.DAG, RuntimeMode.FULL)

    @property
    def allows_sessions(self) -> bool:
        return self in (RuntimeMode.SESSIONS, RuntimeMode.FULL)


def resolve_mode(value: Any = None) -> RuntimeMode:
    """把「显式参数 / 环境变量 / 空」收敛成模式枚举；非法值显式报错。"""
    raw = value if value is not None else os.environ.get(MODE_ENV, "")
    text = str(raw or "").strip().lower()
    if not text:
        return RuntimeMode.FULL
    aliases = {"1": "full", "true": "full", "on": "full", "yes": "full",
               "0": "off", "false": "off", "no": "off", "": "full"}
    text = aliases.get(text, text)
    for member in RuntimeMode:
        if text == member.value:
            return member
    raise SuperagentError(
        "非法模式 %r：可选 %s" % (raw, "/".join(m.value for m in RuntimeMode)))


# ══════════════════════════════════════════════════════════════════
# 一·补充、历史裁剪与用量解析（纯函数，便于单测）
# ══════════════════════════════════════════════════════════════════
def _role_of(message: Any) -> str:
    """取消息角色；非 dict 的历史项一律视为无角色。"""
    if isinstance(message, dict):
        return str(message.get("role") or "").strip().lower()
    return ""


def _trim_history_inplace(history: List[Any], limit: int) -> int:
    """把历史原地裁到 ``limit`` 条以内，返回被裁掉的消息数。

    保留策略：
      · 开头的 system 消息优先保留（模型设定不能被截掉）；
      · 其余按「最近优先」保留，越新的消息越不容易丢；
      · 若裁剪后的首条是孤立的 ``tool`` 结果（它对应的 assistant 调用已被
        裁掉），继续向后跳过，避免把不配对的工具消息喂给模型。
    """
    try:
        limit = max(2, int(limit))
    except (TypeError, ValueError):
        limit = DEFAULT_MAX_HISTORY_MESSAGES
    before = len(history)
    if before <= limit:
        return 0
    head = 0
    while head < before and head < limit and _role_of(history[head]) == "system":
        head += 1
    tail_budget = max(0, limit - head)
    start = before - tail_budget
    if start < head:
        start = head
    while start < before and _role_of(history[start]) == "tool":
        start += 1
    kept = list(history[:head]) + list(history[start:])
    if len(kept) > limit:
        kept = kept[-limit:]
    history[:] = kept
    return before - len(kept)


def _usage_counts(usage: Any) -> dict:
    """把一份 usage 归一成 ``total/prompt/completion/cache_hit/cache_miss``。

    兼容短键（``prompt``/``completion``/``total``，``llm/client.py`` 的既有
    契约）与接口原名（``*_tokens``）。非 dict 返回空 dict = 无法判定。
    """
    if not isinstance(usage, dict):
        return {}

    def _i(*names: str) -> int:
        for name in names:
            try:
                value = int(usage.get(name) or 0)
            except (TypeError, ValueError):
                value = 0
            if value:
                return max(0, value)
        return 0

    prompt = _i("prompt_tokens", "prompt")
    completion = _i("completion_tokens", "completion")
    total = _i("total_tokens", "total") or (prompt + completion)
    return {
        "total": total,
        "prompt": prompt,
        "completion": completion,
        "cache_hit": _i("cache_hit", "prompt_cache_hit_tokens"),
        "cache_miss": _i("cache_miss", "prompt_cache_miss_tokens"),
    }


def _extract_usage(result: Any) -> Any:
    """从 ``run_agent`` 的返回值里取 usage；取不到返回 None。

    唯一入口的正式契约返回字符串，所以这里主要是给可注入入口留口子：
    ``{"usage": {...}}``、直接就是 usage 的 dict、或带 ``usage`` 属性的对象。
    """
    if isinstance(result, dict):
        usage = result.get("usage")
        if isinstance(usage, dict):
            return usage
        if any(k in result for k in ("total_tokens", "prompt_tokens",
                                     "completion_tokens", "total", "prompt")):
            return result
        return None
    usage = getattr(result, "usage", None)
    return usage if isinstance(usage, dict) else None


# ══════════════════════════════════════════════════════════════════
# 二、线程安全的事件发射器
# ══════════════════════════════════════════════════════════════════
class _Emitter:
    """统一把事件送进总线；``run_agent`` 的 hook 可能在 worker 线程里。

    asyncio.Queue 不是线程安全的，因此跨线程时只做
    ``loop.call_soon_threadsafe``，绝不直接 put。
    """

    def __init__(self, bus: EventBus):
        self.bus = bus
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self._seq = itertools.count(1)

    def bind(self) -> "_Emitter":
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            self.loop = None
        return self

    def _stamp(self, event: Any) -> Any:
        if int(getattr(event, "seq", 0) or 0) == 0:
            try:
                event.seq = next(self._seq)
            except Exception:                        # noqa: BLE001
                pass
        if not float(getattr(event, "ts", 0.0) or 0.0):
            try:
                event.ts = time.time()
            except Exception:                        # noqa: BLE001
                pass
        return event

    def publish(self, event: Any) -> bool:
        """当前在事件循环线程内调用。"""
        self._stamp(event)
        try:
            return bool(self.bus.publish_nowait(event))
        except Exception:                            # noqa: BLE001
            _LOG.debug("事件发布失败：%r", event, exc_info=True)
            return False

    def publish_threadsafe(self, event: Any) -> bool:
        """任意线程可调用；不会直接触碰 asyncio.Queue。"""
        self._stamp(event)
        loop = self.loop
        if loop is None:
            return False
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            return self.publish(event)
        try:
            loop.call_soon_threadsafe(self.bus.publish_nowait, event)
            return True
        except RuntimeError:
            return False


# ══════════════════════════════════════════════════════════════════
# 三、会话计划
# ══════════════════════════════════════════════════════════════════
@dataclass
class SessionPlan:
    """一个 Session 要跑的 DAG；``nodes`` 为空且给了 prompt 时退化为单节点。"""

    session_id: str
    nodes: List[Any] = field(default_factory=list)
    prompt: str = ""
    context: dict = field(default_factory=dict)
    labels: dict = field(default_factory=dict)
    max_concurrency: int = 4

    def __post_init__(self) -> None:
        self.session_id = str(self.session_id or "")
        if not self.session_id:
            raise SuperagentError("SessionPlan.session_id 不能为空")
        self.nodes = list(self.nodes or [])
        if not self.nodes and self.prompt:
            self.nodes = [NodeSpec(id="turn-1", prompt=str(self.prompt),
                                   meta={"kind": "agent"})]
        if not self.nodes:
            raise SuperagentError(
                "SessionPlan(%s) 既没有 nodes 也没有 prompt" % self.session_id)


def format_event_line(event: Any) -> str:
    """把一条事件压成单行文本，供 CLI 输出通道消费（不负责节流）。"""
    kind = str(getattr(event, "kind", "") or "event")
    sid = str(getattr(event, "session_id", "") or "-")
    tid = str(getattr(event, "task_id", "") or "")
    payload = getattr(event, "payload", {}) or {}
    text = ""
    if kind == "token":
        text = str(payload.get("text") or "")
    elif kind == "tool_call":
        tool = str(payload.get("tool") or payload.get("name") or "")
        phase = str(payload.get("phase") or "")
        if phase == "start":
            text = "tool start %s" % tool
        else:
            text = "tool %s ok=%s %sms %s" % (
                tool, payload.get("ok"), payload.get("elapsed_ms"),
                str(payload.get("result") or payload.get("error") or ""))
    elif kind == "approval_request":
        text = "approval %s (%s)" % (
            payload.get("tool") or payload.get("action") or "",
            payload.get("approval_id") or "")
    elif kind in ("session_state", "task_state"):
        text = "state=%s %s" % (payload.get("state") or "",
                                payload.get("reason") or "")
    else:
        text = str(payload.get("error") or payload.get("reason") or "")
    text = " ".join(text.split())
    if not text:
        return ""
    task = ("/" + tid) if tid else ""
    return "[%s] %s%s %s" % (kind, sid, task, text)


# ══════════════════════════════════════════════════════════════════
# 四、运行时
# ══════════════════════════════════════════════════════════════════
class SuperagentRuntime:
    """多会话 Superagent 内核的装配面。

    典型用法::

        async with SuperagentRuntime(agent_entry=run_agent) as rt:
            rt.attach_console(writer=my_cli_writer)
            rt.attach_tui()
            rt.submit(SessionPlan("s-1", nodes=[...]))
            await rt.manager.join("s-1")
            rt.approve("s-1", True)

    约束：同一 Session 不要并发调用 ``submit`` / ``run_dag``；
    ``pause`` 在节点边界生效（正在执行的工具不会被打断）。
    """

    def __init__(
        self,
        *,
        bus: Optional[EventBus] = None,
        snapshot_dir: str = "",
        catalog: Optional[ToolCatalog] = None,
        policy: Optional[ApprovalPolicy] = None,
        agent_entry: Optional[Callable] = None,
        mode: Any = None,
        approval_timeout: float = 300.0,
        progress_interval: float = 15.0,
        max_concurrency: int = 4,
        tool_timeout: float = 30.0,
        agent_timeout: float = 180.0,
        policy_timeout: float = 3.0,
        max_history_messages: int = DEFAULT_MAX_HISTORY_MESSAGES,
        readonly_tools: Optional[Any] = None,
        log: Optional[Callable[[str], None]] = None,
    ):
        self.mode = resolve_mode(mode)
        self._readonly_tools = _inflight.allowlist(readonly_tools)
        self._owns_bus = bus is None
        self.bus = bus if bus is not None else EventBus()
        self.catalog = catalog if catalog is not None else ToolCatalog()
        self.policy = policy if policy is not None else ApprovalPolicy()
        self._agent_entry = agent_entry
        self._tool_timeout = max(0.1, float(tool_timeout))
        self._agent_timeout = max(0.1, float(agent_timeout))
        self._policy_timeout = max(0.05, float(policy_timeout))
        self._approval_timeout = max(0.0, float(approval_timeout))
        try:
            self._max_history_messages = max(2, int(max_history_messages))
        except (TypeError, ValueError):
            self._max_history_messages = DEFAULT_MAX_HISTORY_MESSAGES

        self._snapshot_dir = (str(snapshot_dir or "").strip()
                              or os.path.join(_config.ROOT_DIR, "superagent"))
        self._manager = SessionManager(
            bus=self.bus,
            snapshot_dir=self._snapshot_dir,
            approval_timeout=self._approval_timeout,
            progress_interval=progress_interval,
            max_concurrency=max_concurrency,
            log=log,
        )
        self._emitter = _Emitter(self.bus)
        self._gates: Dict[str, asyncio.Event] = {}
        self._plans: Dict[str, SessionPlan] = {}
        self._history: Dict[str, list] = {}
        # 真实用量缺失的 agent 轮次数（用于把 token 标成「未知」而不是 0）。
        self._usage_unknown: Dict[str, int] = {}
        # 每会话被裁掉的历史消息数（截断留痕，summary 可查）。
        self._history_trims: Dict[str, int] = {}
        self._console_tokens: List[int] = []
        self._monitor = None
        self.tui_error = ""
        self._started = False
        self._closed = False

    # -- 生命周期 ---------------------------------------------------
    @property
    def manager(self) -> SessionManager:
        return self._manager

    @property
    def snapshot_dir(self) -> str:
        return self._snapshot_dir

    @property
    def _device_label(self) -> str:
        """导出检查点时的设备标识（只用于人读对账，不参与判断）。"""
        return os.environ.get("XLLY_DEVICE") or socket.gethostname() or "local"

    @property
    def _data_root_label(self) -> str:
        """本机数据根：优先 ``XLLY_DATA``，否则用配置根。"""
        return os.environ.get("XLLY_DATA") or _config.ROOT_DIR

    @property
    def started(self) -> bool:
        return self._started and not self._closed

    async def start(self) -> "SuperagentRuntime":
        if self._started and not self._closed:
            return self
        if self._closed:
            raise SuperagentError("运行时已关闭，不能重复启动")
        if self.mode is RuntimeMode.OFF:
            raise RuntimeDisabledError(
                "Superagent 运行时处于关闭模式（%s=off）" % MODE_ENV)
        await self._manager.__aenter__()
        self._emitter.bind()
        self._started = True
        # 工具注册表是真实接入的一部分：加载失败要在启动时暴露，而不是等节点跑挂。
        self.catalog.ensure_loaded()
        self._emitter.publish(ev.TokenEvent(
            session_id="runtime",
            task_id="boot",
            payload={"text": "superagent runtime 就绪：mode=%s tools=%d snapshot=%s"
                             % (self.mode.value, self.catalog.count(),
                                self._snapshot_dir)},
        ))
        return self

    async def aclose(self) -> dict:
        """优雅关停：取消任务 -> 落快照 -> 排空总线 -> 关闭自有总线。"""
        if self._closed:
            return {"sessions": 0, "saved": 0, "failed": 0, "closed": True}
        self._closed = True
        result: Dict[str, Any] = {}
        try:
            result = await self._manager.shutdown()
        except Exception as exc:                     # noqa: BLE001
            _LOG.warning("运行时关停时出错：%s: %s", type(exc).__name__, exc)
            result = {"error": "%s: %s" % (type(exc).__name__, exc)}
        try:
            await self.bus.drain(timeout=2.0)
        except Exception:                            # noqa: BLE001
            _LOG.debug("总线排空失败", exc_info=True)
        if self._owns_bus:
            try:
                await self.bus.aclose()
            except Exception:                        # noqa: BLE001
                _LOG.debug("总线关闭失败", exc_info=True)
        self._started = False
        return dict(result, closed=True)

    async def __aenter__(self) -> "SuperagentRuntime":
        return await self.start()

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        await self.aclose()
        return False

    # -- 会话 -------------------------------------------------------
    def _require_started(self) -> None:
        if not self.started:
            raise SuperagentError("运行时未启动：请先 await start() 或使用 async with")
        if self._manager.closing:
            raise SuperagentError("调度器正在关闭，拒绝新的编排请求")

    def ensure_session(self, session_id: str, *, context: Optional[dict] = None,
                       labels: Optional[dict] = None) -> Session:
        """幂等取得会话；不存在则创建（独立上下文 + 独立暂停门）。"""
        self._require_started()
        sid = str(session_id or "").strip()
        if not sid:
            raise SuperagentError("session_id 不能为空")
        session = self._manager.find(sid)
        if session is None:
            session = self._manager.create_session(
                sid, context=context or {}, labels=labels or {})
        self._gates.setdefault(sid, asyncio.Event()).set()
        self._history.setdefault(sid, [])
        return session

    def create_session(self, session_id: str, *, context: Optional[dict] = None,
                       labels: Optional[dict] = None) -> Session:
        if not self.mode.allows_sessions:
            raise RuntimeDisabledError(
                "模式 %s 不允许创建会话" % self.mode.value)
        if self._manager.find(str(session_id or "")) is not None:
            raise SuperagentError("会话已存在：%s" % session_id)
        return self.ensure_session(session_id, context=context, labels=labels)

    def submit(self, plan: SessionPlan) -> Session:
        """登记并启动一个 Session 的 DAG；立即返回，不等它跑完。"""
        self._require_started()
        if not self.mode.allows_dag:
            raise RuntimeDisabledError("模式 %s 不允许 DAG 执行" % self.mode.value)
        sid = plan.session_id
        # 第三条恢复入口：向已取消的会话重新提交计划，同样是「复活」，
        # 在注册计划 / 放行审批门之前就拒绝，避免留下半截副作用。
        existing = self._manager.find(sid)
        if existing is not None and existing.is_cancelled:
            raise SessionCancelledError(
                "会话已取消，拒绝提交：session=%s" % sid, session_id=sid)
        session = self.ensure_session(sid, context=plan.context,
                                      labels=plan.labels)
        gate = self._gates.setdefault(sid, asyncio.Event())
        gate.set()
        self._plans[sid] = plan
        self._manager.spawn(sid, runner=self._runner_for(plan))
        self._emitter.publish(ev.TokenEvent(
            session_id=sid, task_id="plan",
            payload={"text": "计划已登记：%d 个节点，并发上限 %d"
                             % (len(plan.nodes), plan.max_concurrency)},
        ))
        return session

    async def run_plans(self, plans: List[SessionPlan],
                        timeout: Optional[float] = None) -> dict:
        """批量提交并等待全部结束；返回 ``summary()``。"""
        ids = []
        for plan in plans:
            self.submit(plan)
            ids.append(plan.session_id)
        for sid in ids:
            await self._manager.join(sid, timeout=timeout)
        return self.summary()

    async def pause(self, session_id: str, reason: str = "pause") -> bool:
        """在节点边界暂停一个 Session；不影响其它 Session。

        顺序是**先迁移、后关门**：``DONE`` / ``FAILED`` 上调 ``pause`` 会抛
        ``IllegalTransitionError``。若先 ``gate.clear()``，异常路径会把暂停门
        留在关闭状态；之后会话被 ``resume`` / ``resume_restored`` 复活时，节点
        会挂在一个永远不会被 set 的 Event 上——表现是「卡住」而不是报错。
        """
        self._require_started()
        session = self._manager.get(session_id)
        await session.set_state(SessionState.PAUSED, reason=reason)
        gate = self._gates.setdefault(session_id, asyncio.Event())
        gate.clear()
        await self._save_snapshot_quiet(session_id)
        return True

    async def resume(self, session_id: str, reason: str = "resume") -> bool:
        """恢复一个被暂停的 Session；**已取消的会话拒绝恢复**。

        判据不是 ``state``（取消后机器态仍是 ``PAUSED``，只看它会把「已取消」
        复活），而是 ``session.is_cancelled``（``cursor["cancelled"] is True``）。
        拒绝时抛 ``SessionCancelledError``（``code="session_cancelled"``）：
        先判再放行审批门，不留下「门已开、状态没变」的半截副作用。
        """
        self._require_started()
        session = self._manager.get(session_id)
        if session.is_cancelled:
            raise SessionCancelledError(
                "会话已取消，拒绝 resume：session=%s" % session_id,
                session_id=session_id)
        gate = self._gates.setdefault(session_id, asyncio.Event())
        gate.set()
        if session.state is SessionState.PAUSED:
            await session.set_state(SessionState.RUNNING, reason=reason)
        return True

    def approve(self, session_id: str, approved: bool = True,
                approval_id: str = "") -> bool:
        """人工同意/拒绝：只唤醒对应 Session 自己的等待协程。"""
        ok = self._manager.resolve_approval(session_id, approved, approval_id)
        self._emitter.publish(ev.TokenEvent(
            session_id=session_id, task_id="approval",
            payload={"text": "人工审批%s%s" % (
                "同意" if approved else "拒绝",
                ("（%s）" % approval_id) if approval_id else "")},
        ))
        return ok

    def reject(self, session_id: str, approval_id: str = "") -> bool:
        return self.approve(session_id, False, approval_id)

    def waiting_approvals(self) -> list:
        return self._manager.waiting_approvals()

    # -- 会话执行体 -------------------------------------------------
    def _runner_for(self, plan: SessionPlan):
        """Session 的执行体：一个 DAG；返 ``GraphRunResult`` 让游标自动回填。

        这里同时承担跨设备续跑的三件事（缺任何一件，快照就只是装饰）：

          1. 把节点定义写进 ``session.dag``——否则快照里 DAG 恒为空；
          2. 把已成功节点作为 ``resume_from`` 传给 ``TaskGraph``——否则恢复后
             从第一个节点重跑，已完成的工具会被重复执行；
          3. 跑完把逐节点结果写回 ``session.results``——否则盘上无法区分
             成功与失败节点，恢复端只能全量重跑。
        """
        async def runner(session: Session) -> GraphRunResult:
            sid = session.session_id
            await self._wait_gate(sid)
            self._register_nodes(session, plan.nodes)
            graph = TaskGraph(plan.nodes)
            skip = len(_session_results(session))
            self._emitter.publish(ev.TokenEvent(
                session_id=sid, task_id="graph",
                payload={"text": "DAG 开始：%d 节点（已成功 %d 个节点将跳过）"
                                 % (len(plan.nodes), skip)},
            ))
            run = await graph.run(
                executor=self.execute_node,
                max_concurrency=plan.max_concurrency,
                resume_from=_session_results(session),
                session_id=sid,
                on_event=self._task_event_hook(sid),
                ctx={"session": session, "plan": plan, "runtime": self},
            )
            self._record_results(session, run)
            await self._save_snapshot_quiet(sid)
            return run
        return runner

    @staticmethod
    def _register_nodes(session: Session, nodes: List[Any]) -> None:
        """把本轮 DAG 定义落进 ``session.dag``（纯 JSON，可跨设备重建）。"""
        dag = getattr(session, "dag", None)
        if not isinstance(dag, dict):
            return
        for node in nodes or []:
            data = None
            if hasattr(node, "to_dict"):
                try:
                    data = node.to_dict()
                except Exception:                    # noqa: BLE001
                    data = None
            if not isinstance(data, dict):
                data = {
                    "id": str(getattr(node, "id", "") or ""),
                    "prompt": str(getattr(node, "prompt", "") or ""),
                    "deps": [str(x) for x in (getattr(node, "deps", ()) or ())],
                    "max_retries": int(getattr(node, "max_retries", 0) or 0),
                    "timeout_s": getattr(node, "timeout_s", None),
                    "meta": dict(getattr(node, "meta", {}) or {}),
                }
            nid = str(data.get("id") or "")
            if nid:
                dag[nid] = data

    @staticmethod
    def _record_results(session: Session, run: Any) -> None:
        """把 ``GraphRunResult`` 的逐节点结果写回 ``session.results``。"""
        for item in getattr(run, "results", None) or []:
            tid = str(getattr(item, "task_id", "") or "")
            if not tid:
                continue
            state = getattr(item, "state", None)
            status = str(getattr(state, "value", state) or "pending")
            try:
                session.mark_dag_node(
                    tid, status,
                    output=str(getattr(item, "output", "") or ""),
                    error=getattr(item, "error", None),
                    attempts=int(getattr(item, "attempts", 1) or 1),
                    started_at=float(getattr(item, "started_at", 0) or 0),
                    worker=str(getattr(item, "worker", "") or ""),
                )
            except Exception:                        # noqa: BLE001
                _LOG.warning("会话 %s 节点 %s 结果回写失败",
                             getattr(session, "session_id", ""), tid,
                             exc_info=True)

    def _task_event_hook(self, session_id: str):
        """``TaskGraph`` 的同步回调：节点边界写状态，再转进总线。

        为什么在这里写：``GraphRunResult`` 只在整张图跑完后才有值；如果等到
        那时才落 ``session.results``，中途挂起（HITL）导出的检查点里 DAG 状态
        就是空的——新设备无法知道哪些节点已经成功。这里在**每个节点边界**
        同步写一次内存状态，保证任何时刻导出的快照都反映真实进度。
        """
        # 节点轴终态不在这里抄写：唯一事实源是 ``core.checkpoint.TERMINAL_STATES``。
        # 两套终态定义（会话轴 / 节点轴）各留一个源，才不会再漂出第三种。
        terminal = _checkpoint.TERMINAL_STATES

        def hook(event: Any) -> None:
            if str(getattr(event, "session_id", "") or "") != session_id:
                try:
                    event.session_id = session_id
                except Exception:                    # noqa: BLE001
                    pass
            try:
                if str(getattr(event, "kind", "") or "") == "task_state":
                    self._record_boundary(session_id, event, terminal)
            except Exception:                        # noqa: BLE001
                _LOG.warning("会话 %s 节点边界状态写入失败", session_id,
                             exc_info=True)
            self._emitter.publish(event)
        return hook

    def _record_boundary(self, session_id: str, event: Any,
                         terminal: tuple) -> None:
        """把边界事件转成 ``session.results`` / ``cursor['running']``。"""
        payload = getattr(event, "payload", {}) or {}
        state = str(payload.get("state") or "").strip().lower()
        tid = str(getattr(event, "task_id", "") or "")
        if not tid or not state:
            return
        try:
            session = self._manager.get(session_id)
        except Exception:                            # noqa: BLE001
            return
        running = session.cursor.get("running")
        if not isinstance(running, list):
            running = []
            session.cursor["running"] = running
        if state == "running":
            if tid not in running:
                running.append(tid)
            return
        if state in terminal:
            while tid in running:
                running.remove(tid)
            session.mark_dag_node(
                tid, state,
                error=payload.get("error"),
                attempts=int(payload.get("attempts", 1) or 1),
            )

    async def _wait_gate(self, session_id: str) -> None:
        gate = self._gates.get(session_id)
        if gate is not None and not gate.is_set():
            self._emitter.publish(ev.TokenEvent(
                session_id=session_id, task_id="pause",
                payload={"text": "已暂停：等待 resume 后在节点边界继续"},
            ))
            await gate.wait()

    # -- 节点执行器 -------------------------------------------------
    async def execute_node(self, node: Any, ctx: dict) -> str:
        """``TaskGraph`` 注入的执行器：tool / agent / sleep 三类节点。"""
        sid = str((ctx or {}).get("session_id")
                  or getattr(node, "session_id", "") or "")
        session = (ctx or {}).get("session")
        await self._wait_gate(sid)
        meta = getattr(node, "meta", {}) or {}
        kind = str(meta.get("kind") or "tool").strip().lower()
        if kind in ("agent", "run_agent", "prompt"):
            return await self._execute_agent_node(node, sid, session, meta)
        if kind in ("tool", "call"):
            return await self._execute_tool_node(node, sid, session, meta)
        if kind in ("sleep", "delay"):
            seconds = float(meta.get("seconds") or 0.0)
            if seconds > 0:
                await asyncio.sleep(seconds)
            return str(meta.get("value") or "")
        raise SuperagentError(
            "未知节点类型 %r（node=%s）；支持 tool/agent/sleep"
            % (kind, getattr(node, "id", "")))

    async def _execute_tool_node(self, node: Any, sid: str,
                                 session: Optional[Session],
                                 meta: dict) -> str:
        tool = str(meta.get("tool") or getattr(node, "id", "") or "")
        args = dict(meta.get("args") or {})
        tid = str(getattr(node, "id", "") or "")
        started = time.perf_counter()

        self._emitter.publish(ev.ToolCallEvent(
            session_id=sid, task_id=tid,
            payload={"tool": tool, "args": args, "phase": "start"},
        ))

        decision = await self.policy.adecide(tool, args, self._policy_timeout)
        self._emitter.publish(ev.TokenEvent(
            session_id=sid, task_id=tid,
            payload={"text": "[policy] %s action=%s risk=%s %s"
                             % (tool, decision.get("action"),
                                decision.get("risk") or "-",
                                decision.get("reason") or "")},
        ))
        if decision.get("action") == "confirm":
            allowed = await self._request_approval(
                session, sid, tid, tool, args, decision)
            if not allowed:
                self._emit_tool_end(sid, tid, tool, started,
                                    ok=False, error="approval denied")
                if session is not None:
                    self._persist_tool_call(
                        session, tid, tool, args, ok=False,
                        error="approval denied",
                        elapsed_ms=(time.perf_counter() - started) * 1000)
                    await self._save_snapshot_quiet(sid)
                raise ApprovalDenied("人工审批拒绝：%s" % tool)

        # 工具真正执行前先写前向标记并落盘：进程若在此后被 kill，盘上才能留下
        # 「哪个工具已开始、副作用等级如何」的证据，而不是只有记错节点的旧进度。
        if session is not None:
            _inflight.mark_started(session, tid, tool, args,
                                   readonly_tools=self._readonly_tools)
            await self._save_snapshot_quiet(sid)
        try:
            output = await asyncio.wait_for(
                asyncio.to_thread(self.catalog.execute, tool, args),
                timeout=self._tool_timeout)
        except asyncio.TimeoutError as exc:
            self._emit_tool_end(sid, tid, tool, started,
                                ok=False,
                                error="timeout after %ss" % self._tool_timeout)
            if session is not None:
                _inflight.mark_finished(session, tid)
                self._persist_tool_call(
                    session, tid, tool, args, ok=False,
                    error="timeout after %ss" % self._tool_timeout,
                    elapsed_ms=(time.perf_counter() - started) * 1000)
                await self._save_snapshot_quiet(sid)
            raise SuperagentError(
                "工具 %s 执行超时（%ss）" % (tool, self._tool_timeout)) from exc
        except Exception as exc:                     # noqa: BLE001
            self._emit_tool_end(sid, tid, tool, started,
                                ok=False, error="%s: %s"
                                % (type(exc).__name__, exc))
            if session is not None:
                _inflight.mark_finished(session, tid)
                self._persist_tool_call(
                    session, tid, tool, args, ok=False,
                    error="%s: %s" % (type(exc).__name__, exc),
                    elapsed_ms=(time.perf_counter() - started) * 1000)
                await self._save_snapshot_quiet(sid)
            raise
        text = "" if output is None else str(output)
        self._emit_tool_end(sid, tid, tool, started, ok=True, result=text)
        if session is not None:
            _inflight.mark_finished(session, tid)
            session.steps += 1
            session.context.setdefault("tool_outputs", {})[tid] = text[-2000:]
            self._persist_tool_call(
                session, tid, tool, args, ok=True, result=text,
                elapsed_ms=(time.perf_counter() - started) * 1000)
        await self._save_snapshot_quiet(sid)
        return text

    @staticmethod
    def _persist_tool_call(session: Session, tid: str, tool: str, args: dict,
                           *, ok: bool, result: str = "", error: str = "",
                           elapsed_ms: float = 0.0) -> dict:
        """把一次工具调用（含**完整**结果）写进 ``session.context['tool_calls']``。

        为什么不沿用 ``tool_outputs`` 的 2000 字截断：截断后的结果无法让
        新设备复现同一结论；``tool_outputs`` 保留给旧渲染路径，这里存全量。
        ``attempts`` 自增，跨设备续跑时能看出某节点被重试过几次。
        """
        calls = session.context.get("tool_calls")
        if not isinstance(calls, dict):
            calls = {}
            session.context["tool_calls"] = calls
        try:
            safe_args = json.loads(json.dumps(dict(args or {}),
                                              ensure_ascii=False, default=str))
        except Exception:                            # noqa: BLE001
            safe_args = {}
        prev = calls.get(tid)
        attempts = int(prev.get("attempts", 0) or 0) + 1 \
            if isinstance(prev, dict) else 1
        entry = {
            "tool": str(tool or ""),
            "args": safe_args,
            "ok": bool(ok),
            "result": str(result or ""),
            "error": str(error or ""),
            "elapsed_ms": round(float(elapsed_ms or 0.0), 1),
            "attempts": attempts,
        }
        calls[tid] = entry
        return entry

    def _emit_tool_end(self, sid: str, tid: str, tool: str, started: float,
                       *, ok: bool, result: str = "", error: str = "") -> None:
        self._emitter.publish(ev.ToolCallEvent(
            session_id=sid, task_id=tid,
            payload={
                "tool": tool,
                "phase": "end" if ok else "error",
                "ok": bool(ok),
                "result": result if ok else "",
                "error": error,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        ))

    async def _request_approval(self, session: Optional[Session], sid: str,
                                tid: str, tool: str, args: dict,
                                decision: dict) -> bool:
        """挂起**本 Session 自己的协程**等待人工批准（其它 Session 照跑）。"""
        if session is None:
            raise SuperagentError(
                "HITL 需要 Session 上下文（node=%s tool=%s）" % (tid, tool))
        self._emitter.publish(ev.TokenEvent(
            session_id=sid, task_id=tid,
            payload={"text": "[hitl] 挂起等待人工审批：%s" % tool},
        ))
        approved = await session.request_approval(
            tool, args,
            timeout=self._approval_timeout,
            reason=str(decision.get("reason") or ""),
        )
        self._emitter.publish(ev.TokenEvent(
            session_id=sid, task_id=tid,
            payload={"text": "[hitl] 审批结果：%s"
                             % ("同意" if approved else "拒绝")},
        ))
        return bool(approved)

    async def _execute_agent_node(self, node: Any, sid: str,
                                  session: Optional[Session],
                                  meta: dict) -> str:
        """模型节点：唯一入口 ``run_agent``；同步实现进线程池，避免堵住别人。"""
        prompt = str(getattr(node, "prompt", "")
                     or meta.get("prompt") or "").strip()
        if not prompt:
            raise SuperagentError(
                "agent 节点缺少 prompt（node=%s）" % getattr(node, "id", ""))
        tid = str(getattr(node, "id", "") or "agent")
        entry = self._resolve_agent_entry()
        history = self._history.setdefault(sid, [])
        # 上下文有界：run_agent 会往同一个 list 追加消息，调用前后各裁一次。
        self._trim_history(sid, tid, history)
        usage_events: List[dict] = []
        hook = self._agent_hook(sid, tid, usage_events)

        if inspect.iscoroutinefunction(entry):
            call = entry(prompt, history, hook=hook)
        else:
            call = asyncio.to_thread(
                functools.partial(entry, prompt, history, hook=hook))
        try:
            output = await asyncio.wait_for(call, timeout=self._agent_timeout)
        except asyncio.TimeoutError as exc:
            raise SuperagentError(
                "run_agent 超时（%ss，session=%s）"
                % (self._agent_timeout, sid)) from exc
        text = "" if output is None else str(output)
        if session is not None:
            session.steps += 1
            session.context.setdefault("agent_outputs", {})[tid] = text[-2000:]
            # 消息序列是「跨设备不丢上下文」的主体：_history 只活在进程里，
            # 不写进 session.context 的话，换设备后模型完全看不到上一轮。
            self._persist_messages(session, history)
        self._absorb_usage(output, usage_events, sid, tid, session)
        self._trim_history(sid, tid, history)
        self._emitter.publish(ev.TokenEvent(
            session_id=sid, task_id=tid,
            payload={"text": text[:500]} if text else {"text": ""},
        ))
        await self._save_snapshot_quiet(sid)
        return text

    @staticmethod
    def _persist_messages(session: Session, history: List[Any]) -> int:
        """把消息序列压成纯 JSON 存进 ``session.context['messages']``。

        ``_history`` 是进程内字典，进程退出即消失；快照不带上它，换设备后
        模型既看不到上一轮说过什么，也看不到工具返回过什么。返回落下的条数。
        """
        try:
            safe = json.loads(json.dumps(list(history or []),
                                         ensure_ascii=False, default=str))
        except Exception:                            # noqa: BLE001
            _LOG.warning("会话 %s 消息序列序列化失败，保留上一版快照",
                         getattr(session, "session_id", ""), exc_info=True)
            return 0
        session.context["messages"] = safe
        return len(safe)

    def _trim_history(self, sid: str, tid: str, history: List[Any]) -> int:
        """按 ``max_history_messages`` 原地裁剪，并在日志/事件里留痕。"""
        removed = _trim_history_inplace(history, self._max_history_messages)
        if removed <= 0:
            return 0
        self._history_trims[sid] = self._history_trims.get(sid, 0) + removed
        _LOG.warning(
            "会话 %s 历史超限：裁剪 %d 条旧消息（上限 %d，保留 %d 条）",
            sid, removed, self._max_history_messages, len(history))
        self._emitter.publish(ev.TokenEvent(
            session_id=sid, task_id=tid,
            payload={"text": "[history] 裁剪 %d 条旧消息（上限 %d，保留 %d 条）"
                             % (removed, self._max_history_messages,
                                len(history))},
        ))
        return removed

    def _absorb_usage(self, output: Any, usage_events: List[dict],
                      sid: str, tid: str,
                      session: Optional[Session]) -> int:
        """把本轮真实 usage 累加到 ``Session.tokens``；拿不到标为未知。

        不做字符估算：``run_agent`` 每一步都会通过 hook 推 ``usage``；
        可注入入口也可能在返回值里带 usage（优先采用）。两者都没有时
        只在 ``_usage_unknown`` 计数，让 ``summary()`` 报 ``-1``/未知。

        为什么不在这里再写 ``storage/token_stats``：该账本的既有约定是
        「每次真实 LLM 调用由 ``llm/client._track_usage_full`` 统一入账，
        上层禁止重复记账」（见该函数注释），重复写会把同一份用量记两次。
        """
        usages: List[dict]
        returned = _extract_usage(output)
        if isinstance(returned, dict):
            usages = [returned]
        else:
            usages = [u for u in usage_events if isinstance(u, dict)]
        counts = [c for c in (_usage_counts(u) for u in usages) if c]
        if not counts:
            self._usage_unknown[sid] = self._usage_unknown.get(sid, 0) + 1
            _LOG.warning(
                "会话 %s 节点 %s：run_agent 未提供 usage，token 记为未知",
                sid, tid)
            return -1
        total = sum(int(c.get("total") or 0) for c in counts)
        if session is not None and total > 0:
            session.add_tokens(total)
        return total

    def _resolve_agent_entry(self) -> Callable:
        if self._agent_entry is not None:
            return self._agent_entry
        try:
            from ..agent.loop import run_agent   # 唯一入口；延迟 import 防环
        except Exception as exc:                     # noqa: BLE001
            raise AgentEntryError(
                "无法解析唯一入口 run_agent：%s: %s"
                % (type(exc).__name__, exc)) from exc
        if not callable(run_agent):
            raise AgentEntryError("run_agent 不可调用：%r" % type(run_agent))
        self._agent_entry = run_agent
        return run_agent

    def _agent_hook(self, sid: str, tid: str,
                    usage_events: Optional[List[dict]] = None) -> Callable:
        """把 ``run_agent`` 的 hook 事件映射成契约事件；跨线程投递。

        ``usage_events`` 用于收集本轮真实用量（``run_agent`` 每一步推一次
        ``usage``），由调用方在 ``await`` 结束后读取，避免跨线程共享计数。
        """
        def hook(event_type: Any, data: Any = None) -> None:
            try:
                kind = str(event_type or "").strip().lower()
                payload = data if isinstance(data, dict) else {
                    "text": "" if data is None else str(data)}
                if kind == "usage":
                    if usage_events is not None and isinstance(data, dict):
                        usage_events.append(dict(data))
                    return
                if kind in ("content", "token", "assistant", "delta"):
                    text = (payload.get("text") or payload.get("delta")
                            or payload.get("content") or "")
                    if text:
                        self._emitter.publish_threadsafe(ev.TokenEvent(
                            session_id=sid, task_id=tid,
                            payload={"text": str(text)}))
                elif kind in ("tool_call", "tool_start"):
                    self._emitter.publish_threadsafe(ev.ToolCallEvent(
                        session_id=sid, task_id=tid,
                        payload={
                            "tool": str(payload.get("tool")
                                        or payload.get("name") or ""),
                            "args": payload.get("args") or {},
                            "phase": "start",
                        }))
                elif kind in ("tool_result", "tool_end"):
                    self._emitter.publish_threadsafe(ev.ToolCallEvent(
                        session_id=sid, task_id=tid,
                        payload={
                            "tool": str(payload.get("tool")
                                        or payload.get("name") or ""),
                            "phase": "end",
                            "ok": bool(payload.get("ok", True)),
                            "result": str(payload.get("result") or ""),
                        }))
                elif kind in ("error", "tool_error"):
                    self._emitter.publish_threadsafe(ev.TokenEvent(
                        session_id=sid, task_id=tid,
                        payload={"text": "[error] %s" % (payload.get("error")
                                                         or payload.get("text")
                                                         or "")}))
            except Exception:                        # noqa: BLE001
                _LOG.debug("run_agent hook 转发失败", exc_info=True)
        return hook

    async def agent_turn(self, session_id: str, user_input: str, *,
                         max_concurrency: int = 1) -> str:
        """在多会话上下文里跑一轮 ``run_agent``（唯一模型入口的调用封装）。"""
        if not self.mode.allows_sessions:
            raise RuntimeDisabledError("模式 %s 不允许会话执行" % self.mode.value)
        session = self.ensure_session(session_id)
        node = NodeSpec(id="turn-%d" % (session.steps + 1),
                        prompt=str(user_input),
                        meta={"kind": "agent"})
        self._register_nodes(session, [node])
        graph = TaskGraph([node])
        result = await graph.run(
            executor=self.execute_node,
            max_concurrency=max(1, int(max_concurrency)),
            resume_from=_session_results(session),
            session_id=session_id,
            on_event=self._task_event_hook(session_id),
            ctx={"session": session, "runtime": self},
        )
        self._record_results(session, result)
        await self._save_snapshot_quiet(session_id)
        if not result.results:
            return ""
        return str(getattr(result.results[0], "output", "") or "")

    async def run_dag(self, session_id: str, nodes: List[Any], *,
                      max_concurrency: int = 4,
                      ctx: Optional[dict] = None) -> GraphRunResult:
        """一次性跑完一张图（调用方协程内执行）；便于验收与脚本化。"""
        self._require_started()
        if not self.mode.allows_dag:
            raise RuntimeDisabledError("模式 %s 不允许 DAG 执行" % self.mode.value)
        session = self.ensure_session(session_id)
        self._register_nodes(session, nodes)
        graph = TaskGraph(nodes)
        base = {"session": session, "runtime": self}
        base.update(dict(ctx or {}))
        run = await graph.run(
            executor=self.execute_node,
            max_concurrency=max_concurrency,
            resume_from=_session_results(session),
            session_id=session_id,
            on_event=self._task_event_hook(session_id),
            ctx=base,
        )
        self._record_results(session, run)
        await self._save_snapshot_quiet(session_id)
        return run

    # -- 快照 / 汇总 ------------------------------------------------
    async def save(self, session_id: str) -> str:
        self._require_started()
        return await self._manager.save(session_id)

    async def _save_snapshot_quiet(self, session_id: str) -> None:
        """节点边界落快照；失败只记账不打断执行（但绝不假装成功）。"""
        if not session_id:
            return
        try:
            await self._manager.save(session_id)
        except SnapshotError as exc:
            _LOG.warning("会话 %s 快照失败：%s", session_id, exc)
        except Exception as exc:                     # noqa: BLE001
            _LOG.warning("会话 %s 快照异常：%s: %s",
                         session_id, type(exc).__name__, exc)

    def snapshot(self, session_id: Optional[str] = None):
        return self._manager.snapshot(session_id)

    async def restore_session(self, path: str, *, runner: Optional[Callable] = None,
                              replace: bool = False):
        """从快照（或跨设备检查点包）恢复会话。

        除了 ``manager.restore`` 的配置/游标恢复，本方法还做三件续跑必需的事：

          1. 把 ``context['messages']`` 回灌进进程内 ``_history``——否则新设备
             上模型是「失忆」的；
          2. 重建审批门 ``_gates`` 并置为放行——恢复后的会话可以继续跑；
          3. 从 ``session.dag`` 重建 ``SessionPlan``，让 ``resume_restored()``
             有东西可跑（旧快照没有 DAG 时明确标记不可续，不假装能续）。

        ``replace`` 缺省 ``False``：目标会话已存在时由 ``manager.restore`` 抛
        ``SessionExistsError``（HTTP 面映射为 409）；显式 ``True`` 才接管，
        接管仍遵守「恢复即增代」（``max(当前, 快照) + 1``）。
        """
        session = await self._manager.restore(path, runner=runner,
                                              replace=replace)
        # 恢复摘要挂到运行时上，供调用方/测试对账（不改返回类型，保持兼容）。
        self.last_restore = self._hydrate_restored(session, runner=runner)
        return session

    def _hydrate_restored(self, session: Session, *,
                          runner: Optional[Callable] = None) -> dict:
        """恢复后回灌运行态；返回可续性摘要（供调用方与测试对账）。"""
        sid = session.session_id
        msgs = session.context.get("messages")
        restored = 0
        if isinstance(msgs, list) and msgs:
            self._history[sid] = list(msgs)
            restored = len(msgs)
        gate = self._gates.get(sid)
        if gate is None:
            gate = asyncio.Event()
            self._gates[sid] = gate
        gate.set()
        nodes = []
        for nid, data in (session.dag or {}).items():
            if not isinstance(data, dict):
                continue
            try:
                nodes.append(NodeSpec.from_dict(data))
            except Exception:                        # noqa: BLE001
                _LOG.warning("恢复会话 %s 时节点 %s 定义损坏，跳过",
                             sid, nid, exc_info=True)
        if nodes and runner is None:
            self._plans[sid] = SessionPlan(
                session_id=sid, nodes=nodes,
                context=dict(session.context),
                labels=dict(session.labels),
            )
        interrupted = [x for x in (session.cursor.get("interrupted_approvals")
                                   or []) if isinstance(x, dict)]
        inflight = _inflight.plan_resume(session,
                                         readonly_tools=self._readonly_tools)
        blocked = [x for x in inflight
                   if x.get("action") == _inflight.ACTION_NEEDS_CONFIRMATION]
        return {
            "session_id": sid,
            "messages_restored": restored,
            "dag_nodes": len(nodes),
            "done_nodes": len(_session_results(session)),
            "resumable": bool(nodes) and runner is None,
            "interrupted_approvals": interrupted,
            "inflight": inflight,
            "inflight_blocked": len(blocked),
            "state": session.state.value,
        }

    async def export_checkpoint(self, session_id: str, path: str, *,
                                origin: str = "", note: str = "",
                                artifacts=None, data_root: str = "",
                                config=None) -> dict:
        """把当前会话导出成可跨设备搬运的检查点包（纯 JSON）。

        包内包含：快照全字段 + 消息序列 + 工具调用对 + 逐节点结果 +
        会话级配置（workspace/labels）+ 原数据根 + 显式不可续清单。
        """
        self._require_started()
        session = self._manager.get(session_id)
        snap = session.snapshot().to_dict()
        if config is None:
            config = {
                "workspace": session.workspace,
                "labels": dict(session.labels or {}),
                "model": os.environ.get("XLLY_MODEL", ""),
                "cwd": os.getcwd(),
                "snapshot_dir": self._snapshot_dir,
            }
        bundle = _ckpt.build(
            snap,
            origin=origin or self._device_label,
            note=note,
            data_root=data_root or self._data_root_label,
            config=config,
            artifacts=artifacts,
            history_trimmed=int(self._history_trims.get(session_id, 0)),
        )
        # 失败显式抛出：宁可导出失败，也不生成一个「看起来完整」的空包。
        _ckpt.save(bundle, path)
        return _ckpt.summary(bundle)

    async def handoff_to(self, session_id: str, peer_url: str, *,
                         origin: str = "", note: str = "",
                         artifacts=None, data_root: str = "",
                         config=None, timeout: float = 5.0) -> dict:
        """把会话检查点直接推给对端：导出 → HTTP 传输，一次调用完成。

        返回值即 ``handoff_transport.HandoffClient.push`` 的结构：
          · ``ok=True``                    对端已接收，``received["path"]`` 是对端落盘路径；
          · ``degraded=True, local=True``  对端不可达——本次没协同成功，调用方应本机继续跑；
          · ``ok=False, degraded=False``   版本/格式不一致或被截断——显式失败，绝不假装分布式。
        """
        from .handoff_transport import HandoffClient      # 函数内 import：避免循环依赖
        self._require_started()
        name = "handoff-%s.json" % str(session_id).replace("/", "_").replace(":", "_")
        path = os.path.join(self._snapshot_dir, name)
        await self.export_checkpoint(session_id, path, origin=origin, note=note,
                                     artifacts=artifacts, data_root=data_root,
                                     config=config)
        bundle = _ckpt.load(path)
        # urlopen 是阻塞调用：放线程里，避免卡住事件循环里并行的审批/节点。
        return await asyncio.to_thread(
            HandoffClient(peer_url, timeout=timeout).push, bundle)

    async def resume_restored(self, session_id: str, *,
                              max_concurrency: Optional[int] = None,
                              timeout: Optional[float] = None,
                              confirm_inflight: bool = False) -> bool:
        """恢复后继续跑剩余节点；返回是否已收敛（``join`` 语义）。

        - 已成功节点由 ``resume_from`` 跳过，不会重复执行工具；
        - 恢复前处于「待审批」的节点会重新发起审批（旧审批协程无法迁移）；
        - 工具执行中断（``inflight_tool``）按三路分流：台账已确认完成→直接取
          结果；只读幂等→允许重放；有副作用或完成状态不可判定→**拦截并抛
          ``InflightToolBlocked``**，只有调用方显式传 ``confirm_inflight=True``
          才允许重跑，绝不静默重放；
        - 没有可重建的 DAG 时抛 ``SuperagentError``，明确拒绝「假装续跑」。
        """
        self._require_started()
        plan = self._plans.get(session_id)
        if plan is None:
            raise SuperagentError(
                "会话 %s 缺少可重建的 DAG 定义，交接后不可续跑" % session_id)
        session = self._manager.get(session_id)
        # 第二条恢复入口：已取消的会话不得借「恢复快照」复活。判据与
        # ``resume`` 同源（``is_cancelled``），在改在途台账 / 放行审批门之前判。
        if session.is_cancelled:
            raise SessionCancelledError(
                "会话已取消，拒绝 resume_restored：session=%s" % session_id,
                session_id=session_id)
        decisions = _inflight.plan_resume(session,
                                          readonly_tools=self._readonly_tools)
        blocked = [x for x in decisions
                   if x.get("action") == _inflight.ACTION_NEEDS_CONFIRMATION]
        if blocked and not confirm_inflight:
            raise _inflight.InflightToolBlocked(blocked)
        # 先按台账补回“已完成但 results 未落”的节点，再处理在途标记；
        # 两者都只在有明确证据时动作，绝不为了能续跑而重放副作用工具。
        recovered = _inflight.recover_completed(session, plan.nodes)
        outcome = _inflight.apply_decisions(
            session, decisions, allow_confirmed=bool(confirm_inflight))
        if recovered or outcome.get("applied"):
            await self._manager.save(session_id)
        if max_concurrency is not None:
            plan.max_concurrency = max(1, int(max_concurrency))
        self._gates.setdefault(session_id, asyncio.Event()).set()
        self._manager.spawn(session_id, runner=self._runner_for(plan))
        return await self._manager.join(session_id, timeout=timeout)

    def summary(self) -> dict:
        sessions = []
        for session in self._manager.list_sessions():
            sid = session.session_id
            known = int(session.tokens)
            unknown_turns = int(self._usage_unknown.get(sid, 0))
            # 未知口径：从没拿到真实 usage 且没有已知值时，明确报 -1；
            # 部分未知时给出已知累计，但用 tokens_known=False 标出这是下限。
            tokens_value = -1 if (unknown_turns > 0 and known == 0) else known
            sessions.append({
                "session_id": sid,
                "state": session.state.value,
                "steps": int(session.steps),
                "tokens": tokens_value,
                "tokens_known": unknown_turns == 0,
                "usage_unknown_turns": unknown_turns,
                "history_trimmed": int(self._history_trims.get(sid, 0)),
                "pending_approval": session.pending_approval_id,
                "error": session.last_error,
                "result": dict(session.result or {}),
                "started_at": session.started_at,
                "finished_at": session.finished_at,
            })
        done = sum(1 for s in sessions if s["state"] == SessionState.DONE.value)
        failed = sum(1 for s in sessions
                     if s["state"] == SessionState.FAILED.value)
        return {
            "ok": failed == 0 and not self._manager.waiting_approvals(),
            "total": len(sessions),
            "done": done,
            "failed": failed,
            "paused": sum(1 for s in sessions
                          if s["state"] == SessionState.PAUSED.value),
            "waiting_approvals": len(self._manager.waiting_approvals()),
            "sessions": sessions,
            "snapshot_dir": self._snapshot_dir,
        }

    def stats(self) -> dict:
        try:
            bus_stats = self.bus.stats()
        except Exception as exc:                     # noqa: BLE001
            bus_stats = {"error": "%s: %s" % (type(exc).__name__, exc)}
        return {
            "mode": self.mode.value,
            "started": self.started,
            "closed": self._closed,
            "snapshot_dir": self._snapshot_dir,
            "tools": {
                "count": self.catalog.count(),
                "loaded": self.catalog.loaded,
                "error": self.catalog.load_error,
            },
            "agent_entry": (
                getattr(self._agent_entry, "__module__", "") + "."
                + getattr(self._agent_entry, "__name__", "")
                if self._agent_entry is not None else ""),
            "sessions": len(self._manager.list_sessions()),
            "waiting_approvals": len(self._manager.waiting_approvals()),
            "bus": bus_stats,
            "tui_error": self.tui_error,
        }

    # -- 事件消费者：CLI / TUI -------------------------------------
    def subscribe(self, kind_or_star: str, handler: Callable) -> int:
        return self.bus.subscribe(kind_or_star, handler)

    def unsubscribe(self, token: int) -> bool:
        return self.bus.unsubscribe(token)

    def attach_console(self, writer: Callable[[str], Any]) -> int:
        """挂到既有 CLI 输出通道；运行时自己不 ``print``，只把行交给 writer。"""
        if not callable(writer):
            raise TypeError("attach_console 需要可调用的 writer")

        def _on_event(event: Any) -> None:
            line = format_event_line(event)
            if not line:
                return
            try:
                writer(line)
            except Exception:                        # noqa: BLE001
                _LOG.debug("CLI writer 失败", exc_info=True)

        token = self.bus.subscribe("*", _on_event)
        self._console_tokens.append(token)
        return token

    def attach_tui(self, fps: float = 8.0):
        """挂现有 TUI 大屏（``cli/tui_monitor.Monitor``）；失败不伪装成功。"""
        if self._monitor is not None:
            return self._monitor
        try:
            from ..cli.tui_monitor import Monitor
            self._monitor = Monitor(bus=self.bus, fps=fps)
            if getattr(self._monitor, "subscribe_error", ""):
                self.tui_error = self._monitor.subscribe_error
            return self._monitor
        except Exception as exc:                     # noqa: BLE001
            self.tui_error = "%s: %s" % (type(exc).__name__, exc)
            _LOG.warning("TUI 挂载失败：%s", self.tui_error)
            return None

    def tui_frame(self, cols: int = 100, rows: int = 30) -> str:
        """取一帧监控文本；未挂载或失败时返回空串（调用方可降级）。"""
        if self._monitor is None:
            return ""
        try:
            frame = self._monitor.frame(int(cols), int(rows))
        except Exception as exc:                     # noqa: BLE001
            self.tui_error = "%s: %s" % (type(exc).__name__, exc)
            return ""
        if isinstance(frame, str):
            return frame
        try:
            return "\n".join(str(x) for x in frame)
        except Exception:                            # noqa: BLE001
            return str(frame)

    def __repr__(self) -> str:                       # pragma: no cover
        return ("<SuperagentRuntime mode=%s sessions=%d tools=%d>"
                % (self.mode.value, len(self._manager.list_sessions()),
                   self.catalog.count()))
