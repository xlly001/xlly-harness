# -*- coding: utf-8 -*-
"""Superagent 运行时错误族（从 ``core.superagent_runtime`` 拆分而出）。

拆分原因：``ToolCatalog`` 与运行时本体必须共享同一套异常基类；把错误族单独
成模块后，``superagent_tool_catalog`` 只依赖本模块，不必反向 import 运行时，
避免形成 import 环。

公共 API 不变：``core.superagent_runtime`` 仍原样重导出这些名字，
``from xlly_harness.core.superagent_runtime import ToolCatalogError`` 等写法照旧。
"""
from __future__ import annotations


class SuperagentError(RuntimeError):
    """运行时统一基类：所有失败都带可读原因，不静默。"""


class RuntimeDisabledError(SuperagentError):
    """模式开关关闭时拒绝受理新的编排请求。"""


class ToolCatalogError(SuperagentError):
    """工具注册表不可用 / 工具名无法解析。"""


class ApprovalDenied(SuperagentError):
    """HITL 审批被拒绝；由 DAG 记为节点失败，下游自动跳过。"""


class AgentEntryError(SuperagentError):
    """唯一入口 ``run_agent`` 无法解析。"""
