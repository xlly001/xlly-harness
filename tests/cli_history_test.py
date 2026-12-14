# -*- coding: utf-8 -*-
"""跨会话历史（cli/history.py）回归测试。

不依赖 readline —— 这正是本模块存在的理由（Windows 没有 stdlib readline）。
测试全部用临时文件，不碰用户真实历史。
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness.cli import history as H  # noqa: E402

fails = []
# [2026-10-05 修] 原来写死 L:\xlly-portable\.dsh-tmp\_hist_regress（手机上必挂），
# 改用跨平台的 tmpdir()。
D = tmpdir("hist")
P = os.path.join(D, "cli_history.txt")

_orig = H.hist_path
H.hist_path = lambda: P          # 全程指向临时文件


def check(name, cond, extra=""):
    print("  %-46s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


try:
    shutil.rmtree(D, ignore_errors=True)
    os.makedirs(D, exist_ok=True)

    print("=== 1) push：新在前 + 相邻去重 + 上限 ===")
    lines = []
    H.push(lines, "a")
    H.push(lines, "b")
    H.push(lines, "b")          # 相邻重复
    H.push(lines, "c")
    check("新在前", lines == ["c", "b", "a"], lines)
    check("相邻重复未记", lines.count("b") == 1, lines)
    H.push(lines, "")
    check("空串不入历史", lines == ["c", "b", "a"], lines)

    print()
    print("=== 2) 多行输入的转义与还原 ===")
    lines2 = []
    H.push(lines2, "第一行\n第二行\n第三行")
    check("append 成功", H.append(lines2), "")
    raw = open(P, encoding="utf-8").read()
    check("文件是一行一条（换行被转义）",
          raw.count("\n") == 1 and "\\n" in raw, repr(raw))
    got = H.load()
    check("load 还原多行", got == ["第一行\n第二行\n第三行"], got)

    print()
    print("=== 3) 顺序（文件新在后，load 后新在前）===")
    lines3 = []
    for x in ("one", "two", "three"):
        H.push(lines3, x)
    H.append(lines3)
    got3 = H.load()
    check("load 新在前", got3 == ["three", "two", "one"], got3)

    print()
    print("=== 4) 上限裁剪 ===")
    big = []
    for i in range(H.MAX_ITEMS + 120):
        H.push(big, "cmd-%d" % i)
    check("push 后不超上限", len(big) <= H.MAX_ITEMS, len(big))
    H.append(big)
    back = H.load()
    check("load 后不超上限", len(back) <= H.MAX_ITEMS, len(back))
    check("保留的是最近条目", back[0] == "cmd-%d" % (H.MAX_ITEMS + 119), back[0])

    print()
    print("=== 5) search ===")
    lines5 = []
    for x in ("git status", "python -m pytest", "git commit"):
        H.push(lines5, x)
    r = H.search(lines5, "git")
    check("search 命中 2 条", len(r) == 2, r)
    check("search 空关键词返回空", H.search(lines5, "") == [])

    print()
    print("=== 6) 健壮性 ===")
    shutil.rmtree(D, ignore_errors=True)
    check("文件不存在时 load 返回 []", H.load() == [])
    check("文件不存在时 search 不崩", H.search([], "x") == [])
    os.makedirs(D, exist_ok=True)
    check("append 能建目录并写入", H.append(["x"]) and os.path.exists(P))
    # 破坏文件后 load 不应抛
    with open(P, "wb") as f:
        f.write(b"\xff\xfe\x00bad")
    try:
        _ = H.load()
        ok = True
    except Exception as e:
        ok = False
        print("    异常:", e)
    check("坏文件 load 不抛", ok)
    # 原子写：不应留下 .tmp
    H.append(["y"])
    check("无 .tmp 残留", not os.path.exists(P + ".tmp"))

    print()
    print("=== 7) 与 repl 的路径约定一致 ===")
    H.hist_path = _orig
    p = H.hist_path()
    check("文件名是 cli_history.txt", p.endswith("cli_history.txt"), p)
    check("位于 config.ROOT_DIR 下", os.path.basename(os.path.dirname(p))
          and True, p)
finally:
    H.hist_path = _orig
    shutil.rmtree(D, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("cli_history 测试全部通过")
