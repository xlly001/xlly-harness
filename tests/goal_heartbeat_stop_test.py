# -*- coding: utf-8 -*-
"""心跳不许在"已经停了"之后继续喷：手机 /goal 卡死 3 分钟的根因回归。

为什么会这样（2026-10-18 手机实测）：
  老拆步链的单步闸/熔断是在引擎 `_ev()` 里 `raise CircuitBreak(...)` 触发的，
  **发生在 `on_event(kind, step)` 之前** —— 于是 CLI 永远收不到 `step_failed` /
  `step_done` 事件，`_beat_stop()` 不会被调用，心跳线程继续每 15 秒打印
  「运行中 Ns｜本步 137.2k…」直到进程退出。用户看到的正是"暂停后还卡了三分钟"。

修法（双保险）：
  1. 心跳线程自己看盘上状态：不是运行中（PAUSED/COMPLETED/FAILED）就 return；
  2. 每条调用路径 `finally: _beat_stop()`（CircuitBreak 也能停）。

本用例钉住：纯函数的判定真值表、`_beat_stop()` 幂等、非 TTY 不启动线程、
以及源码里"调用点都有 finally 收心跳"。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def main():
    from xlly_harness.cli import slash_commands as SC

    print("=" * 62)
    print("心跳：状态停了就必须停（手机 /goal 卡死根因）")
    print("=" * 62)

    print()
    print("1. 判定真值表")
    for running in ("GOAL_IN_PROGRESS", "GOAL_VERIFYING", "", "GOAL_PAUSED "):
        if running == "GOAL_PAUSED ":
            continue
        check("运行中继续：%r" % running, SC._beat_should_continue(running) is True,
              running)
    for stopped in ("GOAL_PAUSED", "GOAL_COMPLETED", "GOAL_FAILED"):
        check("已停不再喷：%r" % stopped,
              SC._beat_should_continue(stopped) is False, stopped)

    print()
    print("2. _beat_stop() 幂等（重复/未启动都安全）")
    try:
        for _ in range(3):
            SC._beat_stop()
        ok = True
    except Exception as e:                                       # noqa: BLE001
        ok, err = False, "%s: %s" % (type(e).__name__, e)
    check("连续 _beat_stop 不抛", ok, "" if ok else err)

    print()
    print("3. 非 TTY（测试/管道）不启动线程")
    # 测试环境 stdout 通常被重定向 -> not isatty -> _beat_start 直接返回
    SC._beat_start("测试心跳")
    th = (SC._BEAT or {}).get("th")
    import sys as _sys
    if not _sys.stdout.isatty():
        check("非 TTY 下没有线程", th is None, th)
    else:
        check("TTY 下线程启动（本用例不校验）", True)
    SC._beat_stop()

    print()
    print("4. 源码：每个 on_event=_goal_progress() 调用点都有 finally 收心跳")
    # [2026-11-10 拆分] 目标代码迁到 cli/slash/goal_run.py 等子模块；
    # 扫描范围扩到 slash_commands.py + cli/slash/*.py 的并集，断言强度不变。
    _cli = os.path.join(ROOT, "xlly_harness", "cli")
    _parts = []
    with open(os.path.join(_cli, "slash_commands.py"), encoding="utf-8") as f:
        _parts.append(f.read())
    _sd = os.path.join(_cli, "slash")
    if os.path.isdir(_sd):
        for _fn in sorted(os.listdir(_sd)):
            if _fn.endswith(".py"):
                with open(os.path.join(_sd, _fn), encoding="utf-8") as f:
                    _parts.append(f.read())
    src = "\n".join(_parts)
    calls = src.count("on_event=_goal_progress()")
    finally_stops = src.count("finally:")
    check("至少 3 个调用点", calls >= 3, calls)
    check("finally 数量覆盖调用点", finally_stops >= calls, (finally_stops, calls))
    # 自续路径（_goal_selfdrive）也要有
    seg = src.split("def _goal_selfdrive", 1)[-1][:4000]
    check("自续路径里也有 _beat_stop", "_beat_stop()" in seg,
          "自续入口缺 _beat_stop")

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("心跳停止测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
