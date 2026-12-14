# -*- coding: utf-8 -*-
"""TUI 的按钮/命令目录：动作注册表与 CLI 命令分类（纯数据，零依赖）。

[2026-10-27 · 0.44.2 第十八刀后补] 从 `tui_loop.py` 下沉：

  · 菜单动作注册表 `QUICK_ACTIONS` / `META_ACTIONS`（按钮 action → App 方法名）；
  · CLI 命令分类 `CLI_ARG_COMMANDS` / `CLI_NATIVE` / `CLI_CONFIRM_COMMANDS` /
    `SETTINGS_CMDS` / `ALIAS_CMDS` / `HIDDEN_IN_PANEL` / `CORE_CMDS`；
  · 快捷键帮助 `HELP_ITEMS`。

为什么单独成模块（这是 A4「0 新增环」的硬要求）：
  `tui_loop` 在模块级 import 各个 Mixin；而 `tui_commands` / `tui_dialogs` /
  `tui_prefs` 需要这些**模块级常量**。若它们反过来 `from .tui_loop import ...`
  （哪怕是函数体内延迟导入），`tests/no_new_cycles_test.py` 会把
  `tui_loop ↔ tui_xxx` 记成一个新的强连通分量 —— 白名单只许减。把纯数据
  下沉到本模块后，依赖方向变成单向：`tui_loop → tui_catalog ← tui_xxx`。

本文件不 import 任何包内模块（连 `V` 都不需要），也不含运行逻辑。
"""
from __future__ import annotations

#: 菜单动作注册表：按钮/状态栏 action -> App 方法名。
#: 新增按钮时只改这里 + 渲染列表，避免“渲染有、点击没反应”的假条目。
QUICK_ACTIONS = {
    "settings": "_open_slash",
    "commands": "_open_all_commands",
    "sessions": "_open_sessions",
    "models": "_open_models",
    # [2026-10-31 用户「左边已经有模型按钮了」] 撤掉按钮行重复的 "model"：
    # 模型入口只留状态行左侧模型名（META_ACTIONS["model"]）与面板里的 models。
    "help": "_open_help",
    # [2026-10-31] 侧栏开关从 footer 右端搬进 composer 按钮行（帮助右边）
    "sidebar": "_toggle_sidebar",
}
META_ACTIONS = {
    "mode": "_open_modes",
    "model": "_open_models",
    "preset": "_open_presets",
    "effort": "_open_effort_popup",
    "permission": "_open_permissions",
    "arch": "_cycle_arch",
    # reconnect 有状态副作用，保留 _meta_action 特判
}

#: CLI 里需要参数的命令（TUI 命令面板选中后先填进输入框，让用户补参数）
CLI_ARG_COMMANDS = {
    "/plan", "/team", "/goal", "/arch", "/cd", "/switch", "/kill", "/joblog",
    "/job", "/rollback", "/batch", "/plugin", "/ckg", "/rag", "/task",
    "/save-task", "/load-task", "/log", "/logs", "/loglevel", "/pick",
    "/model", "/agents", "/lang", "/peers", "/agentlang", "/agentslang",
    "/fleet", "/trace", "/audit", "/knowledge", "/memory", "/persona",
    "/vault", "/backup", "/save", "/load", "/resume", "/pager", "/logo",
    "/tokens", "/queue", "/ws", "/fix",
}

#: 命令面板选中后走 TUI 原生视图（而不是把 CLI 输出倒进对话）
CLI_NATIVE = {
    "/status": "status",
    "/config": "config",
    "/models": "models",
    "/model": "models",
    "/sessions": "sessions",
    "/new": "new",
    "/pick": "files",
    "/menu": "commands",
    "/compact": "compact",
    "/export": "export",
    "/fork": "fork",
    "/undo": "undo",
    "/redo": "redo",
    "/init": "init",
    "/editor": "editor",
    "/connect": "apikey",
    "/quit": "quit",
    "/q": "quit",
    "/exit": "quit",
    "/details": "tools",
    "/themes": "themes",
    "/thinking": "thinking",
    "/login": "apikey",
    "/summarize": "compact",
    "/continue": "sessions",
    "/help": "help",
    "/context": "context",
    "/cost": "cost",
    # [2026-11-03 UI/项目对齐] 性能摘要面板（trace 聚合：占比/排行/最慢）
    "/perf": "perf",
    # [2026-11-03 主动渠道] 主动提醒出件箱（过闸门后落盘的那批）
    "/proactive": "proactive",
    # [2026-11-03 评测驱动] 最近一次离线评测（xlly eval all）与基线 Δ
    "/eval": "eval",
    "/todos": "todos",
    "/rewind": "rewind",
    "/theme": "theme",
    "/permissions": "permissions",
    "/resume": "sessions",
    "/vim": "vim",
    "/tree": "tree",
    "/images": "images",
    "/statusline": "statusline",
    "/mcp": "mcp",
    "/doctor": "doctor",
    "/workspaces": "workspaces",
    "/setup": "settings",
    "/settings": "settings",
    "/voice": "voice",
}

