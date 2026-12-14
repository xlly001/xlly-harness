# -*- coding: utf-8 -*-
"""agent's lang v2 · M1「可靠投递」套件（A-01..14）。

覆盖（对应设计稿 docs/design/agents-lang/agents_lang_v2_design.md §5.1 与 §8.1）：
  T1  针脚：hook 异常被吞 vs check_inbox 注入（R1 的结论先钉住）
  T2  租约回收 / 重投超限（A-01/02）
  T3  幂等存档：命中回缓存、落盘先于发货（A-03/04）
  T4  异步结果回连 master（A-05）
  T5  进度：want_progress 节流 + 落 outbox 环形（A-06）
  T6  取消 push（内存集）+ too_late 幂等（A-07/09）
  T7  限流 429（A-10，纯逻辑 + 真 HTTP）
  T8  防重放：新鲜度 + ts=0 豁免 + 已见 id（A-11，纯逻辑 + 真 HTTP）
  T9  per-peer 子口令三态（A-12，名册层 + 真 HTTP）
  T10 审计轮转（A-13）
  T11 取消 stop 消息的传播链（A-14）
  T12 取消 pull/cancel_poll（A-08，真 HTTP 到独立设备进程）

全程离线、不调模型、不连外网。
运行：python tests/agents_lang_reliable_test.py
"""
import importlib
import atexit
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-lang-rel-")
os.environ["XLLY_AGENTS_TOKEN"] = "rel-secret-m1"

from xlly_harness import config as C                      # noqa: E402
from xlly_harness.agents_lang import guard as G            # noqa: E402
from xlly_harness.agents_lang import protocol as P         # noqa: E402
from xlly_harness.agents_lang import registry as R         # noqa: E402
from xlly_harness.agents_lang import service as S          # noqa: E402
from xlly_harness.agents_lang import transport as T        # noqa: E402
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── T1 针脚（R1）：hook 异常被 _emit 吞掉；check_inbox 是可用的停止路径 ──
def t1_pin():
    print("\n[T1] 针脚：hook 抛异常不会中断主循环；check_inbox 注入才是停止路径")
    from xlly_harness.agent.loop import _emit, _collect_inbox, _append_steer

    def bad_hook(event_type, data):
        raise RuntimeError("boom")

    swallowed = False
    try:
        _emit(bad_hook, "note", {"text": "x"})
        swallowed = True
    except Exception:
        swallowed = False
    check("针脚①：hook 抛异常被 _emit 吞掉（主循环继续跑，不中断）", swallowed)

    got = _collect_inbox(lambda: ["（系统提示·取消）请停止", "  ", "", "再来一条"])
    check("针脚②：check_inbox 返回的文本被主循环读到（空串被滤掉）",
          got == ["（系统提示·取消）请停止", "再来一条"], got)

    hist = []
    n = _append_steer(got, hist, None)
    check("针脚③：注入文本以 user 消息进历史（模型看得见的停止指令）",
          n == 2 and hist[0]["role"] == "user" and "停止" in hist[0]["content"], hist)


# ── T2 租约回收 / 重投超限（A-01/02）────────────────────────────
def t2_lease():
    print("\n[T2] 租约回收 / 重投超限（A-01/02）")
    R.queue_task("w-a01", "第一件活", task_id="t-a01")
    got = R.take_queued("w-a01", lease=600)
    check("领到活：attempts=1 且带租约",
          len(got) == 1 and got[0].get("attempts") == 1
          and float(got[0].get("lease_until") or 0) > time.time(), got[:1])
    n = R.reclaim(now=time.time() + 700)
    it = R.get_task("t-a01")
    check("租约到期 -> 回收成 pending（attempts 保留、租约清零）",
          n >= 1 and it.get("status") == "pending"
          and int(it.get("attempts") or 0) == 1
          and float(it.get("lease_until") or 0) == 0, it)

    got2 = R.take_queued("w-a01", lease=0)      # v1 口径取件：无租约
    check("回收后重投（attempts=2）；lease=0 = v1 行为",
          len(got2) == 1 and got2[0].get("attempts") == 2
          and float(got2[0].get("lease_until") or 0) == 0, got2[:1])
    n2 = R.reclaim(now=time.time() + 99999)
    check("lease=0 的 delivered 永不回收（与 v1 逐字节一致）",
          n2 == 0 and R.get_task("t-a01").get("status") == "delivered", n2)

    R.queue_task("w-a02", "会被重投到失败的活", task_id="t-a02")
    seq = []
    for _ in range(3):
        g = R.take_queued("w-a02", lease=600)
        seq.append(g[0].get("attempts") if g else None)
        R.reclaim(now=time.time() + 700)
    it2 = R.get_task("t-a02")
    check("取件 attempts 依次 1/2/3", seq == [1, 2, 3], seq)
    check("超过 max_attempts -> failed（如实写重投次数）",
          it2.get("status") == "failed" and "重投 3 次" in str(it2.get("result")),
          it2.get("result"))
    check("failed 后不再投递", R.take_queued("w-a02", lease=600) == [])


