# -*- coding: utf-8 -*-
"""计划/目标模式的显示必须与 build 同构（用户 bug 回归）。

[2026-10-22 用户反馈]「两个模式使用后主画面啥动静都没有，不知道 agent 在干什么」
根因：plan/goal/team 的输入被直接交给 `/v1/mode/*` 引擎，引擎在服务端后台跑，
TUI 只剩一条进度面板——没有思考、没有工具调用、没有正文流。

修法（模式只在内部生效）：
  · 提交普通回合，文本带 `/plan` `/team` 前缀由服务端注入模式约束；
  · 目标模式走服务端引擎（`/v1/mode/goal`），TUI 只轮询进度；
  · 因此思考/工具/正文全部走与 build 相同的 `apply_event` 流。

这个测试钉住：
  1. plan/goal 提交的是普通回合（前缀 + 不调 /v1/mode/*）；
  2. 流式事件（思考/工具/正文）真的渲染进对话区；
  3. 用户消息按原文回显（不显示内部前缀）；
  4. 目标模式由引擎驱动：调 /v1/mode/goal、Esc 调 /v1/mode/stop，无客户端循环。

运行：python tests/tui_mode_display_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from _testpath import ROOT as _R  # noqa: E402,F401
from xlly_harness.cli import ui_spec as U    # noqa: E402
from xlly_harness.cli import tui_app as V    # noqa: E402
from tui_app_test import _app, _drain        # noqa: E402

FAILS = []
EVENTS = [
    ("reasoning", {"text": "先看 README 再动手"}),
    ("thinking_done", {}),
    ("tool_call", {"name": "read_file", "args": {"path": "README.md"}, "id": "c1"}),
    ("tool_result", {"id": "c1", "ok": True, "elapsed": 0.2,
                     "preview": "# XLLY"}),
    ("content", {"text": "这是本轮正文，计划已写好"}),
    ("end", {"status": "ok"}),
]


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _frame(st):
    return "\n".join(U.plain(x) for x in V.render_frame(st, 100, 30))


def _assert_build_like(tag, app, client, prefix):
    chats = list(getattr(client, "chats", []) or [])
    text = str(chats[0][0] if chats else "")
    check("%s 走普通回合（%s 前缀）" % (tag, prefix), text.startswith(prefix), text)
    check("%s 不调模式引擎" % tag,
          not any(str(p).startswith("/v1/mode/") for _m, p in client.reqs),
          client.reqs[-6:])
    check("%s 用户消息按原文回显" % tag,
          any(m.kind == "user" and m.text == "帮我规划一下这个功能"
              for m in app.st.msgs),
          [m.text for m in app.st.msgs if m.kind == "user"][-1:])
    frame = _frame(app.st)
    check("%s 思考块进入对话区" % tag, "思考" in frame, frame[:80])
    check("%s 工具调用进入对话区" % tag,
          ("README.md" in frame) or ("read_file" in frame), frame[:120])
    check("%s 正文流进入对话区" % tag, "这是本轮正文" in frame)


def main():
    print("\n[T1] 计划模式：普通回合 + /plan 前缀，流式显示同 build")
    app, client, _term = _app(events=list(EVENTS))
    app.st.connected = True
    app.st.agent_mode = "plan"
    app.submit("帮我规划一下这个功能")
    _drain(app)
    _assert_build_like("plan", app, client, "/plan ")
    check("plan 不进引擎进度面板", app.st.goal_active is None,
          app.st.goal_active)

    print("\n[T2] 目标模式：服务端引擎 + 用户目标回显")
    app2, client2, _t2 = _app(events=list(EVENTS))
    app2.st.connected = True
    app2.st.agent_mode = "goal"
    app2.submit("帮我规划一下这个功能")
    check("goal 调服务端引擎 /v1/mode/goal",
          any(p == "/v1/mode/goal" for _m, p in client2.reqs), client2.reqs[-6:])
    check("goal 不发普通聊天回合", not client2.chats, client2.chats)
    check("goal 不再有客户端自驱循环",
          getattr(app2, "_goal_loop", None) is None)
    check("goal 用户消息按原文回显",
          any(m.kind == "user" and m.text == "帮我规划一下这个功能"
              for m in app2.st.msgs),
          [m.text for m in app2.st.msgs if m.kind == "user"][-1:])
    check("goal 显示目标进度面板",
          bool(app2.st.goal_active) and app2.st.goal_active.get("label") == "目标",
          app2.st.goal_active)

    print("\n[T3] 目标模式：引擎状态轮询 → 面板/结束")
    def _status_active(method, path, payload=None, timeout=30, **kw):
        if path == "/v1/mode/status":
            return {"active": {"kind": "goal", "jid": "j1"},
                    "goal": {"state": "GOAL_IN_PROGRESS", "steps_executed": 4,
                             "tokens": 2345, "reason": "",
                             "selfdrive": {"round": 3, "max_rounds": 20}}}
        return {"ok": True, "events": [], "offset": 0}
    client2._req = _status_active
    app2._poll_goal()
    check("轮询更新轮次/步数",
          app2.st.goal_active.get("round") == 3
          and app2.st.goal_active.get("steps") == 4, app2.st.goal_active)

    def _status_done(method, path, payload=None, timeout=30, **kw):
        if path == "/v1/mode/status":
            return {"active": None,
                    "goal": {"state": "GOAL_DONE", "reason": "证据校验通过"}}
        return {"ok": True, "events": [], "offset": 0}
    client2._req = _status_done
    app2._poll_goal()
    check("结束后清除运行态", app2.st.goal_active is None)
    check("结束状态如实提示",
          any("GOAL_DONE" in m.text for m in app2.st.msgs
              if m.kind == "notice"),
          [m.text for m in app2.st.msgs if m.kind == "notice"][-2:])

    print("\n[T4] 目标模式：Esc = 请求引擎停止")
    app3, client3, _t3 = _app(events=[])
    app3.st.connected = True
    app3.st.agent_mode = "goal"
    app3.submit("跑一遍测试")
    app3.interrupt()
    check("Esc 请求引擎停止 /v1/mode/stop",
          any(p == "/v1/mode/stop" for _m, p in client3.reqs),
          client3.reqs[-6:])
    check("Esc 后目标面板收起", app3.st.goal_active is None,
          app3.st.goal_active)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("模式显示回归测试全部通过（plan/goal 与 build 同构）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
