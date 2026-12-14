#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""并发内核承载量压测（确定性桩 · 纯标准库 · 零网络）。

为什么写它
----------
「几十个会话完全隔离并发」是第一条需求，但此前从未被真实压过：既没有
「N 个会话同时推进」的实测数字，也没有「某会话挂在 HITL 审批时其它会话
是否继续推进」的判据。本脚本用**真实内核组件**（EventBus / SessionManager /
Session / TaskGraph / Session.request_approval）配**确定性桩**（固定种子的
CPU 计算，不打模型、不发网络请求），逐档加压并输出可复现的原始数据。

三个判据（都是反例式的，不是「看起来跑完了」）
---------------------------------------------
1. HITL 不阻塞：部分会话撞上高危工具挂起审批，**统计挂起窗口内有多少其它
   会话跑完**；只有 >0 才算「不阻塞」，仅「能挂起」不算。
2. 事件不丢不重：每个会话的 ``event_seq``（真实发出数）必须等于订阅端
   收到的条数，且 (session_id, kind, seq) 无重复；总线丢事件必须计数为 0。
3. 反例不拖垮：一个会话的 runner 直接抛异常、另一个会话的工具线程死循环，
   要求其余会话全部完成、TaskGroup 不静默收敛成空结果（``--negative-control``
   另跑一个裸 TaskGroup 对照，证明「不是 TaskGroup 本身不会崩，而是守卫在兜」）。

隔离
----
数据根与临时产物只落 ``<便携根>/runtime/tmp/concurrency-soak/``，在 import
``xlly_harness`` **之前**改写 ``XLLY_DATA``/``XLLY_ROOT``，绝不碰真实 ``data/``。

用法::

    python scripts/concurrency_soak.py                     # 8/16/24/32/50 全档
    python scripts/concurrency_soak.py --levels 8          # 只压第一档
    python scripts/concurrency_soak.py --fault             # 附加故障反例
    python scripts/concurrency_soak.py --node-count 200    # 事件队列上限实验
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
PORTABLE = HARNESS.parent
sys.path.insert(0, str(HARNESS))

DEFAULT_LEVELS = "8,16,24,32,50"
SOAK_TAG = "concurrency-soak"


# ── 环境隔离 ──────────────────────────────────────────────────────

def prepare_data_root(tag: str = "") -> Path:
    """把数据根钉到 runtime/tmp/concurrency-soak/<tag>/，返回该目录。

    必须在 ``import xlly_harness`` 之前调用：config.ROOT_DIR 在 import 时
    就算好，晚设等于没设（会落到真实 data/）。
    """
    base = PORTABLE / "runtime" / "tmp" / SOAK_TAG / (tag or "default")
    root = base / "root"
    for sub in (root, base / "sessions"):
        sub.mkdir(parents=True, exist_ok=True)
    os.environ["XLLY_DATA"] = str(root)
    os.environ["XLLY_ROOT"] = str(root)
    return base


def _adapter():
    from xlly_harness.platforms import get_platform_adapter
    return get_platform_adapter()


def _t(key, **kw):
    try:
        from xlly_harness.i18n import t
        return t(key, **kw)
    except Exception:                                            # noqa: BLE001
        return key


# ── 确定性桩 ──────────────────────────────────────────────────────

def cpu_work(seed: int, node_id: str, rounds: int = 24) -> str:
    """固定输入的哈希迭代：无随机、无 IO、无网络，跨机器结果一致。"""
    buf = ("%d:%s" % (seed, node_id)).encode("utf-8")
    for _ in range(max(1, rounds)):
        buf = hashlib.sha256(buf).digest()
    return buf.hex()[:16]


def spin_until(deadline: float) -> None:
    """死循环反例：在工具线程里空转直到 deadline。

    注意：Python 无法强杀线程，所以这里**必须**自带出口；这不影响判据
    （判据是「其它会话在它空转期间照常完成」），但要在报告里如实标注
    「死循环工具只能等它自己返回，取消协程不会释放线程」。
    """
    while time.monotonic() < deadline:
        pass


