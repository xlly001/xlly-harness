# -*- coding: utf-8 -*-
"""重复工具调用检测（2026-11-03）回归：防 agent 原样重发死循环。

口径
----
· 签名 = 工具名 + 归一化参数（sorted JSON sha1，参数顺序无关）；
· 环形窗口 200；同签名窗口内第 3 次起在结果末尾追加 `[提示] …`（**不拦截**、
  不改原有前缀/result_ok 判定）；不同参数不触发；
· `top()` 只列 count>=2 的签名；`reset_repeats()` 清空；
· `/v1/status.runtime.tools.repeats`、TUI「重复调用」行、WebUI 工具卡
  （WebUI 由 web-alignment 契约测试覆盖）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-rep-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import repeats as RP  # noqa: E402
from xlly_harness.server import routes_status as RS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _mk(name, fn):
    R.TOOL_MAP[name] = fn
    return name


def _clean(name):
    R.TOOL_MAP.pop(name, None)
    RP.reset_repeats()


# ── 1. 签名与计数 ────────────────────────────────────
def t1_signature():
    print("[1] 签名参数顺序无关；note 计数；top 只列 >=2")
    RP.reset_repeats()
    s1 = RP.signature("t", {"a": 1, "b": [2, 3]})
    s2 = RP.signature("t", {"b": [2, 3], "a": 1})
    check("参数顺序不影响签名", s1 == s2, (s1[:8], s2[:8]))
    check("不同工具签名不同", s1 != RP.signature("u", {"a": 1, "b": [2, 3]}))
    RP.note("t", {"a": 1})
    _, n2 = RP.note("t", {"a": 1})
    check("同签名第 2 次 count=2", n2 == 2, n2)
    RP.note("t", {"a": 2})
    top = RP.top(5)["top"]
    check("top 只列重复 >=2 的",
          len(top) == 1 and top[0]["count"] == 2, top)
    check("top 带 name/window", top[0]["name"] == "t"
          and RP.top()["window"] == 200, RP.top())
    RP.reset_repeats()
    check("reset 清空", RP.top()["top"] == [])


# ── 2. execute 集成：前两次不提示，第三次提示 ────────
def t2_execute():
    print("[2] 连续同调用：第 3 次起结果末尾出现 [提示]（不拦截）")
    load_builtin()
    RP.reset_repeats()

    name = _mk("_rep_probe", lambda: "正常结果")
    try:
        a = R.execute(name, {}, _trusted=True)
        b = R.execute(name, {}, _trusted=True)
        c = R.execute(name, {}, _trusted=True)
        check("前两次不带提示", "[提示]" not in a and "[提示]" not in b,
              (a, b))
        check("第三次带提示", "[提示]" in c, c)
        check("提示说明重复次数", "3 次" in c, c[-160:])
        check("原结果仍在前缀（未拦截）", c.startswith("正常结果"), c[:40])
        d = R.execute(name, {"x": 1}, _trusted=True)
        check("换参数不提示", "[提示]" not in d, d[:120])
        top = RP.top(5)["top"]
        check("top 记录 3 次调用", any(x["name"] == name
                                     and x["count"] == 3 for x in top), top)
    finally:
        _clean(name)


# ── 3. 失败重发也提示 ────────────────────────────────
def t3_error():
    print("[3] 失败后原样重发：错误串末尾同样带 [提示]")
    load_builtin()
    RP.reset_repeats()

    def _boom():
        raise ValueError("一直坏")

    name = _mk("_rep_boom", _boom)
    try:
        outs = [R.execute(name, {}, _trusted=True) for _ in range(3)]
        check("前两次无提示", all("[提示]" not in o for o in outs[:2]),
              [o[:60] for o in outs[:2]])
        check("第三次有提示", "[提示]" in outs[2], outs[2][-120:])
        check("仍是失败判定", R.result_ok(outs[2]) is False, outs[2][:60])
    finally:
        _clean(name)


# ── 4. 窗口上限 ──────────────────────────────────────
def t4_window():
    print("[4] 窗口 200：老签名被挤出后重新计数")
    RP.reset_repeats()
    RP.note("old", {"i": 0})
    for i in range(250):
        RP.note("t%d" % i, {"i": i})
    _, n = RP.note("old", {"i": 0})
    check("老签名被挤出，重新从 1 计", n == 1, n)
    check("窗口内最多 200 条", len(RP._RECENT) == 200, len(RP._RECENT))


# ── 5. runtime + TUI ─────────────────────────────────
def t5_surfaces():
    print("[5] status.runtime.tools.repeats + TUI「重复调用」行")
    load_builtin()
    RP.reset_repeats()

    name = _mk("_rep_surface", lambda: "ok")
    try:
        for _ in range(3):
            R.execute(name, {}, _trusted=True)
        rb = RS._runtime_block()
        tl = rb.get("tools") or {}
        rp = tl.get("repeats") or {}
        check("runtime 带 repeats", isinstance(rp, dict), tl)
        check("repeats.top 有该工具",
              any(x.get("name") == name for x in rp.get("top") or []), rp)
        check("window=200 / warn_at=3",
              rp.get("window") == 200 and rp.get("warn_at") == 3, rp)

        from types import SimpleNamespace
        from xlly_harness.cli import tui_panels

        class _Cli:
            def status(self, retries=0):
                return {"ctx": {}, "tokens": {}, "runtime": {"tools": tl}}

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
        row = [it for it in me.st.dialog["items"] if it["label"] == "重复调用"]
        check("TUI 有重复调用行", len(row) == 1,
              [x["label"] for x in me.st.dialog["items"]])
        check("行内带 名字×次数", name in row[0]["note"] and "×3" in row[0]["note"],
              row[0]["note"] if row else "")
    finally:
        _clean(name)


def main():
    print("[*] 重复工具调用检测（离线）")
    t1_signature()
    t2_execute()
    t3_error()
    t4_window()
    t5_surfaces()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("重复工具调用检测测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
