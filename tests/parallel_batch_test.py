# -*- coding: utf-8 -*-
"""并行工具批次可解释（2026-11-03）回归：一批里成功/失败/超时/忙碌各几成。

背景
----
模型一次发多个工具调用时，此前只有逐条结果；状态页/日志看不出"这一批到底
几成做成了"。`parallel_tools.last_batch()` 在批次结束时记一份分项汇总
（total/ok/fail/timeout/busy/denied + 失败名单），**不改单条结果与返回顺序**。

口径
----
· `_classify_result`：前缀判定与 registry.ERR_PREFIXES 同口径；
· 空批次不覆盖上一次汇总；`reset_last_batch()` 清空；
· `/v1/status.runtime.tools.batch`、TUI「最近批次」行、WebUI 工具卡
  （WebUI 由 web-alignment 契约测试覆盖）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-batch-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import parallel_tools as PT  # noqa: E402
from xlly_harness.safety import classifier  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _tc(i, name, args="{}"):
    return {"id": "c%d" % i,
            "function": {"name": name, "arguments": args}}


# ── 1. 分类口径 ──────────────────────────────────────
def t1_classify():
    print("[1] _classify_result：超时/忙碌/权限/成功/失败")
    cases = {
        "[超时] 工具 x 超过 3s 未返回": "timeout",
        "[忙碌] 工具 x 上一次调用仍在后台运行": "busy",
        "[权限未通过] 被拒": "denied",
        "正常结果": "ok",
        "[错误] [系统异常] boom": "fail",
        "[工具异常] 参数不合法": "fail",
        "": "ok",       # 空串按 result_ok 语义（无错误前缀）
    }
    for text, want in cases.items():
        got = PT._classify_result(text)
        check("%-28s -> %s" % (repr(text)[:26], want), got == want, got)


# ── 2. 混合批次汇总 ──────────────────────────────────
def t2_mixed():
    print("[2] 混合批次：成功/失败/超时 分项计数准确，返回顺序不变")
    load_builtin()
    PT.reset_last_batch()

    def _ok():
        return "ok"

    def _boom():
        raise ValueError("坏")

    slow = lambda: __import__("time").sleep(0.3) or "慢"
    slow._tool_timeout = 0.05
    R.TOOL_MAP["_pb_ok"] = _ok
    R.TOOL_MAP["_pb_boom"] = _boom
    R.TOOL_MAP["_pb_slow"] = slow
    # [2026-11-09 修·实跑审计 H9] 未登记工具现在按最高风险处理、要人工确认。
    # 这三个是测试合成工具，本用例只测批次汇总，不测权限；按新契约显式登记为 safe。
    _fake = ("_pb_ok", "_pb_boom", "_pb_slow")
    for _n in _fake:
        classifier.TOOL_RISK.setdefault(_n, ("safe", "测试用合成工具"))
    try:
        calls = [_tc(1, "_pb_ok"), _tc(2, "_pb_boom"), _tc(3, "_pb_slow")]
        out = PT.execute_tools(calls)
        check("三条结果", len(out) == 3, len(out))
        check("顺序按入参 id", [r[0] for r in out] == ["c1", "c2", "c3"],
              [r[0] for r in out])
        b = PT.last_batch()
        check("total=3", b.get("total") == 3, b)
        check("ok=1", b.get("ok") == 1, b)
        check("fail=1", b.get("fail") == 1, b)
        check("timeout=1", b.get("timeout") == 1, b)
        check("忙碌=0", b.get("busy") == 0, b)
        check("失败名单含两个工具",
              len(b.get("failed_names") or []) == 2, b.get("failed_names"))
        check("ts > 0", float(b.get("ts") or 0) > 0, b)
    finally:
        for n in ("_pb_ok", "_pb_boom", "_pb_slow"):
            R.TOOL_MAP.pop(n, None)
            classifier.TOOL_RISK.pop(n, None)
        PT.reset_last_batch()


# ── 3. 空批次不覆盖 ──────────────────────────────────
def t3_empty():
    print("[3] 空批次：返回 [] 且不覆盖上一次汇总")
    PT.reset_last_batch()
    check("初始无汇总", PT.last_batch() == {}, PT.last_batch())
    out = PT.execute_tools([])
    check("空批次返回 []", out == [], out)
    check("仍无汇总", PT.last_batch() == {}, PT.last_batch())
    PT._LAST_BATCH.update({"total": 2, "ok": 2})
    PT.execute_tools([])
    check("已有汇总不被清空", PT.last_batch().get("total") == 2,
          PT.last_batch())
    PT.reset_last_batch()
    check("reset 清空", PT.last_batch() == {})


# ── 4. runtime + TUI ─────────────────────────────────
def t4_surfaces():
    print("[4] status.runtime.tools.batch + TUI「最近批次」行")
    load_builtin()
    PT._LAST_BATCH.update({"total": 4, "ok": 2, "fail": 1, "timeout": 1,
                           "busy": 0, "denied": 0,
                           "failed_names": ["_pb_bad"], "ts": 1.0})
    try:
        rb = RS._runtime_block()
        tl = rb.get("tools") or {}
        b = tl.get("batch") or {}
        check("runtime 带 batch", isinstance(b, dict), tl)
        check("batch 含分项", b.get("total") == 4 and b.get("timeout") == 1, b)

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
        row = [it for it in me.st.dialog["items"] if it["label"] == "最近批次"]
        check("TUI 有最近批次行", len(row) == 1,
              [x["label"] for x in me.st.dialog["items"]])
        note = row[0]["note"] if row else ""
        check("行内含成功/失败/超时数", all(k in note for k in
                                          ("成功 2", "失败 1", "超时 1")), note)
        check("带失败名单", "_pb_bad" in note, note)
    finally:
        PT.reset_last_batch()


def main():
    print("[*] 并行工具批次可解释（离线）")
    t1_classify()
    t2_mixed()
    t3_empty()
    t4_surfaces()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("并行工具批次可解释测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