#: 这些命令执行前需要确认（有破坏性 / 会重载进程）
CLI_CONFIRM_COMMANDS = {"/clear", "/reload", "/restart", "/fix", "/rollback",
                        "/plugin"}  # /plugin prune 等子命令有参数时再由 CLI 自己确认

# [2026-10-22 用户要求「精简命令」] 下面这些命令**仍然可用**，只是不再出现在
# 命令面板里：设置类已被 Ctrl+P 设置中心覆盖；别名只保留主命令。
SETTINGS_CMDS = {
    "/theme", "/themes", "/thinking", "/tools", "/details", "/timestamps",
    "/ts", "/vim", "/statusline", "/permissions", "/presets", "/summarize",
}
ALIAS_CMDS = {"/model", "/q", "/exit", "/continue", "/switch"}
HIDDEN_IN_PANEL = SETTINGS_CMDS | ALIAS_CMDS

# [2026-10-24 用户反馈「这么多命令都是干嘛的，opencode 才 20 几个」]
# 命令面板收成 opencode 规模的「常用核心」；其余功能组/运维命令收进
# 「更多命令（N 条）」二级面板。直接输入任何命令仍然有效。
CORE_CMDS = {
    "/help", "/new", "/sessions", "/resume", "/models", "/compact",
    "/export", "/copy", "/fork", "/undo", "/redo", "/init", "/editor",
    "/status", "/config", "/menu", "/pick", "/quit", "/clear", "/login",
    "/plan", "/goal", "/team", "/perf",
}