# ── T3 幂等存档：缓存回信 + 先落盘后发货（A-03/04）──────────────
def t3_idem():
    print("\n[T3] 幂等存档：命中回缓存、落盘先于发货（A-03/04）")
    calls = []

    def fake(text, peer=""):
        calls.append(str(text))
        return "缓存结果：" + str(text)

    env = P.make("task", text="算一算", sender="m-a03", to=R.self_name(), task_id="t-a03")
    rep1 = S.handle_message(env, runner=fake)
    check("第一次真跑（结果回信）", len(calls) == 1 and "缓存结果" in str(rep1.get("text")),
          rep1.get("text"))
    rec = R.done_get("t-a03")
    check("跑完写了 done 存档", rec.get("status") == "done" and "算一算" in str(rec.get("text")),
          rec)

    env2 = P.make("task", text="算一算", sender="m-a03", to=R.self_name(), task_id="t-a03")
    rep2 = S.handle_message(env2, runner=fake)
    ex = rep2.get("extra") or {}
    check("同 task_id 再来 -> 回缓存不重跑",
          len(calls) == 1 and ex.get("cached") is True, ex)
    check("缓存回信正文与首跑一致", str(rep2.get("text")) == str(rep1.get("text")),
          rep2.get("text"))

    order = []
    orig_sb = S._send_back

    def spy_sb(sender, tid, env, res):
        order.append((tid, bool(R.done_get(tid))))

    S._send_back = spy_sb
    try:
        env3 = P.make("task", text="先落盘", sender="m-a03", to=R.self_name(), task_id="t-a04")
        S.handle_message(env3, runner=fake)
    finally:
        S._send_back = orig_sb
    check("发货那一刻 done 存档已在盘上（先落盘后发货）", order == [("t-a04", True)], order)


# ── T4 异步结果回连 master（A-05）──────────────────────────────
def t4_sendback():
    print("\n[T4] 异步结果回连 master（A-05）")
    R.upsert("m-a05", "127.0.0.1", 9, note="测试主")
    captured = []
    orig_send = T.send

    def fake_send(peer, env, timeout=None):
        captured.append((dict(peer), dict(env)))
        return {"ok": True, "reply": {}}

    T.send = fake_send
    try:
        env = P.make("task", text="异步活", sender="m-a05", to=R.self_name(),
                     task_id="t-a05")
        out = {}
        S._run_task_async(env, lambda t, p="": "异步结果", 10.0, out)
    finally:
        T.send = orig_send
    check("直接跑完也带 done 存档", R.done_get("t-a05").get("status") == "done")
    check("跑完主动回传一次（reply 信封）", len(captured) == 1, captured[:1])
    if captured:
        peer, sent = captured[0]
        ex = sent.get("extra") or {}
        check("回传目标/关联字段正确",
              peer.get("name") == "m-a05" and sent.get("kind") == "reply"
              and sent.get("reply_to") == env.get("id")
              and "异步结果" in str(sent.get("text")), sent)
        check("回传带 task_status/耗时（可核）",
              ex.get("task_status") == "done" and ex.get("seconds") is not None, ex)
    check("回传结果记收件箱（task-back/ok）",
          any(x.get("kind") == "task-back" and x.get("status") == "ok"
              for x in R.read_inbox(5)))

    def boom_send(peer, env, timeout=None):
        raise RuntimeError("网断了")

    T.send = boom_send
    try:
        env2 = P.make("task", text="发货失败活", sender="m-a05", to=R.self_name(),
                      task_id="t-a05b")
        out2 = {}
        S._run_task_async(env2, lambda t, p="": "结果2", 10.0, out2)
    finally:
        T.send = orig_send
    check("发货失败不抛出（best-effort，不炸任务本体）", out2.get("status") == "done", out2)
    check("发货失败也先落了盘（重新投递能走缓存）",
          R.done_get("t-a05b").get("status") == "done")
    check("发货失败如实记收件箱（error，不静默）",
          any(x.get("kind") == "task-back" and x.get("status") == "error"
              for x in R.read_inbox(5)))


