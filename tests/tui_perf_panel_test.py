# -*- coding: utf-8 -*-
"""TUI 性能面板 `/perf`（2026-11-03）的离线回归。

口径
----
· `/perf` 打开一个一屏摘要：轮次/总耗时、模型 vs 工具占比、工具排行、最慢单次；
· 数据源与 `/trace stats` 相同（trace/stats），不经过服务端；
· 命令登记齐全：CLI_NATIVE 映射、HELP_ITEMS 说明、CORE_CMDS 首层可见；
· 没有轨迹时给「没有数据」而不是空白。

纯离线：临时数据根 + 本地 trace 文件。
"""
import os
import sys
import tempfile
import time
import types

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tuiperf-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.trace import recorder as R  # noqa: E402
from xlly_harness.cli import tui_catalog as CAT  # noqa: E402
from xlly_harness.cli import tui_app as V  # noqa: E402
from xlly_harness.cli import tui_panels as P  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _fake_app():
    st = V.State()
    app = types.SimpleNamespace(st=st, dirty=False,
                                _notice=lambda *a, **k: None)
    return app


def _make_trace():
    R.start_trace("perf-panel")
    with R.span("tool.read_file", kind="tool", meta={"tool": "read_file"}):
        time.sleep(0.03)
    with R.span("model.turn", kind="llm", meta={"step": 1}):
        time.sleep(0.02)
    R.end_trace()


# ── 1. 面板内容 ────────────────────────────────────────
def t1_panel():
    print("[1] /perf 面板：占比 / 排行 / 最慢")
    _make_trace()
    app = _fake_app()
    P.PanelsMixin._open_perf(app)
    dlg = app.st.dialog
    check("对话框是 perf", dlg and dlg.get("kind") == "perf", dlg and dlg.get("kind"))
    check("标题带时间窗", "性能摘要" in str(dlg.get("title")), dlg.get("title"))
    labels = [it["label"] for it in dlg["items"]]
    notes = [it["note"] for it in dlg["items"]]
    check("有模型/工具占比行",
          any(x == "模型" for x in labels) and any(x == "工具" for x in labels),
          labels)
    check("占比不是 0 总和", any("（" in n and "%" in n for n in notes), notes)
    check("有工具排行（read_file）",
          any("read_file" in x for x in labels), labels)
    check("有最慢单次", any(x.startswith("最慢") for x in labels), labels)
    check("有 ms 数值", any("ms" in n for n in notes), notes[:3])


# ── 2. 空数据 ───────────────────────────────────────────
def t2_empty():
    print("[2] 没有轨迹时给「没有数据」")
    from xlly_harness.trace import stats as TS
    old = TS.collect
    TS.collect = lambda days=1: {"turns": 0, "total_ms": 0, "tools": {},
                                 "llm": {"calls": 0, "total_ms": 0,
                                         "tokens": 0, "errors": 0},
                                 "slowest": []}
    try:
        app = _fake_app()
        P.PanelsMixin._open_perf(app)
        labels = [it["label"] for it in app.st.dialog["items"]]
        check("有「没有数据」", "没有数据" in labels, labels)
    finally:
        TS.collect = old


# ── 3. 命令登记 ─────────────────────────────────────────
def t3_registration():
    print("[3] /perf 命令登记齐全")
    check("CLI_NATIVE 映射", CAT.CLI_NATIVE.get("/perf") == "perf",
          CAT.CLI_NATIVE.get("/perf"))
    check("HELP_ITEMS 有说明",
          any(k == "/perf" and "性能" in str(v) for k, v in CAT.HELP_ITEMS),
          [k for k, _ in CAT.HELP_ITEMS if k == "/perf"])
    check("CORE_CMDS 首层可见", "/perf" in CAT.CORE_CMDS)


def main():
    print("[*] TUI 性能面板（离线）")
    t1_panel()
    t2_empty()
    t3_registration()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("TUI 性能面板测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
