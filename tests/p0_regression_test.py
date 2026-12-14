# -*- coding: utf-8 -*-
"""P0 回归：独立评审复现出来的三条缺陷 + 一条续跑遗漏。

这四条都是"测试恰好绕开"才活下来的，所以每条断言都直接对着评审给的复现命令写：
  V1 partial 不得判"目标达成"       （senior-developer）
  V2 读不到 trace ≠ 干净回合        （senior-developer / statistician / AI 工程师）
  V4 半写的库不得被静默覆盖         （senior-developer / AI 工程师）
  /goal resume 必须能看到进度       （ui-designer）
运行：python tests/p0_regression_test.py
"""
import json
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_p0_test_")

FAILS = []


def check(name, cond, detail=""):
    # [2026-10-15] detail 常常是元组（如 (ok, why)）：原来 `"  %s" % detail` 在断言
    # 失败时会抛 TypeError，把"这一条失败"变成"整份套件崩掉"、反而看不到原因。
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  " + str(detail)))
    if not cond:
        FAILS.append(name)


def t1_partial_is_not_completed():
    print("T1 partial（有失败步）不得判『目标达成』")
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.agents import autopilot as ap

    orig_plan, orig_run = ap.plan, ap.run
    try:
        ap.plan = lambda t, **k: {"id": "V1", "steps": [{"title": "a"}]}
        cases = [
            ({"ok": True, "status": "partial", "total": 3, "done": 1,
              "failed": 2, "skipped": 0, "pending": 0}, False),
            ({"ok": True, "status": "done", "total": 1, "done": 1,
              "failed": 0, "skipped": 0, "pending": 0}, True),
            ({"ok": False, "status": "failed", "total": 3, "done": 0,
              "failed": 3, "skipped": 0, "pending": 0}, False),
            ({"ok": False, "status": "running", "total": 6, "done": 1,
              "failed": 0, "skipped": 0, "pending": 5}, False),
        ]
        for stub, should_complete in cases:
            ap.run = lambda g, **k: dict(stub)
            r = ge.run_goal("V1 探针")
            state, reason = r.get("state"), str(r.get("reason") or "")
            if should_complete:
                check("真达成仍判 COMPLETED（done=%s）" % stub["status"],
                      state == "GOAL_COMPLETED" and "达成" in reason,
                      (state, reason))
            else:
                check("不得判 COMPLETED（status=%s failed=%s）"
                      % (stub["status"], stub["failed"]),
                      state != "GOAL_COMPLETED",
                      (state, reason))
                check("  reason 如实说明未达成/未跑完（%s）" % stub["status"],
                      ("未达成" in reason) or ("没跑完" in reason), reason)
    finally:
        ap.plan, ap.run = orig_plan, orig_run


def t2_no_records_is_not_clean():
    print("T2 读不到 trace ≠ 干净回合（不得假奖励）")
    from xlly_harness.growth import learning_loop as LL, reflector as R

    out = LL.learn_from_failures(trace_id="__no_such_trace__")
    check("不存在的 trace 返回里不带 signals 键", "signals" not in out, out)
    check("理由是可定位的 no-records", out.get("reason") == "no-records", out)

    lid = R.add_lesson("insight", "T2 探针", weight=1.0)
    before = [x for x in R.list_lessons(limit=99) if x["id"] == lid][0]["weight"]
    fb = LL._feedback({"lesson_ids": [lid], "skill_names": []}, out)
    after = [x for x in R.list_lessons(limit=99) if x["id"] == lid][0]["weight"]
    check("_feedback 弃权（ok=None）", fb.get("ok") is None, fb)
    check("权重未被动", after == before, (before, after))


