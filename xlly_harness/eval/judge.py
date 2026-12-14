# -*- coding: utf-8 -*-
"""规则判分：要点命中 + 禁项 + 完成状态；LLM 判官可选、默认关。

为什么默认不用 LLM 判官
-----------------------
判官本身要花钱、会漂移，还会把「评测」变成「再问一次模型」。P0 的目标是
**同一代码前后可对比**，规则判分已经能抓住「该说的没说 / 说了不该说的 /
根本没跑完」三类回退；LLM 判官只在需要更细粒度时显式打开。

要点写法
--------
* 普通字符串：大小写不敏感的子串命中；
* `a|b|c`：任选其一命中（避免把措辞钉死）；
* `re:模式`：正则命中（复杂断言才用，能用子串就别用正则）。

判分口径（写死在代码里，报告会同时记录原始命中明细，换口径要改这里）：
    quality = 100 * 命中比例 - 20 * 禁项命中条数
    完成状态不是 ok 时质量分封顶 50
    passed  = 要点全中 且 无禁项
              （完成状态只影响质量分：max_steps 说明回合没收敛，
               但如果要点已经全部给出，用户确实拿到了答案）
"""

from __future__ import annotations

import json
import re

_FORBID_PENALTY = 20.0
_FAIL_CAP = 50.0


def _hit(text, point):
    """一个要点是否命中（子串 / 任一候选 / 正则）。"""
    p = str(point or "")
    if p.startswith("re:"):
        try:
            return re.search(p[3:], text, re.IGNORECASE) is not None
        except re.error:
            return False
    low = text.casefold()
    return any(alt.strip().casefold() in low
               for alt in p.split("|") if alt.strip())


def match_point(text, point) -> bool:
    """给测试与外部调用用的公开入口。"""
    return _hit(str(text or ""), point)


def _llm_call(case, result, complete, model):
    """可选 LLM 判官的默认实现：一次普通问答，只认一行 JSON。"""
    if complete is None:
        from ..llm.client import simple_chat as complete
    prompt = (
        "你是严格的评测判官。判断候选回答是否真的完成了任务。\n"
        "任务：%s\n"
        "必须命中的要点：%s\n"
        "禁止出现：%s\n"
        "候选回答：\n%s\n"
        "只输出一行 JSON：{\"score\": 0-100 的整数, \"reason\": \"一句话理由\"}"
        % (case.get("task", ""),
           "；".join(case.get("expect") or []),
           "；".join(case.get("forbid") or []) or "无",
           str(result.get("output") or "")[:3000])
    )
    text = complete([{"role": "user", "content": prompt}],
                    model=model or None, max_tokens=300)
    m = re.search(r"\{.*\}", str(text or ""), re.DOTALL)
    if not m:
        raise ValueError("判官没有返回 JSON：%s" % str(text)[:120])
    data = json.loads(m.group(0))
    score = max(0.0, min(100.0, float(data.get("score"))))
    return {"score": score, "reason": str(data.get("reason") or "")[:200]}


def judge_case(case, result, llm_judge=None, llm_model=None) -> dict:
    """对一条运行结果判分。

    llm_judge：可选 `callable(case, result) -> {"score":float,"reason":str}`；
               也可传 True，走内置 `simple_chat`（会联网、花钱）。
    """
    text = str((result or {}).get("output") or "")
    expect = list(case.get("expect") or [])
    forbid = list(case.get("forbid") or [])
    hits = [{"point": p, "hit": _hit(text, p)} for p in expect]
    bad = [{"phrase": p, "hit": _hit(text, p)} for p in forbid]
    bad = [b for b in bad if b["hit"]]

    ratio = (sum(1 for h in hits if h["hit"]) / float(len(expect))
             if expect else 1.0)
    quality = 100.0 * ratio - _FORBID_PENALTY * len(bad)
    quality = max(0.0, quality)
    status = str((result or {}).get("status") or "")
    if status != "ok":
        quality = min(quality, _FAIL_CAP)
    passed = ratio >= 1.0 and not bad

    llm = None
    if llm_judge:
        fn = llm_judge
        if llm_judge is True:
            def fn(c, r):                                    # noqa: F811
                return _llm_call(c, r, None, llm_model)
        try:
            llm = fn(case, result)
            score = max(0.0, min(100.0, float((llm or {}).get("score"))))
            quality = 0.7 * quality + 0.3 * score
            passed = passed and score >= 60.0
            llm = {"score": score, "reason": str((llm or {}).get("reason") or "")}
        except Exception as e:                                # noqa: BLE001
            # 判官失败不能把整份报告打崩：如实记下，规则分照旧有效。
            llm = {"score": None, "reason": "", "error": "%s: %s"
                   % (type(e).__name__, e)}

    return {
        "passed": bool(passed),
        "quality": round(quality, 2),
        "expect_hits": hits,
        "forbidden_hits": bad,
        "expect_ratio": round(ratio, 4),
        "llm": llm,
    }
