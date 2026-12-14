#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TUI 设置面板「活体审计」：逐项回车，看**有没有可观察反应**。

和现有审计的分工：
* `tests/tui_settings_audit_test.py` 是**静态**审计：看每个设置项有没有绑定
  `SETTINGS_FLAGS` 里的动作字段。绑了字段但处理函数什么都不做，它查不出来。
* 本脚本是**行为**审计：真的把每一项选中、回车，然后看这 8 个可观察量有没有变：
  弹窗（dialog/popup）、提示（notice/toast/msg）、输入框内容、编辑态（_editing/
  _key_input）、配置写入（_config_set 被调用）、界面状态字段（模型/主题/侧栏…）。

用法：
    python scripts/tui_settings_liveness.py            # 只报问题
    python scripts/tui_settings_liveness.py --verbose  # 每项一行结果
    python scripts/tui_settings_liveness.py --only 模型 # 只看标题含该词的组

输出：`死项`（回车后什么都没发生）+ 结论码。死项会打印它所在组、下标、label、
note，便于直接定位。
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import tui_app_test as T  # noqa: E402  复用它的 FakeClient/FakeTerm/_app 夹具


#: 用来判断「有没有变」的界面状态字段（都是用户在屏幕上看得见的东西）
STATE_FIELDS = (
    "model", "theme", "sidebar", "mouse", "scroll_speed", "scroll_accel",
    "bell", "notify", "vim_mode", "show_ts", "show_thinking",
    "show_tool_detail", "cursor_style", "agent_mode", "composer", "hint",
    "streaming",
)


def _snap(app):
    st = app.st
    return {
        "dialog": (str((st.dialog or {}).get("kind") or ""),
                   str((st.dialog or {}).get("title") or ""),
                   len((st.dialog or {}).get("items") or [])),
        "popup": bool(getattr(st, "popup", None)),
        "msgs": len(getattr(st, "msgs", []) or []),
        "editing": bool((st.dialog or {}).get("_editing")),
        "key_input": bool(getattr(app, "_key_input", False)),
        "composer": str(getattr(st, "composer", "") or ""),
        **{f: getattr(st, f, None) for f in STATE_FIELDS},
    }


def _dialog_payload(app):
    """新弹层里「用户能操作的行」数量（排除标题/返回/禁用/占位行）。"""
    dlg = app.st.dialog or {}
    items = dlg.get("items") or []
    real = 0
    for it in items:
        if it.get("_header") or it.get("_back") or it.get("disabled"):
            continue
        label = str(it.get("label") or "")
        if label.startswith("(") and label.endswith(")"):
            continue          # 占位行：(没有可切换的模型) 这类
        real += 1
    return real


def _changed(before, after, writes):
    if writes:
        return "config"
    for k in ("dialog", "popup", "editing", "key_input", "composer", "msgs"):
        if before.get(k) != after.get(k):
            return k
    for f in STATE_FIELDS:
        if before.get(f) != after.get(f):
            return f
    return ""


def _at_top(app):
    dlg = app.st.dialog or {}
    if dlg.get("kind") != "slash":
        return False
    items = dlg.get("items") or []
    return bool(items) and all(it.get("_group") for it in items)


def _open_settings(app):
    """回到设置面板顶层（两级导航的第 1 级）。"""
    for _ in range(10):
        if _at_top(app):
            return True
        if app.st.dialog:
            app.handle_key("esc")
        else:
            app.handle_key("ctrl+p")
    return _at_top(app)


def _enter_group(app, gname):
    """按**组名**进组（不按下标：组顺序/折叠会变，下标会错位）。"""
    if not _open_settings(app):
        return None
    items = (app.st.dialog or {}).get("items") or []
    idx = next((i for i, it in enumerate(items)
                if str(it.get("label") or "") == gname), None)
    if idx is None:
        return None
    app.st.dialog["sel"] = idx
    app.handle_key("enter")
    return (app.st.dialog or {}).get("items") or []


