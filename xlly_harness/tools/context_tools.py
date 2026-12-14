"""上下文管理：查看、裁剪、截取、删除消息。"""

import os
from .registry import tool


def _load_current():
    """读当前会话 history。"""
    from ..state import STATE
    from ..storage import sessions
    h = sessions.load() or []
    return h, STATE.get("session", "main"), STATE.get("workspace", "default")


def _save_current(h):
    from ..storage import sessions
    sessions.save(h)


def _summarize_msg(m, max_len=50):
    role = m.get("role", "?")
    content = m.get("content", "")
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict):
                if b.get("type") == "text":
                    parts.append(b.get("text", ""))
                elif b.get("type") == "image_url":
                    parts.append("[图]")
        content = " ".join(parts)
    content = str(content).replace("\n", " ").strip()
    # [2026-09-29] max_len=None 表示不截断（用户要求看完整内容）
    if max_len and len(content) > max_len:
        content = content[:max_len - 3] + "..."
    return role, content


@tool("context_list",
      "列出当前会话的所有上下文消息，带编号。"
      "用于查看上下文里有什么，方便后续裁剪或删除。"
      "full=true 时不截断，逐条输出完整内容。",
      {"limit": {"type": "integer", "description": "最多显示多少条，默认 50"},
       "full": {"type": "boolean",
                "description": "是否输出完整内容（不截断），默认 false"}},
      [])