# ── T5 进度：节流 + 环形 + 两通道（A-06）───────────────────────
def t5_progress():
    print("\n[T5] 进度：want_progress 节流 + 落 outbox 环形（A-06）")
    R.queue_task("m-a06", "长活", task_id="t-a06")
    R.add_progress("t-a06", "第一步", phase="step", step=1)
    ring = R.get_task("t-a06").get("progress") or []
    check("进度写进记录（阶段/步骤可核）",
          len(ring) == 1 and ring[0].get("text") == "第一步" and ring[0].get("step") == 1, ring)
    for i in range(7):
        R.add_progress("t-a06", "p%d" % i)
    ring2 = R.get_task("t-a06").get("progress") or []
    check("环形缓冲只留最近 5 条", len(ring2) == 5, len(ring2))

    env = P.make("progress", text="进行中", sender="w-a06", to=R.self_name(),
                 task_id="t-a06", extra={"phase": "run", "step": 3})
    rep = S.handle_message(env)
    check("handle_message 收 progress -> ack", (rep.get("extra") or {}).get("ack") is True, rep)
    last = (R.get_task("t-a06").get("progress") or [])[-1]
    check("progress 落到 outbox 环形（phase/step 都在）",
          last.get("text") == "进行中" and last.get("phase") == "run", last)
    check("progress 也进收件箱（可过滤）",
          any(x.get("kind") == "progress" for x in R.read_inbox(5)))

    sent = []
    orig_ps = S._progress_send
    S._progress_send = lambda ctx, ev, data: sent.append((ev, dict(data)))
    try:
        ctx = {"task_id": "t-a06", "sender": "", "want_progress": 0.2,
               "master": None, "_pull_last": 0, "_pull_cancelled": False}
        h = S._progress_hook(ctx)
        time.sleep(0.25)
        h("step", {"n": 1})
        h("step", {"n": 2})
        h("tool_call", {"name": "x"})
        h("note", {"text": "不算进度"})
        time.sleep(0.25)
        h("step", {"n": 3})
        check("want_progress 节流：窗口内只发一条，过了窗口再发",
              [e for e, _ in sent] == ["step", "step"] and sent[-1][1].get("n") == 3, sent)
        sent.clear()
        h0 = S._progress_hook({"want_progress": 0})
        h0("step", {"n": 9})
        check("want_progress=0 -> 不节流（每条都发）", len(sent) == 1, sent)
    finally:
        S._progress_send = orig_ps

    posted = []
    orig_pp = T.post_progress
    T.post_progress = lambda master, tid, text, phase="", step=None, timeout=None: (
        posted.append((dict(master), tid, text, step)) or {"ok": True})
    try:
        S._progress_send({"task_id": "t-a06", "master": {"name": "mm", "host": "127.0.0.1",
                                                          "port": 9}, "sender": ""},
                         "step", {"n": 2})
    finally:
        T.post_progress = orig_pp
    check("pull 通道：走 queue action=progress（带步号）",
          len(posted) == 1 and posted[0][0]["name"] == "mm"
          and "第 2 步" in posted[0][2] and posted[0][3] == 2, posted)

    R.upsert("m-a06b", "127.0.0.1", 9)
    pushed = []
    orig_send2 = T.send
    T.send = lambda peer, env, timeout=None: (pushed.append(dict(env)) or {"ok": True})
    try:
        S._progress_send({"task_id": "t-a06", "master": None, "sender": "m-a06b"},
                         "tool_call", {"name": "read_file"})
    finally:
        T.send = orig_send2
    check("push 通道：发 kind=progress 给发起方",
          len(pushed) == 1 and pushed[0].get("kind") == "progress"
          and pushed[0].get("to") == "m-a06b" and "read_file" in str(pushed[0].get("text")),
          pushed)


