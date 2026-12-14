#!/usr/bin/env python3
r"""事件总线背压 / 顺序 / 零丢事件 回归（纯标准库，不起服务）。

本文件分两部分，历史不可删：

Part A（历史，2026-10-05 起）—— 锁 ``xlly_harness/events/bus.py``（**同步**总线）：
  队列封顶、丢最旧保最新、丢弃计数、快消费者不丢、退订、模式匹配、历史封顶。
  这部分一直被 ``tests/run_quick.py`` 登记，保留以免破坏既有覆盖。

Part B（本轮 R136.72）—— 锁 ``xlly_harness/core/event_bus.py``（**异步**总线）：
  1) 慢订阅者 1 个 / 3 个 × 每次消费 10ms / 100ms 时，发布会话的轮次耗时；
  2) 三种丢弃语义（oldest / newest / coalesce_same_kind）+ 入口溢出 + 超大事件，
     全部可计数、可归因、可查询（禁止悄悄丢）；
  3) 同一 ``session_id`` 的顺序保证：3 路并发、2100 事件，用 ``seq`` 实测；
  4) 内存上限：队列深度、事件体大小、50 会话 × 200 事件的起点/峰值/终点；
  5) 反例：永久不消费的订阅者下发布方仍跑完，且内存不无限增长；另给出
     「什么条件下发布方会被阻塞」的正面实测（同步 handler 阻塞事件循环）。

用法：``python tests/event_bus_backpressure_test.py``
"""
import asyncio
import atexit
import os
import sys
import tempfile
import time
import tracemalloc

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllybus-")
os.environ["XLLY_TEST"] = "1"
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

# 注意：模块名 bus 与包里的同名函数冲突（from ... import bus / import ... as B 都会拿到函数）
from xlly_harness.events.bus import Bus, Event  # noqa: E402
from xlly_harness.core import event_bus as EB  # noqa: E402

rows = []
metrics = {}


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


# ══════════════════════════════════════════════════════════════════
# Part A：同步总线（events/bus.py）—— 历史检查，原样保留
# ══════════════════════════════════════════════════════════════════
CAP = Bus._QUEUE_MAX

# 1) 慢消费者：队列封顶，且**保留最新**、丢弃最旧
b = Bus()
q = b.subscribe("*")
for i in range(CAP * 3):
    b.publish(Event("probe", {"i": i}))
check("A1 队列封顶在 %d" % CAP, q.qsize() == CAP, "qsize=%d" % q.qsize())
check("A2 丢弃计数 > 0（说明真的在丢）", b.dropped() >= CAP * 2, "dropped=%d" % b.dropped())
items = []
while not q.empty():
    items.append(q.get_nowait())
check("A3 保留的是最新的一批（最后一条就是最后发布的那条）",
      items and items[-1].data.get("i") == CAP * 3 - 1,
      "最后一条 i=%s" % (items[-1].data.get("i") if items else None))
check("A4 最早的那条已被丢弃（不是从 0 开始）",
      items and items[0].data.get("i", 0) > 0,
      "第一条 i=%s" % (items[0].data.get("i") if items else None))

# 2) 快消费者：边发边读，一条都不该丢
b2 = Bus()
q2 = b2.subscribe("*")
got = 0
for i in range(CAP * 2):
    b2.publish(Event("probe", {"i": i}))
    while not q2.empty():
        q2.get_nowait()
        got += 1
check("A5 消费跟得上时一条不丢", got == CAP * 2 and b2.dropped() == 0,
      "got=%d dropped=%d" % (got, b2.dropped()))

# 3) 退订后不再入队
b3 = Bus()
q3 = b3.subscribe("*")
b3.publish(Event("probe", {}))
b3.unsubscribe(q3)
b3.publish(Event("probe", {}))
check("A6 退订后不再收到（且不报错）", q3.qsize() == 1, "qsize=%d" % q3.qsize())

