# -*- coding: utf-8 -*-
"""CLI 轨迹命令 `/trace` 的接线测试。

由来（本轮从孤儿清单挖出）：轨迹的**写端早就接着**（`agent/loop.py:1043` 每轮
`start_trace`），Web 也有 `/v1/traces`，`growth/reflector` 还拿轨迹学教训 ——
**唯独 CLI 没有入口**：`trace/viewer.load_and_render` 与 `trace/replay.replay`
一直零调用。本用例钉住接上之后的四条路径 + 两种"找不到"的如实回答。

跑在临时 XLLY_DATA 下（TRACE_DIR 随之落在临时目录），不碰真实数据、不联网。
运行：python tests/trace_cli_test.py
"""
import atexit
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-trace-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, _TMP)
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.trace import recorder as REC        # noqa: E402
from xlly_harness.cli import slash_commands as SC     # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    print("[T1] 列表：今天还没有轨迹时要如实说没有")
    out0 = SC.run_command_capture(None, "/trace")
    check("如实说没有", "还没有轨迹" in out0, out0.strip()[:80])

    print("\n[T2] 造一条真轨迹（用递归器自己的 API）")
    tid = REC.start_trace(name="测试回合")
    REC.event("user_message", {"text": "你好"})
    REC.event("tool_call", {"name": "read_file", "args_str": "{}"})
    REC.event("assistant_message", {"text": "看完了"})
    REC.end_trace("ok")
    check("trace 文件能读回", len(REC.load_trace(tid)) >= 4, len(REC.load_trace(tid)))
    check("列表里有它", tid in REC.list_traces(), REC.list_traces()[:3])

    print("\n[T3] /trace 列出（含 id 与名字）")
    out1 = SC.run_command_capture(None, "/trace")
    check("列出条数", "1 条" in out1, out1.strip()[:100])
    check("显示 id", tid in out1, out1.strip()[:120])
    check("显示名字", "测试回合" in out1, out1.strip()[:120])
    check("提示怎么看", "replay" in out1, out1.strip()[-120:])

    print("\n[T4] /trace <id> 渲染树（viewer.load_and_render 不再是死代码）")
    out2 = SC.run_command_capture(None, "/trace " + tid)
    check("渲染出内容", len(out2.strip()) > 0, out2.strip()[:80])
    check("不是「找不到」", "找不到" not in out2, out2.strip()[:80])

    print("\n[T5] /trace replay <id> 按序回放（默认不逐步，不阻塞）")
    out3 = SC.run_command_capture(None, "/trace replay " + tid)
    check("有回放标题", "回放" in out3, out3.strip()[:100])
    check("有用户消息", "你好" in out3, out3.strip()[:160])
    check("有工具调用", "read_file" in out3, out3.strip()[:200])
    check("默认不逐步（不会卡在 input）", "Enter 继续" not in out3, out3.strip()[:120])

    print("\n[T6] 两种「找不到」都要如实回答")
    out4 = SC.run_command_capture(None, "/trace __no_such_trace__")
    check("看不存在 -> 找不到", "找不到" in out4, out4.strip()[:90])
    out5 = SC.run_command_capture(None, "/trace replay __no_such_trace__")
    check("回放不存在 -> 找不到", "找不到" in out5, out5.strip()[:90])
    out6 = SC.run_command_capture(None, "/trace --day 1999-01-01")
    check("往日没有 -> 如实说没有", "还没有轨迹" in out6, out6.strip()[:90])

    print("\n[T7] 命令要能被发现（在 help/补全清单里）")
    from xlly_harness.cli import completion as CP
    check("/trace 在清单里", "/trace" in CP.commands(),
          [c for c in CP.commands() if "trace" in c])

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("轨迹 CLI 测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
