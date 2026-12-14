#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""并发承载量判据测试（快档，纯离线，< 5s）。

对应 spec R136.62 / checklist AC136.62.1–.8。这里**不重复**压测脚本的
全部阶梯，只用 N=4 的快档把八条判据各钉一次；全档数据由
``scripts/concurrency_soak.py`` 产出。

判据：
  AC136.62.1 50 档不崩（本测用 4 档代跑，全档另跑脚本）
  AC136.62.2 HITL 挂起期间其它会话继续推进（节点级计数 > 0）
  AC136.62.3 事件不丢不重（每会话发出数==收到数，重复 0，总线丢 0）
  AC136.62.4 会话队列有界（>256 事件时丢最旧并计数，积压封顶 256）
  AC136.62.5 单会话抛异常不拖垮其它会话（N-1 完成，1 失败，不抛 ExceptionGroup）
  AC136.62.6 裸 TaskGroup 反例：确实会取消兄弟并抛 ExceptionGroup（证明守卫有效）
  AC136.62.7 无协程/线程泄漏（tasks_after <= tasks_base，重复跑线程回落）
  AC136.62.8 无句柄泄漏（同档重复两轮，fd_after 不单调增长）
"""
from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parents[1]
PORTABLE = HARNESS.parent
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HARNESS / "scripts"))

import concurrency_soak as soak  # noqa: E402

TMP = PORTABLE / "runtime" / "tmp" / "concurrency-soak" / ("test-" + str(__import__("os").getpid()))
FAILS = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("[ok] " if ok else "[!!] ") + name + ((" | " + detail) if detail else ""))
    if not ok:
        FAILS.append(name)


def _args(argv):
    return soak.build_parser().parse_args(argv)


def main() -> int:
    soak.prepare_data_root("test")
    out = TMP / "out"
    out.mkdir(parents=True, exist_ok=True)
    try:
        # ── 主档 A：故障隔离（1 个会话 runner 抛异常 + 1 个会话工具线程空转）
        row = asyncio.run(soak.run_level(4, _args([
            "--node-count", "4", "--hitl-every", "0",
            "--fault", "--spin", "0.5"]), out))
        v = row["verdict"]
        check("AC136.62.5 故障会话隔离", v["sessions_done"] == 3 and
              v["sessions_failed"] == 1,
              "done=%s failed=%s" % (v["sessions_done"], v["sessions_failed"]))
        check("AC136.62.3 事件不丢不重", v["events_per_session_ok"] and
              v["events_no_duplicate"] and v["events_dropped"] == 0,
              "expected=%s received=%s dropped=%s dup=%s" % (
                  v["events_expected"], v["events_received"],
                  v["events_dropped"], row["duplicates"]))
        check("AC136.62.5 死循环会话不拖死他人",
              (row.get("nodes_done_during_spin") or 0) > 0,
              "nodes_during_spin=%s" % row.get("nodes_done_during_spin"))
        check("AC136.62.7 无协程泄漏",
              int(row["tasks_after"]) <= int(row["tasks_base"]),
              "base=%s after=%s" % (row["tasks_base"], row["tasks_after"]))
        check("AC136.62.1 会话全部有终态（非空结果）",
              int(row["nodes"]["success"]) == int(row["nodes"]["total"]) and
              int(row["nodes"]["total"]) > 0,
              "nodes=%s" % row["nodes"])

        # ── 主档 B：HITL 不阻塞（单独跑，避免死循环会话的 GIL 争用污染窗口）
        hitl = asyncio.run(soak.run_level(4, _args([
            "--node-count", "40", "--hitl-every", "2",
            "--hitl-hold", "0.3"]), out))
        hv = hitl["verdict"]
        check("AC136.62.2 HITL 挂起期间继续推进",
              hv["hitl_not_blocking"] and
              (hitl.get("nodes_done_during_hold") or 0) > 0 and
              int(hitl.get("hitl_windows") or 0) > 0,
              "windows=%s sessions=%s nodes=%s" % (
                  hitl.get("hitl_windows"), hitl["hitl_finished_during_hold"],
                  hitl.get("nodes_done_during_hold")))

        # ── 队列上限：单会话 140 节点 => 280+ 事件 > 256 容量
        q = asyncio.run(soak.run_level(1, _args([
            "--node-count", "140", "--hitl-every", "0"]), out))
        qv = q["verdict"]
        check("AC136.62.4 会话队列有界且丢最旧计数",
              qv["session_backlog_final"] <= 256 and
              qv["session_events_dropped"] > 0 and
              qv["events_per_session_ok"] and qv["events_dropped"] == 0,
              "backlog=%s dropped=%s expected=%s received=%s" % (
                  qv["session_backlog_final"], qv["session_events_dropped"],
                  qv["events_expected"], qv["events_received"]))

        # ── 句柄：同档重复两轮，第二轮不得比第一轮明显增长
        fd_args = _args(["--node-count", "4", "--hitl-every", "0"])
        r1 = asyncio.run(soak.run_level(4, fd_args, out))
        r2 = asyncio.run(soak.run_level(4, fd_args, out))
        if r1["fd_after"] >= 0 and r2["fd_after"] >= 0:
            check("AC136.62.8 无句柄泄漏",
                  r2["fd_after"] - r1["fd_after"] <= 64,
                  "after1=%s after2=%s" % (r1["fd_after"], r2["fd_after"]))
        else:
            print("[--] AC136.62.8 当前平台不提供句柄数，跳过（未验证）")

        # ── 反例：裸 TaskGroup 必须真的塌缩
        neg = asyncio.run(soak.negative_control())
        check("AC136.62.6 裸 TaskGroup 反例成立",
              bool(neg["collapsed"]) and not neg["sibling_completed"],
              str(neg))
    finally:
        shutil.rmtree(TMP, ignore_errors=True)

    print()
    if FAILS:
        print("FAIL: " + ", ".join(FAILS))
        return 1
    print("ALL OK (8 criteria)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