# ── T6 取消 push + too_late 幂等（A-07/09）─────────────────────
def t6_cancel_push():
    print("\n[T6] 取消 push（内存集）+ too_late 幂等（A-07/09）")
    S.request_cancel("t-a07")
    check("登记后 _cancel_inbox 给停止指令", S._cancel_inbox({"task_id": "t-a07"}) == [S._CANCEL_MSG])
    check("没登记的活 -> 空表（零开销路径）",
          S._cancel_inbox({"task_id": "t-a07-none"}) == [])

    started = threading.Event()

    def slow_runner(text, peer=""):
        started.set()
        for _ in range(400):
            if S.cancelled("t-a07b"):
                return "已经停了：做到一半"
            time.sleep(0.02)
        return "没等到取消"

    env = P.make("task", text="长活", sender="m-a07", to=R.self_name(), task_id="t-a07b")
    out = {}
    th = threading.Thread(target=S._run_task_async, args=(env, slow_runner, 20.0, out),
                          daemon=True)
    th.start()
    started.wait(5)
    rep = S.handle_message(P.make("cancel", sender="m-a07", to=R.self_name(),
                                  task_id="t-a07b"))
    check("运行中收到 cancel -> cancel_state=running",
          (rep.get("extra") or {}).get("cancel_state") == "running", rep)
    th.join(20)
    check("合作式停下 -> 终态 cancelled（不冒充 done）", out.get("status") == "cancelled", out)
    check("done 存档也记 cancelled（取消本身幂等）",
          R.done_get("t-a07b").get("status") == "cancelled", R.done_get("t-a07b"))

    rep2 = S.handle_message(P.make("cancel", sender="m-a07", to=R.self_name(),
                                   task_id="t-a07b"))
    check("结束后再来 cancel -> too_late（不改终态）",
          (rep2.get("extra") or {}).get("cancel_state") == "too_late"
          and "已经结束" in str(rep2.get("text")), rep2.get("text"))
    check("too_late 后存档还是 cancelled",
          R.done_get("t-a07b").get("status") == "cancelled")

    rep3 = S.handle_message(P.make("cancel", sender="m-a07", to=R.self_name(),
                                   task_id="t-a07-unknown"))
    check("查无此活 -> unknown（如实说，不假装已取消）",
          (rep3.get("extra") or {}).get("cancel_state") == "unknown", rep3.get("text"))