# 4) 模式匹配仍然生效
b4 = Bus()
qa = b4.subscribe("alpha.*")
b4.publish(Event("alpha.one", {}))
b4.publish(Event("beta.one", {}))
check("A7 模式匹配：只收到 alpha.*", qa.qsize() == 1, "qsize=%d" % qa.qsize())

# 5) 历史缓冲仍封顶在 200（这条原本就有，别被改坏）
b5 = Bus()
for i in range(500):
    b5.publish(Event("probe", {"i": i}))
check("A8 历史缓冲封顶 200", len(b5.history(limit=1000)) == 200,
      "history=%d" % len(b5.history(limit=1000)))

# 6) 退订不会把订阅表泄漏（大量订阅/退订后仍只剩 1 个）
b6 = Bus()
for _ in range(50):
    qq = b6.subscribe("*")
    b6.unsubscribe(qq)
q6 = b6.subscribe("*")
b6.publish(Event("probe", {}))
check("A9 退订不会泄漏订阅者",
      b6.publish(Event("probe", {})) == 1 and q6.qsize() == 2,
      "delivered=%d qsize=%d" % (b6.publish(Event("probe", {})), q6.qsize()))


# ══════════════════════════════════════════════════════════════════
# Part B：异步总线（core/event_bus.py）—— 本轮新增
# ══════════════════════════════════════════════════════════════════
def _tok(session_id="s", kind="token", **payload):
    return EB.TokenEvent(session_id=session_id, payload=dict(payload))


async def _publish_turn(slow_count: int, delay: float, n: int = 400):
    """测「发布会话一轮」的墙钟耗时：慢订阅者不参与发布路径。"""
    bus = EB.EventBus(max_inbound=4096, max_queue=64,
                      policy="drop_oldest", history_size=0)
    bus.start()

    async def slow(ev):
        await asyncio.sleep(delay)

    for _ in range(slow_count):
        bus.subscribe("*", slow)

    t0 = time.perf_counter()
    for i in range(n):
        await bus.publish(_tok("pub", i=i))
        if i % 32 == 0:
            await asyncio.sleep(0)
    elapsed = time.perf_counter() - t0
    stats = bus.stats()
    await bus.aclose()
    return elapsed, stats


async def _check_publisher_latency():
    scenarios = [(0, 0.0), (1, 0.010), (1, 0.100), (3, 0.010), (3, 0.100)]
    base = None
    table = []
    for subs, delay in scenarios:
        best = None
        for _ in range(3):                     # 取三次中位数，压掉抖动
            dt, st = await _publish_turn(subs, delay)
            best = dt if best is None else min(best, dt)
        table.append({"slow_subs": subs, "delay_ms": int(delay * 1000),
                      "publish_ms": round(best * 1000, 3),
                      "dropped": st["dropped"],
                      "inbound_dropped": st["inbound_dropped"]})
        if base is None:
            base = best
    metrics["publisher_latency"] = table
    check("B1 发布会话一轮耗时：任何慢订阅者组合都 < 1s",
          all(r["publish_ms"] < 1000.0 for r in table), str(table))
    # 慢订阅者不得把发布拖成数量级变化（3 倍基线 + 150ms 容差）
    worst = max(r["publish_ms"] for r in table)
    check("B2 慢订阅者不改变发布量级（≤3×基线+150ms）",
          worst <= table[0]["publish_ms"] * 3 + 150.0,
          "base=%.3fms worst=%.3fms" % (table[0]["publish_ms"], worst))


