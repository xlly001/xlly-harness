# -*- coding: utf-8 -*-
"""LLM 最近事件时间线（2026-11-03）回归：环形缓冲 / 上限 / 线程安全 / 三界面。

口径
----
· `llm/client.llm_events(limit)`：时间正序；上限 20（deque maxlen）；
· `llm_stats()["recent"]`：最近 5 条（正序）+ events_total；
· 事件类型 ok / retry / failover / error，带 ts/label/detail；
· `reset_llm_stats()` 同时清事件；
· 多线程写不炸、条数不超上限（锁保护）；
· `status.runtime.llm.recent`、TUI 状态视图「LLM 最近」行、WebUI 时间线
  （WebUI 由 web-alignment 契约测试覆盖）。
"""
import os
import sys
import tempfile
import threading

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-llmev-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.llm import client as C  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 1. 基本形状 / 顺序 / 清空 ─────────────────────────
def t1_shape():
    print("[1] 事件形状、时间正序、reset 清空")
    C.reset_llm_stats()
    check("初始无事件", C.llm_events() == [], C.llm_events())
    C._llm_retry()
    C._llm_failover("b")
    C._llm_ok()
    C._llm_error(RuntimeError("boom"))
    ev = C.llm_events()
    check("四条事件", len(ev) == 4, ev)
    check("顺序为 retry→failover→ok→error",
          [e["kind"] for e in ev] == ["retry", "failover", "ok", "error"], ev)
    check("每条带 ts/label/detail",
          all(e.get("ts") and e.get("label") is not None
              and "detail" in e for e in ev), ev)
    check("failover detail 带目标 provider",
          any("b" in e["detail"] for e in ev if e["kind"] == "failover"), ev)
    check("error detail 带异常类型",
          any("RuntimeError" in e["detail"] for e in ev
              if e["kind"] == "error"), ev)
    C.reset_llm_stats()
    check("reset 清空事件", C.llm_events() == [])


# ── 2. 上限与 recent/events_total ────────────────────
def t2_limit():
    print("[2] 上限 20；recent 最近 5 条；events_total 不超上限")
    C.reset_llm_stats()
    for i in range(30):
        C._llm_retry()
        C._llm_ok()
    all_ev = C.llm_events()
    check("环形缓冲上限 20", len(all_ev) == 20, len(all_ev))
    s = C.llm_stats()
    check("recent 最多 5 条", len(s["recent"]) == 5, s)
    check("recent 是最后 5 条（正序）",
          [e["kind"] for e in s["recent"]]
          == [e["kind"] for e in all_ev[-5:]], (s["recent"], all_ev[-5:]))
    check("events_total 与缓冲一致", s["events_total"] == 20, s["events_total"])
    lim = C.llm_events(limit=3)
    check("limit 参数生效", len(lim) == 3 and lim[-1] is all_ev[-1], lim)


# ── 3. 线程安全 ──────────────────────────────────────
def t3_threads():
    print("[3] 8 线程并发写：不炸、条数不超上限")
    C.reset_llm_stats()
    errs = []

    def _w():
        try:
            for _ in range(50):
                C._llm_retry()
                C._llm_event("ok", "并发")
        except Exception as e:                               # noqa: BLE001
            errs.append(e)

    ts = [threading.Thread(target=_w) for _ in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    check("无异常", not errs, errs)
    check("条数不超上限", len(C.llm_events()) <= 20, len(C.llm_events()))
    check("统计计数完整（retries=400）", C.llm_stats()["retries"] == 400,
          C.llm_stats()["retries"])


# ── 4. status.runtime.llm.recent ─────────────────────
def t4_runtime():
    print("[4] /v1/status.runtime.llm 含 recent 时间线")
    C.reset_llm_stats()
    C._llm_retry()
    C._llm_ok()
    rb = RS._runtime_block()
    lm = rb.get("llm") or {}
    check("llm 块存在", isinstance(lm, dict), rb)
    check("含 recent 列表", isinstance(lm.get("recent"), list), lm)
    check("recent 有事件", len(lm["recent"]) >= 2, lm.get("recent"))
    check("事件带 label", all("label" in e for e in lm["recent"]),
          lm.get("recent"))


# ── 5. TUI 状态视图「LLM 最近」行 ────────────────────
def t5_tui():
    print("[5] TUI 状态视图显示最近事件（最多 3 条）")
    from types import SimpleNamespace
    from xlly_harness.cli import tui_panels
    recent = [{"ts": "07:00:0%d" % i, "kind": "retry", "label": "重试",
               "detail": ""} for i in range(5)]

    class _Cli:
        def status(self, retries=0):
            return {"ctx": {}, "tokens": {},
                    "runtime": {"llm": {"retries": 5, "failovers": 1,
                                        "errors": 0, "recent": recent}}}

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
    row = [it for it in me.st.dialog["items"] if "LLM 最近" in it["label"]]
    check("有「LLM 最近」行", len(row) == 1, [x["label"] for x in
                                              me.st.dialog["items"]])
    note = row[0]["note"] if row else ""
    check("只显示最近 3 条", note.count("重试") == 3, note)
    check("带时间", "07:00:04" in note and "07:00:02" in note, note)


def main():
    print("[*] LLM 最近事件时间线（离线）")
    t1_shape()
    t2_limit()
    t3_threads()
    t4_runtime()
    t5_tui()
    C.reset_llm_stats()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("LLM 最近事件时间线测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
