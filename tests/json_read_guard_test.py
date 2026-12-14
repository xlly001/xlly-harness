# -*- coding: utf-8 -*-
"""JSON 读取守卫：坏档不许把工具/流程直接打崩。

为什么（2026-10-18 审计第 11 轮发现）：
  项目有 `utils/io.load_json`（坏档返回默认值），但不少地方仍裸 `json.load`。
  **关键不是"该不该裸写"，而是坏档时行为**：`tools/context_zone.py` 的 `zone_load`
  与 `split_context` 在文件损坏时直接抛 `JSONDecodeError` —— 工具层把异常甩给调用方，
  模型看到 traceback、用户看到"工具失败"，而不是"这个文件坏了，删掉重建"。

本用例：
  1. 静态：`xlly_harness/` 里 `json.load` 必须位于某个 `try` 的 body 内（坏档可兜），
     白名单为空；
  2. 行为：把隔离区文件写坏 -> `zone_load` 返回**可读错误**（含文件名），不抛异常；
     会话文件写坏 -> `split_context` 同样返回可读错误。
"""
import atexit
import io
import json
import os
import re
import shutil
import sys
import tempfile
import ast

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_jsonrguard_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []

#: (文件后缀, 函数名) —— 允许的例外（目前没有）
ALLOW = set()


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _unprotected():
    bad = []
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
            except Exception:                                # noqa: BLE001
                continue
            parent = {}
            for node in ast.walk(tree):
                for ch in ast.iter_child_nodes(node):
                    parent[ch] = node
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call):
                    continue
                fc = n.func
                if not (isinstance(fc, ast.Attribute)
                        and isinstance(fc.value, ast.Name)
                        and fc.value.id == "json" and fc.attr == "load"):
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
                    if any(rel.endswith(sfx) for sfx in ALLOW):
                        continue
                    bad.append((rel, n.lineno))
    return bad


def main():
    print("=" * 62)
    print("JSON 读取守卫（坏档不许打崩工具）")
    print("=" * 62)

    print()
    print("1. 静态：json.load 必须在 try body 内")
    bad = _unprotected()
    check("没有未保护的 json.load", not bad, bad[:8])

    print()
    print("2. 行为：隔离区坏档 -> 可读错误（不抛）")
    from xlly_harness.tools import context_zone as CZ
    d = tempfile.mkdtemp(prefix="zone_")
    old_dir = getattr(CZ, "ZONE_DIR", "")
    try:
        # 让 zone 目录指向临时目录，避免碰真实数据
        CZ.ZONE_DIR = d
        name = "probe"
        p = CZ._zone_path(name) if hasattr(CZ, "_zone_path") else os.path.join(d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write("{ this is not json ")
        try:
            out = CZ.zone_load(name)
            ok, err = True, ""
        except Exception as e:                               # noqa: BLE001
            ok, out, err = False, "", "%s: %s" % (type(e).__name__, e)
        check("zone_load 不抛异常", ok, err)
        check("zone_load 报可读错误", ok and ("损坏" in str(out) or "读不了" in str(out)),
              str(out)[:120])
        check("错误里带文件名", ok and name in str(out), str(out)[:160])

        print()
        print("3. 行为：会话坏档 -> split_context 返回可读错误（不抛）")
        sess = os.path.join(d, "session.json")
        with open(sess, "w", encoding="utf-8") as f:
            f.write("{ broken ")
        old_guess = CZ._guess_session_path
        CZ._guess_session_path = lambda: sess
        try:
            try:
                out2 = CZ.split_context(5)
                ok2, err2 = True, ""
            except Exception as e:                           # noqa: BLE001
                ok2, out2, err2 = False, "", "%s: %s" % (type(e).__name__, e)
        finally:
            CZ._guess_session_path = old_guess
        check("split_context 不抛异常", ok2, err2)
        check("split_context 报可读错误",
              ok2 and ("读不了" in str(out2) or "损坏" in str(out2)), str(out2)[:140])
    finally:
        if old_dir:
            CZ.ZONE_DIR = old_dir
        shutil.rmtree(d, ignore_errors=True)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("JSON 读取守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
