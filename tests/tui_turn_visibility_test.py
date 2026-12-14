#!/usr/bin/env python3
"""TUI 回合可见性回归：budget 金额不许丢 / 状态行头部必须跟随真实阶段。

[2026-10-26 专家团] 这三条都是"界面在说谎"级别的缺陷，原来全绿是因为
没有任何断言覆盖它们：

1. `budget` 事件键名全线对不上
   服务端 `agent/loop.py` 发 ``{"level","spent","limit"}``，
   `tui_events` 却读 ``text/message/warning`` —— 三个键都不存在，于是兜底
   成字面量 ``budget``。用户只看到一行「! budget」，**花了多少钱全丢**。

2. 状态行头部恒为「思考中」
   `_streaming_line` 只看「最后一条是不是 assistant」，于是工具执行中、
   **尤其服务端在等你回答时**都写「思考中 Ns · 已 Ns 无新内容（模型在算或
   已卡住）」—— 用户可能在等一个其实在等自己的回合。

3. `tools_planned` 每步往对话塞一条 notice
   实测连发 4 次对话区 +4 条，20 步回合会堆 20 行噪音顶走正文。
"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("XLLY_TUI_OFFLINE", "1")
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_turn_status_")

from xlly_harness.cli import tui_app as V          # noqa: E402
from xlly_harness.cli import ui_spec as U          # noqa: E402
from xlly_harness.cli.tui_loop import App          # noqa: E402


def _fresh(phase=None, tool=None, elapsed=90.0):
    app = App()
    st = app.st
    st.msgs = [V.Msg("assistant", "hi")]
    st.streaming = True
    st.stream_t0 = time.time() - elapsed
    if phase is not None:
        st.turn_phase = phase
    if tool is not None:
        st.tool_name = tool
        st.tool_t0 = time.time() - 45.0
    return app, st


def _head(st):
    lines = V._streaming_line(st, 100)
    if not lines:
        return ""
    plain = U.plain(lines[0])
    return plain.split("  ·  ")[0].strip()


def main():
    ok = fail = 0

    def check(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
        else:
            fail += 1
            print("  [FAIL] %s  %r" % (name, detail))

    # ---- 1. budget 金额必须出现 ----
    print("[1] budget 事件：金额/上限不许丢")
    for data, want in (
        ({"level": "over", "spent": 5.42, "limit": 5.0}, ("5.42", "5.00")),
        ({"level": "warn", "spent": 4.1, "limit": 5.0}, ("4.10", "5.00")),
    ):
        app = App()
        app.st.msgs = []
        app.apply_event("budget", data)
        txt = app.st.msgs[-1].text if app.st.msgs else ""
        for w in want:
            check("budget %s 文案含 %s" % (data["level"], w), w in txt, txt)
        check("budget %s 不是裸事件名" % data["level"], txt.strip() != "budget",
              txt)
    app = App()
    app.st.msgs = []
    app.apply_event("budget", {"level": "over"})
    txt = app.st.msgs[-1].text if app.st.msgs else ""
    check("字段缺失时给可读文案而非裸名", txt != "budget" and "预算" in txt, txt)

    # ---- 2. 状态行头部跟随真实阶段 ----
    print("[2] 状态行头部跟随 turn_phase")
    cases = (
        ("tool", "run_shell", ("执行", "run_shell"), ("思考中", "卡住")),
        ("asking", None, ("等你", "确认"), ("思考中", "卡住", "无新内容")),
        ("waiting_first", None, ("等首字",), ("思考中",)),
        ("thinking", None, ("思考中",), ("还在输出",)),
        ("streaming", None, ("还在输出",), ("思考中",)),
    )
    for phase, tool, must, mustnot in cases:
        app, st = _fresh(phase, tool)
        head = _head(st)
        for m in must:
            check("%s 头部含「%s」" % (phase, m), m in head, head)
        for n in mustnot:
            check("%s 头部不含「%s」" % (phase, n), n not in head, head)

    # 「在等你」时绝不能说成「模型在算或已卡住」——这是最伤的一条
    app, st = _fresh("asking")
    st.last_event_ts = time.time() - 88
    body = U.plain(V._streaming_line(st, 100)[0])
    check("asking 不出现「模型在算或已卡住」", "模型在算或已卡住" not in body, body)
    check("asking 明示轮到用户", "轮到你" in body, body)

    # ---- 3. tools_planned 不刷屏 ----
    print("[3] tools_planned 不进对话（除非开工具详情）")
    app = App()
    app.st.msgs = []
    app.st.show_tool_detail = False
    for _ in range(4):
        app.apply_event("tools_planned", {"names": ["read_file", "grep"]})
    check("连发 4 次对话不增长", len(app.st.msgs) == 0, len(app.st.msgs))
    check("阶段行显示计划", "将调用" in app.st.phase, app.st.phase)

    app2 = App()
    app2.st.msgs = []
    app2.st.show_tool_detail = True
    app2.apply_event("tools_planned", {"names": ["read_file"]})
    check("开了详情才落成消息", len(app2.st.msgs) == 1, len(app2.st.msgs))

    print("\n通过 %d / 失败 %d" % (ok, fail))
    if fail:
        print("TUI 回合可见性回归失败")
        return 1
    print("TUI 回合可见性回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
