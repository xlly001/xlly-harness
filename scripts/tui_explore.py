#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TUI 探索式测试：把界面按用户的用法"点一遍"，专找描述不出来的 bug。

为什么要有它
------------
`tests/tui_app_test.py` 是**断言驱动**的（我知道要看什么才写得出来）。而真实
故障往往出现在"没人想到去断言的组合"里：某个对话框在窄屏下越界、流式中途
resize 之后帧行数不对、某个键在某种状态下抛异常被 `_draw_frame` 的
`except Exception: return False` 静默吃掉（界面上什么都不显示）。

本脚本做三件事：
1. 用真实 `render_frame` 渲染（不是假渲染），逐尺寸校验**行数/宽度**不越界；
2. 每一步都调 `App._draw_frame()`，它返回 False 就说明渲染**抛过异常**——
   这条路径在真机上就是"界面卡住不动"，而日志里什么也没有；
3. 覆盖长会话 / 流式中断 / resize / 全部对话框 / 粘贴 / 折叠 / 滚动的组合。

用法
----
    python scripts/tui_explore.py            # 全部场景，失败退出码 1
    python scripts/tui_explore.py -v         # 每步都打印
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_app as V  # noqa: E402
from xlly_harness.cli import tui_loop as L  # noqa: E402
from xlly_harness.cli.widths import dw as _dw  # noqa: E402

SIZES = [(40, 12), (60, 20), (80, 24), (100, 30), (140, 45)]


class FakeClient:
    """够用就行的假后端：所有接口都给可渲染的真实形状。"""

    def __init__(self):
        self.chats, self.reqs, self.answers = [], [], []
        self.interrupts, self.steers = [], []
        self.events = []

    def chat(self, text, session=None, images=None):
        self.chats.append((text, session, images))
        return {"ok": True, "turn_id": "t1", "session": session or "main"}

    def stream(self, turn_id, timeout=600, poll_interval=0.2, on_idle=None):
        for ev, data in self.events:
            yield ev, data

    def status(self, retries=None):
        return {"model": "DeepSeek-V4.1-Flash", "session": "main",
                "workspace": "ws", "tokens": {"prompt": 12000}}

    def sessions(self):
        return {"workspace": "ws", "current": "main",
                "sessions": [{"name": "main", "msgs": 3},
                             {"name": "一个很长的会话名字用来撞宽度限制", "msgs": 1}]}

    def switch_session(self, name):
        return {"ok": True}

    def interrupt(self, turn_id):
        self.interrupts.append(turn_id)
        return {"ok": True}

    def steer(self, turn_id, text):
        self.steers.append((turn_id, text))
        return {"ok": True}

    def answer(self, turn_id, text):
        self.answers.append((turn_id, text))
        return {"ok": True}

    def _req(self, method, path, payload=None, timeout=30):
        self.reqs.append((method, path))
        if path == "/v1/models":
            return {"providers": [{"key": "deepseek", "label": "DeepSeek",
                                   "models": [{"name": "DeepSeek-V4.1-Flash",
                                               "id": "deepseek-flash",
                                               "context_window": 1000000}]}]}
        if path == "/v1/plan/pending":
            return {"pending": True, "phase": "plan", "goal": "修表格错位", "steps": 3}
        if path == "/v1/tasks":
            return {"tasks": [{"text": "改错别字", "done": True},
                              {"text": "跑回归", "done": False}], "summary": "1/2"}
        if path == "/v1/queue":
            return {"tasks": [{"task": "整理截图"}]}
        if path == "/v1/status":
            return self.status()
        return {"ok": True}


class FakeTerm:
    def __init__(self, size=(100, 30)):
        self._size = size
        self.out = io.StringIO()
        self.mouse = True
        self.cursor_style = "block"
        self.frames = []

    def size(self):
        return self._size

    def enter(self):
        pass

    def leave(self):
        pass

    def set_mouse(self, on):
        self.mouse = bool(on)

    def set_cursor_style(self, style, blink=True):
        self.cursor_style = str(style)

    def clear(self):
        self.out.seek(0)
        self.out.truncate(0)

    def read_key(self, timeout=0.06):
        return None

    def draw(self, frame, cursor=None):
        self.frames.append(len(frame))


FAILS = []


def fail(step, msg):
    FAILS.append((step, msg))
    print("  [!!] %-38s %s" % (step, msg))


