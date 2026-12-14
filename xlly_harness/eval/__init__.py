# -*- coding: utf-8 -*-
"""XLLY agent 能力评估闭环（P0）。

为什么要有它
------------
`tests/` 的 260 多项全是**工程正确性**（路由能起、文件能写、渲染不崩）；
2026-10-30/31 改了三处直接决定行为的配置（system prompt 删 5,597 字符、
`max_context_chars` 100 万 → 20 万、压缩改热前缀回放），验证手段却只有
工程测试与字符模拟——**没有一个测试回答「回答质量有没有变差」**。

本包补的是「改动可对比」：同一批任务、同一套规则判分，跑两次就能看到
质量 Δ 与 token Δ。它不做通用 benchmark（HumanEval 那类），也不追求绝对
分数，只做**回归对比**。

四个模块（与《Agent 能力开发计划 2026-10-31》P0 一一对应）：
    caselib.py  读 cases/*.json，校验字段（任务、要点、禁项、预算）
    runner.py   跑一条 case：复用 run_agent，记录 output/tokens/steps/用时
    judge.py    规则判分（要点命中 + 禁词 + 完成状态）+ 可选 LLM 判官（默认关）
    score.py    汇总 / 落盘 / 两份报告 diff

零第三方运行时依赖；测试走桩件，不联网、不花钱。
"""

from .caselib import (CaseError, DEFAULT_CASES_DIR, load_cases,
                      select_cases, validate_case)
from .judge import judge_case, match_point
from .runner import code_fingerprint, run_case, run_cases
from .score import (SCHEMA, build_report, diff_reports, format_diff,
                    load_report, save_report, summarize)

__all__ = [
    "CaseError", "DEFAULT_CASES_DIR", "load_cases", "select_cases",
    "validate_case", "judge_case", "match_point", "code_fingerprint",
    "run_case", "run_cases", "SCHEMA", "build_report", "diff_reports",
    "format_diff", "load_report", "save_report", "summarize",
]