HELP_ITEMS = [
    ("Enter", "发送"),
    ("Shift+Enter / Ctrl+J", "换行"),
    ("Esc", "中断当前回合 / 关闭对话框"),
    ("/", "全部斜杠命令（↑↓ · Enter 执行 · 输入筛选 · Esc）"),
    ("Ctrl+P", "设置中心（会话/模型/显示/权限）"),
    ("F2", "循环切换模型（收藏优先）"),
    ("Tab（空输入）", "循环切换 Agent 模式（Build/Plan/Goal/Chat）"),
    ("Shift+Tab", "循环切换 Agent 架构"),
    ("Ctrl+V", "粘贴（多行也行）"),
    ("Ctrl+←/→ · Alt+B/F", "按词移动光标"),
    ("Ctrl+A（空输入）", "模型/提供方列表（opencode 同款）；有内容时到行首"),
    ("Ctrl+W · Alt+Backspace", "删前一个词"),
    ("Ctrl+X L", "会话（Ctrl+R 重命名 · Ctrl+F 复制 · Del 删除）"),
    ("Ctrl+X", "快捷键面板（which-key：再按字母执行）"),
    ("Ctrl+X S", "状态视图（leader s）"),
    ("设置/命令按钮", "composer 右侧文字按钮：中央设置面板 / 全部 CLI 命令"),
    ("Ctrl+F", "会话列表：复制会话 fork；模型列表：收藏/取消收藏"),
    ("Ctrl+X M", "切换模型"),
    ("Ctrl+X B", "侧栏：计划 / 任务 / 队列"),
    ("「侧栏」按钮", "composer 右侧按钮行（帮助右边）：展开/收起侧栏"),
    ("!", "Shell 模式（运行本地命令；Esc 退出）"),
    ("Ctrl+X Y", "复制最后一条回复"),
    ("Ctrl+X Shift+Y", "复制任意一条消息（挑一条，支持筛选）"),
    ("/copy", "复制消息：无参弹列表挑一条；/copy N 复制第 N 条"),
    ("Ctrl+X R", "重连后端"),
    ("Ctrl+X U", "跳到上一条我的消息"),
    ("Ctrl+X Q", "退出"),
    ("@", "引用文件（输入 @ 选文件）"),
    ("Ctrl+X ?", "本帮助"),
    ("Ctrl+T", "展开/收起思考"),
    ("leader h", "展开/收起思考（opencode messages_toggle_conceal 对应）"),
    ("leader t", "切换主题（opencode theme_list 对应）"),
    ("Ctrl+O", "展开工具详情"),
    ("↑/↓", "取回上一条输入（同 CLI 输入历史）"),
    ("↓（无文本可下移）", "焦点切到底部文字按钮：←→ 切换 · Enter 执行 · ↑ 回输入框"),
    ("Ctrl+L", "清屏重绘（不丢对话与输入）"),
    ("Ctrl+Z / Ctrl+Y", "撤销 / 重做输入框内容"),
    ("Ctrl+R", "反向搜索输入历史"),
    ("PgUp/PgDn", "滚动对话（滚到底自动跟随）"),
    ("Shift+↑/↓", "逐行滚动对话"),
    ("Alt+↑/↓", "半页滚动对话"),
    ("/compact", "压缩上下文（调用模型摘要旧历史）"),
    ("/timestamps", "显示/隐藏消息时间"),
    ("/export", "导出当前会话为 Markdown（<cwd>/exports/）"),
    ("/init", "在当前目录生成 AGENTS.md"),
    ("/fork", "把当前会话复制成新会话"),
    ("/editor", "用外部编辑器编辑输入（$EDITOR）"),
    ("/connect", "设置当前提供方的 API Key"),
    ("/context", "上下文占用与构成"),
    ("/cost", "token / cache / 花费"),
    ("/perf", "性能摘要（模型/工具耗时占比 + 最慢 TopN）"),
    ("/proactive", "主动提醒出件箱（最近通过闸门的提醒）"),
    ("/eval", "离线评测总览（主动闸门 + 记忆检索 + 基线 Δ）"),
    ("/todos", "计划 / 任务 / 队列"),
    ("/rewind", "回退到第 N 条用户消息之前（只撤对话）"),
    ("/diff", "改动审查（逐文件看 diff / 拒绝恢复）"),
    ("/tree", "任务 / 子代理 / 编队一屏"),
    ("/mcp", "MCP 服务器盘点"),
    ("/doctor", "健康检查（后端/模型/磁盘…）"),
    ("/statusline", "自定义 footer 模板（reset 恢复）"),
    ("/images", "查看 / 清空待发送图片"),
    ("/vim", "Vim 编辑模式（h/l/0/$/i/a/A/x/D）"),
    ("/resume", "会话列表并回放所选会话"),
    ("/switch", "会话列表；/switch <名字> 直接切换并回放"),
    ("/workspaces", "工作区列表（切换/新建）"),
    ("/details", "展开/收起工具详情（同 /tools）"),
    ("/themes", "主题列表（dark/light）"),
    ("/thinking", "展开/收起思考块"),
    ("/login", "设置当前提供方的 API Key"),
    ("/exit · /quit · /q", "退出 TUI"),
    ("leader p", "循环权限档位（手动/自动/全权）"),
    ("leader c · /summarize", "压缩上下文"),
    ("leader e", "外部编辑器编辑输入"),
    ("leader x", "导出会话 Markdown"),
    ("/continue", "会话列表并回放（同 /resume）"),
    ("/undo", "撤回最近一条用户消息及其后回复（只撤对话）"),
    ("/redo", "重做撤回（只恢复对话）"),
    ("对话框 Ctrl+N/P · PgUp/PgDn · Home/End", "列表导航"),
    ("提问/权限确认", "↑↓ 选择 · Enter 提交 · Esc 跳过"),
    ("鼠标滚轮", "滚对话；滚轮停在右侧栏上时单独滚侧栏（内容多了才滚）"),
    ("点击 Thought/工具行", "展开 / 收起该块（有底部面板时同样准确）"),
    ("点击用户消息", "编辑并重发（复制改用长按选字）"),
    ("长按 / 拖动文字", "选择并复制（只抄对话正文，不含右侧栏）"),
    ("Shift+拖动", "终端原生选区：整行抄，会把右侧栏一起抄进去（要纯文本请先 Ctrl+X B 关侧栏）"),
    ("Ctrl+G", "跳到最上面"),
    ("Esc", "中断 / 从回看状态回到底部"),
    ("Ctrl+C", "清空输入（空输入连按两次退出）"),
]
