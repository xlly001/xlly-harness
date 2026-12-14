# -*- coding: utf-8 -*-
"""`search_sessions` 工具：跨会话按关键词找以前聊过的片段（只读）。"""
from __future__ import annotations

from .registry import tool
from ..storage import session_search as _ss


@tool("search_sessions",
      "跨会话检索历史聊天正文：按字面关键词（空格/逗号分隔多词）返回"
      "「工作区/会话 · 角色 · 时间 · 正文（结论优先）+ 前后各 1 条上下文」。"
      "只读、限量（默认 5 条、近 days 天）；坏会话文件跳过不崩。"
      "注意这是关键词检索，不是语义搜索（语义召回用 memory 检索）。",
      {"query": {"type": "string"},
       "limit": {"type": "integer"},
       "days": {"type": "integer"}},
      ["query"])
def _search_sessions_tool(query="", limit=5, days=0):
    try:
        return _ss.search(query, limit=limit, days=days)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 会话检索失败：%s: %s" % (type(e).__name__, e)
