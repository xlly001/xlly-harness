# -*- coding: utf-8 -*-
"""回合上下文（Runtime v2 · G1）：让并发回合互不污染。

## 为什么需要

进程级 `state.STATE` 是全局字典：两个并发回合会互相改写 `session` / `workspace` /
`cwd`（Runtime v2 的 P0-1）。旧代码在 `server/routes_chat._run_turn_inner` 里直接写
`STATE[...]`，于是 B 回合开场就把 A 回合的 cwd 换掉，A 的 shell 工具随即跑错目录。

## 设计（兼容优先）

用 `contextvars` 保存**本回合**的上下文；对外只暴露与 STATE 同名的键读写门面：

  · **有 TurnContext 绑定** → 读写落在本回合自己的 ContextVar 里，线程/协程各自独立；
  · **没有绑定**（老调用路径、单测、脚本） → 原样读写全局 `STATE`，行为逐字节不变。

`get()` 在绑定了上下文但该字段为空时**回落到全局 STATE**，这样部分字段的上下文
（比如只绑了 cwd）也不会把其它键读成空。

## 不做什么

不试图在一次改动里搬走所有 STATE 使用者（那会变成大面积重构）。先把「回合级
可变字段」收进上下文：`session` / `workspace` / `cwd` / `turn_id` / `trace_id`。
"""
from __future__ import annotations

import contextlib
import contextvars
import uuid

from . import state as _state

_CTX = contextvars.ContextVar("xlly_turn_context", default=None)

#: 回合级字段（只有这些走上下文；其它键仍以全局 STATE 为准）
#: [2026-11-08] 新增 goal_auto：goal 回合标记，供权限裁决区分
#: "默认自动继续"与"普通对话逐条审批"。空值回落 STATE，老路径行为不变。
FIELDS = ("turn_id", "session", "workspace", "cwd", "trace_id", "goal_auto")


class TurnContext:
    """一个回合的上下文（不可变字段 + 可写的前几个字段）。"""

    __slots__ = ("turn_id", "session", "workspace", "cwd", "trace_id",
                 "goal_auto")

    def __init__(self, turn_id: str = "", session: str = "",
                 workspace: str = "", cwd: str = "", trace_id: str = "",
                 goal_auto: str = ""):
        self.turn_id = str(turn_id or "")
        self.session = str(session or "")
        self.workspace = str(workspace or "")
        self.cwd = str(cwd or "")
        self.trace_id = str(trace_id or "")
        self.goal_auto = str(goal_auto or "")

    def snapshot(self) -> dict:
        return {k: getattr(self, k) for k in FIELDS}

    def __repr__(self) -> str:
        return "TurnContext(%s)" % ", ".join(
            "%s=%r" % (k, getattr(self, k)) for k in FIELDS if getattr(self, k))


def new(turn_id: str = "", session: str = "", workspace: str = "",
        cwd: str = "", trace_id: str = "",
        goal_auto: str = "") -> TurnContext:
    """造一个上下文；turn_id 为空时自动生成（便于日志串起来）。"""
    return TurnContext(turn_id=turn_id or ("turn-" + uuid.uuid4().hex[:8]),
                       session=session, workspace=workspace, cwd=cwd,
                       trace_id=trace_id, goal_auto=goal_auto)


def current():
    """当前绑定的上下文；没有绑定返回 None（= 走旧全局路径）。"""
    return _CTX.get()


def active() -> bool:
    return _CTX.get() is not None


@contextlib.contextmanager
def bind(ctx: TurnContext):
    """在 with 块内把 ctx 设为当前回合；退出时恢复上一个（含无绑定的情况）。"""
    if not isinstance(ctx, TurnContext):
        ctx = new()
    token = _CTX.set(ctx)
    try:
        yield ctx
    finally:
        _CTX.reset(token)


def get(key: str, default=None):
    """读回合级字段：有上下文读上下文（空值回落 STATE），没有就读 STATE。"""
    ctx = _CTX.get()
    if ctx is not None and key in FIELDS:
        v = getattr(ctx, key, "")
        if v not in ("", None):
            return v
    return _state.STATE.get(key, default)


def set(key: str, value):                                  # noqa: A001
    """写回合级字段：有上下文写上下文（不污染全局），没有就写 STATE。"""
    ctx = _CTX.get()
    if ctx is not None and key in FIELDS:
        setattr(ctx, key, "" if value is None else str(value))
        return value
    _state.STATE[key] = value
    return value


def snapshot() -> dict:
    """当前回合可见值的快照（无上下文时就是 STATE 里这几项的副本）。"""
    out = {}
    ctx = _CTX.get()
    for k in FIELDS:
        if ctx is not None and getattr(ctx, k, "") not in ("", None):
            out[k] = getattr(ctx, k)
        else:
            out[k] = _state.STATE.get(k, "")
    return out