def build_nodes(sid: str, node_count: int, *, is_hitl: bool,
                fault: bool, spin_s: float, seed: int):
    """构造本会话的 DAG：并行扇出 + 末节点汇总。"""
    from xlly_harness.core.types import NodeSpec

    nodes = []
    for i in range(node_count):
        nid = "n%02d" % i
        deps = ()
        if node_count >= 2 and i == node_count - 1:
            # 末节点汇总前面全部节点：前面并行、末节点串行等待，更像真实 DAG
            deps = tuple("n%02d" % j for j in range(node_count - 1))
        meta = {"seed": seed + i}
        if is_hitl and i == node_count // 2:
            meta["hitl"] = True
        if fault and spin_s > 0 and i == 1:
            meta["spin_s"] = spin_s
        nodes.append(NodeSpec(id=nid, prompt="stub:%s:%s" % (sid, nid),
                              deps=deps, max_retries=0, meta=meta))
    return nodes


class Counters:
    """跨线程计数器（工具体跑在 to_thread 线程里，必须加锁）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.active = 0
        self.peak_active = 0
        self.tool_calls = 0
        self.approved = 0
        self.denied = 0
        self.hitl_windows = []          # [(sid, t_start, t_end)]
        self.done_times = {}            # sid -> monotonic
        self.node_done_at = []          # 每个成功节点完成时刻（判「挂起期间有推进」）
        self.spin_done_at = 0.0

    def enter(self) -> None:
        with self._lock:
            self.active += 1
            self.tool_calls += 1
            self.peak_active = max(self.peak_active, self.active)

    def leave(self) -> None:
        with self._lock:
            self.active = max(0, self.active - 1)

    def add_window(self, sid: str, start: float, end: float) -> None:
        with self._lock:
            self.hitl_windows.append((sid, start, end))

    def add_approval(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self.approved += 1
            else:
                self.denied += 1

    def mark_done(self, sid: str, at: float) -> None:
        with self._lock:
            self.done_times.setdefault(sid, at)

    def mark_node_done(self, at: float) -> None:
        with self._lock:
            self.node_done_at.append(at)

    def mark_spin_done(self, at: float) -> None:
        with self._lock:
            self.spin_done_at = at


class Sampler:
    """按固定间隔采样：线程数 / 句柄 / 内存 / 事件积压 / 任务数。"""

    def __init__(self, mgr, bus, adapter, interval: float = 0.01) -> None:
        self.mgr = mgr
        self.bus = bus
        self.adapter = adapter
        self.interval = max(0.002, interval)
        self.threads_peak = 0
        self.fd_peak = 0
        self.rss_peak = 0
        self.backlog_peak = 0
        self.sub_queue_peak = 0
        self.task_peak = 0
        self.samples = 0
        self._stop = asyncio.Event()
        self._task = None

    def start(self, loop):
        self._task = loop.create_task(self._run())

    async def _run(self) -> None:
        while not self._stop.is_set():
            self.sample_once()
            try:
                await asyncio.wait_for(self._stop.wait(), self.interval)
            except asyncio.TimeoutError:
                continue

    def sample_once(self) -> None:
        self.samples += 1
        self.threads_peak = max(self.threads_peak, threading.active_count())
        self.task_peak = max(self.task_peak, len(asyncio.all_tasks()))
        fd = self.adapter.proc_fd_count()
        if fd >= 0:
            self.fd_peak = max(self.fd_peak, fd)
        rss = self.adapter.proc_rss_bytes()
        if rss >= 0:
            self.rss_peak = max(self.rss_peak, rss)
        try:
            backlog = sum(int(s.stats().get("event_backlog") or 0)
                          for s in self.mgr.list_sessions())
            self.backlog_peak = max(self.backlog_peak, backlog)
        except Exception:                                        # noqa: BLE001
            pass
        try:
            subs = self.bus.stats().get("subscriptions") or []
            queued = max([int(x.get("queued") or 0) for x in subs] or [0])
            self.sub_queue_peak = max(self.sub_queue_peak, queued)
        except Exception:                                        # noqa: BLE001
            pass

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self.sample_once()


class Collector:
    """事件订阅端：计数 + 重复检测 + 归属校验。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.received = {}
        self.keys = set()
        self.duplicates = 0
        self.foreign = 0
        self.known = set()

    def handler(self, ev) -> None:
        sid = str(getattr(ev, "session_id", "") or "")
        key = (sid, str(getattr(ev, "kind", "") or ""), int(getattr(ev, "seq", 0) or 0))
        with self._lock:
            if sid and self.known and sid not in self.known:
                self.foreign += 1
            self.received[sid] = self.received.get(sid, 0) + 1
            if key in self.keys:
                self.duplicates += 1
            else:
                self.keys.add(key)


