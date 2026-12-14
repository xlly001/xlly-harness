# -*- coding: utf-8 -*-
"""Superagent 审批策略（从 ``core.superagent_runtime`` 拆分而出）。

职责边界：只做「裁决 -> allow/confirm」适配与异步超时包装，等待人工确认的
逻辑仍由 ``Session`` 负责。任何异常 / 超时 / 非法返回值一律 fail-closed。

公共 API 不变：``core.superagent_runtime`` 仍重导出 ``ApprovalPolicy``。
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional


class ApprovalPolicy:
    """只做「裁决 -> allow/confirm」适配，等待逻辑交给 Session。

    ``decider`` 可注入（测试用）；缺省走 ``safety.permission.decide``。
    任何异常 / 超时 / 非法返回值都**按最严处理**（confirm），不允许静默放行。
    """

    def __init__(self, decider: Optional[Callable[[str, dict], Any]] = None):
        self._decider = decider

    @staticmethod
    def _real_decider(tool: str, args: dict) -> Any:
        from ..safety import permission as _perm
        return _perm.decide(tool, args)

    def decide(self, tool: str, args: Optional[dict] = None) -> dict:
        fn = self._decider or self._real_decider
        try:
            raw = fn(str(tool or ""), dict(args or {}))
        except Exception as exc:                     # noqa: BLE001
            return {
                "action": "confirm",
                "risk": "unknown",
                "reason": "审批链路异常，按最严处理：%s: %s"
                          % (type(exc).__name__, exc),
                "source": "fail-closed",
            }
        if not isinstance(raw, dict):
            return {
                "action": "confirm",
                "risk": "unknown",
                "reason": "审批链路返回非 dict（%r），按最严处理"
                          % type(raw).__name__,
                "source": "fail-closed",
            }
        action = str(raw.get("action") or "").strip().lower()
        if action not in ("allow", "confirm"):
            return {
                "action": "confirm",
                "risk": str(raw.get("risk") or "unknown"),
                "reason": "审批链路返回未知 action=%r，按最严处理" % action,
                "source": "fail-closed",
            }
        return {
            "action": action,
            "risk": str(raw.get("risk") or ""),
            "dev": bool(raw.get("dev")),
            "reason": str(raw.get("reason") or ""),
            "source": str(raw.get("source") or "safety.permission"),
        }

    async def adecide(self, tool: str, args: Optional[dict] = None,
                      timeout: float = 3.0) -> dict:
        """裁决可能触发语义复核（网络），放线程池并加硬超时，绝不卡事件循环。"""
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.decide, tool, args),
                timeout=max(0.05, float(timeout)))
        except asyncio.TimeoutError:
            return {
                "action": "confirm",
                "risk": "unknown",
                "reason": "审批裁决超时（%.1fs），按最严处理" % float(timeout),
                "source": "fail-closed",
            }
