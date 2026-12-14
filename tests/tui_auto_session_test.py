# -*- coding: utf-8 -*-
"""启动自动接续「最佳对话」的回归测试。

[2026-10-22 用户反馈]「启动后不能自己跳到最佳对话，默认带创建新对话，
如果用户没有创建就没有新对话。」

行为约定：
  1. 连上后端后先读会话列表，**不创建任何会话**；
  2. 当前会话有内容 → 留在当前；当前为空 → 跳到最近更新的非空会话；
     一个非空会话都没有 → 停在欢迎屏（不伪造「新对话」）；
  3. 自动接续时回放该会话历史，并在启动提示里说明接续了哪个会话；
  4. 拿不到会话列表（老服务端）→ 退回「读当前会话」，不炸。

运行：python tests/tui_auto_session_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from _testpath import ROOT as _R  # noqa: E402,F401
from xlly_harness.cli import ui_spec as U    # noqa: E402
from xlly_harness.cli import tui_app as V    # noqa: E402
from tui_app_test import _app                # noqa: E402

FAILS = []

HIST = {"messages": [
    {"role": "user", "content": "把 README 错别字改掉"},
    {"role": "assistant", "content": "找到 3 处，已修好"},
]}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    print("\n[T1] 选择规则：当前有内容就续当前")
    app, _c, _t = _app()
    snap = {"current": "cur", "sessions": [
        {"name": "cur", "msgs": 5, "updated": 100},
        {"name": "newer", "msgs": 9, "updated": 200},
    ]}
    best = app._pick_resume_session(snap)
    check("当前会话有内容 → 续当前", best and best["name"] == "cur",
          best and best.get("name"))

    print("\n[T2] 选择规则：当前为空 → 最近更新的非空会话")
    snap2 = {"current": "empty", "sessions": [
        {"name": "empty", "msgs": 0, "updated": 300},
        {"name": "old", "msgs": 4, "updated": 100},
        {"name": "best", "msgs": 2, "updated": 250},
        {"name": "mid", "msgs": 8, "updated": 150},
    ]}
    best2 = app._pick_resume_session(snap2)
    check("跳到最近更新的非空会话", best2 and best2["name"] == "best",
          best2 and best2.get("name"))

    print("\n[T3] 全是空会话 → 不接续、不新建")
    snap3 = {"current": "main", "sessions": [
        {"name": "main", "msgs": 0, "updated": 10},
        {"name": "chat-1", "msgs": 0, "updated": 5},
    ]}
    check("没有非空会话时返回 None", app._pick_resume_session(snap3) is None)
    check("空会话列表返回 None", app._pick_resume_session(
        {"current": "", "sessions": []}) is None)
    check("坏数据不炸", app._pick_resume_session(None) is None
          and app._pick_resume_session({"sessions": "x"}) is None)

    print("\n[T4] 自动接续事件：切会话名 + 回放历史 + 启动提示")
    app2, client2, _t2 = _app()
    app2.events.put(("_connected", {"client": client2, "alive": True,
                                    "history": HIST,
                                    "auto_session": "chat-best"}))
    app2.pump()
    check("会话名切到接续的会话", app2.st.session == "chat-best",
          app2.st.session)
    check("历史已回放",
          any(m.kind == "user" and "README" in m.text for m in app2.st.msgs),
          [m.text for m in app2.st.msgs][:3])
    check("启动提示说明已接续",
          "自动接续" in (app2.st.hint or "") or
          any("自动接续" in getattr(m, "text", "") for m in app2.st.msgs),
          app2.st.hint)

    print("\n[T5] 无真实会话：不伪造对话，停在欢迎屏")
    app3, client3, _t3 = _app()
    app3.events.put(("_connected", {"client": client3, "alive": True,
                                    "history": None, "auto_session": ""}))
    app3.pump()
    check("对话区保持为空", not app3.st.msgs, [m.text for m in app3.st.msgs])
    frame = "\n".join(U.plain(x) for x in V.render_frame(app3.st, 100, 30))
    # 欢迎屏 = 有输入框 + 无对话消息（不伪造"新对话"内容）
    check("显示欢迎屏（输入框在、无对话）",
          "输入消息" in frame and not app3.st.msgs, frame[:80])
    check("没有自动创建会话名", not str(app3.st.session or "").startswith("chat-"))
    check("没有调用新建会话", not any(
        p in ("/v1/sessions", "/v1/sessions/create") for _m, p in client3.reqs),
        client3.reqs)

    print("\n[T6] 设置项：自动接续 / 回放历史 / 启动侧栏")
    from xlly_harness.config_loader import DEFAULTS
    ui_def = DEFAULTS.get("ui") or {}
    check("DEFAULTS 登记 auto_resume_session=True",
          ui_def.get("auto_resume_session") is True, ui_def.get("auto_resume_session"))
    check("DEFAULTS 登记 resume_history=True",
          ui_def.get("resume_history") is True, ui_def.get("resume_history"))

    app4, _c4, _t4 = _app()
    app4._cfg = {"ui": {"auto_resume_session": False},
                 "model_params": {}, "permission": {}}
    check("关闭自动接续后 _want_auto_resume=False",
          app4._want_auto_resume() is False)
    app4._cfg = {"ui": {"auto_resume_session": True, "resume_history": False},
                 "model_params": {}, "permission": {}}
    check("默认开启自动接续", app4._want_auto_resume() is True)
    snap = {"current": "empty", "sessions": [
        {"name": "empty", "msgs": 0, "updated": 1},
        {"name": "best", "msgs": 3, "updated": 9},
    ]}
    best, want = app4._resume_plan(snap)
    check("回放历史关闭时不拉历史", best and best["name"] == "best" and want is False,
          (best and best["name"], want))
    app4._cfg = {"ui": {"auto_resume_session": False},
                 "model_params": {}, "permission": {}}
    best2, want2 = app4._resume_plan(snap)
    check("关掉自动接续就不选会话", best2 is None and want2 is False, (best2, want2))

    print("\n[T7] 设置面板出现新条目且能切换")
    app5, _c5, _t5 = _app()
    app5._cfg = {"ui": {"auto_resume_session": True, "resume_history": True,
                        "sidebar": False}, "model_params": {}, "permission": {}}
    app5._open_slash()
    # [2026-10-25 两级导航] 先进「会话与启动」组
    _gi = next(i for i, it in enumerate(app5.st.dialog["items"])
               if str(it.get("label") or "") == "会话与启动（切换·新建·续接）")
    app5.st.dialog["sel"] = _gi
    app5.handle_key("enter")
    labels = [it.get("label") for it in (app5.st.dialog or {}).get("items") or []]
    check("设置面板有「自动接续会话」", "自动接续会话" in labels, labels[-12:])
    check("设置面板有「接续时回放历史」", "接续时回放历史" in labels)
    check("设置面板有「启动侧栏」", "启动侧栏" in labels)
    item = next(it for it in app5.st.dialog["items"]
                if it.get("label") == "自动接续会话")
    check("自动接续项写 ui.auto_resume_session",
          ((item.get("_bool") or {}).get("path") == "ui.auto_resume_session"),
          item)
    calls = []
    app5._config_set = lambda path, value, quiet=False: (
        calls.append((path, value)) or True)
    # [2026-10-26 设置页化] 布尔项打开独立页（当前值 + 开/关），页内选「关」
    app5._settings_bool(item)
    _page_items = (app5.st.dialog or {}).get("items") or []
    _off = next(i for i, x in enumerate(_page_items)
                if x.get("_pact") == "bool" and x.get("_value") is False)
    app5.st.dialog["sel"] = _off
    app5.handle_key("enter")
    check("切换自动接续写配置", calls == [("ui.auto_resume_session", False)], calls)
    item2 = next(it for it in app5.st.dialog["items"]
                 if it.get("label") == "启动侧栏")
    app5._settings_bool(item2)
    _page_items = (app5.st.dialog or {}).get("items") or []
    _on = next(i for i, x in enumerate(_page_items)
               if x.get("_pact") == "bool" and x.get("_value") is True)
    app5.st.dialog["sel"] = _on
    app5.handle_key("enter")
    check("切换启动侧栏立即生效", app5.st.sidebar is True, app5.st.sidebar)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("启动自动接续测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