def _context_list(limit=50, full=False):
    h, session, ws = _load_current()
    if not h:
        return "(上下文为空)"
    n = len(h)
    # [2026-10-01 fix] 原来自己数 content 长度：漏掉 tool_calls 的参数
    # （实测少算 27%），跟 context_status 对不上账。统一走 total_chars。
    try:
        from ..agent.context import total_chars as _total_chars
        chars = _total_chars(h)
    except Exception:
        chars = sum(len(str(m.get("content", ""))) for m in h)
    out = [f"会话 {ws}/{session} · 共 {n} 条"]
    _ml = None if full else 50
    for i, m in enumerate(h):
        role, preview = _summarize_msg(m, max_len=_ml)
        marker = " [system]" if role == "system" else ""
        out.append(f"  [{i:>3}] {role:<10}{marker} {preview}")
    out.append(f"  -- 合计 {chars} 字符（口径同 context_status）")
    if not full and n > limit:
        return "\n".join(out[:limit // 2] + ["  ..."] + out[-limit // 2:])
    return "\n".join(out)


@tool("context_trim",
      "只保留最近 N 条消息，其余删除。系统提示永远保留。",
      {"keep": {"type": "integer", "description": "保留最近几条（不含系统提示）"}},
      ["keep"])
def _context_trim(keep):
    if keep < 0:
        return "[错误] keep 不能是负数"
    h, _, _ = _load_current()
    if not h:
        return "(上下文为空)"
    sys_msgs = [m for m in h if m.get("role") == "system"]
    others = [m for m in h if m.get("role") != "system"]
    if len(others) <= keep:
        return f"当前只有 {len(others)} 条非系统消息，无需裁剪"
    new_h = sys_msgs + others[-keep:]
    _save_current(new_h)
    return f"[ok] 已裁剪：{len(h)} -> {len(new_h)} 条（保留最近 {keep} 条）"


@tool("context_drop",
      "删除指定编号的消息。编号来自 context_list。"
      "支持 '3' 单条，或 '2-5' 范围，或 '2,5,7' 离散。系统提示不可删。",
      {"index": {"type": "string", "description": "编号，如 '3' 或 '2-5' 或 '2,5,7'"}},
      ["index"])
def _context_drop(index):
    h, _, _ = _load_current()
    if not h:
        return "(上下文为空)"
    # 解析编号
    targets = set()
    for part in str(index).split(","):
        part = part.strip()
        if "-" in part:
            try:
                a, b = part.split("-")
                targets.update(range(int(a), int(b) + 1))
            except Exception:
                return f"[错误] 无效范围：{part}"
        elif part.isdigit():
            targets.add(int(part))
        else:
            return f"[错误] 无效编号：{part}"
    # 保护 system
    protected = {i for i, m in enumerate(h) if m.get("role") == "system"}
    targets -= protected
    if not targets:
        return "[错误] 没有可删除的消息（system 不可删）"
    new_h = [m for i, m in enumerate(h) if i not in targets]
    _save_current(new_h)
    return f"[ok] 已删除 {len(targets)} 条：{sorted(targets)}"


@tool("context_keep",
      "截取指定范围，保留 [start, end] 之间的消息。"
      "用于只保留某一段对话。",
      {"start": {"type": "integer"}, "end": {"type": "integer"}},
      ["start", "end"])
def _context_keep(start, end):
    h, _, _ = _load_current()
    if not h:
        return "(上下文为空)"
    if start < 0 or end >= len(h) or start > end:
        return f"[错误] 范围无效（共 {len(h)} 条）"
    sys_msgs = [m for m in h if m.get("role") == "system"]
    kept = h[start:end + 1]
    new_h = sys_msgs + [m for m in kept if m.get("role") != "system"]
    _save_current(new_h)
    return f"[ok] 已截取 [{start}, {end}]：{len(h)} -> {len(new_h)} 条"


@tool("context_status",
      "查看上下文占用：消息数、字符数、估算 token、百分比。",
      {}, [])
def _context_status():
    h, session, ws = _load_current()
    n_user = n_assistant = n_tool = n_system = 0
    for m in h:
        role = m.get("role", "?")
        if role == "user":
            n_user += 1
        elif role == "assistant":
            n_assistant += 1
        elif role == "tool":
            n_tool += 1
        elif role == "system":
            n_system += 1
    # [2026-10-01 fix] 原来这里自己数 content 长度：既不包含 tool_calls 的
    # 参数（本机实测漏掉 27% 的字符），分母又只用 history，没算 system prompt
    # 与工具 schema 的固定开销（实测 82,462 字符）。结果同一时刻
    # context_status 显示 64%、context.usage 显示 130%，用户看不到真实占用。
    # 统一走 agent.context.usage()，口径只此一处。
    try:
        from ..agent.context import usage as _usage
        u = _usage(h)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "context_tools:context_status")
        u = None
    if not u:
        return (f"会话 {ws}/{session}\n"
                f"  消息：{len(h)} 条\n"
                f"  [!!] 占用统计不可用（context.usage 调用失败）")
    return (
        f"会话 {ws}/{session}\n"
        f"  消息：{len(h)} 条（user {n_user} / assistant {n_assistant} / "
        f"tool {n_tool} / system {n_system}）\n"
        f"  对话：{u['chars']} 字符\n"
        f"  固定开销：{u['fixed_chars']} 字符"
        f"（提示词 {u['fixed_prompt_chars']} + 工具 {u['fixed_tools_chars']}）\n"
        f"  合计：{u['chars'] + u['fixed_chars']} / {u['limit']} 字符"
        f"（{u['ratio']}%）\n"
        # 分母是「固定开销之外的可用余量」，不是总预算 —— 别再用 history_ratio
        f"  对话占可用余量：{u.get('headroom_ratio', u['history_ratio'])}%"
        f"（对话 {u['chars']} / 可用 {u['headroom']} 字符）\n"
        f"  估算：{u['tokens']} token"
    )


# [2026-09-28 fix] 补回 CORE_TOOLS 声明但缺失注册的 context_clean / context_compress。
# 两者是对 agent/context.py 中 clean() / compress() 的薄封装：
# 原实现随打包缺失（registry.py 名单有名字、无任何 @tool 注册点），现按
# 调用方约定（loop.py 注释、context.py report 文案）重建，风格对齐本模块。
@tool("context_clean",
      "免费清理上下文冗余：折叠超长工具输出、去重重复结果、删空消息、清历史思考内容。"
      "不调模型、零成本，优先于 context_compress 使用。",
      {"protect_recent": {"type": "integer",
                          "description": "保护最近 N 条不被清理，不传用默认 12"}},
      [])
def _context_clean(protect_recent=0):
    from ..agent import context as ctx
    h, _, _ = _load_current()
    if not h:
        return "(上下文为空)"
    stats = ctx.clean(h, protect_recent=protect_recent or None)
    if not stats.get("changed"):
        return "[ok] 没发现明显冗余，无需清理"
    _save_current(h)
    _cached = int(stats.get("cached") or 0)
    _extra = ("，原文已缓存 %d 条（context_cache get 可取回）" % _cached
              if _cached else "")
    return (f"[ok] 已清理：折叠 {stats['folded']} 条超长、"
            f"删空 {stats['removed']} 条、"
            f"清历史思考 {stats['stale_reasoning']} 字符，"
            f"{stats['before']} -> {stats['after']} 字符"
            f"（省约 {stats['saved_tokens']} token）{_extra}")


@tool("context_compress",
      "压缩当前对话上下文（**没有级别概念**）：先做免费规则压缩"
      "（折叠超长工具输出、压旧工具结果，正文仍可按 `完整输出：<路径>` 取回），"
      "不够再调模型摘要（有冷却，避免重复烧钱）。不确定要不要压就先看占用。",
      {"deep": {"type": "boolean",
                "description": "true = 明确要求走模型摘要（不犹豫）；默认 false"}},
      ["deep"])
def _context_compress(deep=False):
    from ..agent import context as ctx
    h, _, _ = _load_current()
    if not h:
        return "(上下文为空)"
    # [2026-10-16 改·砍掉治理] 原来要传 level（1/2/3）并绕过 CONTEXT_MAX_LEVEL 封顶；
    # 现在只有一个动作：压缩。`deep=True` 表示"明确要求也走模型摘要"。
    res = ctx.compress(h, force=bool(deep))
    if not res.get("changed"):
        return f"[ok] 占用 {res.get('ratio_before')}%，无需压缩"
    _save_current(h)
    extra = f"，注意：{res['skipped_deep']}" if res.get("skipped_deep") else ""
    _cached = (int((res.get("clean") or {}).get("cached") or 0)
               + int((res.get("squeeze") or {}).get("cached") or 0))
    _cnote = ("，原文已缓存 %d 条（context_cache get 可取回）" % _cached
              if _cached else "")
    return (f"[ok] 压缩完成："
            f"{res['before']} -> {res['after']} 字符"
            f"（{res['ratio_before']}% -> {res['ratio_after']}%），"
            f"省约 {res['saved_tokens']} token{_cnote}{extra}")


@tool("context_layers",
      "查看上下文三层预算：fixed（提示词 + 工具 schema）/ working（对话）/"
      "retrieval（内容寻址缓存引用）。给出占用率与处理建议。"
      "默认 WORKING_BUDGET_RATIO=1.0 时与旧「可用余量」口径一致。",
      {}, [])
def _context_layers():
    from ..agent import context as ctx
    h, session, ws = _load_current()
    try:
        d = ctx.layers(h)
    except Exception as e:                                   # noqa: BLE001
        return "[异常] context_layers: %s: %s" % (type(e).__name__, e)
    b = d["budget"]
    lines = ["[ok] 会话 %s/%s 的分层预算" % (ws, session),
             "  fixed      %d 字符（system + 工具 schema，压缩动不了）" % b["fixed"],
             "  working    %d / %d 字符（%s%%）"
             % (d["working_used"], b["working"], d["working_pct"]),
             "  reserve    %d 字符（留给输出/检索）" % b["reserve"],
             "  retrieval  %d 条缓存引用（预算 %s）"
             % (d["cache_refs"], b["retrieval_budget"] or "不强制"),
             "  总预算     %d 字符（working_ratio=%.2f）"
             % (b["total"], b["working_ratio"])]
    if d["working_pct"] >= 85:
        lines.append("建议：working 已接近上限，先 context_clean 再 context_compress。")
    elif d["working_pct"] >= 65:
        lines.append("建议：可先跑 context_clean（免费），不够再 context_compress。")
    if d["cache_refs"]:
        lines.append("提示：被折叠/摘要的原文可用 context_cache get 取回（stats 看容量）。")
    return "\n".join(lines)
