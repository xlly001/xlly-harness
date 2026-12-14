# -*- coding: utf-8 -*-
"""记忆关系图只读视图（2026-11-03 三界面对齐）回归。

口径
----
· `GET /v1/memory/graph`：不给 q 返回快照（entities/relations/stats），给 q 返回
  1-hop（results 带 depth/via/rel/mentions）；limit 1~500；异常返回 {"error"}；
· 逻辑抽到 `routes_admin.memory_graph_view(qs)`（原来内联在 app.py，无法单测）；
· CLI `/memory graph`、工具 memory_graph、WebUI 记忆页同一份数据。

纯离线、临时数据根（graph.db 随 config.ROOT_DIR 走）。
"""
import atexit
import io
import os
import sys
import tempfile
from contextlib import redirect_stdout

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-gapi-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness import config  # noqa: E402
from xlly_harness.memory import graph  # noqa: E402
from xlly_harness.server import routes_admin as RA  # noqa: E402
from xlly_harness.storage import sqlite_conn  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.new = track(tempfile.mkdtemp(prefix="xlly-gapi-env-"))
        config.ROOT_DIR = self.new
        graph.init()
        msgs = [
            {"role": "user", "content": "请修 build.py 的构建错误"},
            {"role": "assistant", "content": "结论：根因是 build.py 缺少依赖",
             "tool_calls": [{"function": {"name": "read_file", "arguments":
                                          "{\"path\": \"build.py\"}"}}]},
        ]
        graph.record_messages("s1", 1, msgs)
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        # 关系库连接按路径常驻（sqlite_conn.get），不先关掉则 Windows 上删不掉
        # memory_graph.db（WinError 32），env 目录会整个留在盘上。
        sqlite_conn.close_all()
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


# ── 1. 快照 ──────────────────────────────────────────
def t1_snapshot():
    print("[1] 快照：entities/relations/stats")
    with _Env():
        d = RA.memory_graph_view({})
        check("无 error", "error" not in d, d)
        check("有 entities 且 >=2", len(d.get("entities") or []) >= 2, d)
        check("有 relations 且 >=1", len(d.get("relations") or []) >= 1, d)
        check("有 stats", isinstance(d.get("stats"), dict), d.get("stats"))


# ── 2. 1-hop 查询 ────────────────────────────────────
def t2_query():
    print("[2] 1-hop：results 形状 / depth / via")
    with _Env():
        d = RA.memory_graph_view({"q": ["build.py"], "limit": ["10"]})
        check("回带 query", d.get("query") == "build.py", d.get("query"))
        rs = d.get("results") or []
        check("有结果", len(rs) >= 1, rs)
        first = rs[0]
        check("命中实体在前（depth=0）",
              first.get("name") == "build.py" and first.get("depth") == 0, first)
        check("1-hop 邻居带 via",
              any(r.get("depth") == 1 and r.get("via") for r in rs), rs)
        check("实体带 kind", all(r.get("kind") for r in rs), rs)
        check("带 mentions", all("mentions" in r for r in rs), rs)


# ── 3. limit 夹取 / 异常兜底 ─────────────────────────
def t3_robust():
    print("[3] limit 非法/超大不抛；模块异常返回 error 不炸")
    with _Env():
        d = RA.memory_graph_view({"q": ["build.py"], "limit": ["abc"]})
        check("非法 limit 回退", "error" not in d and d.get("results"), d)
        d2 = RA.memory_graph_view({"q": ["build.py"], "limit": ["99999"]})
        check("超大 limit 不抛", "error" not in d2, d2)
        old = graph.snapshot
        graph.snapshot = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            d3 = RA.memory_graph_view({})
        finally:
            graph.snapshot = old
        check("模块异常 -> {'error'}", "boom" in str(d3.get("error")), d3)


# ── 4. 三界面入口 ────────────────────────────────────
def t4_entries():
    print("[4] 路由 / client / CLI / 工具")
    app_src = open(os.path.join(ROOT, "xlly_harness", "server", "app.py"),
                   encoding="utf-8").read()
    check("app.py 路由走 routes_admin.memory_graph_view",
          "/v1/memory/graph" in app_src
          and "memory_graph_view" in app_src)
    from xlly_harness.client.api import XllyClient
    check("client.memory_graph 存在",
          callable(getattr(XllyClient, "memory_graph", None)))
    from xlly_harness.cli import cmd_impl
    with _Env():
        buf = io.StringIO()
        with redirect_stdout(buf):
            cmd_impl._cmd_memory("graph", "build.py")
        out = buf.getvalue()
        check("CLI /memory graph 有输出", "build.py" in out, out[:160])
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as R
    load_builtin()
    check("工具 memory_graph 已注册", callable(R.TOOL_MAP.get("memory_graph")))


def main():
    print("[*] 记忆关系图只读视图（离线）")
    t1_snapshot()
    t2_query()
    t3_robust()
    t4_entries()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("记忆关系图视图测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
