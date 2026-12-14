# -*- coding: utf-8 -*-
"""插话（steer）生命周期：**说过的话不许静默消失**。

[2026-10-16 新增] 由来（真缺陷）：主循环只在几个固定时点收插话（步首 / 工具批次前 /
执行工具前）。用户在**最后一次收集之后**插的话会留在 `turn.inbox` 里，而回合一旦结束
就再没人取它 —— 这句话静默消失，可 CLI 已经回过「[..] 已插话，继续中」、
接口也回过 `{"ok": true}`：**两边都报成功，上下文里却没有这句话**。

同一类问题本项目修过一半：`steer` 投进**已结束**回合恒回 ok（"死回合"那半，
已由 `_turns_finish` 修掉）。本用例把两半都钉住：
  1. 活回合 steer -> ok，且真的进了 inbox；
  2. 死回合 steer -> **明确报错**（不许谎报 ok）；
  3. 收尾时没消费掉的插话 -> **推一条 note 如实说明**（含条数与摘要），且 inbox 清空；
  4. 收尾时 inbox 是干净的 -> **不许**冒出这类 note（防误报）。

跑在临时 XLLY_DATA 下，不碰真实数据；不调用模型。
运行：python tests/steer_lifecycle_test.py
"""
import os
import sys
import tempfile
import threading
import time

_TMP = tempfile.mkdtemp(prefix="xlly-steer-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.server import routes_chat as RC   # noqa: E402
from xlly_harness.server import turns as TURNS      # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _mk_turn():
    t = TURNS.create("main", workspace="default")
    t.buffer = RC.TurnBuffer()
    return t


def t1_live_steer_queues():
    print("\n[T1] 活回合：插话被接受，并且真的进了 inbox")
    t = _mk_turn()
    r = RC.steer({"turn_id": t.id, "text": "顺便看一眼电量"})
    body = r[0] if isinstance(r, tuple) else r
    check("接口回 ok", bool(body.get("ok")), body)
    check("消息确实在 inbox 里", t.pull_inbox() == ["顺便看一眼电量"], t.pull_inbox())


def t2_dead_steer_refused():
    print("\n[T2] 死回合：必须明确报错（不许谎报 ok）")
    t = _mk_turn()
    TURNS.finish(t.id)                       # 回合已结束
    r = RC.steer({"turn_id": t.id, "text": "还在吗"})
    body, code = (r if isinstance(r, tuple) else (r, 200))
    check("回了错误", bool(body.get("error")), body)
    check("错误里说明回合已结束", "结束" in str(body.get("error")), body.get("error"))
    check("没有把消息塞进死回合的 inbox", t.pull_inbox() == [], t.pull_inbox())


def t3_missed_reported():
    print("\n[T3] 收尾时没赶上的插话：如实报告（含条数与摘要）")
    t = _mk_turn()
    t.inbox.put("先别删那个目录")
    t.inbox.put("改成只删临时文件")
    RC._report_missed_steers(t)
    evs = [e for e in t.buffer.read_since(0)[0] if e.get("event") == "note"]
    check("推了一条 note", len(evs) == 1, evs)
    txt = str(evs[0].get("data", {}).get("text", "")) if evs else ""
    check("写清有几条", "2 条" in txt, txt[:80])
    check("写清没赶上/没进上下文", "没赶上" in txt and "没有进上下文" in txt, txt[:90])
    check("带内容摘要（用户能认出是哪句）",
          "先别删那个目录" in txt and "改成只删临时文件" in txt, txt[:140])
    check("告诉用户怎么办（请重发）", "重新发" in txt, txt[:140])
    check("inbox 被清空（不留死信）", t.pull_inbox() == [], t.pull_inbox())


def t4_clean_turn_no_noise():
    print("\n[T4] 收尾时 inbox 干净：不许冒出这类 note（防误报）")
    t = _mk_turn()
    RC._report_missed_steers(t)
    evs = [e for e in t.buffer.read_since(0)[0] if e.get("event") == "note"]
    check("没有 note", evs == [], evs)
    # 空白插话也不算（不许因为一条空串就报"没赶上"）
    t2 = _mk_turn()
    t2.inbox.put("   ")
    t2.inbox.put("")
    RC._report_missed_steers(t2)
    evs2 = [e for e in t2.buffer.read_since(0)[0] if e.get("event") == "note"]
    check("纯空白插话不报", evs2 == [], evs2)


def t5_e2e_turn_reports():
    print("\n[T5] 端到端：真跑回合收尾（run_agent 打桩立刻返回）时也会报告")
    from xlly_harness.agent import loop as AGENT_LOOP

    _orig_run = AGENT_LOOP.run_agent

    def fake_run(user_input, history, **kw):
        return "（打桩的最终答复）"

    t = _mk_turn()
    t.interactive = False
    t.inbox.put("这句没赶上")
    AGENT_LOOP.run_agent = fake_run
    try:
        RC._run_turn_inner(t, "开始干活")
    finally:
        AGENT_LOOP.run_agent = _orig_run
    evs = t.buffer.read_since(0)[0]
    kinds = [e.get("event") for e in evs]
    notes = [str(e.get("data", {}).get("text", "")) for e in evs if e.get("event") == "note"]
    check("回合正常收尾（有 end）", "end" in kinds, kinds)
    check("收尾前报了没赶上的插话",
          any("没赶上" in n and "这句没赶上" in n for n in notes), notes)
    check("报告在 end 之前（用户能看见）",
          kinds.index("end") > max([i for i, k in enumerate(kinds) if k == "note"] or [-1]),
          kinds)
    check("inbox 已清空", t.pull_inbox() == [], t.pull_inbox())


def t6_interrupt_kills_pending_ask():
    print("\n[T6] 中断要同时打断**等待中的提问**（否则界面说停了、线程还在等超时）")
    from xlly_harness.tools import ask_tools as ASK

    t = _mk_turn()
    asked = []

    def hook(ev, data):
        if ev == "ask_user":
            asked.append(ev)

    ASK.clear_hook()
    ASK.set_hook(hook)
    res = {}

    def _waiter():
        res["state"], res["ans"] = ASK.ask_raw("要继续吗", ["继续", "停"], True, 30)

    th = threading.Thread(target=_waiter, daemon=True)
    th.start()
    time.sleep(0.4)
    check("提问确实在等（is_waiting）", ASK.is_waiting() is True, ASK.is_waiting())
    r = RC.interrupt({"turn_id": t.id})
    body = r[0] if isinstance(r, tuple) else r
    th.join(5)
    check("中断请求被接受", body.get("ok") is True, body)
    check("同时打断了等待中的提问", body.get("cancelled_ask") is True, body)
    check("等待**立刻**返回，状态是 cancelled",
          res.get("state") == "cancelled", res)
    check("回合被标停（合作式停止链没被绕过）",
          TURNS.get(t.id).stop.is_set() is True)
    check("提问框已关闭", ASK.is_waiting() is False)
    ASK.clear_hook()

    # 没有在等提问时，中断不该报"打断了提问"（防误报）
    t2 = _mk_turn()
    r2 = RC.interrupt({"turn_id": t2.id})
    b2 = r2[0] if isinstance(r2, tuple) else r2
    check("没在等提问时 cancelled_ask 为假", b2.get("cancelled_ask") is False, b2)


if __name__ == "__main__":
    t1_live_steer_queues()
    t2_dead_steer_refused()
    t3_missed_reported()
    t4_clean_turn_no_noise()
    t5_e2e_turn_reports()
    t6_interrupt_kills_pending_ask()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("插话生命周期测试全部通过")
    sys.exit(0)
