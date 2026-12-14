# -*- coding: utf-8 -*-
"""事件总线的同步安全发布（从 ``event_bus.py`` 拆出）。

为什么单独成件
--------------
``publish_sync`` 的四种上下文分派（当前循环内 / 跨线程 / 循环未启动 /
循环已停止）与总线其余逻辑没有共享状态机，拆开后主文件行数可继续受控，
也让「三态发布」可以被单独阅读与测试。

约定：本函数是 ``EventBus.publish_sync`` 的唯一实现，调用方仍只看到方法；
它读写总线实例的私有成员（``_closed/_loop/_pending``）并调用
``_note_deferred_drop()``（调用方已持 ``_pending_lock``），因为两者同属
``core`` 包且语义上不可分割。

``_running_loop()`` 也只在本文件保留一份：它服务的是「当前线程有没有运行中的
循环」这一**线程/循环边界**判断，与 ``publish_sync`` 的四态分派同属一层。
``event_bus.py`` 直接从本模块导入，不再自带第二份同名实现（两套实现会随
``asyncio`` 版本或异常处理改动而悄悄漂移）。
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional


def _running_loop() -> Optional[asyncio.AbstractEventLoop]:
    """取当前运行中的事件循环；没有则返回 None（不隐式创建）。"""
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def publish_sync(bus: Any, ev: Any) -> bool:
    """**同步安全**的发布入口：任意线程、任意上下文都可调用。

    投递路径按上下文自动选择：

    1. 在总线所属事件循环线程内（或总线尚未绑定循环且当前有循环）：
       等价于 ``publish_nowait``，立即入队；
    2. 在其它线程且总线循环正在运行：``loop.call_soon_threadsafe`` 转投；
    3. 循环尚未启动：进入有界待投递缓冲（``max_inbound`` 条），
       由 ``start()`` / 首次发布时灌入；
    4. 循环已停止或缓冲已满：返回 False，同时计入
       ``deferred_dropped_total``（累计）与 ``deferred_dropped_since_start``
       （本轮）。

    返回 True 的两种含义：本线程内已入队；或跨线程已交给循环（最终仍可能
    因背压被丢弃，丢弃照样会走丢弃账本与 ``BusDropEvent``）。
    """
    if bus._closed:
        raise RuntimeError("EventBus 已关闭，不能继续发布")
    running = _running_loop()
    if running is not None and (bus._loop is None or running is bus._loop):
        return bus.publish_nowait(ev)

    target = bus._loop
    if target is not None and target.is_running():
        try:
            target.call_soon_threadsafe(bus.publish_nowait, ev)
        except RuntimeError:                       # 循环刚好关闭
            with bus._pending_lock:
                bus._note_deferred_drop()
            return False
        return True

    # 循环还没启动：先缓存；循环已经停止：无法投递
    if target is not None:
        with bus._pending_lock:
            bus._note_deferred_drop()
        return False
    with bus._pending_lock:
        if len(bus._pending) >= bus._max_inbound:
            bus._note_deferred_drop()
            return False
        bus._pending.append(ev)
    return True
