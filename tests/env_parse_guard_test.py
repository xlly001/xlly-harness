# -*- coding: utf-8 -*-
"""坏输入守卫：端口等数值不许对"环境变量/命令行"裸 `int()`。

为什么（2026-10-18 审计第 12 轮发现）：
  `server/app.py` 与 `webapp/app.py` 原来是 `int(os.environ.get("XLLY_PORT"))` ——
  环境变量写错（"abc"、空串、带引号、写成了 "https"）时启动**直接抛 ValueError
  traceback**，人只看到一堆栈，不知道该改哪里。三端（电脑/手机/云）都可能被人手
  改过一次启动脚本，这种崩法特别冤。

修法：`utils/os_compat.parse_port()` 统一解析（合法 1-65535），调用方打印可读错误
并 `SystemExit(2)`。本用例：
  1. 静态：`xlly_harness/` 里不许对 `os.environ.get/os.getenv/sys.argv` 的值裸 `int()/float()`
     （除非在 try 里）；
  2. 行为：`XLLY_PORT=abc` 启动服务 -> 非零退出、给出可读中文提示、**没有 traceback**；
  3. 单元：`parse_port` 的合法/空/越界/非数字四种输入。
"""
import atexit
import io
import os
import re
import sys
import tempfile
import ast
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_envguard_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []
PY = sys.executable


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _bad_conversions():
    bad = []

    def _is_env_or_argv(node):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute):
                # os.getenv(...)
                if isinstance(f.value, ast.Name) and f.value.id == "os" \
                        and f.attr == "getenv":
                    return True
                # os.environ.get(...)
                if isinstance(f.value, ast.Attribute) and f.value.attr == "environ":
                    return True
        if isinstance(node, ast.Subscript):
            v = node.value
            # os.environ["X"]
            if isinstance(v, ast.Attribute) and v.attr == "environ":
                return True
            # sys.argv[1] / argv[1]
            if isinstance(v, ast.Attribute) and v.attr == "argv":
                return True
            if isinstance(v, ast.Name) and v.id == "argv":
                return True
        return False

    for dp, _dn, fn in os.walk(os.path.join(ROOT, "xlly_harness")):
        if "__pycache__" in dp:
            continue
        for f in fn:
            if not f.endswith(".py") or ".bak-" in f:
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            try:
                src = io.open(p, encoding="utf-8-sig").read()
                tree = ast.parse(src)
            except Exception:                            # noqa: BLE001
                continue
            parent = {}
            for node in ast.walk(tree):
                for ch in ast.iter_child_nodes(node):
                    parent[ch] = node
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call) or not n.args:
                    continue
                fnode = n.func
                fname = (fnode.id if isinstance(fnode, ast.Name)
                         else (fnode.attr if isinstance(fnode, ast.Attribute) else None))
                if fname not in ("int", "float"):
                    continue
                if not _is_env_or_argv(n.args[0]):
                    continue
                prot = False
                cur = n
                while cur in parent:
                    up = parent[cur]
                    if isinstance(up, ast.Try) and cur in up.body:
                        prot = True
                        break
                    cur = up
                if not prot:
                    bad.append((rel, n.lineno))
    return bad


def main():
    print("=" * 62)
    print("坏输入守卫（端口/数值不许对 env/argv 裸 int）")
    print("=" * 62)

    print()
    print("1. 静态：env/argv 的 int()/float() 必须在 try 里")
    bad = _bad_conversions()
    check("没有未保护的 env/argv 数值转换", not bad, bad[:8])

    print()
    print("2. 单元：parse_port 四种输入")
    from xlly_harness.utils.os_compat import parse_port
    check("合法 8765", parse_port("8765") == (8765, ""), parse_port("8765"))
    check("空串用默认", parse_port("", default=8766) == (8766, ""),
          parse_port("", default=8766))
    check("越界 70000 报错", parse_port("70000")[0] is None, parse_port("70000"))
    check("非数字 'abc' 报错", parse_port("abc")[0] is None, parse_port("abc"))

    print()
    print("3. 行为：XLLY_PORT=abc 启动服务 -> 可读错误、无 traceback")
    d = tempfile.mkdtemp(prefix="envport_")
    env = dict(os.environ)
    env.update({"XLLY_PORT": "abc", "XLLY_DATA": d,
                "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    p = subprocess.run([PY, "-X", "utf8", "-m", "xlly_harness.server.app"],
                       cwd=ROOT, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=60)
    out = (p.stdout or "") + (p.stderr or "")
    check("退出码非零", p.returncode != 0, p.returncode)
    check("提示里点明 XLLY_PORT", "XLLY_PORT" in out, out[:200])
    check("提示可读（含修法）", ("修法" in out) or ("不是整数" in out), out[:200])
    check("没有 Python traceback", "Traceback (most recent call last)" not in out,
          out[-300:])
    import shutil
    shutil.rmtree(d, ignore_errors=True)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("坏输入守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