def _executor_for(sessions, counters: Counters, rounds: int = 24,
                  work_mode: str = "cpu", sleep_s: float = 0.02):
    """异步执行器：工具体进真实线程池，高危节点走真实 HITL 审批。

    ``work_mode``：``cpu`` = 哈希迭代（**持有 GIL**，用于观察 GIL 盯死）；
    ``sleep`` = ``time.sleep``（**释放 GIL**，用于单独观察线程池上限）。
    """
    async def executor(node, ctx):
        sid = str(ctx.get("session_id") or "")
        meta = dict(getattr(node, "meta", {}) or {})
        session = sessions[sid]
        item = await session.tool_queue.get()
        counters.enter()
        try:
            if work_mode == "sleep":
                await asyncio.to_thread(time.sleep, max(0.001, sleep_s))
            else:
                await asyncio.to_thread(cpu_work, meta.get("seed", 0),
                                        node.id, rounds)
            if meta.get("spin_s"):
                await asyncio.to_thread(
                    spin_until, time.monotonic() + float(meta["spin_s"]))
                counters.mark_spin_done(time.monotonic())
            if meta.get("fail"):
                raise RuntimeError("stub-failure:%s" % item.get("node", node.id))
            if meta.get("hitl"):
                ok = await session.request_approval(
                    "stub_high_risk", {"node": node.id},
                    timeout=60.0, default_allow=False)
                counters.add_approval(ok)
                if not ok:
                    raise RuntimeError("approval-denied")
            counters.mark_node_done(time.monotonic())
            return "%s|%s" % (sid, node.id)
        finally:
            counters.leave()
            try:
                session.tool_queue.task_done()
            except ValueError:
                pass
    return executor


def _graph_factory(node_count: int, hitl_every: int, fault: bool, spin_s: float):
    def factory(session):
        from xlly_harness.core.task_graph import TaskGraph
        sid = session.session_id
        seed = int(hashlib.sha256(sid.encode()).hexdigest()[:6], 16)
        try:
            idx = int(sid.rsplit("-", 1)[-1])
        except (ValueError, IndexError):
            idx = 0
        is_hitl = hitl_every > 0 and idx % hitl_every == 0
        # 死循环反例只放在 1 个会话里，否则线程池会被全部空转节点占满，
        # 测到的就不再是「单点故障是否拖垮别人」而是「算力不够」。
        spin = spin_s if (fault and idx == 1) else 0.0
        nodes = build_nodes(sid, node_count, is_hitl=is_hitl, fault=fault,
                            spin_s=spin, seed=seed)
        for n in nodes:
            session.tool_queue.put_nowait({"node": n.id})
        return TaskGraph(nodes)
    return factory


async def _auto_approve(mgr, counters: Counters, hold: float, stop: asyncio.Event):
    """审批应答器：每个挂起项按住 ``hold`` 秒后批准，用于测量「挂起期间」."""
    first_seen = {}
    while not stop.is_set():
        now = time.monotonic()
        for item in mgr.waiting_approvals():
            aid = item.get("approval_id") or ""
            sid = item.get("session_id") or ""
            if not aid:
                continue
            started = first_seen.setdefault(aid, now)
            if now - started >= hold:
                mgr.resolve_approval(sid, True, aid)
                first_seen.pop(aid, None)
                counters.add_window(sid, started, time.monotonic())
        try:
            await asyncio.wait_for(stop.wait(), 0.005)
        except asyncio.TimeoutError:
            continue


