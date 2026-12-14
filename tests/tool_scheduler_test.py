# -*- coding: utf-8 -*-
"""同轮多工具并行调度与结果聚合（2026-11-09 R136.82）离线回归。

不是「读代码推理」，四个核心反例都跑真实线程 / 真实文件：
  1. 5 个 200ms 只读工具并发 → 总耗时接近 200ms，而不是 1000ms（含串行对照）；
  2. 追加写文件：输出行序 == 请求序，且写后面的读必须等写完成（屏障）；
  3. 一个工具抛异常 → 其余结果仍完整返回，失败项带可读原因；
  4. 审批类工具与读工具混排 → 审批**全部预审完成**之后才开始任何执行，
     拒绝项不执行且不影响同批其他结果。

另测：分类依据只来自既有风险登记（不认前缀、不另造名单）、结果顺序 =
请求序（而非完成序）、重复调用合并策略、与 turn_budget 的计数/时间/字节口径。

运行：python tests/tool_scheduler_test.py
"""
import json
import os
import sys
import tempfile
import threading
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-toolsched-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402,F401

from xlly_harness.agent import tool_scheduler as TS  # noqa: E402
from xlly_harness.agent import turn_budget as TB  # noqa: E402
from xlly_harness.safety import permission as PERM  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def tc(i, name, args=None):
    """构造一个标准 OpenAI 形状的 tool_call。"""
    return {"id": "call-%d" % i,
            "type": "function",
            "function": {"name": name,
                         "arguments": json.dumps(args or {},
                                                 ensure_ascii=False)}}


def args_of(raw):
    return json.loads(raw["function"]["arguments"])


# ── 1. 分类审计：只认既有风险登记 ───────────────────────────────
def t1_classification():
    print("[1] 分类依据：safety 等级 + 显式只读名单（不另造名单、不认前缀）")
    cases = [
        ("read_file", {}, TS.PARALLEL_READ),
        ("list_dir", {}, TS.PARALLEL_READ),
        ("search_files", {}, TS.PARALLEL_READ),
        ("write_file", {"path": "a.txt", "content": "x"}, TS.SERIAL_WRITE),
        ("edit_file", {"path": "a.txt"}, TS.SERIAL_WRITE),
        ("run_shell", {"command": "ls"}, TS.SERIAL_WRITE),
        # 命令内容按规则抬高 → 静态判定要确认
        ("run_shell", {"command": "rm -rf /"}, TS.NEEDS_APPROVAL),
        # 未登记工具 = 最高风险（permission.decide 0.4 闸同口径）
        ("no_such_tool_xyz", {}, TS.NEEDS_APPROVAL),
        # 交互式工具：必须留在调用线程串行
        ("ask_user", {"question": "?"}, TS.SERIAL_WRITE),
    ]
    for name, args, want in cases:
        got = TS.classify_tool(name, args, permission_level="auto")
        check("%-18s -> %-15s" % (name, want), got.category == want,
              "%s (%s)" % (got.category, got.reason))

    # 【2026-12-08 R152 事实迁移】R136.82 初建时 append_file 未登记，
    # 这里钉的是“未登记 => critical + 需审批”；R143-L1 已按真实写能力把它
    # 补为 caution（见 tool_risk_data.RISK_TOOLS），运行时未登记数降为 0。
    # 因此旧断言只迁移登记事实，不放松写工具的审批/串行要求；真正未登记
    # 工具的 critical 反例在下方 no_such_tool_xyz 单独保留。
    ap = TS.classify_tool("append_file", {"path": "a.txt", "content": "x"},
                          permission_level="auto")
    check("append_file 已登记 caution，auto 仍需审批",
          ap.category == TS.NEEDS_APPROVAL and ap.risk == "caution"
          and ap.registered,
          (ap.category, ap.risk, ap.registered))
    ap_manual = TS.classify_tool(
        "append_file", {"path": "a.txt", "content": "x"},
        permission_level="manual")
    check("append_file manual 仍需审批",
          ap_manual.category == TS.NEEDS_APPROVAL, ap_manual.category)
    ap_full = TS.classify_tool(
        "append_file", {"path": "a.txt", "content": "x"},
        permission_level="full")
    check("append_file full 仍串行保序（不因已登记而并行）",
          ap_full.category == TS.SERIAL_WRITE, ap_full.category)

    unregistered = TS.classify_tool("no_such_tool_xyz", {},
                                    permission_level="auto")
    check("真正未登记工具仍为 critical + 需审批",
          (not unregistered.registered) and unregistered.risk == "critical"
          and unregistered.category == TS.NEEDS_APPROVAL,
          (unregistered.registered, unregistered.risk, unregistered.category))

    # 前缀推理不再参与定级：没登记的 read_* 不得因为名字像只读就并行。
    check("未登记的 read_xxx 不因前缀获得并行资格",
          TS.classify_tool("read_zzz_not_registered", {},
                           permission_level="auto").category
          == TS.NEEDS_APPROVAL)

    # 档位矩阵：manual 只放行「静态 safe + 显式只读」。
    check("manual: read_file 仍可并行读",
          TS.classify_tool("read_file", {}, "manual").category
          == TS.PARALLEL_READ)
    check("manual: write_file 转需审批",
          TS.classify_tool("write_file", {"path": "a"}, "manual").category
          == TS.NEEDS_APPROVAL)
    check("full: write_file 仍串行（不是并行）",
          TS.classify_tool("write_file", {"path": "a"}, "full").category
          == TS.SERIAL_WRITE)
    check("full: 开发方向仍要确认",
          TS.classify_tool("set_permission", {"level": "full"}, "full").category
          == TS.NEEDS_APPROVAL)

    # 显式只读名单里不应混进写动词工具（静态自检，防误并发）。
    verbs = ("write", "delete", "create", "move", "copy", "append", "edit",
             "save", "remove", "install", "upload", "commit", "push")
    bad = [n for n in PERM.READONLY_TOOLS
           if any(v in n for v in verbs) and not n.startswith(("get_", "list_"))]
    check("只读名单无写动词工具", not bad, bad[:6])


