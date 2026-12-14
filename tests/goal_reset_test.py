# -*- coding: utf-8 -*-
"""`/goal reset`：丢弃当前目标（不删证据、引擎在跑时拒绝、可重复调用）。

为什么（2026-10-20）：
  `/team` 早就有了 reset（当初的痛点：跑歪的进度只能手动删文件，否则 resume 会接着它跑）。
  `/goal` 是主模式，却一直没有 —— 选错目标后只能去删 `goal_state.json`。

这里钉住五条语义（都是"不许假装"的边界）：
  1. 没有目标 -> 明说没有，且**不创建**状态文件；
  2. 有 armed 目标 -> `armed` 置假、`resumable` 变假、落 `goal_reset` 历史、目标文本保留；
     账本/runlog 文件**一个都不删**（丢弃目标 ≠ 抹掉证据）；
  3. 引擎在跑（锁被占）-> **拒绝**，状态原样不动；释放后才能丢弃；
  4. 再丢一次 -> 明说"已经丢弃过了"，不重复记历史；
  5. 老的拆步链残留（有 goal、没有 selfdrive 段）也能丢弃。
"""
import atexit
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_reset_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _arm_goal(text="要被丢弃的目标"):
    from xlly_harness.goal_mode import engine as ge

    def turn(_p):
        return ("推进。\n下一步：继续。", {"content_chars": 5, "tools": 0,
                                         "stop": "ok", "tokens": 100,
                                         "usage_source": "provider"})
    return ge.run_selfdrive(text, turn, max_rounds=1)


def main():
    from xlly_harness import config
    from xlly_harness.goal_mode import engine as ge, state as gs, ledger as L
    from xlly_harness.agents import engine_lock as lk
    from xlly_harness.cli import slash_commands as SC

    sp = os.path.join(config.ROOT_DIR, "goal_state.json")

    print("=" * 62)
    print("/goal reset：丢弃目标但不删证据")
    print("=" * 62)

    print()
    print("1. 没有目标时：明说没有，不创建状态文件")
    for f in (sp,):
        try:
            os.unlink(f)
        except OSError:
            pass
    txt = SC._goal_reset("")
    check("提示没有可丢弃的目标", "没有可丢弃" in txt, txt[:120])
    check("没有凭空创建状态文件", not os.path.isfile(sp), sp)

    print()
    print("2. 有 armed 目标：丢弃生效，但证据文件都在")
    res = _arm_goal()
    rid = str((res or {}).get("run_id") or "")
    st = gs.load_state() or {}
    check("前置：armed 为真", gs.selfdrive_armed(st) is True, gs.selfdrive_armed(st))
    check("前置：可续跑", ge.selfdrive_resumable() is True)
    led_p = L.run_path(rid) if rid else ""
    steps_p = L.steps_path(rid) if rid else ""
    had_ledger = bool(led_p and os.path.isfile(led_p))
    txt = SC._goal_reset("")
    st2 = gs.load_state() or {}
    check("reset 成功", "[ok] 已丢弃目标" in txt, txt[:160])
    check("armed 变假", gs.selfdrive_armed(st2) is False, gs.selfdrive_armed(st2))
    check("不再可续跑", ge.selfdrive_resumable() is False)
    check("目标文本保留（没被抹掉）", "要被丢弃的目标" in str(st2.get("goal") or ""),
          st2.get("goal"))
    check("状态不是 COMPLETED", str(st2.get("state")) != "GOAL_COMPLETED", st2.get("state"))
    hist = [str((h or {}).get("action") or "") for h in (st2.get("history") or [])]
    check("历史里记了 goal_reset", "goal_reset" in hist, hist[-4:])
    check("reason 说明是用户丢弃", "丢弃" in str(st2.get("reason") or ""),
          st2.get("reason"))
    check("账本文件仍在（不删证据）",
          had_ledger and os.path.isfile(led_p) and os.path.isfile(steps_p), led_p)

    print()
    print("3. 再丢一次：明说已丢弃过，不重复记历史")
    n_hist = len(st2.get("history") or [])
    txt = SC._goal_reset("")
    st3 = gs.load_state() or {}
    check("提示已经丢弃过", "已经丢弃过" in txt, txt[:140])
    check("历史条数没变", len(st3.get("history") or []) == n_hist,
          (len(st3.get("history") or []), n_hist))

    print()
    print("4. 引擎在跑（锁被占）时：拒绝，状态原样")
    _arm_goal("正在跑的目标")
    ok, info = lk.acquire("goal")
    check("前置：测试自己拿到了锁", ok is True, info)
    try:
        before = gs.selfdrive_armed(gs.load_state() or {})
        txt = SC._goal_reset("")
        check("拒绝并提示先 stop", "不能丢弃" in txt and "/goal stop" in txt, txt[:200])
        after = gs.selfdrive_armed(gs.load_state() or {})
        check("状态没被改（仍 armed）", before is True and after is True, (before, after))
    finally:
        lk.release(str((info or {}).get("token") or ""))
    txt = SC._goal_reset("")
    check("释放后能丢弃", "[ok] 已丢弃目标" in txt, txt[:160])

    print()
    print("5. 老拆步链残留（有 goal、没有 selfdrive 段）也能丢弃")
    from xlly_harness.goal_mode.state import atomic_write_json
    atomic_write_json(sp, {"goal_id": "T-OLD", "goal": "老链目标",
                           "state": "GOAL_PAUSED", "steps": [{"id": 1}]}, indent=1)
    txt = SC._goal_reset("")
    st5 = gs.load_state() or {}
    check("老链目标也能丢弃", "[ok] 已丢弃目标" in txt, txt[:160])
    check("老链 goal_id 保留", str(st5.get("goal_id")) == "T-OLD", st5.get("goal_id"))

    print()
    print("6. 入口：CLI 分发与用法帮助")
    # [2026-11-10 拆分] 扫描 slash_commands.py + cli/slash/*.py 并集，断言不变
    _cli = os.path.join(ROOT, "xlly_harness", "cli")
    _parts = [open(os.path.join(_cli, "slash_commands.py"), encoding="utf-8").read()]
    _sd = os.path.join(_cli, "slash")
    if os.path.isdir(_sd):
        for _fn in sorted(os.listdir(_sd)):
            if _fn.endswith(".py"):
                _parts.append(open(os.path.join(_sd, _fn), encoding="utf-8").read())
    src = "\n".join(_parts)
    check("分发了 reset", '"reset"' in src)
    check("用法帮助提到 reset", "/goal reset" in src)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("/goal reset 测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
