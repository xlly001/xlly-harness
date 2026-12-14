# -*- coding: utf-8 -*-
"""S2 回合事件发布桥的离线回归（纯标准库）。

锁住用户 2026-11-15 批复的四条口径：

1. 复用 `core.events` 已有 kind，不新造事件类型（回合开始 / 每步 / 工具结果 / 审批等待）；
2. 默认发布 = 是：绑了总线就发；没绑就是空操作，不报错；
3. fail-soft：发布异常只记账不抛，主循环不受影响；
4. 背压：满了丢弃并计数，**不阻塞**主循环，计数要能被大屏读到。

另有一条端到端验收：工具批次里出现失败结果时，大屏必须收到 `ok=False` 的
`tool_call` 事件（异常工具不能静默）。

运行：
    cd xlly-harness
    python tests/turn_events_test.py
"""
import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import turn_events as TE      # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + ((" -> " + str(extra)) if extra else ""))
        FAILS.append(name)


class FakeBus:
    """只实现 `publish_sync` 依赖的最小成员（`_closed/_loop/_pending/...`）。"""

    def __init__(self, max_inbound=8, closed=False):
        self._closed = closed
        self._loop = None
        self._pending = []
        self._max_inbound = max_inbound
        self._pending_lock = threading.RLock()
        self.dropped = 0

    def publish_nowait(self, ev):
        if len(self._pending) >= self._max_inbound:
            self._note_deferred_drop()
            return False
        self._pending.append(ev)
        return True

    def _note_deferred_drop(self):
        self.dropped += 1


def t_schema():
    print("\n[1] 四类事件走既有 kind，字段够大屏现有渲染用")
    bus = FakeBus()
    TE.unbind()
    TE.reset_stats()
    TE.bind(bus)
    try:
        TE.turn_start()
        TE.turn_step(3, 20)
        TE.tool_result("boom_tool", False, "error text")
        TE.approval_wait("run_shell", "将执行 rm -rf build", "dangerous")
        TE.turn_end()
    finally:
        TE.unbind()
    kinds = [e.kind for e in bus._pending]
    check("五个语义入口 -> 5 条事件", len(bus._pending) == 5, kinds)
    check("回合开始 = session_state/running",
          bus._pending[0].kind == "session_state"
          and bus._pending[0].payload.get("state") == "running")
    check("每步 = task_state/step/summary",
          bus._pending[1].kind == "task_state"
          and bus._pending[1].payload.get("step") == 3
          and bus._pending[1].payload.get("summary"),
          bus._pending[1].payload)
    check("工具结果 = tool_call/ok=False 且带 tool 名",
          bus._pending[2].kind == "tool_call"
          and bus._pending[2].payload.get("tool") == "boom_tool"
          and bus._pending[2].payload.get("ok") is False,
          bus._pending[2].payload)
    check("审批等待 = approval_request/action/detail",
          bus._pending[3].kind == "approval_request"
          and bus._pending[3].payload.get("action") == "run_shell"
          and bus._pending[3].payload.get("detail"))
    check("回合结束 = session_state/idle",
          bus._pending[4].payload.get("state") == "idle")


def t_i18n_step():
    print("\n[2] 步号文案来自 i18n（渲染层不写死中文）")
    from xlly_harness.i18n import t as it
    bus = FakeBus()
    TE.bind(bus)
    try:
        TE.turn_step(7)
    finally:
        TE.unbind()
    want = it("monitor.line.step", n=7)
    got = bus._pending[0].payload.get("summary")
    check("summary == t('monitor.line.step', n=7)", got == want, (got, want))
    check("文案里没有未替换占位符", "{n}" not in str(got), got)


def t_no_bus():
    print("\n[3] 未绑定总线 = 空操作（零异常、零计数）")
    TE.unbind()
    TE.reset_stats()
    ok = TE.emit("tool_call", {"tool": "x"})
    st = TE.stats()
    check("emit 返回 False", ok is False)
    check("计数不动", st == {"sent": 0, "dropped": 0, "errors": 0}, st)


