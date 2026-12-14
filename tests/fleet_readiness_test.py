# -*- coding: utf-8 -*-
"""Fleet（分布式协作）就绪可解释（2026-11-03）回归。

铁律：分布式默认关闭，**不得把未开启写成可用**。
口径
----
· `agents_lang/readiness.readiness()`：ready / lang_enabled / peers /
  discovery / arch_fleet_peers / remote_steps / reasons / notes；
· ready = 协议开着 且 名册里至少一个启用的 peer；未就绪必须给出原因；
· `boot/health._check_fleet`：默认关闭是设计（ok=True，但 detail 写「未开启」）；
· `status.runtime.fleet`、TUI 状态视图「Fleet 就绪」行、WebUI Health 卡
  （WebUI 由 web-alignment 契约测试覆盖）。
"""
import os
import sys
import tempfile
from types import SimpleNamespace

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-fleet-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.agents_lang import readiness as RD  # noqa: E402
from xlly_harness.agents_lang import registry as REG  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _patch(**kw):
    """临时改 config 属性，返回恢复函数。"""
    old = {}
    for k, v in kw.items():
        old[k] = getattr(config, k, _MISSING)
        setattr(config, k, v)

    def _restore():
        for k, v in old.items():
            if v is _MISSING:
                try:
                    delattr(config, k)
                except AttributeError:
                    pass
            else:
                setattr(config, k, v)
    return _restore


_MISSING = object()


# ── 1. 默认：未开启且如实说明 ────────────────────────
def t1_default():
    print("[1] 默认状态：未就绪 + 原因/说明齐全（不假装可用）")
    r = RD.readiness()
    check("ready=False", r["ready"] is False, r)
    check("enabled=False（别名）", r["enabled"] is False, r)
    check("有 blocked 原因", bool(r["blocked"]), r)
    check("原因提到 peer 名册",
          any("peer" in x for x in r["reasons"]), r["reasons"])
    check("discovery 默认 off", r["discovery"] == "off", r["discovery"])
    check("notes 覆盖 discovery/arch/remote 三项",
          len(r["notes"]) >= 3, r["notes"])
    check("初始无 peer", r["peers"] == 0 and r["peer_names"] == [], r)


# ── 2. 显式关闭协议 ──────────────────────────────────
def t2_disabled():
    print("[2] AGENTS_LANG_ENABLED=false：原因写明是被显式关闭")
    undo = _patch(AGENTS_LANG_ENABLED=False)
    try:
        r = RD.readiness()
        check("未就绪", r["ready"] is False, r)
        check("原因提到显式关闭",
              any("AGENTS_LANG_ENABLED" in x for x in r["reasons"]), r)
    finally:
        undo()


# ── 3. 就绪：开着 + 有 peer ──────────────────────────
def t3_ready():
    print("[3] 协议开着 + 有 peer：ready=True 且列出名字")
    orig = REG.list_peers
    REG.list_peers = lambda include_disabled=True: [
        {"name": "alpha", "enabled": True},
        {"name": "beta", "enabled": True},
    ]
    try:
        r = RD.readiness()
        check("ready=True", r["ready"] is True, r)
        check("peers=2", r["peers"] == 2, r)
        check("名字列出", r["peer_names"] == ["alpha", "beta"], r)
        check("就绪时无 blocked", r["blocked"] == "", r)
    finally:
        REG.list_peers = orig


# ── 4. 全开配置：notes 清空 ──────────────────────────
def t4_notes():
    print("[4] discovery=broadcast + ARCH_FLEET_PEERS + 远端步数：notes 清空")
    undo = _patch(AGENTS_LANG_DISCOVERY="broadcast",
                  ARCH_FLEET_PEERS="alpha@10.0.0.2:8765",
                  GOAL_REMOTE_STEPS=3)
    orig = REG.list_peers
    REG.list_peers = lambda include_disabled=True: [{"name": "alpha"}]
    try:
        r = RD.readiness()
        check("discovery 读到 broadcast", r["discovery"] == "broadcast", r)
        check("arch_fleet_peers 读到", r["arch_fleet_peers"] ==
              "alpha@10.0.0.2:8765", r)
        check("remote_steps=3", r["remote_steps"] == 3, r)
        check("notes 为空", r["notes"] == [], r["notes"])
    finally:
        REG.list_peers = orig
        undo()


# ── 5. status.runtime.fleet + doctor + TUI ──────────
def t5_surfaces():
    print("[5] status.runtime.fleet / doctor 自检 / TUI 行")
    rb = RS._runtime_block()
    ft = rb.get("fleet") or {}
    check("runtime 含 fleet", isinstance(ft, dict), rb)
    for k in ("ready", "peers", "reasons", "notes", "discovery"):
        check("fleet 含 %s" % k, k in ft, ft)

    from xlly_harness.boot import health
    rep = health.Report()
    health._check_fleet(rep)
    c = rep.checks[-1]
    check("自检有 fleet 项", c["name"] == "fleet 就绪", c)
    check("默认关闭不算故障（ok=True）", c["ok"] is True, c)
    check("detail 如实写「未开启」", "未开启" in c["detail"], c["detail"])
    check("给出开启建议", bool(c["suggestion"]), c)

    orig = REG.list_peers
    REG.list_peers = lambda include_disabled=True: [{"name": "alpha"}]
    try:
        rep2 = health.Report()
        health._check_fleet(rep2)
        check("就绪时自检写已就绪", "已就绪" in rep2.checks[-1]["detail"],
              rep2.checks[-1])
    finally:
        REG.list_peers = orig

    from xlly_harness.cli import tui_panels
    fake_rt = {"fleet": {"ready": False, "peers": 0,
                         "reasons": ["名册里没有启用的 peer"]}}

    class _Cli:
        def status(self, retries=0):
            return {"ctx": {}, "tokens": {}, "runtime": fake_rt}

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
    check("TUI 有 Fleet 就绪行", "Fleet 就绪" in labels, labels)
    row = [it for it in me.st.dialog["items"] if it["label"] == "Fleet 就绪"][0]
    check("未开启时显示原因", "未开启" in row["note"], row["note"])


def main():
    print("[*] Fleet 就绪可解释（离线）")
    t1_default()
    t2_disabled()
    t3_ready()
    t4_notes()
    t5_surfaces()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("Fleet 就绪可解释测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
