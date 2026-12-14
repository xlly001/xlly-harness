# -*- coding: utf-8 -*-
"""CLI 子命令门面：`xlly run` / `xlly sessions` / `xlly version` / `xlly help`。

[2026-10-20 新增 · 命令面第一批] 为什么要这个模块
---------------------------------------------------
在这之前 `xlly` 只有一条路：进交互界面。要跑一次任务，人得坐在终端里等；
脚本、CI、手机快捷方式、别的程序都没有入口 —— 唯一像命令行的 `xlly-send`
只等于「发一条消息 + 打印正文」，挑不了会话、给不了结构化输出、也不管
会话的生命周期（见 `xlly_harness/daemon.py` 的 `cli_send`）。

本模块只做三件事，不渲染、不碰后端：

1. 认出子命令，转交给 `cli/run_cmd.py`；
2. **不认识的参数原样交回** REPL —— `xlly`（无参数）与以前逐字节一致，
   这是项目「默认行为不变」铁律在本层的落法；
3. 把 `--version` / `help` 这类元信息收在这里，不再散落。

为什么挂在 `repl.main` 里而不是换 console_scripts 入口：便携版的启动器
（`xlly.bat`、`launchers/xlly.sh`、`entry/run_*.bat`）全都直接调
`python -m xlly_harness.cli.repl`。换入口会让「盘上跑的那个」和 pip 装的
那个行为不一致 —— 这类分叉在本项目已经出过事故（见 xlly.md §3b）。
"""
from __future__ import annotations

import sys

#: 子命令 -> 一行说明。顺序即 `xlly help` 的显示顺序。
COMMANDS = (
    ("init", "首启向导：选模型/填 key/数据根/权限档 + 健康检查（--yes 非交互）"),
    ("run", "非交互执行一轮任务；支持 -p、管道输入、--json/--jsonl"),
    ("eval", "能力评测：run 跑用例出报告 / diff 对比质量 Δ 与 token Δ"),
    ("sessions", "列出会话；--json 供脚本/编辑器用"),
    ("switch", "切换后端当前会话：xlly switch <名字>（只切已有）"),
    ("model", "模型：list/use/key/add（配 key：xlly model key <名字> <key>）"),
    ("config", "查看/设置配置（脱敏）：xlly config [get|set]"),
    ("doctor", "全量自检：平台/python/数据根/权限/adb/网络/磁盘/密钥（--json）"),
    ("sync", "三端同步：xlly sync [--go]（默认 dry-run 列步骤）"),
    ("web", "启动 Web 控制台（xlly-saas gateway + 前端）"),
    ("update", "检查新版本：xlly update --check"),
    ("support", "收集脱敏诊断包：xlly support bundle"),
    ("tui", "全屏 TUI（opencode 式界面；Ctrl+X 组合键，备用屏幕）"),
    ("superagent", "并发内核：N 个 Session + DAG + HITL 审批（交互终端上 TUI 大屏）"),
    ("version", "打印版本号（等价于 xlly --version）"),
    ("help", "查看子命令用法（xlly help <命令>）"),
)

#: 首个参数就是提示词时按 run 处理：`xlly -p "..."` 少打一层。
_PROMPT_FLAGS = ("-p", "--prompt")


def version_line() -> str:
    """版本行：只依赖包元数据，不导入后端/配置（毫秒级）。"""
    from .. import __version__
    return "XLLY %s" % __version__


def _help_text() -> str:
    lines = [
        "XLLY 命令行",
        "",
        "用法：",
        "  xlly                      进入交互界面（原有行为，不变）",
    ]
    for name, desc in COMMANDS:
        lines.append("  xlly %-9s %s" % (name, desc))
    lines += [
        "",
        "示例：",
        '  xlly run -p "把 README 的错别字改掉"',
        '  git diff | xlly run --json "review 这个改动"',
        "  xlly sessions --json",
        "  xlly switch work",
        "",
        "进入交互界面后用 /help 查看全部斜杠命令。",
    ]
    return "\n".join(lines)


