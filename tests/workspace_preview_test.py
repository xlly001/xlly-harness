# -*- coding: utf-8 -*-
"""工作区文件预览（DSH 右侧面板）回归（2026-11-03）。

口径
----
· 只读、只允许 cwd 内相对路径；拒绝绝对路径 / `..` 越界 / `-` 开头；
· ≤200KB；UTF-8 解码失败按替换字符（不假装二进制可预览）；
· 缺参数/目录/不存在给可读错误；成功返回 path/size/text/truncated。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-preview-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.server import routes_workspaces as RW  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def t1_basic():
    print("[1] 正常预览：相对路径 / 大小 / 内容")
    ws = tempfile.mkdtemp(prefix="ws-")
    STATE["cwd"] = ws
    with open(os.path.join(ws, "a.md"), "w", encoding="utf-8") as f:
        f.write("# 标题\n\n正文 **加粗**\n")
    r = RW.preview_file({"path": "a.md"})
    check("返回 dict", isinstance(r, dict), r)
    check("path/size/text 齐全",
          {"path", "size", "text", "truncated"} <= set(r), r.keys())
    check("路径归一", r.get("path") == "a.md", r.get("path"))
    check("内容一致", "# 标题" in r.get("text", ""), r.get("text"))
    check("size 正确", r.get("size") == os.path.getsize(os.path.join(ws, "a.md")))


def t2_guards():
    print("[2] 边界：缺参 / 绝对路径 / 越界 / 目录 / 不存在 / 超大（分块）")
    ws = tempfile.mkdtemp(prefix="ws-")
    STATE["cwd"] = ws
    open(os.path.join(ws, "a.txt"), "w", encoding="utf-8").write("x")
    check("缺 path", "需要 path" in str(RW.preview_file({}).get("error")))
    for bad in ("/etc/passwd", "C:/Windows/win.ini", "../a.txt", "-x"):
        r = RW.preview_file({"path": bad})
        check("拒绝 %r" % bad, bool(r.get("error")), r)
    d = RW.preview_file({"path": "."})
    check("目录可读报错", bool(d.get("error")), d)
    n = RW.preview_file({"path": "nope.txt"})
    check("不存在可读报错", "文件不存在" in str(n.get("error")), n)
    big = os.path.join(ws, "big.txt")
    with open(big, "w", encoding="utf-8") as f:
        f.write("x" * (200 * 1024 + 10))
    b = RW.preview_file({"path": "big.txt"})
    # [2026-11-06 修·旧验收] 预览已改成「分块读取」：默认 200KB，用 offset /
    # next_offset 续读（见 workspace_files_test[7]）。大文件不再整体拒绝，
    # 旧断言「太大」与现行契约冲突，按代码口径改为「首块截断」。
    check("超大文件分块截断", b.get("truncated") is True
          and b.get("read") == 200 * 1024 and "error" not in b, b)


def t3_binary():
    print("[3] 二进制：拒绝预览并说明原因")
    ws = tempfile.mkdtemp(prefix="ws-")
    STATE["cwd"] = ws
    with open(os.path.join(ws, "b.bin"), "wb") as f:
        f.write(b"\x00\x01\x02\xff")
    r = RW.preview_file({"path": "b.bin"})
    # [2026-11-06 修·旧验收] 现行契约是「二进制拒绝预览」（前 4KB 含 NUL 直接
    # 报错），与 workspace_files_test[5] 一致；旧断言「替换字符解码不崩」已废弃。
    check("二进制拒绝并说明", isinstance(r, dict)
          and "二进制" in str(r.get("error") or ""), r)


def main():
    print("[*] 工作区文件预览（离线）")
    t1_basic()
    t2_guards()
    t3_binary()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("工作区文件预览测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
