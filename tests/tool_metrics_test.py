# -*- coding: utf-8 -*-
"""工具执行指标（2026-11-03）回归：调用/耗时/失败/上限/线程安全/三界面。

口径
----
· `tools/metrics.record()`：每次真正执行记 calls/ok/fail/total_ms/max_ms/
  last_error；`stats(top)` 按调用次数降序（同次数按 max_ms）；
· `registry.execute()` 是唯一出口：成功/异常都记一笔（_trusted 路径同样生效）；
· 上限 200 个工具名（超出淘汰最久未跑的），防热加载把内存撑大；
· `/v1/status.runtime.tools`、TUI 状态视图「工具调用」行、WebUI Health 卡
  （WebUI 由 web-alignment 契约测试覆盖）。
"""
import os
import sys
import tempfile
import threading

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tmet-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import metrics as M  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 1. 记录与排序 ────────────────────────────────────
def t1_record():
    print("[1] record/stats：次数、失败、平均耗时、排序")
    M.reset_tool_metrics()
    M.record("b", 0.02, True)
    M.record("b", 0.04, True)
    M.record("a", 0.10, True)
    M.record("c", 0.01, False, "执行异常")
    s = M.stats(top=10)
    check("tracked=3", s["tracked"] == 3, s)
    names = [t["name"] for t in s["top"]]
    check("按调用次数降序：b 在前", names[0] == "b", names)
    b = s["top"][0]
    check("b calls=2", b["calls"] == 2, b)
    check("b avg=30ms", abs(float(b["avg_ms"]) - 30.0) < 0.01, b)
    c = [t for t in s["top"] if t["name"] == "c"][0]
    check("失败数与 last_error", c["fail"] == 1
          and c["last_error"] == "执行异常", c)
    check("top 参数生效", len(M.stats(top=2)["top"]) == 2)
    M.reset_tool_metrics()
    check("reset 清空", M.stats()["tracked"] == 0, M.stats())


# ── 2. registry.execute 接线 ─────────────────────────
def t2_wiring():
    print("[2] execute 成功/异常都落指标（_trusted 路径）")
    load_builtin()
    R.TOOL_MAP["_metric_probe_ok"] = lambda: "ok"
    R.TOOL_MAP["_metric_probe_bad"] = lambda: (
        _ for _ in ()).throw(RuntimeError("boom"))
    M.reset_tool_metrics()
    try:
        out = R.execute("_metric_probe_ok", {}, _trusted=True)
        check("成功输出", out == "ok", out)
        s = M.stats()
        ok = [t for t in s["top"] if t["name"] == "_metric_probe_ok"][0]
        check("成功计 calls/ok", ok["calls"] == 1 and ok["ok"] == 1, ok)

        out2 = R.execute("_metric_probe_bad", {}, _trusted=True)
        check("异常被格式化成错误串", "[错误]" in out2 or "[工具异常]" in out2,
              out2[:80])
        s2 = M.stats()
        bad = [t for t in s2["top"] if t["name"] == "_metric_probe_bad"][0]
        check("异常计 fail=1", bad["fail"] == 1, bad)
        check("异常记 last_error", bool(bad["last_error"]), bad)
    finally:
        R.TOOL_MAP.pop("_metric_probe_ok", None)
        R.TOOL_MAP.pop("_metric_probe_bad", None)
        M.reset_tool_metrics()


# ── 3. 上限与线程安全 ────────────────────────────────
def t3_limits():
    print("[3] 上限 200；8 线程并发不丢计数")
    M.reset_tool_metrics()
    for i in range(260):
        M.record("tool_%d" % i, 0.001, True)
    s = M.stats(top=0)
    check("跟踪数不超 200", s["tracked"] == 200, s["tracked"])

    M.reset_tool_metrics()
    errs = []

    def _w():
        try:
            for _ in range(50):
                M.record("hot", 0.001, True)
        except Exception as e:                               # noqa: BLE001
            errs.append(e)

    ts = [threading.Thread(target=_w) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    check("无异常", not errs, errs)
    hot = [t for t in M.stats(top=5)["top"] if t["name"] == "hot"][0]
    check("计数完整 400", hot["calls"] == 400, hot)
    M.reset_tool_metrics()


# ── 4. status.runtime.tools + TUI ────────────────────
def t4_surfaces():
    print("[4] status.runtime.tools + TUI「工具调用」行")
    M.reset_tool_metrics()
    M.record("read_file", 0.01, True)
    M.record("read_file", 0.02, True)
    M.record("write_file", 0.5, False, "权限")
    rb = RS._runtime_block()
    tl = rb.get("tools") or {}
    check("runtime 含 tools", isinstance(tl, dict), rb)
    check("含 tracked/top", "tracked" in tl and "top" in tl, tl)
    check("top 有 read_file", any(t["name"] == "read_file"
                                  for t in tl.get("top") or []), tl)

    from types import SimpleNamespace
    from xlly_harness.cli import tui_panels

    class _Cli:
        def status(self, retries=0):
            return {"ctx": {}, "tokens": {}, "runtime": {"tools": tl}}

    class _Me:
        pass

    me = _Me()
    me.client = _Cli()
    me.st = SimpleNamespace(
        dialog=None, version="0.44.6", model="m", session="s", cwd="/tmp",
        branch="main", connected=True, theme="dark", cursor_style="block",
        show_thinking=True, show_tool_detail=False, sidebar=False)
    me.dirty = False
    me._cfg_get = lambda: {}
    tui_panels.PanelsMixin._open_status_view(me)
    row = [it for it in me.st.dialog["items"] if it["label"] == "工具调用"]
    check("TUI 有工具调用行", len(row) == 1,
          [x["label"] for x in me.st.dialog["items"]])
    check("行内带工具名与次数",
          "read_file" in row[0]["note"] and "2次" in row[0]["note"],
          row[0]["note"] if row else "")
    check("失败数也展示", "失败1" in row[0]["note"],
          row[0]["note"] if row else "")
    M.reset_tool_metrics()


def main():
    print("[*] 工具执行指标（离线）")
    t1_record()
    t2_wiring()
    t3_limits()
    t4_surfaces()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("工具执行指标测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
