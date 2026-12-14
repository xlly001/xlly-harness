# -*- coding: utf-8 -*-
"""repo_map 仓库结构地图（2026-11-03 能力开发）回归。

口径
----
· 只读快照：顶层条目、语言分布、入口文件、最近修改、最大文件；
· 忽略 .git/node_modules/虚拟环境/缓存/数据目录等；
· 深度/文件数上限，超限如实标注「已截断」；输出 ≤2.4KB；
· 空目录/不存在目录/坏参数不抛异常（返回错误串或空地图）。
"""
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-rmap-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import repo_map as RM  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _tree(root):
    def w(rel, text, mtime=None):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p) or root, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        if mtime:
            os.utime(p, (mtime, mtime))
        return p
    w("README.md", "# demo\n")
    w("pyproject.toml", "[project]\nname='demo'\n")
    w("src/app.py", "print('hi')\n" * 50)
    w("src/lib/util.py", "x = 1\n")
    w("web/ui.js", "console.log(1)\n" * 20)
    w("web/style.css", "body{}\n")
    w("docs/guide.md", "# guide\n")
    w("node_modules/big.js", "X" * 4096)
    w(".git/config", "x")
    w("__pycache__/x.pyc", "z")
    w("data/db.json", "{}")
    old = time.time() - 3600 * 5
    w("src/old.py", "old\n", mtime=old)


# ── 1. 基本结构 / 语言 / 入口 ────────────────────────
def t1_basic():
    print("[1] 顶层/语言/入口/最近修改/最大文件")
    root = tempfile.mkdtemp(prefix="rmap-")
    _tree(root)
    m = RM.build_map(root, depth=2)
    check("无 error", "error" not in m, m)
    check("文件数统计（深度 2 = 根 + 一层子目录）", m["files"] == 7, m["files"])
    check("顶层有条目", any("src/" in t for t in m["top"]), m["top"])
    langs = dict(m["languages"])
    check("Python 语言计数", langs.get("Python") == 2, langs)
    check("Markdown 计数", langs.get("Markdown") == 2, langs)
    check("JavaScript 计数", langs.get("JavaScript") == 1, langs)
    check("忽略 node_modules", not any("node_modules" in p
                                       for p, _ in m["recent"]), m["recent"])
    check("忽略 .git/__pycache__/data",
          m["files"] == 7, m["files"])
    check("入口识别到 README/pyproject",
          "README.md" in m["entries"] and "pyproject.toml" in m["entries"],
          m["entries"])
    check("最近修改有记录", len(m["recent"]) >= 1, m["recent"])
    check("最大文件是 app.py 或 util", m["biggest"][0][0].endswith(".py"),
          m["biggest"])


# ── 2. 格式化输出 ────────────────────────────────────
def t2_format():
    print("[2] 输出格式：关键段落齐全且紧凑")
    root = tempfile.mkdtemp(prefix="rmap-f-")
    _tree(root)
    text = RM.format_map(RM.build_map(root, depth=2))
    for seg in ("[仓库地图]", "扫描：", "顶层：", "语言：", "入口：",
                "最近修改：", "最大文件：", "快照；细节用"):
        check("含段落 %s" % seg, seg in text, text[:300])
    check("输出不超上限", len(text) <= RM.MAX_OUTPUT_CHARS, len(text))
    check("空目录不炸", RM.format_map({"root": "/x", "files": 0, "dirs": 0,
                                       "depth": 2, "top": [], "languages": [],
                                       "entries": [], "recent": [],
                                       "biggest": []}).startswith("[仓库地图]"))


# ── 3. 深度与截断 ────────────────────────────────────
def t3_limits():
    print("[3] depth 限制与文件数截断如实标注")
    root = tempfile.mkdtemp(prefix="rmap-l-")
    _tree(root)
    d1 = RM.build_map(root, depth=1)
    check("depth=1 不扫子目录", d1["files"] == 2, d1["files"])
    d3 = RM.build_map(root, depth=3)
    check("depth=3 扫到深层", d3["files"] >= d1["files"], d3["files"])
    cut = RM.build_map(root, depth=2, max_files=3)
    check("超限标记 truncated", cut["truncated"] is True, cut)
    text = RM.format_map(cut)
    check("输出写明已截断", "已截断" in text, text[:200])
    check("非法参数不抛", isinstance(RM.build_map(root, depth="x"), dict))


# ── 4. 不存在的目录 / 工具注册 ───────────────────────
def t4_errors_tool():
    print("[4] 不存在目录返回 error；工具注册且能跑")
    bad = RM.build_map(os.path.join(tempfile.gettempdir(), "no-such-xyz-123"))
    check("返回 error", "error" in bad, bad)
    check("format 返回错误前缀",
          RM.format_map(bad).startswith("[错误]"), RM.format_map(bad))
    load_builtin()
    fn = R.TOOL_MAP.get("repo_map")
    check("工具已注册", callable(fn), fn)
    root = tempfile.mkdtemp(prefix="rmap-t-")
    _tree(root)
    out = R.execute("repo_map", {"path": root, "depth": 2}, _trusted=True)
    check("工具输出地图", out.startswith("[仓库地图]"), out[:80])
    out2 = R.execute("repo_map", {"path": root, "depth": "bad"}, _trusted=True)
    check("坏参数也可用", out2.startswith("[仓库地图]"), out2[:80])


def main():
    print("[*] repo_map 仓库结构地图（离线）")
    t1_basic()
    t2_format()
    t3_limits()
    t4_errors_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("repo_map 仓库结构地图测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
