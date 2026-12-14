# -*- coding: utf-8 -*-
"""P1 语义重要度：折叠前先保结论行（从 `agent/context.py` 下沉）。

为什么需要（2026-10-31《Agent 能力开发计划》P1）：
  `clean()` / `_squeeze_old_tools()` 原先只按**字符数**动手：一条 5000 字符的
  工具输出里，可能只有一行「根因是配置缺失」有价值，其余都是过程日志。
  旧逻辑保留头 1200 + 尾 500，恰好把这行结论折进中间 —— 模型看不到根因，
  只看到一堆进度日志。这里用纯规则给消息打分，并把命中结论词的**行**从
  中部抽出来写回折叠标记，做到"先保命、再省字符"。

为什么单独成模块（2026-11-03 预算收口）：
  `agent/context.py` 顶到 1200 行文件预算；这组逻辑只被 clean/折叠调用，
  依赖 context 的 `content_text/tool_head/tool_tail` 用**函数内懒导入**取，
  因此放这里不会形成导入环（context 顶部 import 本模块是安全的）。

结论词表不另写一份：`compact._PIN_HINTS` 已经是压缩钉子用的单一事实源，
这里懒加载复用它；导入失败时用同值兜底（只防循环导入/半初始化）。
"""
from __future__ import annotations

import re

_FALLBACK_PIN_HINTS = ("结论", "因此", "所以", "根因", "原因是", "已修复",
                       "已解决", "决定", "方案是", "关键", "注意", "务必",
                       "不要", "必须", "禁止", "以后", "约定")
_PIN_HINTS_CACHE = {"value": None}
#: 强结论词：先挑这些行；不够 3 条再用弱提示词补齐（避免被「注意」刷屏）
_STRONG_PIN_HINTS = ("结论", "因此", "所以", "根因", "原因是", "已修复",
                     "已解决", "方案是", "决定")
#: 路径与数字：计划里的重要度信号（"是否含路径与数字"）
_PATH_RE = re.compile(
    r"(?i)(?:[A-Za-z]:)?[A-Za-z0-9_./\\-]+\."
    r"(?:py|md|json|toml|yaml|yml|go|js|ts|tsx|vue|sh|bat|cmd|ps1|"
    r"txt|ini|cfg|log|db|sql|html|css)")
_NUM_RE = re.compile(r"[0-9]")
#: 副作用大的工具：结果里更可能埋着"改了什么/为什么失败"的结论
_HEAVY_TOOLS = ("write_file", "edit_file", "apply_patch", "run_shell",
                "run_shell_bg")
_POINTER_RE = re.compile(r"完整输出：([^\s）)]+)")


def _ctx():
    """延迟取 agent.context（避免导入环；半初始化时调用方会兜底）。"""
    from . import context as _c
    return _c


def conclusion_hints() -> tuple:
    """结论词表：优先复用 compact 的 `_PIN_HINTS`（单一事实源）。"""
    val = _PIN_HINTS_CACHE["value"]
    if val is None:
        try:
            from .compact import _PIN_HINTS as _h
            val = tuple(_h)
        except Exception:                                    # noqa: BLE001
            val = _FALLBACK_PIN_HINTS
        _PIN_HINTS_CACHE["value"] = val
    return _PIN_HINTS_CACHE["value"]


def importance(msg) -> int:
    """消息重要度 0~3（纯规则，不调模型）。

    打分：角色 + 结论词 + 路径 + 数字 + 重工具名，逐项累加后封顶 3。
    ≥2 视为"值得保命"：折叠长工具结果时它的结论行不会被折掉。
    """
    if not isinstance(msg, dict):
        return 0
    text = _ctx().content_text(msg)
    role = msg.get("role")
    score = 0
    if role in ("assistant", "user", "system") and text.strip():
        score += 1
    if any(h in text for h in conclusion_hints()):
        score += 2
    if _PATH_RE.search(text):
        score += 1
    if _NUM_RE.search(text):
        score += 1
    names = []
    if isinstance(msg.get("name"), str):
        names.append(msg["name"])
    for tc in (msg.get("tool_calls") or []):
        fn = (tc or {}).get("function") or {}
        if fn.get("name"):
            names.append(str(fn["name"]))
    if any(n in _HEAVY_TOOLS for n in names):
        score += 1
    return max(0, min(3, score))


def _conclusion_lines(text, limit=3, width=180) -> list:
    """从中部抽结论行：强结论词优先，弱提示词补齐；同一行不重复。"""
    hints = conclusion_hints()
    strong = [h for h in _STRONG_PIN_HINTS if h in hints] or list(_STRONG_PIN_HINTS)
    weak = [h for h in hints if h not in strong]
    picked_strong, picked_weak = [], []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if len(line) > width:
            line = line[:width - 1] + "…"
        if line in picked_strong or line in picked_weak:
            continue
        if any(h in line for h in strong):
            picked_strong.append(line)
        elif any(h in line for h in weak):
            picked_weak.append(line)
        if len(picked_strong) >= limit:
            break
    out = picked_strong[:limit]
    if len(out) < limit:
        out += picked_weak[:limit - len(out)]
    return out


def fold_tool_text(text, head=None, tail=None) -> tuple:
    """折叠长工具输出，返回 `(新文本, 保留的结论行数)`。

    与旧版的区别只在有结论行时：标记里写明**保留了哪些行**，并把它们
    重新放回文本；没有结论行时输出与旧版逐字一致（减少回归面）。
    """
    _c = _ctx()
    text = str(text or "")
    h = _c.tool_head() if head is None else int(head)
    t = _c.tool_tail() if tail is None else int(tail)
    if t < 0:
        t = 0
    if len(text) <= h + t:
        return text, 0
    mid = text[h:len(text) - t] if t else text[h:]
    pins = _conclusion_lines(mid)
    ptr = ""
    m = _POINTER_RE.search(text)
    if m:
        p = m.group(1)
        if p not in text[:h] and p not in text[-t:]:
            ptr = p
    pin_chars = sum(len(p) + 3 for p in pins)
    omitted = max(0, len(text) - h - t - pin_chars)
    notes = []
    if pins:
        notes.append("已保留结论行：" + " ｜ ".join(pins))
    if ptr:
        notes.append("完整输出：" + ptr)
    extra = ("；" + "；".join(notes)) if notes else ""
    marker = "\n...（中间省略 %d 字符%s）...\n" % (omitted, extra)
    kept = text[:h] + marker + (text[-t:] if t else "")
    if len(kept) >= len(text):
        return text, 0
    return kept, len(pins)
