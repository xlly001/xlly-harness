# -*- coding: utf-8 -*-
"""编队委派降级可解释（2026-11-03）回归：最近一次降级的结构化记录。

口径
----
· `arch/fleet.last_degrade()`：kind ∈ {"", not_configured, insufficient, ok}
  + reason / peers / responses / min_responses / ts；
· 未配置（ARCH_FLEET_PEERS 空）-> not_configured；
  有效回应 < 下限 -> insufficient（结果 reason 写明「已本机单跑」）；
  正常 -> ok；
· `/v1/status.runtime.fleet.last_degrade`、TUI「Fleet 就绪」行后缀、
  WebUI Health 卡（WebUI 由 web-alignment 契约测试覆盖）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-fdeg-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.arch import fleet as F  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Ctx:
    """最小 ArchContext：不调模型、不发事件。"""

    def __init__(self):
        self.notes = []

    def emit(self, kind, payload=None):
        self.notes.append((kind, payload))

    def ask(self, role, prompt):
        if role == "planner":
            return "给其他设备的自包含简报：目标与验收标准都写清楚。"
        if role == "summarizer":
            return "汇判：合并共识，分歧列明。" * 3
        return "本机单跑结果：" + str(prompt)[:40]

    def tokens(self):
        return {"prompt": 10, "completion": 5}

    def usage_source(self):
        return "local"

    def elapsed(self):
        return 0.1


def _row(peer, ok=True):
    return {"peer": peer, "ok": ok, "status": "ok" if ok else "fail",
            "seconds": 0.1, "usage_total": 3 if ok else 0,
            "text_chars": 20, "why": "" if ok else "超时"}


def _resp(peer):
    return {"peer": peer, "status": "ok", "seconds": 0.1,
            "text": "我的方案", "usage_total": 3}


def _run(peers, fanout_rows, fanout_responses):
    arch = F.FleetArch()
    orig_peers = F.FleetArch._peers
    orig_fan = F.FleetArch._fanout_phase

    def _fake_fanout(self, ctx, peers, brief, steps):
        steps.append({"title": "FANOUT", "status": "done", "result": "x"})
        return fanout_rows, fanout_responses, 0.05

    F.FleetArch._peers = staticmethod(lambda: list(peers))
    F.FleetArch._fanout_phase = _fake_fanout
    try:
        return arch.run("做个总结", _Ctx())
    finally:
        F.FleetArch._peers = orig_peers
        F.FleetArch._fanout_phase = orig_fan


# ── 1. 初始为空 ──────────────────────────────────────
def t1_initial():
    print("[1] 没跑过：kind 为空、字段齐全")
    F.reset_last_degrade()
    d = F.last_degrade()
    for k in ("kind", "reason", "ts", "peers", "responses", "min_responses"):
        check("有字段 %s" % k, k in d, d)
    check("初始 kind 为空", d["kind"] == "", d)


# ── 2. 未配置 ────────────────────────────────────────
def t2_not_configured():
    print("[2] ARCH_FLEET_PEERS 空 -> not_configured（结果如实失败）")
    F.reset_last_degrade()
    old = getattr(config, "ARCH_FLEET_PEERS", "")
    config.ARCH_FLEET_PEERS = ""
    try:
        res = _run([], [], [])
        check("结果失败", res.get("ok") is False, res)
        check("reason 说明未配置", "ARCH_FLEET_PEERS" in str(res.get("reason")),
              res.get("reason"))
    finally:
        config.ARCH_FLEET_PEERS = old
    d = F.last_degrade()
    check("记录 kind=not_configured", d["kind"] == "not_configured", d)
    check("记录 reason", "ARCH_FLEET_PEERS" in d["reason"], d)
    check("ts > 0", float(d["ts"]) > 0, d)


# ── 3. 回应不足 -> 降级本机单跑 ──────────────────────
def t3_insufficient():
    print("[3] 有效回应 < 下限 -> insufficient + 「已本机单跑」")
    F.reset_last_degrade()
    old_min = getattr(config, "ARCH_FLEET_MIN_RESPONSES", 2)
    config.ARCH_FLEET_MIN_RESPONSES = 2
    try:
        res = _run(["a", "b"], [_row("a", False)], [])
    finally:
        config.ARCH_FLEET_MIN_RESPONSES = old_min
    check("结果仍交付（ok=True）", res.get("ok") is True, res)
    check("reason 写明本机单跑",
          "已本机单跑" in str(res.get("reason")), res.get("reason"))
    ev = res.get("evidence") or {}
    check("evidence.degraded=True", ev.get("degraded") is True, ev)
    d = F.last_degrade()
    check("记录 kind=insufficient", d["kind"] == "insufficient", d)
    check("记录 peers=2", d["peers"] == 2, d)
    check("记录 responses=0", d["responses"] == 0, d)
    check("记录 min_responses=2", d["min_responses"] == 2, d)


# ── 4. 正常 -> ok（不误报降级） ──────────────────────
def t4_ok():
    print("[4] 回应足够 -> kind=ok、reason 为空")
    F.reset_last_degrade()
    old_min = getattr(config, "ARCH_FLEET_MIN_RESPONSES", 2)
    config.ARCH_FLEET_MIN_RESPONSES = 2
    try:
        res = _run(["a", "b"], [_row("a"), _row("b")],
                   [_resp("a"), _resp("b")])
    finally:
        config.ARCH_FLEET_MIN_RESPONSES = old_min
    check("结果 ok", res.get("ok") is True, res)
    check("无降级 reason", not res.get("reason"), res.get("reason"))
    d = F.last_degrade()
    check("kind=ok", d["kind"] == "ok", d)
    check("reason 空", d["reason"] == "", d)
    check("responses=2", d["responses"] == 2, d)


# ── 5. 状态路由 / TUI ───────────────────────────────
def t5_surfaces():
    print("[5] status.runtime.fleet.last_degrade + TUI 行提示")
    F._record_last("insufficient", "编队不可用：有效回应 0 < 2，已本机单跑",
                   peers=2, responses=0, min_responses=2)
    rb = RS._runtime_block()
    fl = rb.get("fleet") or {}
    ld = fl.get("last_degrade") or {}
    check("runtime.fleet 带 last_degrade", isinstance(ld, dict), fl)
    check("kind 透传", ld.get("kind") == "insufficient", ld)
    check("reason 透传", "本机单跑" in str(ld.get("reason")), ld)

    from types import SimpleNamespace
    from xlly_harness.cli import tui_panels

    class _Cli:
        def status(self, retries=0):
            return {"ctx": {}, "tokens": {},
                    "runtime": {"fleet": {
                        "ready": False, "peers": 0,
                        "reasons": ["名册里没有启用的 peer"],
                        "last_degrade": ld}}}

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
    row = [it for it in me.st.dialog["items"] if it["label"] == "Fleet 就绪"][0]
    check("TUI 显示上次降级", "上次降级" in row["note"], row["note"])
    check("TUI 带原因", "本机单跑" in row["note"], row["note"])
    F.reset_last_degrade()


def main():
    print("[*] 编队委派降级可解释（离线）")
    t1_initial()
    t2_not_configured()
    t3_insufficient()
    t4_ok()
    t5_surfaces()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("编队委派降级可解释测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