# ── 2. 并发耗时：5 × 200ms ─────────────────────────────────────
def t2_parallel_latency():
    print("[2] 5 个 200ms 只读工具：并发 vs 串行（实测）")
    seen = []
    lock = threading.Lock()

    def slow_read(name, args):
        with lock:
            seen.append(name)
        time.sleep(0.2)
        return "ok:%s" % name

    calls = [tc(i, "read_file", {"path": "f%d" % i}) for i in range(5)]

    sch = TS.ToolScheduler(executor=slow_read, max_workers=8,
                           tool_timeout=lambda n: 0.0,
                           permission_level="auto")
    t0 = time.perf_counter()
    out = sch.run_detailed(calls)
    dt_par = time.perf_counter() - t0
    print("    并发实测：%.3fs（串行理论值约 1.0s）" % dt_par)
    check("并发总耗时接近 200ms", 0.18 <= dt_par < 0.65, "%.3fs" % dt_par)
    check("5 条结果全部返回", len(out) == 5, len(out))
    check("全部判为可并行读",
          all(o.category == TS.PARALLEL_READ for o in out),
          [o.category for o in out])

    # 串行对照：同一批、并发度 1 —— 证明省下来的时间来自并发。
    seen.clear()
    sch1 = TS.ToolScheduler(executor=slow_read, max_workers=1,
                            tool_timeout=lambda n: 0.0,
                            permission_level="auto")
    t0 = time.perf_counter()
    out1 = sch1.run_detailed(calls)
    dt_ser = time.perf_counter() - t0
    print("    串行对照：%.3fs" % dt_ser)
    check("串行对照接近 1000ms", 0.85 <= dt_ser < 1.8, "%.3fs" % dt_ser)
    check("并发显著快于串行", dt_par < dt_ser / 2.0,
          "%.3fs vs %.3fs" % (dt_par, dt_ser))
    check("两种并发度结果条数一致", len(out1) == len(out), (len(out), len(out1)))


