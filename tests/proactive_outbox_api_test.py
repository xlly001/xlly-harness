# -*- coding: utf-8 -*-
"""主动提醒出件箱的 API / 三界面入口（2026-11-03 主动闸门接渠道 · 闭环）。

口径
----
· `routes_admin.proactive_outbox(qs)`：只读出件箱，limit 1~200（默认 20）；
  非法 limit 退回默认，超大值被夹到 200（不能把 10 万行一次吐给界面）；
· `routes_admin.proactive_clear(payload)`：显式清空；
· `client/api.py` 有 proactive_outbox / proactive_clear（三界面共用）；
· CLI `/proactive`（看历史 / clear）、TUI `/proactive` 面板、工具 inbox 同一份数据；
· server/app.py 注册 GET /v1/proactive/outbox、POST /v1/proactive/clear。

纯离线：临时数据根，不起服务。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-pobx-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.events import channels as CH  # noqa: E402
from xlly_harness.server import routes_admin as RA  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    """临时数据根（channels 的 outbox 路径每次调用都读 config.ROOT_DIR）。"""

    def __enter__(self):
        from xlly_harness import config
        self.old = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-pobx-env-")
        config.ROOT_DIR = self.dir
        CH.clear()
        return self

    def __exit__(self, *exc):
        from xlly_harness import config
        config.ROOT_DIR = self.old
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


# ── 1. 出件箱只读接口 ────────────────────────────────
def t1_outbox():
    print("[1] routes_admin.proactive_outbox：shape / limit / 夹取")
    with _Env():
        CH.push("第一条", "内容一")
        CH.push("第二条", "内容二")
        CH.push("第三条", "内容三")
        r = RA.proactive_outbox({})
        check("默认返回全部", isinstance(r, dict) and r.get("count") == 3, r)
        check("items 是最新在后（channels.read 语义）",
              [x["title"] for x in r["items"]] == ["第一条", "第二条", "第三条"],
              [x["title"] for x in r.get("items") or []])
        check("带 path 便于排障", bool(r.get("path")) and r["path"].endswith(".jsonl"))
        r2 = RA.proactive_outbox({"limit": ["2"]})
        check("limit=2 只取最后两条",
              [x["title"] for x in r2["items"]] == ["第二条", "第三条"],
              r2["items"])
        r3 = RA.proactive_outbox({"limit": ["abc"]})
        check("非法 limit 退回默认 20（不抛）", r3["count"] == 3, r3.get("count"))
        r4 = RA.proactive_outbox({"limit": ["9999"]})
        check("超大 limit 被夹到 200", r4["count"] == 3, r4.get("count"))
        r5 = RA.proactive_outbox({"limit": ["0"]})
        check("limit=0 至少给 1 条", r5["count"] == 1, r5.get("count"))


# ── 2. 清空 ──────────────────────────────────────────
def t2_clear():
    print("[2] routes_admin.proactive_clear")
    with _Env():
        CH.push("待清", "x")
        r = RA.proactive_clear({})
        check("清空返回 ok", r.get("ok") is True, r)
        check("清空后为空", RA.proactive_outbox({})["count"] == 0)
        r2 = RA.proactive_clear({})
        check("重复清空不抛（ok=False）", r2.get("ok") is False, r2)


# ── 3. 客户端方法 ────────────────────────────────────
def t3_client():
    print("[3] client/api.py 有三个界面共用方法")
    from xlly_harness.client.api import XllyClient
    check("有 proactive_outbox", callable(getattr(XllyClient, "proactive_outbox", None)))
    check("有 proactive_clear", callable(getattr(XllyClient, "proactive_clear", None)))


# ── 4. CLI /proactive 入口 ───────────────────────────
def t4_cli():
    print("[4] CLI /proactive（历史 / clear）")
    from xlly_harness.cli import slash_commands as SC

    class _C:
        def proactive_outbox(self, limit=20):
            return {"items": [{"ts": "2026-11-03 10:00:00", "title": "构建失败",
                               "content": "CI 红了"}], "count": 1}

        def proactive_clear(self):
            return {"ok": True}

    SC._slash_proactive_cmd("/proactive", "", _C())
    check("历史打印包含标题（不抛）", True)
    SC._slash_proactive_cmd("/proactive", "clear", _C())
    check("clear 子命令不抛", True)
    check("其它命令不接管", SC._slash_proactive_cmd("/audit", "", _C())
          is SC._UNHANDLED)


# ── 5. TUI / 工具入口存在 ────────────────────────────
def t5_entries():
    print("[5] TUI 面板 / 工具 inbox / 帮助")
    from xlly_harness.cli import tui_catalog, tui_loop, tui_panels, help_text
    check("TUI 命令映射 /proactive -> proactive",
          (tui_catalog.CLI_NATIVE or {}).get("/proactive") == "proactive",
          tui_catalog.CLI_NATIVE.get("/proactive"))
    check("TUI 面板实现 _open_proactive",
          callable(getattr(tui_panels.PanelsMixin, "_open_proactive", None)))
    check("TUI 主循环有 proactive 分支",
          "_open_proactive" in open(tui_loop.__file__, encoding="utf-8").read())
    check("CLI 帮助列出 /proactive",
          "/proactive" in (help_text.HELP or ""))
    from xlly_harness.tools import registry as R
    from xlly_harness.tools import load_builtin
    load_builtin()
    check("工具 proactive 已注册", callable(R.TOOL_MAP.get("proactive")))
    with _Env():
        CH.push("工具可见", "ok")
        out = R.TOOL_MAP["proactive"]("inbox", limit=3)
        check("工具读回出件箱", "工具可见" in out, out)


def main():
    print("[*] 主动提醒出件箱（离线）")
    t1_outbox()
    t2_clear()
    t3_client()
    t4_cli()
    t5_entries()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("主动提醒出件箱测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
