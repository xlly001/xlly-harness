# -*- coding: utf-8 -*-
"""TUI 显示审计：各种状态 × 各种终端尺寸，自动检测渲染缺陷。

[2026-10-21] 用来**主动**找显示问题，而不是等用户截图。检测项：
  1. 行数超过终端行数（会把内容顶出屏幕 / 触发滚动抖动）
  2. 行宽超过终端列数（真终端会折行，把边框挤乱）
  3. 残留控制字符（\\r / \\t / C0）—— 真终端遇到 \\r 会回到行首覆盖内容
  4. ANSI 序列被"切断"（只剩 \\x1b 开头、没有收尾字母）—— 会让后面整行变色
  5. 侧栏竖线不在固定显示列（布局错位）

运行：python tests/tui_display_audit.py
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from xlly_harness.cli import tui_app as V          # noqa: E402
from xlly_harness.cli import ui_spec as U          # noqa: E402
from xlly_harness.cli.widths import dw             # noqa: E402
from tui_cmd_audit import FakeClient, FakeTerm     # noqa: E402
from xlly_harness.cli import tui_loop as L         # noqa: E402

#: 覆盖常见终端尺寸（含窄屏与超宽）
SIZES = [(40, 12), (60, 20), (80, 24), (100, 30), (120, 40), (200, 50)]

_ANSI_SEQ = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_CTRL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f]")


def _app():
    return L.App(client=FakeClient(), term=FakeTerm())


def _inspect(name, st):
    """渲染一个状态，返回问题列表。"""
    issues = []
    for cols, rows in SIZES:
        try:
            frame = V.render_frame(st, cols, rows)
        except Exception as e:                              # noqa: BLE001
            issues.append("%dx%d 渲染抛异常 %s: %s" % (cols, rows, type(e).__name__, e))
            continue
        if len(frame) > rows:
            issues.append("%dx%d 行数 %d > %d" % (cols, rows, len(frame), rows))
        for i, ln in enumerate(frame):
            plain = U.plain(ln)
            w = dw(ln)
            if w > cols:
                issues.append("%dx%d 第%d行宽 %d > %d | %s"
                              % (cols, rows, i, w, cols, plain[:40]))
            # 残留控制字符（\r 会把光标拉回行首覆盖内容）
            if "\r" in plain or "\t" in plain or _CTRL_CHARS.search(plain):
                issues.append("%dx%d 第%d行有控制字符 | %r"
                              % (cols, rows, i, plain[:40]))
            # ANSI 被切断：去掉完整序列后仍残留 ESC
            if "\x1b" in _ANSI_SEQ.sub("", ln):
                issues.append("%dx%d 第%d行 ANSI 序列被切断 | %r"
                              % (cols, rows, i, ln[:50]))
        # 侧栏竖线必须落在固定显示列
        if getattr(st, "sidebar", False) and cols >= 80:
            scols = set()
            for ln in frame:
                p = U.plain(ln)
                j = p.rfind("│")
                if j >= 0:
                    scols.add(dw(p[:j]))
            if len(scols) > 2:          # 允许工具块自带的另一条轨道
                issues.append("%dx%d 侧栏竖线列不固定 %s" % (cols, rows, sorted(scols)[:6]))
    return issues


def _states():
    """构造各种待测状态：(名字, State)。"""
    out = []

    # 1) 空状态 / 欢迎页
    st = V.State()
    out.append(("空状态", st))

    # 2) 普通对话（含中文、长行）
    st = V.State()
    st.msgs = [
        V.Msg("user", "帮我看一下这个渲染问题，顺便把中文长文本也测一下" * 3, ts=1.0),
        V.Msg("assistant", "好的，这是一段较长的中文回复。" * 8, ts=2.0),
    ]
    out.append(("普通对话", st))

    # 3) 工具块：折叠 / 展开 / 失败
    st = V.State()
    st.msgs = [
        V.Msg("tool", name="run_shell", args={"command": "python probe.py", "cwd": "/tmp"},
              preview="\n".join("out %d" % i for i in range(30)), ok=True, lines_n=30),
        V.Msg("tool", name="read_file", args={"path": "a/b/c.py"},
              preview="x = 1\ny = 2", ok=True, expanded=True),
        V.Msg("tool", name="web_fetch", args={"url": "https://example.com/a/b/c"},
              preview="Traceback...", ok=False),
        V.Msg("tool", name="edit_file",
              args={"path": "core.py", "old_text": "a=1\nb=2", "new_text": "a=9\nb=2"},
              ok=True),
    ]
    out.append(("工具块(折叠/展开/失败/diff)", st))

    # 4) 思考块
    st = V.State()
    st.msgs = [V.Msg("thinking", "让我想想这个问题。" * 20, elapsed=1.5, expanded=True)]
    out.append(("思考块展开", st))

    # 5) 带 CRLF 与 Tab 的外部输出（回归用例）
    st = V.State()
    st.msgs = [V.Msg("tool", name="run_shell", args={"command": "x"},
                     preview="\r\n".join("line %d\tvalue" % i for i in range(10)),
                     ok=True, expanded=True, lines_n=10)]
    out.append(("CRLF+Tab 输出", st))

    # 6) 各类面板：走原生命令打开（比快捷键可靠，覆盖更全）
    for native in ("models", "sessions", "status", "config", "files",
                   "commands", "themes", "tools"):
        app = _app()
        try:
            app._run_ui_command(native)
        except Exception:                                   # noqa: BLE001
            continue
        if app.st.dialog:
            out.append(("面板:%s" % (app.st.dialog.get("kind") or native), app.st))

    # 6b) 斜杠面板 / @ 引用：必须走字符事件（不是按键名）
    for ch, tag in (("/", "斜杠面板"), ("@", "文件引用")):
        app = _app()
        try:
            app.handle_key(("char", ch))
        except Exception:                                   # noqa: BLE001
            continue
        if app.st.dialog:
            out.append((tag, app.st))

    # 6c) `/` 斜杠命令面板 / ctrl+p 设置中心
    for tag, key in (("斜杠命令 /", ("char", "/")),
                     ("设置中心 ctrl+p", "ctrl+p")):
        app = _app()
        try:
            app.handle_key(key)
        except Exception:                                   # noqa: BLE001
            pass
        if app.st.dialog:
            out.append((tag, app.st))

    # 6d) 浮层确认框（圆角小框盖在对话上，上下文仍可见）
    for tag, open_it in (
            ("confirm_undo", lambda a: a._open_confirm_undo()),
            ("confirm_compact", lambda a: a._open_confirm_compact()),
            ("confirm_cmd", lambda a: a._open_confirm_cmd("/new")),
            ("message",
             lambda a: a._open_message_menu(V.Msg("user", "要改这句", ts=1.0))),
    ):
        app = _app()
        app.st.msgs = [V.Msg("user", "把 README 里的错别字改掉", ts=1.0),
                       V.Msg("assistant", "找到 3 处，要我改吗？", ts=2.0)]
        try:
            open_it(app)
        except Exception:                                   # noqa: BLE001
            continue
        if app.st.dialog:
            out.append(("浮层框:%s" % tag, app.st))

    # 11) 对抗性内容：超长不可断行、CJK、emoji、组合字符（宽度计算的经典坑）
    st = V.State()
    st.msgs = [
        V.Msg("assistant", "A" * 400, ts=1.0),
        V.Msg("assistant", "中文" * 200, ts=2.0),
        V.Msg("assistant", "🙂🎉🚀" * 60, ts=3.0),
        V.Msg("assistant", "é" * 100 + " 组合字符", ts=4.0),
    ]
    out.append(("对抗性内容(超长/CJK/emoji/组合)", st))

    # 12) 超长路径与参数
    st = V.State()
    st.msgs = [
        V.Msg("tool", name="read_file",
              args={"path": "E:/very/long/path/" + "dir/" * 30 + "file.py"},
              preview="ok", ok=True, expanded=True),
        V.Msg("tool", name="run_shell",
              args={"command": "python " + "x" * 300},
              preview="done", ok=True, expanded=True),
    ]
    out.append(("超长路径/命令", st))

    # 7) toast / 通知
    app = _app()
    app._notice("这是一条比较长的提示信息，用来测试 toast 是否会超出终端宽度" * 2)
    out.append(("toast 提示", app.st))

    # 8) 计划 / 目标面板
    app = _app()
    app.st.agent_mode = "plan"
    app.st.goal_active = {"label": "计划", "state": "running", "steps": 3, "round": 2,
                          "max_rounds": 5, "tokens": 1234}
    out.append(("目标进度面板", app.st))

    # 9) 侧栏开 + 工具块
    st = V.State()
    st.sidebar = True
    st.msgs = [
        V.Msg("assistant", "侧栏对齐测试" * 10, ts=1.0),
        V.Msg("tool", name="run_shell", args={"command": "ls -la"},
              preview="a\nb\nc", ok=True, expanded=True),
    ]
    out.append(("侧栏+工具块", st))

    # 10) 流式输出中
    st = V.State()
    st.streaming = True
    st.msgs = [V.Msg("assistant", "正在流式输出的一段内容" * 5, ts=1.0)]
    out.append(("流式输出", st))

    return out


def main():
    total = 0
    for name, st in _states():
        issues = _inspect(name, st)
        if issues:
            total += len(issues)
            print("\n[问题] %s —— %d 处" % (name, len(issues)))
            seen = set()
            for it in issues:
                # 同类问题只打印前 3 条，避免刷屏
                key = re.sub(r"\d+", "#", it)
                if key in seen:
                    continue
                seen.add(key)
                print("   - " + it)
        else:
            print("[ok] %s" % name)
    print("\n" + "=" * 50)
    if total:
        print("发现 %d 处显示问题" % total)
        sys.exit(1)
    print("显示审计通过：无越界、无控制字符残留、ANSI 完整、侧栏对齐")
    sys.exit(0)


if __name__ == "__main__":
    main()
