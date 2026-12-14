# -*- coding: utf-8 -*-
"""命令注册表包（D7.2）：CLI/TUI/Web 共用的命令元数据与查询。

判据（满分开发计划 D7.2）：cli/commands/registry.py —— 命令名/别名/参数/处理函数/
适用 UI/是否需服务端；CLI/TUI/Web 共用；slash_commands.py 薄适配。

说明：
  · 本包只做**元数据登记与查询**，不持有执行逻辑（执行仍走 entry.dispatch 与
    slash_commands 既有实现，避免双实现漂移）。
  · D6.1 的 12 个 xlly 子命令在此登记；entry.py 的 dispatch 分支逐步迁移到
    registry.find()（迁移完成前两处并存，registry 为准绳）。
  · slash_commands.py 的斜杠命令元数据不在本包复制（他人维护中），接入点见
    docs/architecture/interfaces.md 的 D7.2 小节。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CommandSpec:
    """一个命令的登记信息。"""
    name: str
    desc: str
    ui: str                      # "cli" / "tui" / "web" / "all"
    needs_server: bool = False   # 是否要求后端服务在跑
    aliases: tuple[str, ...] = ()
    args: tuple[str, ...] = ()   # 支持的参数（"--json" 等），空 = 自由参数
    handler: str = ""            # "entry"（走 entry.dispatch）/ "slash"（斜杠命令）


_COMMANDS: dict[str, CommandSpec] = {}


def register(spec: CommandSpec) -> None:
    _COMMANDS[spec.name] = spec
    for a in spec.aliases:
        _COMMANDS.setdefault(a, spec)


def find(name: str) -> CommandSpec | None:
    """按命令名或别名查登记；未登记返回 None。"""
    return _COMMANDS.get(name)


def all_commands() -> list[CommandSpec]:
    """全部登记命令（按名字典序，别名不重复列出）。"""
    return list(dict.fromkeys(_COMMANDS.values()))


def commands_for(ui: str) -> list[CommandSpec]:
    """某 UI 可用的命令（all 或匹配 ui）。"""
    return [s for s in all_commands() if s.ui in ("all", ui)]


# ---- 登记：D6.1 的 12 个 xlly 子命令（与 entry.COMMANDS 同源，此处为元数据层）----
register(CommandSpec("init", "首启向导：选模型/填 key/数据根/权限档 + 健康检查（--yes 非交互）",
                     ui="cli", handler="entry", args=("--yes", "--json", "--force")))
register(CommandSpec("run", "非交互执行一轮任务；支持 -p、管道输入、--json/--jsonl",
                     ui="cli", needs_server=True, handler="entry",
                     args=("-p", "--prompt", "--json", "--jsonl", "--session", "--timeout")))
register(CommandSpec("sessions", "列出会话；--json 供脚本/编辑器用",
                     ui="cli", needs_server=True, handler="entry", args=("--json",)))
register(CommandSpec("switch", "切换后端当前会话：xlly switch <名字>",
                     ui="cli", needs_server=True, handler="entry"))
register(CommandSpec("model", "列出/切换模型：xlly model [<名字>]",
                     ui="cli", handler="entry", args=("--json",)))
register(CommandSpec("config", "查看/设置配置（脱敏）：xlly config [get|set]",
                     ui="cli", handler="entry", args=("get", "set")))
register(CommandSpec("doctor", "全量自检：平台/python/数据根/权限/adb/网络/磁盘/密钥（--json）",
                     ui="all", handler="entry", args=("--json", "--fix")))
register(CommandSpec("sync", "三端同步：xlly sync [--go]（默认 dry-run 列步骤）",
                     ui="cli", needs_server=False, handler="entry",
                     args=("--go", "--list", "--no-phone", "--no-cloud", "--only")))
register(CommandSpec("web", "启动 Web 控制台（xlly-saas gateway + 前端）",
                     ui="cli", needs_server=False, handler="entry"))
register(CommandSpec("update", "检查新版本：xlly update --check",
                     ui="cli", handler="entry", args=("--check", "--json")))
register(CommandSpec("support", "收集脱敏诊断包：xlly support bundle",
                     ui="all", handler="entry", args=("bundle",)))
register(CommandSpec("tui", "全屏 TUI（opencode 式界面）",
                     ui="cli", needs_server=True, handler="entry"))
register(CommandSpec("version", "打印版本号", ui="all", handler="entry",
                     aliases=("-V", "--version")))
register(CommandSpec("help", "查看子命令用法（xlly help <命令>）",
                     ui="all", handler="entry", aliases=("-h", "--help")))


def main(argv=None) -> int:      # 便于命令行查看登记表
    """`python -m xlly_harness.cli.commands.registry [ui]` 打印登记。"""
    import sys
    ui = argv[0] if argv else ""
    cmds = commands_for(ui) if ui else all_commands()
    print("%-10s %-6s %-8s %s" % ("name", "ui", "server", "desc"))
    for c in cmds:
        print("%-10s %-6s %-8s %s" % (c.name, c.ui, str(c.needs_server), c.desc))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