# ── T7 限流 429（A-10）────────────────────────────────────────
def t7_rate():
    print("\n[T7] 限流 429（A-10）")
    G._rate_reset()
    t0 = 1000.0
    o1 = G.rate_ok("m:unit-x", per_min=2, now=t0)
    o2 = G.rate_ok("m:unit-x", per_min=2, now=t0)
    o3 = G.rate_ok("m:unit-x", per_min=2, now=t0)
    check("令牌桶：头两条过、第三条拒", o1[0] and o2[0] and not o3[0], o3)
    check("拒时给 retry_after>=1 与人话原因",
          int(o3[2]) >= 1 and "限 2 条/分钟" in o3[1], o3)
    o4 = G.rate_ok("m:unit-x", per_min=2, now=t0 + 31)
    check("按秒补速：31s 后又能过", o4[0] is True, o4)
    check("per_min<=0 = 不限流（默认关）", G.rate_ok("m:unit-x", per_min=0)[0] is True)

    old = C.AGENTS_LANG_RATE_LIMIT_PER_MIN
    C.AGENTS_LANG_RATE_LIMIT_PER_MIN = 2
    try:
        G._rate_reset()
        r1 = G.rate_ok("m:cfg-x")
        r2 = G.rate_ok("m:cfg-x")
        r3 = G.rate_ok("m:cfg-x")
        check("config 旋钮被读到（默认参数走配置）", r1[0] and r2[0] and not r3[0], r3)
    finally:
        C.AGENTS_LANG_RATE_LIMIT_PER_MIN = old
        G._rate_reset()

    base = tempfile.mkdtemp(prefix="xlly-lang-rate-")
    tok = "rate-token-1"
    D = _Device("devRD", 18781, base, extra_cfg={"rate_limit_per_min": 2})
    D.peers, D.token = "devW4@127.0.0.1:9", tok
    codes = []
    with D:
        for i in range(3):
            env = P.make("notify", text="第%d条" % i, sender="devW4", to="devRD")
            c, body = _post_message(18781, env, tok)
            codes.append(c)
            if c == 429:
                check("HTTP 429 带 retry_after", int(body.get("retry_after") or 0) >= 1, body)
    check("真 HTTP 打三条：200/200/429", codes == [200, 200, 429], codes)


# ── T8 防重放（A-11）──────────────────────────────────────────
def t8_replay():
    print("\n[T8] 防重放：新鲜度 + ts=0 豁免 + 已见 id（A-11）")
    check("ts 缺失 = 旧端豁免", G.fresh_enough({})[0])
    check("ts=0 = 旧端豁免", G.fresh_enough({"ts": 0})[0])
    now = time.time()
    check("窗口内的 ts 通过", G.fresh_enough({"ts": now - 60}, now=now, skew=600)[0])
    okf = G.fresh_enough({"ts": now + 9999}, now=now)
    check("来自未来 -> 拒（说清原因）", (not okf[0]) and "来自未来" in okf[1], okf[1])
    oko = G.fresh_enough({"ts": now - 99999}, now=now)
    check("太旧 -> 拒", (not oko[0]) and "太旧" in oko[1], oko[1])
    check("skew=0 -> 关回 v1 无窗行为", G.fresh_enough({"ts": now - 99999}, skew=0)[0])

    G._seen_reset()
    check("已见 id：第一次 False、第二次 True",
          (not G.seen_before("id-x-1")) and G.seen_before("id-x-1"))
    G._seen_reset()
    check("reset 之后又当新 id", not G.seen_before("id-x-1"))

    base = tempfile.mkdtemp(prefix="xlly-lang-replay-")
    tok = "replay-token-1"
    D = _Device("devSM", 18782, base, roster=[
        {"name": "devW5", "host": "127.0.0.1", "port": 9, "enabled": True}])
    D.token = tok
    with D:
        e1 = P.make("notify", text="你好", sender="devW5", to="devSM")
        c1, b1 = _post_message(18782, e1, tok)
        c1b, b1b = _post_message(18782, e1, tok)
        check("正常消息 200；原样重放 409",
              c1 == 200 and c1b == 409, (c1, c1b, b1b.get("error")))

        e2 = P.make("notify", text="未来", sender="devW5", to="devSM")
        e2["ts"] = time.time() + 9999
        c2, b2 = _post_message(18782, e2, tok)
        check("未来 ts -> 409", c2 == 409 and "未来" in str(b2.get("error")),
              (c2, b2.get("error")))

        e3 = P.make("notify", text="老旧", sender="devW5", to="devSM")
        e3["ts"] = time.time() - 99999
        c3, b3 = _post_message(18782, e3, tok)
        check("太旧 ts -> 409", c3 == 409 and "太旧" in str(b3.get("error")),
              (c3, b3.get("error")))

        e4 = P.make("notify", text="旧端", sender="devW5", to="devSM")
        e4["ts"] = 0
        c4, b4 = _post_message(18782, e4, tok)
        check("ts=0 旧端豁免 -> 200", c4 == 200, (c4, b4))

        e5 = P.make("task", text="缓存这活", sender="devW5", to="devSM", task_id="t-cache8")
        c5, b5 = _post_message(18782, e5, tok)
        check("task 首跑 200", c5 == 200, (c5, str(b5)[:120]))
        c5b, b5b = _post_message(18782, e5, tok)
        check("同 id 重放 -> 命中 done 缓存回信（200+cached）",
              c5b == 200 and (b5b.get("extra") or {}).get("cached") is True,
              (c5b, (b5b.get("extra") or {})))


