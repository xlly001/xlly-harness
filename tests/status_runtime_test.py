# -*- coding: utf-8 -*-
"""运行时状态对齐（2026-11-03）：/v1/status.runtime + TUI 徽标/占位符。

口径
----
· `/v1/status` 增加只读 `runtime`：并发排队（turns）、工具缓存（tool_cache）、
  主动闸门配额（proactive）、看门狗（watchdog）；任何子系统缺件只少字段不报错；
· TUI 把它投影到 `st.runtime`，footer 在「卡步 / 有人排队」时才显示紧凑徽标；
· 自定义 `/statusline` 可用新占位符：{queue_wait} {turns_max} {runtime}
  {watchdog} {tool_cache} {proactive_left}。

纯离线：临时数据根，不调模型、不启服务。
"""
import os
import shutil
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402
from xlly_harness.cli import tui_footer_view as F  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-status-")
        config.ROOT_DIR = self.dir
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


def _st(runtime=None):
    return types.SimpleNamespace(tokens={}, queued=0, hint="", runtime=runtime or {})


# ── 1. /v1/status.runtime ───────────────────────────────
def t1_status_runtime():
    print("[1] /v1/status 带 runtime 四个子系统")
    with _Env():
        d = RS.status()
        rt = d.get("runtime")
        check("有 runtime 块", isinstance(rt, dict) and bool(rt), rt)
        check("turns 有 max/waiting", "max" in (rt.get("turns") or {})
              and "waiting" in (rt.get("turns") or {}), rt.get("turns"))
        check("tool_cache 有 entries", "entries" in (rt.get("tool_cache") or {}),
              rt.get("tool_cache"))
        check("proactive 有剩余配额", "remaining" in (rt.get("proactive") or {}),
              rt.get("proactive"))
        check("watchdog 有 state", "state" in (rt.get("watchdog") or {}),
              rt.get("watchdog"))
        # 原有字段不受影响
        check("原有 version 仍在", bool(d.get("version")), d.get("version"))


# ── 2. TUI 徽标 ─────────────────────────────────────────
def t2_badge():
    print("[2] footer 徽标：卡步优先，其次排队人数，常态不占位")
    check("卡步 -> 卡步", F._runtime_badge(_st({"watchdog": {"state": "stalled"}})) == "卡步")
    check("排队 -> 等 N",
          F._runtime_badge(_st({"turns": {"waiting": 2}})) == "等 2")
    check("常态 -> 空串", F._runtime_badge(_st()) == "")
    check("缺字段不炸", F._runtime_badge(types.SimpleNamespace()) == "")


# ── 3. /statusline 占位符 ───────────────────────────────
def t3_placeholders():
    print("[3] 自定义 statusline 新占位符")
    st = _st({"turns": {"waiting": 1, "max": 4},
              "watchdog": {"state": "stalled"},
              "tool_cache": {"entries": 5},
              "proactive": {"remaining": 2}})
    v = F._statusline_vars(st)
    for key in ("queue_wait", "turns_max", "runtime", "watchdog",
                "tool_cache", "proactive_left"):
        check("有 %s" % key, key in v, sorted(v))
    check("取值正确", v["queue_wait"] == "1" and v["watchdog"] == "stalled"
          and v["tool_cache"] == "5" and v["proactive_left"] == "2"
          and v["runtime"] == "卡步", v)
    st.statusline = "{runtime} q={queue_wait} wd={watchdog} c={tool_cache}"
    check("模板渲染", F.statusline_text(st) == "卡步 q=1 wd=stalled c=5",
          F.statusline_text(st))


# ── 4. 缺件失败也不炸 ───────────────────────────────────
def t4_fail_open():
    print("[4] 子系统缺件：runtime 只少字段，status 仍可用")
    key = "xlly_harness.server.routes_chat"
    old = sys.modules.get(key, "MISSING")
    sys.modules[key] = None          # 让 from . import routes_chat 抛 ImportError
    import xlly_harness.server as _srv
    had_attr = hasattr(_srv, "routes_chat")
    old_attr = getattr(_srv, "routes_chat", None)
    if had_attr:
        delattr(_srv, "routes_chat")   # from . import 会先看包属性，必须一起摘
    try:
        with _Env():
            rt = RS._runtime_block()
            check("turns 缺省不影响其它",
                  "turns" not in rt and "watchdog" in rt, rt)
    finally:
        if old == "MISSING":
            sys.modules.pop(key, None)
        else:
            sys.modules[key] = old
        if had_attr:
            _srv.routes_chat = old_attr


def main():
    print("[*] 运行时状态对齐（离线）")
    t1_status_runtime()
    t2_badge()
    t3_placeholders()
    t4_fail_open()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("运行时状态对齐测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
