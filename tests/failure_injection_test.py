# -*- coding: utf-8 -*-
"""R3.4 失败注入（离线，假 transport / 假 peer，确定性）。

四类（对应 next_arch_remaining_handoff.md）：
  1. 网络分区     -> 派发失败自动本地兜底，本批只执行一次；
  2. 重复投递     -> 同一 idem_key 不可重复认领（重投不重复执行）；
  3. 租约过期     -> TTL 过期后可被另一执行者再认领；
  4. 冲突编辑     -> 写同一路径的步骤永不进同一批（不同批串行）；
  5. 排队不丢     -> 对端排队项能在回捞轮被收回来，不丢活。

运行：python tests/failure_injection_test.py
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from xlly_harness import config as C                    # noqa: E402
from xlly_harness import config_loader as CL             # noqa: E402
from xlly_harness.agent import self_orchestration as SO  # noqa: E402
from xlly_harness.core import dispatch as D              # noqa: E402
from xlly_harness.agents_lang import transport as T      # noqa: E402

C.apply(CL.load())

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


# ── 假 transport / 假 peer ──────────────────────────────────
class _PeerDown:
    """模拟网络分区：对端在线（available）但 run 直接抛错（连不上/崩溃）。"""
    is_local = False

    def __init__(self, name="down"):
        self.name = name
        self.attempts = 0

    def available(self):
        return True

    def run(self, step, ctx):
        self.attempts += 1
        raise RuntimeError("network partition: 对端掉线")

    def poll(self, step, ctx=None):
        return {"ok": False, "queued": True, "result": "",
                "error": "分区中", "trace_id": (ctx or {}).get("trace_id") or "",
                "evidence": []}


class _QueueThenDonePeer:
    """模拟对端先排队、再在回捞时完成（排队不丢）。"""
    is_local = False

    def __init__(self, name="qpeer"):
        self.name = name
        self.polls = 0

    def available(self):
        return True

    def run(self, step, ctx):
        return {"ok": False, "result": "", "worker": self.name,
                "error": "已排队，等对端来取", "queued": True,
                "trace_id": ctx.get("trace_id") or "", "evidence": []}

    def poll(self, step, ctx=None):
        self.polls += 1
        return {"ok": True, "result": "回捞完成", "worker": self.name,
                "error": "", "trace_id": (ctx or {}).get("trace_id") or "",
                "evidence": [{"kind": "test", "ok": True}]}


def _set_mode(v):
    os.environ[SO.MODE_ENV] = v


# ── 1. 网络分区：本地兜底，只执行一次 ─────────────────────
def t_network_partition_local_fallback():
    print("R3.4·1 网络分区 -> 本地兜底且本批只执行一次")
    local_calls = []

    def local_fn(prompt, ctx):
        local_calls.append(prompt)
        return "local done"

    step = {"idx": 0, "task": "做一件事", "task_id": "fp-step-0"}
    res = D.dispatch(step, workers=[_PeerDown()], ctx={"trace_id": "fp-x"},
                     local=D.LocalWorker(run_fn=local_fn), prefer_remote=True)
    check("对端掉线后本地兜底成功", res.get("ok") is True, res)
    check("本地只执行一次（不重复）", len(local_calls) == 1, local_calls)


# ── 2. 重复投递：同一 idem_key 不可重复认领 ───────────────
def t_duplicate_delivery_refused():
    print("R3.4·2 重复投递 -> 同一 idem_key 不可重复认领")
    key = "fp-duplicate-key"
    l1 = D.claim(key, "w1")
    check("首次认领成功", bool(l1), l1)
    l2 = D.claim(key, "w2")
    check("重复认领被拒（不重复执行）", l2 == {}, l2)
    hold = D.lease_of(key)
    check("租约仍由 w1 持有", str(hold.get("worker") or "") == "w1", hold)
    # 释放后该 key 才能被他人认领（证明拒绝是精确的，不是永久锁死）。
    D.release(key, str(l1.get("lease_id") or ""))
    l3 = D.claim(key, "w3")
    check("释放后可被新执行者认领", bool(l3), l3)


# ── 3. 租约过期：TTL 过期后可再认领 ──────────────────────
def t_lease_expiry_reclaimable():
    print("R3.4·3 租约过期 -> TTL 过期后可再认领")
    key = "fp-ttl-key"
    D.claim(key, "w1", ttl=0.05)
    time.sleep(0.08)  # 超过 TTL
    D._purge(time.time())  # 显式触发过期回收（与 claim 内部一致）
    l = D.claim(key, "w2")
    check("过期后可由新执行者再认领", bool(l) and str(l.get("worker")) == "w2", l)
    D.release(key, str(l.get("lease_id") or ""))


# ── 4. 冲突编辑：写同一路径的步骤不同批 ───────────────────
def t_conflict_edit_separate_batches():
    print("R3.4·4 冲突编辑 -> 写同一路径的步骤不同批")
    steps = [
        {"idx": 0, "outputs": ["src/"]},          # 目录
        {"idx": 1, "outputs": ["src/a.py"]},       # 其子路径
        {"idx": 2, "outputs": ["docs/x.md"]},      # 无关
    ]
    never_together = True
    for p in (1, 2, 3):
        batch = SO._batch_ready([0, 1, 2], steps, p)
        if 0 in batch and 1 in batch:
            never_together = False
        check("P=%d 批 %s 不含 0 与 1 同批" % (p, batch),
              not (0 in batch and 1 in batch), batch)
    check("任意 P 下冲突步骤都不在同一批", never_together, never_together)


# ── 5. 排队不丢：回捞轮收回完成项 ────────────────────────
def t_queued_not_lost():
    print("R3.4·5 排队不丢 -> 回捞轮收回完成项")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    peer = _QueueThenDonePeer()
    try:
        res = SO.run_self_orchestrated(
            "排队回捞", history=[],
            planner=lambda goal, context="": {
                "ok": True, "understanding": {"goal": goal},
                "steps": [{"title": "排队步", "task": "对端排队",
                           "acceptance_criteria": ["产出存在"],
                           "outputs": ["out.txt"],
                           "verifiers": [{"kind": "file_exists",
                                          "path": "out.txt"}]}]},
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=lambda vs, cwd: [{"kind": "file_exists",
                                              "ok": True, "detail": "存在"}],
            workers=[peer], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    st = res["steps"][0]
    check("排队项最终 done（没丢）", st.get("status") == "done" and res.get("ok"),
          st)
    check("结果来自回捞", st.get("result") == "回捞完成", st.get("result"))
    check("至少轮询一次", peer.polls >= 1, peer.polls)
    check("证据保留", bool(st.get("evidence")), st.get("evidence"))


def main():
    print("R3.4 失败注入（确定性）")
    t_network_partition_local_fallback()
    t_duplicate_delivery_refused()
    t_lease_expiry_reclaimable()
    t_conflict_edit_separate_batches()
    t_queued_not_lost()
    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
