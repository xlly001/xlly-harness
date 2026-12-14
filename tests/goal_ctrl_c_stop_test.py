# -*- coding: utf-8 -*-
"""Ctrl+C 必须真的停住自续目标（手机实测：按了 Ctrl+C 目标还在跑）。

为什么（2026-10-18 手机实测）：
  用户在 `/goal` 自续途中按 Ctrl+C，界面打印了「[!!] 已中断」，但紧接着
  「[目标 2] 第 2 轮 → 运行中…」——目标继续跑。根因：`session_loop._run_turn` 的
  KeyboardInterrupt 分支只调 `client.interrupt()` 并**正常返回**，meta 里没有 stop，
  引擎以为这一轮正常结束，于是发下一轮。引擎侧其实早就认 `meta.stop == "interrupted"`
  （`_run_selfdrive_impl` 的 _STOP_BAD），是 CLI 这一侧没说。

修法：中断时把本轮 meta 标成 `stop="interrupted"`（`_mark_turn_interrupted`）。

本用例钉三层：
  1. CLI 侧：中断标记函数写进 `_TURN_META`，且 `_turn_usage_meta` 能把它透出来；
  2. 引擎侧：turn 返回 stop=interrupted -> 只跑 1 轮、落 PAUSED、reason 提"中断"、
     目标仍可续跑（armed 不变）；
  3. 对照：正常 stop=ok 的回合，自续会继续跑满轮数（说明没有把循环误杀）。
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_ctrlc_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


class _FakeRpl(object):
    """模拟 repl 模块对象：只需要 _TURN_META / _LAST_USAGE / _LAST_REPLY。"""

    def __init__(self):
        self._TURN_META = {"content_chars": 0, "tools": 0}
        self._LAST_USAGE = {}
        self._LAST_REPLY = {"text": "", "ts": ""}


def main():
    from xlly_harness.cli import session_loop as SL
    from xlly_harness.cli.slash_commands import _turn_usage_meta
    from xlly_harness.goal_mode import engine as ge, state as gs

    print("=" * 62)
    print("Ctrl+C：中断必须传到自续引擎（不许继续跑）")
    print("=" * 62)

    print()
    print("1. CLI 侧：中断标记 + 透出")
    fake = _FakeRpl()
    ok = SL._mark_turn_interrupted(fake)
    check("标记函数返回 True", ok is True)
    check("_TURN_META.stop 被写成 interrupted",
          fake._TURN_META.get("stop") == "interrupted", fake._TURN_META)
    meta = _turn_usage_meta(fake)
    check("_turn_usage_meta 透出 stop", meta.get("stop") == "interrupted", meta)

    print()
    print("2. 引擎侧：turn 返回 stop=interrupted -> 只跑 1 轮并落 PAUSED")

    _calls = {"n": 0}

    def turn_interrupted(_prompt):
        _calls["n"] += 1
        return ("", {"stop": "interrupted", "content_chars": 0, "tools": 0,
                     "tokens": 1234, "usage_source": "provider"})

    res = ge.run_selfdrive("测试 Ctrl+C 停止", turn_interrupted, max_rounds=5)
    st = gs.load_state() or {}
    check("结果 status=paused", str((res or {}).get("status")) == "paused", res)
    # 中断的那一轮不算"完成轮"（rounds 可为 0），真正的判据是**回合只被调用了一次**
    check("turn 只被调用 1 次（没有继续发下一轮）", _calls["n"] == 1, _calls["n"])
    check("rounds 未超过 1", int((res or {}).get("rounds") or 0) <= 1,
          (res or {}).get("rounds"))
    check("state=GOAL_PAUSED", str(st.get("state")) == "GOAL_PAUSED", st.get("state"))
    check("reason 提到中断", "中断" in str(st.get("reason") or ""), st.get("reason"))
    check("目标仍可续跑（armed 保持）", gs.selfdrive_armed(st) is True,
          gs.selfdrive_armed(st))

    print()
    print("3. 对照：正常回合仍然跑满轮数（没有误杀自续）")

    def turn_ok(_prompt):
        return ("推进完成。\n下一步：继续。",
                {"stop": "ok", "content_chars": 12, "tools": 0,
                 "tokens": 1000, "usage_source": "provider"})

    res2 = ge.run_selfdrive("测试正常续跑", turn_ok, max_rounds=2)
    check("跑满 2 轮", int((res2 or {}).get("rounds") or 0) == 2,
          (res2 or {}).get("rounds"))
    check("仍落 paused（轮数用尽）", str((res2 or {}).get("status")) == "paused", res2)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("Ctrl+C 停止测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
