"""对话上下文治理：占用估算 -> 审计 -> 智能清理 -> 分级压缩。

和 compact.py 的分工：
- context.py：负责"估算 / 诊断 / 零成本清理 / 分级决策"，尽量不调模型
- compact.py：负责"深度摘要"（调模型把老对话压成要点）
本模块 level=3 时会委托 compact.compact_history。

分级策略（按占用比例自动选）：
    < 55%   不动
    55~75%  L1 清理：折叠超长工具输出、去重复内容、删空消息（不花钱）
    75~90%  L2 中压：把保护区之外的旧工具结果压成一行摘要（不花钱）
    >= 90%  L3 深压：模型摘要早期对话（有成本，但已经是最后手段）
原则：能用规则解决的绝不调模型。L3 之前先跑免费手段，若清理后占用已低于 55%
或模型不可用，就跳过模型摘要。消息条数多但占用低时，只做免费的结构整理。
"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import hashlib
import os
import re

from .. import config

# [2026-11-03 预算收口] P1 语义重要度/结论行折叠已下沉到独立模块
# （context.py 顶到 1200 行文件预算）；名字在本模块继续可用，
# clean()/_squeeze_old_tools() 的调用点不用改。
from .context_importance import (  # noqa: E402,F401
    conclusion_hints, importance, _conclusion_lines, fold_tool_text)

# 单个工具结果超过这个字符数就认为"注水"，可折叠（可在配置里改）
BIG_TOOL_CHARS = 2000
# 折叠后保留的头 / 尾长度
TOOL_HEAD = 1200
TOOL_TAIL = 500
# 认为"重复内容"的最小长度（太短的不算，避免误判）
DUP_MIN = 120


# ── 折叠时留内容寻址引用（Super-agent 对齐 P0-2）────────────
def _cache_ref_for(text: str) -> str:
    """把即将被折叠的原文存进内容寻址缓存，返回 `cc:<hash>`；失败返回 ""。

    为什么需要它：`clean()` 的折叠是**破坏性**的（只留头/尾 + 标记），原文
    只能靠 `tool_out/<文件>` 路径找回。缓存让「原文」变成可寻址引用，模型
    可以用 `context_cache(get, ref=...)` 原样取回。

    约束：清理是**每步都跑的热路径**，这里任何异常都只留痕、绝不打断清理。
    """
    try:
        from . import ctxcache
        return ctxcache.put(text)["ref"]
    except Exception as e:                                   # noqa: BLE001
        _qnote(e, "context._cache_ref_for")
        return ""



def tool_head():
    """折叠后保留的头部长度：读预设 TOOL_HEAD。"""
    try:
        return int(getattr(config, "TOOL_HEAD", TOOL_HEAD) or TOOL_HEAD)
    except Exception:
        return TOOL_HEAD


def tool_tail():
    """折叠后保留的尾部长度：读预设 TOOL_TAIL。"""
    try:
        return int(getattr(config, "TOOL_TAIL", TOOL_TAIL) or TOOL_TAIL)
    except Exception:
        return TOOL_TAIL


# ── 基础估算 ────────────────────────────────
def _is_cjk(ch):
    return ("\u4e00" <= ch <= "\u9fff"
            or "\u3000" <= ch <= "\u303f"
            or "\uff00" <= ch <= "\uffef")


def est_tokens(text):
    """粗略 token 估算：中日韩字符 1 字约 1 token，其他约 4 字符 1 token。"""
    if not text:
        return 0
    text = str(text)
    cjk = sum(1 for ch in text if _is_cjk(ch))
    other = len(text) - cjk
    return int(cjk + other / 4)


def content_text(m):
    """把消息 content 拍平成字符串（兼容字符串 / 多模态块）。"""
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        parts = []
        for b in c:
            if isinstance(b, dict):
                if b.get("type") == "image_url":
                    parts.append("[图片]")
                else:
                    parts.append(str(b.get("text", "")))
        return "".join(parts)
    return "" if c is None else str(c)


def msg_len(m):
    """单条消息的占用字符数（含工具调用参数，不含 reasoning）。"""
    if not isinstance(m, dict):
        return len(str(m))
    n = len(content_text(m))
    for tc in (m.get("tool_calls") or []):
        fn = tc.get("function") or {}
        n += len(str(fn.get("name", ""))) + len(str(fn.get("arguments", "")))
    return n


def est_history_tokens(history):
    """按真实文本估算 history 的 token 数（CJK 按 1 字 1 token）。

    [2026-10-01 fix] 原来 usage() 用 est_tokens("x" * total)：等于把全部
    字符当成 ASCII（4 字符 1 token）算，含中文的内容被低估近一半
    （本机实测 44,533 vs 真实 64,827，偏低 45.6%）。占用率按字符算不受
    影响，但报给用户的 token 数是错的。改为逐条按真实文本估算。
    """
    n = 0
    for m in history:
        if not isinstance(m, dict):
            n += est_tokens(str(m))
            continue
        n += est_tokens(content_text(m))
        for tc in (m.get("tool_calls") or []):
            fn = tc.get("function") or {}
            n += est_tokens(str(fn.get("name", "")))
            n += est_tokens(str(fn.get("arguments", "")))
    return n


def total_chars(history):
    return sum(msg_len(m) for m in history)


def saved_tokens_est(history, saved_chars):
    """把「省下的字符数」按这段历史的真实 token 密度换算成 token。

    [2026-10-01 fix] 原来三处（clean / _squeeze_old_tools / compress）都用
    est_tokens("x" * saved)，把省下的内容当纯 ASCII（4 字符 1 token）算，
    中文内容下同样偏低约 45%。这里用同一段历史的平均密度换算，不依赖
    内容组成假设。
    """
    n = max(0, int(saved_chars or 0))
    if n <= 0:
        return 0
    chars = total_chars(history)
    if chars <= 0:
        return est_tokens("x" * n)
    density = est_history_tokens(history) / chars
    return int(n * density)


#: 1 token 折算多少字符。中文 1 字 ≈ 1 token，英文约 4 字符 1 token；
#: 取 1.0 是**保守**估计：宁可低估容量，也不让请求真的顶破模型窗口。
CHARS_PER_TOKEN = 1.0
#: 按模型窗口推导预算时，直接用满整个窗口（预留输出之后的全部容量）。
#: [2026-10-31 用户决定] 原来 0.5 是为了给自动压缩留余量，但自动压缩
#: 每次只压几百字根本没用，砍半反而浪费一半窗口。直接用满。
WINDOW_BUDGET_RATIO = 1.0


def _budget_explicit():
    """字符预算是不是**用户/测试显式指定**的（不是内置默认/预设）。

    判据只有一条：值不等于内置默认 `MAX_CONTEXT_CHARS_DEFAULT`。
    [2026-10-31] 为什么不用「config.toml 里有没有这个键」：预设（如
    `current_preset = "max"`）会把 200,000 写进合并后的 model_params，
    那不是用户的选择，不能当成硬预算。
    """
    default = int(getattr(config, "MAX_CONTEXT_CHARS_DEFAULT", 1048576)
                  or 1048576)
    try:
        return int(getattr(config, "MAX_CONTEXT_CHARS", default)
                   or default) != default
    except Exception:                                        # noqa: BLE001
        return False


def budget_source():
    """字符预算从哪来：`config`（显式设置）或 `window`（按模型窗口推导）。"""
    if _budget_explicit():
        return "config"
    try:
        if int(getattr(config, "CONTEXT_WINDOW", 0) or 0) > 0:
            return "window"
    except Exception:                                        # noqa: BLE001
        pass
    return "config"


def budget_chars():
    """history + 固定开销的字符预算。

    [2026-10-31 修·「41k 就满了」]
    原先无条件取 `MAX_CONTEXT_CHARS`（默认/预设都是 200,000 字符）。工具
    schema 实测 141,951 字符、system prompt 18,623 字符，固定开销合计
    160,574 —— 只剩 39,426 字符给对话，于是状态栏在「上下文 41k」时就报满，
    而模型真实窗口是 1,000,000 token。

    现在：**只有用户显式把 max_context_chars 设成非默认值才用它**；否则按
    `CONTEXT_WINDOW`（token）推导，乘 `CHARS_PER_TOKEN` 与
    `WINDOW_BUDGET_RATIO`（现为 1.0，即用满窗口，见下方 2026-10-31 用户决定）。
    1M 窗口下约为 104 万字符（旧值 20 万）；想留余量就显式设 max_context_chars。
    """
    explicit = int(getattr(config, "MAX_CONTEXT_CHARS", 60000) or 60000)
    if _budget_explicit():
        return explicit
    try:
        window = int(getattr(config, "CONTEXT_WINDOW", 0) or 0)
    except Exception:                                        # noqa: BLE001
        window = 0
    if window <= 0:  # 窗口读不到：默认已升 1M，不能拿它兜底，回退保守 20 万
        return int(getattr(config, "MAX_CONTEXT_CHARS_FALLBACK", 200000))
    # [2026-10-31 用户决定] 不减输出预留，直接用满模型窗口。
    # 原来扣 MODEL_MAX_TOKENS 是怕输出挤爆，但用户要 1M 就是 1M。
    return max(1000, int(window * CHARS_PER_TOKEN * WINDOW_BUDGET_RATIO))


# ── 固定开销：system prompt + 工具 schema ──────────────────
# [2026-09-30 fix] 这两块每一次请求都要发，但此前完全没进占用的账。
# 实测在 190 工具解锁状态下：system prompt 16,413 字符 + 工具 schema
# 50,948 字符 = 67,361 字符，而 MAX_CONTEXT_CHARS 预算只有 60,000 字符
# ——固定开销本身就超预算 113%，history 的可用余量是负数。
# 结果：_ratio() 拿"history/60000"当占用率，永远看到很低的数字，
# auto_govern 几乎永不触发；而真实 context_window 是 1,048,576 token，
# history 可以一路涨到几十万 token 再被整段重发。累计 184.9M token、
# 平均每次调用 7.5 万 token 的根因就在这里。
# 现在把固定开销计入预算，占用率才有意义，压缩才会真的触发。
# 结果做短缓存：build_system_prompt() 会拼 1.6 万字符，不能每个 step 都算。
_FIXED_CACHE = {"key": None, "chars": 0, "prompt": 0, "tools": 0}


def fixed_overhead_chars():
    """measure system prompt + tool schema 的字符数（带缓存）。"""
    import json as _json
    tools = []
    try:
        # 注意：get_tools/TOOL_MAP 在 tools.registry，而 load_builtin 在
        # tools/__init__.py —— 两者不在同一个模块。之前把 load_builtin 也
        # 从 registry 导入，ImportError 被 except 吞掉，tools 变成空列表，
        # 固定开销被算成只有 system prompt（"[]" = 2 字符），占用率再次虚低。
        from ..tools.registry import get_tools, TOOL_MAP
        # 注册表还没加载时 get_tools() 返回空，会低估固定开销，这里主动加载。
        if not TOOL_MAP:
            try:
                from ..tools import load_builtin
                load_builtin()
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "agent/context:fixed_overhead:load_builtin")
        tools = get_tools()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "agent/context:fixed_overhead:get_tools")
    # 缓存键：实际发出的工具数 + 影响 prompt 的配置项
    # [2026-10-05 fix] 追加 cwd 与项目规则指纹：system prompt 现在会注入
    # cwd 所属项目的规则文件（AGENTS.md 等），旧键里没有这两项 ——
    # 切换工作区或改动规则后缓存不失效，固定开销算错、上下文占用率虚高/虚低。
    try:
        # [2026-10-25 回合隔离] 取本回合 cwd（未绑定时回落 STATE，行为不变）。
        from .. import turn_context as _tctx
        _cwd = _tctx.get("cwd") or ""
    except Exception:
        _cwd = ""
    try:
        from .project_rules import rules_signature
        _rules_sig = rules_signature(_cwd)
    except Exception:
        _rules_sig = ()
    key = (len(tools),
           getattr(config, "MODEL", ""), getattr(config, "PROVIDER", ""),
           bool(getattr(config, "FULL_TOOL_OUTPUT", False)),
           getattr(config, "PERMISSION_LEVEL", ""),
           _cwd, _rules_sig)
    if _FIXED_CACHE["key"] == key:
        return _FIXED_CACHE

    try:
        from .prompt import build_system_prompt
        prompt_chars = len(build_system_prompt() or "")
    except Exception as _e:                                      # noqa: BLE001
        # [2026-10-13 修·审计发现] 原来静默记 0：一旦 build_system_prompt 抛错，
        # `_FIXED_CACHE` 会把 0 当**真值缓存**，占用率虚低 -> 压缩不触发 ->
        # 上下文一路涨（同一文件 149-171 的注释正记录过这个 P0）。
        # 记一条 + 明确标"测量失败"，别把"测不出"和"确实是 0"混为一谈。
        try:
            from ..quiet import note as _qnote
            _qnote(_e, "agent/context:fixed-prompt-measure")
        except Exception:                                        # noqa: BLE001
            pass
        prompt_chars = 0
    try:
        # 与线上一致：紧凑分隔符，否则占用率会比真实请求偏大约 7%
        tool_chars = len(_json.dumps(tools, ensure_ascii=False,
                                     separators=(",", ":")))
    except Exception as _e:                                      # noqa: BLE001
        try:
            from ..quiet import note as _qnote
            _qnote(_e, "agent/context:fixed-tools-measure")
        except Exception:                                        # noqa: BLE001
            pass
        tool_chars = 0

    if prompt_chars == 0 or tool_chars == 0:
        # 测量失败时不缓存（下次重试），避免把 0 钉死成真值
        _FIXED_CACHE.update({"key": None, "chars": prompt_chars + tool_chars,
                             "prompt": prompt_chars, "tools": tool_chars,
                             "measure_failed": True})
        return _FIXED_CACHE

    _FIXED_CACHE.update({"key": key, "chars": prompt_chars + tool_chars,
                         "prompt": prompt_chars, "tools": tool_chars,
                         "measure_failed": False})
    return _FIXED_CACHE


def reset_fixed_cache():
    """工具/配置变了以后让固定开销重算（hotload、unlock 后调用）。"""
    _FIXED_CACHE["key"] = None


def headroom_chars():
    """history 真正能用的字符预算 = 总预算 - 固定开销（不小于总额的一成）。

    固定开销吃掉大半预算时，这里会把可用余量压到很小 —— 这正是我们要的：
    让 auto_govern 尽早开始清理，而不是等 history 自己涨到爆。
    """
    total = budget_chars()
    fixed = fixed_overhead_chars()["chars"]
    return max(int(total * 0.10), total - fixed)


# ── 分层预算（Super-agent 对齐 P0-5）────────────────────────
#: `WORKING_BUDGET_RATIO` = 可用余量里留给「对话」的比例。
#: 默认 1.0 与旧行为逐字节一致（working == headroom）；调小可给输出/检索预留。
_CC_REF_RE = re.compile(r"cc:[0-9a-f]{64}")


def working_ratio_cfg():
    """读 WORKING_BUDGET_RATIO（clamp 到 0.1~1.0；坏值按 1.0）。"""
    try:
        r = float(getattr(config, "WORKING_BUDGET_RATIO", 1.0) or 1.0)
    except (TypeError, ValueError):
        r = 1.0
    return min(1.0, max(0.1, r))


def layer_budgets():
    """三层预算：fixed（提示词 + 工具 schema）/ working（对话）/ retrieval（缓存引用）。

    口径：
      · room     = 总预算 - fixed（与 `headroom_chars()` 同一口径，含 10% 下限）；
      · working  = room × WORKING_BUDGET_RATIO（默认 1.0 → 与旧行为一致）；
      · reserve  = room - working（留给输出/检索的余量，默认 0）；
      · retrieval= RETRIEVAL_BUDGET_CHARS（默认 0 = 只报告不强制）。
    """
    total = budget_chars()
    fixed = fixed_overhead_chars()["chars"]
    room = max(int(total * 0.10), total - fixed)
    ratio = working_ratio_cfg()
    working = max(int(room * 0.10), int(room * ratio))
    working = min(working, room)
    try:
        retrieval = max(0, int(getattr(config, "RETRIEVAL_BUDGET_CHARS", 0) or 0))
    except (TypeError, ValueError):
        retrieval = 0
    return {"total": total, "fixed": fixed, "room": room,
            "working_ratio": ratio, "working": working,
            "reserve": room - working, "retrieval_budget": retrieval}


def cache_ref_count(history):
    """history 里引用了多少条内容寻址缓存（`cc:<hash>`）。"""
    n = 0
    for m in history or []:
        try:
            n += len(_CC_REF_RE.findall(content_text(m)))
        except Exception:                                    # noqa: BLE001
            continue
    return n


def layers(history):
    """分层占用快照（给 usage/工具/界面读；不改变任何压缩行为）。"""
    b = layer_budgets()
    used = total_chars(history)
    pct = round(used * 100.0 / b["working"], 1) if b["working"] else 0.0
    return {"budget": b, "working_used": used, "working_pct": pct,
            "cache_refs": cache_ref_count(history)}


def keep_recent():
    return int(getattr(config, "KEEP_RECENT", 40)) or 40


def big_tool_chars():
    """多大算"超长工具输出"，可在配置 agent.context_tool_chars 调整。

    注意这是 clean() 折叠长工具结果的门槛。用户要「输出不省略」时会把它调得
    很大（当前实测 100000），于是这条折叠路径等于关闭——这是有意的。
    """
    try:
        return int(getattr(config, "CONTEXT_TOOL_CHARS", BIG_TOOL_CHARS)) \
            or BIG_TOOL_CHARS
    except Exception:
        return BIG_TOOL_CHARS


# 「注水检测」用的门槛，跟 big_tool_chars() 分开。
# [2026-09-30 fix] 原来 auto_govern 用 big_tool_chars() 判断"有没有超长工具
# 结果"，但用户把 context_tool_chars 设成 100000 来禁止折叠，这个判断就永远
# 为假 —— 于是一条 5000 字符的工具结果明明严重注水，也拿不到那次免费清理。
# 检测"该不该清"和"折叠时留多长"是两件事，分开定阈值。
FLOOD_TOOL_CHARS = 2000


def flood_tool_chars():
    """判断"注水"的门槛：取配置值与 FLOOD_TOOL_CHARS 里较小的那个。"""
    try:
        return min(big_tool_chars(), FLOOD_TOOL_CHARS) or FLOOD_TOOL_CHARS
    except Exception:
        return FLOOD_TOOL_CHARS


# ── P1 语义重要度 / 结论行折叠 ───────────────────────────────
# 实现已下沉到 `agent/context_importance.py`（2026-11-03 文件行数预算收口）；
# 本模块顶部 import 了 conclusion_hints / importance / _conclusion_lines /
# fold_tool_text，调用点（clean / _squeeze_old_tools）保持不变。



def overall_ratio(history):
    """整段请求的占用率（history + 固定开销）/ 预算，单位 %。"""
    total = budget_chars()
    if total <= 0:
        return 0.0
    return (total_chars(history) + fixed_overhead_chars()["chars"]) / total * 100


def _ratio(history):
    """真实占用率 = (history + 固定开销) / 总预算。

    [2026-09-30 fix] 原来只算 history / budget_chars()，把每次请求都要发的
    system prompt + 工具 schema（实测 67,775 字符）漏在账外，导致占用率
    长期虚低、压缩永不触发。
    """
    return overall_ratio(history) / 100.0


def _headroom_ratio(history):
    """history 自己占掉了多少「可用余量」（固定开销之外的部分）。

    [2026-09-30 fix] 原来这几处直接写 total_chars(history) / budget_chars()，
    分母是包含固定开销的总预算，等于把本来就不够用的余量又高估了一遍。
    统一走这里。
    """
    room = layer_budgets()["working"] or headroom_chars()
    if room <= 0:
        return 1.0
    return total_chars(history) / room


# ── 占用概览 ────────────────────────────────
def usage(history):
    by_role = {}
    biggest = []
    reasoning = 0
    for i, m in enumerate(history):
        role = m.get("role", "?") if isinstance(m, dict) else "?"
        n = msg_len(m)
        by_role[role] = by_role.get(role, 0) + n
        if isinstance(m, dict):
            reasoning += len(str(m.get("reasoning_content") or ""))
        biggest.append((i, role, n))
    biggest.sort(key=lambda x: -x[2])
    total = sum(by_role.values())
    fixed = fixed_overhead_chars()
    limit = budget_chars()
    # 分母是"整个请求"：history + 固定开销
    overall = total + fixed["chars"]
    return {
        "messages": len(history),
        "chars": total,
        "tokens": est_history_tokens(history),
        "limit": limit,
        "ratio": round(overall / limit * 100, 1) if limit else 0.0,
        "history_ratio": round(total / limit * 100, 1) if limit else 0.0,
        "fixed_chars": fixed["chars"],
        "fixed_prompt_chars": fixed["prompt"],
        "fixed_tools_chars": fixed["tools"],
        "headroom": headroom_chars(),
        # [2026-10-31] 预算来源与模型窗口：界面要能说清「这个百分比是拿什么当分母」。
        "budget_source": budget_source(),
        "window_tokens": int(getattr(config, "CONTEXT_WINDOW", 0) or 0),
        # [2026-10-01 fix] 对话真正压掉多少「可用余量」（固定开销之外那部分）。
        # 原来展示层拿 history_ratio（分母是含固定开销的总预算）当「占可用余量」，
        # 实际压力被低报（实测显示 89.1%，真实 151.6%），压缩阈值判断跟着虚。
        "headroom_ratio": round(_headroom_ratio(history) * 100, 1),
        "by_role": by_role,
        "reasoning_chars": reasoning,
        "biggest": biggest[:5],
    }


# ── 审计：找出注水来源 ──────────────────────
def audit(history):
    u = usage(history)
    issues = []

    empty = []
    huge = []
    seen = {}
    dups = []
    for i, m in enumerate(history):
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        text = content_text(m)
        if role in ("assistant", "tool") and not text.strip() \
                and not m.get("tool_calls"):
            empty.append(i)
        if role == "tool" and len(text) > flood_tool_chars():
            huge.append((i, len(text)))
        t = text.strip()
        if role == "tool" and len(t) >= DUP_MIN:
            key = hashlib.md5(t.encode("utf-8", "ignore")).hexdigest()
            if key in seen:
                dups.append((i, seen[key], len(t)))
            else:
                seen[key] = i

    ids = set()
    for m in history:
        if isinstance(m, dict) and m.get("role") == "assistant":
            for tc in (m.get("tool_calls") or []):
                if tc.get("id"):
                    ids.add(tc["id"])
    orphan = [i for i, m in enumerate(history)
              if isinstance(m, dict) and m.get("role") == "tool"
              and m.get("tool_call_id") and m["tool_call_id"] not in ids]

    stale_reasoning = [i for i, m in enumerate(history[:-1])
                       if isinstance(m, dict) and m.get("reasoning_content")]

    if huge:
        issues.append(f"{len(huge)} 条工具输出超长（>{flood_tool_chars()} 字符），"
                      f"共 {sum(n for _, n in huge)} 字符"
                      f"（注意：折叠门槛 context_tool_chars="
                      f"{big_tool_chars()}，二者不同）")
    if dups:
        issues.append(f"{len(dups)} 条工具输出内容重复，可折叠")
    if empty:
        issues.append(f"{len(empty)} 条空消息（无内容无工具调用）")
    if orphan:
        issues.append(f"{len(orphan)} 条工具结果找不到对应的调用记录")
    if stale_reasoning:
        issues.append(f"{len(stale_reasoning)} 条历史思考内容会在发送前被丢弃（可清）")

    u["issues"] = issues
    u["huge"] = huge[:10]
    u["dups"] = dups[:10]
    u["empty"] = empty[:10]
    u["orphan"] = orphan[:10]
    return u


# ── 智能清理（纯规则，不调模型）────────────
def clean(history, protect_recent=None, big_limit=None, dry_run=False):
    """折叠/删除冗余内容，不破坏 assistant.tool_calls <-> tool 的配对。

    只做四件事：
      1. 超长工具输出折叠成 头 + 尾 + 省略标记
      2. 重复的工具输出（非首次）替换为占位
      3. 删除保护区外的空 assistant 消息
      4. 清掉非最后一条 assistant 的 reasoning_content —— **带 tool_calls 的除外**
         （思考模式要求它必须回传，剥掉会 400）
    返回统计 dict。
    """
    protect = keep_recent() if protect_recent is None else int(protect_recent)
    big = big_tool_chars() if big_limit is None else int(big_limit)
    protect_from = max(1, len(history) - protect)

    before = total_chars(history)
    folded = 0
    cached = 0
    saved_fold = 0
    removed = 0
    saved_reason = 0
    pinned = 0

    seen = {}
    new_hist = []
    # [2026-09-29] 用户要求输出不许省略 —— 但那条要求针对的是**屏幕**。
    # [2026-10-05 修复] 实测该开关关掉后 clean() 整个空转：folded / duped /
    # removed / saved 全为 0，一条 5000 字符的工具结果原样留在历史里，
    # L1 清理形同虚设 —— 这是「上下文涨太快」最直接的机器原因。
    # 现改为：超长折叠（第 1 条）永远执行。它动的是发给模型的 history，
    # 屏幕展示那边由 FULL_TOOL_OUTPUT / _smart_preview 另行控制，互不影响。
    # [2026-10-16 用户决定·砍掉治理] 「重复结果替换（dedup）」整段删除：
    # 用户判定上下文治理太鸡肋，**只保留压缩**。去重属于治理那一层，
    # 而且它的收益本来就小（要求两条工具结果**逐字节**相同）。
    _ = seen                     # 保留变量占位：见下方 removed 统计口径
    for i, m in enumerate(history):
        if not isinstance(m, dict):
            new_hist.append(m)
            continue
        m2 = m
        in_protect = i >= protect_from or i == 0
        role = m.get("role")
        text = content_text(m)

        # 4. 清理历史 reasoning（省内存）
        # [2026-09-30 修] 带 tool_calls 的 assistant **绝不能**清：
        # 思考模式要求那条消息把 reasoning_content 原样传回，剥掉就 400
        # "The reasoning_content in the thinking mode must be passed back"。
        # 原注释写"不进请求体"，这个假设在工具调用场景下是错的。
        if (not in_protect and m2.get("reasoning_content")
                and not m2.get("tool_calls")):
            saved_reason += len(str(m2["reasoning_content"]))
            m2 = dict(m2)
            m2.pop("reasoning_content", None)

        # 1. 超长工具输出折叠（不受 CONTEXT_DEDUP 约束，防爆必需）
        # [2026-10-31 P1] 不再"头 + 尾"一刀切：`fold_tool_text` 会先把中部命中
        # 结论词的行抽出来写回标记（「根因/已修复/必须」等），只折无结论的部分。
        if role == "tool" and not in_protect and len(text) > big:
            kept, _pins = fold_tool_text(text)
            if kept != text and len(kept) < len(text):
                # [2026-11-02 P0-2] 折叠前把原文存进内容寻址缓存，正文里留 cc: 引用。
                # 已经带引用的（重复 clean）不再写第二次。
                if "[原文缓存：" not in text:
                    _ref = _cache_ref_for(text)
                    if _ref:
                        kept = kept + "\n[原文缓存：%s（context_cache get 可取回）]" % _ref
                        cached += 1
                m2 = dict(m2)
                m2["content"] = kept
                folded += 1
                saved_fold += len(text) - len(kept)
                pinned += _pins
                text = kept

        # 2. （原「重复工具结果替换 / dedup」—— [2026-10-16] 随治理一起删除）
        #    保留这个分支位置只为说明：**不做去重**了，重复结果就重复着。

        # 3. 空 assistant 消息
        if role == "assistant" and not in_protect \
                and not text.strip() and not m2.get("tool_calls"):
            removed += 1
            continue

        new_hist.append(m2)

    saved = before - total_chars(new_hist)
    stats = {
        "changed": bool(folded or removed or saved_reason),
        "folded": folded,
        "cached": cached,
        "removed": removed,
        "stale_reasoning": saved_reason,
        "pinned": pinned,
        "before": before,
        "after": total_chars(new_hist),
        "saved_chars": saved,
        "saved_tokens": saved_tokens_est(history, saved),
    }
    if not dry_run and stats["changed"]:
        history[:] = new_hist
    return stats


# ── 中度压缩：旧工具调用参数压成路径（纯规则）──
#: 单次工具调用参数超过这个字符数才算"注水"，可压（保护区外才动）
ARGS_SQUEEZE_MIN = 2000
#: dict 型参数里，单个字符串值超过这个长度就替换成省略标记
ARGS_VALUE_MAX = 500


def _args_spill(name, text):
    """完整工具调用参数落盘，返回可 read_file 的路径（失败返回空串）。"""
    try:
        d = os.path.join(config.ROOT_DIR, "tool_out")
        os.makedirs(d, exist_ok=True)
        h = hashlib.md5(str(text).encode("utf-8", "replace")).hexdigest()[:10]
        p = os.path.join(d, "args_%s_%s.txt" % (re.sub(r"\W+", "_", str(name))[:24], h))
        if not os.path.exists(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write(str(text))
        return p
    except Exception:                                        # noqa: BLE001
        return ""


def _squeeze_old_args(history, protect_recent=None):
    """旧工具调用的**参数**压成省略标记 + 取回路径（纯规则，不调模型）。

    [2026-10-30 新增·省 token] 由来：实测最大会话
    `data/sessions/default/chat-1002-2001.json`（1,832 条消息 / 1,663,733 字符）里
    工具调用参数占 **656,306 字符**：

        write_file 280,101（85 次）  edit_file 210,191（196 次）
        styled_output 75,248（85）    run_shell 51,456（310）

    其中**单次超过 2,000 字符的有 67 条、共 316,136 字符**。这些参数从来没人治理过：
    工具结果有 `_for_history` 折叠，参数却原样躺在历史里、每一步重发一次。而按真实
    账单，平均每次请求 prompt 19 万 token、缓存命中 97.6% —— 也就是这段参数每轮都在
    按缓存价被重读。

    为什么能压：模型回看旧调用时，真正需要的是「调了哪个工具、动了哪个文件、成功的
    标记」，而不是整篇被写入的正文（文件在盘上；完整参数落进 tool_out 可 read_file
    取回）。压完历史里同时留 name + 其余参数 + 省略标记 + 路径，信息可恢复。

    只动保护区（最近 KEEP_RECENT 条）之外的调用，且只在压缩触发时跑，不每步改写
    历史（改写中部会让提供方缓存从断点起全部失效）。
    """
    protect = keep_recent() if protect_recent is None else int(protect_recent)
    protect_from = max(1, len(history) - protect)
    before = total_chars(history)
    squeezed = 0
    for i, m in enumerate(history):
        if i >= protect_from or i == 0 or not isinstance(m, dict):
            continue
        calls = m.get("tool_calls") or []
        if not calls:
            continue
        changed = False
        new_calls = []
        for tc in calls:
            fn = (tc or {}).get("function") or {}
            a = str(fn.get("arguments") or "")
            if len(a) <= ARGS_SQUEEZE_MIN:
                new_calls.append(tc)
                continue
            path = _args_spill(fn.get("name") or "tool", a)
            new_a = a
            try:
                import json as _json
                obj = _json.loads(a)
            except Exception:                                # noqa: BLE001
                obj = None
            if isinstance(obj, dict):
                hit = False
                for k, v in list(obj.items()):
                    if isinstance(v, str) and len(v) > ARGS_VALUE_MAX:
                        obj[k] = "…（%d 字符已省略%s）…" % (
                            len(v), ("，完整参数见 " + path) if path else "")
                        hit = True
                if hit:
                    try:
                        new_a = _json.dumps(obj, ensure_ascii=False)
                    except Exception:                        # noqa: BLE001
                        new_a = a
            else:
                # 不是 JSON（少见）：整体保留头尾 + 标记
                _omitted = len(a) - 600 - 200
                new_a = (a[:600] + "\n…（省略 %d 字符%s）…\n" % (
                    _omitted, ("，完整参数见 " + path) if path else "") + a[-200:])
            if new_a != a:
                changed = True
                squeezed += 1
                tc2 = dict(tc)
                fn2 = dict(fn)
                fn2["arguments"] = new_a
                tc2["function"] = fn2
                new_calls.append(tc2)
            else:
                new_calls.append(tc)
        if changed:
            m2 = dict(m)
            m2["tool_calls"] = new_calls
            history[i] = m2
    after = total_chars(history)
    return {"squeezed": squeezed, "saved_chars": before - after,
            "saved_tokens": saved_tokens_est(history, before - after)}


# ── 中度压缩：旧工具结果压成一行（纯规则）──
def _squeeze_old_tools(history, protect_recent=None):
    protect = keep_recent() if protect_recent is None else int(protect_recent)
    protect_from = max(1, len(history) - protect)
    before = total_chars(history)
    squeezed = 0
    cached = 0
    pinned = 0
    for i, m in enumerate(history):
        if i >= protect_from or i == 0 or not isinstance(m, dict):
            continue
        if m.get("role") != "tool":
            continue
        text = content_text(m)
        if len(text) <= 400:
            continue
        first = text.strip().split("\n", 1)[0][:200]
        # [2026-10-16 修·质量] **必须保住取回指针**。
        # `_for_history` 对超长工具结果是「头 + 省略标记 + 尾」，并把
        # `完整输出：<path>` 写在省略标记里，且明确承诺"模型真需要全文时按路径
        # read_file 取回"。而这里原来把内容整体换成"首行 + 已压缩"——
        # **连路径一起丢了**：压成一行本来就只剩首行，再没有路径，
        # 模型就彻底找不回全文。于是"允许压旧工具"这条效率手段一直不敢默认打开。
        # 现在把指针抠出来带上，L2 变成**信息无损**（正文仍可从盘上取回）。
        ptr = ""
        _mm = re.search(r"完整输出：([^\s）)]+)", text)
        if _mm:
            ptr = f"（完整输出：{_mm.group(1)}）"
        # [2026-10-31 P1] 压成一行前先保命：重要度 ≥2 的工具结果，把中部
        # 命中结论词的行一起留下；否则仍按原样只留首行（不改变旧行为）。
        kept_lines = []
        if importance(m) >= 2:
            kept_lines = [x for x in _conclusion_lines(text)
                          if x not in first]
        body = first
        if kept_lines:
            body += "\n" + "\n".join(kept_lines)
        if kept_lines:
            note = (f"（旧工具结果已压缩，原 {len(text)} 字符；"
                    f"保留结论 {len(kept_lines)} 条）{ptr}")
        else:
            note = f"（旧工具结果已压缩，原 {len(text)} 字符）{ptr}"
        # [2026-11-03 P0-3] L2 把正文压成一行后，原文同样进内容寻址缓存，
        # 留 cc: 引用（`context_cache get` 可取回）。已有引用的不重复写。
        if "原文缓存：" not in text:
            _ref = _cache_ref_for(text)
            if _ref:
                note += "；原文缓存：%s" % _ref
                cached += 1
        m["content"] = body + "\n" + note
        squeezed += 1
        pinned += len(kept_lines)
    after = total_chars(history)
    return {"squeezed": squeezed, "cached": cached, "pinned": pinned,
            "saved_chars": before - after,
            "saved_tokens": saved_tokens_est(history, before - after)}


# ── 深度压缩：委托 compact.py 调模型摘要 ────
def _deep(history):
    from .compact import compact_history
    return compact_history(history, force=True)


def api_ready():
    """模型是否可用（决定 L3 深度摘要能不能真的跑）。"""
    try:
        if getattr(config, "PROVIDER", "") == "ollama":
            return bool(getattr(config, "BASE_URL", ""))
        return bool(getattr(config, "API_KEY", "")
                    or os.environ.get("OPENAI_API_KEY"))
    except Exception:
        return False


# ── 压缩总入口（**只有压缩，没有分级治理**）─────────────
# [2026-10-16 用户决定] 原先是「L1 清理 / L2 压旧工具 / L3 模型摘要」的分级治理：
# CONTEXT_MAX_LEVEL 封顶、CONTEXT_AUTO_SUMMARIZE 开关、压力口径 _pressure、
# 去重 CONTEXT_DEDUP、引用率账本……用户判定"太鸡肋"，只保留**上下文压缩**。
# 现在没有任何"级别"概念：该压就压，压不动就摘要。
_LAST_SUMMARY_TS = [0.0]        # 用 list 包一层，避免 global 语句散落


def _summary_cooldown_ok():
    """距上次模型摘要是否已过 CONTEXT_SUMMARY_COOLDOWN 秒（防抖防烧钱）。"""
    import time as _t
    try:
        cd = float(getattr(config, "CONTEXT_SUMMARY_COOLDOWN", 60.0) or 0.0)
    except Exception:                                   # noqa: BLE001
        cd = 60.0
    return (_t.time() - _LAST_SUMMARY_TS[0]) >= cd


def mark_summary_done():
    """记录一次模型摘要确实发生了。"""
    import time as _t
    _LAST_SUMMARY_TS[0] = _t.time()


def compress(history, force=False, allow_deep=True):
    """压缩上下文：**只有压缩，没有分级治理**。

    [2026-10-16 用户决定] 取消 level / 封顶 / 各种开关，固定走三步：
      1) 规则清理（折叠超长工具输出、剥旧 reasoning、清空 assistant）；
      2) 压旧工具结果（纯规则、免费，保住 `完整输出：<路径>` 取回指针）；
      3) 免费手段不够（余量仍吃紧）才调模型摘要 —— 有冷却，不重复烧钱。

    force=True 表示"明确要求压缩"（用户/工具调用）：直接走到模型摘要，不再犹豫。
    """
    _ratio(history)
    before = total_chars(history)
    ratio_before = round(
        _ratio(history) * 100, 1) if budget_chars() else 0.0
    c1 = clean(history)
    # [2026-10-30 省 token] 旧工具调用的**参数**（写文件的整篇正文等）也压成
    # 省略标记 + 路径 —— 实测最大会话里这块有 316k 字符，一直没人治理。
    c_args = _squeeze_old_args(history)
    c2 = _squeeze_old_tools(history)
    deep = False
    skipped_deep = ""
    left = _headroom_ratio(history)
    if not force and left < 0.55:
        skipped_deep = "压缩后占用已降到阈值以下，跳过模型摘要"
    elif not allow_deep:
        skipped_deep = "模型摘要冷却中（免费压缩已做）"
    elif not api_ready():
        skipped_deep = "模型不可用（未配置 API Key），跳过模型摘要"
    else:
        try:
            deep = bool(_deep(history))
            if deep:
                mark_summary_done()      # 供冷却判定
        except Exception as e:
            skipped_deep = f"模型摘要失败：{e}"
    after = total_chars(history)
    # [2026-09-30 fix] 这里原来算 history/budget，没算固定开销，
    # 于是 one_line() 打印的占用率和 _ratio() 报告的对不上
    # （同一时刻一个说 37.4%，一个说 71.3%）。统一走 _ratio()。
    return {
        "ratio_before": ratio_before,
        "ratio_after": round(_ratio(history) * 100, 1) if budget_chars() else 0.0,
        "before": before,
        "after": after,
        "saved_chars": before - after,
        "saved_tokens": saved_tokens_est(history, before - after),
        "clean": c1,
        "args": c_args,
        "squeeze": c2,
        "deep": deep,
        "skipped_deep": skipped_deep,
        "changed": after < before,
    }


def _pressure(history):
    """治理压力：以「对话占可用余量」为主口径，整请求顶破总预算时兜底。

    [2026-10-01 fix] auto_govern / compress 原来用 _ratio（含固定开销）判级。
    固定开销是常量、压不动，把它算进分子等于给触发点垫了 41 个百分点：
    实测对话只占可用余量 57% 就被当成 75% 处理，白跑一轮付费压缩。
    压缩能压的只有 history，所以主口径用 headroom_ratio；只有当整请求
    真的顶破总预算（ratio >= 1.0）时才切到整请求口径兜底。
    """
    r = _ratio(history)
    # 阈值取 0.9 而非 1.0：固定开销吃到九成时（工具 schema 膨胀），
    # 对话即使很小，整请求也已经顶到天花板，必须按整请求口径兜底。
    return max(r, _headroom_ratio(history)) if r >= 0.9 else _headroom_ratio(history)


def rotation_needed(history=None, threshold=None) -> dict:
    """上下文是不是该换新对话了。

    [2026-10-02 新增] 压缩有天花板：压到极致也降不下来时，继续压只会
    丢信息还费钱。这时候正确的做法是开新对话，把一个"交接摘要"带过去
    ——既腾空了上下文，又没丢掉该记住的事。

    与 auto_govern 的分工：
      auto_govern      该压就压（只有压缩，没有分级：见 auto_govern 注释）
      rotation_needed  压到阈值还往上顶时，判定"该换台了"

    返回 {"needed": bool, "ratio": %, "threshold": %, "reason": str}
    """
    try:
        h = history if history is not None else []
        ratio = _ratio(h)
    except Exception:
        ratio = 0.0
    if threshold is None:
        try:
            threshold = float(getattr(config, "ROTATE_THRESHOLD", 0.95) or 0.95)
        except Exception:
            threshold = 0.95
    needed = ratio >= threshold
    return {
        "needed": needed,
        "ratio": round(ratio * 100, 1),
        "threshold": round(threshold * 100, 1),
        "reason": ("占用 %.1f%% 已达阈值 %.1f%%，建议开新对话并带交接摘要"
                   % (ratio * 100, threshold * 100)) if needed else "占用正常",
    }


def handoff_summary(history, limit: int = 2000) -> str:
    """从当前上下文里提炼一份交接摘要，供新对话继承。

    只挑确定性高的东西：用户说过的话、已完成的工具结果要点。不调模型
    ——开新对话本身就是为了省，这里再调一次模型不合适。
    """
    lines = []
    try:
        for m in (history or []):
            if not isinstance(m, dict):
                continue
            role = m.get("role")
            content = m.get("content")
            if isinstance(content, list):
                content = " ".join(str(c.get("text", "")) for c in content
                                   if isinstance(c, dict))
            text = re.sub(r"\s+", " ", str(content or "")).strip()
            if not text:
                continue
            if role == "user":
                lines.append("- [用户] " + text[:200])
            elif role == "assistant" and not m.get("tool_calls"):
                lines.append("- [助手] " + text[:200])
    except Exception as _e:
        _qnote(_e, "agent/context.py:727")
    if not lines:
        return "(无可用摘要)"
    out = "\n".join(lines[-20:])
    return out[:limit]


#: 最近一次真正发生压缩的时间；避免每个 step 都重复压缩同一个历史。
_LAST_AUTO_COMPACT_TS = 0.0
_LAST_AUTO_COMPACT_KEY = None
AUTO_COMPACT_COOLDOWN = 20.0


def _gov_snapshot(history, ratio, messages, changed=False):
    """未压缩 / 冷却时也返回完整测量值（before/after/ratio_* + changed）。

    [2026-10-31 用户「上下文明细没同步到进度条」] 状态栏（footer 进度条、
    上下文面板、`/cost`）统一吃 `auto_govern()` 的结果键。原来"没压缩"的
    分支只给 ratio/messages，调用方 `gov.get("after", 0)` 直接拿到 0 ——
    footer 显示的已用只剩固定开销。这里按压缩分支同款字段补齐，且
    before/after 都用**实测**历史字符数（不含 reasoning，与预算口径一致）。
    """
    chars = total_chars(history)
    pct = round(ratio * 100, 1)
    return {"changed": bool(changed), "ratio": pct, "messages": messages,
            "before": chars, "after": chars,
            "ratio_before": pct, "ratio_after": pct}


def auto_govern(history, force=False):
    """主循环每个 step 调用：**该压就压**（没有分级治理）。

    [2026-10-16 用户决定] 原来是一整套「分级治理」：L1/L2/L3 级别 + 压力口径
    `_pressure` + CONTEXT_MAX_LEVEL 封顶 + CONTEXT_AUTO_SUMMARIZE 开关 + 去重 +
    引用率账本。用户判定"太鸡肋，只要上下文压缩" —— 于是这里只剩一件事。
    触发判据（任一成立就压）：
      · force：调用方/用户明确要求；
      · 整请求占用 >= 0.75；
      · 历史条数 > compact_threshold（默认 30；条数最便宜、与预算无关）。
    冷却期内的模型摘要会被跳过（免费那两步照做）。
    """
    global _LAST_AUTO_COMPACT_TS, _LAST_AUTO_COMPACT_KEY
    import time as _time

    ratio = _ratio(history)
    n = len(history)
    threshold = int(getattr(config, "COMPACT_THRESHOLD", 30)) or 30
    # [2026-10-21 用户反馈] 不能在上下文只占 10% 时因为消息条数多就反复压缩：
    # 条数触发必须同时有实际占用，否则只会把几百字符挪来挪去。
    # [2026-10-30 省 token] 0.35 -> 0.20：免费那两步（折叠超长工具输出、压旧工具
    # 结果，都保住「完整输出：<path>」取回指针）要**早于**模型摘要启动。压缩后
    # `left < 0.55` 仍会跳过付费摘要，所以调低这里只增加"免费清理"频次，不烧 token。
    count_trigger = n > threshold and ratio >= 0.20
    if not (force or ratio >= 0.75 or count_trigger):
        # [2026-10-31 用户「上下文明细没同步到进度条」] 原来未触发压缩时只回
        # ratio/messages，**没有 before/after/ratio_after** —— 主循环
        # `_govern_context()` 用 `gov.get("after", 0)` 发布给状态栏，于是
        # 每个"没压缩"的 step 都把 ctx_chars 写成 0：明细面板有历史，
        # footer 进度条却只剩固定开销（37K / 1.0M）。这里把测量值一并带回。
        return _gov_snapshot(history, ratio, n, changed=False)
    # 冷却按「同一份 history 对象」生效：换会话/换历史不能继承冷却。
    # [2026-10-22 fix] 只用 id() 不安全：前一个 history 被 GC 回收后，
    # 新对象可能拿到同一个 id，被判成"刚压过"而跳过压缩。
    # 实测表现：behavior_test 单跑能压，整套跑不压（沿用前序用例的 id）。
    # 加上条数和字符数做联合身份，内容一变就不再命中冷却。
    key = (id(history), len(history), total_chars(history))
    if (not force and key == _LAST_AUTO_COMPACT_KEY
            and _time.time() - _LAST_AUTO_COMPACT_TS
            < AUTO_COMPACT_COOLDOWN):
        out = _gov_snapshot(history, ratio, n, changed=False)
        out["cooldown"] = True
        return out
    res = compress(history, force=bool(force),
                   allow_deep=_summary_cooldown_ok())
    res["messages"] = len(history)
    res["ratio"] = round(_ratio(history) * 100, 1)
    if res.get("changed"):
        _LAST_AUTO_COMPACT_TS = _time.time()
        _LAST_AUTO_COMPACT_KEY = key
    return res


def one_line(res):
    """把压缩结果压成一行人类可读说明（CLI 与 Web 的 note 都渲染它）。

    [2026-10-16 用户决定·砍掉治理] 原来这行是「[上下文治理 L2] …（受
    CONTEXT_MAX_LEVEL=2 限制，未做模型摘要）」——用户判定太鸡肋。
    现在只说**做了什么压缩**，不再有级别、不再有"被哪个开关挡住"。
    """
    if not res.get("changed"):
        r = res.get("ratio", res.get("ratio_after", "?"))
        return f"上下文 {r}%，无需压缩"
    c = res.get("clean") or {}
    s = res.get("squeeze") or {}
    did = []
    if c.get("folded"):
        tail = ("（保留结论行 %d 条）" % c["pinned"]) if c.get("pinned") else ""
        did.append(f"折叠超长工具结果 {c['folded']} 条{tail}")
    if c.get("removed"):
        did.append(f"清空助手消息 {c['removed']} 条")
    if s.get("squeezed"):
        tail = ("（保留结论行 %d 条）" % s["pinned"]) if s.get("pinned") else ""
        did.append(f"压缩旧工具结果 {s['squeezed']} 条{tail}"
                   f"（正文仍可按 `完整输出：<路径>` read_file 取回）")
    if res.get("deep"):
        did.append("模型摘要")
    tail = ("；" + "、".join(did)) if did else ""
    return (f"[上下文压缩] {res.get('before')} -> {res.get('after')} 字符，"
            f"省约 {res.get('saved_tokens')} token"
            f"（占用 {res.get('ratio_before')}% -> {res.get('ratio_after')}%）"
            f"{tail}")


def report(history):
    """给工具用：完整的中文审计报告文本。"""
    u = audit(history)
    lines = [
        "## 对话上下文占用",
        "",
        f"- 消息条数：{u['messages']}",
        f"- 总字符：{u['chars']}（估算约 {u['tokens']} token）",
        f"- 上下文预算：{u['limit']} 字符，已用 {u['ratio']}%"
        f"（来源：{'配置 max_context_chars' if u.get('budget_source') == 'config' else '模型窗口推导'}）",
        f"- 固定开销：{u['fixed_chars']} 字符"
        f"（system prompt {u['fixed_prompt_chars']} + 工具 schema {u['fixed_tools_chars']}）"
        + ("  [!!] 固定开销已超过可用余量，压缩会被迫持续工作"
           if u["headroom"] <= 0 or u["fixed_chars"] >= u["limit"] * 0.5 else ""),
        f"- history 可用余量：{u['headroom']} 字符",
    ]
    role_cn = {"system": "系统", "user": "用户", "assistant": "助手",
               "tool": "工具"}
    roles = "，".join(f"{role_cn.get(r, r)} {n}" for r, n in
                      sorted(u["by_role"].items(), key=lambda x: -x[1]))
    lines.append(f"- 按角色：{roles}")
    if u["reasoning_chars"]:
        lines.append(f"- 历史思考内容：{u['reasoning_chars']} 字符"
                     "（发送前会被丢弃）")
    if u["biggest"]:
        lines.append("")
        lines.append("最占空间的消息：")
        for i, role, n in u["biggest"]:
            lines.append(f"- 第 {i + 1} 条 [{role_cn.get(role, role)}] {n} 字符")
    lines.append("")
    if u["issues"]:
        lines.append("发现的问题：")
        for s in u["issues"]:
            lines.append(f"- {s}")
        lines.append("")
        lines.append("建议：调 context_clean 清理（免费），"
                     "或 context_compress 压缩（level 3 会调模型摘要）。")
    else:
        lines.append("[ok] 没发现明显冗余，上下文很干净。")
    return "\n".join(lines)
