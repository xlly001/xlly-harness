# -*- coding: utf-8 -*-
"""read_lines 按行范围读取（2026-11-03 能力开发）回归。

口径
----
· start/end 1-based 闭区间；只给 start 读 max_lines 行；tail=N 读末尾 N 行；
· 二进制（含 NUL）拒绝；长行截断；总输出 8KB 上限；行数 1000 上限；
· start 超范围/目录/不存在/坏参数 -> 可读错误；工具注册可经 registry 调用。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-rl-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import read_lines as RL  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _file(root, rel, text, mode="w"):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p) or root, exist_ok=True)
    if "b" in mode:
        with open(p, mode) as f:
            f.write(text)
    else:
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    return p


# ── 1. 范围/开始/末尾 ────────────────────────────────
def t1_ranges():
    print("[1] 区间、只给 start、tail 末尾、行号")
    root = tempfile.mkdtemp(prefix="rl-")
    p = _file(root, "log.txt",
              "".join("line%03d\n" % i for i in range(1, 101)))
    out = RL.read_lines(p, start=10, end=12)
    check("有读头", out.startswith("[行读取]"), out[:80])
    check("共 100 行", "共 100 行" in out, out)
    check("含 10-12", "line010" in out and "line012" in out, out)
    check("不含 13", "line013" not in out, out)
    check("带行号", "   10| " in out, out)
    out2 = RL.read_lines(p, start=5, max_lines=10)
    check("只给 start 读 max_lines 行", "line005" in out2 and "line014" in out2,
          out2)
    check("行数受 max_lines 限制",
          len([x for x in out2.splitlines() if "| " in x]) == 10,
          len(out2.splitlines()))
    tail = RL.read_lines(p, tail=3)
    check("tail 读末尾 3 行", "line098" in tail and "line100" in tail, tail)
    check("tail 标注", "末尾 3 行" in tail, tail)
    one = RL.read_lines(p, start=1, end=1)
    check("单行", "line001" in one and "line002" not in one, one)


# ── 2. 二进制 / 长行 / 截断 ──────────────────────────
def t2_safety():
    print("[2] 二进制拒绝、长行截断、输出上限")
    root = tempfile.mkdtemp(prefix="rl-s-")
    p = _file(root, "bin.dat", b"abc\x00def\n", mode="wb")
    out = RL.read_lines(p)
    check("二进制拒绝", out.startswith("[错误]") and "二进制" in out, out[:120])
    long = _file(root, "long.txt", "x" * 2000 + "\n")
    out2 = RL.read_lines(long)
    check("长行截断标注", "行已截断" in out2, out2[:120])
    check("单行不超 500+标记", max(len(x) for x in out2.splitlines()) < 620,
          max(len(x) for x in out2.splitlines()))
    many = _file(root, "many.txt",
                 "".join("y" * 400 + "\n" for _ in range(500)))
    out3 = RL.read_lines(many, start=1, max_lines=500)
    check("总输出截断", "输出已截断" in out3 or len(out3) <= RL.MAX_OUTPUT + 40,
          len(out3))


# ── 3. 错误路径 ──────────────────────────────────────
def t3_errors():
    print("[3] 超范围/目录/不存在/坏参数")
    root = tempfile.mkdtemp(prefix="rl-e-")
    p = _file(root, "a.txt", "1\n2\n")
    out = RL.read_lines(p, start=10)
    check("start 超范围说明总行数", "超出范围" in out and "共 2 行" in out, out)
    check("目录报错", RL.read_lines(root).startswith("[错误]"),
          RL.read_lines(root)[:80])
    check("不存在报错", RL.read_lines(os.path.join(
        tempfile.gettempdir(), "no-rl-1")).startswith("[错误]"))
    check("缺 path 报错", RL.read_lines("").startswith("[错误]"))
    check("坏参数报错", RL.read_lines(p, start="x").startswith("[错误]"),
          RL.read_lines(p, start="x")[:80])


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("read_lines")))
    root = tempfile.mkdtemp(prefix="rl-t-")
    p = _file(root, "x.txt", "a\nb\nc\n")
    out = R.execute("read_lines", {"path": p, "tail": 1}, _trusted=True)
    check("工具可调用", out.startswith("[行读取]") and "c" in out, out[:120])


def main():
    print("[*] read_lines 按行范围读取（离线）")
    t1_ranges()
    t2_safety()
    t3_errors()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("read_lines 按行范围读取测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
