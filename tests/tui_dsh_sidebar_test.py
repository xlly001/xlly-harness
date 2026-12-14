# -*- coding: utf-8 -*-
"""TUI 右栏「DSH 官方」分组回归（2026-11-04）。

不启动真 TUI：给 `_sidebar_rows` 喂最小 State 替身，验证
· 有 dsh 数据时渲染标题 + 会话标题/轮数；
· 无 dsh 数据时不出现该分组（不污染原布局）。
"""
import json
import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.cli import tui_sidebar_view as V  # noqa: E402
from xlly_harness.cli import tui_view as VW  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _st(dsh=None, recent=None):
    return SimpleNamespace(
        sidebar_data={"plan": {}, "tasks": [], "queue": [], "dsh": dsh or [],
                      "dsh_recent": recent or []},
        tokens={},
        ctx_chars=0,
        ctx_budget=0,
        _dummy=None,
    )


def main():
    print("[*] TUI 右栏 DSH 官方分组（离线）")
    # 造一个带 turnOutline 的 DSH_HOME，供「点击详情」用
    home = tempfile.mkdtemp(prefix="tui-dsh-")
    os.environ["DSH_HOME"] = home
    os.makedirs(os.path.join(home, "storages", "session_projcache", "sessions"),
                exist_ok=True)
    cache = {"record": {"rows": {
        "title": {"val": "【思考框架 · 强制】"},
        "sessionStats": {"val": {"turns": 1}},
        "timeContext": {"val": {"lastMessageTime": 0}},
        "turnOutline": {"val": {"turns": [
            {"turn": 1, "prompt": "第一问", "response": "第一答"},
        ]}},
    }}}
    with open(os.path.join(home, "storages", "session_projcache", "sessions",
                           "session-aaa.json"), "w", encoding="utf-8") as f:
        json.dump(cache, f)
    # 12 轮会话：详情只列前 10 轮 + 余量提示
    cache2 = {"record": {"rows": {
        "title": {"val": "长会话"},
        "sessionStats": {"val": {"turns": 12}},
        "timeContext": {"val": {"lastMessageTime": 0}},
        "turnOutline": {"val": {"turns": [
            {"turn": i, "prompt": "问%d" % i, "response": "答%d" % i}
            for i in range(1, 13)]}},
    }}}
    with open(os.path.join(home, "storages", "session_projcache", "sessions",
                           "session-many.json"), "w", encoding="utf-8") as f:
        json.dump(cache2, f)
    cache3 = {"record": {"rows": {
        "title": {"val": "超长会话"},
        "sessionStats": {"val": {"turns": 40}},
        "timeContext": {"val": {"lastMessageTime": 0}},
        "turnOutline": {"val": {"turns": [
            {"turn": i, "prompt": "问%d" % i, "response": "答%d" % i}
            for i in range(1, 41)]}},
    }}}
    with open(os.path.join(home, "storages", "session_projcache", "sessions",
                           "session-huge.json"), "w", encoding="utf-8") as f:
        json.dump(cache3, f)
    rows = [("session-aaa", "【思考框架 · 强制】", 10, 1793726000000, "default"),
            ("session-bbb", "", 0, 0, "default")]

    body = V._sidebar_body(_st(rows), 34)
    text = "\n".join(str(x) for x in body)
    check("出现「DSH 官方」分组", "DSH 官方" in text, text[-400:])
    check("显示会话标题", "思考框架" in text)
    check("显示轮数", "10轮" in text)
    check("空标题回退未命名", "未命名" in text)

    meta = V.sidebar_meta(_st(rows), 34)
    dsh_meta = [m for m in meta if m and m[0] == "dsh"]
    check("DSH 行可点击（meta=('dsh', {…})）",
          len(dsh_meta) == 2 and (dsh_meta[0][1] or {}).get("id") == "session-aaa",
          dsh_meta)

    detail = VW.ViewMixin._sidebar_detail_text(
        "dsh", {"id": "session-aaa", "title": "【思考框架 · 强制】", "turns": 1})
    check("详情含标题/轮数", "会话：【思考框架 · 强制】" in detail
          and "轮数：1" in detail, detail[:200])
    check("详情含每轮问答（读投影缓存）",
          "你：第一问" in detail and "▍第一答" in detail, detail[:400])

    many = [("session-%d" % i, "会话%d" % i, i, 0, "default") for i in range(1, 7)]
    text3 = "\n".join(str(x) for x in V._sidebar_body(_st(many), 34))
    check("超过 4 条显示余量提示", "还有 2 条" in text3, text3[-300:])

    detail2 = VW.ViewMixin._sidebar_detail_text(
        "dsh", {"id": "session-many", "title": "长会话", "turns": 12})
    check("12 轮全部列出（对话框可滚动）", detail2.count("你：") == 12,
          detail2.count("你："))
    detail3 = VW.ViewMixin._sidebar_detail_text(
        "dsh", {"id": "session-huge", "title": "超长会话", "turns": 40})
    check("超过 30 轮提示剩余", "还有 10 轮" in detail3, detail3[-200:])
    check("超长会话只列前 30 轮", detail3.count("你：") == 30, detail3.count("你："))

    recent = [{"id": "session-aaa", "title": "最近看的会话"}]
    text4 = "\n".join(str(x) for x in V._sidebar_body(_st([], recent), 34))
    check("右栏显示「最近预览」分组", "最近预览" in text4, text4[-260:])
    check("最近预览行带 h1 与标题", "h1" in text4 and "最近看的会话" in text4)
    meta4 = V.sidebar_meta(_st([], recent), 34)
    dsh4 = [m for m in meta4 if m and m[0] == "dsh"]
    check("最近预览行可点击", bool(dsh4)
          and (dsh4[-1][1] or {}).get("id") == "session-aaa", dsh4)

    body2 = V._sidebar_body(_st([]), 34)
    text2 = "\n".join(str(x) for x in body2)
    check("无数据时不渲染该分组", "DSH 官方" not in text2)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("TUI DSH 分组测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
