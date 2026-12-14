# -*- coding: utf-8 -*-
"""Superagent HTTP 侧的进程内运行时宿主 + ``EventBus`` → SSE 桥。

为什么需要这一层
----------------
``server/app.py`` 是 ``ThreadingHTTPServer``：每个请求跑在独立线程里，而
``core.superagent_runtime.SuperagentRuntime`` 与 ``core.event_bus.EventBus``
都绑定 asyncio 事件循环（``asyncio.Queue`` / ``asyncio.Event`` / 协程任务）。
两套线程模型不能直接互调，否则会出现「Future attached to a different loop」
这类问题。

本模块只做装配与线程边界转换，不复制任何业务实现：

  · 运行时与总线        -> 专用 loop 线程，进程内单例，首次用到才启动；
  · HTTP 线程调运行时   -> ``loop.call_soon_threadsafe`` / ``run_coroutine_threadsafe``；
  · 总线事件 -> SSE     -> 总线回调里**只**回投 loop，再写入 ``SSEManager`` 的
                           线程安全队列；写 socket 始终由 SSE 请求线程自己完成；
  · 每个 SSE 客户端     -> 一条独立的总线订阅，断开时按 token 精确退订。

不引入第三方依赖、不做平台判断，三平台同一份实现。
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import queue
import threading

from ..quiet import note as _qnote
from ..i18n import t as _ti18n
from . import sse as sse_mod

__all__ = [
    "SuperagentService",
    "SuperagentServiceError",
    "ServiceNotStarted",
    "get_service",
    "set_service",
    "reset_service",
    "shutdown_service",
]


class SuperagentServiceError(RuntimeError):
    """HTTP 侧运行时宿主统一错误基类（路由层据此回 503/500）。"""


class ServiceNotStarted(SuperagentServiceError):
    """运行时未能启动（模式关闭 / 依赖加载失败 / 启动超时）。"""


def _sse_frame(event) -> str:
    """把一条总线事件压成 SSE 帧文本；只做序列化，不碰 socket。"""
    kind = str(getattr(event, "kind", "") or "event")
    # event 字段会直接进 `event:` 行，去掉换行避免伪造帧边界。
    kind = kind.replace("\r", " ").replace("\n", " ") or "event"
    try:
        data = event.to_dict()
    except Exception:                                        # noqa: BLE001
        data = {
            "kind": kind,
            "session_id": str(getattr(event, "session_id", "") or ""),
            "task_id": getattr(event, "task_id", None),
            "seq": int(getattr(event, "seq", 0) or 0),
            "payload": getattr(event, "payload", {}) or {},
        }
    body = json.dumps(data, ensure_ascii=False, default=str)
    return "event: %s\ndata: %s\n\n" % (kind, body)


class SuperagentService:
    """进程内单例：拥有运行时、总线与到 SSE 的桥。

    ``runtime_factory`` 可注入（测试用），签名 ``fn(bus) -> SuperagentRuntime``；
    不注入时用默认 ``SuperagentRuntime(bus=bus)``（真实工具注册表 + 既有审批链）。
    """

    def __init__(self, runtime_factory=None, *, start_timeout: float = 60.0):
        self._lock = threading.RLock()
        self._runtime_factory = runtime_factory
        self._start_timeout = max(1.0, float(start_timeout))
        self._loop = None
        self._thread = None
        self._runtime = None
        self._bus = None
        self._ready = threading.Event()
        self._start_error = ""
        self._closed = False
        self._sse = {}          # id(q) -> (q, bus_token)
        self._frames = 0
        self._dropped = 0

    # ── 生命周期 ────────────────────────────────────────────────
    def ensure_started(self):
        """返回已启动的运行时；首次调用会拉起专用 loop 线程。"""
        with self._lock:
            if self._closed:
                raise ServiceNotStarted(_ti18n("superagent.err.host_closed"))
            if self._runtime is not None and self._loop is not None:
                return self._runtime
            if self._thread is None or not self._thread.is_alive():
                self._loop = asyncio.new_event_loop()
                self._ready = threading.Event()
                self._start_error = ""
                self._thread = threading.Thread(
                    target=self._loop_main,
                    name="xlly-superagent-http",
                    daemon=True,
                )
                self._thread.start()
            ready = self._ready
        if not ready.wait(self._start_timeout):
            raise ServiceNotStarted(
                _ti18n("superagent.err.start_timeout", secs=self._start_timeout))
        if self._start_error:
            raise ServiceNotStarted(
                _ti18n("superagent.err.start_failed", err=self._start_error))
        if self._runtime is None:
            raise ServiceNotStarted(_ti18n("superagent.err.not_started"))
        return self._runtime

    def _loop_main(self) -> None:
        loop = self._loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._ainit())
        except BaseException as exc:                         # noqa: BLE001
            self._start_error = "%s: %s" % (type(exc).__name__, exc)
        finally:
            self._ready.set()
        if self._start_error:
            try:
                loop.close()
            except Exception as _e:                          # noqa: BLE001
                _qnote(_e, "superagent-service:close-failed-loop")
            return
        try:
            loop.run_forever()
        finally:
            try:
                loop.run_until_complete(self._aclose_runtime())
            except Exception as _e:                          # noqa: BLE001
                _qnote(_e, "superagent-service:aclose-runtime")
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception as _e:                          # noqa: BLE001
                _qnote(_e, "superagent-service:shutdown-asyncgens")
            try:
                loop.close()
            except Exception as _e:                          # noqa: BLE001
                _qnote(_e, "superagent-service:loop-close")

    async def _ainit(self) -> None:
        from ..core.event_bus import EventBus
        from ..core.superagent_runtime import SuperagentRuntime

        bus = EventBus()
        runtime = (self._runtime_factory(bus) if self._runtime_factory is not None
                   else SuperagentRuntime(bus=bus))
        await runtime.start()
        self._bus = bus
        self._runtime = runtime
        # 桥接既有 SSEManager：/v1/events/stream 与 /v1/superagent/events 都能收到。
        bus.subscribe("*", self._on_bus_event)

    async def _aclose_runtime(self) -> None:
        runtime = self._runtime
        if runtime is not None:
            try:
                await runtime.aclose()
            except Exception as _e:                          # noqa: BLE001
                _qnote(_e, "superagent-service:runtime-aclose")
        # 总线由本宿主创建，runtime.aclose 不会关它（_owns_bus=False），
        # 这里必须显式关闭，否则 dispatch/consume 协程会挂在已关闭的 loop 上。
        bus = self._bus
        if bus is not None:
            try:
                await bus.aclose()
            except Exception as _e:                          # noqa: BLE001
                _qnote(_e, "superagent-service:bus-aclose")

    # ── 线程边界 ────────────────────────────────────────────────
    def call(self, fn, *args, timeout: float = 15.0, **kwargs):
        """在运行时 loop 线程里执行同步方法，并把结果/异常带回请求线程。"""
        self.ensure_started()
        future = concurrent.futures.Future()

        def _run():
            try:
                future.set_result(fn(*args, **kwargs))
            except BaseException as exc:                     # noqa: BLE001
                future.set_exception(exc)

        self._loop.call_soon_threadsafe(_run)
        return future.result(timeout)

    def call_async(self, coro, timeout: float = 30.0):
        """在运行时 loop 线程里 await 一个协程。"""
        self.ensure_started()
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    # ── 总线 -> SSEManager ──────────────────────────────────────
    def _on_bus_event(self, event) -> None:
        """总线消费协程里被调用；只回投 loop，不在这里写任何 socket。"""
        loop = self._loop
        if loop is None:
            self._dropped += 1
            return
        try:
            loop.call_soon_threadsafe(self._publish_to_sse, event)
        except RuntimeError:
            self._dropped += 1

    def _publish_to_sse(self, event) -> None:
        kind = str(getattr(event, "kind", "") or "event")
        try:
            data = event.to_dict()
        except Exception:                                    # noqa: BLE001
            data = {"kind": kind,
                    "payload": getattr(event, "payload", {}) or {}}
        try:
            sse_mod.MANAGER.publish(kind, data)
            self._frames += 1
        except Exception as _e:                              # noqa: BLE001
            self._dropped += 1
            _qnote(_e, "superagent-service:publish-sse")

    # ── SSE 客户端订阅 ─────────────────────────────────────────
    def attach_sse(self, topic: str = "*", replay: int = 0) -> "queue.Queue":
        """为一条 SSE 连接建立独立总线订阅，返回待写文本队列。

        队列里的元素是**已格式化好的 SSE 帧**；请求线程只需写 socket。
        """
        self.ensure_started()
        q = queue.Queue(maxsize=500)

        def _on_event(event) -> None:
            loop = self._loop
            if loop is None:
                self._dropped += 1
                return
            try:
                loop.call_soon_threadsafe(self._push_frame, q, event)
            except RuntimeError:
                self._dropped += 1

        token = self.call(self._bus.subscribe, topic or "*", _on_event,
                          replay=max(0, int(replay or 0)), timeout=10.0)
        with self._lock:
            self._sse[id(q)] = (q, token)
        return q

    def _push_frame(self, q, event) -> None:
        try:
            q.put_nowait(_sse_frame(event))
        except queue.Full:
            self._dropped += 1

    def detach_sse(self, q) -> bool:
        """断开时精确退订；重复调用返回 False，不残留订阅。"""
        with self._lock:
            entry = self._sse.pop(id(q), None)
        if entry is None:
            return False
        token = entry[1]
        try:
            return bool(self.call(self._bus.unsubscribe, token, timeout=5.0))
        except Exception as _e:                              # noqa: BLE001
            _qnote(_e, "superagent-service:detach-sse")
            return False

    # ── 状态与关停 ─────────────────────────────────────────────
    def stats(self) -> dict:
        with self._lock:
            return {
                "started": self._runtime is not None and not self._closed,
                "sse_subscribers": len(self._sse),
                "frames_forwarded": self._frames,
                "dropped": self._dropped,
                "start_error": self._start_error,
            }

    def shutdown(self, timeout: float = 10.0) -> dict:
        """停掉运行时并回收 loop 线程；幂等。"""
        with self._lock:
            if self._closed:
                return {"closed": True, "was_started": self._runtime is not None}
            self._closed = True
            loop = self._loop
            pending = list(self._sse.values())
            self._sse.clear()
        for _q, token in pending:
            try:
                if loop is not None and self._bus is not None:
                    loop.call_soon_threadsafe(self._bus.unsubscribe, token)
            except Exception as _e:                          # noqa: BLE001
                _qnote(_e, "superagent-service:shutdown-detach")
        was_started = self._runtime is not None
        if loop is not None:
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception as _e:                          # noqa: BLE001
                _qnote(_e, "superagent-service:shutdown-stop")
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(max(0.1, float(timeout)))
        return {
            "closed": True,
            "was_started": was_started,
            "thread_alive": bool(thread is not None and thread.is_alive()),
        }


# ── 进程内单例 ─────────────────────────────────────────────────
_SERVICE = None
_SERVICE_LOCK = threading.Lock()


def get_service() -> SuperagentService:
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None:
            _SERVICE = SuperagentService()
        return _SERVICE


def set_service(service) -> None:
    """替换进程内单例（测试/宿主注入用）；不会关闭被替换的实例。"""
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = service


def reset_service():
    """移除并关停当前单例；返回被移除的实例（可能为 None）。"""
    global _SERVICE
    with _SERVICE_LOCK:
        service = _SERVICE
        _SERVICE = None
    if service is not None:
        service.shutdown()
    return service


def shutdown_service() -> dict:
    """服务退出时调用；没有实例时也安全。"""
    service = reset_service()
    if service is None:
        return {"closed": True, "was_started": False, "thread_alive": False}
    return {"closed": True, "was_started": True,
            "thread_alive": bool(service.stats().get("started"))}