def check_render(app, step, sizes=None):
    """真实渲染 + 越界检查。render_frame 抛异常在这里会直接暴露。"""
    for cols, rows in (sizes or SIZES):
        try:
            lines = V.render_frame(app.st, cols, rows)
        except Exception as e:                                # noqa: BLE001
            fail(step, "render_frame(%d,%d) 抛 %s: %s"
                 % (cols, rows, type(e).__name__, e))
            traceback.print_exc()
            continue
        if len(lines) > rows:
            fail(step, "行数越界 %d>%d @%dx%d" % (len(lines), rows, cols, rows))
        for i, ln in enumerate(lines):
            w = _dw(ln)
            if w > cols:
                fail(step, "宽度越界 %d>%d @%dx%d 第%d行: %r"
                     % (w, cols, cols, rows, i, ln[:60]))
                break
    # _draw_frame 返回 False = 内部吞了异常（真机上表现为界面不动）
    app.term._size = (100, 30)
    if app._draw_frame() is False:
        fail(step, "_draw_frame 吞掉了渲染异常（真机上界面会卡住）")


def sanity(app, step):
    st = app.st
    if not (0 <= int(getattr(st, "cur", 0)) <= len(st.composer or "")):
        fail(step, "光标越界 cur=%r len=%d" % (getattr(st, "cur", None),
                                              len(st.composer or "")))
    if int(getattr(st, "view_top", 0)) < 0:
        fail(step, "view_top 为负 %r" % st.view_top)
    if getattr(app, "running", False) and not st.streaming:
        fail(step, "running=True 但 streaming=False（状态机不一致）")
    if st.dialog is not None:
        d = getattr(st.dialog, "kind", None) if not isinstance(st.dialog, dict) else st.dialog.get("kind")
        if d is None:
            fail(step, "dialog 存在但没有 kind: %r" % (st.dialog,))


def keys(app, seq, step, render_each=True):
    for k in seq:
        app.handle_key(("char", k) if isinstance(k, str) and len(k) == 1 else k)
        if render_each:
            check_render(app, "%s[%r]" % (step, k))
            sanity(app, "%s[%r]" % (step, k))


def scenario_basic():
    print("\n[1] 基本输入与编辑")
    app = L.App(client=FakeClient(), term=FakeTerm())
    keys(app, ["你", "好", "a", "b"], "输入")
    keys(app, ["backspace", "backspace"], "退格")
    keys(app, ["left", "left", "right"], "光标")
    keys(app, ["ctrl+a", "ctrl+e", "ctrl+w"], "行编辑")
    keys(app, ["ctrl+z", "ctrl+y"], "撤销重做")
    app.st.composer = ""
    return app


def scenario_dialogs():
    print("\n[2] 全部对话框：打开 / 导航 / Esc / 窄屏")
    app = L.App(client=FakeClient(), term=FakeTerm())
    seqs = [
        ("斜杠命令", [("char", "/")]),
        ("设置中心", ["ctrl+p"]),
        ("leader 面板", ["ctrl+x"]),
        ("会话", ["ctrl+p", "esc"]),
        ("帮助", ["ctrl+p", "esc"]),
    ]
    for name, seq in seqs:
        keys(app, seq, "打开" + name)
        check_render(app, name + "窄屏", sizes=[(40, 12), (60, 20)])
        app.handle_key("esc")
        check_render(app, name + "关闭后")
    # 面板里上下移动 + Enter + 输入过滤
    app.handle_key("ctrl+p")
    keys(app, ["down", "down", "up"], "面板导航")
    keys(app, ["/", "m", "o"], "面板过滤")
    keys(app, ["backspace", "backspace", "backspace"], "过滤退格")
    app.handle_key("enter")
    check_render(app, "面板回车后")
    app.handle_key("esc")
    return app


