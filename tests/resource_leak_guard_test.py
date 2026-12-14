# -*- coding: utf-8 -*-
"""资源句柄守卫：sqlite 连接 / socket / zipfile / tarfile / 临时文件 不能泄漏。

为什么（2026-10-18 三端审计发现）：
  `zipfile.ZipFile(p)` 打开后从不 close（`tools/sec_bridge.py` 的 apk 审计）：
  每审计一个 APK 泄漏一个 fd；**Windows 上还会一直锁着那个 .apk**（删不掉/移不走），
  直到进程退出。sqlite 未关则可能长期占 WAL 锁。

本用例两层：
  1. 静态：赋值型资源必须在同函数 `close()`，或作为 `with x` 上下文使用；
     共享连接单例（sqlite_conn.get / history_db._conn 等）进白名单（有理由）。
  2. 行为：造一个真 zip 调 `apk_audit`，随后**删掉它** —— Windows 上句柄没关会被拒。
"""
import atexit
import io
import os
import re
import sys
import tempfile
import zipfile
import ast

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_resguard_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []

#: (文件后缀, 函数名, 变量名) —— 共享连接单例：故意长期持有，进程生命周期管理
ALLOW = {
    ("sqlite_conn.py", "get", "c"),
    ("history_db.py", "_conn", "c"),
    ("db.py", "_conn", "conn"),
    ("store.py", "get", "_s"),
    ("store.py", "conn", "_c"),
}

RES_NAMES = ("sqlite3.connect", "socket.socket", "socket.create_connection",
             "tempfile.NamedTemporaryFile", "tempfile.TemporaryFile",
             "zipfile.ZipFile", "tarfile.open")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _call_name(node):
    if not isinstance(node, ast.Call):
        return None
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
        return f.value.id + "." + f.attr
    return None


def _scan():
    hits = []
    for d in ("xlly_harness", "scripts"):
        base = os.path.join(ROOT, d)
        for dp, _dn, fn in os.walk(base):
            if "__pycache__" in dp:
                continue
            for f in fn:
                if not f.endswith(".py") or ".bak-" in f:
                    continue
                p = os.path.join(dp, f)
                rel = os.path.relpath(p, ROOT)
                try:
                    tree = ast.parse(io.open(p, encoding="utf-8-sig").read())
                except Exception:                            # noqa: BLE001
                    continue
                for fn_node in ast.walk(tree):
                    if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    assigned = []
                    for node in ast.walk(fn_node):
                        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                                and isinstance(node.targets[0], ast.Name)
                                and _call_name(node.value) in RES_NAMES):
                            assigned.append(node.targets[0].id)
                    if not assigned:
                        continue
                    handled = set()
                    for n in ast.walk(fn_node):
                        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                                and n.func.attr in ("close", "__enter__", "__exit__")
                                and isinstance(n.func.value, ast.Name)):
                            handled.add(n.func.value.id)
                        if isinstance(n, ast.With):
                            for it in n.items:
                                if isinstance(it.context_expr, ast.Name):
                                    handled.add(it.context_expr.id)
                    for v in assigned:
                        if v in handled:
                            continue
                        if any(f.endswith(sfx) and fn_node.name == fname and v == var
                               for sfx, fname, var in ALLOW):
                            continue
                        hits.append((rel, fn_node.lineno, v, fn_node.name))
    return hits


def main():
    print("=" * 62)
    print("资源句柄守卫：sqlite / socket / zip / tar / 临时文件")
    print("=" * 62)

    print()
    print("1. 静态：赋值型资源必须 close 或 with 使用（白名单除外）")
    hits = _scan()
    check("没有未释放的赋值型资源", not hits, hits[:8])

    print()
    print("2. 行为：apk_audit 之后必须能删掉被审计的 zip（Windows 会锁文件）")
    from xlly_harness.tools import sec_bridge as SB
    d = tempfile.mkdtemp(prefix="apk_audit_")
    zp = os.path.join(d, "probe.apk")
    try:
        with zipfile.ZipFile(zp, "w") as z:
            z.writestr("AndroidManifest.xml", b"<manifest package='x.y'/>")
            z.writestr("classes.dex", b"dex\n035\0")
        fn = getattr(SB, "_apk_audit", None)
        out = fn(zp) if callable(fn) else None
        check("apk_audit 返回文本", isinstance(out, str) and len(out) > 10,
              str(out)[:80])
        if out and "错误" in out:
            check("apk_audit 没报错", False, str(out)[:120])
        try:
            os.remove(zp)
            removed = True
            err = ""
        except Exception as e:                               # noqa: BLE001
            removed, err = False, "%s: %s" % (type(e).__name__, e)
        check("审计后能删掉 zip（句柄已释放）", removed, err)
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)

    print()
    print("3. 白名单里的单例仍有理由（防误删）")
    p = os.path.join(ROOT, "xlly_harness", "storage", "sqlite_conn.py")
    src = io.open(p, encoding="utf-8").read()
    check("sqlite_conn 仍是连接缓存（_CONNS）", "_CONNS" in src)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("资源句柄守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