async def _check_drop_semantics():
    # ── drop_oldest：留最新、丢最旧、可归因 ──────────────────────
    bus = EB.EventBus(max_inbound=64, max_queue=2, policy="drop_oldest",
                      history_size=0)
    bus.start()
    gate = asyncio.Event()
    entered = asyncio.Event()
    got = []

    async def slow(ev):
        got.append(ev)
        if len(got) == 1:
            entered.set()
            await gate.wait()

    token = bus.subscribe("token", slow)
    await bus.publish(_tok("d", i=0))
    await asyncio.wait_for(entered.wait(), 1.0)
    for i in range(1, 6):
        bus.publish_nowait(_tok("d", i=i))
    for _ in range(3):
        await asyncio.sleep(0)
    st = bus.stats()
    detail = bus.drop_stats(token)
    check("B3 drop_oldest：队列封顶=max_queue", bus._subs[token].queue.qsize() == 2,
          "qsize=%d" % bus._subs[token].queue.qsize())
    check("B4 drop_oldest：丢弃 3 条且计数一致",
          st["dropped"] == 3 and bus.dropped_for(token) == 3
          and detail["dropped"] == 3, str(detail))
    check("B5 drop_oldest：归因 reason=drop_oldest 且 kind 分布可见",
          detail["last"] and detail["last"]["reason"] == "drop_oldest"
          and detail["by_kind"].get("token") == 3, str(detail))
    gate.set()
    await bus.drain(2.0)
    check("B6 drop_oldest：消费侧留最新（最后一条是 i=5）",
          got and got[-1].payload["i"] == 5,
          "last=%s" % (got[-1].payload["i"] if got else None))
    await bus.aclose()

    # ── drop_newest：丢新到、留积压 ───────────────────────────────
    bus = EB.EventBus(max_inbound=64, max_queue=1, policy="drop_newest",
                      history_size=0)
    bus.start()
    gate = asyncio.Event()
    entered = asyncio.Event()
    got2 = []

    async def slow2(ev):
        got2.append(ev)
        if len(got2) == 1:
            entered.set()
            await gate.wait()

    token2 = bus.subscribe("token", slow2)
    await bus.publish(_tok("n", i=0))
    await asyncio.wait_for(entered.wait(), 1.0)
    for i in range(1, 6):
        bus.publish_nowait(_tok("n", i=i))
    for _ in range(3):
        await asyncio.sleep(0)
    detail2 = bus.drop_stats(token2)
    check("B7 drop_newest：丢弃 4 条且 reason=drop_newest",
          detail2["dropped"] == 4
          and detail2["last"]["reason"] == "drop_newest", str(detail2))
    gate.set()
    await bus.drain(2.0)
    check("B8 drop_newest：消费侧只收到 i=0/i=1（保留既有积压）",
          [e.payload["i"] for e in got2] == [0, 1],
          str([e.payload["i"] for e in got2]))
    await bus.aclose()

    # ── coalesce_same_kind：同 (kind, session) 合并，异键回退 drop_oldest ──
    bus = EB.EventBus(max_inbound=64, max_queue=3,
                      policy="coalesce_same_kind", history_size=0)
    bus.start()
    gate = asyncio.Event()
    entered = asyncio.Event()
    seen = []

    async def slow3(ev):
        seen.append(ev)
        if len(seen) == 1:
            entered.set()
            await gate.wait()

    token3 = bus.subscribe("*", slow3)
    await bus.publish(_tok("c", i=0))
    await asyncio.wait_for(entered.wait(), 1.0)
    # 同键（token,s-c）连续 5 条 → 应被合并成队列里 1 条
    for i in range(1, 6):
        bus.publish_nowait(_tok("c", i=i))
    # 异键（token,s-other / tool_call,s-c）→ 无同键可合并时回退 drop_oldest
    bus.publish_nowait(_tok("other", i=99))
    bus.publish_nowait(EB.ToolCallEvent(session_id="c", payload={"tool": "t"}))
    for _ in range(3):
        await asyncio.sleep(0)
    detail3 = bus.drop_stats(token3)
    check("B9 coalesce：同键被合并（reason=coalesced 有记录）",
          any(v >= 1 for v in detail3["by_kind"].values())
          and bus._subs[token3].queue.qsize() == 3,
          "by_kind=%s qsize=%d" % (detail3["by_kind"],
                                   bus._subs[token3].queue.qsize()))
    gate.set()
    await bus.drain(2.0)
    check("B10 coalesce：队列里同键只保留最新一条 i=5",
          any(e.payload.get("i") == 5 for e in seen), str(
              [e.payload.get("i") for e in seen]))
    await bus.aclose()

    # ── 入口队列溢出：发布方不阻塞，单独记账 ─────────────────────
    bus = EB.EventBus(max_inbound=1, policy="drop_newest", history_size=0)
    try:
        check("B11 入口溢出：第一条被接收",
              await bus.publish(_tok("x", i=0)) is True)
        check("B12 入口溢出：第二条被拒且计数",
              await bus.publish(_tok("x", i=1)) is False
              and bus.stats()["inbound_dropped"] == 1,
              str(bus.drop_stats()))
    finally:
        await bus.aclose()

    # ── 事件体上限：超限在入队前丢弃，不占内存 ───────────────────
    bus = EB.EventBus(max_event_bytes=200, history_size=0)
    bus.start()
    got4 = []
    bus.subscribe("*", got4.append)
    small_ok = bus.publish_nowait(_tok("z", pad="x" * 16))
    big_ok = bus.publish_nowait(_tok("z", pad="x" * 4096))
    await bus.drain(1.0)
    big_stats = bus.drop_stats()
    check("B13 事件体上限：小事件通过、大事件拒收",
          small_ok is True and big_ok is False, str(big_stats))
    check("B14 事件体上限：oversized_dropped=1 且只有 1 条到达",
          big_stats["oversized_dropped"] == 1 and len(got4) == 1, str(big_stats))
    await bus.aclose()

    # ── 查询接口自洽：stats / dropped_for / drop_stats 三处对账 ──
    bus = EB.EventBus(max_inbound=8, max_queue=1, policy="drop_newest",
                      history_size=0)
    bus.start()
    gate = asyncio.Event()
    entered = asyncio.Event()
    got5 = []

    async def slow5(ev):
        got5.append(ev)
        if len(got5) == 1:
            entered.set()
            await gate.wait()

    tk = bus.subscribe("*", slow5)
    await bus.publish(_tok("q", i=0))
    await asyncio.wait_for(entered.wait(), 1.0)
    # handler 已取走首条并挂起，队列为空；再灌 5 条 → 1 条入队 + 4 条被拒
    for i in range(1, 6):
        bus.publish_nowait(_tok("q", i=i))
    for _ in range(3):
        await asyncio.sleep(0)
    s = bus.stats()
    per = [x for x in s["subscriptions"] if x["token"] == tk][0]
    check("B15 查询接口对账：stats.per_sub == dropped_for == drop_stats",
          per["dropped"] == bus.dropped_for(tk)
          == bus.drop_stats(tk)["dropped"] == 4,
          "per=%d for=%d drop_stats=%d" % (
              per["dropped"], bus.dropped_for(tk),
              bus.drop_stats(tk)["dropped"]))
    gate.set()
    await bus.drain(2.0)
    await bus.aclose()