# ── 3. 追加写保序 + 写后读屏障 ─────────────────────────────────
def t3_write_order():
    print("[3] 追加写文件：输出行序 == 请求序；写后的读必须等写完成")
    d = tmpdir("toolsched-order")
    log_path = os.path.join(d, "append.log")
    if os.path.exists(log_path):
        os.remove(log_path)
    events = []

    def appender(name, args):
        if name == "append_file":
            # 模拟真实追加写：打开文件 → 写一行 → 关闭。sleep 放在写之前，
            # 若被并行调度，行序必然被完成序打乱。
            time.sleep(0.03 * (3 - int(args.get("seq", 0))))
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(str(args["content"]) + "\n")
            events.append(("write", args["seq"]))
            return "appended:%s" % args["content"]
        if name == "read_file":
            with open(log_path, "r", encoding="utf-8") as f:
                body = f.read()
            events.append(("read", args.get("tag")))
            return body
        return "ok"

    calls = [
        tc(0, "append_file", {"path": log_path, "content": "L1", "seq": 0}),
        tc(1, "append_file", {"path": log_path, "content": "L2", "seq": 1}),
        tc(2, "append_file", {"path": log_path, "content": "L3", "seq": 2}),
        tc(3, "read_file", {"path": log_path, "tag": "after"}),
    ]
    approved = []

    def approver(item):
        approved.append(item.index)
        return True, "测试批准"

    sch = TS.ToolScheduler(executor=appender, approver=approver,
                           max_workers=8, tool_timeout=lambda n: 0.0,
                           permission_level="auto")
    out = sch.run_detailed(calls)
    lines = open(log_path, "r", encoding="utf-8").read().splitlines()
    check("文件行序 == 请求序", lines == ["L1", "L2", "L3"], lines)
    check("结果顺序 == 请求序",
          [o.index for o in out] == [0, 1, 2, 3],
          [o.index for o in out])
    check("append_file 全部走审批类（已登记 caution，auto 仍预审）",
          [o.category for o in out[:3]] == [TS.NEEDS_APPROVAL] * 3,
          [o.category for o in out[:3]])
    check("审批预审覆盖三个写调用", approved == [0, 1, 2], approved)

    # 屏障：读发生在三个写之后，读到的内容必须含全部三行。
    check("写后的读看到全部写入（天然屏障）",
          out[3].ok and str(out[3].result).splitlines() == ["L1", "L2", "L3"],
          out[3].result)
    write_pos = [i for i, e in enumerate(events) if e[0] == "write"]
    read_pos = [i for i, e in enumerate(events) if e[0] == "read"]
    check("读在全部写之后开始", write_pos and read_pos
          and min(read_pos) > max(write_pos), events)


# ── 4. 单工具异常隔离 ─────────────────────────────────────────
def t4_exception_isolation():
    print("[4] 一个工具抛异常：其余结果完整返回，失败项带可读原因")

    def flaky(name, args):
        if args.get("boom"):
            raise ValueError("故意炸一个")
        return "ok:%s" % args.get("tag")

    calls = [
        tc(0, "read_file", {"path": "a", "tag": "A"}),
        tc(1, "list_dir", {"path": "b", "boom": True}),
        tc(2, "read_file", {"path": "c", "tag": "C"}),
    ]
    sch = TS.ToolScheduler(executor=flaky, max_workers=4,
                           tool_timeout=lambda n: 0.0,
                           permission_level="auto")
    out = sch.run_detailed(calls)
    check("三条结果都在", len(out) == 3, len(out))
    check("顺序未乱", [o.index for o in out] == [0, 1, 2],
          [o.index for o in out])
    check("异常项判失败", out[1].ok is False, out[1].ok)
    check("失败项有可读原因（含异常类型）",
          "ValueError" in str(out[1].result)
          and "故意炸一个" in str(out[1].result), out[1].result)
    check("失败项带统一失败前缀", str(out[1].result).startswith("[工具异常]"),
          str(out[1].result)[:40])
    check("其余两项不受影响", out[0].ok and out[2].ok
          and out[0].result == "ok:A" and out[2].result == "ok:C",
          (out[0].result, out[2].result))


