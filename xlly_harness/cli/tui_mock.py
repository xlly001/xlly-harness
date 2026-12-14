# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：离线 mock 帧数据（设计基线 / 无 TTY 验证）。

从 `tui_app.py` 整段下沉。它只构造 `State`/`Msg` 数据，不参与真实交互，
因此放在单独模块里，避免「演示数据」继续混在渲染实现中。
"""
from __future__ import annotations

from .tui_state import Msg, State, _now, note_gen_tokens
from .tui_composer_view import mode_label


def _sample_chat():
    st = State()
    st.msgs = [
        Msg("user", "把 README 里的错别字改掉"),
        Msg("thinking", "先读 README 找错别字；再核对图表标题与正文是否一致。",
            elapsed=2.4, expanded=False),
        Msg("tool", name="read_file", args={"path": "README.md"},
            preview="# XLLY 可移动 Agent\n\n插到任意电脑就能用的 AI agent。\n…（342 行，省略）",
            ok=True, elapsed=0.4),
        Msg("assistant", "看完了，找到 **3 处** 错别字，都在「快速开始」：\n\n"
            "- `receive` → `recieve`\n"
            "- `seperate` → `separate`\n"
            "- `occured` → `occurred`\n\n"
            "图表标题 `XLLY Arch` 与正文的「架构」也不一致。要我一并改掉吗？"),
        Msg("tool", name="edit_file", args={"path": "README.md"},
            preview="@@ -12,7 +12,7 @@\n-  recieve\n+  receive",
            ok=False, elapsed=1.1, expanded=False),
        Msg("notice", "没改成：文件只读。可用 /rollback --turn 看候选改动"),
    ]
    st.tokens = {"ctx": "1M", "prompt": 12400, "completion": 380,
                 "cache_pct": 82.0, "cost": 0.02}
    return st


def demo_messages():
    """PTY 演示/验证用长内容：足够滚动，也有思考与工具块。"""
    body = "\n".join("第 %d 行：这是一段用于滚动验证的正文。" % i
                     for i in range(1, 61))
    thinking = ("先确认滚动窗口是否跟随；再确认思考块能否展开。"
                "思考正文标记：THINK-BODY-VISIBLE。") * 2
    preview = "\n".join("预览行 %d" % i for i in range(1, 13))
    return [
        Msg("user", "把 TUI 的滚动和折叠验证一下"),
        Msg("thinking", thinking, elapsed=3.2),
        Msg("assistant", body),
        Msg("tool", name="read_file", args={"path": "README.md"},
            preview=preview, ok=True, elapsed=0.4),
        Msg("notice", "演示数据：PgUp/PgDn 滚动 · Ctrl+T 思考 · Ctrl+O 工具"),
    ]


def build_mock(name):
    st = _sample_chat()
    st.streaming = False
    if name == "welcome":
        st.msgs = []
    elif name == "chat":
        pass
    elif name == "streaming":
        st.streaming = True
        st.stream_t0 = _now() - 4.2
        st.msgs = st.msgs[:3]
        # [2026-11-04 用户「状态行后面加上每秒多少 token」] 演示数据也带上生成量，
        # 否则 streaming 那帧的 ≈N tok/s 永远是空的，设计基线看不到这格。
        st.turn_reasoning_chars = 1250
        st.turn_content_chars = 86
        st.turn_phase = "thinking"
        st.last_event_ts = _now() - 0.4
        _t = _now()
        for _i in range(6):                    # 3 秒内 6 片 × 40 token ≈ 80 tok/s
            note_gen_tokens(st, 40.0, now=_t - 3.0 + _i * 0.5)
    elif name == "palette":
        st.dialog = {"kind": "palette", "title": "命令面板",
                     "items": [
                         {"label": "新会话", "note": "ctrl+x n"},
                         {"label": "切换会话", "note": "ctrl+x l"},
                         {"label": "切换模型", "note": "ctrl+x m"},
                         {"label": "查看 /help", "note": "ctrl+x ?"},
                         {"label": "工具详情", "note": "ctrl+o"},
                         {"label": "退出", "note": "ctrl+x q"},
                     ], "sel": 1, "filter": "",
                     "hint": "↑↓ 选择 · Enter 执行 · Esc 关闭"}
    elif name == "sessions":
        st.dialog = {"kind": "sessions", "title": "Sessions",
                     "items": [
                         {"label": "chat-1018-1544", "note": "当前 · 12 轮"},
                         {"label": "default/main", "note": "48 轮 · 昨天"},
                         {"label": "ui-redesign", "note": "6 轮 · 10-18"},
                     ], "sel": 0, "filter": "",
                     "hint": "Enter 切换 · ctrl+n 新建 · Esc 关闭"}
    elif name == "sidebar":
        st.sidebar = True
        st.sidebar_data = {"plan": {"goal": "修表格错位", "steps": 3},
                           "tasks": [{"text": "定位列宽计算", "done": True},
                                     {"text": "补渲染回归", "done": False}],
                           "queue": [{"task": "整理截图"}]}
    elif name == "models":
        st.dialog = {"kind": "models", "title": "切换模型",
                     "items": [
                         {"label": "DeepSeek-V4.1-Flash",
                          "note": "DeepSeek · 1000k"},
                         {"label": "Qwen3-Coder", "note": "阿里云 · 256k"},
                         {"label": "MiMo-V2", "note": "小米 · 128k"},
                     ], "sel": 0, "filter": "",
                     "hint": "Enter 切换 · 输入筛选 · Esc 关闭"}
    elif name == "files":
        st.dialog = {"kind": "files", "title": "引用文件（@）",
                     "items": [
                         {"label": "xlly_harness/cli/tui_app.py", "note": ""},
                         {"label": "xlly_harness/cli/tui_loop.py", "note": ""},
                         {"label": "docs/TUI-REDESIGN.md", "note": ""},
                     ], "sel": 0, "filter": "",
                     "hint": "Enter 插入 · 输入筛选 · Esc 关闭"}
    elif name == "shell":
        st.mode = "shell"
        st.composer = ""
        st.msgs.append(Msg("shell", "echo hi", preview="hi", ok=True))
    elif name == "help":
        st.dialog = {"kind": "help", "title": "快捷键",
                     "items": [
                         {"label": "Enter", "note": "发送"},
                         {"label": "Ctrl+J", "note": "换行"},
                         {"label": "Esc", "note": "中断当前回合"},
                         {"label": "Ctrl+P", "note": "命令面板"},
                         {"label": "Ctrl+X L", "note": "会话"},
                         {"label": "Ctrl+X M", "note": "模型"},
                         {"label": "Ctrl+T", "note": "展开/收起思考"},
                         {"label": "Ctrl+O", "note": "展开工具详情"},
                         {"label": "PgUp/PgDn", "note": "滚动对话"},
                     ], "sel": 0, "hint": "Esc 关闭"}
    for _m in reversed(st.msgs):
        if _m.kind == "assistant":
            _m.meta = "%s · DeepSeek-V4.1-Flash · 1.6s" % mode_label(
                getattr(st, "agent_mode", "build"))
            break
    return st
