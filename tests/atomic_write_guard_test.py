# -*- coding: utf-8 -*-
"""JSON 落盘必须原子：`open(path,"w")` + `json.dump` 直接截断重写 = 半截文件。

为什么（2026-10-18 审计第 10 轮发现）：
  项目早就有正确实现 `utils/io.save_json`（同目录 tmp -> flush -> **fsync** -> os.replace，
  失败保留原文件），文档里也写了"全项目 10+ 处...别处一律调它"。但审计又扫出 **15 处**
  仍然裸写：`open(path,"w")` + `json.dump` —— 写到一半被杀/断电就留下半截 JSON，
  下次读取直接抛异常（或更糟：被当成空库回写，把残骸覆盖）。其中还包括
  **PC 共享凭据**（半截 = 密码全丢）和**工具解锁清单**（写坏 = 解锁全部失效）。

本用例两层：
  1. 静态：`xlly_harness/` 里每个 `json.dump` 都必须处在一个**原子写函数**里
     （同一函数内出现 os.replace 且带 fsync/flush），或直接走 `save_json`。
  2. 行为：`save_json` 在**序列化失败时不许破坏原文件**（tmp 写失败 -> 不 replace），
     且成功后不残留 tmp 文件。
"""
import atexit
import io
import json
import os
import shutil
import sys
import tempfile
import ast

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_atomicguard_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []

#: (文件, 函数, 理由) —— engine_lock 用 O_CREAT|O_EXCL **独占创建**锁文件来抢锁，
#: 写坏/写一半的内容会被 _holder_or_none() 判成陈旧并接管（2s 窗口有专门处理），
#: 不是"截断重写已有状态"，加 fsync 反而拉长抢锁窗口、制造并发歧义。
ALLOW = {
    ("agents/engine_lock.py", "acquire"),
}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _raw_dumps():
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
            lines = src.splitlines()
            # utils/io.py 就是唯一实现所在地
            if rel == "xlly_harness/utils/io.py":
                continue
            for fn_node in ast.walk(tree):
                if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                end = fn_node.end_lineno or fn_node.lineno
                body = "\n".join(lines[fn_node.lineno - 1:end])
                dumps = []
                for n in ast.walk(fn_node):
                    if not isinstance(n, ast.Call):
                        continue
                    fc = n.func
                    if (isinstance(fc, ast.Attribute)
                            and isinstance(fc.value, ast.Name)
                            and fc.value.id == "json" and fc.attr == "dump"):
                        dumps.append(n.lineno)
                if not dumps:
                    continue
                atomic = ("os.replace(" in body
                          and ("fsync" in body or "flush" in body))
                calls_save = "save_json(" in body
                if not (atomic or calls_save):
                    if any(rel.endswith(a) and fn_node.name == b for a, b in ALLOW):
                        continue
                    bad.append((rel, dumps[0], fn_node.name))
    return bad


def main():
    print("=" * 62)
    print("JSON 原子写守卫")
    print("=" * 62)

    print()
    print("1. 静态：json.dump 必须在原子写函数里或走 save_json")
    bad = _raw_dumps()
    check("没有裸 json.dump 截断写", not bad, bad[:8])

    print()
    print("2. 行为：序列化失败不破坏原文件（原子性的关键）")
    from xlly_harness.utils.io import save_json
    d = tempfile.mkdtemp(prefix="atomic_")
    try:
        p = os.path.join(d, "state.json")
        ok, why = save_json(p, {"a": 1}, backup=False)
        check("首次写成功", ok, why)
        with open(p, encoding="utf-8") as f:
            check("内容正确", json.load(f) == {"a": 1})
        # 不可序列化对象：dump 阶段抛错 -> 不应 replace
        ok2, why2 = save_json(p, {"bad": object()}, backup=False)
        check("失败返回 False 并带原因", (not ok2) and bool(why2), (ok2, why2))
        with open(p, encoding="utf-8") as f:
            check("原文件仍是旧内容（没被半截覆盖）", json.load(f) == {"a": 1})
        left = [x for x in os.listdir(d) if x.startswith(".tmp-json-")]
        check("失败不残留 tmp 文件", not left, left)
        ok3, _ = save_json(p, {"b": 2}, backup=False)
        with open(p, encoding="utf-8") as f:
            check("后续写成功且内容更新", ok3 and json.load(f) == {"b": 2})
        left = [x for x in os.listdir(d) if x.startswith(".tmp-json-")]
        check("成功后不残留 tmp 文件", not left, left)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print()
    print("3. 本次修的几处确实走 save_json（防回退）")
    def has(rel, frag):
        p = os.path.join(ROOT, "xlly_harness", rel)
        try:
            return frag in io.open(p, encoding="utf-8").read()
        except OSError:
            return False
    for rel in ("tools/registry.py", "tools/pc_smb.py", "tools/context_zone.py",
                "workflow/engine.py", "growth/queue.py",
                "server/routes_quick.py", "perception/store.py",
                "goal_mode/bundle.py", "agent/turn_snapshot.py"):
        check("%s 走 save_json" % rel, has(rel, "save_json("))

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("JSON 原子写守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