def scenario_stream():
    print("\n[3] 流式事件序列（含中断 / resize / 空正文）")
    ev = [
        ("start", {}),
        ("thinking", {}),
        ("reasoning", {"text": "先想一下"}),
        ("reasoning", {"text": "，再动手"}),
        ("thinking_done", {}),
        ("step", {"n": 1}),
        ("tools_planned", {"names": ["read_file", "grep"]}),
        ("content", {"text": "好的"}),
        ("tool_call", {"name": "read_file", "args": {"path": "a.py"}}),
        ("tool_result", {"id": "t1", "name": "read_file", "ok": False,
                         "preview": "permission denied", "elapsed": 0.3}),
        ("usage", {"prompt": 100, "completion": 20}),
        ("hotload", {"text": "tools", "changed": 2, "failed": 1}),
        ("final", {"content": "好的"}),
        ("end", {"status": "ok"}),
    ]
    app = L.App(client=FakeClient(), term=FakeTerm())
    for ev_name, data in ev:
        app.apply_event(ev_name, data)
        check_render(app, "流式 " + ev_name)
        sanity(app, "流式 " + ev_name)
        if ev_name == "content":
            # 流式中途 resize：最容易出越界的时刻
            for size in [(40, 12), (140, 45), (80, 24)]:
                app.term._size = size
                check_render(app, "流式 resize %dx%d" % size)
    # 中断路径
    app2 = L.App(client=FakeClient(), term=FakeTerm())
    app2.st.streaming = True
    app2.running = True
    app2.turn_id = "t1"
    app2.handle_key("esc")
    check_render(app2, "流式中 Esc 中断")
    sanity(app2, "中断后")
    # 只有工具、没有正文的回合（final 兜底路径）
    app3 = L.App(client=FakeClient(), term=FakeTerm())
    app3.apply_event("tool_call", {"name": "x", "args": {}})
    app3.apply_event("tool_result", {"ok": True, "preview": "done"})
    app3.apply_event("final", {"content": "只有工具时的正文"})
    check_render(app3, "无正文回合")
    return app


def scenario_long():
    print("\n[4] 长会话：滚动 / 折叠 / 极端尺寸")
    app = L.App(client=FakeClient(), term=FakeTerm())
    st = app.st
    for i in range(120):
        st.msgs.append(V.Msg("user" if i % 3 == 0 else "assistant",
                             "第 %d 条：中文正文，用来撞折行与宽度。" % i,
                             ts=1000.0 + i))
        if i % 7 == 0:
            st.msgs.append(V.Msg("tool", name="read_file", args={"path": "a%d.py" % i},
                                 preview="line\nline", ok=True, elapsed=0.1))
        if i % 11 == 0:
            st.msgs.append(V.Msg("thinking", "想一下 " * 8))
    for k in ["up", "up", "down", "pgup", "pgdn", "home", "end"]:
        app.handle_key(k)
        check_render(app, "长会话 " + k)
        sanity(app, "长会话 " + k)
    # 折叠 / 展开
    for k in ["ctrl+o", "ctrl+t", "ctrl+o", "ctrl+t"]:
        app.handle_key(k)
        check_render(app, "折叠 " + k)
    check_render(app, "极端 20x6", sizes=[(20, 6)])
    check_render(app, "极端 200x60", sizes=[(200, 60)])


def scenario_paste_ask():
    print("\n[5] 粘贴多行 / 提问卡片")
    app = L.App(client=FakeClient(), term=FakeTerm())
    app.apply_event("ask_user", {"turn_id": "t1", "question": "选哪个？",
                                 "options": ["A", "B", "C"], "allow_input": True})
    check_render(app, "提问卡片")
    sanity(app, "提问卡片")
    for size in [(40, 12), (60, 20)]:
        app.term._size = size
        check_render(app, "提问窄屏 %dx%d" % size)
    app.term._size = (100, 30)
    keys(app, ["A"], "提问里输入")
    app.handle_key("enter")
    check_render(app, "提问回答后")
    # 多行粘贴（模拟 VS Code 的 bracketed paste 文本直接进 composer）
    app.st.composer = "第一行\n第二行\n第三行"
    app.st.cur = len(app.st.composer)
    check_render(app, "多行粘贴")
    app.handle_key("esc")
    check_render(app, "多行后 Esc")


def scenario_commands():
    print("\n[6] 斜杠命令入口（不连后端，只看界面不炸）")
    app = L.App(client=FakeClient(), term=FakeTerm())
    for cmd in ["/help", "/tasks", "/models", "/sessions", "/status", "/nope"]:
        app.st.composer = cmd
        app.st.cur = len(cmd)
        check_render(app, "命令 " + cmd)
        # 只测界面态：不真提交（会发 HTTP），清空继续
        app.st.composer = ""
        app.st.cur = 0


