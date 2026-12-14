# -*- coding: utf-8 -*-
"""LLM 可靠性可观测（2026-11-03）回归：统计 / 重试 / 故障转移 / 三界面入口。

口径
----
· `llm/client.llm_stats()`：calls / retries / failovers / errors / last_error /
  degraded；`reset_llm_stats()` 清空；
· `_post_json`：成功计 calls；瞬态错误重试计 retries；最终失败计 errors + last_error；
· 外层 `_post_once` / `stream_completion`：重试计 retries、换 provider 计 failovers；
· `status.runtime.llm`、TUI 状态视图、WebUI Health 卡都读同一份。

纯离线：monkeypatch 网络与 sleep，不联网不做真实退避。
"""
import os
import sys
import tempfile
import urllib.error

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-llmst-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.llm import client as C  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _transient():
    return urllib.error.URLError(ConnectionRefusedError(10061, "拒绝"))


class _Resp:
    status = 200


# ── 1. 统计形状 / 复位 / degraded ────────────────────
def t1_shape():
    print("[1] stats 字段 / reset / degraded 语义")
    C.reset_llm_stats()
    s = C.llm_stats()
    for k in ("calls", "retries", "failovers", "errors", "last_error",
              "degraded", "last_ok_ts", "last_error_ts"):
        check("有字段 %s" % k, k in s, s)
    check("初始全 0 且未降级",
          s["calls"] == s["retries"] == s["failovers"] == s["errors"] == 0
          and s["degraded"] is False, s)
    C._llm_error(RuntimeError("boom"))
    check("出错后 degraded=True", C.llm_stats()["degraded"] is True)
    check("last_error 带类型", "RuntimeError" in C.llm_stats()["last_error"],
          C.llm_stats())
    C.reset_llm_stats()
    check("reset 后清空", C.llm_stats()["last_error"] == ""
          and C.llm_stats()["degraded"] is False)


# ── 2. _post_json：成功 / 重试 / 失败 ─────────────────
def t2_post_json():
    print("[2] _post_json：成功计 calls、瞬态重试计 retries、最终失败计 errors")
    orig_open, orig_sleep = C._open_url, C.time.sleep
    C.time.sleep = lambda *a, **k: None
    try:
        C.reset_llm_stats()
        C._open_url = lambda req, timeout, ctx: _Resp()
        C._post_json("http://x", {"a": 1}, "k", retries=0)
        s = C.llm_stats()
        check("成功 calls=1", s["calls"] == 1, s)
        check("成功无错误", s["errors"] == 0 and s["last_error"] == "", s)

        C.reset_llm_stats()
        seq = {"n": 0}

        def _flaky(req, timeout, ctx):
            seq["n"] += 1
            if seq["n"] <= 2:
                raise _transient()
            return _Resp()

        C._open_url = _flaky
        C._post_json("http://x", {"a": 1}, "k", retries=2)
        s = C.llm_stats()
        check("重试 2 次", s["retries"] == 2, s)
        check("最终成功 calls=1", s["calls"] == 1, s)

        C.reset_llm_stats()

        def _always(req, timeout, ctx):
            raise _transient()

        C._open_url = _always
        try:
            C._post_json("http://x", {"a": 1}, "k", retries=1)
            check("应当抛出", False)
        except Exception as e:                               # noqa: BLE001
            check("抛 ApiError", "ApiError" in type(e).__name__, type(e).__name__)
        s = C.llm_stats()
        check("失败 errors>=1", s["errors"] >= 1, s)
        check("last_error 非空", bool(s["last_error"]), s)
    finally:
        C._open_url, C.time.sleep = orig_open, orig_sleep


# ── 3. _post_once：重试 + 故障转移计数 ───────────────
def t3_post_once():
    print("[3] _post_once：retries + failovers 计数")
    orig_post, orig_chain, orig_sleep = C._post_json, C._chain, C.time.sleep
    orig_retry = getattr(config, "RETRY_TIMES", 3)
    C.time.sleep = lambda *a, **k: None

    class _Chain:
        specs = [{"name": "a"}, {"name": "b"}]

        def __init__(self):
            self.i = 0

        def current_spec(self):
            return self.specs[self.i % len(self.specs)]

        def advance(self):
            self.i += 1
            return self.specs[self.i % len(self.specs)].get("name")

        def mark_success(self, name):
            pass

    ch = _Chain()
    C._chain = lambda: ch
    config.RETRY_TIMES = 2
    try:
        C.reset_llm_stats()

        def _bad(*a, **kw):
            raise C.ApiError("boom", transient=True)

        C._post_json = _bad
        try:
            C._post_once({"messages": []})
            check("应当抛出", False)
        except Exception:                                    # noqa: BLE001
            pass
        s = C.llm_stats()
        check("retries=1", s["retries"] == 1, s)
        check("failovers=1", s["failovers"] == 1, s)
    finally:
        C._post_json, C._chain, C.time.sleep = orig_post, orig_chain, orig_sleep
        config.RETRY_TIMES = orig_retry


# ── 4. status.runtime.llm + TUI 状态视图 ─────────────
def t4_status_tui():
    print("[4] status.runtime.llm 块 + TUI 状态视图一行")
    rb = RS._runtime_block()
    check("runtime 含 llm", isinstance(rb.get("llm"), dict), rb)
    lm = rb.get("llm") or {}
    for k in ("calls", "retries", "failovers", "errors", "degraded"):
        check("llm 含 %s" % k, k in lm, lm)
    from types import SimpleNamespace
    from xlly_harness.cli import tui_panels

    class _Cli:
        def status(self, retries=0):
            return {"ctx": {}, "tokens": {},
                    "runtime": {"llm": {"retries": 2, "failovers": 1,
                                        "errors": 0, "degraded": False}}}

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
    labels = [it["label"] for it in me.st.dialog["items"]]
    check("状态视图含 LLM 行", any("LLM" in x for x in labels), labels)
    row = [it for it in me.st.dialog["items"] if "LLM" in it["label"]][0]
    check("数字来自 runtime.llm", "重试 2" in row["note"]
          and "故障转移 1" in row["note"], row["note"])


def main():
    print("[*] LLM 可靠性可观测（离线）")
    t1_shape()
    t2_post_json()
    t3_post_once()
    t4_status_tui()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("LLM 可靠性可观测测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
