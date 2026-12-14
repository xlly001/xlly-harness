# -*- coding: utf-8 -*-
"""trace 性能摘要（2026-11-03）的离线回归。

口径
----
· collect() 除工具/LLM 聚合外，新增 `slowest`（单次最慢 Top，工具与模型都在内）；
· render() 增加「耗时占比（模型 vs 工具）」与「最慢单次 TopN」；
· `/trace stats [--days N]` 走同一份 render；
· summary() 机器可读结果新增 `slowest_spans`。

纯离线：临时数据根 + 本地 trace 文件，不调模型。
"""
import io
import os
import sys
import tempfile
import time
from contextlib import redirect_stdout

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tstats-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.trace import recorder as R  # noqa: E402
from xlly_harness.trace import stats as S  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _make_trace():
    tid = R.start_trace("stats-test")
    with R.span("tool.read_file", kind="tool", meta={"tool": "read_file"}):
        time.sleep(0.03)
    with R.span("tool.run_shell", kind="tool", meta={"tool": "run_shell"}):
        time.sleep(0.01)
    with R.span("model.turn", kind="llm", meta={"step": 1}):
        time.sleep(0.02)
    R.end_trace()
    return tid


# ── 1. collect 聚合 ────────────────────────────────────
def t1_collect():
    print("[1] collect：工具/模型聚合 + slowest")
    tid = _make_trace()
    rows = R.load_trace(tid)
    check("trace 有 span", sum(1 for r in rows if r["type"] == "span_start") == 3)
    s = S.collect(1)
    check("轮次 >=1", s["turns"] >= 1, s["turns"])
    check("read_file 1 次", s["tools"].get("read_file", {}).get("calls") == 1,
          s["tools"])
    check("run_shell 1 次", s["tools"].get("run_shell", {}).get("calls") == 1)
    check("模型调用 1 次（kind=llm）", s["llm"]["calls"] == 1, s["llm"])
    slow = s.get("slowest") or []
    check("slowest 非空且按耗时降序",
          bool(slow) and all(slow[i][0] >= slow[i + 1][0]
                             for i in range(len(slow) - 1)), slow)
    kinds = {k for _ms, k, _n in slow}
    check("slowest 同时含 tool 与 llm", kinds == {"tool", "llm"}, kinds)


# ── 2. render 摘要 ─────────────────────────────────────
def t2_render():
    print("[2] render：耗时占比 + 最慢单次 Top")
    buf = io.StringIO()
    with redirect_stdout(buf):
        S.render(1)
    out = buf.getvalue()
    # [2026-11-03 预算收口] 占比信息并进了「总耗时」行（不再单起「耗时占比」
    # 标题行，避免加 print 调用数）；断言改成「同一行里同时有模型/工具百分比」。
    _line = next((ln for ln in out.splitlines() if "总耗时" in ln), "")
    check("总耗时行含占比", "模型" in _line and "工具" in _line
          and "%" in _line, _line)
    check("有最慢单次", "最慢单次" in out)
    check("占比含模型与工具", "模型" in out and "工具" in out)
    check("工具排行仍在", "工具调用排行" in out)


# ── 3. summary 机器可读 ────────────────────────────────
def t3_summary():
    print("[3] summary：新增 slowest_spans")
    sm = S.summary(1)
    check("有 slowest_spans", isinstance(sm.get("slowest_spans"), list)
          and bool(sm["slowest_spans"]), sm.get("slowest_spans"))
    if sm["slowest_spans"]:
        it = sm["slowest_spans"][0]
        check("字段齐全", {"kind", "name", "ms"} <= set(it), it)


# ── 4. /trace stats 入口 ───────────────────────────────
def t4_cli():
    print("[4] /trace stats 走同一份摘要")
    from xlly_harness.cli import slash_commands as SC
    buf = io.StringIO()
    with redirect_stdout(buf):
        SC._slash_trace_cmd("/trace", "/trace stats --days 1")
    out = buf.getvalue()
    check("输出性能统计", "性能统计" in out, out[:200])
    from xlly_harness.cli import slash_commands as SC2
    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        SC2._slash_trace_cmd("/trace", "/trace")
    check("列表页提示 stats 入口", "stats" in buf2.getvalue(),
          buf2.getvalue()[-200:])
    check("不是未处理", SC._slash_trace_cmd("/trace", "/trace stats") is not SC._UNHANDLED)


def main():
    print("[*] trace 性能摘要（离线）")
    t1_collect()
    t2_render()
    t3_summary()
    t4_cli()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("trace 性能摘要测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
