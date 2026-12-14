#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TUI 菜单项审计：菜单里列出的每一条，选中回车之后真的有反应吗？

与 `tui_cmd_audit.py` 的分工
----------------------------
`tui_cmd_audit.py` 只测 `completion.load_commands()` 的 89 条**命令字符串**
（走 `_run_command`）。但 TUI 有三个菜单入口，条目不只是命令字符串，
还有开关、循环切换、打开子面板等内部动作，那边一条都测不到 ——
用户说的「菜单里面有的都是假的」正是出在这一层。

本脚本覆盖 TUI 的**菜单型**入口，对**每个条目真的触发一次**，看有没有可观察后果：
  1. 设置中心 `ctrl+p` → `_open_slash()`
  2. leader 键 `ctrl+x` → `_open_leader()`

没有可观察后果 = 假条目（点了没反应，也不报错）。

[2026-10-21] `/` 从设置中心改成了**斜杠命令面板**（用户的原话：「`/` 弹窗里面
是错误的内容」）。命令面板不在本脚本审：那 163 条全是命令字符串，由
`scripts/tui_cmd_audit.py`（89 条基础命令逐条执行）+
`tests/tui_app_test.py` T125（命令表 ⊆ 面板，差集为 0）两头夹住；
在这里逐条触发等于把每条命令真跑一遍，会和那边完全重复。

用法
----
    python tests/tui_menu_audit.py              # 表格 + 假条目汇总
    python tests/tui_menu_audit.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.cli import tui_loop as L              # noqa: E402
from xlly_harness.cli import slash_commands as S        # noqa: E402


class FakeClient:
    def __init__(self):
        self.reqs = []

    def _req(self, method, path, payload=None, timeout=30):
        self.reqs.append((method, path))
        return {"ok": True}

    def status(self, retries=None):
        return {"model": "M", "session": "main", "workspace": "ws",
                "permission": {"level": "auto"}}

    def sessions(self):
        return {"workspace": "ws", "current": "main",
                "sessions": [{"name": "main"}, {"name": "work"}]}

    def models(self):
        return {"models": [{"id": "m1"}, {"id": "m2"}]}

    def chat(self, *a, **k):
        return {"ok": True, "turn_id": "t1"}

    def stream(self, *a, **k):
        return iter(())

    def tasks(self):
        return {"tasks": [], "summary": ""}

    def queue(self):
        return {"tasks": []}


class FakeTerm:
    def __init__(self, size=(100, 30)):
        self._size = size

    def size(self):
        return self._size

    def read_key(self, timeout=0.06):
        return None

    def draw(self, frame, cursor=None):
        return None

    def clear(self):
        return None

    def set_mouse(self, on):
        return None

    def set_cursor_style(self, style, blink=True):
        return None

    def enter(self):
        return None

    def leave(self):
        return None


#: 观察哪些状态位变化（菜单项的效果基本都落在这些上面）
_WATCH = ("msgs", "composer", "dialog", "popup", "hint", "quit", "mode", "agent_mode",
          "sidebar", "show_thinking", "show_tool_detail", "show_ts", "bell",
          "notify", "mouse", "scroll_speed", "scroll_accel", "leader_timeout",
          "cursor_style", "cursor_blink", "theme", "effort", "vim_mode",
          "view_top", "follow")


def snapshot(app):
    st = app.st
    out = [len(getattr(st, "msgs", []) or []), str(getattr(st, "composer", "")),
           (str((st.dialog or {}).get("kind") or ""),
            str((st.dialog or {}).get("title") or "")),
           str(getattr(st, "hint", "") or ""),
           bool(getattr(st, "quit", False)), str(getattr(st, "mode", "")),
           str(getattr(st, "agent_mode", "") or ""),
           (str((st.popup or {}).get("kind") or ""),
            int((st.popup or {}).get("sel") or 0))]
    for k in _WATCH[7:]:
        out.append(getattr(st, k, None))
    # 配置层：开关类菜单项只改配置，不改 st
    try:
        out.append(json.dumps(app._cfg, sort_keys=True, default=str))
    except Exception:                                        # noqa: BLE001
        out.append("")
    out.append(len(app.client.reqs) if hasattr(app.client, "reqs") else 0)
    return tuple(out)