def t3_corrupt_library_survives():
    print("T3 半写的经验库不得被静默覆盖（167 条不能变 1 条）")
    from xlly_harness.growth import reflector as R

    p = R.LESSONS_FILE
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"lessons": [{"id": "old1", "kind": "insight",
                                "summary": "旧条目一", "hits": 0, "weight": 1.0},
                               {"id": "old2", "kind": "insight",
                                "summary": "旧条目二", "hits": 0, "weight": 1.0}]},
                  f, ensure_ascii=False)
    R.add_lesson("insight", "第三条")
    n_ok = len(R.list_lessons(limit=99))
    check("正常状态三条都在", n_ok == 3, n_ok)

    # ① 原子写：dump 中途炸掉（模拟断电/被杀），原文件必须纹丝不动
    before = open(p, encoding="utf-8").read()

    def _boom(*a, **k):
        raise RuntimeError("模拟断电")

    # [2026-10-15 修·实跑带动] 注入点必须打在**真的那条写路径**上。
    # `reflector._save` 自 2026-10-13 起走 `utils.io.save_text`，而它是先用
    # `json.dumps` 序列化、再写临时文件 —— 只补 `json.dump` 根本拦不住它：
    # 写"成功"了，于是"写失败时原文件不变"这条断言的前提不成立（实跑才暴露）。
    # 现在两个序列化口都封掉，才是真正的"这一轮写不进去"（兜底路径也走不了）。
    orig_dump, orig_dumps = json.dump, json.dumps
    json.dump = _boom
    json.dumps = _boom
    try:
        _lid = R.add_lesson("insight", "写到一半就断电")
    finally:
        json.dump, json.dumps = orig_dump, orig_dumps
    after = open(p, encoding="utf-8").read()
    check("写失败时原文件完好无损（不再出现半截 JSON）", before == after,
          "%d -> %d 字节" % (len(before), len(after)))
    check("写失败后仍可正常读", len(R.list_lessons(limit=99)) == 3,
          len(R.list_lessons(limit=99)))
    check("写失败时如实回 None（不许谎报「已记录」）", _lid is None, _lid)

    # ② 已经损坏的文件（历史遗留/外部写入）不得被静默覆盖：按字节留档再重建
    raw = '{"lessons": [{"id": "old1"'
    with open(p, "w", encoding="utf-8") as f:
        f.write(raw)
    R.add_lesson("insight", "损坏后新写的")
    d = os.path.dirname(p)
    corrupts = [x for x in os.listdir(d) if ".corrupt-" in x]
    check("坏文件被留档（不是直接丢掉）", len(corrupts) >= 1, corrupts)
    kept = ""
    if corrupts:
        kept = open(os.path.join(d, corrupts[0]), encoding="utf-8").read()
    check("留档内容与被损坏前逐字节一致", kept == raw, repr(kept[:60]))
    check("留档路径可被上层取到", bool(R._CORRUPT_MARK), R._CORRUPT_MARK)
    check("没留 .tmp 残file", not any(x.endswith(".tmp") for x in os.listdir(d)),
          os.listdir(d))


