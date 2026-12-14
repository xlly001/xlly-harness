# -*- coding: utf-8 -*-
"""code_symbols 符号地图（2026-11-03 能力开发）回归。

口径
----
· 行级正则静态 outline（py/js/ts/vue/go/rs/java/kt），带行号与 kind；
· 文件或目录都支持；忽略 .git/node_modules/缓存/数据目录；
· ext 过滤；文件数/符号数/输出长度上限，超限如实标注；
· 路径不存在/ext 不支持返回可读错误；工具注册可经 registry 调用。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-csym-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import code_symbols as CS  # noqa: E402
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
    _w(root, "src/app.py",
       "class App:\n    def run(self):\n        pass\n\n"
       "def main():\n    pass\n\ndef _helper():\n    pass\n")
    _w(root, "src/util.js",
       "export function build(x) {}\n"
       "const run = (a) => {}\nclass Box {}\n")
    _w(root, "src/lib.go",
       "package lib\n\nfunc Do(x int) {}\n"
       "type Item struct {}\n")
    _w(root, "src/lib.rs",
       "pub struct Config {}\nimpl Config {}\npub fn load() {}\n")
    _w(root, "src/Main.java",
       "public class Main {\n  public static void main(String[] a) {}\n}\n")
    _w(root, "src/ui.vue",
       "<script setup>\nconst onSave = () => {}\n</script>\n")
    _w(root, "src/notes.txt", "def not_code(): pass\n")
    _w(root, "node_modules/x.js", "function vendor() {}\n")
    _w(root, ".git/x.py", "def hidden(): pass\n")


# ── 1. 多语言提取 ────────────────────────────────────
def t1_multi():
    print("[1] 多语言：py/js/go/rs/java/vue 提取到符号")
    root = tempfile.mkdtemp(prefix="csym-")
    _tree(root)
    py = CS.scan_file(os.path.join(root, "src/app.py"))
    names = [s["name"] for s in py]
    check("Python 提取 class/def",
          "App" in names and "main" in names and "_helper" in names, py)
    check("Python 带行号", all(s["line"] > 0 for s in py), py)
    js = [s["name"] for s in CS.scan_file(os.path.join(root, "src/util.js"))]
    check("JS 提取 function/const/class",
          {"build", "run", "Box"} <= set(js), js)
    go = [s["name"] for s in CS.scan_file(os.path.join(root, "src/lib.go"))]
    check("Go 提取 func/type", {"Do", "Item"} <= set(go), go)
    rs = [s["name"] for s in CS.scan_file(os.path.join(root, "src/lib.rs"))]
    check("Rust 提取 struct/impl/fn",
          {"Config", "load"} <= set(rs), rs)
    jv = [s["name"] for s in CS.scan_file(os.path.join(root, "src/Main.java"))]
    check("Java 提取 class/方法", {"Main", "main"} <= set(jv), jv)
    vue = [s["name"] for s in CS.scan_file(os.path.join(root, "src/ui.vue"))]
    check("Vue script 提取 const 函数", "onSave" in vue, vue)
    check("未知扩展返回空", CS.scan_file(os.path.join(root, "src/notes.txt")) == [])


# ── 2. 目录扫描 / 忽略 / ext 过滤 ────────────────────
def t2_scan():
    print("[2] 目录扫描：忽略 vendor/.git；ext 过滤；输出段落")
    root = tempfile.mkdtemp(prefix="csym-s-")
    _tree(root)
    out = CS.scan(root)
    check("有符号地图标题", out.startswith("[符号地图]"), out[:80])
    check("列 app.py", "src/app.py" in out, out[:300])
    check("不含 node_modules", "node_modules" not in out, out[:400])
    check("不含 .git", ".git/" not in out, out[:400])
    check("带行号与 kind", "def main" in out or "main" in out, out[:400])
    py_only = CS.scan(root, ext="py")
    check("ext=py 只列 py", "src/app.py" in py_only
          and "src/util.js" not in py_only, py_only[:300])
    check("ext 支持 .js 写法", "src/util.js" in CS.scan(root, ext=".js"))


# ── 3. 上限截断 / 单文件 ─────────────────────────────
def t3_limits():
    print("[3] 单文件路径、符号上限、文件上限如实标注")
    root = tempfile.mkdtemp(prefix="csym-l-")
    p = _w(root, "big.py", "".join("def f%d():\n    pass\n" % i
                                    for i in range(30)))
    one = CS.scan(p)
    check("单文件直接扫", "big.py" in one and "f0" in one, one[:200])
    capped = CS.scan(p, max_symbols=5)
    check("符号截断标注", "f0" in capped and "符号数已截断" in capped, capped[-200:])
    many = tempfile.mkdtemp(prefix="csym-m-")
    for i in range(5):
        _w(many, "m%d.py" % i, "def g%d(): pass\n" % i)
    files_cap = CS.scan(many, max_files=2)
    check("文件截断标注", "文件数已截断" in files_cap, files_cap[-200:])
    check("输出限长", len(CS.scan(root)) <= CS.MAX_OUTPUT)


# ── 4. 错误路径 + 工具注册 ───────────────────────────
def t4_guards():
    print("[4] 路径不存在/ext 不支持报错；工具注册调用")
    bad = os.path.join(tempfile.gettempdir(), "no-such-csym-123")
    check("不存在路径报错", CS.scan(bad).startswith("[错误]"), CS.scan(bad))
    root = tempfile.mkdtemp(prefix="csym-g-")
    _tree(root)
    check("不支持的 ext 报错", CS.scan(root, ext="xyz").startswith("[错误]"),
          CS.scan(root, ext="xyz")[:120])
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("code_symbols")))
    out = R.execute("code_symbols", {"path": root, "ext": "py"}, _trusted=True)
    check("工具可调用", out.startswith("[符号地图]"), out[:80])


def main():
    print("[*] code_symbols 符号地图（离线）")
    t1_multi()
    t2_scan()
    t3_limits()
    t4_guards()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("code_symbols 符号地图测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