# ── T9 per-peer 子口令三态（A-12）──────────────────────────────
def t9_secret():
    print("\n[T9] per-peer 子口令三态（A-12）")
    R.upsert("ps-a12", "127.0.0.1", 9, secret="sub-a12")
    R.upsert("ps-a12", "127.0.0.1", 10)
    check("改地址不冲掉已有子口令", R.get("ps-a12").get("secret") == "sub-a12", R.get("ps-a12"))
    check("list_peers 带上 secret（验签链要用）",
          any(p.get("secret") == "sub-a12" for p in R.list_peers()))
    check("set_secret 空串 = 清除",
          R.set_secret("ps-a12", "") and not R.get("ps-a12").get("secret"))
    check("set_secret 对不存在的名字 -> False", R.set_secret("no-such-peer", "x") is False)

    base = tempfile.mkdtemp(prefix="xlly-lang-secret-")
    tok = "sub-token-9"
    D = _Device("devSM2", 18784, base, roster=[
        {"name": "devW6", "host": "127.0.0.1", "port": 9, "enabled": True},
        {"name": "r1", "host": "127.0.0.1", "port": 9, "enabled": True, "secret": "sub-r1"},
        {"name": "r2", "host": "127.0.0.1", "port": 9, "enabled": True}])
    D.token = tok
    with D:
        e1 = P.make("notify", text="组口令冒充", sender="r1", to="devSM2")
        c1, b1 = _post_message(18784, e1, tok)
        check("配了子口令的对：群口令签名被拒（401）",
              c1 == 401, (c1, b1.get("error")))

        e2 = P.make("notify", text="子口令正身", sender="r1", to="devSM2")
        c2, b2 = _post_message(18784, e2, "sub-r1")
        check("子口令签名 -> 200", c2 == 200, (c2, b2))
        vok = P.verify(b2, str((b2 or {}).get("sig") or ""), "sub-r1") \
            if isinstance(b2, dict) and b2.get("proto") else (False, "不是信封")
        check("回信也按子口令签（对端可验）", bool(vok[0]), vok)

        e3 = P.make("notify", text="未配的照旧", sender="r2", to="devSM2")
        c3, b3 = _post_message(18784, e3, tok)
        check("未配子口令的对：群口令照旧（v1 行为）", c3 == 200, (c3, b3))


# ── T10 审计轮转（A-13）───────────────────────────────────────
def t10_audit():
    print("\n[T10] 审计轮转（A-13）")
    check("默认关（opt-in）：不写", G.audit({"dir": "in", "kind": "x"}) is False)
    old_on = C.AGENTS_LANG_AUDIT
    old_rot = G._ROTATE_BYTES
    C.AGENTS_LANG_AUDIT = True
    G._ROTATE_BYTES = 400
    ap = G._audit_path()
    try:
        G.audit({"dir": "in", "kind": "notify", "from": "x", "text": "绝密内容ABC",
                 "sig": "deadbeef", "token": "tok-secret"})
        raw = ""
        if os.path.isfile(ap):
            with open(ap, "r", encoding="utf-8") as f:
                raw = f.read()
        check("开了就写", bool(raw))
        check("正文不落原文（折指纹）", "绝密内容ABC" not in raw)
        check("折成 sha1+长度（可对账）", "text_sha1" in raw and "text_len" in raw)
        check("签名/口令绝不落盘", "deadbeef" not in raw and "tok-secret" not in raw)
        for i in range(40):
            G.audit({"dir": "in", "kind": "notify", "from": "x", "n": i})
        check("超过阈值轮转出 .1", os.path.isfile(ap + ".1"))
        check("轮转后新文件继续写（没丢）", os.path.getsize(ap) > 0)
        check("enabled=False 显式关 -> 不写", G.audit({"dir": "in"}, enabled=False) is False)
    finally:
        C.AGENTS_LANG_AUDIT = old_on
        G._ROTATE_BYTES = old_rot
        for p in (ap, ap + ".1"):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except OSError:
                pass


