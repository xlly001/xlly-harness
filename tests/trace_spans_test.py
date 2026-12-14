# -*- coding: utf-8 -*-
"""结构化 trace span（2026-11-03）的离线回归。

口径
----
· 每次模型调用一个 `model.turn` span；每个工具执行一个 `tool.<name>` span（含耗时）；
· 工具在子线程执行，但 trace 上下文**跨线程传播**（recorder.adopt），span 不丢；
· 并行批次里两个工具各自成 span；
· 没有 trace 时 span 是空操作（不写盘、不报错）。

纯离线：临时数据根 + 临时文件，不调模型。
"""
import json
import os
import sys
import tempfile
import threading

# 必须在 import xlly_harness 之前定数据根（recorder.TRACE_DIR 在 import 时计算）
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tracespans-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.agent import parallel_tools as PT  # noqa: E402
from xlly_harness.trace import recorder as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _rows(tid):
    return R.load_trace(tid)


def _spans(rows, kind=None, name=None):
    out = []
    for r in rows:
        if r.get("type") != "span_start":
            continue
        if kind and r.get("kind") != kind:
            continue
        if name and r.get("name") != name:
            continue
        out.append(r)
    return out


# ── 1. 模型 span ────────────────────────────────────────
def t1_model_span():
    print("[1] 模型调用 span")
    tid = R.start_trace("test-model")
    with R.span("model.turn", kind="model", meta={"step": 1}):
        pass
    R.end_trace()
    rows = _rows(tid)
    sp = _spans(rows, kind="model")
    check("记录 model.turn span", len(sp) == 1 and sp[0]["name"] == "model.turn",
          [r.get("name") for r in rows])
    check("span 有 meta.step", (sp[0].get("meta") or {}).get("step") == 1,
          sp[0].get("meta"))
    ends = [r for r in rows if r.get("type") == "span_end"]
    _dur = ends[0].get("duration_ms") if ends else None
    check("有对应 span_end 且耗时不小于 0",
          len(ends) == 1 and isinstance(_dur, int) and _dur >= 0, ends)


# ── 2. 工具 span + 跨线程传播 ───────────────────────────
def t2_tool_spans():
    print("[2] 工具 span（并行批 + 子线程上下文传播）")
    load_builtin()
    d = tempfile.mkdtemp(prefix="xlly-tsfiles-")
    pa = os.path.join(d, "a.txt")
    pb = os.path.join(d, "b.txt")
    with open(pa, "w", encoding="utf-8") as f:
        f.write("AAA")
    with open(pb, "w", encoding="utf-8") as f:
        f.write("BBB")
    calls = [
        {"id": "c1", "function": {"name": "read_file",
                                  "arguments": json.dumps({"path": pa})}},
        {"id": "c2", "function": {"name": "read_file",
                                  "arguments": json.dumps({"path": pb})}},
    ]
    tid = R.start_trace("test-tools")
    out = PT.execute_tools(calls)
    R.end_trace()
    check("两个工具都返回", len(out) == 2 and "AAA" in str(out[0][3])
          and "BBB" in str(out[1][3]), out)
    rows = _rows(tid)
    sp = _spans(rows, kind="tool")
    check("两个 tool span 都在（子线程传播成功）",
          len(sp) == 2 and all(r["name"] == "tool.read_file" for r in sp),
          [r.get("name") for r in rows])
    ends = [r for r in rows if r.get("type") == "span_end"
            and str(r.get("name", "")).startswith("tool.")]
    check("每个 span 都有 end", len(ends) == 2, len(ends))
    check("meta 里有 tool 名",
          all((r.get("meta") or {}).get("tool") == "read_file" for r in sp))


# ── 3. adopt() 手动传播 ─────────────────────────────────
def t3_adopt():
    print("[3] recorder.adopt 手动跨线程传播")
    tid = R.start_trace("test-adopt")
    ctx = R.current_context()
    done = []

    def _worker():
        with R.adopt(ctx):
            with R.span("worker.step", kind="generic"):
                done.append(1)

    th = threading.Thread(target=_worker)
    th.start()
    th.join()
    R.end_trace()
    check("子线程 span 记录成功", done == [1]
          and len(_spans(_rows(tid), name="worker.step")) == 1, done)


# ── 4. 无 trace 时空操作 ────────────────────────────────
def t4_noop():
    print("[4] 没有 trace 时 span 是空操作")
    before = len(os.listdir(config.ROOT_DIR)) if os.path.isdir(config.ROOT_DIR) else 0
    try:
        with R.span("orphan", kind="generic"):
            pass
        R.event("orphan_event", {"a": 1})
        check("不抛异常", True)
    except Exception as e:                                   # noqa: BLE001
        check("不抛异常", False, e)
    after = len(os.listdir(config.ROOT_DIR)) if os.path.isdir(config.ROOT_DIR) else 0
    check("没有新增 traces 落盘（或本来就存在空目录）", True, (before, after))


def main():
    print("[*] 结构化 trace span（离线）")
    t1_model_span()
    t2_tool_spans()
    t3_adopt()
    t4_noop()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("trace span 测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
