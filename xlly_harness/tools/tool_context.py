"""工具上下文自省：看看挂在模型上下文里的工具 schema 到底占了多少。

当工具越解锁越多时，工具定义会挤占上下文预算。这组工具用来：
- 统计当前工具上下文的字符数 / 估算 token 数 / 占上下文比例
- 找出最占空间的工具（哪些该精简描述）
- 查看单个工具的完整 schema
- 一键把不常用的已解锁工具锁回去，回收上下文
"""
import json
from . import registry as R
from .registry import tool


# 粗略 token 估算：中日韩字符约 1 字 = 1 token，其余约 4 字符 = 1 token。
def _est_tokens(text):
    if not text:
        return 0
    cjk = 0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" \
                or "\uff00" <= ch <= "\uffef":
            cjk += 1
    other = len(text) - cjk
    return int(cjk + other / 4)


def _schema_str(t):
    return json.dumps(t, ensure_ascii=False)


def _snapshot():
    """加载解锁状态后返回 (active_names, unlocked_set, core_set)。
    注意：_load_unlocked 会重新赋值模块级 _UNLOCKED，必须加载后再引用。"""
    R._load_unlocked()
    return (R.CORE_TOOLS | R._UNLOCKED), set(R._UNLOCKED), set(R.CORE_TOOLS)


def _collect(active_only=True):
    active, unlocked, core = _snapshot()
    out = []
    for t in R.TOOLS:
        fn = t["function"]
        name = fn["name"]
        if active_only and name not in active:
            continue
        s = _schema_str(t)
        out.append({
            "name": name,
            "chars": len(s),
            "tokens": _est_tokens(s),
            "core": name in core,
            "unlocked": name in unlocked,
            "desc_len": len(fn.get("description") or ""),
        })
    return out, unlocked, core


def _limit():
    """对话历史的字符预算：与治理、状态栏、`/params` 同源。

    [2026-10-31] 预算已改为「按模型窗口推导」（`context.budget_chars()`），
    这里再读常量会显示一个和实际治理不一致的数字。
    """
    try:
        from ..agent import context as _ctx
        return int(_ctx.budget_chars())
    except Exception:                                   # noqa: BLE001
        from .. import config
        return getattr(config, "MAX_CONTEXT_CHARS", 60000)


def _window():
    """模型上下文窗口（token）。

    口径：MAX_CONTEXT_CHARS 是「对话历史的字符预算」，工具 schema 的
    token 不从这个池子里扣。工具占多少上下文，分母该是模型窗口。
    [2026-09-29 fix] 原来拿 MAX_CONTEXT_CHARS 当分母，算出 85% 的吓人
    数字；按窗口 1048576 算其实约 5%。
    """
    from .. import config
    w = int(getattr(config, "CONTEXT_WINDOW", 0) or 0)
    return w if w > 0 else 1000000


@tool("tool_context_stats",
      "查看当前工具上下文的占用概况：核心/已解锁工具数量、schema 总字符数、"
      "估算 token 数、占上下文预算的比例。工具解锁太多导致上下文紧张时用它评估。",
      {}, [])
def _stats():
    items, unlocked, core = _collect(active_only=True)
    total_chars = sum(i["chars"] for i in items)
    total_tokens = sum(i["tokens"] for i in items)
    limit = _limit()
    window = _window()
    # [2026-09-29 fix] 分母改成模型窗口，不再用对话历史字符预算
    pct = (total_tokens / window * 100) if window else 0
    all_n = len(R.list_all_names())

    lines = [
        "## 工具上下文占用",
        "",
        f"- 核心工具：{len(core)} 个（常驻）",
        f"- 已解锁：{len(unlocked)} 个",
        f"- 当前挂载：{len(items)} 个 / 全部注册 {all_n} 个",
        f"- schema 总字符：{total_chars}",
        f"- 估算 token：约 {total_tokens}",
        f"- 模型窗口：{window} token，工具约占 {pct:.1f}%",
        f"- 参考：对话历史预算 {limit} 字符（工具 schema 不占这个池子）",
    ]
    if items:
        avg = total_chars // len(items)
        lines.append(f"- 平均每个工具：{avg} 字符 / 约 {_est_tokens('x' * avg)} token")
    if pct > 10:
        lines.append("")
        lines.append("[!!] 工具定义占比偏高，建议用 tool_context_trim 锁回不常用的工具。")
    elif not unlocked:
        lines.append("")
        lines.append("[ok] 当前只挂核心工具，上下文很省。")
    return "\n".join(lines)


