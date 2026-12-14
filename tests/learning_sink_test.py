# -*- coding: utf-8 -*-
"""学习闭环沉淀判据回归（[2026-10-10] 判据从"猜"改成"读"）。

为什么必须有这个测试
------------------
`growth/learning_loop.py` 的失败沉淀（SINK）此前**默认关闭**，原因写在它自己的
注释里：判据是"工具结果 preview 是否以错误前缀开头"，而全库有 160+ 个**成功**
结果也以 `[!!]` 开头（health / diagnostics / styled 等）。于是判据会把成功当失败，
往经验库写**编造**的失败教训，之后每轮注入 system。当时的"先止损"是对的。

本轮的修法是修**根因**：成败真值在执行层就知道，已随 tool_result 事件落进 trace
（`agent/loop._emit` 写 `ok` 字段），learning_loop 首选它、前缀只作旧 trace 兜底。
这个测试就是钉死这两件事：

  A. 带 `ok` 的新 trace：以 `[!!]` 开头的**成功**结果**不得**被判成失败
     （这正是当初关掉 SINK 的那个病态输入）
  B. 带 `ok` 的新 trace：真正的失败要被判成失败并真的落盘成经验
  C. 旧 trace（无 `ok` 字段）仍走前缀兜底，不会因为改动而漏判
  D. 开关（config / 环境变量）必须真的能关掉沉淀

全部在临时数据根 + monkeypatch 路径下跑，绝不碰真实 lessons.json / traces。
"""
import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness.trace import recorder as REC  # noqa: E402
from xlly_harness.growth import reflector as REF  # noqa: E402
from xlly_harness.growth import learning_loop as LL  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-52s %-10r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


# ── 隔离：临时 trace 目录 + 临时经验库 ──────────────────────────────
TR = tmpdir("learning-sink")
_ORIG_TRACE_DIR = REC.TRACE_DIR
_ORIG_LESSONS = REF.LESSONS_FILE
_DAY = str(date.today())


def write_trace(tid, events):
    """直接按 recorder 的落盘格式写一条 trace（不依赖进程内线程本地）。"""
    d = os.path.join(TR, "traces", _DAY)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, tid + ".jsonl")
    with open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "trace_start", "trace_id": tid,
                            "name": "t", "ts": ""}, ensure_ascii=False) + "\n")
        for ev in events:
            f.write(json.dumps({"type": "event", "trace_id": tid,
                                "name": ev[0], "data": ev[1], "ts": ""},
                               ensure_ascii=False) + "\n")
    return p


