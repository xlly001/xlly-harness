#!/usr/bin/env python3
"""自动接续测试：客户端应能发现 pending 回合并主动续接，且不误触发。"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.client.api import XllyClient        # noqa: E402
from xlly_harness.boot import journal                 # noqa: E402

# [2026-10-09 修] 路径必须问 journal 本体要。便携版下 config.ROOT_DIR 指向
# <盘>/data，写死 ~/.xlly_harness 等于自己造一份没人读的 journal：
# 测试 1/4/5 期望「无残留」，读空恰好也返回 None，于是假通过；
# 只有测试 3 期望拿到数据，才把这个错路径暴露出来。
REAL = journal._path()
results = []


def rec(name, ok, note=""):
    results.append((name, ok, note))
    print("  [%s] %-36s %s" % ("ok" if ok else "!!", name, note))


def main():
    backup = None
    if os.path.exists(REAL):
        backup = REAL + ".testbak"
        shutil.copy2(REAL, backup)
    try:
        # 客户端指向不存在的端口 -> 强制走本地文件兜底
        c = XllyClient("http://127.0.0.1:8799")

        # 1. 没有 journal -> 不 pending
        if os.path.exists(REAL):
            os.remove(REAL)
        r = c.pending_turn()
        rec("1 无 pending 时不触发续接",
            isinstance(r, dict) and not r.get("pending"), str(r)[:50])

        # 2. 有合法 running journal -> pending
        with open(REAL, "w", encoding="utf-8") as f:
            json.dump({"turn_id": "t-abc", "status": "running",
                       "session": "s1", "workspace": "default",
                       "text": "测试任务", "pid": 999999}, f)
        journal._CACHE["data"] = None
        r = c.pending_turn()
        ok2 = (isinstance(r, dict) and r.get("pending")
               and (r.get("turn") or {}).get("turn_id") == "t-abc")
        rec("2 有 pending 时能发现并带出 turn_id", ok2, str(r)[:70])

        # 3. 旧字段 id（非 turn_id）应被归一 -> 仍能识别
        with open(REAL, "w", encoding="utf-8") as f:
            json.dump({"id": "t-old", "status": "running", "pid": 999999}, f)
        journal._CACHE["data"] = None
        d = journal.pending()
        rec("3 旧字段 id 归一为 turn_id",
            bool(d) and d.get("turn_id") == "t-old",
            (d or {}).get("turn_id", "None"))

        # 4. 缺 turn_id 且缺 id -> schema 校验拦下，不续接
        with open(REAL, "w", encoding="utf-8") as f:
            json.dump({"status": "running", "pid": 999999}, f)
        journal._CACHE["data"] = None
        r = c.pending_turn()
        rec("4 缺 turn_id 时不误触发",
            isinstance(r, dict) and not r.get("pending"), str(r)[:50])

        # 5. 格式错（非 dict）-> 不崩、不续接
        with open(REAL, "w", encoding="utf-8") as f:
            f.write("[1,2,3]")
        journal._CACHE["data"] = None
        d = journal.pending()
        rec("5 脏数据(非 dict)不崩且忽略", d is None, str(d)[:40])

        # 6. 状态不是 running -> 不续接
        with open(REAL, "w", encoding="utf-8") as f:
            json.dump({"turn_id": "t-done", "status": "ok"}, f)
        journal._CACHE["data"] = None
        r = c.pending_turn()
        rec("6 已结束的回合不续接",
            isinstance(r, dict) and not r.get("pending"), str(r)[:50])

    finally:
        if os.path.exists(REAL):
            os.remove(REAL)
        if backup:
            shutil.move(backup, REAL)
        journal._CACHE["data"] = None

    ok = sum(1 for _, o, _ in results if o)
    print("\n  小计 %d/%d 通过" % (ok, len(results)))
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
