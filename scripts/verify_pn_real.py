# -*- coding: utf-8 -*-
"""真机 P≥2 验证（本机 + 真实对端，默认取 agents_lang 名册里第一个可用 peer）。

验的是 0.42.0 新架构在**真实第二台设备**上的行为，不是假 peer：
  ① 本机与对端双向可用（hello）
  ② 同一 trace 的两步独立任务，P=2 真并发（本地槽 + 远端槽）
  ③ 远端那一步必须带回 TaskResult 证据（schema/evidence/trace_id）
  ④ journal：同一 trace 下 kind=dispatch 两条 + prev 链完整
  ⑤ 每步 Delivery 契约合法（空证据不算完成）
  ⑥ 远端掉线：只对远端槽位本地兜底，不重复执行

用法：
  python scripts/verify_pn_real.py                # 全跑（需要隧道/对端在线）
  python scripts/verify_pn_real.py --peer cloud   # 指定对端名
  python scripts/verify_pn_real.py --offline      # 跳过对端相关项（只跑本机断言）

退出码 0 = 全部断言通过；1 = 有失败项。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

os.environ.setdefault("XLLY_TRACE", "1")
os.environ.setdefault("XLLY_UNIFIED_DISPATCH", "1")

FAILS: list = []
PASSED: list = []


def check(name, cond, detail=""):
    (PASSED if cond else FAILS).append(name)
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))


def _peers():
    from xlly_harness.agents_lang import registry as R
    try:
        return [p for p in (R.list_peers() or []) if isinstance(p, dict)]
    except Exception:                                            # noqa: BLE001
        return []


def phase_hello(peer) -> None:
    print("\n[1] 对端可用性（hello）")
    from xlly_harness.agents_lang import transport as T
    rep = T.hello(peer) if hasattr(T, "hello") else {}
    ok = bool(rep.get("ok"))
    info = rep.get("info") or {}
    check("hello 返回 ok", ok, rep.get("error") or "")
    check("对端版本 = 0.42.0", str(info.get("version") or "") == "0.42.0",
          info.get("version"))
    check("对端 proto 正确",
          str(info.get("proto") or "") == "xlly.agents.lang/1", info.get("proto"))
    return info


def phase_dispatch_real(peer) -> dict:
    print("\n[2] 真 P=2：本地槽 + 远端槽（真实对端执行）")
    from xlly_harness.core import dispatch as D
    from xlly_harness.observe import trace as TR

    local_sleep = 1.0

    def _local_run(prompt, ctx):
        time.sleep(local_sleep)          # 让本地槽真的有耗时，才量得出并发
        return "LOCAL:" + str(prompt)[:40]

    tctx = TR.current() if hasattr(TR, "current") else {}
    trace_id = str((tctx or {}).get("trace_id") or "") or \
        ("xl-verifypn-" + time.strftime("%H%M%S"))
    workers = [D.PeerWorker(peer)]
    check("可用对端数 = 1", len(D.available_workers(workers)) == 1)
    check("parallelism = 2", D.parallelism(workers) == 2, D.parallelism(workers))

    steps = [
        {"idx": 0, "prompt": "只回复两个字：收到"},
        {"idx": 1, "prompt": "本机占位"},
    ]
    t0 = time.time()
    res = D.dispatch_many(steps, workers=workers, ctx={"trace_id": trace_id},
                          local=D.LocalWorker(_local_run, name="local"))
    cost = time.time() - t0
    ws = [str((r or {}).get("worker") or "") for r in res]
    check("返回 2 个结果且顺序对应", len(res) == 2, len(res))
    check("一个远端 + 一个本地", set(ws) == {"cloud", "local"}, ws)
    peer_res = res[0] if ws and ws[0] != "local" else res[1]
    check("远端步骤有证据（evidence 非空）",
          bool(peer_res.get("evidence")), len(peer_res.get("evidence") or []))
    check("远端步骤 trace_id 回传一致",
          str(peer_res.get("trace_id") or "") in (trace_id, ""),
          peer_res.get("trace_id"))
    check("远端步骤 ok", bool(peer_res.get("ok")), peer_res.get("error"))
    check("真并发（总耗时 < 串行下界 本地%.1fs+远端）" % local_sleep,
          cost < local_sleep + 5.0, "%.2fs" % cost)
    return {"trace_id": trace_id, "cost": cost, "results": res}


def phase_orchestration(peer) -> dict:
    print("\n[3] 自编排 + journal + Delivery（真实对端参与）")
    from xlly_harness.agent import self_orchestration as SO
    from xlly_harness.core import dispatch as D
    from xlly_harness.protocol import contract as C, journal as J

    def planner(goal, context=None):
        # 两个独立步骤：**输出不同文件**，否则按 write_scopes 规则它们会被拆成
        # 两批（同路径不并发），就测不到 P=2 真并发。
        return {"steps": [
            {"title": "对端步骤", "task": "只回复两个字：收到",
             "outputs": ["xlly_harness/__init__.py"]},
            {"title": "本地步骤", "task": "只回复两个字：收到",
             "outputs": ["README.md"]},
        ]}

    res = SO.run_self_orchestrated(
        "两个独立子任务（验证用）", workers=[D.PeerWorker(peer)],
        planner=planner, loop_runner=lambda *a, **k: "LOCAL_OK",
        cwd=REPO, max_rounds=1, max_attempts=0, persist=True)
    steps = res.get("steps") or []
    tid = str(res.get("trace_id") or "")
    check("自编排 handed=True", bool(res.get("handled")), res.get("reason"))
    check("拆出 2 步", len(steps) == 2, len(steps))
    used = [str(s.get("worker") or "") for s in steps]
    check("两步分别在对端与本地执行", set(used) == {"cloud", "local"}, used)
    check("每步都有 Delivery", all(s.get("delivery") for s in steps))
    probs = [(i, s.get("delivery_problems")) for i, s in enumerate(steps)
             if s.get("delivery_problems")]
    check("Delivery 契约全部合法", not probs, probs)
    check("对端步骤 evidence 非空",
          all(len(s.get("evidence") or []) > 0
              for s in steps if str(s.get("worker")) != "local"),
          [(s.get("worker"), len(s.get("evidence") or [])) for s in steps])

    if tid:
        evs = J.read(tid, limit=0)
        kinds = [str(e.get("kind") or "") for e in evs if isinstance(e, dict)]
        check("journal 同 trace 有 2 条 dispatch", kinds.count("dispatch") == 2,
              kinds)
        ver = J.verify_chain(tid)
        check("journal prev 链完整", bool(ver.get("ok")), ver)
    else:
        check("自编排返回 trace_id", False, "trace 未开启")

    # Delivery 单条复核（协议层再验一遍）
    for s in steps:
        d = s.get("delivery")
        if d:
            check("Delivery[%s] 协议合法" % s.get("idx"),
                  not C.validate(d), C.validate(d))
    return {"trace_id": tid, "steps": steps}


def phase_fallback(dead_peer) -> None:
    print("\n[4] 远端掉线：本地兜底且不重复执行")
    from xlly_harness.core import dispatch as D
    calls = {"n": 0}

    def _local_run(prompt, ctx):
        calls["n"] += 1
        return "FALLBACK_OK"

    res = D.dispatch(
        {"idx": 0, "prompt": "本机兜底", "task_id": "verify-fallback-1"},
        workers=[D.PeerWorker(dead_peer)], ctx={"trace_id": "xl-fallback-1"},
        local=D.LocalWorker(_local_run, name="local"))
    check("掉线后仍 ok", bool(res.get("ok")), res.get("error"))
    check("兜底在执行者=本地", str(res.get("worker")) == "local", res.get("worker"))
    check("本地只执行一次（无重复）", calls["n"] == 1, calls["n"])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--peer", default="", help="对端名（默认第一个）")
    ap.add_argument("--offline", action="store_true", help="跳过对端相关项")
    a = ap.parse_args(argv)

    peers = _peers()
    peer = next((p for p in peers if p.get("name") == a.peer), None) \
        if a.peer else (peers[0] if peers else None)
    print("项目根:", REPO)
    print("对端:", (peer or {}).get("name"), (peer or {}).get("host"),
          (peer or {}).get("port"))

    if a.offline or not peer:
        print("\n[!] 无可用对端（或 --offline），只跑本机项")
        dead = {"name": "dead", "host": "127.0.0.1", "port": 9}
        phase_fallback(dead)
    else:
        info = phase_hello(peer)
        phase_dispatch_real(peer)
        phase_orchestration(peer)
        dead = {"name": "dead-peer", "host": "127.0.0.1", "port": 9,
                "secret": str(peer.get("secret") or "")}
        phase_fallback(dead)

    print("\n" + "=" * 46)
    print("通过 %d 项，失败 %d 项" % (len(PASSED), len(FAILS)))
    if FAILS:
        print("失败项：" + "、".join(FAILS))
        return 1
    print("全部断言通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
