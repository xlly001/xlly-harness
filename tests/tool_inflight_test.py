# -*- coding: utf-8 -*-
"""在途工具互斥（2026-11-03）回归：超时后台还在跑的工具不许被重发第二遍。

背景
----
超时只是放弃等待（Python 杀不掉线程），长任务仍在后台跑。模型/用户再发
同一个长任务就会真的干两遍（目录同步/全盘扫描尤其危险）。口径：

  · 只对**声明了 timeout** 的工具生效；未声明快工具保持并发自由；
  · 第一次超时后登记在途；在途期间同名调用快速返回 `[忙碌]`（不排队不重跑）；
  · 后台线程真正结束后自动解除（可再次调用）；
  · 登记超过 limit+300s 视为泄漏，读取时兜底清理；
  · `/v1/status.runtime.tools.inflight`、TUI/WebUI 可见（WebUI 契约测试覆盖）。
"""
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-tif-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import inflight as IF  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import metrics as M  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []
_done = {"n": 0}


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


# ── 1. 第一次超时，第二次被拒 ────────────────────────
def t1_busy():
    print("[1] 慢工具第一次超时；在途期间第二次调用 -> [忙碌]（不重跑）")
    load_builtin()
    IF.reset_inflight()
    M.reset_tool_metrics()
    runs = {"n": 0}

    def _slow():
        runs["n"] += 1
        if runs["n"] < 2:          # 第一次真的慢（触发超时）；之后快
            time.sleep(0.6)
        return "慢完成"

    name = _mk("_tif_slow", _slow, timeout=0.1)
    try:
        out1 = R.execute(name, {}, _trusted=True)
        check("第一次 [超时]", out1.startswith("[超时]"), out1[:80])
        check("后台只跑了一次（尚未被重发）", runs["n"] == 1, runs)
        t0 = time.time()
        out2 = R.execute(name, {}, _trusted=True)
        dt = time.time() - t0
        check("第二次 [忙碌]", out2.startswith("[忙碌]"), out2[:100])
        check("快速返回", dt < 0.2, round(dt, 3))
        check("没有第二次真正执行", runs["n"] == 1, runs)
        snap = IF.snapshot()
        check("snapshot 里有它", any(x["name"] == name for x in snap), snap)
        row = [t for t in M.stats()["top"] if t["name"] == name][0]
        check("metrics 记 busy", row["last_error"] == "busy", row)
        check("fail 计 2（超时+忙碌）", row["fail"] >= 2, row)
        # 等后台线程真正结束 -> 自动解除
        time.sleep(0.7)
        check("线程结束后不在途", IF.running(name) is None, IF.snapshot())
        out3 = R.execute(name, {}, _trusted=True)
        check("解除后可再次调用（这次没超时）", out3 == "慢完成", out3[:80])
        check("真实执行了第二次", runs["n"] == 2, runs)
    finally:
        R.TOOL_MAP.pop(name, None)
        IF.reset_inflight()
        M.reset_tool_metrics()


# ── 2. 未声明 timeout 的工具不受影响 ─────────────────
def t2_plain():
    print("[2] 未声明 timeout：并发调用不被在途拦截")
    load_builtin()
    IF.reset_inflight()

    def _fast():
        return "ok"

    name = _mk("_tif_plain", _fast)
    try:
        check("第一次 ok", R.execute(name, {}, _trusted=True) == "ok")
        check("第二次也 ok", R.execute(name, {}, _trusted=True) == "ok")
        check("没有在途登记", IF.running(name) is None)
    finally:
        R.TOOL_MAP.pop(name, None)


# ── 3. 泄漏兜底清理 ──────────────────────────────────
def t3_expire():
    print("[3] 登记超过 limit+300s 视为泄漏：读取时自动清掉")
    IF.reset_inflight()
    IF.begin("_tif_leak", 10)
    with IF._LOCK:
        IF._RUNNING["_tif_leak"]["started"] = time.time() - (10 + 301)
    check("running() 视为不在途", IF.running("_tif_leak") is None)
    check("snapshot 不包含过期项",
          not any(x["name"] == "_tif_leak" for x in IF.snapshot()), IF.snapshot())
    check("过期登记已被移除", "_tif_leak" not in IF._RUNNING)
    IF.reset_inflight()


# ── 4. snapshot 形状 ─────────────────────────────────
def t4_snapshot():
    print("[4] snapshot 字段：name/started/limit/running_s")
    IF.reset_inflight()
    IF.begin("_tif_a", 30, "args")
    try:
        s = IF.snapshot()
        check("有一条", len(s) == 1, s)
        for k in ("name", "started", "limit", "running_s"):
            check("含 %s" % k, k in s[0], s)
        check("running_s >= 0", float(s[0]["running_s"]) >= 0, s)
    finally:
        IF.reset_inflight()


# ── 5. status.runtime.tools.inflight ─────────────────
def t5_runtime():
    print("[5] status.runtime.tools.inflight + TUI 在途提示")
    IF.reset_inflight()
    IF.begin("_tif_x", 60)
    try:
        rb = RS._runtime_block()
        tl = rb.get("tools") or {}
        il = tl.get("inflight")
        check("runtime tools 带 inflight", isinstance(il, list), tl)
        check("inflight 含登记项",
              any(x.get("name") == "_tif_x" for x in il), il)
    finally:
        IF.reset_inflight()


def main():
    print("[*] 在途工具互斥（离线）")
    t1_busy()
    t2_plain()
    t3_expire()
    t4_snapshot()
    t5_runtime()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("在途工具互斥测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