# ── 单档压测 ──────────────────────────────────────────────────────

def _legacy_event_hook(self, session):
    """旧实现对照：一个事件一个 task（仅压测脚本内复刻，用于 A/B 对照）。"""
    def hook(ev) -> None:
        try:
            task = asyncio.create_task(session.emit(ev))
        except RuntimeError:
            return
        self._aux.add(task)
        task.add_done_callback(self._aux.discard)
    return hook


async def run_level(level: int, args, out_dir: Path) -> dict:
    """压一档 N；返回该档全部原始指标（纯 JSON 友好）。"""
    from xlly_harness.core.event_bus import EventBus
    from xlly_harness.core.session_manager import SessionManager

    adapter = _adapter()
    counters = Counters()
    collector = Collector()
    sessions = {}
    bus = EventBus(history_size=0, name="soak-bus")
    executor = _executor_for(sessions, counters, args.rounds,
                             getattr(args, "work_mode", "cpu"),
                             getattr(args, "sleep", 0.02))
    mgr = SessionManager(
        bus=bus,
        executor=executor,
        graph_factory=_graph_factory(args.node_count, args.hitl_every,
                                     args.fault, args.spin),
        snapshot_dir=str(out_dir / "sessions"),
        approval_timeout=120.0,
        progress_interval=0.0,
        max_concurrency=args.per_session,
    )
    rows = {
        "level": level,
        "node_count": args.node_count,
        "per_session": args.per_session,
        "fault": bool(args.fault),
    }
    fd_base = adapter.proc_fd_count()
    if getattr(args, "workers", 0) and args.workers > 0:
        from concurrent.futures import ThreadPoolExecutor
        asyncio.get_running_loop().set_default_executor(
            ThreadPoolExecutor(max_workers=int(args.workers),
                               thread_name_prefix="soak-tool"))
    if getattr(args, "legacy_event_tasks", False):
        import types
        mgr._graph_event_hook = types.MethodType(_legacy_event_hook, mgr)
    threads_base = threading.active_count()
    tasks_base = len(asyncio.all_tasks())
    ids = ["soak-%02d" % i for i in range(level)]
    sampler = Sampler(mgr, bus, adapter)
    stop = asyncio.Event()

    async with bus, mgr:
        token = bus.subscribe("*", collector.handler)
        collector.known = set(ids)
        sampler.start(asyncio.get_running_loop())
        approver = asyncio.create_task(_auto_approve(mgr, counters,
                                                     args.hitl_hold, stop))
        t0 = time.monotonic()
        for i, sid in enumerate(ids):
            session = mgr.create_session(sid)
            sessions[sid] = session
            if args.fault and i == 0:
                mgr.spawn(sid, _raising_runner(sid))
            else:
                task = mgr.spawn(sid)
                task.add_done_callback(
                    lambda _t, s=sid: counters.mark_done(s, time.monotonic()))
        await asyncio.gather(*(mgr.join(sid) for sid in ids))
        rows["wall_s"] = round(time.monotonic() - t0, 3)
        stop.set()
        try:
            await approver
        except asyncio.CancelledError:
            pass
        await sampler.stop()
        await bus.drain(timeout=30.0)
        rows["bus"] = bus.stats()
        bus.unsubscribe(token)
        t_save = time.monotonic()
        rows["save_result"] = await mgr.save_all()
        rows["save_s"] = round(time.monotonic() - t_save, 3)
        rows["mgr"] = mgr.stats()
        expected = {s.session_id: int(s.event_seq) for s in mgr.list_sessions()}
        rows["session_event_dropped"] = sum(
            int((s.stats() or {}).get("event_dropped") or 0)
            for s in mgr.list_sessions())
        rows["session_event_backlog"] = sum(
            int((s.stats() or {}).get("event_backlog") or 0)
            for s in mgr.list_sessions())
        rows["expected"] = expected
        rows["nodes"] = _node_census(mgr)

    rows.update({
        "received": dict(collector.received),
        "duplicates": collector.duplicates,
        "foreign_sessions": collector.foreign,
        "threads_base": threads_base,
        "threads_peak": sampler.threads_peak,
        "threads_after": threading.active_count(),
        "tasks_base": tasks_base,
        "tasks_peak": sampler.task_peak,
        "tasks_after": len(asyncio.all_tasks()),
        "fd_base": fd_base,
        "fd_peak": sampler.fd_peak,
        "fd_after": adapter.proc_fd_count(),
        "rss_peak_bytes": sampler.rss_peak,
        "backlog_peak": sampler.backlog_peak,
        "sub_queue_peak": sampler.sub_queue_peak,
        "samples": sampler.samples,
        "tool_calls": counters.tool_calls,
        "tool_active_peak": counters.peak_active,
        "hitl_approved": counters.approved,
        "hitl_denied": counters.denied,
        "hitl_windows": len(counters.hitl_windows),
        "hitl_finished_during_hold": _finished_during_hold(counters),
        "nodes_done_during_hold": _nodes_during(counters.node_done_at,
                                                [w[1:] for w in counters.hitl_windows]),
        "spin_done_at": counters.spin_done_at,
        "nodes_done_during_spin": sum(1 for t in counters.node_done_at
                                      if t < counters.spin_done_at)
        if counters.spin_done_at else 0,
        "done_times": {k: round(v, 3) for k, v in counters.done_times.items()},
    })
    rows["verdict"] = _verdict(rows)
    return rows


