# -*- coding: utf-8 -*-
"""块级语法：正则、表格行判定、控制字符清理、块起始判定。

从 ``cli.body_render`` 原样下沉（2026-11-09 按职责拆分，行为逐字节不变）。
"""
from __future__ import annotations

import re

from ..code_hl import fence_lang as _fence_lang

_HEAD_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_HR_RE = re.compile(r"^\s{0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$")
_UL_RE = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.*)$")
_QUOTE_RE = re.compile(r"^\s*>\s?(.*)$")
# [2026-11-07 修·表格] 分隔行按 GFM 规范允许**单个**连字符：`:-:` 是合法的
# 居中对齐标记。旧正则要求 `-{3,}`，`|:-:|` 会被当成数据行原样渲染出来。
_SEP_CELL_RE = re.compile(r"^:?-+:?$")


def _pipe_split(s):
    """按未转义的 `|` 切分；GFM 里 `\\|` 是单元格内的字面竖线（2026-11-09 修）。"""
    parts, buf, i = [], [], 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "|":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _is_table_line(line):
    s = line.strip()
    # 用未转义竖线计数：`| a \\| b |` 是两格，不是三格
    return s.startswith("|") and len(_pipe_split(s)) >= 3


def _is_table_candidate(line):
    """GFM 允许省略首尾竖线；这类行先缓冲，下一行是分隔行才按表格排版。"""
    s = line.strip()
    if not s or "|" not in s.replace("\\|", ""):
        return False
    return not (_fence_lang(s)[0] or _is_block_start(s))


def _is_table_row(line):
    return _is_table_line(line) or _is_table_candidate(line)


def _split_cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip() for c in _pipe_split(s)]


def _is_sep_row(cells):
    return bool(cells) and all(c == "" or _SEP_CELL_RE.match(c) for c in cells)


def _sanitize(text):
    """去掉模型正文里可能混进来的控制字符（保留 \\n / \\t）。

    为什么：模型可能把工具输出（自带 ANSI 转义）抄进正文，原样上屏会
    把终端状态搞乱（颜色泄漏、光标移动）。上色只允许本模块自己发。
    """
    if not text:
        return ""
    out = []
    for ch in str(text):
        o = ord(ch)
        if ch in ("\n", "\t"):
            out.append(ch)
        elif o < 32 or o == 127:
            continue
        else:
            out.append(ch)
    return "".join(out)


def _env_flag(name, default=True):
    """XLLY_CLI_* 开关：on/off 系。"""
    import os
    v = os.environ.get(name)
    if v is None or str(v).strip() == "":
        return default
    return str(v).strip().lower() not in ("0", "off", "false", "no", "none")


def _is_block_start(line):
    """这一行是否会开启一个新的块（用于流式分块，不改变语义）。"""
    if _fence_lang(line)[0] or _HR_RE.match(line) or _QUOTE_RE.match(line):
        return True
    return bool(_HEAD_RE.match(line) or _UL_RE.match(line) or _OL_RE.match(line))
