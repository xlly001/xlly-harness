"""thinking 日志隔离（M5 第三块）。

[2026-10-02 新增 · 三模式集成 M5]

目的：内部推理（thinking / reasoning）单独落盘到 debug 文件，
严禁与最终对用户的对话响应混在一起。

现状：TUI 里思考已有独立「思考框」（turn_render 负责），屏幕上不混。
本模块补的是「落盘」这一层：需要排查时翻 thinking.log，对话正文保持干净。

独立模块、零副作用：不 import 渲染主路径，调用方按需使用。
"""
from __future__ import annotations

import os
import time
from ..quiet import note as _qnote

_MAX_BYTES = 2 * 1024 * 1024     # 单文件上限 2MB，超了滚动


def _dir() -> str:
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", "")
        if root:
            d = os.path.join(root, "logs")
            os.makedirs(d, exist_ok=True)
            return d
    except Exception as _e:
        _qnote(_e, "cli/thinking_log.py:29")
    d = os.path.expanduser("~/.xlly_harness/logs")
    os.makedirs(d, exist_ok=True)
    return d


def log_path() -> str:
    return os.path.join(_dir(), "thinking.log")


def _rotate(path: str) -> None:
    try:
        if os.path.exists(path) and os.path.getsize(path) > _MAX_BYTES:
            os.replace(path, path + ".1")
    except Exception as _e:
        _qnote(_e, "cli/thinking_log.py:44")


def write(text: str, tag: str = "") -> str:
    """把一段思考写进 debug 文件。返回写入路径。"""
    s = str(text or "")
    if not s.strip():
        return log_path()
    p = log_path()
    _rotate(p)
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    head = "[%s]%s\n" % (ts, (" " + tag) if tag else "")
    try:
        with open(p, "a", encoding="utf-8") as f:
            f.write(head + s.rstrip() + "\n\n")
    except Exception as _e:
        _qnote(_e, "cli/thinking_log.py:60")
    return p


def recent(n: int = 20) -> str:
    p = log_path()
    if not os.path.exists(p):
        return ""
    try:
        with open(p, encoding="utf-8") as f:
            lines = f.readlines()
        return "".join(lines[-n:])
    except Exception:
        return ""


def strip(text: str) -> str:
    """从回复正文里剥离  thinking… 标签段（若模型把思考混进来）。

    只处理显式标签，不做启发式猜测，避免误删正文。
    """
    import re
    s = str(text or "")
    s = re.sub(r"<thinking>.*?</thinking>", "", s, flags=re.S | re.I)
    s = re.sub(r"\[思考\].*?(?=\n\n|$)", "", s, flags=re.S)
    return s.strip()