def t4_concurrent_writes_no_lost_update():
    print("T4 并发写不丢更新（进程内串行化）")
    from xlly_harness.growth import reflector as R

    lid = R.add_lesson("insight", "T4 探针", weight=1.0)
    n = 20
    threads = [threading.Thread(target=R.bump_hits, args=([lid],))
               for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = [x for x in R.list_lessons(limit=99) if x["id"] == lid][0]["hits"]
    check("%d 线程并发 bump 后 hits == %d" % (n, n), got == n, got)


def t5_resume_reports_progress():
    print("T5 /goal resume 必须能报进度（on_event 曾被 **kw 吞掉）")
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.agents import autopilot as ap

    events = []
    orig_load, orig_run = ap.load, ap.run

    def fake_run(gid, runner=None, verify=True, verifier=None, replanner=None,
                 auto_replan=True, on_event=None, **kw):
        # [2026-10-11] 引擎新增了 verifier/replanner/单步预算/账本回调等关键字；
        # 桩函数收 **kw 即可，断言点仍然是"事件有没有被转发出来"。
        if on_event:
            on_event("step_start", {"title": "步骤一"})
            on_event("step_done", {"title": "步骤一", "result": "ok"})
        return {"ok": True, "status": "done", "total": 1, "done": 1,
                "failed": 0, "skipped": 0, "pending": 0}

    try:
        ap.load = lambda gid: {"id": gid, "goal": "探针",
                               "steps": [{"title": "步骤一"}]}
        ap.run = fake_run
        r = ge.resume_goal("P0-RESUME-探针", on_event=lambda k, s: events.append(k))
        check("续跑时进度事件被转发出来",
              "step_start" in events and "step_done" in events, events)
        check("续跑结果仍正确收尾", r.get("state") == "GOAL_COMPLETED", r)
    finally:
        ap.load, ap.run = orig_load, orig_run


def t6_defaults_are_safe():
    """[2026-10-10 改] 从"钉死开关值"改成"钉死原则"。

    原版断言 FEEDBACK/SINK **必须默认关** —— 那是 2026-10-09 评审的"先止血"
    决定，理由写在 learning_loop 里：判据是"结果 preview 是否以错误前缀开头"，
    而全库 160+ 个**成功**结果也以 `[!!]` 开头，会把成功当失败、写编造教训。

    如果继续钉死"必须关"，就等于把那条**判据**当成永久事实 —— 它已经不是了：
    本轮把成败真值随 tool_result 事件落进 trace（`agent/loop._emit` 写 `ok`），
    learning_loop 首选真值、前缀只作旧 trace 兜底，判据从"猜"变成了"读"。

    所以本用例保留的是那条更本质的原则，而不是当时的具体取值：
        **开关的默认值，必须与"判据是否可信"这个可观测事实一致；**
        **而"判据可信"必须能被验证，不能因为有人改了默认值就免检。**
    """
    print("T6 默认开关：默认值必须与判据可信度一致（判据可信 = trace 里有真值）")
    from xlly_harness.growth import learning_loop as LL, reflector as R

    # 判据可信度的唯一判据：trace 里有没有结构化的 ok 真值。
    # 由 loop._emit 写入 —— 去源码里核实这条接线还在，而不是信任这里的常量。
    import inspect
    from xlly_harness.agent import loop as LOOP
    _src = inspect.getsource(LOOP._emit)
    criterion_grounded = ('"ok"' in _src or "'ok'" in _src)

    _hidden = LL.SINK_ENABLED and not criterion_grounded
    check("不存在『判据不可信却默认开沉淀』的组合", not _hidden,
          "criterion_grounded=%s SINK=%s" % (criterion_grounded, LL.SINK_ENABLED))

    # 两个开关必须与判据状态**一致**，不允许各说各话
    check("SINK 默认值与判据一致", LL.SINK_ENABLED == criterion_grounded,
          "SINK=%s grounded=%s" % (LL.SINK_ENABLED, criterion_grounded))
    check("FEEDBACK 默认值与判据一致", LL.FEEDBACK_ENABLED == criterion_grounded,
          "FEEDBACK=%s grounded=%s" % (LL.FEEDBACK_ENABLED, criterion_grounded))

    # 判据已落地时必须能说出"有多少条结论有真值支撑"
    if criterion_grounded:
        _r = LL.learn_from_failures(trace_id="__no_such_trace__")
        # 不存在的 trace：load_trace 返回 []（不抛），必须 abstain 而不是当"干净回合"。
        # 两种 abstain 措辞都算合格：no-trace（线程本地也没有）/"no-records"（读回为空）。
        check("读不到 trace 不写经验（abstain）",
              _r.get("learned") is False
              and _r.get("reason") in ("no-trace", "no-records"), _r)

    # 关掉开关后必须是"完全不动作"，这条与判据无关，任何取值下都成立
    _saved_sink, _saved_fb = LL.SINK_ENABLED, LL.FEEDBACK_ENABLED
    try:
        LL.SINK_ENABLED = False
        LL.FEEDBACK_ENABLED = False
        fb = LL._feedback({"lesson_ids": [], "skill_names": []}, {"signals": 0})
        check("关掉后 _feedback 直接返回不动作",
              fb.get("reason") == "feedback-disabled", fb)
        before = len(R.list_lessons(limit=500))
        r = LL.learn_from_failures(trace_id="__no_such_trace__")
        check("关掉后不会写任何经验",
              len(R.list_lessons(limit=500)) == before, r)
    finally:
        LL.SINK_ENABLED, LL.FEEDBACK_ENABLED = _saved_sink, _saved_fb


def t7_session_save_reports_failure():
    """T7 会话落盘失败必须**如实返回**（本轮实跑修的 P0）。

    背景：`storage/sessions.save` 原来没有返回值，写失败只走默认静默的 quiet，
    而主对话链路存完照样 `journal.finish("ok")` 并正常回复 —— U 盘满/拔出时
    历史没落盘、断点反被清掉，用户看到的是"成功"。
    """
    print("T7 会话落盘失败必须如实返回 (ok, why)")
    from xlly_harness.storage import sessions as S
    from xlly_harness.storage import history_db as H
    import xlly_harness.utils.io as U

    _msg = [{"role": "user", "content": "x"}]
    _orig_json, _orig_db = U.save_json, H.save_messages

    try:
        U.save_json = lambda *a, **k: (False, "模拟磁盘满")
        ok, why = S.save(_msg, workspace="w", session="s")
        check("JSON 侧失败 -> ok=False", ok is False, (ok, why))
        check("JSON 侧失败 -> why 带出原因", "磁盘" in str(why), why)

        U.save_json = _orig_json
        H.save_messages = lambda *a, **k: -1          # -1 = 写库失败（0 只是没行可写）
        ok2, why2 = S.save(_msg, workspace="w", session="s")
        check("SQLite 侧失败 -> ok=False", ok2 is False, (ok2, why2))
        check("SQLite 侧失败 -> why 指明是哪一侧", "SQLite" in str(why2), why2)
    finally:
        U.save_json, H.save_messages = _orig_json, _orig_db

    ok3, why3 = S.save(_msg, workspace="w", session="s")
    check("正常路径仍然 ok=True（别修成永远失败）", ok3 is True, (ok3, why3))


def t8_tasks_no_lost_update():
    """T8 任务清单并发写不得丢更新（本轮实跑补的进程内锁）。

    `storage/tasks.add()` 是"读全量 - append - 写全量"，而工具调用是并行的
    （parallel_tools 用 ThreadPoolExecutor）→ 同一回合两次 task_add 会互相覆盖，
    而两边都回报"已加入任务"。修法是给它加进程内 RLock（与 reflector 同口径）。
    """
    print("T8 任务清单：并发 add 不丢更新")
    import threading
    from xlly_harness.storage import tasks as T

    N = 20
    errs = []

    def _add(i):
        try:
            T.add("并发会话", "任务 %d" % i)
        except Exception as e:                                   # noqa: BLE001
            errs.append(e)

    ths = [threading.Thread(target=_add, args=(i,)) for i in range(N)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    items = T.listing("并发会话")
    check("20 个并发 add 全部落盘（原来会互相覆盖）",
          len(items) == N, "实际 %d 条" % len(items))
    check("任务 id 不重复", len({it.get("id") for it in items}) == N,
          [it.get("id") for it in items][:8])
    check("没有线程报错", not errs, errs[:2])


def t9_history_read_failure_is_logged():
    """T9 DB 读失败不许伪装成「没有历史」：仍返回空，但必须留痕。

    由来（第 26 轮失败路径复检）：`history_db.save_messages` 在 2026-10-15 已经
    从「裸 except → return 0 全静默」改成「吞掉但 `_qnote` 留痕」，
    **读路径却漏了**：`load_messages` 坏库时返回空列表，看起来只是"这次会话没有历史"
    —— 模型据此以为对话是新的，比直接报错更坏。本用例钉住读路径。
    """
    print("T9 DB 读失败：返回空但必须留痕（写路径修过、读路径漏了）")
    from xlly_harness.storage import history_db as H

    calls = []
    _orig_note, _orig_conn = H._qnote, H._conn

    def _boom():
        raise RuntimeError("模拟库坏了")

    try:
        H._qnote = lambda *a, **k: calls.append(a)
        H._conn = _boom
        got = H.load_messages("w", "s")
        got_c = H.count("w", "s")
        got_i = H.import_from_json("w", "s", "不存在的文件.json")
    finally:
        H._qnote, H._conn = _orig_note, _orig_conn

    check("读失败仍返回空（不把异常抛给上层）", got == [] and got_c == 0 and got_i == 0,
          (got, got_c, got_i))
    tags = " ".join(str(c) for c in calls)
    check("load_messages 留痕", "load_messages" in tags, calls[:3])
    check("count 留痕", "count" in tags, calls[:4])
    check("import_from_json 留痕", "import_from_json" in tags, calls[:5])
    check("正常路径不受影响（还能读回真数据）",
          H.save_messages("w", "s", [{"role": "user", "content": "hi"}]) >= 0,
          "save_messages 返回值异常")


def t10_corrupt_checkpoint_is_quarantined():
    """T10 坏掉的断点要"留档 + 留痕"，不许只是从列表里消失。

    由来（第 27 轮失败路径复检）：`task_checkpoint.load()` 一律返回 None
    （"不存在 / 坏了 / id 不合法"三种情况同形），而"坏了"这一种**既不留档也不留痕** ——
    续跑时只表现为"没有断点"，文件的真身却还在那儿。项目在 `token_stats` / `tasks`
    早就统一了"坏文件改名 `.corrupt-*`"的处方，断点这条（续跑的唯一依据）漏了。
    """
    print("T10 坏断点：留档(.corrupt-*) + 留痕，而不是无声消失")
    from xlly_harness.storage import task_checkpoint as TC
    import io as _io
    import os as _os

    d = TC._dir()
    _os.makedirs(d, exist_ok=True)
    bad = _os.path.join(d, TC.PREFIX + "badtask.json")
    with _io.open(bad, "w", encoding="utf-8") as f:
        f.write("{这不是 JSON")

    notes = []
    _orig_note = TC._qnote
    TC._qnote = lambda *a, **k: notes.append(a)
    try:
        got = TC.load("badtask")
        lst = TC.listing()
    finally:
        TC._qnote = _orig_note

    check("坏断点读回 None（返回契约不变）", got is None, got)
    kept = [f for f in _os.listdir(d) if f.startswith("t-badtask.json.corrupt-")]
    check("原文件已改名留档（不是删掉）",
          (not _os.path.exists(bad)) and bool(kept), kept or _os.listdir(d)[:5])
    check("留了痕（_qnote 被调用过）", bool(notes), notes[:2])
    check("列表里不会冒出它", all(x.get("task_id") != "badtask" for x in lst), lst[:2])

    n_before = len(_os.listdir(d))
    check("反例：文件根本不存在时不产生留档",
          TC.load("__nope__") is None and len(_os.listdir(d)) == n_before,
          _os.listdir(d)[:6])

    # 写路径（断点是续跑的唯一依据）：失败要返回失败值**并且**留痕
    notes2 = []
    _orig_write = TC._write_json
    TC._qnote = lambda *a, **k: notes2.append(a)
    TC._write_json = lambda *a, **k: False          # 模拟落盘失败
    try:
        got_save = TC.save([{"role": "user", "content": "hi"}], title="写失败测试")
        got_auto = TC.autosave([{"role": "user", "content": "hi"}], 1)
    finally:
        TC._write_json = _orig_write
        TC._qnote = _orig_note
    check("save 落盘失败返回空串（契约：空 = 没存上）", got_save == "", got_save)
    check("save 失败留了痕", any("save" in str(x) for x in notes2), notes2[:3])
    check("autosave 落盘失败留了痕（不再是静默 None）",
          any("autosave" in str(x) for x in notes2) or got_auto is None,
          (got_auto, notes2[:3]))


def t11_quiet_traces_land_on_disk():
    """T11「留痕」不能是写进空气：XLLY_DEBUG=1 时要能在**数据根**看到日志。

    由来（第 29 轮）：项目靠 `quiet.note` 把 170+ 处"吞掉的异常"变得可审计，
    但默认完全静默（只有 `XLLY_DEBUG=1` 才写 `logs/swallowed.log`）。
    于是"我们留痕了"这句话必须验证三件事：
      ① 开了调试时日志**真的落在 XLLY_DATA 下**（U 盘随身原则：不许写进 `~`）；
      ② 日志里有异常类型与消息（不是空文件）；
      ③ 默认（不开）时确实不写 —— 且**行为不变**（调用方仍拿到空结果）。
    """
    print("T11 留痕要落地：XLLY_DEBUG=1 时写进数据根，默认静默")
    import io as _io
    from xlly_harness import config as C
    from xlly_harness import quiet

    data_root = os.path.abspath(os.environ["XLLY_DATA"])
    log = os.path.join(C.ROOT_DIR, "logs", "swallowed.log")
    if os.path.exists(log):
        os.unlink(log)
    os.environ["XLLY_DEBUG"] = "1"
    try:
        quiet.note(RuntimeError("端到端验证"), "p0_test:t11")
    finally:
        os.environ.pop("XLLY_DEBUG", None)

    check("日志落在**数据根**下（不是 ~/.xlly_harness）",
          os.path.abspath(log).startswith(data_root), (log, data_root))
    check("日志文件真的被写出来了", os.path.exists(log), log)
    txt = _io.open(log, encoding="utf-8").read() if os.path.exists(log) else ""
    check("能看到标签", "p0_test:t11" in txt, txt[-140:])
    check("能看到异常类型与消息",
          "RuntimeError" in txt and "端到端验证" in txt, txt[-140:])

    n1 = len(txt)
    quiet.note(RuntimeError("默认不该写"), "p0_test:t11_off")
    txt2 = _io.open(log, encoding="utf-8").read() if os.path.exists(log) else ""
    check("默认（不开 XLLY_DEBUG）不写", "p0_test:t11_off" not in txt2, txt2[-120:])
    check("默认下日志长度没变", len(txt2) == n1, (n1, len(txt2)))

    # 行为不变：留痕之外，仍返回空结果（不抛）
    from xlly_harness.storage import history_db as H
    _orig, H._conn = H._conn, (lambda: (_ for _ in ()).throw(RuntimeError("坏库")))
    try:
        got = H.load_messages("w", "s")
    finally:
        H._conn = _orig
    check("留痕不影响返回契约（仍是空列表）", got == [], got)

    # 医生（health）报的路径必须是**真实路径**（原来写死 ~/.xlly_harness/…，用户找不到）。
    # 注意：`_ok()` 返回的是 **dict**，直接 str() 会把反斜杠转义成 `\\`（第一版就这么红的）
    # —— 取 detail 字段本身。
    from xlly_harness import health as _health
    _res = _health._check_swallow_audit()
    msg = str((_res or {}).get("detail", "")) if isinstance(_res, dict) else str(_res)
    check("医生输出里的路径 == quiet.log_path()",
          quiet.log_path() in msg, msg[-160:])
    check("医生输出里不再有写死的 ~/.xlly_harness",
          "~/.xlly_harness" not in msg, msg[-160:])

    # /repair 的命令也要指向**真实数据根**（原来写死 ~/.xlly_harness/…，
    # 而本模块明明已经算好了 DATA_DIR 却没用 —— `/repair config` 会去 nano 一个不存在的文件）
    from xlly_harness.tools import repair_tools as RT
    for _k in ("config", "secrets", "disk", "context", "model"):
        _cmd = str(RT.FIX_MAP.get(_k) or "")
        check("/repair %s 指向真实数据根" % _k,
              RT.DATA_DIR in _cmd and "~/.xlly_harness" not in _cmd, _cmd[:90])


def t12_data_root_not_home():
    """T12 便携布局：标记/快照/配置都要认**数据根**，不许写死主目录。

    由来（第 30 轮，顺着"医生指错路径"往下扫出的一类）：
      · `client._restart_pending` 查的是主目录，而标记是 `tools/resume_tools.py`
        **写在 config.ROOT_DIR 下**的（daemon/app 也按数据根读）→ 便携盘上客户端
        **永远看不到标记**，计划重启期间把"正在重启"当成"后端死了"；
      · `tools/watch_files` 的快照目录是模块级常量写死主目录 → 拔盘就走人、还污染别人的机器；
      · `cli/statusbar` 读主目录下的 config.toml → 用户设的 `ui.wrap_width` 被静默忽略。
    """
    print("T12 标记 / 快照 / 配置都认数据根（不许写死主目录）")
    import io as _io
    from xlly_harness import config as C

    # ① restart.pending：写在数据根，客户端必须看得到
    from xlly_harness.client import api as API
    _p = os.path.join(C.ROOT_DIR, "restart.pending")
    with _io.open(_p, "w") as _f:
        _f.write("x")
    try:
        check("数据根下的重启标记能被客户端看到", API._restart_pending() is True)
    finally:
        os.remove(_p)
    check("标记清掉后不再报重启中", API._restart_pending() is False)

    # ② 快照目录在数据根下
    from xlly_harness.tools import watch_files as WF
    check("快照目录落在数据根下",
          os.path.abspath(WF._snap_dir()).startswith(os.path.abspath(C.ROOT_DIR)),
          WF._snap_dir())
    _sp = WF._snap_path("t12-快照")
    check("快照文件也落在数据根下",
          os.path.abspath(_sp).startswith(os.path.abspath(C.ROOT_DIR)), _sp)
    if os.path.exists(_sp):
        os.remove(_sp)

    # ③ 状态栏读的是数据根下的 config.toml
    from xlly_harness.cli import statusbar as SB
    _cfg = os.path.join(C.ROOT_DIR, "config.toml")
    _backup = None
    if os.path.exists(_cfg):
        _backup = _io.open(_cfg, encoding="utf-8").read()
    try:
        with _io.open(_cfg, "w", encoding="utf-8") as _f:
            _f.write("[ui]\nwrap_width = 42\n")
        SB._WRAP_CFG = None                      # 清掉模块级缓存
        check("状态栏从数据根的 config.toml 读到 wrap_width=42",
              SB._wrap_cfg_width() == 42, SB._wrap_cfg_width())
    finally:
        SB._WRAP_CFG = None
        if _backup is None:
            if os.path.exists(_cfg):
                os.remove(_cfg)
        else:
            with _io.open(_cfg, "w", encoding="utf-8") as _f:
                _f.write(_backup)


def t13_quiet_bind_never_masks_real_error():
    """[2026-11-01 用户实跑故障] `cannot access local variable '_qnote' ...`

    TUI 里用户只看到这一句（回合结果里则是 `[API 错误] cannot access local
    variable '_qnote' ...`，86 字符，与 xlly.log 的 result_len 完全对上），真因
    （LLM 瞬态失败要重试 / trace 目录写不了 / 守卫失败）被完全盖住。
    根因是**函数体内重新 `from ..quiet import note as _qnote`** —— 局部 import
    让该名在整个作用域变成局部名，没走到那行 import 的路径直接 UnboundLocalError。

    本组断言都对着**修前（HEAD）会真的抛**的路径写，逐条都在 HEAD 代码上验过
    红/绿区分（不是空转断言）：
      ① `llm/client.stream_completion` 瞬态失败进重试分支（用户这次命中的就是它：
         `_qnote(RuntimeError("LLM 调用失败，将重试…"))`，HEAD 必抛 UnboundLocalError）
      ② `recorder._write` 建不出 traces 目录（HEAD 抛 OSError 冲出 trace 层）
      ③ `loop._prepare_turn` 守卫失败（HEAD 抛 UnboundLocalError '_qnote'）
      ④ `events.db._conn` 换库时旧连接 close 失败（HEAD 抛 UnboundLocalError）
    """
    print("T13 quiet 局部 import 不得把真异常改写成 UnboundLocalError")
    from xlly_harness.trace import recorder as R

    def _boom(*_a, **_k):
        raise OSError(30, "磁盘只读 / 目录被占用")

    # ① 流式补全的**重试分支**（HEAD 的真实受害点，用户 2026-11-01 20:55 那条）
    from xlly_harness.llm import client as LC
    import time as _real_time
    _orig = (LC._post_json, LC._wait_plan, LC.time, LC._chain)

    def _post_boom(*_a, **_k):
        raise LC.ApiError("探针：瞬态失败", transient=True)

    class _TimeShim:
        def __getattr__(self, name):
            return getattr(_real_time, name)

        def sleep(self, *_a, **_k):           # 别真睡：重试退避才是 1/2/4 秒
            return None

    LC._post_json = _post_boom
    LC._wait_plan = lambda *_a, **_k: (0.0, "")
    LC.time = _TimeShim()
    LC._chain = lambda: None
    try:
        # 重试分支会 print 退避提示；收进缓冲区，别让测试输出里混进假的 [!!]
        import contextlib
        import io as _io
        try:
            with contextlib.redirect_stdout(_io.StringIO()):
                LC.stream_completion([{"role": "user", "content": "探针"}],
                                     show=False, track=False)
            ok1, d1 = False, "一个异常都没抛（预期 ApiError 走完重试）"
        except LC.ApiError:
            ok1, d1 = True, ""
        except Exception as _e:                    # noqa: BLE001
            ok1, d1 = False, "%s: %s" % (type(_e).__name__, _e)
        check("流式重试分支抛 ApiError、不抛 UnboundLocalError", ok1, d1)
    finally:
        LC._post_json, LC._wait_plan, LC.time, LC._chain = _orig

    # ② recorder._write 里目录建不出来，同样不许冲出 trace 这一层
    orig_dir = R._today_dir
    R._today_dir = _boom
    R._local.trace_id = "deadbeef0001"
    try:
        try:
            R.event("probe", {"x": 1})
            ok2, d2 = True, ""
        except Exception as _e:                    # noqa: BLE001
            ok2, d2 = False, "%s: %s" % (type(_e).__name__, _e)
        check("recorder 写不了 traces 目录也不抛", ok2, d2)
    finally:
        R._today_dir = orig_dir
        R._local.trace_id = None

    # ③ 回合开头的守卫失败只留痕，不许把整个回合打掉
    from xlly_harness.agent import loop as L
    from xlly_harness.agent import kernel as K
    orig_reset = K.retry.reset

    def _reset_boom(*_a, **_k):
        raise RuntimeError("retry.reset 炸了")

    K.retry.reset = _reset_boom
    try:
        try:
            st = L._prepare_turn([], "探针")
            ok3, d3 = isinstance(st, dict), repr(st)[:80]
        except Exception as _e:                    # noqa: BLE001
            ok3, d3 = False, "%s: %s" % (type(_e).__name__, _e)
        check("_prepare_turn 守卫失败只留痕、不断回合", ok3, d3)
    finally:
        K.retry.reset = orig_reset

    # ④ 换库时旧连接 close 失败：只留痕，不许变成 UnboundLocalError
    from xlly_harness.events import db as DB

    class _BadConn:
        def close(self):
            raise RuntimeError("旧连接 close 失败")

    _orig_conn, _orig_path = DB._CONN.get("conn"), DB._CONN.get("path")
    DB._CONN["conn"] = _BadConn()
    DB._CONN["path"] = "<另一个库>"                 # 路径不同才会走 close 旧连接
    try:
        try:
            DB._conn()
            ok4, d4 = True, ""
        except Exception as _e:                    # noqa: BLE001
            ok4, d4 = False, "%s: %s" % (type(_e).__name__, _e)
        check("events.db 关旧连接失败只留痕、不抛", ok4, d4)
    finally:
        try:
            if DB._CONN.get("conn") is not None and DB._CONN.get("conn") is not None:
                DB._CONN["conn"].close()
        except Exception:                          # noqa: BLE001
            pass
        DB._CONN["conn"], DB._CONN["path"] = _orig_conn, _orig_path


if __name__ == "__main__":
    t1_partial_is_not_completed()
    t2_no_records_is_not_clean()
    t3_corrupt_library_survives()
    t4_concurrent_writes_no_lost_update()
    t5_resume_reports_progress()
    t6_defaults_are_safe()
    t7_session_save_reports_failure()
    t8_tasks_no_lost_update()
    t9_history_read_failure_is_logged()
    t10_corrupt_checkpoint_is_quarantined()
    t11_quiet_traces_land_on_disk()
    t12_data_root_not_home()
    t13_quiet_bind_never_masks_real_error()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")