def t_backpressure():
    print("\n[4] 背压：满了丢弃并计数，不阻塞、不抛")
    bus = FakeBus(max_inbound=2)
    TE.bind(bus)
    TE.reset_stats()
    try:
        results = [TE.emit("tool_call", {"tool": "t%d" % i}) for i in range(5)]
    finally:
        TE.unbind()
    st = TE.stats()
    check("前 2 条成功、后 3 条被丢", results == [True, True, False, False, False], results)
    check("sent=2 / dropped=3", (st["sent"], st["dropped"]) == (2, 3), st)
    check("总线自己也记了丢弃", bus.dropped == 3, bus.dropped)


def t_fail_soft():
    print("\n[5] fail-soft：总线已关闭也只记账，不向上抛")
    bus = FakeBus(closed=True)
    TE.bind(bus)
    TE.reset_stats()
    try:
        ok = TE.emit("tool_call", {"tool": "x"})
    except Exception as exc:                       # noqa: BLE001
        check("不得抛异常", False, exc)
        ok = None
    finally:
        TE.unbind()
    st = TE.stats()
    check("返回 False", ok is False)
    check("errors=1", st["errors"] == 1, st)


def t_run_agent_brackets():
    print("\n[6] 回合起止挂在两端漏斗（run_agent 收尾 / _prepare_turn 开头）")
    from xlly_harness.agent import loop as L
    bus = FakeBus()
    TE.bind(bus)
    orig = L._run_agent_impl
    L._run_agent_impl = lambda *a, **k: "done"
    try:
        out = L.run_agent("hi", [])
        L._prepare_turn([], "hi")
    finally:
        L._run_agent_impl = orig
        TE.unbind()
    states = [e.payload.get("state") for e in bus._pending
              if e.kind == "session_state"]
    check("返回值原样透传", out == "done", out)
    check("回合结束 = idle", states and states[0] == "idle", states)
    check("回合开始 = running", "running" in states, states)


def t_step_mirrored_from_hook():
    print("\n[6b] 每步从 hook 层镜像（主循环不再多写一行）")
    from xlly_harness.agent import turn_io
    bus = FakeBus()
    TE.bind(bus)
    try:
        turn_io._emit(lambda *a, **k: None, "step", {"n": 2})
    finally:
        TE.unbind()
    steps = [e for e in bus._pending if e.kind == "task_state"]
    check("step hook -> 1 条 task_state", len(steps) == 1, len(steps))
    check("步号透传", steps and steps[0].payload.get("step") == 2,
          steps[0].payload if steps else None)


def t_exception_tool_visible():
    print("\n[7] 端到端：失败的工具结果必须在大屏可见（ok=False）")
    from xlly_harness.agent import loop as L
    bus = FakeBus()
    TE.bind(bus)
    try:
        L._emit_and_append_tool_results(
            lambda *a, **k: None,
            [("call-1", "boom_tool", {}, {"ok": False, "error": "kaboom"})],
            [])
    finally:
        TE.unbind()
    evs = [e for e in bus._pending if e.kind == "tool_call"]
    check("发出 1 条 tool_call", len(evs) == 1, len(evs))
    check("ok=False 且工具名正确",
          bool(evs) and evs[0].payload.get("ok") is False
          and evs[0].payload.get("tool") == "boom_tool",
          evs[0].payload if evs else None)


def t_status_bar_dropped():
    print("\n[8] 丢弃数在大屏状态栏可见（有丢弃才显示）")
    from xlly_harness.cli.tui_monitor_render import MonitorState, render_status_bar
    from xlly_harness.i18n import t as it
    st = MonitorState()
    plain = render_status_bar(st, 120)
    st.bus_dropped = 7
    shown = render_status_bar(st, 160)
    want = it("monitor.bus.dropped", n=7)
    check("无丢弃时不出现该文案", it("monitor.bus.dropped", n=7) not in plain)
    check("有丢弃时出现「%s」" % want, want in shown)


if __name__ == "__main__":
    t_schema()
    t_i18n_step()
    t_no_bus()
    t_backpressure()
    t_fail_soft()
    t_run_agent_brackets()
    t_step_mirrored_from_hook()
    t_exception_tool_visible()
    t_status_bar_dropped()
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("S2 回合事件发布桥：全部通过")
