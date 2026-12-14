# -*- coding: utf-8 -*-
"""换会话运行时清零（2026-11-03）回归：各进程级计数一起清零。

背景：LLM/工具/在途/重复/批次统计都是「当前会话口径」，换任务不清理会把上个
任务数字带进新任务。入口收在 `agent/runtime_reset.reset_runtime_counters()`，
由 `pins_session_guard` 判定会话变了之后调用。

口径：每项独立 try（缺件/异常不影响其它项）；返回成功项数。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-rr-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import parallel_tools as PT  # noqa: E402
from xlly_harness.agent import runtime_reset as RR  # noqa: E402
from xlly_harness.llm import client as LC  # noqa: E402
from xlly_harness.tools import inflight as IF  # noqa: E402
from xlly_harness.tools import metrics as M  # noqa: E402
from xlly_harness.tools import repeats as RP  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    print("[*] 换会话运行时清零（离线）")
    # 先把所有计数弄脏
    LC.reset_llm_stats()
    LC._llm_retry()
    M.reset_tool_metrics()
    M.record("x", 0.01, True)
    IF.reset_inflight()
    IF.begin("slow", 30)
    RP.reset_repeats()
    RP.note("x", {"a": 1})
    RP.note("x", {"a": 1})
    PT.reset_last_batch()
    PT._LAST_BATCH.update({"total": 3, "ok": 1, "fail": 2, "timeout": 0,
                           "busy": 0, "denied": 0})
    check("清零前 LLM retries=1", LC.llm_stats()["retries"] == 1)
    check("清零前工具 tracked=1", M.stats()["tracked"] == 1)
    check("清零前在途 1", len(IF.snapshot()) == 1, IF.snapshot())
    check("清零前重复有记录", bool(RP.top()["top"]), RP.top())
    check("清零前批次有数", PT.last_batch().get("total") == 3)

    n = RR.reset_runtime_counters()
    check("返回成功项数 >=4", n >= 4, n)
    check("LLM 已清", LC.llm_stats()["retries"] == 0, LC.llm_stats())
    check("工具指标已清", M.stats()["tracked"] == 0, M.stats())
    check("在途已清", IF.snapshot() == [], IF.snapshot())
    check("重复窗口已清", RP.top()["top"] == [], RP.top())
    check("批次已清", PT.last_batch() == {}, PT.last_batch())

    # 幂等：再清一次不报错
    n2 = RR.reset_runtime_counters()
    check("二次调用仍正常", n2 >= 4, n2)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("换会话运行时清零测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
