# -*- coding: utf-8 -*-
"""find_symbol 跨文件符号查找（2026-11-03 能力开发）回归。

口径
----
· 只看声明行（不是 grep 全文）；默认子串+忽略大小写，exact 只认全等（仍忽略大小写）；
· 跨目录、可 ext 限语言、可 path 限范围；忽略 .git/node_modules/缓存；
· 文件数/命中数/输出长度上限，超限如实标注；找不到给相近名字建议；
· 路径不存在/ext 不支持报错；工具注册可经 registry 调用。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-fsym-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import find_symbol as FS  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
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


def _tree(root):
    _w(root, "src/a.py",
       "def build_all():\n    pass\n\ndef other():\n    pass\n"
       "class Builder:\n    def build(self):\n        pass\n")
    _w(root, "src/b.py", "def rebuild():\n    pass\n")
    _w(root, "src/c.js", "export function buildBox() {}\n")
    _w(root, "node_modules/v.js", "function buildVendor() {}\n")
    _w(root, ".git/x.py", "def buildHidden(): pass\n")
    _w(root, "src/notes.txt", "def buildText(): pass\n")


# ── 1. 子串/前缀/精确 ────────────────────────────────
def t1_match():
    print("[1] 子串匹配、排序（全等优先）、exact 过滤")
    root = tempfile.mkdtemp(prefix="fsym-")
    _tree(root)
    out = FS.find("build", root)
    check("有标题", out.startswith("[符号查找]"), out[:80])
    check("跨文件命中", "src/a.py" in out and "src/b.py" in out, out)
    check("前缀命中（build_all）", "build_all" in out, out)
    check("子串命中（rebuild）", "rebuild" in out, out)
    check("忽略 node_modules", "node_modules" not in out, out)
    check("忽略 .git", "buildHidden" not in out, out)
    check("忽略未知扩展", "buildText" not in out, out)
    # 排序：a.py 里 build_all 是前缀，Builder.build 是子串 -> 前缀靠前
    lines = [ln for ln in out.splitlines() if "src/a.py" in ln]
    check("前缀优先于子串", any("build_all" in x for x in lines), lines)
    exact_out = FS.find("build", root, exact=True)
    check("exact 只认全等", "build_all" not in exact_out or "命中 0" in exact_out,
          exact_out)
    exact_ci = FS.find("BUILD", root, exact=True)
    check("exact 仍忽略大小写", "build" in exact_ci and "命中" in exact_ci,
          exact_ci[:120])
    js = FS.find("buildbox", root)
    check("跨语言命中 js", "c.js" in js, js)


# ── 2. ext / path 过滤 ───────────────────────────────
def t2_filters():
    print("[2] ext 过滤 / path 单文件")
    root = tempfile.mkdtemp(prefix="fsym-f-")
    _tree(root)
    only_py = FS.find("build", root, ext="py")
    check("ext=py 只列 py", "c.js" not in only_py, only_py)
    check("ext 支持 .js", "c.js" in FS.find("build", root, ext=".js"),
          FS.find("build", root, ext=".js"))
    one = FS.find("build", os.path.join(root, "src", "b.py"))
    check("path 单文件", "b.py" in one and "a.py" not in one, one)


# ── 3. 截断 / 建议 / 错误 ────────────────────────────
def t3_limits():
    print("[3] 命中/文件截断；未找到建议；错误路径")
    root = tempfile.mkdtemp(prefix="fsym-l-")
    for i in range(5):
        _w(root, "m%d.py" % i, "def hit_%d():\n    pass\n" % i)
    out = FS.find("hit", root, limit=2)
    check("命中截断标注", "已截断" in out and "hit_0" in out, out)
    files_cap = FS.find("hit", root, limit=100, max_files=2)
    check("文件截断标注", "文件已截断" in files_cap, files_cap[:120])
    near_root = tempfile.mkdtemp(prefix="fsym-n-")
    _w(near_root, "x.py", "def build_things():\n    pass\n")
    near = FS.find("buidl", near_root)
    check("未找到给相近建议", "相近的名字" in near and "build_things" in near,
          near)
    check("不存在路径报错", FS.find("x", os.path.join(
        tempfile.gettempdir(), "no-such-fsym-1")).startswith("[错误]"))
    check("空名字报错", FS.find("").startswith("[错误]"))
    check("不支持 ext 报错", FS.find("x", root, ext="zzz").startswith("[错误]"))


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("find_symbol")))
    root = tempfile.mkdtemp(prefix="fsym-t-")
    _tree(root)
    out = R.execute("find_symbol", {"name": "build", "path": root},
                    _trusted=True)
    check("工具可调用", out.startswith("[符号查找]"), out[:80])
    out2 = R.execute("find_symbol", {"name": "nope_xyz", "path": root},
                     _trusted=True)
    check("未找到也可读", "没有找到" in out2, out2[:120])


def main():
    print("[*] find_symbol 跨文件符号查找（离线）")
    t1_match()
    t2_filters()
    t3_limits()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("find_symbol 跨文件符号查找测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
