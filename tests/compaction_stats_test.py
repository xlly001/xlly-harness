# -*- coding: utf-8 -*-
"""压缩可观测（2026-11-03）回归：stats / status.runtime.compaction / TUI 展示。

口径
----
· `compact.stats()`：compactions / fact_compensated / last_saved_chars / last_ts /
  pins；`reset_stats()` 只清统计不动 pins；
· `routes_status._runtime_block()` 增 `compaction` 块（旧服务端/异常时缺字段）；
· TUI `/context` 面板显示「已压缩 N 次 · 结论 X 条 · 事实 Y 条（最近省 Z）」；
· WebUI Health 卡由 web-alignment 契约测试覆盖。

纯离线：monkeypatch `_call_llm`。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-cstat-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import compact as C  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _history():
    return [
        {"role": "system", "content": "你是助手"},
        {"role": "user", "content": "修 xlly_harness/agent/loop.py，不要动 tests"},
        {"role": "assistant", "content": "报 ValueError，根因在 context.py"},
        {"role": "tool", "content": "TimeoutError: 超时"},
        {"role": "user", "content": "继续"},
        {"role": "assistant", "content": "好"},
    ]


def _run_compact(summary):
    orig_llm, orig_replay = C._call_llm, C._replay_enabled
    C._replay_enabled = lambda: False
    C._call_llm = lambda messages, tools=None: summary
    try:
        h = _history()
        ok = C.compact_history(h, force=True)
        return ok, h
    finally:
        C._call_llm, C._replay_enabled = orig_llm, orig_replay


# ── 1. stats 形状与复位 ──────────────────────────────
def t1_shape():
    print("[1] stats 字段齐全；reset_stats 清统计不动 pins")
    C.clear_pins()
    C.reset_stats()
    s = C.stats()
    for k in ("compactions", "fact_compensated", "last_saved_chars",
              "last_ts", "pins"):
        check("有字段 %s" % k, k in s, s)
    check("初始全 0", s["compactions"] == 0 and s["fact_compensated"] == 0
          and s["last_saved_chars"] == 0 and s["pins"] == 0, s)
    C.add_pin("手动结论")
    C.reset_stats()
    check("reset 不清 pins", C.stats()["pins"] == 1, C.stats())
    C.clear_pins()


# ── 2. 一次压缩：计数 / 补回 / 节省 / 钉住 ────────────
def t2_after_compact():
    print("[2] 压缩后：次数+1、补回数+1、节省>=0、pins>=1")
    C.clear_pins()
    C.reset_stats()
    ok, h = _run_compact("完成了一些修改，测试通过")
    s = C.stats()
    check("压缩成功", ok is True, ok)
    check("compactions=1", s["compactions"] == 1, s)
    check("补回事实 >=1（路径/异常被补回）", s["fact_compensated"] >= 1, s)
    check("last_saved_chars >= 0", s["last_saved_chars"] >= 0, s)
    check("last_ts > 0", float(s["last_ts"]) > 0, s)
    check("钉住结论 >=1", s["pins"] >= 1, s)
    check("摘要里确有补回块",
          "[压缩保留事实 · 自动补回]" in
          "\n".join(str(m.get("content") or "") for m in h))


# ── 3. 累加：第二次压缩继续累计 ──────────────────────
def t3_accumulate():
    print("[3] 第二次压缩：次数/补回累加")
    before = C.stats()
    _run_compact("完成了一些修改，测试通过")
    after = C.stats()
    check("compactions 累加", after["compactions"] == before["compactions"] + 1,
          (before, after))
    check("补回累加", after["fact_compensated"]
          >= before["fact_compensated"] + 1, (before, after))


# ── 4. status.runtime.compaction ─────────────────────
def t4_status():
    print("[4] _runtime_block 增 compaction 块")
    C.reset_stats()
    rb = RS._runtime_block()
    check("有 compaction", isinstance(rb.get("compaction"), dict), rb)
    cp = rb.get("compaction") or {}
    for k in ("compactions", "pins", "fact_compensated", "last_saved_chars"):
        check("compaction 含 %s" % k, k in cp, cp)


# ── 5. TUI /context 展示 ─────────────────────────────
def t5_tui():
    print("[5] TUI /context 面板显示压缩统计")
    from types import SimpleNamespace
    from xlly_harness.cli import tui_panels

    class _Cli:
        def status(self, retries=0):
            return {"ctx": {"chars": 100, "budget": 1000, "window": 1000},
                    "runtime": {"compaction": {"compactions": 3, "pins": 2,
                                               "fact_compensated": 1,
                                               "last_saved_chars": 500}}}

    class _Me:
        pass

    me = _Me()
    me.client = _Cli()
    me.st = SimpleNamespace(ctx_chars=100, ctx_budget=1000, ctx_window=1000,
                            ctx_system=0, ctx_tools=0, ctx_ratio=10.0,
                            ctx_source="window", dialog=None)
    me.dirty = False
    tui_panels.PanelsMixin._open_context(me)
    labels = [it["label"] for it in me.st.dialog["items"]]
    check("面板含压缩行", any("已压缩" in x for x in labels), labels)
    row = [it for it in me.st.dialog["items"] if "已压缩" in it["label"]][0]
    check("数字来自 runtime.compaction",
          "3 次" in row["note"] and "结论 2 条" in row["note"]
          and "事实 1 条" in row["note"], row["note"])


def main():
    print("[*] 压缩可观测（离线）")
    t1_shape()
    t2_after_compact()
    t3_accumulate()
    t4_status()
    t5_tui()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("压缩可观测测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
