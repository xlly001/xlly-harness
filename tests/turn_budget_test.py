# -*- coding: utf-8 -*-
"""单轮总预算 + 串行工具外层看门狗（2026-11-09 R136.70）离线回归。

不是「读代码推理」，三个核心反例都跑真实线程：
  1. 1.2s 慢工具在 0.5s 时间预算下被中止，会话不僵死，下一轮继续；
  2. 工具无限输出在字节预算处截断，且完整输出有回读路径；
  3. 200 次工具调用在次数预算处停住，并说明停下时正要做什么。

另测：ask_user 例外（等用户不计时）、看门狗 stall 事件、loop 接线。
"""
import os
import sys
import tempfile
import threading
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-turnbudget-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import turn_budget as TB  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []
EVENTS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def hook(event, data):
    EVENTS.append((event, dict(data or {})))


def calls(n=1, name="probe", args=None):
    out = []
    for i in range(n):
        out.append({
            "id": "call-%d" % i,
            "type": "function",
            "function": {"name": name,
                         "arguments": '{"i": %d}' % i
                         if args is None else args},
        })
    return out


def limits(time_s=0, calls_=0, bytes_=0):
    return {"time_s": time_s, "tool_calls": calls_, "output_bytes": bytes_}


# ── 1. 慢工具：0.5s 预算中止 1.2s 工具，下一轮继续 ───────────────
def t1_slow_tool_abort():
    print("[1] 1.2s 慢工具 vs 0.5s 时间预算")
    done = threading.Event()

    def slow(cs):
        try:
            time.sleep(1.2)
            return [(c["id"], "slow", {}, "done") for c in cs]
        finally:
            done.set()

    tb = TB.TurnBudget(limits=limits(time_s=0.5), hook=hook)
    t0 = time.time()
    res = tb.run_tools(slow, calls(1, "slow"), step=0)
    dt = time.time() - t0
    text = res[0][3]
    check("0.4s < 中止耗时 < 1.1s（早于 1.2s 完成）", 0.4 <= dt < 1.1,
          "%.3fs" % dt)
    check("回执是超时前缀", text.startswith("[超时]"), text[:60])
    check("带机器可读预算标记", TB.BUDGET_MARK in text, text[:80])
    check("判本轮中止", tb.should_abort_turn(), tb.snapshot())
    check("有停止说明", bool(tb.stop_text()), tb.stop_text()[:60])

    # 下一轮：新的预算对象 + 快工具，必须正常返回（证明会话没僵死）
    tb2 = TB.TurnBudget(limits=limits(time_s=0.5), hook=hook)
    t1 = time.time()
    ok = tb2.run_tools(
        lambda cs: [(c["id"], "fast", {}, "ok") for c in cs],
        calls(1, "fast"), step=0)
    dt2 = time.time() - t1
    check("下一轮正常返回", ok[0][3] == "ok", ok[0][3])
    check("下一轮没被拖慢", dt2 < 0.3, "%.3fs" % dt2)
    check("下一轮不判中止", not tb2.should_abort_turn(), tb2.snapshot())

    # 被放弃等待的线程最终自己跑完（daemon，不阻塞进程）
    check("慢工具线程最终结束（可放弃等待但不可强杀）", done.wait(2.0))


# ── 2. 无限输出：字节预算截断 + 回读路径 ─────────────────────────
def t2_byte_budget():
    print("[2] 工具输出 50000 字节 vs 2000 字节预算")
    big = ("数据行\n" * 10000)[:50000]
    tb = TB.TurnBudget(limits=limits(bytes_=2000), hook=hook)
    out = tb.enforce_bytes(
        [("call-x", "chatty", {}, big)], step=0)
    text = out[0][3]
    check("带 [!!] + [预算] 标记",
          text.startswith("[!!]") and TB.BUDGET_MARK in text, text[:80])
    check("正文被截断到预算内", len(text.encode("utf-8")) < 3200,
          len(text.encode("utf-8")))
    check("给了回读路径", "完整输出：" in text, text[:200])
    check("判失败（result_ok=False）", not R.result_ok(text), text[:60])

    path = ""
    for line in text.splitlines():
        if "完整输出：" in line:
            path = line.split("完整输出：", 1)[1].split("（", 1)[0].strip()
            break
    exists = bool(path) and os.path.isfile(path)
    check("完整输出文件存在", exists, path)
    if exists:
        with open(path, "r", encoding="utf-8") as f:
            check("回读内容与原文一致", f.read() == big,
                  "文件被改写或路径串了")
    check("50000 >= 2×2000 → 判中止任务",
          tb.level == TB.LEVEL_ABORT_TASK, tb.snapshot())


