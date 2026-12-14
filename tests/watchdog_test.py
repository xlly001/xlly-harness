# -*- coding: utf-8 -*-
"""回合进度看门狗（P3-A）的离线回归。

口径
----
· 没有 running 回合 → idle；
· 心跳新鲜 → ok；
· pid 活着但心跳超过阈值 → stalled（卡步，只报告不杀进程）；
· pid 已退出 → leftover（交给 boot/resume 续接，不算卡步）；
· 阈值可被 XLLY_WATCHDOG_STALL_SECONDS 覆盖；
· 工具 progress_status 能直接调（agent 可用）。

纯离线：临时数据根 + 手写 journal，不启动守护进程。
"""
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.boot import journal as J  # noqa: E402
from xlly_harness.boot import watchdog as W  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _TempRoot:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-wd-")
        config.ROOT_DIR = self.dir
        J._CACHE["data"] = None
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        J._CACHE["data"] = None
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _rewrite(**fields):
    """改 journal 落盘内容（模拟旧现场），然后强制重读。"""
    p = os.path.join(config.ROOT_DIR, "running_turn.json")
    with open(p, "r", encoding="utf-8") as f:
        d = json.load(f)
    d.update(fields)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    J.read_fresh()


# ── 1. 空闲 ──────────────────────────────────────────────
def t1_idle():
    print("[1] 没有进行中的回合 → idle")
    with _TempRoot():
        res = W.check()
        check("state=idle", res["state"] == "idle", res)
        check("describe 不炸", "idle" in W.describe(res))


# ── 2. 正常推进 ──────────────────────────────────────────
def t2_ok():
    print("[2] 心跳新鲜 → ok")
    with _TempRoot():
        J.begin("turn-1", "main", "default", "干活")
        J.heartbeat(step=3)
        J.flush()          # heartbeat 落盘有 3s 节流；看门狗读的是盘上的现场
        res = W.check()
        check("state=ok", res["state"] == "ok", res)
        check("步号读得到", res["snapshot"]["step"] == 3, res["snapshot"])


# ── 3. 卡步 ──────────────────────────────────────────────
def t3_stalled():
    print("[3] pid 活着但心跳过期 → stalled")
    with _TempRoot():
        J.begin("turn-2", "main", "default", "卡住")
        _rewrite(heartbeat_ts=time.time() - 2000, step=7)
        res = W.check()
        check("state=stalled", res["state"] == "stalled", res)
        check("原因含卡步与步号", "卡步" in res["reason"] and "7 步" in res["reason"],
              res["reason"])
        check("patrol 不抛", W.patrol()["state"] == "stalled")


# ── 4. 进程已退出 ────────────────────────────────────────
def t4_leftover():
    print("[4] pid 已退出 → leftover（交给 resume）")
    with _TempRoot():
        J.begin("turn-3", "main", "default", "残留")
        _rewrite(pid=999999, heartbeat_ts=time.time() - 5000)
        res = W.check()
        check("state=leftover", res["state"] == "leftover", res)
        check("原因指向续接", "resume" in res["reason"], res["reason"])


# ── 5. 阈值可配 ──────────────────────────────────────────
def t5_threshold():
    print("[5] 阈值：入参与环境变量")
    with _TempRoot():
        J.begin("turn-4", "main", "default", "慢")
        _rewrite(heartbeat_ts=time.time() - 120, step=2)
        check("默认 900s 下不算卡", W.check()["state"] == "ok")
        check("阈值 60s 下算卡", W.check(60)["state"] == "stalled")
        os.environ["XLLY_WATCHDOG_STALL_SECONDS"] = "30"
        try:
            check("环境变量生效", W.stall_seconds() == 30.0, W.stall_seconds())
        finally:
            os.environ.pop("XLLY_WATCHDOG_STALL_SECONDS", None)


# ── 6. 工具入口 ──────────────────────────────────────────
def t6_tool():
    print("[6] 工具 progress_status 可直接调")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as REG
    load_builtin()
    check("已注册", "progress_status" in REG.TOOL_MAP)
    with _TempRoot():
        J.begin("turn-5", "main", "default", "工具查看")
        out = REG.TOOL_MAP["progress_status"]()
        check("输出含状态与回合", "ok" in out and "turn-5" in out, out[:160])
        _rewrite(heartbeat_ts=time.time() - 3000)
        out2 = REG.TOOL_MAP["progress_status"](threshold=60)
        check("卡步时给建议", "stalled" in out2 and "建议" in out2, out2[:200])


def main():
    print("[*] 回合进度看门狗（离线）")
    t1_idle()
    t2_ok()
    t3_stalled()
    t4_leftover()
    t5_threshold()
    t6_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("进度看门狗测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
