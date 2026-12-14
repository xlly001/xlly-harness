# -*- coding: utf-8 -*-
"""换会话时的运行时计数清零（2026-11-03，从 agent/loop 抽出）。

这些统计都是**进程级、单会话口径**：换任务后继续累计会把上个任务的数字带进
新任务，让「重试 N 次 / Top 工具 / 重复调用」失去意义。入口只有一个：
`pins_session_guard` 判定会话变了之后调 `reset_runtime_counters()`。

每项独立 try：任何一个模块缺件/异常都不影响其它清理，也不阻断回合。
"""
from __future__ import annotations


def _each():
    """(说明, 导入路径, 函数名) 清单；顺序无关。"""
    return (
        ("llm-stats", "xlly_harness.llm.client", "reset_llm_stats"),
        ("tool-metrics", "xlly_harness.tools.metrics", "reset_tool_metrics"),
        ("tool-inflight", "xlly_harness.tools.inflight", "reset_inflight"),
        ("tool-repeats", "xlly_harness.tools.repeats", "reset_repeats"),
        ("batch", "xlly_harness.agent.parallel_tools", "reset_last_batch"),
    )


def reset_runtime_counters():
    """清零当前会话的运行时计数；返回成功执行的项数。"""
    ok = 0
    for tag, mod, fn in _each():
        try:
            m = __import__(mod, fromlist=[fn])
            getattr(m, fn)()
            ok += 1
        except Exception as e:                               # noqa: BLE001
            try:
                from ..quiet import note as _qnote
                _qnote(e, "agent/runtime_reset:%s" % tag)
            except Exception:                                # noqa: BLE001
                pass
    return ok
