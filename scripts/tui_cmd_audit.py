#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令面板审计：`/help` 里列出的每条命令，在 TUI 里真的有反应吗？

为什么要有它
------------
用户反馈「菜单里面有的都是假的」——命令面板列出了 `/xxx`，选中/回车之后
界面什么都没变、也没报错。根因是命令面登记在 4 个地方（HELP / `_slash` /
TUI 的 CLI_NATIVE+CLI_ARG+extras / fcli.HELP），没有任何机制保证
「列出来的 == 能用的」。`tests/cli_command_registry_test.py` 只查字面量存在，
查不出「有分支但分支是空转」。

本脚本的做法：对每条命令真的调一次入口，然后看**有没有任何可观察后果**
（新增消息 / 弹面板 / toast / notice / 发请求 / 退出）。没有 = 假命令。

用法
----
    python scripts/tui_cmd_audit.py            # 表格 + 假命令汇总
    python scripts/tui_cmd_audit.py --json
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_app as V  # noqa: E402
from xlly_harness.cli import tui_loop as L  # noqa: E402
from xlly_harness.cli import commands as CMDS  # noqa: E402
from xlly_harness.cli import completion  # noqa: E402


class FakeClient:
    def __init__(self):
        self.reqs = []

    def _req(self, method, path, payload=None, timeout=30):
        self.reqs.append((method, path))
        return {"ok": True}

    def status(self, retries=None):
        return {"model": "M", "session": "main", "workspace": "ws"}

    def sessions(self):
        return {"workspace": "ws", "current": "main", "sessions": []}

    def chat(self, *a, **k):
        return {"ok": True, "turn_id": "t1"}

    def stream(self, *a, **k):
        return iter(())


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


def snapshot(app):
    st = app.st
    return (len(st.msgs), st.composer, bool(st.dialog), bool(st.hint),
            len(app.client.reqs) if hasattr(app.client, "reqs") else 0,
            bool(st.quit), bool(getattr(app, "_rename_input", False)),
            bool(getattr(app, "_ws_input", False)),
            bool(getattr(app, "_ask_input", False)), st.mode, st.agent_mode)


def effect(app, before):
    after = snapshot(app)
    if after == before:
        return None
    diff = []
    names = ("消息数", "输入框", "对话框", "提示", "请求数", "退出",
             "重命名输入", "工作区输入", "回答输入", "模式", "架构")
    for i, (b, a) in enumerate(zip(before, after)):
        if b != a:
            diff.append("%s %r->%r" % (names[i], b, a))
    return "，".join(diff)


def audit():
    cmds, _desc = completion.load_commands()
    # 命令层打桩：真命令会调模型 / 跑外部程序，审计只关心"有没有接线"
    orig = L.__dict__.get("run_command_capture", None)
    from xlly_harness.cli import slash_commands as S
    orig_cap = S.run_command_capture
    S.run_command_capture = lambda client, cmd, ctx=None: "[stub] %s" % cmd
    rows = []
    try:
        for cmd in cmds:
            app = L.App(client=FakeClient(), term=FakeTerm())
            before = snapshot(app)
            err = ""
            try:
                app._run_command(cmd)
                # 异步命令（_run_capture_async）会回投事件，给它一点时间
                t0 = time.time()
                while time.time() - t0 < 0.25:
                    app.pump()
                    time.sleep(0.005)
            except Exception as e:                            # noqa: BLE001
                err = "%s: %s" % (type(e).__name__, e)
            eff = effect(app, before)
            rows.append({"cmd": cmd, "effect": eff or "", "error": err,
                         "ok": bool(eff) and not err})
    finally:
        S.run_command_capture = orig_cap
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    rows = audit()
    dead = [r for r in rows if not r["ok"] and not r["error"]]
    errs = [r for r in rows if r["error"]]
    if args.json:
        print(json.dumps({"rows": rows, "dead": dead, "errors": errs},
                         ensure_ascii=False, indent=2))
        return 0 if not dead and not errs else 1

    for r in rows:
        mark = "ok  " if r["ok"] else ("ERR " if r["error"] else "DEAD")
        detail = r["error"] or r["effect"]
        print("%-4s %-22s %s" % (mark, r["cmd"], detail[:90]))
    print("\n共 %d 条：有效 %d，无反应 %d，报错 %d"
          % (len(rows), len([r for r in rows if r["ok"] and not r["error"]]),
             len(dead), len(errs)))
    if dead:
        print("假命令（点了没反应）: " + " ".join(r["cmd"] for r in dead))
    if errs:
        print("报错: " + " ".join(r["cmd"] for r in errs))
    return 0 if not dead and not errs else 1


if __name__ == "__main__":
    sys.exit(main())
