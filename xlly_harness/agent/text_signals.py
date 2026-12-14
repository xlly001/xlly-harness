# -*- coding: utf-8 -*-
"""纯文本 / 用量信号（从 `agent/loop.py` 抽出，无副作用）。

[2026-10-27 0.44.2 拆内核第一刀]
这些函数只依赖参数与标准库：不碰 hook、不读配置、不写文件。
抽出来后 `agent/loop.py` 只保留编排与事件；对外仍经 loop.py 的 `_` 别名暴露，
现有测试（如 `metering_test` 的 `L._usage_tokens`）不需要改。
"""
from __future__ import annotations

import re
from collections import Counter

# ── 退化检测阈值（原 loop.py 常量，语义不变）─────────────────────────────
_DEGRADE_WINDOW = 200      # 滑动窗口字符数
_DEGRADE_AVG = 4           # 单句平均长度低于此值算退化
_DEGRADE_SHORT = 6         # 短句判定阈值（字符）
_DEGRADE_RATIO = 0.7       # 短句占比高于此值算退化
_DEGRADE_TOP_RATIO = 0.5   # 最高频句占比高于此值才算退化
_DEGRADE_REPEAT_RATIO = 0.8  # 整块被同一短模式重复覆盖的比例阈值
_DEGRADE_MIN_SENTS = 5     # 句子太少不判，避免误伤正常短思考
_DEGRADE_MIN_CHARS = 20    # 窗口样本下限
_DEGRADE_MIN_SINGLE = 10   # 单字行数量下限
_DEGRADE_SINGLE_RATIO = 0.9  # 单字行占比高于此值算退化


def last_assistant_text(history):
    """取历史里最后一条有正文的 assistant 消息（预算用尽时用它收尾）。"""
    for m in reversed(history or []):
        if isinstance(m, dict) and m.get("role") == "assistant":
            c = m.get("content")
            if isinstance(c, str) and c.strip():
                return c.strip()
    return ""


def usage_tokens(u):
    """从 `_usage` 字典里取 token 总数：短键与接口原名都认。

    [2026-10-10 fix] 生产者 client.py 给的是 total / prompt / completion，
    消费者这里曾经只读 total_tokens / prompt_tokens / completion_tokens，
    一个都不存在，累计值恒为 0。抽成独立函数是为了可测。
    """
    if not isinstance(u, dict):
        return 0

    def _i(k):
        try:
            return int(u.get(k) or 0)
        except Exception:
            return 0

    _tot = _i("total_tokens") or _i("total")
    if _tot:
        return _tot
    return ((_i("prompt_tokens") or _i("prompt"))
            + (_i("completion_tokens") or _i("completion")))


def claims_done(text):
    """这条答复是不是在**声称已经做完**（用于"空手结束"闸）。

    [2026-10-16 新增·用户实测] 典型形态是整轮没调任何工具、答复却写着
    "已完成/已修复/已解决"。这里只认明确的完成断言，不认"我建议/可以去"。
    纯函数，便于单测。
    """
    t = str(text or "")
    if not t:
        return False
    for pat in (r"已完成", r"已经完成", r"已修复", r"已解决", r"已处理", r"已改好",
                r"已搞定", r"搞定了", r"弄好了", r"修好了", r"已生效", r"已就绪",
                r"全部(完成|通过|搞定)", r"✅", r"\bdone\b", r"\bfixed\b"):
        if re.search(pat, t, re.I):
            return True
    return False


def degrade_sentences(text):
    """粗分句，供退化检测统计用。

    两种切法：
      1. 常规——按标点与空白切；
      2. 同一字符连续超过 6 个时（如「做做做做做做做」），逐字切开。
         不切开的话它就是一整句，按平均长度看完全正常，检测不到退化。
    """
    parts = []
    for chunk in re.split(r"[\n。！？；，、,;!?\s]+", text or ""):
        if not chunk:
            continue
        if len(chunk) > 6 and len(set(chunk)) <= 2:
            # 整块都是同一两个字符（「做做做做…」）：逐字切开
            parts.extend(list(chunk))
            continue
        if len(chunk) > 12:
            # 长块末尾挂着连续重复（「…可执行等等等等」）：把重复段切出来。
            m = re.search(r"(.)\1{4,}", chunk)
            if m:
                head = chunk[:m.start()]
                if head:
                    parts.append(head)
                parts.extend(list(chunk[m.start():]))
                continue
        parts.append(chunk)
    return parts


def repeat_ratio(text, max_pat=12, min_rep=3):
    """整块文本被「同一个短模式反复重复」覆盖的比例（0~1）。

    覆盖「做做做等sleep做做做等sleep…」这类没有分隔符的循环输出——
    按标点分句它是一整句，短句统计完全看不出问题，但重复度是 100%。
    """
    n = len(text)
    if n < max_pat:
        return 0.0
    best = 0
    for plen in range(2, min(max_pat, n // min_rep) + 1):
        pat = text[:plen]
        cnt = 0
        i = 0
        while i + plen <= n and text[i:i + plen] == pat:
            cnt += 1
            i += plen
        if cnt >= min_rep:
            best = max(best, cnt * plen)
    return best / n


def guard_check_degrade(state):
    """退化判定：短句多**且高度重复**才算退化。

    判据（取最近 `_DEGRADE_WINDOW` 字符的滑动窗口）：
        单句平均长度 < `_DEGRADE_AVG`
        且 短句（≤ `_DEGRADE_SHORT` 字）占比 > `_DEGRADE_RATIO`
        且 最高频句子的占比 > `_DEGRADE_TOP_RATIO`

    第三条是必须的：只看「短」会误伤分步清单与代码片段。
    退化的本质是**重复**，所以用最高频句占比当判据。
    """
    window = state["buf"][-_DEGRADE_WINDOW:]
    if len(window) < _DEGRADE_MIN_CHARS:
        return False                      # 样本太少，不下判断

    # 判据二放最前：不依赖分句，专治「没有分隔符的循环输出」。
    if len(set(window)) <= 12 and repeat_ratio(window) >= _DEGRADE_REPEAT_RATIO:
        return True

    sents = degrade_sentences(window)
    if len(sents) < _DEGRADE_MIN_SENTS:
        return False

    # 判据三：单字行占比高（专治「单字行各不相同」的碎碎念）。
    _single = sum(1 for s in sents if len(s) == 1)
    if (_single >= _DEGRADE_MIN_SINGLE
            and _single / len(sents) > _DEGRADE_SINGLE_RATIO):
        return True

    avg = sum(len(s) for s in sents) / len(sents)
    short_ratio = sum(1 for s in sents if len(s) <= _DEGRADE_SHORT) / len(sents)
    top_ratio = Counter(sents).most_common(1)[0][1] / len(sents)
    # 判据一：短句多、且最高频句占比高（「短但各异」的正常思考会被挡下）
    return (avg < _DEGRADE_AVG and short_ratio > _DEGRADE_RATIO
            and top_ratio > _DEGRADE_TOP_RATIO)