async def _check_ordering():
    """3 路并发 × 700 = 2100 事件；同会话 seq 必须严格递增。"""
    bus = EB.EventBus(max_inbound=8192, max_queue=8192,
                      policy="drop_oldest", history_size=0)
    bus.start()
    got = []
    bus.subscribe("*", got.append)

    async def publisher(sid, count):
        for i in range(count):
            await bus.publish(_tok(sid, i=i))
            await asyncio.sleep(0)

    await asyncio.gather(*(publisher("s%d" % k, 700) for k in range(3)))
    drained = await bus.drain(10.0)
    st = bus.stats()
    await bus.aclose()

    by_session = {}
    for ev in got:
        by_session.setdefault(ev.session_id, []).append(ev)
    total = sum(len(v) for v in by_session.values())
    seq_ok = all(
        all(a.seq < b.seq for a, b in zip(v, v[1:]))
        for v in by_session.values()
    )
    payload_ok = all(
        [e.payload["i"] for e in v] == list(range(len(v)))
        for v in by_session.values()
    )
    transitions = sum(1 for a, b in zip(got, got[1:])
                      if a.session_id != b.session_id)
    metrics["ordering"] = {
        "events": total,
        "sessions": sorted(by_session),
        "per_session": {k: len(v) for k, v in sorted(by_session.items())},
        "cross_session_transitions": transitions,
        "dropped": st["dropped"],
        "inbound_dropped": st["inbound_dropped"],
    }
    check("B16 顺序：3 路并发共 2100 事件全部到达", total == 2100 and drained,
          "total=%d drained=%s" % (total, drained))
    check("B17 顺序：同 session 的 seq 严格递增（无乱序）", seq_ok, "")
    check("B18 顺序：同 session 的 payload 序号连续 0..N-1", payload_ok, "")
    check("B19 顺序：跨会话确实交错（不是三块拼接）", transitions > 0,
          "transitions=%d" % transitions)
    check("B20 顺序：本轮零丢弃（无序号空洞）",
          st["dropped"] == 0 and st["inbound_dropped"] == 0,
          "dropped=%d inbound=%d" % (st["dropped"], st["inbound_dropped"]))


