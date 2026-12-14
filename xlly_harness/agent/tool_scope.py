# -*- coding: utf-8 -*-
"""子 Agent 工具作用域：把「哪些工具能调」做成上下文约束（收编旧循环用）。

## 为什么需要

`agents/orchestrator.py` 长期有一份**自己的 ReAct 循环**（它自己发请求、自己执行
工具），于是同一件事有两套实现：主循环有的压缩/预算/超时/取消，子 Agent 没有。
把子 Agent 收回 `agent.loop.run_agent` 需要解决一个差异：子 Agent 要**工具白名单**
（专家团角色）与**深度禁调**（递归护栏），而主循环原本不支持。

本模块用 `contextvars` 提供作用域：绑定了就生效，没绑定就完全不管（默认行为不变）。

## 语义

  · `allowed=None`  → 不限制（与旧主循环一致）；
  · `allowed={...}`  → 只允许集合内的工具，其余返回可读拒绝（不崩、不静默）；
  · `banned={...}`   → 这些工具一律拒绝（深度护栏用）；
  · `forbidden={...}`→ 这些工具一律拒绝（旧 TOOL_LOCK 的角色名单用）。

`banned` 与 `forbidden` 都是"拒"，**分开只为拒绝原因说得对**：前者是"已到
递归深度上限、不许再派"，后者是"当前角色/口径无权调用"。两个合成一个集合
就会出现「无权调用 remember → 已到子 Agent 嵌套上限」这种误导性回执。
"""
from __future__ import annotations

import contextlib
import contextvars

_SCOPE = contextvars.ContextVar("xlly_tool_scope", default=None)


class ToolScope:
    """一组工具约束（不可变，可复用）。"""

    __slots__ = ("allowed", "banned", "forbidden")

    def __init__(self, allowed=None, banned=(), forbidden=()):
        self.allowed = None if allowed is None else frozenset(
            str(x) for x in allowed if str(x))
        self.banned = frozenset(str(x) for x in (banned or ()) if str(x))
        self.forbidden = frozenset(str(x) for x in (forbidden or ()) if str(x))

    def deny_reason(self, name: str) -> str:
        """返回拒绝原因；允许时返回空串。"""
        n = str(name or "")
        if n and n in self.banned:
            return ("[工具作用域] 已到子 Agent 嵌套上限，暂不能再派 %s。"
                    "请改用已有结果收尾，或把该步骤交回主 Agent。" % n)
        if (n and n in self.forbidden) or (self.allowed is not None
                                           and n not in self.allowed):
            return ("[工具作用域] 当前角色无权调用 %s。"
                    "请换一个被允许的做法，别原样重试。" % n)
        return ""

    def __repr__(self) -> str:
        a = "*" if self.allowed is None else ",".join(sorted(self.allowed)[:6])
        return "ToolScope(allowed=%s, banned=%d, forbidden=%d)" % (
            a, len(self.banned), len(self.forbidden))


def active():
    """当前绑定的作用域；没有绑定返回 None（= 不限制）。"""
    return _SCOPE.get()


@contextlib.contextmanager
def bind(scope):
    """在 with 块内生效；退出恢复上一个（含无绑定）。"""
    token = _SCOPE.set(scope if isinstance(scope, ToolScope) else None)
    try:
        yield scope
    finally:
        _SCOPE.reset(token)


def deny_reason(name: str) -> str:
    """给执行层用的一行封装：无作用域/被允许 → 空串。"""
    s = _SCOPE.get()
    if s is None:
        return ""
    try:
        return s.deny_reason(name)
    except Exception:                                            # noqa: BLE001
        return ""
