"""delay -> 命令参数 的纯映射层（无 IO、无平台探测、无副作用）。

抽取原因：原先 shutdown/restart 的「dry-run 回显串」与「实际执行 argv」
是在两个地方各拼一遍，delay / force 一变就会漂移：
  - Windows：回显漏掉 force 时的 /f；
  - Linux：回显 delay>0 显示 `shutdown -h +N`，实跑却写死 `systemctl poweroff`；
  - 负 delay：`delay // 60` 产出 `shutdown -h +-1`、`/t -1` 这类非法参数。
现在二者共用 command_argv()，dry-run 只是把最后一步「执行」换成「打印」。

本模块不 import subprocess、不调用 probe.osid()，可脱离真机直接单测。
"""
from __future__ import annotations

from . import probe

SUPPORTED = (probe.WIN, probe.LINUX)
ACTIONS = ("shutdown", "restart")

# action -> Linux 下的 (systemd 子命令, shutdown 短选项)
_LINUX = {"shutdown": ("poweroff", "-h"), "restart": ("reboot", "-r")}
# action -> Windows shutdown.exe 选项
_WIN_FLAG = {"shutdown": "/s", "restart": "/r"}


def normalize_delay(delay) -> int:
    """把任意入参折算成非负整数秒。负值 / 非法值一律归 0（立即执行）。"""
    try:
        d = int(delay or 0)
    except (TypeError, ValueError):
        return 0
    return d if d > 0 else 0


def command_argv(action, oid, delay=0, force=False):
    """返回将要执行的完整 argv；平台不支持时返回 None。

    这是 delay->命令参数 的唯一映射入口：dry-run 回显与真实执行都调它。
    """
    if action not in ACTIONS:
        raise ValueError("未知操作：%s" % action)
    if oid not in SUPPORTED:
        return None
    d = normalize_delay(delay)
    if oid == probe.WIN:
        argv = ["shutdown.exe", _WIN_FLAG[action], "/t", str(d)]
        if force:
            argv.append("/f")
        return argv
    # Linux：delay<=0 立即；delay>0 交给 shutdown 定时（单位分钟，不足 1 分钟按 1）
    if d <= 0:
        return ["systemctl", _LINUX[action][0]]
    return ["shutdown", _LINUX[action][1], "+%d" % max(1, d // 60)]


def format_argv(argv) -> str:
    """把 argv 拼成给用户看 / 可复制的命令串。"""
    if not argv:
        return ""
    return " ".join(argv)


def describe(action, oid, delay=0, force=False) -> str:
    """dry-run 回显文案用的命令串（不支持平台返回空串）。"""
    return format_argv(command_argv(action, oid, delay, force))
