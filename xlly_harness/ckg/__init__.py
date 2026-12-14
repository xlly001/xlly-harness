# -*- coding: utf-8 -*-
"""CKG —— 项目代码本地向量检索（Code Knowledge Graph）。

一句话定位：把源码切成语义块存进**本机** sqlite 向量库，需要时按语义找回
相关代码片段。**源码不出本机**是硬约束：建库与检索全程强制本地嵌入
（见 llm/embeddings.set_local_only），任何情况下都不会把代码发到云端。

公开 API（其他模块只该用这四个，别直接 import 子模块）::

    from xlly_harness.ckg import build, query, clear, status

    build(root=".", name="default", force=False, progress=None) -> dict
    query(text, name="default", top_k=None, max_chars=None)     -> dict
    clear(name="default")                                       -> dict
    status(name="default")                                      -> dict

四个函数都**不抛异常**：CKG 是辅助能力，坏了也不能拖垮 agent / CLI。
子模块分工：chunker（切块）/ store（清单与作用域）/ build（建库）/ query（检索）。
"""
from .build import build
from .query import format_hits, query
from .store import (clear, clear_scope, manifest_path, safe_name, scope_of,
                    stats, status)

__all__ = [
    "build", "query", "clear", "status",
    # 下面几个是给工具层/CLI/自动注入用的辅助函数，不属于核心 API
    "format_hits", "manifest_path", "safe_name", "scope_of",
    # store 里的 helper 别名（clear_scope == clear，stats == status）
    "clear_scope", "stats",
]