def scenario_mouse():
    print("\n[7] 鼠标：全屏 hover 网格 / 点击 / 拖拽")
    app = L.App(client=FakeClient(), term=FakeTerm((100, 30)))
    cols, rows = 100, 30
    # 全屏网格 hover（按钮高亮是逐行命中表，最容易在这里踩越界）
    for y in range(1, rows + 1):
        for x in (1, cols // 2, cols):
            app.handle_key(("mouse_move", x, y))
        if y % 5 == 0:
            check_render(app, "hover y=%d" % y)
    # 点击：菜单行、按钮行、侧栏、空白
    for x, y in [(5, 3), (5, rows - 3), (cols - 2, 5), (1, rows), (cols // 2, rows - 1)]:
        app.handle_key(("mouse_click", x, y))
        check_render(app, "click %d,%d" % (x, y))
        app.handle_key(("mouse_release", x, y))
        sanity(app, "click %d,%d" % (x, y))
    # 拖拽选择
    app.handle_key(("mouse_click", 10, 10))
    for y in range(10, 20):
        app.handle_key(("mouse_drag", 20, y))
    app.handle_key(("mouse_release", 20, 20))
    check_render(app, "拖拽后")
    # 侧栏开着时鼠标点侧栏
    app.st.sidebar = True
    for y in range(2, 12):
        app.handle_key(("mouse_click", 2, y))
        app.handle_key(("mouse_release", 2, y))
    check_render(app, "侧栏点击后")


def scenario_search_shell():
    print("\n[8] Ctrl+R 搜索 / shell 模式 / 侧栏")
    app = L.App(client=FakeClient(), term=FakeTerm())
    app.history = ["解释这个仓库的构建流程", "跑回归", "看日志"]
    app.handle_key("ctrl+r")
    check_render(app, "搜索打开")
    keys(app, ["回", "归"], "搜索输入")
    app.handle_key("up")
    app.handle_key("down")
    check_render(app, "搜索结果导航")
    app.handle_key("esc")
    check_render(app, "搜索关闭")
    # shell 模式
    keys(app, ["!"], "进入 shell 模式")
    check_render(app, "shell 模式")
    keys(app, ["l", "s"], "shell 输入")
    app.handle_key("esc")
    check_render(app, "shell 退出")
    # 侧栏开 / 关（含超长工作区名）
    app.st.sidebar = True
    app.st.ws_name = "一个非常非常长的工作区名字用来看是否越界"
    check_render(app, "侧栏超长名", sizes=[(80, 24), (100, 30), (140, 45)])
    app.st.sidebar = False
    check_render(app, "侧栏关闭")


def scenario_dialog_inputs():
    print("\n[9] 重命名 / fork 输入态 / 设置中心")
    app = L.App(client=FakeClient(), term=FakeTerm())
    for flag in ("_rename_input", "_fork_input", "_key_input", "_ws_input"):
        setattr(app, flag, True)
        keys(app, ["a", "b"], flag + " 输入")
        app.handle_key("esc")
        check_render(app, flag + " 取消后")
    # 设置中心：Ctrl+P → 设置项逐项切换
    app.handle_key("ctrl+p")
    for _ in range(3):
        app.handle_key("down")
    app.handle_key("enter")
    check_render(app, "设置中心")
    for _ in range(12):
        app.handle_key("down")
        check_render(app, "设置项导航")
    for _ in range(3):
        app.handle_key("enter")
        check_render(app, "设置项切换")
    app.handle_key("tab")
    app.handle_key("left")
    app.handle_key("right")
    app.handle_key("esc")
    check_render(app, "设置关闭")


def scenario_panels():
    print("\n[10] 计划待批准 / 目标进度 / 图片计数")
    app = L.App(client=FakeClient(), term=FakeTerm())
    app.st.plan_pending = {"phase": "plan", "goal": "修表格错位", "steps": 3, "sel": 0}
    check_render(app, "计划面板")
    app.handle_key("left")
    app.handle_key("right")
    app.handle_key("tab")
    check_render(app, "计划面板选择")
    app.st.plan_pending = None
    app.st.goal_active = {"goal": "跑完 40 万字", "step": 12, "steps": 100,
                          "spent": 3.2, "budget": 10.0}
    check_render(app, "目标进度")
    app.st.goal_active = None
    app.st.attach_count = 3
    check_render(app, "图片计数")


def scenario_degenerate():
    print("\n[11] 退化输入：0×0 / 超长无空格 / emoji / 空过滤结果")
    app = L.App(client=FakeClient(), term=FakeTerm())
    for cols, rows in [(0, 0), (1, 1), (10, 3), (3, 20)]:
        try:
            lines = V.render_frame(app.st, cols, rows)
        except Exception as e:                                # noqa: BLE001
            fail("退化尺寸 %dx%d" % (cols, rows), "%s: %s" % (type(e).__name__, e))
            continue
        if rows > 0 and len(lines) > max(1, rows):
            fail("退化尺寸 %dx%d" % (cols, rows), "行数 %d>%d" % (len(lines), rows))
        for ln in lines:
            if cols > 0 and _dw(ln) > max(1, cols):
                fail("退化尺寸 %dx%d" % (cols, rows),
                     "宽度 %d>%d" % (_dw(ln), cols))
                break
    # 超长无空格串（URL / base64 / 长路径）：折行最容易崩
    app.st.msgs = [V.Msg("assistant", "https://example.com/" + "a" * 400, ts=1000.0),
                   V.Msg("user", "C:\\very\\long\\path" + "\\seg" * 60, ts=1001.0),
                   V.Msg("tool", name="read_file", args={"path": "/x/" + "y" * 300},
                         preview="z" * 500, ok=True, elapsed=0.1, ts=1002.0)]
    for cols in (40, 60, 100):
        check_render(app, "超长串 %d 列" % cols, sizes=[(cols, 24)])
    # emoji / 组合字符 / 全角
    app.st.msgs = [V.Msg("assistant", "🙂👍 emoji 与 éàü 组合字符 ｆｕｌｌ　ｗｉｄｔｈ",
                         ts=1003.0)]
    for cols in (20, 40, 80):
        check_render(app, "emoji %d 列" % cols, sizes=[(cols, 20)])
    # 过滤到空结果（对话框 items 为空）
    app2 = L.App(client=FakeClient(), term=FakeTerm())
    app2.handle_key("ctrl+p")
    keys(app2, ["z", "z", "z", "z", "z"], "无匹配过滤")
    app2.handle_key("down")
    app2.handle_key("up")
    app2.handle_key("enter")     # 空列表回车
    check_render(app2, "空结果回车")
    app2.handle_key("esc")


def scenario_resize_click():
    print("\n[12] resize 之后点击命中（悬停/命中表是否过期）")
    app = L.App(client=FakeClient(), term=FakeTerm((100, 30)))
    app.st.sidebar = True
    check_render(app, "宽屏基线", sizes=[(100, 30)])
    # 先宽屏画一遍（建立命中表），再缩窄，然后在缩窄后的坐标上点击
    app.term._size = (60, 20)
    check_render(app, "缩窄后", sizes=[(60, 20)])
    for x, y in [(3, 5), (30, 10), (55, 18)]:
        app.handle_key(("mouse_click", x, y))
        check_render(app, "缩窄后点击 %d,%d" % (x, y))
        app.handle_key(("mouse_release", x, y))
    # 再拉宽点回原处
    app.term._size = (140, 45)
    check_render(app, "拉宽后", sizes=[(140, 45)])
    for x, y in [(3, 5), (100, 40)]:
        app.handle_key(("mouse_click", x, y))
        app.handle_key(("mouse_release", x, y))
    check_render(app, "拉宽后点击")


def scenario_state_machine():
    print("\n[13] 事件乱序 / 重复 / 收尾后再来内容")
    app = L.App(client=FakeClient(), term=FakeTerm())
    seq = [
        ("end", {}),                       # 还没开始就结束
        ("content", {"text": "迟到正文"}),  # 结束后的正文
        ("final", {"content": "收尾全文"}),
        ("end", {}),
        ("start", {}),
        ("start", {}),                     # 重复 start
        ("tool_result", {"ok": True, "preview": "无对应 tool_call"}),
        ("reasoning", {"text": "孤立思考"}),
        ("thinking_done", {}),
        ("usage", {"prompt": "not-a-number"}),   # 脏数据
        ("usage", {}),
        ("error", {"error": ""}),                # 空错误
        ("end", {"status": "error"}),
    ]
    for ev, data in seq:
        try:
            app.apply_event(ev, data)
        except Exception as e:                                # noqa: BLE001
            fail("乱序 " + ev, "%s: %s" % (type(e).__name__, e))
            traceback.print_exc()
        check_render(app, "乱序 " + ev)
        sanity(app, "乱序 " + ev)


KEY_ALPHABET = [
    "a", "b", "中", "文", "1", " ", "!", "/", "@", "?", "~", "|",
    "backspace", "enter", "esc", "tab", "shift+tab", "delete",
    "left", "right", "up", "down", "home", "end", "pgup", "pgdn",
    "ctrl+a", "ctrl+e", "ctrl+w", "ctrl+u", "ctrl+k", "ctrl+z", "ctrl+y",
    "ctrl+o", "ctrl+t", "ctrl+p", "ctrl+x", "ctrl+r", "ctrl+l", "ctrl+v",
    "ctrl+left", "ctrl+right", "alt+b", "alt+f", "f1", "f2",
]


def scenario_fuzz(steps=1500, seed=20261020):
    """随机键序列：只查不变量（不崩 / 不越界 / 状态自洽 / Esc 不卡死）。

    这是找"描述不出来的 bug"最有效的一招：真实故障往往出现在没人想到的组合里。
    """
    import random
    if os.environ.get("XLLY_EXPLORE_TRACE"):
        # 卡住时把栈打出来（否则只能看到一个"没输出"的进程）
        import faulthandler
        faulthandler.dump_traceback_later(20, repeat=True)
    print("\n[14] 随机键退化测试（%d 步，种子 %d）" % (steps, seed))
    # 真实命令层会调模型/跑外部程序（`/plan` 就是真的生成计划，几十秒且花钱），
    # 探索测试必须把它换掉，否则测到的是网络等待而不是界面逻辑。
    from xlly_harness.cli import slash_commands as _S
    _orig_cap = getattr(_S, "run_command_capture", None)
    _S.run_command_capture = lambda client, cmd, ctx=None: "[explore] %s" % cmd
    try:
        _fuzz_loop(steps, seed, rnd_cls=random.Random)
    finally:
        if _orig_cap is not None:
            _S.run_command_capture = _orig_cap


def _fuzz_loop(steps, seed, rnd_cls=None):
    rnd = (rnd_cls or __import__("random").Random)(seed)
    app = L.App(client=FakeClient(), term=FakeTerm((100, 30)))
    for i in range(steps):
        # 尺寸随机漂移（模拟用户拖窗口）
        if i % 37 == 0:
            app.term._size = (rnd.choice([20, 40, 60, 80, 100, 140]),
                              rnd.choice([6, 12, 20, 24, 30, 45]))
        k = rnd.choice(KEY_ALPHABET)
        if os.environ.get("XLLY_EXPLORE_TRACE"):
            print("  step %d key=%r dialog=%r mode=%r composer=%r run=%s" %
                  (i, k, (app.st.dialog or {}).get("kind")
                   if isinstance(app.st.dialog, dict) else None,
                   getattr(app.st, "mode", "?"), (app.st.composer or "")[-40:],
                   app.running), flush=True)
        app.handle_key(("char", k) if len(k) == 1 and k not in ("!", "~", "|") else k)
        if i % 11 == 0:
            check_render(app, "fuzz#%d[%s]" % (i, k))
        if i % 23 == 0:
            sanity(app, "fuzz#%d[%s]" % (i, k))
        # Esc 之后不允许还卡着对话框（用户会认为界面死了）
        if k == "esc" and i % 5 == 0 and app.st.dialog is not None:
            d = app.st.dialog
            # 搜索面板在 Esc 后应当关闭；设置/会话等同样
            fail("fuzz#%d" % i, "Esc 之后对话框仍开着：kind=%r"
                 % (d.get("kind") if isinstance(d, dict) else d,))
    print("      随机 %d 步完成：尺寸 %dx%d、对话 %d 条、输入 %d 字"
          % (steps, app.term.size()[0], app.term.size()[1],
             len(app.st.msgs), len(app.st.composer)))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--fuzz", type=int, default=1500,
                    help="随机键步数（0 = 跳过）")
    ap.add_argument("--seed", type=int, default=20261020)
    args = ap.parse_args(argv)

    scenario_basic()
    scenario_dialogs()
    scenario_stream()
    scenario_long()
    scenario_paste_ask()
    scenario_commands()
    scenario_mouse()
    scenario_search_shell()
    scenario_dialog_inputs()
    scenario_panels()
    scenario_degenerate()
    scenario_resize_click()
    scenario_state_machine()
    if args.fuzz:
        scenario_fuzz(args.fuzz, args.seed)

    print()
    if FAILS:
        print("发现 %d 处问题：" % len(FAILS))
        for step, msg in FAILS[:40]:
            print("  - %-30s %s" % (step, msg))
        return 1
    print("探索式测试通过：所有场景渲染不越界、无异常被吞、状态自洽")
    return 0


if __name__ == "__main__":
    sys.exit(main())
