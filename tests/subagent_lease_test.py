# -*- coding: utf-8 -*-
"""子 Agent 租约（P2a）：心跳 / 过期回收 / 父进程已死的 running 记录。

背景
----
旧实现里 `subagent_registry` 只有 running/终态，没有心跳：父进程崩溃或线程
异常退出后，记录会**永远挂着 running**，`agent_list` / 界面把它当真。

口径（本套件钉住）：
  1. `register` 自动起租（lease_ts）；`heartbeat` 刷新；
  2. pid 已退出 → 直接判 stale（强信号）；
  3. 同进程但记录里的线程名已不存在 → 判 stale；
  4. 租约超过 TTL 无心跳 → 判 stale；
  5. `reap_stale` 把 stale 的 running 写成 failed（error 里写明原因）；
  6. `list_agents()` 默认先回收再列（kill 掉「永远 running」的假状态）；
  7. 已收尾的记录 heartbeat 被拒（不再续租）。

纯离线：临时数据根 + 手写记录文件，不启动任何子 Agent 线程。
"""
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.storage import subagent_registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _TempRoot:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-sa-lease-")
        config.ROOT_DIR = self.dir
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _patch(sid, **fields):
    """直接改落盘记录（模拟旧进程留下的现场）。"""
    rec = R.get(sid)["agent"]
    rec.update(fields)
    R._write_json(R.path(sid), rec)
    return rec


def _ts(seconds_ago):
    return (datetime.now() - timedelta(seconds=seconds_ago)).strftime(
        "%Y-%m-%d %H:%M:%S")


# ── 1. 起租与心跳 ────────────────────────────────────────
def t1_heartbeat():
    print("[1] register 起租，heartbeat 续租")
    with _TempRoot():
        a = R.register("worker", task="干活")["agent"]
        check("记录带 lease_ts", bool(a.get("lease_ts")), a)
        first = a["lease_ts"]
        time.sleep(1.1)                      # 时间戳精度是秒
        hb = R.heartbeat(a["id"])
        check("续租成功", "error" not in hb, hb)
        check("lease_ts 前进", hb["agent"]["lease_ts"] != first,
              (first, hb["agent"]["lease_ts"]))
        check("还活着 → 不算 stale", R.stale_reason(hb["agent"]) == "")


# ── 2. pid 已退出（父进程死）──────────────────────────────
def t2_dead_pid():
    print("[2] pid 已退出：强信号 stale + 回收")
    with _TempRoot():
        a = R.register("orphan", task="孤儿")["agent"]
        _patch(a["id"], pid=999999)          # 不存在的 pid
        rec = R.get(a["id"])["agent"]
        why = R.stale_reason(rec)
        check("判定为 stale（父进程已退出）", "父进程" in why, why)
        res = R.reap_stale()
        check("回收 1 条", len(res["reaped"]) == 1, res)
        after = R.get(a["id"])["agent"]
        check("状态变 failed", after["state"] == "failed", after["state"])
        check("错误写明原因", "租约回收" in (after.get("error") or ""), after.get("error"))


# ── 3. 线程已死（同进程）─────────────────────────────────
def t3_dead_thread():
    print("[3] 同进程线程已不在：stale + 回收")
    with _TempRoot():
        a = R.register("ghost", task="幽灵")["agent"]
        _patch(a["id"], thread="NoSuchThread-xyz-1")
        rec = R.get(a["id"])["agent"]
        why = R.stale_reason(rec)
        check("判定为 stale（线程已结束）", "线程" in why, why)
        R.reap_stale()
        check("状态变 failed", R.get(a["id"])["agent"]["state"] == "failed")


# ── 4. 租约过期（跨进程唯一判据）──────────────────────────
def t4_lease_expired():
    print("[4] 租约过期：stale + 回收")
    with _TempRoot():
        a = R.register("slow", task="慢活")["agent"]
        _patch(a["id"], pid=os.getpid(), thread="MainThread",
               lease_ts=_ts(600), lease_ttl=120)
        rec = R.get(a["id"])["agent"]
        why = R.stale_reason(rec)
        check("判定为 stale（租约过期）", "租约过期" in why, why)
        R.reap_stale()
        check("状态变 failed", R.get(a["id"])["agent"]["state"] == "failed")


# ── 5. 活着的不能误杀 ────────────────────────────────────
def t5_alive_kept():
    print("[5] 活着的记录不能被误收")
    with _TempRoot():
        a = R.register("alive", task="活着")["agent"]
        R.reap_stale()
        check("仍是 running", R.get(a["id"])["agent"]["state"] == "running")


# ── 6. list_agents 默认先回收再列 ────────────────────────
def t6_list_reaps():
    print("[6] list_agents 自动回收失联记录")
    with _TempRoot():
        a = R.register("lost", task="失联")["agent"]
        _patch(a["id"], pid=999999)
        lst = R.list_agents()
        got = [x for x in lst["agents"] if x["id"] == a["id"]]
        check("列表里已是 failed", got and got[0]["state"] == "failed", got)
        check("error 带原因", "租约回收" in (got[0].get("error") or ""))


# ── 7. 已收尾 / 不存在 ──────────────────────────────────
def t7_guards():
    print("[7] 终态不再续租；坏 id 如实报错")
    with _TempRoot():
        a = R.register("done-guy")["agent"]
        R.finish(a["id"], "done", output="ok")
        hb = R.heartbeat(a["id"])
        check("已收尾 → heartbeat 被拒", "error" in hb, hb)
        bad = R.heartbeat("../etc/passwd")
        check("非法 id → 报错", "error" in bad, bad)


def main():
    print("[*] 子 Agent 租约（离线）")
    t1_heartbeat()
    t2_dead_pid()
    t3_dead_thread()
    t4_lease_expired()
    t5_alive_kept()
    t6_list_reaps()
    t7_guards()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("子 Agent 租约测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
