#!/usr/bin/env python3
"""验证 P1 拆分的语义正确性：_run_turn 每轮的重置必须落到 repl 模块上。

背景：搬运脚本最初只替换「读取」形态的名字（ast.Load），漏掉了
`_TOOL_START = {}` 这种纯赋值（ast.Store）。结果这些重置只改了
session_loop 模块内的局部变量，repl 模块的全局纹丝不动 ——
turn_render 里读到的永远是上一轮的值。lint 报了 10 处
"assigned to but never used" 才发现。

本脚本用假 client 真跑一次 _run_turn，断言重置生效。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.state import STATE
import xlly_harness.cli.repl as r
import xlly_harness.cli.session_loop as sl


class FakeClient:
    def chat(self, text, session=None, goal_auto=False):
        return {"ok": True, "turn_id": "verify-t1"}

    def stream(self, turn_id, timeout=600, poll_interval=0.2, on_idle=None):
        yield "content", {"text": "验证用回复"}
        yield "end", {"turn_id": turn_id, "status": "ok"}

    def steer(self, tid, text):
        return {"ok": True}

    def answer(self, tid, text):
        return {"ok": True}

    def interrupt(self, tid):
        return {"ok": True}


def main():
    tmp_session = "p1_verify_tmp"
    old_session = STATE.get("session")
    STATE["session"] = tmp_session
    fails = []

    # 先把状态弄脏，模拟"上一轮跑完的残留"
    r._TOOL_START = {"stale_tool": 123.0}
    r._TOOL_TOTAL = 99
    r._TOOL_DONE = 98
    r._MD_BUF = "上一轮的残留文本"
    r._RICH_STATE = {"streaming": True, "content_started": True}
    r._TURN_META = {"steps": 7}

    try:
        sl._run_turn(FakeClient(), "验证一轮")
    except Exception as e:
        import traceback
        traceback.print_exc()
        fails.append("_run_turn 抛异常：%s" % e)
    finally:
        STATE["session"] = old_session

    # 断言：重置必须体现在 repl 模块上
    checks = [
        ("_TOOL_START", r._TOOL_START, {}),
        ("_TOOL_TOTAL", r._TOOL_TOTAL, 0),
        ("_TOOL_DONE", r._TOOL_DONE, 0),
        ("_MD_BUF", r._MD_BUF, ""),
    ]
    for name, got, want in checks:
        # 回合跑完后计数会被事件推进，所以只断言「不是上一轮的残留」
        if name == "_TOOL_START":
            ok = "stale_tool" not in got
        elif name == "_MD_BUF":
            ok = got != "上一轮的残留文本"
        else:
            ok = got != 99 and got != 98
        print("  %-16s 现在=%r  %s" % (name, got, "[ok]" if ok else "[!!] 仍是旧值"))
        if not ok:
            fails.append(name)

    # RichState 必须被重置成带 streaming 键的新 dict（不是残留那个）
    if r._RICH_STATE.get("content_started") and r._RICH_STATE.get("streaming"):
        fails.append("_RICH_STATE")
        print("  _RICH_STATE      现在=%r  [!!] 未被重置" % (r._RICH_STATE,))
    else:
        print("  _RICH_STATE      现在=%r  [ok]" % (r._RICH_STATE,))

    # 清理临时会话文件
    for p in (
        os.path.join(os.path.expanduser("~"), ".xlly_harness", "sessions",
                     "default", tmp_session + ".json"),
        os.path.join(os.path.expanduser("~"), ".xlly_harness", "sessions",
                     tmp_session + ".json"),
    ):
        if os.path.exists(p):
            os.remove(p)
            print("  [清理] 已删除临时会话文件 %s" % os.path.basename(p))

    print()
    if fails:
        print("结果：失败 %d 项 -> %s" % (len(fails), ", ".join(fails)))
        return 1
    print("结果：全部通过——每轮重置确实落在 repl 模块上")
    return 0


if __name__ == "__main__":
    sys.exit(main())
