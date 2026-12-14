# -*- coding: utf-8 -*-
"""回合上下文（TurnContext）测试：并发回合不许互相污染。

由来（Runtime v2 的 P0-1 / G1）：进程级 `state.STATE` 是全局字典，两个并发回合会
互相改写 `session` / `workspace` / `cwd`——B 回合开场就把 A 回合的 shell 目录换掉。
本套件钉住：

  · 没有绑定上下文时，读写仍然落在全局 STATE（老路径行为逐字节不变）；
  · 绑定后读写只落在本回合上下文，**不污染 STATE**；
  · 两个线程各自绑定不同 cwd/session，并发读写各看各的；
  · 绑定退出后，上一个状态（含"没有绑定"）恢复；
  · 上下文里为空的字段回落全局 STATE（部分字段的上下文也能用）；
  · shell 工具取 cwd 走上下文（这是"跑错目录"的直接修复点）。

运行：python tests/turn_context_test.py
"""
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import state as S  # noqa: E402
from xlly_harness import turn_context as TC  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    old = dict(S.STATE)

    print("[T1] 没有绑定上下文：读写落回全局 STATE（老路径不变）")
    TC.set("cwd", "/legacy/dir")
    check("set 写到 STATE", S.STATE.get("cwd") == "/legacy/dir", S.STATE.get("cwd"))
    check("get 读的是 STATE", TC.get("cwd") == "/legacy/dir")
    check("active() 为 False", TC.active() is False)

    print("\n[T2] 绑定上下文后：读写只在本回合，不污染 STATE")
    with TC.bind(TC.new(turn_id="t1", session="s1", workspace="w1",
                        cwd="/turn/dir")):
        check("active() 为 True", TC.active() is True)
        check("get 读到本回合 cwd", TC.get("cwd") == "/turn/dir", TC.get("cwd"))
        TC.set("cwd", "/turn/dir2")
        check("set 写进本回合", TC.get("cwd") == "/turn/dir2")
        check("STATE 没被改写", S.STATE.get("cwd") == "/legacy/dir",
              S.STATE.get("cwd"))
        check("snapshot 反映本回合", TC.snapshot().get("session") == "s1",
              TC.snapshot())
    check("退出后看不到本回合的值", TC.get("cwd") == "/legacy/dir")
    check("退出后 active=False", TC.active() is False)

    print("\n[T3] 绑定内改 STATE 其它键仍然生效（只隔离回合级字段）")
    with TC.bind(TC.new(turn_id="t2")):
        TC.set("model", "m-test")
        check("非回合级字段写全局 STATE",
              S.STATE.get("model") == "m-test", S.STATE.get("model"))
    S.STATE["model"] = old.get("model")

    print("\n[T4] 空字段回落全局 STATE（部分字段的上下文也能用）")
    S.STATE["workspace"] = "global-ws"
    with TC.bind(TC.new(turn_id="t3", cwd="/only/cwd")):
        check("本回合有值的读本回合", TC.get("cwd") == "/only/cwd")
        check("本回合为空的回落 STATE",
              TC.get("workspace") == "global-ws", TC.get("workspace"))
    S.STATE["workspace"] = old.get("workspace", "")

    print("\n[T5] 两个线程并发：各看各的，互不污染")
    barrier = threading.Barrier(2)
    seen = {}

    def worker(name, cwd):
        with TC.bind(TC.new(turn_id=name, session="s-" + name, cwd=cwd)):
            barrier.wait(timeout=5)          # 保证两回合确实重叠
            time.sleep(0.05)
            seen[name] = (TC.get("cwd"), TC.get("session"),
                          os.path.isdir(cwd))

    t1 = threading.Thread(target=worker, args=("A", ROOT))
    t2 = threading.Thread(target=worker, args=("B", os.getcwd()))
    t1.start(); t2.start(); t1.join(timeout=10); t2.join(timeout=10)
    check("A 回合看到自己的 cwd",
          seen.get("A", ("",))[0] == ROOT, seen.get("A"))
    check("B 回合看到自己的 cwd",
          seen.get("B", ("",))[0] == os.getcwd(), seen.get("B"))
    check("两边的 session 不同",
          seen.get("A", ("", "", ""))[1] != seen.get("B", ("", "", ""))[1],
          (seen.get("A"), seen.get("B")))
    check("全局 STATE 没被任一回合改写",
          S.STATE.get("session") == old.get("session"),
          S.STATE.get("session"))

    print("\n[T6] shell 工具取 cwd 走上下文（跑错目录的修复点）")
    from xlly_harness.tools import shell as SH
    with TC.bind(TC.new(turn_id="t6", cwd=ROOT)):
        check("绑定内 shell 用本回合 cwd", SH._cwd() == ROOT, SH._cwd())
    S.STATE["cwd"] = ROOT
    check("没有绑定时 shell 仍用 STATE", SH._cwd() == ROOT, SH._cwd())

    # 收尾：恢复全局状态，避免影响同进程后续用例
    S.STATE.clear()
    S.STATE.update(old)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