def _raising_runner(sid: str):
    """故障会话：直接抛异常，验证 _guarded 收敛而不是炸掉 TaskGroup。"""
    async def runner(_session):
        raise RuntimeError("fault-injected:%s" % sid)
    return runner


def _node_census(mgr) -> dict:
    total = success = failed = 0
    for session in mgr.list_sessions():
        for entry in (session.results or {}).values():
            total += 1
            state = entry.get("state") if isinstance(entry, dict) else \
                getattr(entry, "state", "")
            state = str(getattr(state, "value", state) or "")
            if state == "success":
                success += 1
            elif state in ("failed", "cancelled"):
                failed += 1
    return {"total": total, "success": success, "failed": failed}


def _finished_during_hold(counters: Counters) -> int:
    n = 0
    for sid, start, end in counters.hitl_windows:
        for other, at in counters.done_times.items():
            if other != sid and start < at <= end:
                n += 1
    return n


def _nodes_during(node_done_at, windows) -> int:
    """落在任一挂起窗口内的节点完成数（比「整会话完成」更抗 GIL 抖动）。"""
    return sum(1 for t in node_done_at
               if any(start < t <= end for start, end in windows))


def _verdict(rows: dict) -> dict:
    bus = rows.get("bus") or {}
    expected = sum((rows.get("expected") or {}).values())
    received = sum((rows.get("received") or {}).values())
    dropped = int(bus.get("dropped") or 0) + int(bus.get("inbound_dropped") or 0)
    per_session_ok = all(
        int(rows["received"].get(sid, 0)) == n
        for sid, n in (rows.get("expected") or {}).items())
    mgr = rows.get("mgr") or {}
    done = sum(1 for s in mgr.get("sessions", []) if s.get("state") == "done")
    failed = sum(1 for s in mgr.get("sessions", []) if s.get("state") == "failed")
    return {
        "events_expected": expected,
        "events_received": received,
        "events_dropped": dropped,
        "events_per_session_ok": per_session_ok,
        "events_no_duplicate": int(rows.get("duplicates") or 0) == 0,
        "session_events_dropped": int(rows.get("session_event_dropped") or 0),
        "session_backlog_final": int(rows.get("session_event_backlog") or 0),
        "sessions_done": done,
        "sessions_failed": failed,
        "no_task_leak": int(rows.get("tasks_after") or 0) <= int(rows.get("tasks_base") or 0),
        "hitl_not_blocking": (int(rows.get("hitl_finished_during_hold") or 0)
                              + int(rows.get("nodes_done_during_hold") or 0)) > 0,
    }


