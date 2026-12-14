# -*- coding: utf-8 -*-
"""工作区文件列表（WebUI 文件 tab）回归（2026-11-05）。

口径：只列 cwd 内相对目录；dirs-first；跳过隐藏/噪音目录；拒绝越界；
文件带 size/mtime；parent 可回上级。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-files-")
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


def main():
    print("[*] 工作区文件列表（离线）")
    base = tempfile.mkdtemp(prefix="wsfiles-")
    STATE["cwd"] = base
    os.makedirs(os.path.join(base, "docs"))
    os.makedirs(os.path.join(base, ".git"))
    os.makedirs(os.path.join(base, "node_modules"))
    with open(os.path.join(base, "README.md"), "w", encoding="utf-8") as f:
        f.write("# hi\n")
    with open(os.path.join(base, "docs", "a.txt"), "w", encoding="utf-8") as f:
        f.write("abc")

    print("[1] 根目录列表")
    r = RW.list_files({"path": ""})
    items = r.get("items") or []
    names = [x["name"] for x in items]
    check("列出 README.md", "README.md" in names, names)
    check("列出 docs 目录", "docs" in names)
    check("跳过隐藏 .git", ".git" not in names, names)
    check("跳过 node_modules", "node_modules" not in names, names)
    check("目录排前面", items and items[0]["dir"] is True, items[:2])
    md = next(x for x in items if x["name"] == "README.md")
    check("文件带 size/mtime", md["size"] > 0 and md["mtime"] > 0, md)
    check("根目录 parent=None", r.get("parent") is None, r.get("parent"))

    print("[2] 子目录")
    r2 = RW.list_files({"path": "docs"})
    names2 = [x["name"] for x in r2.get("items") or []]
    check("docs 下列出 a.txt", names2 == ["a.txt"], names2)
    check("子目录 parent 为空字符串", r2.get("parent") == "", r2.get("parent"))

    print("[3] 越界拒绝")
    for bad in ("..", "../", "/etc", "C:/Windows", "docs/../.."):
        rr = RW.list_files({"path": bad})
        ok = isinstance(rr, tuple) and rr[1] == 400
        check("拒绝 %s" % bad, ok, rr if not ok else "")

    print("[4] 非目录")
    rr = RW.list_files({"path": "README.md"})
    check("文件当目录被拒", isinstance(rr, tuple) and rr[1] == 400, rr)

    print("[5] 二进制/文本预览")
    with open(os.path.join(base, "bin.dat"), "wb") as f:
        f.write(b"\x00\x01\x02binary")
    rr = RW.preview_file({"path": "bin.dat"})
    ok = isinstance(rr, dict) and "二进制" in str(rr.get("error") or "")
    check("二进制文件拒绝预览", ok, rr)
    rr = RW.preview_file({"path": "README.md"})
    check("文本文件可预览", isinstance(rr, dict) and "# hi" in str(rr.get("text") or ""), rr)

    print("[6] 图片 raw")
    png = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    with open(os.path.join(base, "pic.png"), "wb") as f:
        f.write(png)
    rr = RW.read_raw({"path": "pic.png"})
    ok = (isinstance(rr, tuple) and isinstance(rr[0], bytes)
          and rr[1] == "image/png" and rr[0].startswith(b"\x89PNG"))
    check("图片字节直出 + content-type", ok, rr if not ok else "")
    rr = RW.read_raw({"path": "README.md"})
    check("非图片扩展名拒绝(415)", isinstance(rr, tuple) and rr[1] == 415, rr)
    rr = RW.read_raw({"path": "../pic.png"})
    check("图片越界拒绝(400)", isinstance(rr, tuple) and rr[1] == 400, rr)

    print("[7] 分块读取")
    big = os.path.join(base, "big.txt")
    with open(big, "w", encoding="utf-8") as f:
        f.write("A" * 300000)
    rr = RW.preview_file({"path": "big.txt", "limit": 100000})
    check("首块 truncated 且有 next_offset",
          rr.get("truncated") is True and rr.get("next_offset") == 100000, rr.get("next_offset"))
    rr2 = RW.preview_file({"path": "big.txt", "limit": 100000,
                           "offset": rr.get("next_offset")})
    check("第二块从 offset 继续", rr2.get("offset") == 100000
          and len(rr2.get("text") or "") == 100000, rr2.get("offset"))
    rr3 = RW.preview_file({"path": "big.txt", "limit": 100000, "offset": 400000})
    check("offset 超出报错", "offset 超出" in str(rr3.get("error") or ""), rr3)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("工作区文件列表测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