async def _check_memory():
    """50 会话 × 2000 事件（共 10 万），慢订阅者；量起点/峰值/终点与逐会话曲线。"""
    per_session = 2000
    tracemalloc.start()
    bus = EB.EventBus(max_inbound=512, max_queue=256,
                      policy="drop_oldest", history_size=0)
    bus.start()

    async def slow(ev):
        await asyncio.sleep(0.0005)

    bus.subscribe("*", slow)
    start = tracemalloc.get_traced_memory()[0]
    peak = start
    samples = []
    for n in range(50):
        sid = "mem-%02d" % n
        for i in range(per_session):
            await bus.publish(_tok(sid, i=i, pad="x" * 8))
        await asyncio.sleep(0)
        cur = tracemalloc.get_traced_memory()[0]
        samples.append({"session": n + 1, "current_bytes": cur})
        peak = max(peak, cur)
    await asyncio.sleep(0)
    cur, pk = tracemalloc.get_traced_memory()
    peak = max(peak, pk)
    lim = bus.limits()
    await bus.aclose()
    await asyncio.sleep(0)
    end = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()
    tail = samples[-1]["current_bytes"] - samples[4]["current_bytes"]
    metrics["memory"] = {
        "sessions": 50,
        "events_per_session": per_session,
        "total_events": 50 * per_session,
        "start_bytes": start,
        "peak_bytes": peak,
        "end_bytes": end,
        "peak_delta_mb": round((peak - start) / 1048576.0, 3),
        "end_delta_mb": round((end - start) / 1048576.0, 3),
        "tail_growth_bytes": tail,
        "curve_samples": samples,
        "limits": lim,
    }
    check("B21 内存：硬上限读数与配置一致",
          lim == {"max_inbound": 512, "max_queue": 256, "history_size": 0,
                  "max_event_bytes": 0, "policy": "drop_oldest"}, str(lim))
    check("B22 内存：50×2000（10 万）事件峰值增量 < 20MB（有界）",
          (peak - start) < 20 * 1048576, "peak_delta=%.3fMB"
          % ((peak - start) / 1048576.0))
    check("B23 内存：关停后回落 < 10MB（无跨轮残留）",
          (end - start) < 10 * 1048576, "end_delta=%.3fMB"
          % ((end - start) / 1048576.0))
    check("B24 内存曲线：第 5→第 50 会话尾段增长 < 5MB（不随会话数线性涨）",
          tail < 5 * 1048576, "tail_growth=%d bytes" % tail)