async def negative_control() -> dict:
    """裸 TaskGroup 反例：一个任务抛异常 -> 兄弟被取消 + 抛 ExceptionGroup。

    用来证明「SessionManager 不崩」不是 asyncio 的默认行为，而是
    ``_guarded`` 显式兜住的结果（否则上面所有『跑完了』都可能只是空结果）。
    """
    side_effects = {"sibling_completed": False}

    async def boom():
        await asyncio.sleep(0.01)
        raise RuntimeError("negative-control")

    async def sibling():
        await asyncio.sleep(0.05)
        side_effects["sibling_completed"] = True

    collapsed = False
    try:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(boom())
            tg.create_task(sibling())
    except BaseException as exc:                                 # noqa: BLE001
        collapsed = type(exc).__name__ in ("ExceptionGroup", "BaseExceptionGroup")
    return {"collapsed": collapsed,
            "sibling_completed": side_effects["sibling_completed"]}


# ── 汇总与输出 ────────────────────────────────────────────────────

TABLE_COLUMNS = ("level wall_s done failed ev_expected ev_received ev_dropped "
                 "dup threads_peak fd_peak fd_delta rss_mb backlog_peak "
                 "tool_peak hitl_windows hitl_progress")


def _fmt_row(r: dict) -> str:
    v = r.get("verdict") or {}
    fd_delta = (int(r.get("fd_after") or 0) - int(r.get("fd_base") or 0)
                if int(r.get("fd_after") or 0) >= 0 and int(r.get("fd_base") or 0) >= 0
                else -1)
    rss_mb = (int(r.get("rss_peak_bytes") or 0) / 1048576.0
              if int(r.get("rss_peak_bytes") or 0) > 0 else -1)
    return ("%(level)d %(wall_s).3f %(done)d %(failed)d %(ee)d %(er)d %(ed)d "
            "%(dup)d %(tp)d %(fp)d %(fd)d %(rss).1f %(bp)d %(tool)d %(hw)d %(hp)d") % {
        "level": r["level"], "wall_s": r["wall_s"],
        "done": v["sessions_done"], "failed": v["sessions_failed"],
        "ee": v["events_expected"], "er": v["events_received"],
        "ed": v["events_dropped"], "dup": int(r.get("duplicates") or 0),
        "tp": int(r.get("threads_peak") or 0), "fp": int(r.get("fd_peak") or 0),
        "fd": fd_delta, "rss": rss_mb,
        "bp": int(r.get("backlog_peak") or 0),
        "tool": int(r.get("tool_active_peak") or 0),
        "hw": int(r.get("hitl_windows") or 0),
        "hp": int(r.get("hitl_finished_during_hold") or 0),
    }