# ── 3. 次数预算：200 次停住并说明正在做什么 ───────────────────────
def t3_call_count():
    print("[3] 200 次调用 vs 10 次预算")
    tb = TB.TurnBudget(limits=limits(calls_=10), hook=hook)
    gate = tb.before_tools(calls(200, "spam_tool"), step=0)
    text = gate.stop_text
    check("整批不下发", gate.execute == [], len(gate.execute))
    check("有停止说明", bool(text), "")
    check("写明上限", "上限 10" in text, text[:120])
    check("写明本批 200", "200" in text, text[:120])
    check("写明停下时在做什么", "spam_tool" in text, text[:120])
    check("200 >= 2×10 → 判中止任务", gate.level == TB.LEVEL_ABORT_TASK,
          gate.level)
    check("被拦下的调用没有计入已执行", tb.tool_calls == 0, tb.tool_calls)
    check("每条调用都有合成回执（配对不断）", len(gate.blocked) == 200,
          len(gate.blocked))
    check("合成回执保留 call_id",
          gate.blocked[0][0] == "call-0", gate.blocked[0][0])

    # 告警档：8/10 → warn，但照常执行
    tb2 = TB.TurnBudget(limits=limits(calls_=10), hook=hook)
    g2 = tb2.before_tools(calls(8), step=0)
    check("8/10 仍执行", len(g2.execute) == 8, len(g2.execute))
    check("8/10 只告警", tb2.level == TB.LEVEL_WARN, tb2.snapshot())
    check("告警不中止", not tb2.should_abort_turn(), tb2.snapshot())


# ── 4. ask_user 例外：等用户不计入时间预算 ───────────────────────
def t4_ask_user_exempt():
    print("[4] ask_user 等待 0.8s vs 0.3s 时间预算（不计时）")
    seen = {}

    def ask(cs):
        seen["thread"] = threading.current_thread().name
        time.sleep(0.8)
        return [(c["id"], "ask_user", {}, "用户回答：继续") for c in cs]

    tb = TB.TurnBudget(limits=limits(time_s=0.3), hook=hook)
    res = tb.run_tools(ask, calls(1, "ask_user"), step=0)
    check("按原语义拿到用户回答", res[0][3] == "用户回答：继续", res[0][3])
    check("ask_user 在调用线程执行（主线程）",
          seen.get("thread") == "MainThread", seen.get("thread"))
    check("等用户没有触发中止", not tb.should_abort_turn(), tb.snapshot())
    check("活跃时长远小于墙钟（等待被排除）", tb.active_seconds() < 0.25,
          "active=%.3fs" % tb.active_seconds())

    # 恢复计时后，剩余预算仍然生效
    t0 = time.time()
    res2 = tb.run_tools(
        lambda cs: (time.sleep(1.2),
                    [(c["id"], "slow", {}, "done") for c in cs])[1],
        calls(1, "slow"), step=1)
    dt = time.time() - t0
    check("等用户之后慢工具仍被预算截住", res2[0][3].startswith("[超时]"),
          res2[0][3][:60])
    check("中止明显早于 1.2s 完成", 0.2 <= dt < 1.0, "%.3fs" % dt)


# ── 5. 看门狗 stall 事件：等多久 / 在等谁 / 第几步 ───────────────
def t5_stall_event():
    print("[5] 卡住时产出结构化 stall 事件")
    old_rep, old_tick = TB.STALL_REPORT_S, TB.STALL_TICK_S
    TB.STALL_REPORT_S, TB.STALL_TICK_S = 0.1, 0.05
    # 用独立收集器，避免上一组被放弃等待的线程把事件混进来
    ev5 = []

    def hook5(event, data):
        ev5.append((event, dict(data or {})))

    # 等上一组被放弃等待的 worker 跑完，隔离本组的观测窗口
    time.sleep(0.6)
    try:
        tb = TB.TurnBudget(limits=limits(), hook=hook5)
        tb.run_tools(
            lambda cs: (time.sleep(0.5),
                        [(c["id"], "stuck", {}, "ok") for c in cs])[1],
            calls(1, "stuck_tool"), step=2)
    finally:
        TB.STALL_REPORT_S, TB.STALL_TICK_S = old_rep, old_tick

    stalls = [d for ev, d in ev5
              if ev == "turn_budget" and d.get("phase") == "stall"]
    check("有 stall 事件", bool(stalls), len(stalls))
    if stalls:
        d = stalls[0]
        check("事件带工具名", d.get("tool") == ["stuck_tool"], d.get("tool"))
        check("事件带等待秒数", float(d.get("waited_s") or 0) > 0,
              d.get("waited_s"))
        check("事件带步号（1 基）", d.get("step") == 3, d.get("step"))
    notes = [d for ev, d in ev5 if ev == "note"]
    check("界面上有『正在等什么』", bool(notes), ev5[:3])


