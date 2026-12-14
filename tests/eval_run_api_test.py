# -*- coding: utf-8 -*-
"""界面触发离线评测（2026-11-03 评测驱动 6）。

口径
----
· `POST /v1/eval/run` → routes_admin.eval_run()：
  服务端跑 `eval all`（离线、约 1–4s），落盘 `<数据根>/eval/eval-all.json`；
  **单飞锁**：同时只允许一次，忙时立刻返回 {ok:False, busy:True, hint}（不排队、
  不阻塞请求线程）；失败结构化返回 {ok:False, error}；
· 一份实现：routes_admin 与 CLI `_cmd_all` 都走 `eval/all.run_all`（防漂移）；
· 三界面：CLI `xlly eval all`、TUI `/eval` 面板按 r、WebUI Health「运行评测」按钮。

纯离线。
"""
import atexit
import json
import os
import sys
import tempfile
import threading
import time

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-evrun-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness import config  # noqa: E402
from xlly_harness.server import routes_admin as RA  # noqa: E402
from xlly_harness.eval import baseline as BL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.new = track(tempfile.mkdtemp(prefix="xlly-evrun-env-"))
        config.ROOT_DIR = self.new
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


# ── 1. 成功跑一次 ────────────────────────────────────
def t1_ok():
    print("[1] eval_run：成功 / 落盘 / 之后 eval_last 可读")
    with _Env():
        t0 = time.time()
        r = RA.eval_run({})
        used = time.time() - t0
        check("ok=True", r.get("ok") is True, r)
        check("seconds 是数字且 <30", isinstance(r.get("seconds"), (int, float))
              and 0 <= float(r["seconds"]) < 30, r.get("seconds"))
        check("真实耗时 <30s", used < 30, used)
        check("path 指向 eval-all.json",
              str(r.get("path") or "").endswith("eval-all.json"), r.get("path"))
        check("报告文件存在", os.path.isfile(r.get("path") or ""), r.get("path"))
        rep = r.get("report") or {}
        check("report kind=eval_all", rep.get("kind") == "eval_all", rep.get("kind"))
        check("report 含两套 summary",
              "proactive" in rep and "memory" in rep, list(rep))
        last = RA.eval_last_report({})
        check("eval_last 之后 ok=True", last.get("ok") is True, last.get("ok"))
        check("落盘内容与返回一致",
              (last.get("report") or {}).get("summary") == rep.get("summary"))


# ── 2. 单飞锁：忙时立刻 busy ─────────────────────────
def t2_busy():
    print("[2] 单飞锁：锁被占时立刻 busy、不排队")
    with _Env():
        RA._EVAL_RUN_LOCK.acquire()
        try:
            t0 = time.time()
            r = RA.eval_run({})
            used = time.time() - t0
        finally:
            RA._EVAL_RUN_LOCK.release()
        check("busy=True", r.get("busy") is True, r)
        check("ok=False", r.get("ok") is False, r)
        check("有 hint", bool(r.get("hint")), r)
        check("立刻返回（<1s）", used < 1.0, used)
        r2 = RA.eval_run({})
        check("释放后恢复可跑", r2.get("ok") is True, r2)


# ── 3. 并发两请求：一个成功一个 busy ─────────────────
def t3_concurrent():
    print("[3] 并发：慢评测进行中，第二个请求 busy")
    from xlly_harness.eval import all as _all
    orig = _all.run_all
    started = threading.Event()

    def slow_run_all(update_baseline=False):
        started.set()
        time.sleep(0.4)
        return orig(update_baseline=update_baseline)

    _all.run_all = slow_run_all
    try:
        with _Env():
            box = {}

            def first():
                box["a"] = RA.eval_run({})

            t = threading.Thread(target=first, daemon=True)
            t.start()
            started.wait(2.0)
            box["b"] = RA.eval_run({})
            t.join(10)
            check("第一个成功", (box.get("a") or {}).get("ok") is True, box.get("a"))
            check("第二个 busy", (box.get("b") or {}).get("busy") is True,
                  box.get("b"))
    finally:
        _all.run_all = orig


# ── 4. update_baseline / 失败结构化返回 ──────────────
def t4_baseline_and_error():
    print("[4] update_baseline 生效；异常时返回 ok=False/error")
    with _Env():
        r = RA.eval_run({"update_baseline": True})
        check("ok=True", r.get("ok") is True, r)
        check("两份基线都写了",
              bool(BL.load("proactive")) and bool(BL.load("memory")))
        from xlly_harness.eval import all as _all
        orig = _all.run_all

        def boom(update_baseline=False):
            raise RuntimeError("模拟评测崩")

        _all.run_all = boom
        try:
            r2 = RA.eval_run({})
        finally:
            _all.run_all = orig
        check("异常返回 ok=False", r2.get("ok") is False, r2)
        check("带 error 说明", "模拟评测崩" in str(r2.get("error")), r2)
        check("锁已释放（可再次跑）", RA.eval_run({}).get("ok") is True)


# ── 5. 三界面入口 ────────────────────────────────────
def t5_entries():
    print("[5] 三界面入口：路由 / client / TUI 重跑")
    app_src = open(os.path.join(ROOT, "xlly_harness", "server", "app.py"),
                   encoding="utf-8").read()
    check("app.py 有 POST /v1/eval/run", "/v1/eval/run" in app_src)
    from xlly_harness.client.api import XllyClient
    check("client.eval_run 存在", callable(getattr(XllyClient, "eval_run", None)))
    from xlly_harness.cli import tui_panels, tui_dialogs
    check("TUI 面板有后台重跑（_run_eval_job）",
          callable(getattr(tui_panels.PanelsMixin, "_run_eval_job", None)))
    dsrc = open(tui_dialogs.__file__, encoding="utf-8").read()
    check("TUI 面板按 r 触发重跑",
          '"eval"' in dsrc and "_run_eval_job" in dsrc)


def main():
    print("[*] 界面触发离线评测（离线）")
    t1_ok()
    t2_busy()
    t3_concurrent()
    t4_baseline_and_error()
    t5_entries()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("界面触发评测回归全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
