# -*- coding: utf-8 -*-
"""context_pack 任务上下文打包（2026-11-03 能力开发）回归。

口径
----
· files 指定文件 -> 头信息 + 符号 outline + 命中 query 的代码块（无 query 时开头
  若干行）；query 单独使用时按内容/符号挑相关文件；
· 总字符预算内尽量多给，超预算如实标「预算用尽/已截断」；
· 路径必须在该项目内（越界跳过并说明）；不存在文件跳过并说明；忽略 vendor；
· 空输入（既无 query 也无 files）报错；工具注册可经 registry 调用。
"""
import atexit
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-cpk-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.tools import context_pack as CP  # noqa: E402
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
    _w(root, "src/auth.py",
       "def login(user, pwd):\n    return check(user, pwd)\n\n"
       "def logout(session):\n    return True\n\n"
       "def check(user, pwd):\n    return bool(user)\n")
    _w(root, "src/billing.py",
       "def charge(amount):\n    return amount * 2\n")
    _w(root, "README.md", "# demo\n\n## 用法\n")
    _w(root, "node_modules/x.js", "function login() {}\n")


# ── 1. 按文件打包 + outline + 命中块 ─────────────────
def t1_files():
    print("[1] files + query：outline 与命中符号代码块")
    root = tempfile.mkdtemp(prefix="cpk-")
    _tree(root)
    out = CP.pack(query="login 校验", files="src/auth.py", path=root)
    check("有上下文包头", out.startswith("[上下文包]"), out[:80])
    check("含目标", "目标：login 校验" in out, out[:120])
    check("有文件段", "### src/auth.py" in out, out[:400])
    check("有 outline", "outline：" in out, out[:400])
    check("含 login 代码块", "def login(user, pwd)" in out, out)
    check("有结尾说明", "read_symbol" in out and "字符" in out, out[-200:])
    check("估算行数/字符", "共 1 文件" in out, out[-140:])


# ── 2. 无 query 给开头片段；query 单独挑文件 ─────────
def t2_modes():
    print("[2] 无 query 给开头片段；只给 query 自动挑相关文件")
    root = tempfile.mkdtemp(prefix="cpk-m-")
    _tree(root)
    out = CP.pack(files="README.md", path=root)
    check("无 query 取开头片段", "# demo" in out, out[:300])
    out2 = CP.pack(query="charge amount billing", path=root)
    check("query 挑到 billing", "billing.py" in out2, out2[:400])
    check("不挑 node_modules", "node_modules" not in out2, out2[:500])


# ── 3. 预算 / 越界 / 不存在 ──────────────────────────
def t3_limits():
    print("[3] 预算截断；越界与不存在文件跳过；空输入报错")
    root = tempfile.mkdtemp(prefix="cpk-l-")
    _tree(root)
    body = "".join("def fn%d(x):\n    y = x + %d\n    return y\n\n" % (i, i)
                   for i in range(15))
    _w(root, "many1.py", body)
    _w(root, "many2.py", body)
    out = CP.pack(query="fn", files="many1.py,many2.py", path=root,
                  budget_chars=500)
    check("预算截断标注", ("预算" in out and "字符" in out), out[-400:])
    out2 = CP.pack(files="../escape.py,missing.py,src/auth.py", path=root)
    check("跳过不存在/越界并说明", "跳过" in out2, out2[-200:])
    check("越界文件不打包", "escape.py" in out2.split("跳过")[-1],
          out2[-200:])
    check("空输入报错", CP.pack("", "", root).startswith("[错误]"),
          CP.pack("", "", root)[:80])
    check("不存在目录报错", CP.pack("q", path=os.path.join(
        tempfile.gettempdir(), "no-cpk-1")).startswith("[错误]"))


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("context_pack")))
    root = tempfile.mkdtemp(prefix="cpk-t-")
    _tree(root)
    out = R.execute("context_pack", {"query": "login", "path": root},
                    _trusted=True)
    check("工具可调用", out.startswith("[上下文包]"), out[:80])
    out2 = R.execute("context_pack", {"path": root}, _trusted=True)
    check("空输入错误可读", out2.startswith("[错误]"), out2[:80])


def main():
    print("[*] context_pack 任务上下文打包（离线）")
    t1_files()
    t2_modes()
    t3_limits()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("context_pack 任务上下文打包测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