def write_outputs(results: list, out_dir: Path, extra: dict) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    raw = out_dir / "raw.json"
    raw.write_text(json.dumps({"runs": results, "extra": extra},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# " + _t("soak.title"), "",
             "```text", TABLE_COLUMNS]
    lines += [_fmt_row(r) for r in results]
    lines += ["```", "", "## " + _t("soak.verdicts"), ""]
    for r in results:
        lines.append(json.dumps(r.get("verdict") or {}, ensure_ascii=False,
                                sort_keys=True))
    if extra:
        lines += ["", "## " + _t("soak.extra"), "```json",
                  json.dumps(extra, ensure_ascii=False, indent=2), "```"]
    md = out_dir / "summary.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return raw


# ── 入口 ──────────────────────────────────────────────────────────

def _parse_levels(text: str) -> list:
    out = []
    for part in str(text or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            n = int(part)
        except ValueError:
            continue
        if n > 0:
            out.append(n)
    return out or [8]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="并发内核承载量压测（确定性桩）")
    p.add_argument("--levels", default=DEFAULT_LEVELS,
                   help="逗号分隔的会话数档位，默认 8,16,24,32,50")
    p.add_argument("--node-count", type=int, default=6,
                   help="每会话 DAG 节点数，默认 6")
    p.add_argument("--rounds", type=int, default=24,
                   help="每节点哈希迭代轮数（调大=CPU 更重，用于观察线程池饱和），默认 24")
    p.add_argument("--repeat", type=int, default=1,
                   help="最后一档重复跑几次（观察句柄是否随重复次数累积），默认 1")
    p.add_argument("--legacy-event-tasks", action="store_true",
                   help="A/B 对照：退回「一个事件一个 task」的旧事件转发实现")
    p.add_argument("--workers", type=int, default=0,
                   help="把事件循环默认线程池改为 N 个 worker（0=沿用宿主默认，"
                        "Windows 本机实测为 min(32, cpu+4)=25）")
    p.add_argument("--work-mode", choices=("cpu", "sleep"), default="cpu",
                   help="工具体形态：cpu=持 GIL 的哈希迭代；sleep=释放 GIL 的等待")
    p.add_argument("--sleep", type=float, default=0.02,
                   help="--work-mode sleep 时每节点等待秒数，默认 0.02")
    p.add_argument("--per-session", type=int, default=4,
                   help="每会话图内并发上限，默认 4")
    p.add_argument("--hitl-every", type=int, default=5,
                   help="每 N 个会话让 1 个撞高危工具（0=关闭），默认 5")
    p.add_argument("--hitl-hold", type=float, default=0.25,
                   help="审批挂起时长（秒），默认 0.25")
    p.add_argument("--spin", type=float, default=0.6,
                   help="故障会话里死循环节点的持续秒数，默认 0.6")
    p.add_argument("--fault", action="store_true",
                   help="附加反例：1 个会话 runner 抛异常 + 1 个会话工具线程空转")
    p.add_argument("--negative-control", action="store_true",
                   help="只跑裸 TaskGroup 反例对照并退出")
    p.add_argument("--out", default=str(PORTABLE / "runtime" / "tmp" / SOAK_TAG / "out"),
                   help="原始数据输出目录")
    p.add_argument("--tag", default="", help="数据根子目录名（默认按档位自动）")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    args.levels = _parse_levels(args.levels)
    args.fault = bool(args.fault)
    prepare_data_root(args.tag or "main")
    from xlly_harness import i18n
    if not os.environ.get("XLLY_LANG"):
        i18n.set_language("zh")
    print(_t("soak.title"))

    if args.negative_control:
        res = asyncio.run(negative_control())
        print("negative_control=%s" % json.dumps(res, ensure_ascii=False))
        return 0 if (res["collapsed"] and not res["sibling_completed"]) else 1

    out_dir = Path(args.out)
    results = []
    extra = {}
    for level in args.levels:
        reps = max(1, args.repeat) if level == args.levels[-1] else 1
        for rep in range(reps):
            print(_t("soak.level", n=level, nodes=args.node_count))
            row = asyncio.run(run_level(level, args, out_dir))
            row["repeat"] = rep
            results.append(row)
            print(_t("soak.level_done",
                     wall=row["wall_s"],
                     done=row["verdict"]["sessions_done"],
                     failed=row["verdict"]["sessions_failed"],
                     expected=row["verdict"]["events_expected"],
                     received=row["verdict"]["events_received"],
                     dropped=row["verdict"]["events_dropped"]))
            print(_t("soak.peak",
                     threads=row["threads_peak"],
                     fds=row["fd_peak"],
                     rss_mb=round(row["rss_peak_bytes"] / 1048576.0, 1)
                     if row["rss_peak_bytes"] > 0 else -1,
                     backlog=row["backlog_peak"],
                     tool=row["tool_active_peak"]))
        if reps > 1:
            series = [r["fd_after"] for r in results
                      if r["level"] == level]
            extra.setdefault("fd_after_series", []).append(
                {"level": level, "series": series})
    extra["negative_control"] = asyncio.run(negative_control())
    path = write_outputs(results, out_dir, extra)
    print(_t("soak.output", path=str(path)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
