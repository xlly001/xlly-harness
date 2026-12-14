# -*- coding: utf-8 -*-
"""Web/接口端与终端**同一套 /goal 语义**（自续分流）+ 服务端 run_turn 契约。

背景（[2026-10-18] 工程级缺口）：
  `server/routes_mode.py:_worker` 原来对 kind="goal"/"resume" **无条件**走老拆步链
  （`engine.run_goal` / `engine.resume_goal`），而终端 `cli/slash_commands._goal_selfdrive`
  在 `selfdrive_enabled()` 时走 `run_selfdrive`。同一个 /goal，从 Web 发和从终端发
  语义不同：进度口径、能否 `goal_done` 收尾、续跑上限全跟着入口变。
  终端那边早就修过"resume 去 load 没有 steps 的自续目标 → 立刻 PAUSED"，Web 没跟上。

本测试钉住两件事：
  1) **分流**：开关打开走自续，关闭走老链；resume 还要看盘上目标是不是自续的。
  2) **run_turn 契约**：服务端自调用 /v1/chat 跑"正常回合"时，正文、工具数、
     终止状态、用量差值都要如实透出；**拿不到用量就不填**（不编数）；
     停止请求必须 interrupt 掉在跑的回合并抛 CircuitBreak。

运行：python tests/goal_web_selfdrive_test.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_websd_test_")
os.environ["XLLY_PORT"] = "8765"
os.environ.pop("XLLY_HOST", None)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


class _Calls:
    def __init__(self):
        self.names = []

    def rec(self, name, kwargs=None):
        self.names.append((name, kwargs or {}))


def _prep(kind, text="做一件小事"):
    """在 routes_mode 里造一个 running 的 job，返回 jid。"""
    from xlly_harness.server import routes_mode as M
    jid = "t-" + kind
    with M._LOCK:
        M._JOBS[jid] = {"jid": jid, "kind": kind, "text": text, "arch": "",
                        "status": "running", "started": 0.0, "events": [],
                        "stop": False, "result": {}}
        M._ACTIVE["jid"] = jid
    return jid


def _patch_engine(calls):
    """把四个入口都换成记录器（不真跑目标）。"""
    from xlly_harness.goal_mode import engine as ge

    def _fake_goal(text, **kw):
        calls.rec("run_goal", {"text": text})
        return {"ok": True, "status": "done", "reason": "fake-run_goal"}

    def _fake_sd(text, run_turn, **kw):
        calls.rec("run_selfdrive", {"text": text, "resume": kw.get("resume"),
                                    "run_turn": run_turn})
        return {"ok": True, "status": "done", "reason": "fake-run_selfdrive"}

    def _fake_resume_goal(**kw):
        calls.rec("resume_goal")
        return {"ok": True, "status": "done", "reason": "fake-resume_goal"}

    orig = (ge.run_goal, ge.run_selfdrive, ge.resume_goal,
            ge.selfdrive_enabled, ge.selfdrive_resumable)
    ge.run_goal = _fake_goal
    ge.run_selfdrive = _fake_sd
    ge.resume_goal = _fake_resume_goal
    return ge, orig


def _restore(ge, orig):
    (ge.run_goal, ge.run_selfdrive, ge.resume_goal,
     ge.selfdrive_enabled, ge.selfdrive_resumable) = orig


def _cleanup(jid):
    from xlly_harness.server import routes_mode as M
    with M._LOCK:
        M._JOBS.pop(jid, None)
        if M._ACTIVE.get("jid") == jid:
            M._ACTIVE["jid"] = ""


def t1_goal_selfdrive_on():
    print("T1 开关打开：kind=goal 必须走 run_selfdrive，不再走老链")
    from xlly_harness.server import routes_mode as M
    calls = _Calls()
    ge, orig = _patch_engine(calls)
    jid = ""
    try:
        ge.selfdrive_enabled = lambda: True
        jid = _prep("goal")
        M._worker(jid)
        names = [n for n, _ in calls.names]
        check("调了 run_selfdrive", "run_selfdrive" in names, names)
        check("没调 run_goal", "run_goal" not in names, names)
        kw = dict(calls.names).get("run_selfdrive") or {}
        check("resume=False（新建目标）", kw.get("resume") is False, kw.get("resume"))
        check("目标原文透传", kw.get("text") == "做一件小事", kw.get("text"))
        check("给了 run_turn 可调用", callable(kw.get("run_turn")))
    finally:
        _restore(ge, orig)
        if jid:
            _cleanup(jid)


def t2_goal_selfdrive_off():
    print("T2 开关关闭：kind=goal 保持老拆步链（行为不变）")
    from xlly_harness.server import routes_mode as M
    calls = _Calls()
    ge, orig = _patch_engine(calls)
    jid = ""
    try:
        ge.selfdrive_enabled = lambda: False
        jid = _prep("goal")
        M._worker(jid)
        names = [n for n, _ in calls.names]
        check("调了 run_goal", "run_goal" in names, names)
        check("没调 run_selfdrive", "run_selfdrive" not in names, names)
    finally:
        _restore(ge, orig)
        if jid:
            _cleanup(jid)


def t3_resume_selfdrive():
    print("T3 resume：自续目标必须用自续续跑（否则立刻又 PAUSED）")
    from xlly_harness.server import routes_mode as M
    calls = _Calls()
    ge, orig = _patch_engine(calls)
    jid = ""
    try:
        ge.selfdrive_enabled = lambda: True
        ge.selfdrive_resumable = lambda *a, **k: True
        jid = _prep("resume", text="")
        M._worker(jid)
        names = [n for n, _ in calls.names]
        check("调了 run_selfdrive", "run_selfdrive" in names, names)
        check("没调 resume_goal", "resume_goal" not in names, names)
        kw = dict(calls.names).get("run_selfdrive") or {}
        check("resume=True", kw.get("resume") is True, kw.get("resume"))
        check("续跑传空目标（引擎从盘上补）", kw.get("text") == "", repr(kw.get("text")))
    finally:
        _restore(ge, orig)
        if jid:
            _cleanup(jid)


def t4_resume_not_selfdrive():
    print("T4 resume：盘上不是自续目标时，仍走老链 resume_goal")
    from xlly_harness.server import routes_mode as M
    calls = _Calls()
    ge, orig = _patch_engine(calls)
    jid = ""
    try:
        ge.selfdrive_enabled = lambda: True
        ge.selfdrive_resumable = lambda *a, **k: False
        jid = _prep("resume", text="")
        M._worker(jid)
        names = [n for n, _ in calls.names]
        check("调了 resume_goal", "resume_goal" in names, names)
        check("没调 run_selfdrive", "run_selfdrive" not in names, names)
    finally:
        _restore(ge, orig)
        if jid:
            _cleanup(jid)


class _FakeClient:
    """冒充 client.api.XllyClient：chat -> turn_id，stream -> 事件流，status -> 用量。"""
    instances = []

    def __init__(self, base="", **kw):
        # [2026-10-18] 真实 XllyClient 新增 insecure_tls（云端自签 TLS 自调用）；
        # 替身必须吃下未知 kwargs，否则"实现加参数、测试替身崩"这种纯噪音失败。
        self.base = base
        self.kw = dict(kw)
        self.interrupted = []
        self.status_calls = 0
        self._tokens = 1000
        self.chat_texts = []
        _FakeClient.instances.append(self)

    def chat(self, text, session=None, images=None, goal_auto=False):
        # [2026-11-08 R136.29] routes_mode._turn 会传 goal_auto，假件跟上签名。
        self.chat_texts.append(text)
        return {"ok": True, "turn_id": "tid-1"}

    def stream(self, tid, on_idle=None, **kw):
        if on_idle:
            on_idle()
        yield "content", {"text": "已经"}
        if on_idle:
            on_idle()
        yield "content", {"text": "做完"}
        yield "tool_call", {"name": "write_file"}
        if on_idle:
            on_idle()
        yield "end", {"status": "ok"}

    def status(self):
        self.status_calls += 1
        if self.status_calls == 1:
            return {"tokens": {"total": self._tokens, "calls": 10}}
        return {"tokens": {"total": self._tokens + 500, "calls": 11}}

    def interrupt(self, tid):
        self.interrupted.append(tid)


def t5_run_turn_contract():
    print("T5 服务端 run_turn：正文/工具数/终止状态/用量差值都要如实透出")
    from xlly_harness.client import api as A
    from xlly_harness.server import routes_mode as M
    orig = A.XllyClient
    _FakeClient.instances = []
    A.XllyClient = _FakeClient
    try:
        turn = M._selfdrive_run_turn("jid-x")
        text, meta = turn("第 1 轮的提示词")
        check("正文拼起来了", text == "已经做完", repr(text))
        check("content_chars = 去空后的长度", meta.get("content_chars") == 4,
              meta.get("content_chars"))
        check("工具数 = 1", meta.get("tools") == 1, meta.get("tools"))
        check("终止状态透出 ok", meta.get("stop") == "ok", meta.get("stop"))
        check("用量差值 = 500", meta.get("tokens") == 500, meta.get("tokens"))
        check("用量来源标 provider", meta.get("usage_source") == "provider",
              meta.get("usage_source"))
        check("提示词原样发出",
              _FakeClient.instances[0].chat_texts == ["第 1 轮的提示词"],
              _FakeClient.instances[0].chat_texts)
    finally:
        A.XllyClient = orig


def t6_no_fabricated_usage():
    print("T6 拿不到用量就**不填**（不编数）")
    from xlly_harness.client import api as A
    from xlly_harness.server import routes_mode as M
    orig = A.XllyClient

    class _NoUsage(_FakeClient):
        def status(self):
            raise RuntimeError("status 挂了")

    A.XllyClient = _NoUsage
    _FakeClient.instances = []
    try:
        turn = M._selfdrive_run_turn("jid-y")
        _text, meta = turn("推进")
        check("没有 tokens 字段", "tokens" not in meta, meta)
        check("没有 usage_source 字段", "usage_source" not in meta, meta)
    finally:
        A.XllyClient = orig


def t7_stop_interrupts_turn():
    print("T7 停止请求：interrupt 掉在跑的回合 + 抛 CircuitBreak（不谎报已停）")
    from xlly_harness.client import api as A
    from xlly_harness.goal_mode.engine import CircuitBreak
    from xlly_harness.server import routes_mode as M
    orig = A.XllyClient
    _FakeClient.instances = []
    A.XllyClient = _FakeClient
    jid = _prep("goal")
    try:
        with M._LOCK:
            M._JOBS[jid]["stop"] = True
        turn = M._selfdrive_run_turn(jid)
        raised = None
        try:
            turn("推进")
        except CircuitBreak as e:
            raised = e
        except Exception as e:                                   # noqa: BLE001
            raised = e
        check("抛的是 CircuitBreak", isinstance(raised, CircuitBreak), repr(raised))
        inst = _FakeClient.instances[0]
        check("调用了 interrupt(tid)", inst.interrupted == ["tid-1"],
              inst.interrupted)
    finally:
        A.XllyClient = orig
        _cleanup(jid)


def t8_server_base():
    print("T8 服务端自调用地址：回环 + XLLY_PORT，0.0.0.0 要换成 127.0.0.1")
    from xlly_harness.server import routes_mode as M
    old = os.environ.get("XLLY_HOST")
    try:
        os.environ["XLLY_PORT"] = "9123"
        os.environ.pop("XLLY_HOST", None)
        check("默认回环", M._server_base() == "http://127.0.0.1:9123", M._server_base())
        os.environ["XLLY_HOST"] = "0.0.0.0"
        check("0.0.0.0 -> 127.0.0.1",
              M._server_base() == "http://127.0.0.1:9123", M._server_base())
    finally:
        os.environ["XLLY_PORT"] = "8765"
        if old is None:
            os.environ.pop("XLLY_HOST", None)
        else:
            os.environ["XLLY_HOST"] = old


def t9_selfdrive_budget_guard():
    print("T9 自续必须过每日预算闸（老链有、自续原来没有）")
    from xlly_harness import cost
    from xlly_harness.goal_mode import engine as ge
    orig = cost.budget_guard
    try:
        cost.budget_guard = lambda who="": (False, "今日已花超 daily_usd")
        called = {"turn": 0}

        def _turn(_p):
            called["turn"] += 1
            return ("x", {})

        res = ge.run_selfdrive("目标", _turn)
        check("返回 budget_blocked", bool(res.get("budget_blocked")), res)
        check("状态是 FAILED", res.get("state") == ge.GOAL_FAILED, res.get("state"))
        check("一轮都没跑（不花钱）", called["turn"] == 0, called["turn"])
        check("reason 带上预算原因", "daily_usd" in str(res.get("reason")), res.get("reason"))
    finally:
        cost.budget_guard = orig


def t10_selfdrive_single_writer():
    print("T10 自续必须拿跨进程单写者锁：被占用时如实拒绝，不并发写 goal_state")
    from xlly_harness.agents import engine_lock as L
    from xlly_harness.goal_mode import engine as ge
    o_acq, o_busy = L.acquire, L.busy_message
    try:
        L.acquire = lambda who="": (False, {"holder": "pid 999（目标模式）"})
        L.busy_message = lambda who, info: "已有引擎在跑：%s" % (info or {}).get("holder")
        called = {"turn": 0}

        def _turn(_p):
            called["turn"] += 1
            return ("x", {})

        res = ge.run_selfdrive("目标", _turn)
        check("返回 engine_busy", bool(res.get("engine_busy")), res)
        check("状态 PAUSED（不谎报已完成）", res.get("state") == ge.GOAL_PAUSED,
              res.get("state"))
        check("一轮都没跑", called["turn"] == 0, called["turn"])
    finally:
        L.acquire, L.busy_message = o_acq, o_busy


def t11_selfdrive_lock_released():
    print("T11 锁在正常路径与异常路径都要释放（否则之后每次 /goal 都被自己的锁挡住）")
    from xlly_harness.agents import engine_lock as L
    from xlly_harness.goal_mode import engine as ge
    o_acq, o_rel, o_impl = L.acquire, L.release, ge._run_selfdrive_impl
    released = []
    try:
        L.acquire = lambda who="": (True, {"token": "TOK-1"})
        L.release = lambda tok: released.append(tok)
        ge._run_selfdrive_impl = lambda *a, **k: {"ok": True, "state": ge.GOAL_COMPLETED}
        _r = ge.run_selfdrive("目标", lambda p: ("x", {}))
        check("正常路径释放了锁", released == ["TOK-1"], released)

        released.clear()

        def _boom(*a, **k):
            raise RuntimeError("半路炸了")

        ge._run_selfdrive_impl = _boom
        try:
            ge.run_selfdrive("目标", lambda p: ("x", {}))
        except RuntimeError:
            pass
        check("异常路径也释放了锁", released == ["TOK-1"], released)
    finally:
        L.acquire, L.release, ge._run_selfdrive_impl = o_acq, o_rel, o_impl


def t12_resume_sets_in_progress():
    print("T12 自续续跑必须先把状态改回 IN_PROGRESS（否则跑完第 1 个续跑轮就被"
          "「外部停止二次确认」当成被停掉）")
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode import state as gs
    # 造一个"跑满轮数落 PAUSED、armed 仍为真"的现场（就是 resume 的真实前置）
    st = ge.arm_selfdrive("续跑目标：写点什么", max_rounds=1)
    ge._put_state(st, ge.GOAL_PAUSED, "自续已跑满 1 轮仍未达成")
    ge.save_state(st)
    seen = {}

    def _turn(_p):
        seen["state"] = str((gs.load_state() or {}).get("state") or "")
        return ("正在推进", {"content_chars": 4, "tools": 0, "stop": "ok"})

    res = ge.run_selfdrive("", _turn, resume=True, max_rounds=1)
    check("续跑时状态是 IN_PROGRESS（不是 PAUSED）",
          seen.get("state") == ge.GOAL_IN_PROGRESS, seen.get("state"))
    # 一轮之后仍应正常走到"跑满"而不是被误判成外部停止
    _reason = str((res or {}).get("reason") or "")
    check("跑满后 reason 是「跑满」而不是「外部停」",
          "跑满" in _reason or "轮" in _reason, _reason)


def t14_resume_resets_claim_streak():
    print("T14 续跑要复位「证据驳回连续计数」（人工介入=新机会，不继承自动重试的惩罚）")
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode import state as gs
    st = ge.arm_selfdrive("复位目标", max_rounds=1)
    sd = ge._selfdrive_of(st)
    sd["claim_reject_streak"] = 3
    sd["last_missing_sig"] = "A|B"
    sd["evidence_asked"] = True
    sd["evidence_blocked"] = True
    st["selfdrive"] = sd
    ge._put_state(st, ge.GOAL_PAUSED, "同一批产出物连续 3 次不在盘上")
    ge.save_state(st)
    seen = {}

    def _turn(_p):
        _sd = (gs.load_state() or {}).get("selfdrive") or {}
        seen["streak"] = _sd.get("claim_reject_streak")
        seen["sig"] = _sd.get("last_missing_sig")
        seen["asked"] = _sd.get("evidence_asked")
        seen["blocked"] = _sd.get("evidence_blocked")
        return ("推进", {"content_chars": 2, "tools": 0, "stop": "ok"})

    ge.run_selfdrive("", _turn, resume=True, max_rounds=1)
    check("streak 已复位为 0", seen.get("streak") == 0, seen.get("streak"))
    check("缺口签名已清空", not seen.get("sig"), seen.get("sig"))
    check("evidence_asked 已复位", seen.get("asked") is False, seen.get("asked"))
    check("evidence_blocked 已复位", seen.get("blocked") is False, seen.get("blocked"))


def t15_changing_gap_resets_streak():
    print("T15 缺口**变了**就不该算「连续同一批」，不能误杀正在换方向的模型")
    from xlly_harness.agents import engine_lock as L
    from xlly_harness.goal_mode import engine as ge
    o_acq, o_rel = L.acquire, L.release
    o_done, o_verify = ge.selfdrive_done, ge._verify_selfdrive_claim
    seq = {"i": 0}
    try:
        L.acquire = lambda who="": (True, {"token": "TOK-G"})
        L.release = lambda tok: None
        # 每轮都"声称达成"，但缺失的产出物每轮不同 -> 签名每次都变
        gaps = [("a.txt",), ("b.txt",), ("c.txt",), ("d.txt",), ("e.txt",),
                ("f.txt",)]

        def _verify(_st):
            i = min(seq["i"], len(gaps) - 1)
            seq["i"] += 1
            return (), gaps[i]

        def _done(_st):
            return True, "每轮都声称达成"

        ge._verify_selfdrive_claim = _verify
        ge.selfdrive_done = _done

        def _turn(_p):
            return ("推进中", {"content_chars": 3, "tools": 0, "stop": "ok"})

        res = ge.run_selfdrive("换方向的目标", _turn, max_rounds=5)
        # 缺口每次都不同 -> streak 始终是 1 -> 不该在"连续 3 次"处停下，
        # 应该正常跑到轮数上限（这就是"不误杀"）。
        check("跑到轮数上限而不是被驳回上限拦下",
              str(res.get("reason") or "").find("跑满") >= 0, res.get("reason"))
        check("跑满 5 轮", int(res.get("rounds") or 0) == 5, res.get("rounds"))
    finally:
        L.acquire, L.release = o_acq, o_rel
        ge.selfdrive_done, ge._verify_selfdrive_claim = o_done, o_verify


def t16_lock_detects_pid_reuse():
    print("T16 崩溃后 restart：pid 被复用也要能接管陈旧锁（否则 resume 被挡到 2 小时 TTL）")
    import json as _json
    import os as _os
    import time as _time
    from xlly_harness.agents import engine_lock as L
    p = L._path()
    m1 = L._proc_marker()
    check("同进程两次实例标识一致", m1 and m1 == L._proc_marker(), m1)
    if not m1:
        print("  [..] 取不到实例标识（平台不支持），跳过复用判定")
        return
    # 1) 活锁：同 pid + 正确标识 -> 必须拒绝
    ok0, info0 = L.acquire("测试活锁")
    check("首次上锁成功", ok0 is True, info0)
    ok1, why1 = L.acquire("测试抢锁")
    check("活锁被拒（同进程第二次）", ok1 is False, why1)
    L.release((info0 or {}).get("token"))
    # 2) 模拟 pid 复用：pid 写成"活着的自己"，但实例标识是假的（= 旧进程留下的锁）
    fake = {"kind": "目标模式（自续）", "pid": _os.getpid(), "token": "dead",
            "started": _time.time(), "proc": "wDEADBEEF"}
    try:
        with open(p, "w", encoding="utf-8") as f:
            _json.dump(fake, f)
        ok2, info2 = L.acquire("测试接管")
        check("pid 被复用 -> 判陈旧并接管", ok2 is True, info2)
        L.release((info2 or {}).get("token"))
        # 3) 旧格式（没有 proc 字段）必须保持原行为：pid 活 -> 拒绝（向后兼容）
        with open(p, "w", encoding="utf-8") as f:
            _json.dump({"kind": "老锁", "pid": _os.getpid(), "token": "old",
                        "started": _time.time()}, f)
        ok3, _w3 = L.acquire("测试旧格式")
        check("旧格式锁仍按 pid 判活（向后兼容）", ok3 is False, _w3)
        L.release("old")
        # 4) **僵尸进程**：已 kill 但句柄还没关的子进程，pid 仍可 OpenProcess、
        #    创建时间也查得到 —— 必须判"不存活"（否则死进程的锁永远不陈旧，
        #    崩溃重启后 resume 被挡到 2 小时 TTL；这是 E2E 场景 F 的真因）。
        import subprocess as _sp
        import sys as _sys
        child = _sp.Popen([_sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            _time.sleep(0.5)
            check("活着的子进程判活", L._alive(child.pid) is True, child.pid)
            child.kill()
            _time.sleep(0.3)
            check("已 kill 但句柄未关 -> 判死（僵尸 pid 不算活）",
                  L._alive(child.pid) is False, child.pid)
        finally:
            try:
                child.wait(timeout=5)
            except Exception:                                    # noqa: BLE001
                pass
    finally:
        try:
            L.release("")
        except Exception:                                        # noqa: BLE001
            pass


def t17_result_carries_usage():
    print("T17 自续返回体要带用量（Web 任务结果看得到 token 与来源，不编数）")
    from xlly_harness.agents import engine_lock as L
    from xlly_harness.goal_mode import engine as ge
    o_acq, o_rel = L.acquire, L.release
    o_done, o_verify = ge.selfdrive_done, ge._verify_selfdrive_claim
    try:
        L.acquire = lambda who="": (True, {"token": "TOK-U"})
        L.release = lambda tok: None
        ge.selfdrive_done = lambda _st: (True, "完成")
        ge._verify_selfdrive_claim = lambda _st: ((), ())   # 没声称产出物 -> 不拦

        def _turn(_p):
            return ("做完了", {"content_chars": 3, "tools": 1, "stop": "ok",
                               "tokens": 1234, "usage_source": "provider"})

        res = ge.run_selfdrive("带用量的目标", _turn, max_rounds=1)
        check("返回体带 tokens", int(res.get("tokens") or 0) == 1234,
              res.get("tokens"))
        check("返回体带 usage_source", res.get("usage_source") == "provider",
              res.get("usage_source"))
        # 拿不到用量时不许编数
        def _turn2(_p):
            return ("做完了", {"content_chars": 3, "tools": 0, "stop": "ok"})

        res2 = ge.run_selfdrive("没有用量的目标", _turn2, max_rounds=1)
        check("没有用量时 tokens 为 0（不编数）",
              int(res2.get("tokens") or 0) == 0, res2.get("tokens"))
    finally:
        L.acquire, L.release = o_acq, o_rel
        ge.selfdrive_done, ge._verify_selfdrive_claim = o_done, o_verify


def t13_budget_checked_every_round():
    print("T13 每轮都要复查每日美元预算（长跑不能只判开跑那一次）")
    from xlly_harness import cost
    from xlly_harness.agents import engine_lock as L
    from xlly_harness.goal_mode import engine as ge
    o_bg, o_acq, o_rel = cost.budget_guard, L.acquire, L.release
    calls = {"n": 0}
    turns = {"n": 0}

    def _bg(label=""):
        calls["n"] += 1
        # 第 1 次 = 开跑闸；第 2 次 = 第 1 轮前复查；从第 3 次起判超预算
        if calls["n"] <= 2:
            return (True, "")
        return (False, "[预算熔断] 今日已花 $9.99，超过 daily_usd=$1.00，未启动。")

    def _turn(_p):
        turns["n"] += 1
        return ("推进中", {"content_chars": 3, "tools": 0, "stop": "ok"})

    try:
        cost.budget_guard = _bg
        L.acquire = lambda who="": (True, {"token": "TOK-B"})   # 不碰真锁文件
        L.release = lambda tok: None
        res = ge.run_selfdrive("长跑目标", _turn, max_rounds=5)
        check("只跑了 1 轮就被预算拦下", turns["n"] == 1, turns["n"])
        check("最终 PAUSED（可次日 resume）",
              str(res.get("state")) == ge.GOAL_PAUSED, res.get("state"))
        check("reason 说明是预算熔断",
              "预算" in str(res.get("reason")), res.get("reason"))
        check("轮内确实复查了预算（调用 >= 3 次）", calls["n"] >= 3, calls["n"])
    finally:
        cost.budget_guard, L.acquire, L.release = o_bg, o_acq, o_rel


def main():
    print("=" * 60)
    print("Web/接口端 = 终端：/goal 自续分流 + 服务端 run_turn 契约 + 自续护栏")
    print("=" * 60)
    t1_goal_selfdrive_on()
    t2_goal_selfdrive_off()
    t3_resume_selfdrive()
    t4_resume_not_selfdrive()
    t5_run_turn_contract()
    t6_no_fabricated_usage()
    t7_stop_interrupts_turn()
    t8_server_base()
    t9_selfdrive_budget_guard()
    t10_selfdrive_single_writer()
    t11_selfdrive_lock_released()
    t12_resume_sets_in_progress()
    t13_budget_checked_every_round()
    t14_resume_resets_claim_streak()
    t15_changing_gap_resets_streak()
    t16_lock_detects_pid_reuse()
    t17_result_carries_usage()
    print("=" * 60)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("Web 目标自续分流测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