# ── T11 取消 stop 消息的传播链（A-14）──────────────────────────
def t11_stopmsg():
    print("\n[T11] 取消 stop 消息的传播链（A-14）")
    from xlly_harness.agent.loop import _collect_inbox, _append_steer
    S.request_cancel("t-a14")
    raw = S._cancel_inbox({"task_id": "t-a14"})
    got = _collect_inbox(lambda: list(raw) + ["", "   "])
    hist = []
    n = _append_steer(got, hist, None)
    check("service 的停止指令 == 主循环注入的文本", got == [S._CANCEL_MSG], got)
    check("注入后以 user 消息进历史（模型看得见）",
          n == 1 and bool(hist) and hist[0]["role"] == "user"
          and S._CANCEL_MSG in hist[0]["content"], hist)
    check("停止指令明确：停手、如实交代、不许再调工具",
          "停止" in S._CANCEL_MSG and "不要" in S._CANCEL_MSG, S._CANCEL_MSG)


# ── T12 取消 pull/cancel_poll（A-08，真 HTTP）──────────────────
def t12_pull_cancel():
    print("\n[T12] 取消 pull/cancel_poll（A-08，真 HTTP 到设备进程）")
    base = tempfile.mkdtemp(prefix="xlly-lang-pull-")
    tok = "pull-token-12"
    M = _Device("devPM", 18783, base, roster=[
        {"name": "devW3", "host": "127.0.0.1", "port": 9, "enabled": True}])
    M.token = tok
    wroot = os.path.join(base, "wroot")
    _write_cfg(wroot, "devW3", "devPM@127.0.0.1:18783", tok,
               extra={"cancel_poll_interval": 1})
    with M:
        with open(M.outbox(), "w", encoding="utf-8") as f:
            f.write(json.dumps({
                "id": "t-a08", "to": "devW3", "kind": "task", "text": "长活一件",
                "ts": "2026-10-17 00:00:00", "status": "pending", "result": "",
                "attempts": 0, "max_attempts": 3, "lease_until": 0,
                "cancel_requested": True, "progress": []}, ensure_ascii=False) + "\n")
        RR, TT = _client_as(wroot, tok)
        peer = RR.get("devPM")
        check("从机名册里有主（配置生效）", bool(peer), peer)

        def poll_runner(text, peer_name=""):
            ctx = getattr(S._TASK_CTX, "ctx", None) or {}
            for _ in range(300):
                if S._cancel_inbox(ctx):
                    return "已停：收到停止指令（cancel_poll 命中）"
                time.sleep(0.02)
            return "超时：没等到取消"

        res = S.run_pull_task("长活一件", peer, "t-a08", runner=poll_runner)
        check("cancel_poll 命中 -> runner 收到停止指令、终态 cancelled",
              res.get("status") == "cancelled" and "已停" in str(res.get("text")), res)
        check("worker 侧也写 done 存档（取消幂等）",
              RR.done_get("t-a08").get("status") == "cancelled", RR.done_get("t-a08"))
        pr = TT.post_result(peer, "t-a08", str(res.get("text") or ""), status="cancelled")
        check("把 cancelled 回传给主（queue action=result）", bool(pr.get("ok")), pr)
        rec = {}
        with open(M.outbox(), "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    x = json.loads(ln)
                    if x.get("id") == "t-a08":
                        rec = x
        check("主队列里该活记为 cancelled", rec.get("status") == "cancelled", rec)
        check("回传后取消标记清掉", rec.get("cancel_requested") is False,
              rec.get("cancel_requested"))


# ── 设备夹件（与 tests/agents_lang_test.py 同款：独立进程 + 独立数据根）──
def _write_cfg(data_dir, self_name, peers, token, extra=None):
    os.makedirs(data_dir, exist_ok=True)
    kw = dict(extra or {})
    lines = ["[agents]", "enabled = true", 'self_name = "%s"' % self_name,
             'token = "%s"' % token, 'peers = "%s"' % peers, "task_max_seconds = 20"]
    for k, v in kw.items():
        if isinstance(v, bool):
            lines.append("%s = %s" % (k, "true" if v else "false"))
        elif isinstance(v, int):
            lines.append("%s = %d" % (k, v))
        else:
            lines.append('%s = "%s"' % (k, v))
    with open(os.path.join(data_dir, "config.toml"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _client_as(data_dir, token):
    """把本进程切成"这台设备的客户端身份"（它自己的数据根/配置）。"""
    os.environ["XLLY_DATA"] = data_dir
    os.environ["XLLY_AGENTS_TOKEN"] = token
    import xlly_harness.config_data as CD
    from xlly_harness import config_loader as CL
    importlib.reload(C)
    # [2026-11-03 修·测试自身] CONFIG_PATH 缓存在 config_data（导入时算的）；
    # 不 reload 它会继续读旧数据根 -> 名册/self_name 全默认。
    importlib.reload(CD)
    _CL = importlib.reload(CL)
    C.apply(_CL.load())
    import xlly_harness.agents_lang.registry as RR
    import xlly_harness.agents_lang.transport as TT
    RR = importlib.reload(RR)
    TT = importlib.reload(TT)
    return RR, TT


def _post_message(port, env, token):
    """往某台设备发一条消息，返回 (http_code, body_dict)。"""
    sig = P.sign(env, token)
    req = urllib.request.Request(
        "http://127.0.0.1:%d/v1/agents/lang/message" % port,
        data=P.dump(dict(env, sig=sig)),
        headers={"Content-Type": "application/json", "X-XLLY-Sig": sig})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return int(getattr(r, "status", 200)), json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return int(e.code), json.loads(raw)
        except ValueError:
            return int(e.code), {"raw": raw}


class _Device:
    """一台设备 = 一个独立进程 + 独立 XLLY_DATA（名册/配置互不干扰）。"""

    def __init__(self, name, port, root, extra_cfg=None, roster=None):
        self.name, self.port, self.root = name, port, root
        self.data = os.path.join(root, name)
        self.proc = None
        self.peers = ""
        self.token = ""
        self.extra_cfg = dict(extra_cfg or {})
        self.roster = list(roster or [])

    def outbox(self):
        return os.path.join(self.data, "agents_lang_outbox.jsonl")

    def __enter__(self):
        _write_cfg(self.data, self.name, self.peers, self.token, self.extra_cfg)
        if self.roster:
            with open(os.path.join(self.data, "agents_lang.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"peers": self.roster}, f, ensure_ascii=False)
        env = dict(os.environ)
        env.update({"XLLY_DATA": self.data, "PORT": str(self.port),
                    "XLLY_AGENTS_TOKEN": self.token, "XLLY_LANG_TEST": "1",
                    "XLLY_LANG_NAME": self.name,
                    "PYTHONPATH": ROOT + os.pathsep + env.get("PYTHONPATH", ""),
                    "PYTHONIOENCODING": "utf-8"})
        code = ("import sys; sys.path.insert(0, %r);"
                "from tests._lang_dev_server import serve; serve(%d)"
                % (ROOT, self.port))
        self.proc = subprocess.Popen([sys.executable, "-c", code], env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(80):
            try:
                urllib.request.urlopen(
                    "http://127.0.0.1:%d/v1/agents/lang/hello" % self.port,
                    timeout=1).read()
                break
            except Exception:
                time.sleep(0.05)
        return self

    def __exit__(self, *a):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        return False


if __name__ == "__main__":
    t1_pin()
    t2_lease()
    t3_idem()
    t4_sendback()
    t5_progress()
    t6_cancel_push()
    t7_rate()
    t8_replay()
    t9_secret()
    t10_audit()
    t11_stopmsg()
    t12_pull_cancel()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("agents_lang_reliable（A-01..14）全部通过")
    sys.exit(0)
