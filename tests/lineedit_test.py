# -*- coding: utf-8 -*-
"""行内编辑端到端：左右键 / Home / End / Ctrl+A·E·U·K / 中间插入删除。"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402
import xlly_harness.cli.footer as fm  # noqa: E402

E = b"\x1b"


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


fm.shutil.get_terminal_size = lambda fb=(0, 0): type(
    "T", (), {"columns": 100, "lines": 30})()

fails = []


def run(keys, start=""):
    f = fm.Footer(stream=FakeTTY(), force=True)
    f.cols, f.rows = 100, 30
    f.g = f._geom(30)
    f.setup()
    ri = fm.RawInput(f)
    seq = list(keys)
    ri.poll_key = lambda: seq.pop(0) if seq else None
    return ri.read_line(start)


def check(name, got, want):
    ok = got == want
    print("  %-42s %r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


print("=== 左右键移动 + 中间插入 ===")
# 输入 abc -> 左左 -> 插 X -> 得到 aXbc
check("abc + << + X + ⏎",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("left",), ("left",), ("char", "X"), ("enter",)]),
      "aXbc")
# 行尾插入不受影响
check("abc + X（光标在尾）",
      run([("char", "a"), ("char", "b"), ("char", "X"), ("enter",)]), "abX")

print()
print("=== Home / End ===")
check("abc + Home + X",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("home",), ("char", "X"), ("enter",)]), "Xabc")
check("abc + Home + End + X",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("home",), ("end",), ("char", "X"), ("enter",)]), "abcX")

print()
print("=== 中间退格 / Delete ===")
check("abc + << + 退格",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("left",), ("back",), ("enter",)]), "ac")
check("abc + << + Delete",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("left",), ("delete",), ("enter",)]), "ab")
check("行首退格不崩",
      run([("char", "a"), ("home",), ("back",), ("enter",)]), "a")

print()
print("=== Ctrl+A / E / U / K ===")
check("abc + Ctrl+U（删到行首）",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("ctrl_u",), ("enter",)]), "")
check("abc + Ctrl+A + X",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("ctrl_a",), ("char", "X"), ("enter",)]), "Xabc")
check("abc + << + Ctrl+K（删到行尾）",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("left",), ("ctrl_k",), ("enter",)]), "ab")
check("abc + << + Ctrl+U",
      run([("char", "a"), ("char", "b"), ("char", "c"),
           ("left",), ("ctrl_u",), ("enter",)]), "c")

print()
print("=== 边界：左移到头 / 右移到尾 ===")
check("空行左移不崩",
      run([("left",), ("left",), ("char", "x"), ("enter",)]), "x")
check("左移到底不越界",
      run([("char", "a"), ("left",), ("left",), ("char", "X"), ("enter",)]),
      "Xa")
check("右移越界不崩",
      run([("char", "a"), ("right",), ("right",), ("char", "X"), ("enter",)]),
      "aX")

print()
print("=== 历史 + 光标复位 ===")
check("↑ 取历史后光标在行尾",
      run([("up",), ("char", "X"), ("enter",)]), "oldX") if False else None
# 上面那条需要 history，单独测
f = fm.Footer(stream=FakeTTY(), force=True)
f.cols, f.rows = 100, 30
f.g = f._geom(30)
f.setup()
ri = fm.RawInput(f)
seq = [("up",), ("char", "X"), ("enter",)]
ri.poll_key = lambda: seq.pop(0) if seq else None
check("↑ 取历史 + 追加",
      ri.read_line("", history=["old"]), "oldX")

print()
print("=== 中文（双宽）中间插入 ===")
check("中文中间插 ASCII",
      run([("char", "中"), ("char", "文"), ("left",), ("char", "A"),
           ("enter",)]), "中A文")

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("行内编辑测试全部通过")
