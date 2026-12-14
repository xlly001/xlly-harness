# -*- coding: utf-8 -*-
"""目标模式进度面板：运行时长 / 最近进度心跳 / 事件不再刷屏对话。

[2026-10-22 用户反馈] 目标引擎在服务端跑回合，TUI 只有「第 1 步 运行中」一行，
看起来像卡死；引擎的进度事件又被逐条塞进对话，变成一堆「无关内容」。
这里钉住三件事：
  1. 面板显示「已运行 mm:ss · 最近进度 Ns 前」+ 最后一条进度；
  2. 进度事件进面板滚动环，不再进对话（error 仍进对话）；
  3. /v1/mode/job 的 offset 必须推进，否则同一批事件会被反复处理。
运行：python tests/tui_goal_progress_test.py
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from xlly_harness.cli import tui_app as V       # noqa: E402
from tui_app_test import _app                   # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _plain(app, cols=100, rows=30):
    return "\n".join(V.U.plain(x) for x in V.render_frame(app.st, cols, rows))


def _goal(**kw):
    g = {"jid": "j1", "state": "GOAL_RUNNING", "label": "目标",
         "started": time.time() - 125, "steps": 2, "tokens": 1234,
         "last_event_at": time.time() - 3,
         "progress": ["第 1 步：检查 tui_loop 的轮询"]}
    g.update(kw)
    return g


def t1_elapsed_format():
    print("\n[T1] 时长格式化")
    check("12s", V._fmt_elapsed(12) == "12s", V._fmt_elapsed(12))
    check("3:05", V._fmt_elapsed(185) == "3:05", V._fmt_elapsed(185))
    check("1:02:03", V._fmt_elapsed(3723) == "1:02:03", V._fmt_elapsed(3723))
    check("负数兜底", V._fmt_elapsed(-5) == "0s", V._fmt_elapsed(-5))
    check("坏值兜底", V._fmt_elapsed("x") == "0s", V._fmt_elapsed("x"))


def t2_panel_alive():
    print("\n[T2] 运行中面板有「活着」的证据")
    app, _c, _t = _app()
    app.st.connected = True
    app.st.goal_active = _goal()
    text = _plain(app)
    check("显示已运行时长", "已运行 2:05" in text, text[-400:])
    check("显示最近进度", "最近进度" in text)
    check("显示最后一条进度", "检查 tui_loop 的轮询" in text, text[-400:])
    check("仍显示步数", "已执行 2 步" in text)

    app.st.goal_active = _goal(state="GOAL_PAUSED", reason="单步预算用尽")
    text = _plain(app)
    check("暂停时不显示运行时长", "已运行" not in text)
    check("暂停显示原因", "单步预算用尽" in text, text[-400:])
    check("暂停显示续跑提示", "/goal resume" in text)


def t3_poll_keeps_alive_fields():
    print("\n[T3] /v1/mode/status 轮询不能冲掉心跳字段")
    app, c, _t = _app()
    app.st.connected = True
    app.st.goal_active = _goal()
    started = app.st.goal_active["started"]
    prog = list(app.st.goal_active["progress"])

    def _req(method, path, payload=None, timeout=30, **kw):
        if "/v1/mode/status" in path:
            return {"active": {"jid": "j1", "kind": "goal"},
                    "goal": {"state": "GOAL_RUNNING", "steps_executed": 3,
                             "tokens": 9999,
                             "selfdrive": {"round": 2, "max_rounds": 20}}}
        return {"ok": True}
    c._req = _req
    app._poll_goal()
    g = app.st.goal_active or {}
    check("步数已刷新", g.get("steps") == 3, g.get("steps"))
    check("started 保留", g.get("started") == started, g.get("started"))
    check("progress 保留", g.get("progress") == prog, g.get("progress"))
    check("last_event_at 保留", bool(g.get("last_event_at")))


def t4_job_events_into_panel():
    print("\n[T4] 进度事件进面板滚动环，不刷屏对话")
    app, c, _t = _app()
    app.st.connected = True
    app.st.goal_active = _goal(progress=[])
    before = len(app.st.msgs)
    urls = []

    def _req(method, path, payload=None, timeout=30, **kw):
        urls.append(path)
        if "/v1/mode/job" in path:
            return {"events": [{"kind": "progress", "text": "第 2 步：跑 TUI 测试"},
                               {"kind": "tool", "text": "run_shell tui_app_test"}],
                    "offset": 9}
        return {"ok": True}
    c._req = _req
    app._goal_off = 0
    app._poll_goal_job(app.st.goal_active)
    g = app.st.goal_active
    check("进度进面板", g.get("progress", [])[-1] == "run_shell tui_app_test",
          g.get("progress"))
    check("last_event_at 已记录", bool(g.get("last_event_at")))
    check("对话没有被刷屏", len(app.st.msgs) == before,
          (before, len(app.st.msgs)))
    check("offset 推进", app._goal_off == 9, app._goal_off)

    # 第二次轮询必须从 offset=9 拉，不能重复同一批
    app._poll_goal_job(app.st.goal_active)
    check("第二次请求带 offset=9", any("offset=9" in u for u in urls), urls)


def t5_error_still_in_chat():
    print("\n[T5] error 事件仍进对话")
    app, c, _t = _app()
    app.st.connected = True
    app.st.goal_active = _goal()

    def _req(method, path, payload=None, timeout=30, **kw):
        return {"events": [{"kind": "error", "text": "引擎报错：连接超时"}],
                "offset": 3}
    c._req = _req
    app._poll_goal_job(app.st.goal_active)
    check("错误进对话",
          any(m.kind == "error" and "连接超时" in m.text for m in app.st.msgs),
          [m.text for m in app.st.msgs][-3:])


def t6_ask_user_opens_panel():
    print("\n[T6] ask_user 事件仍弹底部提问面板")
    app, c, _t = _app()
    app.st.connected = True
    app.st.goal_active = _goal()

    def _req(method, path, payload=None, timeout=30, **kw):
        return {"events": [{"kind": "ask_user", "text": "继续第 3 步吗？"}],
                "offset": 4}
    c._req = _req
    app._poll_goal_job(app.st.goal_active)
    check("提问面板已弹出", bool(app.st.ask),
          app.st.ask and app.st.ask.get("question"))
    check("问题文本正确",
          bool(app.st.ask) and "继续第 3 步" in str(app.st.ask.get("question")))


def t7_running_history_refill():
    print("\n[T7] 目标运行中增量回填回合产出")
    app, c, _t = _app()
    app.st.connected = True
    raw = [{"role": "user", "content": "第 1 轮：检查 tui_loop"},
           {"role": "assistant", "content": "第 1 轮产出：发现 3 个问题"}]
    c.history = lambda name=None: {"messages": list(raw)}
    c._req = lambda *a, **k: {"ok": True}

    app._goal_text = "检查 TUI 模块并修 bug"
    app._goal_hist_ready = False
    app._goal_hist_n = 0
    app.st.msgs = [V.Msg("user", app._goal_text)]
    app._goal_history_sync()          # 第一枪只建立基线
    check("基线不重复加载", len(app.st.msgs) == 1, len(app.st.msgs))
    check("基线已记录", app._goal_hist_n == 2, app._goal_hist_n)

    app._goal_history_sync()          # 历史没变长 → 不动
    check("历史没变不刷新", len(app.st.msgs) == 1, len(app.st.msgs))

    raw.append({"role": "user", "content": "第 2 轮：修 bug"})
    raw.append({"role": "assistant", "content": "第 2 轮产出：已修 2 个"})
    app._goal_history_sync()          # 变长 → 刷新
    pairs = [(m.kind, str(getattr(m, "text", "") or "")) for m in app.st.msgs]
    check("第 1 轮产出出现",
          any("发现 3 个问题" in t for _k, t in pairs), pairs[-4:])
    check("第 2 轮产出出现",
          any("已修 2 个" in t for _k, t in pairs), pairs[-4:])
    check("目标原文只出现一次",
          sum(1 for k, t in pairs if k == "user" and t == app._goal_text) == 1,
          pairs[:3])
    check("游标推进", app._goal_hist_n == 4, app._goal_hist_n)

    # _poll_goal 在 active 且节流到期时也会回填（这是用户真正等的那条路）
    app._goal_hist_at = 0
    app.st.goal_active = {"jid": "j1", "state": "running",
                          "started": time.time()}
    raw.append({"role": "assistant", "content": "第 3 轮产出"})

    def _req(method, path, payload=None, timeout=30, **kw):
        if "/v1/mode/status" in path:
            return {"active": {"jid": "j1", "kind": "goal"},
                    "goal": {"state": "GOAL_RUNNING", "steps_executed": 3}}
        return {"ok": True}
    c._req = _req
    app._poll_goal()
    check("轮询也会回填",
          any("第 3 轮产出" in str(getattr(m, "text", "") or "")
              for m in app.st.msgs),
          [str(getattr(m, "text", ""))[:20] for m in app.st.msgs][-4:])
    check("轮询后保留目标原文",
          any(m.kind == "user" and str(getattr(m, "text", "") or "")
              == app._goal_text for m in app.st.msgs))


def main():
    t1_elapsed_format()
    t2_panel_alive()
    t3_poll_keeps_alive_fields()
    t4_job_events_into_panel()
    t5_error_still_in_chat()
    t6_ask_user_opens_panel()
    t7_running_history_refill()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("目标进度面板测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
