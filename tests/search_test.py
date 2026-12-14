# -*- coding: utf-8 -*-
"""Ctrl+R 反向历史搜索回归测试。

`history` 的契约（与 cli/history.py 的 load() 一致）：
    history[0] 是**最新**的条目，下标越大越旧 —— 这样 ↑ 就是往上翻。

因此"反向搜索"= 从 0 往大下标走（越走越旧）：
    · 第一次 Ctrl+R + 查询 -> 取**最近的**匹配
    · 再按 Ctrl+R        -> 取**更早的**下一个匹配
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402
import xlly_harness.cli.footer as fm  # noqa: E402

fm.shutil.get_terminal_size = lambda fb=(0, 0): type(
    "T", (), {"columns": 100, "lines": 30})()

# 符合契约：新在前。最近的是 git commit，更早的是 git status。
HIST = ["/clear", "git commit", "python -m pytest", "git status", "/status"]
NO_HIST = []

fails = []


def run(keys, start="", history=None):
    """跑一次 read_line。

    **关键**：按键序列用完后必须给一个终止键（回车），不能返回 None。
    因为反向搜索的 failed-search 态会**一直等下一个键** —— 返回 None
    会让 read_line 永远转下去（写这个测试时真挂过一次，超时被移到后台）。
    """
    f = fm.Footer(stream=_TTY(), force=True)
    f.cols, f.rows = 100, 30
    f.g = f._geom(30)
    f.setup()
    ri = fm.RawInput(f)
    seq = list(keys)
    ri.poll_key = lambda: (seq.pop(0) if seq else ("enter",))
    return ri.read_line(start, history=history if history is not None else HIST)


class _TTY(io.StringIO):
    def isatty(self):
        return True


def check(name, got, want):
    ok = got == want
    print("  %-34s %-16r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


print("=== 基本搜索 ===")
check("Ctrl+R 'git' + Enter（取最近）",
      run([("ctrl_r",), ("char", "g"), ("char", "i"), ("char", "t"),
           ("enter",)]), "git commit")
check("再按 Ctrl+R（取更早）",
      run([("ctrl_r",), ("char", "g"), ("char", "i"), ("char", "t"),
           ("ctrl_r",), ("enter",)]), "git status")
check("再按两次到最旧（无更多则停住）",
      run([("ctrl_r",), ("char", "g"), ("char", "i"), ("char", "t"),
           ("ctrl_r",), ("ctrl_r",), ("enter",)]), "git status")

print()
print("=== 单字符查询 ===")
# 's' 是**子串**匹配（bash 语义）。注意 "git status" 在列表里排在
# "python -m pytest" **后面**（更旧），所以最近的含 s 命中是 pytest。
check("Ctrl+R 's' + Enter（子串，取最近命中）",
      run([("ctrl_r",), ("char", "s"), ("enter",)]), "python -m pytest")
check("Ctrl+R 's' + 再 Ctrl+R（更旧命中）",
      run([("ctrl_r",), ("char", "s"), ("ctrl_r",), ("enter",)]),
      "git status")
check("Ctrl+R '/st' + Enter",
      run([("ctrl_r",), ("char", "/"), ("char", "s"), ("char", "t"), ("enter",)]), "/status")
check("Ctrl+R 'p' + Enter",
      run([("ctrl_r",), ("char", "p"), ("enter",)]), "python -m pytest")

print()
print("=== Esc 取消 / Enter 接受 ===")
check("Esc 还原进入前的输入",
      run([("ctrl_r",), ("char", "g"), ("esc",), ("enter",)], start="原输入"),
      "原输入")
check("Esc 后原输入仍可编辑",
      run([("ctrl_r",), ("char", "g"), ("esc",), ("char", "X"), ("enter",)],
          start="原"), "原X")

print()
print("=== accept-and-edit：查询无匹配时继续打字 ===")
check("'git' + 'Z' 立即返回",
      run([("ctrl_r",), ("char", "g"), ("char", "i"), ("char", "t"),
           ("char", "Z")]), "git commitZ")
check("无选中 + 'Z' 追加到原输入",
      run([("ctrl_r",), ("char", "Z")], start="abc"), "abcZ")

print()
print("=== Backspace 退查询串 ===")
check("'gits' -> 退格 -> 'git'",
      run([("ctrl_r",), ("char", "g"), ("char", "i"), ("char", "t"),
           ("char", "s"), ("back",), ("enter",)]), "git commit")

print()
print("=== 无历史 / 边界 ===")
# 无历史：'x' 无匹配 -> accept-and-edit，直接返回 'x'
check("无历史 + 打字 -> accept-and-edit",
      run([("ctrl_r",), ("char", "x")],
          history=NO_HIST), "x")
check("无历史 + Esc 还原原输入",
      run([("ctrl_r",), ("esc",), ("enter",)],
          start="原", history=NO_HIST), "原")
check("无历史 + 直接 Enter",
      run([("ctrl_r",), ("enter",)], start="keep", history=NO_HIST), "keep")
check("无历史 + 打字",
      run([("ctrl_r",), ("char", "Z")], start="keep", history=NO_HIST),
      "keepZ")
check("空查询直接 Enter（不选任何项）",
      run([("ctrl_r",), ("enter",)], start="abc"), "abc")
check("进入搜索后方向键被忽略，不崩",
      run([("ctrl_r",), ("char", "g"), ("up",), ("down",), ("enter",)]),
      "git commit")

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("Ctrl+R 反向搜索测试全部通过")