# ── 6. loop 接线：_run_tool_phase 真的用了预算 ───────────────────
def t6_loop_wiring():
    print("[6] loop._run_tool_phase 接线（时间预算中止）")
    from xlly_harness.agent import loop as L

    saved = (L._pre_tool_guards, L._snapshot_tool_files,
             L._execute_tools_safe, L._record_tool_stats,
             L._autosave_checkpoint, L._finish_decision_required)

    def slow_exec(msg, hook_):
        time.sleep(1.0)
        return [("call-0", "slow_tool", {}, "done")]

    def noop(*a, **k):
        return None

    L._pre_tool_guards = noop
    L._snapshot_tool_files = noop
    L._execute_tools_safe = slow_exec
    L._record_tool_stats = noop
    L._autosave_checkpoint = noop
    L._finish_decision_required = lambda hook_: None
    try:
        tb = TB.TurnBudget(limits=limits(time_s=0.4), hook=hook)
        msg = {"role": "assistant", "tool_calls": calls(1, "slow_tool")}
        history = []
        t0 = time.time()
        out = L._run_tool_phase(msg, hook, False, history, 0,
                                {"turn_budget": tb})
        dt = time.time() - t0
        check("_run_tool_phase 返回中止说明", bool(out) and "[预算]" in out,
              str(out)[:80])
        check("在 0.4s 附近返回", 0.3 <= dt < 0.9, "%.3fs" % dt)
        tool_msgs = [m for m in history if m.get("role") == "tool"]
        check("tool 结果已写回历史（配对完整）", len(tool_msgs) == 1,
              len(tool_msgs))
        check("写回的 call_id 正确",
              tool_msgs and tool_msgs[0].get("tool_call_id") == "call-0",
              tool_msgs[0].get("tool_call_id") if tool_msgs else None)
        check("写回内容带超时前缀",
              tool_msgs and tool_msgs[0]["content"].startswith("[超时]"),
              (tool_msgs[0]["content"][:50] if tool_msgs else None))
    finally:
        (L._pre_tool_guards, L._snapshot_tool_files,
         L._execute_tools_safe, L._record_tool_stats,
         L._autosave_checkpoint, L._finish_decision_required) = saved


# ── 7. 配置：环境变量覆盖与 0=关闭 ───────────────────────────────
def t7_limits_env():
    print("[7] 环境变量覆盖默认值 / 0=关闭")
    saved = {k: os.environ.get(k) for k in
             (TB.ENV_TIME, TB.ENV_CALLS, TB.ENV_BYTES)}
    try:
        os.environ[TB.ENV_TIME] = "12.5"
        os.environ[TB.ENV_CALLS] = "7"
        os.environ[TB.ENV_BYTES] = "2048"
        lim = TB.resolve_limits()
        check("时间覆盖", lim["time_s"] == 12.5, lim)
        check("次数覆盖", lim["tool_calls"] == 7.0, lim)
        check("字节覆盖", lim["output_bytes"] == 2048.0, lim)
        os.environ[TB.ENV_TIME] = "0"
        check("0 表示关闭该维度",
              TB.resolve_limits()["time_s"] == 0.0, TB.resolve_limits())
        os.environ[TB.ENV_TIME] = "not-a-number"
        check("脏值不覆盖默认（不把非法值当 0）",
              TB.resolve_limits()["time_s"] > 0, TB.resolve_limits())
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


# ── 8. 交互式工具白名单与串行看门狗上限 ──────────────────────────
def t8_policy():
    print("[8] 交互式工具豁免 / 串行工具不再无上限")
    from xlly_harness.tools import timeout_policy as TP
    check("ask_user 豁免", TP.is_interactive_tool("ask_user"))
    check("ask_user 看门狗上限为 0",
          TP.serial_watchdog_limit("ask_user") == 0.0,
          TP.serial_watchdog_limit("ask_user"))
    lim = TP.serial_watchdog_limit("__not_a_real_tool__")
    check("未声明串行工具有默认上限", lim > 0, lim)
    check("默认上限等于 SERIAL_WATCHDOG_DEFAULT",
          lim == TP.SERIAL_WATCHDOG_DEFAULT, lim)


def main():
    print("[*] 单轮总预算 + 串行看门狗（离线）")
    t1_slow_tool_abort()
    t2_byte_budget()
    t3_call_count()
    t4_ask_user_exempt()
    t5_stall_event()
    t6_loop_wiring()
    t7_limits_env()
    t8_policy()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("单轮总预算测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