def cmd_help(argv) -> int:
    """`xlly help [命令]`。"""
    if not argv:
        print(_help_text())
        return 0
    name = argv[0]
    if name == "run":
        from .run_cmd import cmd_run
        return cmd_run(["--help"])
    if name == "sessions":
        from .run_cmd import cmd_sessions
        return cmd_sessions(["--help"])
    if name == "eval":
        from .eval_cmd import cmd_eval
        return cmd_eval(["--help"])
    if name == "tui":
        print("xlly tui：启动全屏 TUI v2（需要真实终端）")
        return 0
    if name == "superagent":
        from .superagent_cmd import USAGE
        print(USAGE)
        return 0
    if name == "init":
        from .cmd_setup import cmd_init
        return cmd_init(["--help"])
    if name == "model":
        from .cmd_setup import cmd_model
        return cmd_model(["--help"])
    if name == "config":
        from .cmd_setup import cmd_config
        return cmd_config(["--help"])
    if name == "doctor":
        from .cmd_admin import cmd_doctor
        return cmd_doctor(["--help"])
    if name == "support":
        from .cmd_admin import cmd_support
        return cmd_support(["--help"])
    if name == "web":
        from .cmd_ops import cmd_web
        return cmd_web(["--help"])
    if name == "sync":
        from .cmd_ops import cmd_sync
        return cmd_sync(["--help"])
    if name == "update":
        from .cmd_ops import cmd_update
        return cmd_update(["--help"])
    if name in ("version", "help"):
        print(_help_text())
        return 0
    sys.stderr.write("未知子命令：%s（xlly help 看全部）\n" % name)
    return 2


def dispatch(argv):
    """认命令并执行；返回退出码。

    返回 **None** 表示「不是本层认识的命令」—— 调用方（`repl.main`）会继续
    走原来的交互界面逻辑。这条约定是「默认行为逐字节不变」的保证：
    只有明确传了已知子命令，才会改变启动路径。
    """
    if not argv:
        return None
    first = str(argv[0])
    if first in ("-h", "--help"):
        print(_help_text())
        return 0
    if first in ("-V", "--version", "version"):
        print(version_line())
        return 0
    if first == "help":
        return cmd_help(argv[1:])
    if first == "run":
        from .run_cmd import cmd_run
        return cmd_run(argv[1:])
    if first in _PROMPT_FLAGS:
        from .run_cmd import cmd_run
        return cmd_run(argv)
    if first == "sessions":
        from .run_cmd import cmd_sessions
        return cmd_sessions(argv[1:])
    if first == "eval":
        from .eval_cmd import cmd_eval
        return cmd_eval(argv[1:])
    if first == "tui":
        # [2026-10-27 A4] 入口在 tui_entry：tui_app 只做渲染门面，
        # 不再在函数体内 import tui_loop（否则形成 tui_app ↔ tui_loop 导入环）。
        from .tui_entry import main as _tui_main
        return int(_tui_main(argv[1:]) or 0)
    if first == "superagent":
        # [2026-11-07 集成层] 并发内核的唯一用户启动路径；实现见 superagent_cmd。
        from .superagent_cmd import cmd_superagent
        return cmd_superagent(argv[1:])
    if first == "switch":
        from .run_cmd import cmd_switch
        return cmd_switch(argv[1:])
    # [D6.1] 配置类
    if first == "init":
        from .cmd_setup import cmd_init
        return cmd_init(argv[1:])
    if first == "model":
        from .cmd_setup import cmd_model
        return cmd_model(argv[1:])
    if first == "config":
        from .cmd_setup import cmd_config
        return cmd_config(argv[1:])
    # [D6.4] 诊断类
    if first == "doctor":
        from .cmd_admin import cmd_doctor
        return cmd_doctor(argv[1:])
    if first == "support":
        from .cmd_admin import cmd_support
        return cmd_support(argv[1:])
    # [D6.1/D6.3] 操作类
    if first == "web":
        from .cmd_ops import cmd_web
        return cmd_web(argv[1:])
    if first == "sync":
        from .cmd_ops import cmd_sync
        return cmd_sync(argv[1:])
    if first == "update":
        from .cmd_ops import cmd_update
        return cmd_update(argv[1:])
    return None