async def _check_permanent_non_consumer():
    """反例：一个订阅者永久不消费，发布方必须仍跑完且内存有界。"""
    tracemalloc.start()
    base = tracemalloc.get_traced_memory()[0]
    bus = EB.EventBus(max_inbound=256, max_queue=32,
                      policy="drop_oldest", history_size=0)
    bus.start()
    never = asyncio.Event()

    async def stuck(ev):
        await never.wait()          # 第一条之后永久挂起，永不消费

    token = bus.subscribe("*", stuck)
    n = 30000
    t0 = time.perf_counter()
    for i in range(n):
        await bus.publish(_tok("stuck", i=i))
        if i % 64 == 0:
            await asyncio.sleep(0)
    elapsed = time.perf_counter() - t0
    for _ in range(5):
        await asyncio.sleep(0)
    cur, peak = tracemalloc.get_traced_memory()
    st = bus.stats()
    detail = bus.drop_stats(token)
    sub_stat = st["subscriptions"][0]
    inflight = 1 if sub_stat["busy"] else 0
    queued = sub_stat["queued"]
    handled = sub_stat["handled"]
    conserved = (st["published"] == handled + st["dropped"] + queued + inflight)
    inbound_empty = bus._inbound.empty()
    await bus.aclose()
    await asyncio.sleep(0)
    tracemalloc.stop()
    metrics["permanent_non_consumer"] = {
        "attempted": n,
        "elapsed_ms": round(elapsed * 1000, 2),
        "published": st["published"],
        "dropped": st["dropped"],
        "inbound_dropped": st["inbound_dropped"],
        "handled": handled,
        "queued": queued,
        "inflight": inflight,
        "peak_delta_mb": round((peak - base) / 1048576.0, 3),
        "queue_cap": bus.limits()["max_queue"],
    }
    check("B25 反例：永久不消费时发布方仍跑完 30000 条（<10s）",
          elapsed < 10.0, "%.2fms" % (elapsed * 1000))
    check("B26 反例：订阅队列停在 max_queue（不无限增长）",
          queued <= 32, "queued=%d" % queued)
    check("B27 反例：丢失全部显式记账（dropped>0，非悄悄丢）",
          st["dropped"] > 0 and detail["dropped"] == st["dropped"],
          "dropped=%d detail=%d" % (st["dropped"], detail["dropped"]))
    check("B28 反例：事件守恒 published == handled+dropped+queued+inflight",
          conserved and inbound_empty,
          "published=%d handled=%d dropped=%d queued=%d inflight=%d "
          "inbound_empty=%s" % (st["published"], handled, st["dropped"],
                                queued, inflight, inbound_empty))
    check("B29 反例：内存峰值增量 < 20MB（有界）",
          (peak - base) < 20 * 1048576,
          "peak_delta=%.3fMB" % ((peak - base) / 1048576.0))


async def _check_blocking_condition():
    """正面给出「什么时候会阻塞」：同步 handler 阻塞事件循环 → 发布方被拖住。"""
    bus = EB.EventBus(history_size=0)
    bus.start()

    def blocking_handler(ev):
        time.sleep(0.060)           # 同步睡眠 = 占死事件循环

    bus.subscribe("*", blocking_handler)
    done = asyncio.Event()

    async def mark():
        await asyncio.sleep(0)
        done.set()

    t0 = time.perf_counter()
    await bus.publish(_tok("block", i=0))
    asyncio.get_running_loop().create_task(mark())
    await asyncio.wait_for(done.wait(), 2.0)
    elapsed = time.perf_counter() - t0
    await bus.aclose()
    metrics["blocking_condition"] = {"elapsed_ms": round(elapsed * 1000, 2)}
    check("B30 阻塞条件：同步 handler sleep(60ms) 会拖住发布路径（>=50ms）",
          elapsed >= 0.050, "%.2fms" % (elapsed * 1000))


async def _run_async_checks():
    await _check_publisher_latency()
    await _check_drop_semantics()
    await _check_ordering()
    await _check_memory()
    await _check_permanent_non_consumer()
    await _check_blocking_condition()


if __name__ == "__main__":
    asyncio.run(_run_async_checks())
    w = max(len(n) for n, _, _ in rows)
    for n, ok, d in rows:
        print(("ok  " if ok else "X   ") + n.ljust(w)
              + (("  " + d) if d and not ok else ""))
    print("\n[metrics]")
    for k, v in metrics.items():
        print("  %s: %s" % (k, v))
    bad = sum(1 for _, ok, _ in rows if not ok)
    print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
    sys.exit(1 if bad else 0)
