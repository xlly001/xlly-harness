# -*- coding: utf-8 -*-
"""串行工具超时兜底（2026-11-03）回归：声明在 registry.execute 也生效。

背景：`@tool(timeout=...)` 与 `_LONG_TOOL_TIMEOUTS` 此前只有
`agent/parallel_tools` 用，**串行 execute 完全不看** —— 直接调用（内部
trusted 记账、工具互调、路由调用）时卡住的工具会无限期阻塞，声明等于摆设。

口径
----
· 只对「自申报 timeout」或「长跑表里的工具」套守护线程；未声明保持原行为
  （不套线程，避免影响依赖主线程/交互输入的工具）；
· 超时：放弃等待，返回 `[超时] …`（带工具名/上限，明确「不要原样重发」），
  metrics 记 fail + last_error="timeout"；
· 正常/异常路径与原先一致。
"""
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tseq-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agent import parallel_tools as PT  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import metrics as M  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _mk(name, fn, timeout=None):
    R.TOOL_MAP[name] = fn
    if timeout is not None:
        fn._tool_timeout = float(timeout)
    return name


def _clean(name):
    R.TOOL_MAP.pop(name, None)
    M.reset_tool_metrics()


# ── 1. 自申报超时被拦下 ──────────────────────────────
def t1_self_declared():
    print("[1] 自申报 timeout 的慢工具：快速返回 [超时] + metrics fail")
    load_builtin()
    M.reset_tool_metrics()

    def _slow():
        time.sleep(0.6)
        return "终于好了"

    name = _mk("_tseq_slow", _slow, timeout=0.1)
    t0 = time.time()
    try:
        out = R.execute(name, {}, _trusted=True)
        dt = time.time() - t0
        check("返回 [超时]", out.startswith("[超时]"), out[:100])
        check("没有等满 0.6s", dt < 0.4, round(dt, 3))
        check("带工具名与上限", name in out and "0.1" in out, out[:120])
        check("说明任务仍在后台运行", "仍在后台运行" in out, out[:140])
        check("明确不要原样重发", "不要原样重发" in out, out[:160])
        row = [t for t in M.stats()["top"] if t["name"] == name][0]
        check("metrics fail=1", row["fail"] == 1, row)
        check("last_error=timeout", row["last_error"] == "timeout", row)
    finally:
        _clean(name)


# ── 2. 长跑表里的工具也生效 ──────────────────────────
def t2_long_table():
    print("[2] _LONG_TOOL_TIMEOUTS 里的工具：串行路径同样生效")
    load_builtin()
    M.reset_tool_metrics()

    def _slow2():
        time.sleep(0.6)
        return "ok"

    name = _mk("_tseq_table", _slow2)          # 不自申报，只进表
    PT._LONG_TOOL_TIMEOUTS[name] = 0.1
    try:
        t0 = time.time()
        out = R.execute(name, {}, _trusted=True)
        check("[超时] 前缀", out.startswith("[超时]"), out[:80])
        check("快速返回", time.time() - t0 < 0.4, round(time.time() - t0, 3))
    finally:
        PT._LONG_TOOL_TIMEOUTS.pop(name, None)
        _clean(name)


# ── 3. 正常工具不受影响 ──────────────────────────────
def t3_ok():
    print("[3] 声明了 timeout 但很快的工具：正常返回、metrics ok")
    load_builtin()
    M.reset_tool_metrics()

    def _fast(x=1):
        return "快-%s" % x

    name = _mk("_tseq_fast", _fast, timeout=2.0)
    try:
        out = R.execute(name, {"x": 7}, _trusted=True)
        check("返回原值", out == "快-7", out)
        row = [t for t in M.stats()["top"] if t["name"] == name][0]
        check("metrics ok=1 fail=0", row["ok"] == 1 and row["fail"] == 0, row)
    finally:
        _clean(name)


# ── 4. 异常仍走统一格式 ──────────────────────────────
def t4_exc():
    print("[4] 声明 timeout 的工具抛异常：仍走统一错误格式")
    load_builtin()
    M.reset_tool_metrics()

    def _boom():
        raise ValueError("坏掉了")

    name = _mk("_tseq_boom", _boom, timeout=2.0)
    try:
        out = R.execute(name, {}, _trusted=True)
        check("错误格式", "[错误]" in out or "[工具异常]" in out, out[:80])
        check("带异常类型", "ValueError" in out, out[:120])
        row = [t for t in M.stats()["top"] if t["name"] == name][0]
        check("metrics fail=1", row["fail"] == 1, row)
    finally:
        _clean(name)


# ── 5. 未声明的不套线程（主线程执行） ────────────────
def t5_unwrapped():
    print("[5] 未声明 timeout：不套线程（保持原行为）")
    load_builtin()
    seen = {}

    def _probe():
        import threading
        seen["thread"] = threading.current_thread().name
        return "ok"

    name = _mk("_tseq_plain", _probe)
    try:
        out = R.execute(name, {}, _trusted=True)
        check("正常返回", out == "ok", out)
        check("在主线程执行", seen.get("thread") == "MainThread",
              seen.get("thread"))
    finally:
        _clean(name)


# ── 6. 真实声明工具可正常跑 ──────────────────────────
def t6_real():
    print("[6] 真实声明 timeout 的工具（context_cache 30s）可正常执行")
    load_builtin()
    M.reset_tool_metrics()
    check("context_cache 有自申报",
          float(getattr(R.TOOL_MAP["context_cache"], "_tool_timeout", 0)) == 30.0)
    try:
        out = R.execute("context_cache", {"action": "stats"}, _trusted=True)
        check("不报超时", "[超时]" not in out, out[:120])
        row = [t for t in M.stats()["top"] if t["name"] == "context_cache"]
        check("metrics 有记录", bool(row), M.stats())
    finally:
        M.reset_tool_metrics()


def main():
    print("[*] 串行工具超时兜底（离线）")
    t1_self_declared()
    t2_long_table()
    t3_ok()
    t4_exc()
    t5_unwrapped()
    t6_real()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("串行工具超时兜底测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