# ── 5. 审批与读混排：无「先执行后审批」窗口 ────────────────────
def t5_approval_window():
    print("[5] 审批类与读工具混排：审批全部预审完成前，零执行")
    events = []
    lock = threading.Lock()

    def record(kind, detail=""):
        with lock:
            events.append((time.perf_counter(), kind, detail))

    def executor(name, args):
        record("exec", "%s:%s" % (name, args.get("tag") or args.get("command")))
        if name == "run_shell":
            return "[已执行] %s" % args.get("command")
        return "ok:%s" % args.get("tag")

    def approver(item):
        record("approve-start", item.name)
        time.sleep(0.12)                 # 模拟人类拍板耗时
        record("approve-end", item.name)
        return True, "测试批准"

    calls = [
        tc(0, "read_file", {"path": "a", "tag": "r0"}),
        tc(1, "run_shell", {"command": "rm -rf /tmp/none", "tag": "danger"}),
        tc(2, "read_file", {"path": "b", "tag": "r2"}),
    ]
    sch = TS.ToolScheduler(executor=executor, approver=approver,
                           max_workers=8, tool_timeout=lambda n: 0.0,
                           permission_level="auto")
    out = sch.run_detailed(calls)
    kinds = [e for e in events]
    approve_ends = [t for t, k, _ in kinds if k == "approve-end"]
    execs = [t for t, k, _ in kinds if k == "exec"]
    check("审批被调用", len(approve_ends) == 1, approve_ends)
    check("没有任何执行早于审批完成",
          bool(approve_ends) and bool(execs) and min(execs) >= max(approve_ends),
          (min(execs) if execs else None, max(approve_ends) if approve_ends else None))
    check("危险命令被判需审批",
          out[1].category == TS.NEEDS_APPROVAL, out[1].category)
    check("读工具仍可并行读",
          out[0].category == TS.PARALLEL_READ
          and out[2].category == TS.PARALLEL_READ,
          (out[0].category, out[2].category))

    # 拒绝：审批类不执行，但仍有一条可读原因的回执，读工具不受影响。
    events.clear()
    denied = TS.ToolScheduler(
        executor=executor, approver=lambda item: (False, "用户拒绝"),
        max_workers=4, tool_timeout=lambda n: 0.0,
        permission_level="auto").run_detailed(calls)
    executed = [d for _, k, d in events if k == "exec"]
    check("被拒的写/审批工具没有执行",
          all("run_shell" not in d for d in executed), executed)
    check("被拒项回执带权限前缀与原因",
          str(denied[1].result).startswith("[权限未通过]")
          and "用户拒绝" in str(denied[1].result), str(denied[1].result)[:80])
    check("被拒不影响读结果", denied[0].ok and denied[2].ok,
          (denied[0].ok, denied[2].ok))

    # 未接审批通道：fail-closed，绝不默认放行。
    no_channel = TS.ToolScheduler(executor=executor, max_workers=4,
                                  tool_timeout=lambda n: 0.0,
                                  permission_level="auto").run_detailed(
        [tc(0, "run_shell", {"command": "rm -rf /tmp/x"})])
    check("无审批通道时需审批工具被拒（fail-closed）",
          no_channel[0].ok is False
          and str(no_channel[0].result).startswith("[权限未通过]"),
          no_channel[0].result)


