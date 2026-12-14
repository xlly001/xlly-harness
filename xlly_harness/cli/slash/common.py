# -*- coding: utf-8 -*-
"""斜杠命令的公共小工具：repl 延迟取用、单行化、哨兵、参数去引号。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

_UNHANDLED = object()   # 分发器哨兵：本条命令不归当前 helper 管


def _dispatch_new(module_name, a1, a2):
    """调用 0.28 新增的命令模块（约定：模块暴露 handle(a1, a2)）。

    [拆分] 本函数位于 cli/slash/common.py，命令模块仍在 cli/ 之下；
    `"." + name` 改为 `".." + name`，解析结果与拆分前完全一致。
    """
    try:
        from importlib import import_module
        mod = import_module(".." + module_name, __package__)
    except Exception as e:                              # noqa: BLE001
        print(f"[!!] 命令模块 {module_name} 不可用：{type(e).__name__}: {e}")
        return
    try:
        mod.handle((a1 or "").lower(), a2 or "")
    except Exception as e:                              # noqa: BLE001
        print(f"[!!] {module_name} 执行失败：{type(e).__name__}: {e}")


def _RPL():
    """延迟取得 repl 模块（避免循环导入）。"""
    from .. import repl
    return repl


def _one_line(s, n: int = 160) -> str:
    """压成一行并截断（步骤任务/结果的屏幕预览用）。"""
    try:
        import re as _re
        t = _re.sub(r"\s+", " ", str(s or "")).strip()
    except Exception:                                           # noqa: BLE001
        t = str(s or "").strip()
    return t[:int(n or 160)]


def _k(n) -> str:
    """token 数的紧凑写法（1.2k / 12k / 1.2M）。心跳行用。"""
    try:
        v = float(n or 0)
    except (TypeError, ValueError):
        return "?"
    if v >= 1_000_000:
        return ("%.1fM" % (v / 1_000_000.0)).replace(".0M", "M")
    if v >= 1_000:
        return ("%.1fk" % (v / 1_000.0)).replace(".0k", "k")
    return str(int(v))


def _unquote_arg(s) -> str:
    """去掉目标/正文外层成对的引号。

    [2026-10-09 新增] `/goal "统计 .py 个数"` 原来把引号原样吞进目标文本，
    规划者拿到的是一句带引号的话（真机实测 mode_state 里就是 "\"统计...\""）。
    /plan 走 route() 会自动去引号，/goal 与 /team 走 split 不会，这里补上。
    """
    t = str(s or "").strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        return t[1:-1].strip()
    return t
