# -*- coding: utf-8 -*-
"""会话搜索（2026-11-03）的离线回归。

口径
----
· `/v1/sessions` 每项新增 `preview`（最近一句用户话，按 mtime/size 缓存）；
· 会话列表对话框把 preview 放进 `kw`（可筛选）并显示在 note 尾部；
· 任意入口（TUI/CLI）都通过 `_sessions_snapshot` 透传该字段。

纯离线：临时数据根 + 真实 sessions 存储，不启服务。
"""
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-sesssearch-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.storage import sessions as S  # noqa: E402
from xlly_harness.cli.tui_common import fuzzy_score  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _mk(ws, sn, user_text, extra=None):
    try:
        S.create_session(ws, sn)
    except Exception:                                        # noqa: BLE001
        pass
    hist = [{"role": "user", "content": user_text},
            {"role": "assistant", "content": "好的，我来处理。"}]
    hist.extend(extra or [])
    S.save(hist, workspace=ws, session=sn)


# ── 1. preview 提取 ───────────────────────────────────
def t1_preview():
    print("[1] session_preview：最近一句用户话")
    _mk("default", "alpha", "把 sqlite 存储迁移一下")
    p = S.session_preview("default", "alpha")
    check("取到最后一条用户消息", "sqlite 存储迁移" in p, p)
    check("长度受限", len(p) <= 90, len(p))
    # 再往后追加一条用户消息：preview 应更新（mtime/size 缓存失效）
    hist = S.load(workspace="default", session="alpha") + [
        {"role": "user", "content": "顺便把缓存也查一下"},
        {"role": "assistant", "content": "好"}]
    S.save(hist, workspace="default", session="alpha")
    p2 = S.session_preview("default", "alpha")
    check("追加后预览更新", "缓存也查一下" in p2, p2)
    check("不存在的会话给空串", S.session_preview("default", "nope") == "")


# ── 2. /v1/sessions 带 preview ─────────────────────────
def t2_api():
    print("[2] list_sessions_api 每项带 preview")
    from xlly_harness.server import routes_workspaces as RW
    _mk("default", "beta", "调整前端颜色方案")
    r = RW.list_sessions_api({"workspace": "default"})
    items = r.get("sessions") or []
    check("有会话", bool(items), r)
    by = {it["name"]: it for it in items}
    check("alpha 有 preview", "缓存也查一下" in str(by.get("alpha", {}).get("preview")),
          by.get("alpha"))
    check("beta 有 preview", "前端颜色" in str(by.get("beta", {}).get("preview")),
          by.get("beta"))
    check("原字段仍在", all(k in by.get("alpha", {}) for k in ("msgs", "title", "updated")),
          by.get("alpha"))


# ── 3. TUI 列表：kw/note 可筛 ──────────────────────────
def t3_tui():
    print("[3] TUI 会话列表：预览可筛选/可显示")
    from xlly_harness.cli import tui_app as V
    from xlly_harness.cli import tui_workspaces as W
    snap = {"workspace": "default", "current": "alpha",
            "items": [{"name": "alpha", "msgs": 4, "updated": time.time(),
                       "title": "alpha", "preview": "把 sqlite 存储迁移一下"},
                      {"name": "beta", "msgs": 2, "updated": time.time() - 60,
                       "title": "beta", "preview": "调整前端颜色方案"}]}
    app = type("A", (), {})()
    app.st = V.State()
    app.dirty = False
    W.WorkspacesMixin._show_sessions(app, snap)
    dlg = app.st.dialog
    items = dlg["items"]
    check("对话框是 sessions", dlg["kind"] == "sessions")
    a = [it for it in items if it.get("_name") == "alpha"][0]
    check("kw 带预览", "sqlite" in str(a.get("kw")), a)
    check("note 显示预览", "sqlite" in str(a.get("note")), a.get("note"))
    check("按内容能筛到（fuzzy）", fuzzy_score("sqlite", a.get("kw") or "") is not None,
          fuzzy_score("sqlite", a.get("kw") or ""))
    check("按内容能筛到 note", fuzzy_score("sqlite", a.get("note") or "") is not None)


# ── 4. CLI snapshot 透传 ───────────────────────────────
def t4_cli_snapshot():
    print("[4] _sessions_snapshot 透传 preview")
    from xlly_harness.cli import run_cmd

    class _Client:
        def sessions(self):
            return {"workspace": "default", "current": "alpha",
                    "sessions": [{"name": "alpha", "msgs": 3,
                                  "updated": 1.0, "title": "alpha",
                                  "preview": "把 sqlite 存储迁移一下"}]}

    snap, why = run_cmd._sessions_snapshot(_Client())
    check("有快照", snap is not None and not why, why)
    check("preview 透传", snap["items"][0].get("preview") == "把 sqlite 存储迁移一下",
          snap["items"][0])


def main():
    print("[*] 会话搜索（离线）")
    t1_preview()
    t2_api()
    t3_tui()
    t4_cli_snapshot()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("会话搜索测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
