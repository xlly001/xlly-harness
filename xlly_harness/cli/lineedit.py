# -*- coding: utf-8 -*-
"""行内编辑：光标移动与文本改写的**纯函数**。

[2026-10-05 新增] 为什么抽出来
-----------------------------
行内编辑的逻辑（左右移动、Home/End、中间插入、退格、Delete、Ctrl+U/K）
原本要在**三处**各写一遍：
    · cli/footer.py 的 RawInput.read_line（fcli 用）
    · cli/wui/entry.py 的主循环（wui 用）
    · cli/tui_native2.py 的输入线程（旧全屏 TUI 用）
三份实现必然漂移 —— 本项目已经因为这类重复踩过多次（宽度计算曾散在 9 处、
ANSI 正则 9 处、事件分派 4 套）。

本模块只做**纯逻辑**：给 (buffer, cursor, 按键) 返回新的 (buffer, cursor)。
不碰终端、不碰线程、不 import 任何项目内模块 —— 因此可以脱离终端单测，
三个入口共用同一份实现。

约定
----
cursor 是 **Python 字符串下标**（不是屏幕列）。显示宽度由调用方按
`cli/widths.dw(buf[:cursor])` 换算 —— 中文双宽在屏幕上的计算与逻辑下标
是两件事，必须分开。

键名与 RawInput / input_win 保持一致：
    char(value) / backspace / delete / left / right / home / end
    / ctrl_a / ctrl_e / ctrl_u / ctrl_k
    / hist_up / hist_down（历史导航，由调用方维护 hidx）
"""
from __future__ import annotations


def _clamp(cur: int, n: int) -> int:
    return max(0, min(int(cur), int(n)))


def insert(buf: str, cur: int, text: str):
    """在光标处插入文本。返回 (新 buf, 新 cur)。"""
    if not text:
        return buf, _clamp(cur, len(buf))
    c = _clamp(cur, len(buf))
    return buf[:c] + text + buf[c:], c + len(text)


def backspace(buf: str, cur: int):
    """退格：删光标**前面**一个字符。"""
    c = _clamp(cur, len(buf))
    if c == 0:
        return buf, 0
    return buf[:c - 1] + buf[c:], c - 1


def delete(buf: str, cur: int):
    """Delete：删光标**处**一个字符。"""
    c = _clamp(cur, len(buf))
    if c >= len(buf):
        return buf, c
    return buf[:c] + buf[c + 1:], c


def move(buf: str, cur: int, delta: int):
    """左右移动（delta 为 -1 / +1）。"""
    return buf, _clamp(_clamp(cur, len(buf)) + delta, len(buf))


def home(buf: str, cur: int):
    return buf, 0


def end(buf: str, cur: int):
    return buf, len(buf)


def kill_to_start(buf: str, cur: int):
    """Ctrl+U：删到行首。"""
    c = _clamp(cur, len(buf))
    return buf[c:], 0


def kill_to_end(buf: str, cur: int):
    """Ctrl+K：删到行尾。"""
    c = _clamp(cur, len(buf))
    return buf[:c], c


# ── 词级移动 / 删除（[2026-10-20] 对齐 opencode 输入编辑键）──────────
def _is_word(ch: str) -> bool:
    """词字符：字母/数字/下划线算词；空白和标点算分隔。中文按单字成词。"""
    return ch.isalnum() or ch == "_"


def word_left(buf: str, cur: int):
    """Ctrl+← / Alt+B：跳到上一个词首（先跳过空白，再跳过词字符）。"""
    c = _clamp(cur, len(buf))
    while c > 0 and not _is_word(buf[c - 1]):
        c -= 1
    while c > 0 and _is_word(buf[c - 1]):
        c -= 1
    return buf, c


def word_right(buf: str, cur: int):
    """Ctrl+→ / Alt+F：跳到下一个词首（先跳过当前词，再跳过空白）。"""
    c = _clamp(cur, len(buf))
    n = len(buf)
    if c < n and _is_word(buf[c]):
        while c < n and _is_word(buf[c]):
            c += 1
    while c < n and not _is_word(buf[c]):
        c += 1
    return buf, c


def del_word_back(buf: str, cur: int):
    """Ctrl+W / Alt+Backspace：删光标前一个词（含前置空白）。"""
    _, start = word_left(buf, cur)
    c = _clamp(cur, len(buf))
    return buf[:start] + buf[c:], start


def del_word_forward(buf: str, cur: int):
    """Alt+D：删光标后一个词。"""
    _, end = word_right(buf, cur)
    c = _clamp(cur, len(buf))
    return buf[:c] + buf[end:], c


# 键名 -> 处理函数（不接收 value 的那些）
_SIMPLE = {
    "backspace": backspace,
    "delete": delete,
    "home": home,
    "end": end,
    "ctrl_a": home,
    "ctrl_e": end,
    "ctrl_u": kill_to_start,
    "ctrl_k": kill_to_end,
    "word_left": word_left,
    "word_right": word_right,
    "ctrl_w": del_word_back,
    "del_word_fwd": del_word_forward,
}


def edit(buf: str, cur: int, kind: str, value: str = ""):
    """统一入口：按 kind 改写 (buf, cur)。

    返回 (新 buf, 新 cur, 是否被处理)。
    未处理的 kind（enter/up/tab/esc/…）原样返回，handled=False，
    由调用方自己接管（提交、历史、补全等）。
    """
    if kind == "char":
        b, c = insert(buf, cur, value)
        return b, c, True
    if kind == "left":
        b, c = move(buf, cur, -1)
        return b, c, True
    if kind == "right":
        b, c = move(buf, cur, 1)
        return b, c, True
    fn = _SIMPLE.get(kind)
    if fn is not None:
        b, c = fn(buf, cur)
        return b, c, True
    return buf, _clamp(cur, len(buf)), False


def display_col(buf: str, cur: int, width_fn=None) -> int:
    """光标应落在第几列（按**显示宽度**算，CJK 双宽正确）。

    width_fn 缺省用 cli/widths.dw；传 None 且导入失败时退回 len()。
    """
    c = _clamp(cur, len(buf))
    if width_fn is None:
        try:
            from .widths import dw as width_fn
        except Exception:
            width_fn = len
    try:
        return int(width_fn(buf[:c]))
    except Exception:
        return c


def tail_truncate(buf: str, cur: int, max_chars: int):
    """把 buffer 截到 max_chars，并保证光标仍落在可见范围内。

    返回 (新 buf, 新 cur, 左侧被裁掉的字符数)。
    自绘输入行只有一行宽时用：光标在很后面时要把左边裁掉。
    """
    if max_chars <= 0 or len(buf) <= max_chars:
        return buf, _clamp(cur, len(buf)), 0
    c = _clamp(cur, len(buf))
    # 保证光标可见：以光标为基准向前取 max_chars 个字符
    start = 0
    if c > max_chars:
        start = c - max_chars
    new = buf[start:start + max_chars]
    return new, c - start, start
