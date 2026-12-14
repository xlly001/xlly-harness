# -*- coding: utf-8 -*-
"""跨会话输入历史：不依赖 readline 的持久化实现。

[2026-10-05 新增] 为什么需要
--------------------------
`fcli` 的 `history` 只是一个内存列表（`self.history`），**退出即丢**；
而 `repl` 有持久化但走 `readline` —— 在 Windows 上 `import readline`
直接 `ModuleNotFoundError`（stdlib 没有，pyreadline3 也没装），
所以**两个入口在 Windows 上都没有可用的历史记录**。

另外既有实现里路径还不一致：
    xlly_harness/history.py       -> config.ROOT_DIR/history.txt
    cli/slash_commands.py:1110    -> config.ROOT_DIR/cli_history.txt
本模块统一到**一个文件**：`config.ROOT_DIR/cli_history.txt`。

设计
----
1. **纯标准库、不碰 readline**：Windows / POSIX / Termux 都能用。
2. **一行一条**：多行输入把换行转义成 `\\n` 字面量，读回时还原。
   这样文件永远是"行 = 一条历史"，人类可读、可 grep。
3. **上限裁剪**：保留最近 MAX_ITEMS 条，写回时裁掉最旧的。
4. **去重相邻**：连续重复的输入不重复记（与 shell 习惯一致）。
5. **失败静默**：历史读写失败绝不能影响 CLI 启动或对话。
"""
from __future__ import annotations

import os

MAX_ITEMS = 500
# 多行输入的换行转义（避免破坏"一行一条"）
_NL = "\\n"


def _root() -> str:
    try:
        from .. import config
        return config.ROOT_DIR
    except Exception:
        return os.path.expanduser("~/.xlly_harness")


def hist_path() -> str:
    """历史文件路径（与 repl 的 cli_history.txt 统一）。"""
    return os.path.join(_root(), "cli_history.txt")


def _encode(line: str) -> str:
    return (line or "").replace("\r\n", "\n").replace("\r", "\n").replace(
        "\n", _NL)


def _decode(raw: str) -> str:
    return (raw or "").replace(_NL, "\n")


def load(limit: int = MAX_ITEMS) -> list:
    """读历史，返回按时间正序（最旧在前）的列表。失败返回 []。"""
    p = hist_path()
    out = []
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.rstrip("\n")
                if ln.strip():
                    out.append(_decode(ln))
    except Exception:
        return []
    # 只留最近 limit 条
    if len(out) > limit:
        out = out[-limit:]
    out.reverse()             # 文件是"新在后"，列表要"新在前"给 ↑ 用
    return out


def append(lines, path: str = "") -> bool:
    """把历史写回文件（整体覆盖，只留最近 MAX_ITEMS 条）。

    lines 期望是**新在前**的列表（与 read_line 的 history 一致）。
    """
    p = path or hist_path()
    try:
        seq = list(lines or [])[:MAX_ITEMS]
        seq.reverse()                     # 文件新在后
        d = os.path.dirname(p)
        if d:
            os.makedirs(d, exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for ln in seq:
                if ln is None:
                    continue
                f.write(_encode(str(ln)) + "\n")
            # [2026-10-13 修·审计发现] 补 flush + fsync（原来只有 tmp + replace）。
            # 本机是 U 盘：掉电时 rename 可能先于数据落盘，历史会变成"文件在、
            # 内容空" —— 跨会话历史与 Ctrl+R 反向搜索就此失效。本文件没有模块级
            # _qnote，所以这里用同分支内的局部 import（安全形状：引用与 import 同分支）。
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                from ..quiet import note as _qnote
                _qnote(_e_fsync, "cli/history:save:fsync")
        # 原子替换：先写临时文件再换名，避免写一半崩溃导致历史损坏
        try:
            os.replace(tmp, p)
        except Exception:
            os.remove(p) if os.path.exists(p) else None
            os.rename(tmp, p)
        return True
    except Exception:
        return False


def push(lines, line: str) -> list:
    """把一条新输入推进历史列表（原地改并返回），相邻重复不记。"""
    if not line:
        return lines
    s = str(line)
    if lines and lines[0] == s:
        return lines
    lines.insert(0, s)
    del lines[MAX_ITEMS:]
    return lines


def search(lines, keyword: str, limit: int = 30) -> list:
    """在历史里找含 keyword 的条目（新在前）。"""
    if not keyword:
        return []
    out = [x for x in (lines or []) if keyword in x]
    return out[:limit]
