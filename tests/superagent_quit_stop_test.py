# -*- coding: utf-8 -*-
"""CLI 入口 `xlly superagent` 的退出收尾回归：q → stop → 取消剩余会话。

背景（已取证，不再重跑）
------------------------
`cmd_superagent` 的 hook 原来没有 `stop`，于是
`_join_all(stop=hook.get("stop"))` 拿到 `None`：退出大屏后仍等会话自然结束，
主线程卡在 `thread.join(--duration + 15s)` 上静默陪跑，期间继续消耗预算。
q 分支当时只写 `hook["quit"] = True`，而这个键全仓无人读取。

本测试锁死三条事实
------------------
1. `_MonitorTerminal` 的 q 分支与 `_make_quit()` 都置位 `hook["stop"]`，
   且 hook 不再含已废弃的 `quit` 键（死状态位不许复活）；
2. `_join_all` 在 stop 置位后毫秒级返回，并把剩余会话全部记为 unfinished；
3. `_drive` 在 stop 置位时不做收尾陪跑，并在 finally 里调用 `aclose()`
   —— 与 TUI 内 `/superagent` 完全同一条链路。

不启动真实终端、不跑真实模型：`SuperagentRuntime` 用假实现替换。
"""
from __future__ import annotations

import asyncio
import inspect
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> " + str(detail)))
    if not cond:
        FAILS.append(name)
    return bool(cond)


def _key(char):
    from xlly_harness.cli.tui.terminal.base import KeyEvent
    return KeyEvent(key="char", char=char)


# ── 1. 按键 → stop ────────────────────────────────────────────────

def test_monitor_keys():
    from xlly_harness.cli import superagent_cmd as SC

    hook = {"stop": threading.Event(), "approvals": [], "loop": None,
            "runtime": None}
    term = SC._MonitorTerminal(None, hook)
    got = term._handle_key(_key("q"))
    check("q 键被消费（不当作普通字符交给 monitor）", got is True, got)
    check("q 键置位 hook['stop']", hook["stop"].is_set())

    # 若代码回退成 hook["quit"]，这里会 KeyError，由 main() 记成失败项。
    hook2 = {"stop": threading.Event()}
    ev = SC._MonitorTerminal(None, hook2)._make_quit()
    check("_make_quit 返回 q 键事件", getattr(ev, "key", "") == "q", ev)
    check("_make_quit 置位 stop（会话收敛后的自动退出走同一收尾）",
          hook2["stop"].is_set())


# ── 2. _join_all：stop 置位即放弃 ─────────────────────────────────

def test_join_all_stop_midflight():
    from xlly_harness.cli import superagent_cmd as SC

    class _Mgr:
        async def join(self, sid, timeout=0.2):
            await asyncio.sleep(0.02)
            return False

    class _Runtime:
        manager = _Mgr()

    class _Plan:
        def __init__(self, i):
            self.session_id = "S-%02d" % i

    plans = [_Plan(i) for i in range(5)]
    stop = threading.Event()
    threading.Timer(0.15, stop.set).start()
    t0 = time.monotonic()
    out = asyncio.run(SC._join_all(_Runtime(), plans, 30.0, stop=stop))
    elapsed = time.monotonic() - t0
    check("stop 置位后 _join_all 立刻返回（<1s，不等 --duration=30s）",
          elapsed < 1.0, "%.3fs" % elapsed)
    check("剩余会话全部记为 unfinished",
          out == [p.session_id for p in plans], out)


# ── 3. _drive：stop 置位 → 不陪跑 + aclose ────────────────────────

def test_drive_cancels_on_stop():
    import xlly_harness.core.superagent_runtime as RT
    from xlly_harness.cli import superagent_cmd as SC

    created = []

    class _Mgr:
        async def join(self, sid, timeout=0.2):
            await asyncio.sleep(0.02)
            return False

    class _FakeRuntime:
        def __init__(self, **kw):
            self.bus = kw.get("bus")
            self.manager = _Mgr()
            self.aclosed = False
            self.submitted = []
            created.append(self)

        async def start(self):
            return None

        def attach_console(self, writer):
            return None

        def submit(self, plan):
            self.submitted.append(plan)

        def waiting_approvals(self):
            return []

        def approve(self, session_id, approved):
            return None

        def summary(self):
            return {"total": len(self.submitted), "done": 0, "failed": 0,
                    "waiting_approvals": 0, "sessions": [], "snapshot_dir": ""}

        def stats(self):
            return {"mode": "full", "tools": {"count": 0, "loaded": True}}

        async def aclose(self):
            self.aclosed = True

    class _Plan:
        def __init__(self, i):
            self.session_id = "SA-%02d" % i
            self.nodes = []
            self.max_concurrency = 1
            self.labels = {}

    old = RT.SuperagentRuntime
    old_build = SC.build_plans
    RT.SuperagentRuntime = _FakeRuntime
    # [隔离] 不调真实 build_plans：它会在 tempfile.gettempdir() 落演示文件，
    # 而本机 TEMP 可能指向仓库根，测试不该在仓库里留未跟踪产物。
    SC.build_plans = lambda n: ([_Plan(i) for i in range(int(n))], "")
    try:
        hook = {"done": threading.Event(), "ready": threading.Event(),
                "stop": threading.Event(), "loop": None, "runtime": None,
                "rc": 1, "summary": None, "approvals": [], "tui_ok": False,
                "error": "", "out_file": ""}
        hook["stop"].set()
        opts = {"sessions": 3, "auto_approve": -1.0, "duration": 30.0,
                "approval_timeout": 1.0, "snapshot_dir": tempfile.gettempdir()}
        t0 = time.monotonic()
        rc = asyncio.run(SC._drive(opts, None, hook, lambda line: None))
        elapsed = time.monotonic() - t0
    finally:
        RT.SuperagentRuntime = old
        SC.build_plans = old_build

    check("stop 置位时 _drive 不陪跑到 --duration=30s", elapsed < 3.0,
          "%.3fs" % elapsed)
    check("有未完成会话时退出码为 1", rc == 1, rc)
    check("finally 调用了 runtime.aclose()（取消 + 落快照入口）",
          bool(created) and created[-1].aclosed,
          [getattr(r, "aclosed", None) for r in created])
    check("summary 记录了 unfinished",
          bool((hook.get("summary") or {}).get("unfinished")),
          hook.get("summary"))


# ── 4. 入口 hook 结构（不真跑整轮）────────────────────────────────

def test_cli_hook_wiring():
    from xlly_harness.cli import superagent_cmd as SC

    src = inspect.getsource(SC.cmd_superagent)
    check("cmd_superagent 的 hook 带 stop Event",
          '"stop": threading.Event()' in src, src[:400])
    check("cmd_superagent 不再写已废弃的 quit 键", '"quit"' not in src)
    check("大屏退出路径统一置位 stop（finally 收口）",
          'hook["stop"].set()' in src)


def main():
    print("== superagent CLI 退出收尾（q → stop → aclose）==")
    for fn in (test_monitor_keys, test_join_all_stop_midflight,
               test_drive_cancels_on_stop, test_cli_hook_wiring):
        try:
            fn()
        except Exception:
            traceback.print_exc()
            FAILS.append(fn.__name__ + "（异常）")
    print("\n%s（失败 %d 项）" % ("全部通过" if not FAILS else "存在失败",
                                 len(FAILS)))
    if FAILS:
        print("失败项：" + ", ".join(FAILS))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
