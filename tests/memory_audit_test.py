# -*- coding: utf-8 -*-
"""记忆库卫生审计（2026-11-03）回归。

口径
----
· `memory/audit.run()`：只读扫描 memories 表 —— 重复 key（归一化后多份且跨
  作用域）、层级可疑（layer_hint 建议置信度 >= 0.6 且与实写层不符）、长期未
  更新（created_at 超阈值）、空值条目；不删除不改写；
· 工具 `memory_hygiene`（只读）、CLI `/memory audit`、GET `/v1/memory/audit`
  同一份数据；注意现有 db 健康工具已占用 `memory_audit` 名，本工具叫
  `memory_hygiene`（避免重名覆盖）。

纯离线、临时数据根。
"""
import io
import os
import sys
import tempfile
from contextlib import redirect_stdout
from datetime import datetime, timedelta

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-memau-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.memory import audit as A  # noqa: E402
from xlly_harness.memory import layers as LY  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _init():
    from xlly_harness.storage import memory as _M
    from xlly_harness.storage import vector as _V
    _M.init()
    _V.init()


def _age(key, days=200):
    """把某条记忆的 created_at 改成 N 天前（模拟长期未更新）。"""
    from xlly_harness.storage import sqlite_conn
    conn = sqlite_conn.get(config.MEM_DB)
    ts = (datetime.now() - timedelta(days=days)).isoformat()
    conn.execute("UPDATE memories SET created_at=? WHERE key=?", (ts, key))
    conn.commit()


# ── 1. 审计核心：三类问题 ────────────────────────────
def t1_audit():
    print("[1] 审计：重复 key / 层级可疑 / 长期未更新 / 空值")
    _init()
    LY.save("project", "构建命令", "项目构建用 run_quick")
    LY.save("user", "构建命令", "用户偏好构建简单")
    LY.save("session", "项目构建约定", "这个项目构建约定：先跑测试再提交")
    LY.save("user", "过期偏好", "用户偏好旧样式")
    LY.save("user", "空值条目", "")
    _age("过期偏好", 200)
    r = A.run()
    check("ok=True", r.get("ok") is True, r)
    check("total 统计全部", r["total"] >= 5, r["total"])
    check("by_layer 有 project/user/session",
          r["by_layer"].get("project", 0) >= 1
          and r["by_layer"].get("user", 0) >= 2, r["by_layer"])
    check("检测到重复 key 组", r["duplicate_groups"] >= 1, r["duplicate_groups"])
    dup = r["duplicates"][0] if r["duplicates"] else {}
    check("重复组是 构建命令", dup.get("key") == "构建命令", dup)
    check("重复组跨 project/user",
          set(dup.get("layers") or []) >= {"project", "user"}, dup)
    check("检测到层级可疑", r["mislayered_count"] >= 1, r["mislayered"])
    mis = [m for m in r["mislayered"] if m["key"] == "项目构建约定"]
    check("项目构建约定 建议 project",
          bool(mis) and mis[0]["suggested"] == "project"
          and mis[0]["actual"] == "session", mis)
    check("置信度 >= 0.6", all(m["confidence"] >= 0.6
                             for m in r["mislayered"]), r["mislayered"])
    check("检测到长期未更新", r["stale_count"] >= 1, r["stale"])
    check("阈值为 90 天", r["stale_days"] == 90, r["stale_days"])
    check("检测到空值条目", r["empty_values"] >= 1, r["empty_values"])


# ── 2. 人读格式 ──────────────────────────────────────
def t2_format():
    print("[2] format_text：人读摘要含三类提示")
    r = A.run()
    txt = A.format_text(r)
    check("有总量与分层", "记忆库卫生" in txt and "user" in txt, txt[:120])
    check("有重复提示", "重复 key" in txt, txt[:200])
    check("有层级提示", "层级可疑" in txt, txt[:200])
    check("有只读声明", "只读审计" in txt and "不自动删" in txt, txt[-120:])


# ── 3. 工具 / CLI / 路由 ─────────────────────────────
def t3_entries():
    print("[3] 工具 memory_hygiene / CLI /memory audit / 路由")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as R
    load_builtin()
    check("工具 memory_hygiene 已注册",
          callable(R.TOOL_MAP.get("memory_hygiene")))
    out = R.TOOL_MAP["memory_hygiene"](limit=5)
    check("工具输出含重复/只读提示", "重复 key" in out and "只读" in out, out[:120])
    from xlly_harness.cli import cmd_impl
    buf = io.StringIO()
    with redirect_stdout(buf):
        cmd_impl._cmd_memory("audit", "")
    check("CLI /memory audit 有输出", "记忆库卫生" in buf.getvalue(),
          buf.getvalue()[:120])
    from xlly_harness.server import routes_admin as RA
    d = RA.memory_audit({"limit": ["5"]})
    check("路由函数返回 ok", d.get("ok") is True, d)
    app_src = open(os.path.join(ROOT, "xlly_harness", "server", "app.py"),
                   encoding="utf-8").read()
    check("app.py 有 /v1/memory/audit 路由", "/v1/memory/audit" in app_src)
    from xlly_harness.client.api import XllyClient
    check("client.memory_audit 存在",
          callable(getattr(XllyClient, "memory_audit", None)))


# ── 4. 不重名覆盖已有 db 健康工具 ─────────────────────
def t4_no_name_clash():
    print("[4] 名字不冲突：已有 memory_audit（db 体检）保持原实现")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as R
    load_builtin()
    import inspect
    fn = R.TOOL_MAP.get("memory_audit")
    check("memory_audit 仍是 db 体检（detail 参数）",
          "detail" in inspect.signature(fn).parameters, inspect.signature(fn))
    check("memory_hygiene 是卫生审计",
          "limit" in inspect.signature(R.TOOL_MAP["memory_hygiene"]).parameters)


def main():
    print("[*] 记忆库卫生审计（离线）")
    t1_audit()
    t2_format()
    t3_entries()
    t4_no_name_clash()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("记忆库卫生审计测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