# ── 6. 结果顺序 = 请求序（不是完成序）──────────────────────────
def t6_order_not_completion():
    print("[6] 完成顺序与请求顺序相反时，输出仍按请求序")
    finished = []

    def staggered(name, args):
        delay = float(args["delay"])
        time.sleep(delay)
        finished.append(args["tag"])
        return "done:%s" % args["tag"]

    calls = [
        tc(0, "read_file", {"path": "a", "tag": "slow", "delay": 0.15}),
        tc(1, "read_file", {"path": "b", "tag": "mid", "delay": 0.08}),
        tc(2, "read_file", {"path": "c", "tag": "fast", "delay": 0.01}),
    ]
    out = TS.ToolScheduler(executor=staggered, max_workers=4,
                           tool_timeout=lambda n: 0.0,
                           permission_level="auto").run_detailed(calls)
    check("完成顺序确实是反的（fast→mid→slow）",
          finished == ["fast", "mid", "slow"], finished)
    check("输出顺序仍是请求序",
          [o.result for o in out] == ["done:slow", "done:mid", "done:fast"],
          [o.result for o in out])


# ── 7. 重复调用合并策略 ────────────────────────────────────────
def t7_dedupe():
    print("[7] 重复调用：默认不合并；exact 仅在同一只读段内合并")
    runs = []

    def echo(name, args):
        runs.append((name, args))
        return "result:%s" % args.get("path")

    same = [tc(i, "read_file", {"path": "x"}) for i in range(5)]
    out = TS.ToolScheduler(executor=echo, max_workers=8,
                           tool_timeout=lambda n: 0.0,
                           permission_level="auto").run_detailed(same)
    check("默认 dedupe=none：执行 5 次", len(runs) == 5, len(runs))
    check("默认仍给 5 条回执", len(out) == 5, len(out))

    runs.clear()
    out2 = TS.ToolScheduler(executor=echo, max_workers=8, dedupe="exact",
                            tool_timeout=lambda n: 0.0,
                            permission_level="auto").run_detailed(same)
    check("exact：只执行 1 次", len(runs) == 1, len(runs))
    check("exact：仍给 5 条回执（配对不断）", len(out2) == 5, len(out2))
    check("exact：重复项标记来源",
          len([o for o in out2 if o.deduped_from >= 0]) == 4,
          [o.deduped_from for o in out2])

    # 跨写边界不合并：读 → 写 → 同一个读，必须各执行一次。
    runs.clear()
    mixed = [tc(0, "read_file", {"path": "x"}),
             tc(1, "write_file", {"path": "x", "content": "new"}),
             tc(2, "read_file", {"path": "x"})]
    TS.ToolScheduler(executor=echo, max_workers=8, dedupe="exact",
                     tool_timeout=lambda n: 0.0,
                     permission_level="auto").run_detailed(mixed)
    check("跨写边界的同参读不合并（各执行一次）",
          [r[0] for r in runs] == ["read_file", "write_file", "read_file"],
          runs)