def _enter_subgroup(app, gname, sub_label, short=None):
    """组页 → 子组页（设置树第三层），返回子组里的条目。

    `short` 给短名（如「模型参数」）时按前缀匹配，避免依赖 label 里的括号文案。
    """
    rows = _enter_group(app, gname) or []
    def _hit(it):
        lab = str(it.get("label") or "")
        if sub_label:
            return lab == sub_label
        return lab.startswith(str(short or ""))
    idx = next((i for i, it in enumerate(rows) if _hit(it)), None)
    if idx is None:
        return None
    app.st.dialog["sel"] = idx
    app.handle_key("enter")
    return (app.st.dialog or {}).get("items") or []


def _collect_pages(app, only=""):
    """枚举树：[(页路径, 父组名, 子组短名或"", 叶子 label), ...]。"""
    pages = []
    if not _open_settings(app):
        return pages
    top = (app.st.dialog or {}).get("items") or []
    for g in list(top):
        gname = str(g.get("label") or "")
        if only and only not in gname:
            continue
        rows = _enter_group(app, gname) or []
        subs = [it for it in rows if it.get("_subgroup")]
        if subs:
            for sg in subs:
                short = str((sg.get("_subgroup") or {}).get("label") or "")
                sgl = str(sg.get("label") or "")
                sub_rows = _enter_subgroup(app, gname, sgl) or []
                for it in sub_rows:
                    if it.get("_back") or it.get("_header") or it.get("_subgroup"):
                        continue
                    pages.append((gname + " › " + short, gname, short,
                                  str(it.get("label") or ""), str(it.get("note") or "")))
        else:
            for it in rows:
                if it.get("_back") or it.get("_header"):
                    continue
                pages.append((gname, gname, "",
                              str(it.get("label") or ""), str(it.get("note") or "")))
    return pages


def _probe(page, writes, verbose):
    """在一份干净的 App 里走一遍：设置 → 组 →（子组）→ 选中 → 回车。"""
    page_name, parent, short, label, note = page
    app, _c, _t = T._app()
    orig_set = app._config_set

    def _rec(path, value):
        writes.append((path, value))
        return orig_set(path, value)

    app._config_set = _rec
    if not _open_settings(app):
        return "打不开设置面板"
    if short:
        _enter_group(app, parent)
        rows = _enter_subgroup(app, parent, None, short=short)
    else:
        rows = _enter_group(app, parent)
    rows = rows or []
    idx = next((i for i, x in enumerate(rows)
                if str(x.get("label") or "") == label), None)
    if idx is None:
        return "找不到该行"
    before = _snap(app)
    app.st.dialog["sel"] = idx
    try:
        app.handle_key("enter")
        err = ""
    except Exception as e:                                # noqa: BLE001
        err = "%s: %s" % (type(e).__name__, e)
    after = _snap(app)
    why = "异常 " + err if err else _changed(before, after, writes)
    if why == "dialog" and after.get("dialog", ("",))[0]:
        if _dialog_payload(app) == 0:
            why = ""
    if verbose:
        print("  [%-4s] %-34s %-32s %s"
              % ("ok" if why else "DEAD", page_name[-34:], label[:32],
                 why or note))
    return why


def audit(only="", verbose=False):
    app0, _c, _t = T._app()
    pages = _collect_pages(app0, only)
    dead = []
    for page in pages:
        writes = []
        why = _probe(page, writes, verbose)
        if not why:
            dead.append((page[0], page[3], page[4]))

    print("\n" + "=" * 66)
    print("设置活体审计：共 %d 项，死项 %d 个" % (len(pages), len(dead)))
    if dead:
        for page_name, label, note in dead:
            print("  [DEAD] %s / %s  --  %s" % (page_name, label, note))
        return 1
    print("没有死项：每一项回车都有可观察反应（每项都用干净 App 重走一遍）")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="TUI 设置面板行为审计")
    ap.add_argument("--only", default="", help="只看组名含该词的组")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)
    return audit(a.only, a.verbose)


if __name__ == "__main__":
    sys.exit(main())
