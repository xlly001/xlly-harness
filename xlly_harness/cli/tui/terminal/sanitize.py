# -*- coding: utf-8 -*-
"""输入卫生：把「半截转义序列」挡在文本框之外。

## 为什么需要（用户实测）

SSH / 各种终端下，鼠标滚轮和移动事件（SGR 1002/1003）是 ``\\x1b[<65;74;66M`` 这种
转义序列。它会被 ``read()`` 拆成多段；前段 ESC 超时后按"半截序列"丢掉，后段
（``[<65;74;66M``）就以**普通字节**到达。结果是：

  · 输入框里冒出 ``[<35;97;29M`` 这类鬼画符；
  · 打开设置面板时，这些字符被当成筛选词 —— 一条都匹配不上，面板看起来**是空的**。

读层（`readers.py` 的 `strip_torn_seq`）已经尽力拼回去，但它依赖时序；这里在
**写入缓冲区之前**再做一道内容级清洗：形状像鼠标/CSI 残段就整段丢掉，控制字符
（ESC 等）一律不进正文。清洗是幂等的，正常中英文输入一个字节都不动。
"""
from __future__ import annotations

import re

#: 完整 CSI 序列（含 ESC）；SGR 鼠标也在这个形状里
_CSI = re.compile(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]")

#: 带 `[<` 的 SGR 鼠标体（前缀 ESC 已丢的情况）
_MOUSE_BRACKET = re.compile(r"\[<\d+(?:;\d+){1,2}[Mm]")

#: 不带 `[` 的鼠标体：至少两段数字 + 结束符，避免吃掉正文里的「3;4」
_MOUSE_BODY = re.compile(r"(?:(?<=\s)|^)\d+;\d+;\d+[Mm]")

#: 其余控制字符（保留 \t \n）
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

#: 历史里已经混进缓冲区的残段（用于修复旧状态）
_STALE = re.compile(r"\[?<\d+;\d+;\d+[Mm]|\x1b\][^\x07]*\x07")

#: [2026-10-25 审计] **ESC 已丢**的非鼠标 CSI 残段：`[1;1H` / `[0m` / `[?25l`
#: / `[200~`。以前只认鼠标形状，这类残段既不被清、`has_residue` 还返回 False，
#: 于是上一轮「设置面板空」的修复分支根本不触发，症状可复发。
#: 约束：首字符必须是数字/`?`/`<`/`>`，终止符必须是字母或 `~` —— 这样
#: 正文里的 `[1]`、`[abc]`、`[2024]` 都不会被误吃；无参数的裸终止符（`[A`）
#: 只在不紧跟字母/数字/`]` 时才算残段（`[A]` 是正常正文，不是残段）。
_BARE_CSI = re.compile(
    r"\[(?:[0-9;?<>]{1,16}[A-Za-z~]|[A-Za-z~](?![A-Za-z0-9\]]))")

#: 连 `[` 也丢了的 SGR 尾巴：`38;2;255;0;0m`（≥3 段数字降低误伤）。
_BARE_SGR = re.compile(r"\b\d+(?:;\d+){2,}m")


def clean_text(s) -> str:
    """清洗一段"看起来是输入"的文本；非字符串原样返回空串。

    规则：整段 CSI 丢掉 → SGR 鼠标体丢掉 → 控制字符丢掉。幂等。
    """
    if not isinstance(s, str) or not s:
        return ""
    out = _CSI.sub("", s)
    out = _MOUSE_BRACKET.sub("", out)
    out = _MOUSE_BODY.sub("", out)
    out = _BARE_CSI.sub("", out)
    out = _BARE_SGR.sub("", out)
    out = _CTRL.sub("", out)
    return out


def has_residue(s) -> bool:
    """这段文本里是否还残留转义/鼠标残段（用于状态修复判断）。"""
    if not isinstance(s, str) or not s:
        return False
    return bool(_CSI.search(s) or _MOUSE_BRACKET.search(s)
                or _MOUSE_BODY.search(s) or _BARE_CSI.search(s)
                or _BARE_SGR.search(s) or _CTRL.search(s))


def scrub_buffer(s) -> str:
    """修复已经写进缓冲区的脏值（比 clean_text 更宽：连孤立的 `[<` 残段也清）。"""
    out = clean_text(s)
    out = _STALE.sub("", out)
    return out