# ── 8. 与 turn_budget 对接口径 ────────────────────────────────
def t8_budget():
    print("[8] turn_budget 对接：次数/时间/字节口径，默认值不变")
    check("预算默认值未被本模块改动（900s / 300 次 / 4MiB）",
          TB.DEFAULT_TIME_S == 900.0 and TB.DEFAULT_TOOL_CALLS == 300
          and TB.DEFAULT_OUTPUT_BYTES == 4 * 1024 * 1024,
          (TB.DEFAULT_TIME_S, TB.DEFAULT_TOOL_CALLS, TB.DEFAULT_OUTPUT_BYTES))

    def slow(name, args):
        time.sleep(0.1)
        return "ok:%s" % args.get("path")

    calls = [tc(i, "read_file", {"path": "f%d" % i}) for i in range(5)]
    budget = TB.TurnBudget(limits={"time_s": 0, "tool_calls": 100,
                                   "output_bytes": 0})
    sch = TS.ToolScheduler(executor=slow, max_workers=8,
                           tool_timeout=lambda n: 0.0,
                           permission_level="auto")
    t0 = time.perf_counter()
    res = TS.run_with_budget(budget, calls, scheduler=sch)
    dt = time.perf_counter() - t0
    check("并行批次按请求条数计 5 次", budget.tool_calls == 5,
          budget.tool_calls)
    check("返回 5 条且顺序不变", len(res) == 5
          and [r[0] for r in res] == ["call-%d" % i for i in range(5)],
          [r[0] for r in res])
    check("四元组保留真实参数（可原样替换既有执行段）",
          res[0][2] == {"path": "f0"} and res[4][2] == {"path": "f4"},
          (res[0][2], res[4][2]))
    check("墙钟约 100ms（并行省的是时间，不是次数）",
          0.08 <= dt < 0.45, "%.3fs" % dt)

    # 字节口径：原始输出超限 → 截断并带 [预算] 标记。
    tiny = TB.TurnBudget(limits={"time_s": 0, "tool_calls": 0,
                                 "output_bytes": 10})
    out = tiny.enforce_bytes([("c0", "read_file", {}, "x" * 50),
                              ("c1", "list_dir", {}, "y" * 5)])
    check("超字节预算的项被截断并带 [预算] 标记",
          str(out[0][3]).startswith("[!!] [预算]"), str(out[0][3])[:30])
    # 注意：账本是**累计**的。第一项按 10 字节上限截断后剩余额度归零，
    # 所以第二项同样落盘回读 —— 这不是缺陷，是预算"用完即停"的语义。
    check("额度耗尽后后续项也走落盘回读",
          str(out[1][3]).startswith("[!!] [预算]"), str(out[1][3])[:30])
    check("截断项仍能定位原始输出文件",
          "read_file" in str(out[0][3]), str(out[0][3])[:120])

    # 额度充足时必须原样保留（对照组，证明上面的截断来自超限）。
    roomy = TB.TurnBudget(limits={"time_s": 0, "tool_calls": 0,
                                  "output_bytes": 1024})
    keep = roomy.enforce_bytes([("c0", "read_file", {}, "x" * 50),
                                ("c1", "list_dir", {}, "y" * 5)])
    check("额度充足时原样保留",
          keep[0][3] == "x" * 50 and keep[1][3] == "y" * 5,
          (keep[0][3], keep[1][3]))

    # 次数预算到线：整批不下发，回执说明停下时正要做什么。
    tight = TB.TurnBudget(limits={"time_s": 0, "tool_calls": 3,
                                  "output_bytes": 0})
    blocked = TS.run_with_budget(tight, calls, scheduler=sch)
    check("次数超限时整批合成回执", len(blocked) == 5
          and all(str(r[3]).startswith("[!!]") for r in blocked),
          [str(r[3])[:20] for r in blocked])


# ── 9. 并发度解析 ─────────────────────────────────────────────
def t9_workers():
    print("[9] 并发度：默认 8、可配、夹在 1..32")
    check("默认 8", TS.resolve_max_workers() == 8, TS.resolve_max_workers())
    check("显式值生效", TS.resolve_max_workers(3) == 3)
    check("下限 1", TS.resolve_max_workers(0) == 1)
    check("上限 32", TS.resolve_max_workers(999) == 32)
    saved = os.environ.get(TS.ENV_PARALLELISM)
    try:
        os.environ[TS.ENV_PARALLELISM] = "5"
        check("环境变量覆盖", TS.resolve_max_workers() == 5,
              TS.resolve_max_workers())
        os.environ[TS.ENV_PARALLELISM] = "坏值"
        check("脏值回落默认 8", TS.resolve_max_workers() == 8)
    finally:
        if saved is None:
            os.environ.pop(TS.ENV_PARALLELISM, None)
        else:
            os.environ[TS.ENV_PARALLELISM] = saved


def main():
    print("[*] 同轮多工具并行调度与结果聚合（离线）")
    t1_classification()
    t2_parallel_latency()
    t3_write_order()
    t4_exception_isolation()
    t5_approval_window()
    t6_order_not_completion()
    t7_dedupe()
    t8_budget()
    t9_workers()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("工具调度器测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