try:
    REC.TRACE_DIR = os.path.join(TR, "traces")
    REF.LESSONS_FILE = os.path.join(TR, "lessons.json")
    os.makedirs(REC.TRACE_DIR, exist_ok=True)
    if os.path.exists(REF.LESSONS_FILE):
        os.remove(REF.LESSONS_FILE)

    _ok_sink = LL.SINK_ENABLED
    LL.SINK_ENABLED = True

    # ── A. 病态输入：成功结果以 [!!] 开头，带 ok=True -> 不得算失败 ──
    print("\n[A] 带 ok 的新 trace：以 [!!] 开头的成功结果不算失败")
    write_trace("t_ok_prefix", [
        ("user_message", {"text": "做个自检"}),
        ("tool_call", {"name": "self_check"}),
        # 真实世界里 health/diagnostics/styled 这类成功输出就长这样
        ("tool_result", {"name": "self_check",
                         "preview": "[!!] 3 项异常（能 import 但干不了活）",
                         "ok": True}),
        ("tool_call", {"name": "diagnose_system"}),
        ("tool_result", {"name": "diagnose_system",
                         "preview": "[!!] 进程 cwd 已失效，已回退到 HOME",
                         "ok": True}),
    ])
    r = LL.learn_from_failures(trace_id="t_ok_prefix")
    check("误判为失败的条数", r.get("signals"), 0)
    check("结论：没学到", r.get("learned"), False)
    check("grounded 计数（读到真值）", r.get("grounded"), 2)
    check("经验库仍为空", os.path.exists(REF.LESSONS_FILE), False)

    # ── B. 真失败（ok=False）-> 必须判失败并落盘 ────────────────────
    print("\n[B] 带 ok 的新 trace：真失败要沉淀成经验")
    write_trace("t_real_fail", [
        ("user_message", {"text": "修一下构建脚本"}),
        ("tool_call", {"name": "run_shell"}),
        ("tool_result", {"name": "run_shell",
                         "preview": "[错误] 拒绝覆盖 a.py：文件被外部改过",
                         "ok": False}),
        ("tool_call", {"name": "run_shell"}),
        ("tool_result", {"name": "run_shell",
                         "preview": "[超时] 命令超过 60s 未结束", "ok": False}),
    ])
    r2 = LL.learn_from_failures(trace_id="t_real_fail")
    check("signals", r2.get("signals"), 2)
    check("结论：学到了", r2.get("learned"), True)
    check_true("落盘了经验", os.path.exists(REF.LESSONS_FILE))
    _ls = REF.list_lessons(kind="failure", limit=10) or []
    check("经验库条数", len(_ls), 1)
    check_true("摘要里带上了真实失败", "2 处工具失败" in (_ls[0].get("summary") or ""),
               (_ls[0].get("summary") or "")[:70])

    # ── C. 旧 trace（无 ok）仍走前缀兜底，不能漏判 ──────────────────
    print("\n[C] 旧 trace（无 ok 字段）：前缀兜底仍然有效")
    os.remove(REF.LESSONS_FILE)
    write_trace("t_legacy", [
        ("user_message", {"text": "旧的记录"}),
        ("tool_call", {"name": "run_shell"}),
        ("tool_result", {"name": "run_shell", "preview": "[错误] 找不到文件"}),
        ("tool_call", {"name": "run_shell"}),
        ("tool_result", {"name": "run_shell", "preview": "[工具异常] 炸了"}),
    ])
    r3 = LL.learn_from_failures(trace_id="t_legacy")
    check("signals（前缀兜底）", r3.get("signals"), 2)
    check("grounded（无真值可读）", r3.get("grounded"), 0)
    check("结论：学到了", r3.get("learned"), True)

    # ── D. 开关必须真的能关 ────────────────────────────────────────
    print("\n[D] 开关：关掉 SINK 后只统计不落盘")
    os.remove(REF.LESSONS_FILE)
    LL.SINK_ENABLED = False
    r4 = LL.learn_from_failures(trace_id="t_real_fail")
    check("signals 仍然统计", r4.get("signals"), 2)
    check("结论：没落盘", r4.get("reason"), "sink-disabled")
    check("经验库确实没被写", os.path.exists(REF.LESSONS_FILE), False)
    LL.SINK_ENABLED = _ok_sink

    # 环境变量优先级：显式 off 能一键关掉（保留 2026-10-09 那次止损的操作方式）
    print("\n[D2] 环境变量覆盖")
    import importlib
    os.environ["XLLY_LEARNING_SINK"] = "off"
    _m = importlib.reload(LL)
    check("XLLY_LEARNING_SINK=off -> SINK 关", _m.SINK_ENABLED, False)
    os.environ["XLLY_LEARNING_SINK"] = "on"
    _m = importlib.reload(LL)
    check("XLLY_LEARNING_SINK=on -> SINK 开", _m.SINK_ENABLED, True)
    del os.environ["XLLY_LEARNING_SINK"]
    _m = importlib.reload(LL)

    # ── F. 生产端：loop._emit 必须把 ok 真的写进 trace ──────────────
    # A/B/C 是拿手写的 trace 测判据；这条测「真值有没有被写下去」。
    # 少了这条，判据会在真实运行里永远读不到 ok、静默退回前缀猜。
    print("\n[F] 生产端接线：loop._emit 把 ok 写进 trace")
    from xlly_harness.agent import loop as LOOP  # noqa: E402
    _tid = REC.start_trace("emit-ok-probe")
    LOOP._emit(None, "tool_result", {"name": "self_check",
                                     "preview": "[!!] 3 项异常", "ok": True})
    LOOP._emit(None, "tool_result", {"name": "run_shell",
                                     "preview": "[错误] 炸了", "ok": False})
    # 老调用方没给 ok：不该凭空造一个（否则又会变成猜）
    LOOP._emit(None, "tool_result", {"name": "old_call", "preview": "[!!] 老输出"})
    REC.end_trace("ok")
    _rows = [r for r in REC.load_trace(_tid) if r.get("name") == "tool_result"]
    _by = {r["data"].get("name"): r["data"] for r in _rows}
    check("成功结果的 ok 写成 True", _by.get("self_check", {}).get("ok"), True)
    check("失败结果的 ok 写成 False", _by.get("run_shell", {}).get("ok"), False)
    check("没给 ok 的老调用不伪造字段", "ok" in _by.get("old_call", {}), False)

    # 反向验证：这条真值 trace 拿去沉淀，也不该把 [!!] 成功当失败
    write_trace("t_emit_grounded", [
        ("user_message", {"text": "接线验证"}),
        ("tool_result", {"name": "self_check", "preview": "[!!] 3 项异常", "ok": True}),
        ("tool_result", {"name": "run_shell", "preview": "[错误] 炸了", "ok": False}),
    ])
    _r6 = LL.learn_from_failures(trace_id="t_emit_grounded")
    check("只数真失败（1 处，未达阈值）", _r6.get("signals"), 1)
    check("grounded=2（两条都读到真值）", _r6.get("grounded"), 2)

    # ── E. 默认值：判据修好后应为开 ────────────────────────────────
    print("\n[E] 默认开启（判据已从猜改成读）")
    check("默认 SINK_ENABLED", _m.SINK_ENABLED, True)
    check("默认 FEEDBACK_ENABLED", _m.FEEDBACK_ENABLED, True)

finally:
    REC.TRACE_DIR = _ORIG_TRACE_DIR
    REF.LESSONS_FILE = _ORIG_LESSONS
    os.environ.pop("XLLY_LEARNING_SINK", None)
    os.environ.pop("XLLY_LEARNING_FEEDBACK", None)


print("\n" + "=" * 46)
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails[:8])))
    sys.exit(1)
print("学习沉淀判据测试全部通过")
sys.exit(0)
