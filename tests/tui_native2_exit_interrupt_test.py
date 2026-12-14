# -*- coding: utf-8 -*-
"""legacy TUI 退出即中断回归（关掉窗口后服务端还在烧 token）。

[2026-11-08 修·P0]
  `cli/tui_native2.py` 用 `POST /v1/chat` 起真实回合，回合线程是 daemon，
  主进程退出直接被带走，全文没有任何 interrupt 调用 —— 界面关了，服务端
  还在跑完那一轮。本用例钉住三件事：

    1. 退出路径真的把停止信号送到服务端，且复用既有
       `POST /v1/chat/interrupt`（不另造协议）；
    2. 正常跑完一轮后，取消通道调用计数为 **0**（不得乱发取消）；
    3. 同一回合重复退出（输入线程 + main 的 finally）只发一次取消。

运行：python tests/tui_native2_exit_interrupt_test.py
"""
from __future__ import annotations

import ast
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

# 独立数据根：不碰真实 data/（项目硬约束）。强制赋值，避免继承外部环境。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tui2-exit-")

from _testpath import ROOT as _R  # noqa: E402,F401
from xlly_harness.cli import tui_native2 as T   # noqa: E402

FAILS = []
CALLS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _fake_req(method, path, payload=None, timeout=30):
    """替掉真实 HTTP：记录调用，按路径返回固定结果。"""
    CALLS.append((method, path, payload))
    if method == "POST" and path == "/v1/chat":
        return {"turn_id": "t-normal"}
    if method == "GET" and path.startswith("/v1/chat/poll/"):
        return {"events": [], "seq": 0, "done": True}
    if method == "POST" and path == "/v1/chat/interrupt":
        return {"ok": True}
    return {}


def _interrupts():
    return [c for c in CALLS if c[1] == "/v1/chat/interrupt"]


def main():
    T._req = _fake_req

    print("=== A) 正常跑完一轮：取消计数必须为 0 ===")
    T._CANCEL_CALLS = 0
    with T.ST.lock:
        T.ST.turns.clear()
    T.ST.quit = False
    T._turn_worker("hello")
    check("回合跑完（completed）",
          T.ST.task.endswith("(completed)"), T.ST.task)
    check("正常结束不发取消", not _interrupts(), _interrupts())
    check("取消通道调用计数 = 0", T._CANCEL_CALLS == 0, T._CANCEL_CALLS)
    check("回合已摘除登记（退出不会误取消）", not T.ST.turns, T.ST.turns)

    print()
    print("=== B) 有回合在跑时退出：走已有 /v1/chat/interrupt ===")
    CALLS.clear()
    with T.ST.lock:
        T.ST.turns.add("t-exit")
    sent = T._abort_turns()
    check("发出 1 次停止信号", sent == 1 and len(_interrupts()) == 1,
          _interrupts())
    check("复用既有取消通道", _interrupts()[0][0] == "POST"
          and _interrupts()[0][1] == "/v1/chat/interrupt", _interrupts()[0][:2])
    check("携带正确 turn_id", _interrupts()[0][2] == {"turn_id": "t-exit"},
          _interrupts()[0][2])
    check("取消计数 = 1", T._CANCEL_CALLS == 1, T._CANCEL_CALLS)

    print()
    print("=== C) 重复退出：同一回合不重复发取消 ===")
    sent2 = T._abort_turns()
    check("第二次退出不再发", sent2 == 0 and len(_interrupts()) == 1,
          _interrupts())
    check("取消计数仍为 1", T._CANCEL_CALLS == 1, T._CANCEL_CALLS)

    print()
    print("=== D) 竞态：回合刚起来就退出，也要补发一次 ===")
    CALLS.clear()
    with T.ST.lock:
        T.ST.turns.clear()
    T.ST.quit = True                    # main 的 finally 已经跑过的等价现场
    T._turn_worker("late")
    check("回合起来后发现已退出 -> 补发取消", len(_interrupts()) == 1,
          _interrupts())
    check("补发的是这个回合", _interrupts()
          and _interrupts()[0][2] == {"turn_id": "t-normal"},
          _interrupts()[0][2] if _interrupts() else None)
    T.ST.quit = False

    print()
    print("=== E) 接线：main 的 finally 必须走 _abort_turns ===")
    src = open(T.__file__, encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next((n for n in tree.body
               if isinstance(n, ast.FunctionDef) and n.name == "main"), None)
    check("找到 main()", fn is not None)
    finals = []
    if fn is not None:
        for n in ast.walk(fn):
            if isinstance(n, ast.Try):
                finals.extend(n.finalbody)
    called = {c.func.id for blk in finals for c in ast.walk(blk)
              if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    check("finally 里调用 _abort_turns", "_abort_turns" in called, sorted(called))

    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("legacy TUI 退出即中断测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
