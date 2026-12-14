# -*- coding: utf-8 -*-
"""二次确认闸门测试（0.28 新增）。

验收点（对应需求「所有新增高危操作必须二次 Y/N 确认」）：
  1. 无交互通道 -> 拒绝（fail-closed），不能静默放行
  2. 第一道拒绝 -> 拒绝
  3. 第一道批准、第二道取消 -> 拒绝（必须真的问两次）
  4. 两道都批准 -> 放行
  5. [safety] double_confirm=false 时只问一次（仍是一次真确认）
  6. 非高危操作不触发闸门
  7. 确认框里的参数必须打码（盘上有明文 key）
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401  （统一仓库根定位，副作用是设置 sys.path）

from xlly_harness import config as C                          # noqa: E402
from xlly_harness.safety import double_confirm as DC          # noqa: E402

fails = []


def check(name, got, want):
    ok = (got == want)
    print(("[ok] " if ok else "[!!] ") + f"{name}  got={got!r} want={want!r}")
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print(("[ok] " if cond else "[!!] ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        fails.append(name)


class Scripted:
    """把 DC._ask 换成脚本化的假通道，并记录被问过的问句。"""

    def __init__(self, answers):
        self.answers = list(answers)
        self.asked = []

    def __call__(self, question, options, timeout):
        self.asked.append(question)
        if self.answers:
            return self.answers.pop(0)
        return "no_channel", None


def with_script(answers, fn):
    old = DC._ask
    s = Scripted(answers)
    DC._ask = s
    try:
        return fn(s)
    finally:
        DC._ask = old


ARGS = {"command": "rm -rf *"}

print("=== 1) 无交互通道 -> 拒绝（fail-closed）===")
ok, msg = with_script([("no_channel", None)],
                      lambda s: DC.require("run_shell", ARGS, reason="批量删除"))
check("无通道时 ok", ok, False)
check_true("提示说明原因", "无人值守" in msg or "默认拒绝" in msg, msg)

print("=== 2) 第一道拒绝 -> 拒绝 ===")
ok, msg = with_script([("ok", "拒绝")],
                      lambda s: DC.require("run_shell", ARGS, reason="批量删除"))
check("第一道拒绝后 ok", ok, False)
check_true("提示说明第一道拒绝", "第一道" in msg, msg)
_n = with_script([("ok", "拒绝")],
                 lambda s: (DC.require("run_shell", ARGS, reason="x"), len(s.asked))[1])
check("第一道拒绝时只问一次", _n, 1)

print("=== 3) 两道都批准才放行 ===")
ok, msg = with_script([("ok", "批准"), ("ok", "确认执行")],
                      lambda s: DC.require("run_shell", ARGS, reason="批量删除"))
check("两道批准后 ok", ok, True)
check_true("确实问了两次", "二次确认" in msg, msg)

print("=== 4) 第一道批准但第二道取消 -> 拒绝（关键：不是一次就够）===")
ok, msg = with_script([("ok", "批准"), ("ok", "取消")],
                      lambda s: DC.require("run_shell", ARGS, reason="批量删除"))
check("第二道取消后 ok", ok, False)
check_true("提示第二道取消", "第二道" in msg, msg)

print("=== 5) 第二道超时 -> 拒绝 ===")
ok, msg = with_script([("ok", "批准"), ("timeout", None)],
                      lambda s: DC.require("run_shell", ARGS, reason="批量删除"))
check("第二道超时后 ok", ok, False)

print("=== 6) double_confirm=false 时只问一次 ===")
_old_dbl = C.SAFETY_DOUBLE_CONFIRM
C.SAFETY_DOUBLE_CONFIRM = False
try:
    ok, msg = with_script([("ok", "批准")],
                          lambda s: DC.require("run_shell", ARGS, reason="批量删除"))
    check("单道模式下批准即放行", ok, True)
    check_true("提示为单道", "单道" in msg, msg)
    # 单道模式下仍然不能被静默放行：没人回答就是拒绝
    ok2, _ = with_script([("no_channel", None)],
                         lambda s: DC.require("run_shell", ARGS, reason="批量删除"))
    check("单道模式下无通道仍拒绝", ok2, False)
finally:
    C.SAFETY_DOUBLE_CONFIRM = _old_dbl

print("=== 7) 非高危不触发闸门 ===")
check("ls 不是高危", DC.is_high_risk("run_shell", {"command": "ls -la"}), False)
ok, msg = with_script([], lambda s: DC.require_if_high_risk(
    "run_shell", {"command": "ls -la"}))
check("非高危直接放行", ok, True)
check("非高危不问", with_script([], lambda s: (DC.require_if_high_risk(
    "run_shell", {"command": "ls -la"}), len(s.asked))[1]), 0)
check("nmap 是高危", DC.is_high_risk("run_shell", {"command": "nmap 10.0.0.1"}), True)

print("=== 8) 确认框参数打码 ===")
leaky = {"command": "curl -H 'Authorization: Bearer sk-abcdef123456' http://x",
         "api_key": "sk-deadbeef9999"}
captured = {}


def _cap(question, options, timeout):
    captured["q"] = question
    return "拒绝", None


old_ask = DC._ask
DC._ask = _cap
try:
    # 注意：DC._ask 的返回顺序是 (state, answer)，这里故意给反了也只为抓问句
    DC.require("run_shell", leaky, reason="穿透")
finally:
    DC._ask = old_ask
q = captured.get("q", "")
check_true("问句里不含明文 sk- key", "sk-abcdef123456" not in q and "sk-deadbeef9999" not in q,
           q.replace("\n", " | ")[:160])
check_true("问句里含打码占位", "***" in q)

if fails:
    print(f"\n失败 {len(fails)} 项：{fails}")
    sys.exit(1)
print("\ndouble_confirm 测试全部通过")
