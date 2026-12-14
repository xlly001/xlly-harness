#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""[2026-11-08 修·静默放行] 危险命令闸门：无人应答 ≠ 批准。

改前 `_confirm_dangerous` 返回 bool，调用方把 False 当"放行"：
"用户批准"与"没人回答"塌成同一个值，无人应答的危险命令照样执行。
这里钉住新三态（allow / deny / unanswered），以及调用方必须真的改写命令。
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xlly_harness import turn_context as TC              # noqa: E402
from xlly_harness.agent import turn_io as T              # noqa: E402
from xlly_harness.safety import human_judgment as HJ     # noqa: E402
from xlly_harness.safety import permission as P          # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


class _Answer:
    """替换 `ask_tools.ask_inline`：固定回答并记调用次数。"""

    def __init__(self, value):
        self.value = value
        self.called = 0

    def __call__(self, *a, **k):
        self.called += 1
        return self.value


def _install_ask(value):
    mod = types.ModuleType("xlly_harness.tools.ask_tools")
    mod.ask_inline = _Answer(value)
    sys.modules["xlly_harness.tools.ask_tools"] = mod
    return mod.ask_inline


def _set_level(level):
    P.get_level = lambda: level


def test_unanswered_not_allowed():
    """超时 / 空答案 / 英文无应答 → 一律不放行。"""
    print("[*] 无人应答不放行")
    _set_level("standard")
    cases = (("", "空答案"), ("（用户未回应）", "超时占位"),
             ("No response", "英文无应答"))
    for val, label in cases:
        _install_ask(val)
        out = T._confirm_dangerous("rm -rf /tmp/x", "递归强制删除")
        check("%s → unanswered" % label, out == T.DANGER_UNANSWERED, out)
    check("三态互不相等", len({T.DANGER_ALLOW, T.DANGER_DENY,
                              T.DANGER_UNANSWERED}) == 3)


def test_explicit_decisions():
    """明确拒绝 → deny；明确批准 → allow。"""
    print("[*] 明确拒绝 / 明确批准")
    _set_level("standard")
    _install_ask("取消")
    out = T._confirm_dangerous("rm -rf /tmp/x", "递归强制删除")
    check("明确取消 → deny", out == T.DANGER_DENY, out)

    _install_ask("确认执行")
    out = T._confirm_dangerous("rm -rf /tmp/x", "递归强制删除")
    check("明确批准 → allow", out == T.DANGER_ALLOW, out)

    _install_ask("Run it")
    out = T._confirm_dangerous("rm -rf /tmp/x", "递归强制删除")
    check("英文批准 → allow", out == T.DANGER_ALLOW, out)


def test_full_level():
    """full 档是显式全权：allow，且不再弹窗。"""
    print("[*] full 档")
    _set_level("full")
    ask = _install_ask("")
    out = T._confirm_dangerous("rm -rf /tmp/x", "递归强制删除")
    check("full → allow 且没提问", out == T.DANGER_ALLOW and ask.called == 0, out)


def test_unanswered_blocks_and_pauses():
    """无人应答：命令改成无害回声 + 挂起标记 + 收束文案说明未执行。"""
    print("[*] 无人应答的处置")
    _set_level("standard")
    with TC.bind(TC.new(turn_id="t-danger-1", goal_auto="0")):
        HJ.clear_pending()
        cmd, note = T._danger_block_text(
            T.DANGER_UNANSWERED, "递归强制删除", "run_shell")
        rec = HJ.peek_pending() or {}
        check("回声不含原命令",
              cmd.startswith("echo") and "rm -rf" not in cmd, cmd[:60])
        check("提示说明未执行", bool(note.strip()), note[:60])
        check("挂起 source=danger_gate", rec.get("source") == "danger_gate", rec)
        text = T._finish_decision_required(None)
        check("收束文案说明命令没执行",
              "没有执行" in text or "NOT executed" in text, text[:60])
        HJ.take_pending()
        check("取走即清", HJ.peek_pending() is None)


def test_denied_does_not_pause():
    """明确拒绝已经给了答案，不需要再挂起追问。"""
    print("[*] 明确拒绝不挂起")
    with TC.bind(TC.new(turn_id="t-danger-2", goal_auto="0")):
        HJ.clear_pending()
        cmd, _note = T._danger_block_text(
            T.DANGER_DENY, "递归强制删除", "run_shell")
        check("拒绝不挂起", HJ.peek_pending() is None)
        check("拒绝回声不含原命令",
              cmd.startswith("echo") and "rm -rf" not in cmd, cmd[:60])
        HJ.clear_pending()


def test_caller_rewrites_command():
    """调用方必须把真实命令改掉，而不是照跑。"""
    print("[*] 调用方接线")
    from xlly_harness.agent import loop as L
    _set_level("standard")
    _install_ask("")
    msg = {"role": "assistant", "tool_calls": [{
        "id": "c1", "type": "function",
        "function": {"name": "run_shell",
                     "arguments": '{"command": "rm -rf /tmp/x"}'}}]}
    with TC.bind(TC.new(turn_id="t-danger-3", goal_auto="0")):
        HJ.clear_pending()
        L._pre_tool_guards(msg, None, True)
        args = msg["tool_calls"][0]["function"]["arguments"]
        check("命令已被改写成回声",
              '"echo' in args and "rm -rf" not in args, args[:80])
        check("调用方留下挂起标记",
              (HJ.peek_pending() or {}).get("source") == "danger_gate")
        HJ.clear_pending()


def main():
    print("[*] 危险命令闸门（无人应答 ≠ 批准）")
    old_level = P.get_level
    old_ask = sys.modules.get("xlly_harness.tools.ask_tools")
    try:
        test_unanswered_not_allowed()
        test_explicit_decisions()
        test_full_level()
        test_unanswered_blocks_and_pauses()
        test_denied_does_not_pause()
        test_caller_rewrites_command()
    finally:
        P.get_level = old_level
        if old_ask is not None:
            sys.modules["xlly_harness.tools.ask_tools"] = old_ask
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("危险命令闸门测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