def _diff(before, after):
    names = list(_WATCH) + ["配置", "请求数"]
    out = []
    for i, (b, a) in enumerate(zip(before, after)):
        if b != a:
            out.append("%s 变了" % names[i])
    return "，".join(out) or ""


def _new_app():
    """建一个审计用 App，并把「会真启动外部程序」的东西打桩。

    `/editor`（leader e）默认起 `notepad`/`vi`，且 `subprocess.run(timeout=1800)`
    —— 审计里会真的挂住最多 30 分钟。这里换成"跑完就退"的等价命令，
    既不留交互、又能观察到它确实走到了启动编辑器这一步。
    """
    app = L.App(client=FakeClient(), term=FakeTerm())
    try:
        app.editor_cmd = '"%s" -c pass' % sys.executable
    except Exception:                                        # noqa: BLE001
        pass
    return app


def audit_entry(name, open_fn):
    """打开一个菜单，逐条触发，返回 [(标签, 效果, 错误)]。"""
    rows = []
    probe = _new_app()
    try:
        open_fn(probe)
        items = list((probe.st.dialog or {}).get("items") or [])
    except Exception as e:                                   # noqa: BLE001
        return [("<打不开菜单>", "", "%s: %s" % (type(e).__name__, e))]

    for i, it in enumerate(items):
        if not isinstance(it, dict) or it.get("_header"):
            continue
        label = str(it.get("label") or "")
        app = _new_app()
        err = ""
        try:
            open_fn(app)
            dlg = app.st.dialog
            if not dlg:
                rows.append((label, "", "菜单没打开"))
                continue
            if i >= len(dlg.get("items") or []):
                rows.append((label, "", "条目下标越界"))
                continue
            dlg["sel"] = i
            before = snapshot(app)
            app._dialog_select()
            # 异步命令会回投事件，给它一点时间落地
            t0 = time.time()
            while time.time() - t0 < 0.25:
                try:
                    app.pump()
                except Exception:                            # noqa: BLE001
                    break
                time.sleep(0.005)
            eff = _diff(before, snapshot(app))
        except Exception as e:                               # noqa: BLE001
            eff = ""
            err = "%s: %s" % (type(e).__name__, e)
        rows.append((label, eff, err))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    orig_cap = S.run_command_capture
    S.run_command_capture = lambda client, cmd, ctx=None: "[stub] %s" % cmd
    entries = [
        ("设置中心 ctrl+p", lambda a: a._open_slash()),
        ("leader ctrl+x", lambda a: a._open_leader()),
    ]
    report = {}
    try:
        for name, fn in entries:
            report[name] = audit_entry(name, fn)
    finally:
        S.run_command_capture = orig_cap

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    dead_all, err_all = [], []
    for name, rows in report.items():
        print("\n════ %s ════" % name)
        for label, eff, err in rows:
            if err:
                mark = "ERR "
            elif eff:
                mark = "ok  "
            else:
                mark = "DEAD"
            print("%-4s %-28s %s" % (mark, label[:28], (err or eff)[:78]))
        dead = [r[0] for r in rows if not r[1] and not r[2]]
        errs = [r[0] for r in rows if r[2]]
        dead_all += ["%s/%s" % (name, d) for d in dead]
        err_all += ["%s/%s" % (name, e) for e in errs]
        print("  —— 共 %d 条：有效 %d，无反应 %d，报错 %d"
              % (len(rows), len([r for r in rows if r[1] and not r[2]]),
                 len(dead), len(errs)))

    print("\n" + "=" * 60)
    if dead_all:
        print("假条目（点了没反应）共 %d：" % len(dead_all))
        for d in dead_all:
            print("   - " + d)
    if err_all:
        print("报错共 %d：" % len(err_all))
        for e in err_all:
            print("   - " + e)
    if not dead_all and not err_all:
        print("两个菜单入口全部条目有效")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