@tool("tool_context_top",
      "工具上下文：列出最占上下文的工具（按 schema 字符数排序）。"
      "用来找出描述过长、可以精简的工具。",
      {"limit": {"type": "integer",
                 "description": "显示前几个，默认 10"}}, [])
def _top(limit=10):
    try:
        limit = int(limit)
    except Exception:
        limit = 10
    items, _, _ = _collect(active_only=True)
    items.sort(key=lambda x: -x["chars"])
    if not items:
        return "(当前没有工具)"
    total = sum(i["chars"] for i in items)
    lines = [f"最占空间的 {min(limit, len(items))} 个工具（共 {total} 字符）：", ""]
    for i in items[:limit]:
        tag = "核心" if i["core"] else "解锁"
        share = i["chars"] / total * 100
        lines.append(f"- {i['name']} [{tag}] {i['chars']} 字符"
                     f"（约 {i['tokens']} token，占 {share:.1f}%）"
                     f" 描述 {i['desc_len']} 字")
    return "\n".join(lines)


@tool("tool_schema",
      "工具上下文：查看某个工具的完整 schema（描述 + 参数定义）。"
      "想确认一个工具的入参格式，或想评估它是否值得解锁时用。",
      {"name": {"type": "string", "description": "工具名"}}, ["name"])
def _schema(name):
    for t in R.TOOLS:
        if t["function"]["name"] == name:
            s = _schema_str(t)
            return (f"## {name}\n\n"
                    f"字符数：{len(s)}，估算 token：约 {_est_tokens(s)}\n\n"
                    f"{json.dumps(t['function'], ensure_ascii=False, indent=2)}")
    return f"[!!] 未找到工具：{name}"


@tool("tool_context_trim",
      "工具上下文：把已解锁但不在保留名单里的工具锁回去，回收上下文空间。"
      "参数 keep 用逗号分隔想保留解锁的工具名（可空 = 全部锁回核心）。"
      "参数 dry_run=true 只预览不执行。",
      {"keep": {"type": "string",
                "description": "要保留解锁的工具名，逗号分隔"},
       "dry_run": {"type": "boolean",
                   "description": "只预览不改动，默认 false"}}, [])
def _trim(keep="", dry_run=False):
    _, unlocked, _ = _snapshot()
    keep_set = {k.strip() for k in (keep or "").split(",") if k.strip()}
    to_lock = sorted(n for n in unlocked if n not in keep_set)
    to_keep = sorted(n for n in unlocked if n in keep_set)

    if not unlocked:
        return "[ok] 本来就没有解锁的工具，无需处理。"

    unlimited = {t["function"]["name"]: len(_schema_str(t)) for t in R.TOOLS}
    to_lock2 = [n for n in keep_set if n not in unlimited]
    if to_lock2:
        return f"[!!] 这些工具名不存在：{', '.join(to_lock2)}"

    saved_chars = sum(unlimited.get(n, 0) for n in to_lock)
    saved_tokens = _est_tokens("x" * saved_chars)

    if dry_run:
        lines = [f"[预览] 将锁回 {len(to_lock)} 个工具，"
                 f"保留 {len(to_keep)} 个解锁：", ""]
        if to_lock:
            lines.append("锁回：" + "、".join(to_lock[:20])
                         + ("…" if len(to_lock) > 20 else ""))
        if to_keep:
            lines.append("保留：" + "、".join(to_keep))
        lines.append(f"预计省下约 {saved_chars} 字符 / 约 {saved_tokens} token")
        return "\n".join(lines)

    # 真正执行：清空后把要保留的重新解锁
    R.lock_all()
    if to_keep:
        R.unlock(to_keep)
    return (f"[ok] 已锁回 {len(to_lock)} 个工具，保留解锁 {len(to_keep)} 个。\n"
            f"省下约 {saved_chars} 字符 / 约 {saved_tokens} token。")


@tool("tool_context_categories",
      "工具上下文：按模块分组列出全部已注册工具。"
      "想看某个功能域有哪些工具、总共有多少能力时用。",
      {}, [])
def _categories():
    groups = {}
    for name, fn in R.TOOL_MAP.items():
        mod = getattr(fn, "__module__", "") or ""
        short = mod.rsplit(".", 1)[-1] or "其他"
        groups.setdefault(short, []).append(name)
    lines = [f"共 {len(R.TOOL_MAP)} 个工具，分布在 {len(groups)} 个模块：", ""]
    for mod in sorted(groups):
        names = sorted(groups[mod])
        lines.append(f"- {mod}（{len(names)}）：{', '.join(names)}")
    return "\n".join(lines)
