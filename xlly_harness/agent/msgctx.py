# -*- coding: utf-8 -*-
"""[2026-10-27 第二十八刀] Agent 消息卫生：工具对配对 / 私有字段剥离（A2）。

从 `agent/loop.py` 整段下沉，**逐字未改**：
  · `_content_len`（str / 块列表的字符计数；当前无调用者，保留备用）；
  · `_sanitize_tool_pairs`（assistant.tool_calls ↔ tool 结果双向配对清理，
    含悬空调用与孤儿 tool 消息两条历史修复）；
  · `_clean_messages`（剥掉 `_` 私有字段、content 归一为字符串、
    tool_calls.arguments 保证合法 JSON）。

纯函数，只依赖标准库（`json` 在函数体内延迟导入），不 import 任何内核模块。
`agent/loop.py` 反向导入并保留同名重导出；`_stream_with_hook` 仍在 loop.py，
它对本模块两个函数的调用经模块全局解析，行为不变。
"""
from __future__ import annotations


def _content_len(c):
    """content 可能是 str 或 list of blocks。

    ⚠️ [2026-10-13 审计] **全仓无调用者**（`agent/loop.py` 内没有，tests/ 也没有）。
    保留是因为它写对了一件容易写错的事（块列表里的图片按 1000 字符计），
    将来要按内容长度做判断时直接用；**但在接上调用点之前，不要以为它在生效**。
    """
    if isinstance(c, str):
        return len(c)
    if isinstance(c, list):
        n = 0
        for b in c:
            if isinstance(b, dict):
                t = b.get("text", "")
                if isinstance(t, str):
                    n += len(t)
                # 图片按 1000 字符算
                if b.get("type") == "image_url":
                    n += 1000
        return n
    return 0


def _sanitize_tool_pairs(history):
    """双向清理：
    1) assistant.tool_calls 后面缺 tool 结果 → 剥掉 tool_calls
    2) tool 消息前面缺对应 tool_calls → 丢弃该 tool 消息
    3) 结尾有悬空 tool_calls → 剥掉
    """
    if not isinstance(history, list):
        return history
    out = []
    pending = set()
    for m in history:
        if not isinstance(m, dict):
            out.append(m); continue
        role = m.get("role")
        if role == "assistant":
            out.append(m)
            pending = {tc.get("id") for tc in (m.get("tool_calls") or [])
                       if isinstance(tc, dict) and tc.get("id")}
        elif role == "tool":
            tid = m.get("tool_call_id")
            if tid in pending:
                out.append(m)
                pending.discard(tid)
            # 否则丢弃孤儿 tool 消息
        else:
            # user/system 打断：先剥掉前面未配对的 tool_calls
            if pending:
                for k in range(len(out) - 1, -1, -1):
                    if (isinstance(out[k], dict) and out[k].get("role") == "assistant"
                            and out[k].get("tool_calls")):
                        out[k].pop("tool_calls", None)
                        if not out[k].get("content"):
                            out[k]["content"] = "(此前工具调用中断)"
                        break
                # [2026-10-15 修·实跑发现] 光剥 assistant 的 tool_calls 还不够：
                # 这批里**已经配对上的** tool 消息已经 append 进 out 了，剥掉
                # tool_calls 之后它们就成了**孤儿 tool 消息**（上游会 400）。
                while (out and isinstance(out[-1], dict)
                       and out[-1].get("role") == "tool"):
                    out.pop()
                pending = set()
            out.append(m)
    # 结尾有悬空
    if pending:
        for k in range(len(out) - 1, -1, -1):
            if (isinstance(out[k], dict) and out[k].get("role") == "assistant"
                    and out[k].get("tool_calls")):
                out[k].pop("tool_calls", None)
                if not out[k].get("content"):
                    out[k]["content"] = "(此前工具调用中断)"
                break
        # [2026-10-15 修·实跑发现] 同上面 user/system 分支：剥掉 tool_calls 之后，
        # 已经 append 的 tool 消息会变成孤儿（上游 400）——一并撤掉末尾连续段。
        while (out and isinstance(out[-1], dict)
               and out[-1].get("role") == "tool"):
            out.pop()
    return out


def _clean_messages(history):
    """剥掉所有 xlly 内部私有字段（_ 开头），保证 content 是字符串，
    tool_calls 的 arguments 是合法 JSON。DeepSeek 服务端对这些敏感。"""
    if not isinstance(history, list):
        return history
    out = []
    for m in history:
        if not isinstance(m, dict):
            continue
        clean = {}
        for k, v in m.items():
            if k.startswith("_"):
                continue
            clean[k] = v
        # content 统一转字符串
        c = clean.get("content")
        if isinstance(c, list):
            clean["content"] = " ".join(
                str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in c)
        elif c is None:
            clean["content"] = ""
        elif not isinstance(c, str):
            clean["content"] = str(c)
        # tool_calls 里的 arguments 保证是合法 JSON 字符串
        tcs = clean.get("tool_calls")
        if isinstance(tcs, list):
            import json as _j
            fixed = []
            for tc in tcs:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                args = fn.get("arguments")
                if not isinstance(args, str):
                    try:
                        args = _j.dumps(args or {}, ensure_ascii=False)
                    except Exception:
                        args = "{}"
                else:
                    try:
                        _j.loads(args)
                    except Exception:
                        args = "{}"
                fixed.append({
                    "id": tc.get("id", ""),
                    "type": tc.get("type", "function"),
                    "function": {"name": fn.get("name", ""), "arguments": args},
                })
            clean["tool_calls"] = fixed
        out.append(clean)
    return out
