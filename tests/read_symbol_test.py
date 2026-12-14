# -*- coding: utf-8 -*-
"""read_symbol 按符号读取（2026-11-03 能力开发）回归。

口径
----
· 按符号名取代码块：Python 缩进块（含前置装饰器）、花括号类语言按括号配平；
· 同名多个 -> 要求传 line；找不到 -> 相近符号建议；目录/未知扩展/坏参数可读报错；
· 行数/输出长度上限，超限如实标注；工具注册可经 registry 调用。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-rsym-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import read_symbol as RS  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _w(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p) or root, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


PY = """import os


def helper(x):
    return x + 1


@decorator
def target():
    a = 1
    if a:
        return a
    return 0


class Box:
    def open(self):
        return 1

    def close(self):
        return 2
"""

JS = """export function build(x) {
  if (x) {
    return {ok: true};
  }
  return {ok: false};
}

const other = 1;
"""


# ── 1. Python 缩进块 ─────────────────────────────────
def t1_py():
    print("[1] Python：函数块/类体/装饰器")
    root = tempfile.mkdtemp(prefix="rsym-py-")
    p = _w(root, "m.py", PY)
    out = RS.read(p, "target")
    check("有符号头", out.startswith("[符号]"), out[:80])
    check("含函数体", "return 0" in out and "if a:" in out, out)
    check("带行号", "| " in out, out[:120])
    check("包含装饰器", "@decorator" in out, out[:120])
    cls = RS.read(p, "Box")
    check("类块包含方法", "def open" in cls and "def close" in cls, cls)
    meth = RS.read(p, "close")
    check("方法可单独读", "return 2" in meth, meth)
    check("不越界到别的函数", "def helper" not in out, out[:200])


# ── 2. 花括号块 ──────────────────────────────────────
def t2_brace():
    print("[2] JS：花括号配平（嵌套 if/对象字面量）")
    root = tempfile.mkdtemp(prefix="rsym-js-")
    p = _w(root, "u.js", JS)
    out = RS.read(p, "build")
    check("取到函数块", "export function build" in out, out[:120])
    check("含嵌套 if 与 return", "if (x)" in out and "return {ok: false}" in out,
          out)
    check("不含下一个声明", "const other" not in out, out)


# ── 3. 同名多候选 / 建议 / 错误 ──────────────────────
def t3_cases():
    print("[3] 同名多候选、未找到建议、目录与坏参数")
    root = tempfile.mkdtemp(prefix="rsym-c-")
    dup = _w(root, "dup.py", "def go():\n    return 1\n\n"
                            "def go():\n    return 2\n")
    out = RS.read(dup, "go")
    check("同名要求传 line", "[需要确认]" in out, out[:120])
    check("列出两个候选", out.count("go") >= 2, out)
    out2 = RS.read(dup, "go", line=4)
    check("传 line 精确读", "return 2" in out2 and "[需要确认]" not in out2,
          out2)
    near = _w(root, "near.py", "def build_all():\n    pass\n")
    out3 = RS.read(near, "build")
    check("未找到给相近建议", "相近的" in out3 and "build_all" in out3, out3[:200])
    out4 = RS.read(root, "x")
    check("目录报错并指向 code_symbols", "code_symbols" in out4, out4[:120])
    out5 = RS.read(_w(root, "a.txt", "x"), "x")
    check("未知扩展报错", out5.startswith("[错误]"), out5[:80])


# ── 4. 截断与工具注册 ────────────────────────────────
def t4_limits_tool():
    print("[4] max_lines 截断标注；工具注册与调用")
    root = tempfile.mkdtemp(prefix="rsym-l-")
    body = "def big():\n" + "".join("    x%d = %d\n" % (i, i)
                                     for i in range(60)) + "    return x0\n"
    p = _w(root, "big.py", body)
    out = RS.read(p, "big", max_lines=10)
    check("截断标注", "已截断" in out, out[:120])
    check("行数受限", len(out.splitlines()) <= 14, len(out.splitlines()))
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("read_symbol")))
    out2 = R.execute("read_symbol", {"path": p, "name": "big"},
                     _trusted=True)
    check("工具可调用", out2.startswith("[符号]"), out2[:80])
    out3 = R.execute("read_symbol", {"path": p, "name": "nope"},
                     _trusted=True)
    check("找不到返回错误", out3.startswith("[错误]"), out3[:80])


def main():
    print("[*] read_symbol 按符号读取（离线）")
    t1_py()
    t2_brace()
    t3_cases()
    t4_limits_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("read_symbol 按符号读取测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
