# -*- coding: utf-8 -*-
"""OSC 52 终端剪贴板写入序列构造（只写不读，纯标准库）。

职责边界
--------
本模块只做一件事：把一段文本变成 OSC 52 写入序列
``ESC ] 52 ; c ; <base64> BEL``，交给调用方自己写进终端输出流。
本模块**不碰 stdout**、不做任何 I/O、不探测终端环境，因此可以直接单测。

只写不读（硬边界）
------------------
读取剪贴板（OSC 52 query）**未实现**。这里没有 ``read_*`` 入口，也不会用
空字符串冒充「读到了空」—— 空串本身就是合法内容，与「读失败」不可区分。
需要读取的调用方请走平台专用实现（见
``cli/tui/terminal/services/clipboard.py::read_clipboard``），并自行承担
「读不到」与「读到空」的区分责任。

为什么没有回读校验
------------------
OSC 52 是**单向**的：序列发出去之后，本进程无法确认终端是否真的写进了
系统剪贴板。所以结果 ``ok=True`` 只代表「序列构造成功、可以发送」，调用方
对用户的措辞应是「已发送」，而不是「已复制」——与
``services/clipboard.write_clipboard_ex`` 的 ``sent`` 语义一致。

能力由调用方告知
----------------
终端是否支持 OSC 52 由参数 ``supports_osc52`` 传入布尔值。本模块**不读**
``TERM`` / ``COLORTERM`` / ``TERM_PROGRAM``：同一条命令可能跑在本地终端、
tmux 或 SSH 链路里，「支不支持」只有调用方知道。不支持时返回
``NOT_SUPPORTED``，**不静默失败、也不伪造成功**。

安全检查与长度上限
------------------
1. 内容里的 ESC / BEL / NUL 等控制字符一律**拒绝**（``CONTROL_CHARS``），
   不做静默过滤：过滤会改变用户要复制的内容且看不出来。虽然 base64 编码
   本身已让转义注入无法落地，但输入里冒出转义序列通常意味着上游拼错了
   东西，显式报错比悄悄发送更安全。``\\n`` 与 ``\\t`` 属正常多行文本，放行。
2. UTF-8 字节数超过 ``max_bytes``（默认 74994，贴近常见终端 100KB 限制的
   保守值）返回 ``TOO_LARGE`` 并给出实际字节数，**绝不截断**：截断出去的
   是一段「看起来成功」的残缺文本，比直接失败更危险。

错误码与界面文案
----------------
本模块不产出用户可见文本，只产出稳定错误码；``CODE_I18N_KEYS`` 给出每个
码对应的 i18n key，界面层用 ``t(key, nbytes=..., limit=...)`` 取文案。
"""
from __future__ import annotations

import base64
from typing import NamedTuple

#: UTF-8 字节上限（含）。74994 = 100000 的 base64 展开量再留出序列头尾余量。
DEFAULT_MAX_BYTES = 74994

#: OSC 52 的选择目标：``c`` = 系统剪贴板（``p`` 为主选择区，本模块不用）。
SELECTION = "c"

_OSC52_OPEN = "\x1b]52;" + SELECTION + ";"
_OSC52_CLOSE = "\x07"

CODE_OK = "OK"
CODE_NOT_SUPPORTED = "NOT_SUPPORTED"
CODE_EMPTY = "EMPTY"
CODE_CONTROL_CHARS = "CONTROL_CHARS"
CODE_TOO_LARGE = "TOO_LARGE"
CODE_BAD_ENCODING = "BAD_ENCODING"

#: 错误码 -> i18n key（文案由界面层渲染，本模块不拼人话）。
CODE_I18N_KEYS = {
    CODE_OK: "clipboard.osc52.ok",
    CODE_NOT_SUPPORTED: "clipboard.osc52.not_supported",
    CODE_EMPTY: "clipboard.osc52.empty",
    CODE_CONTROL_CHARS: "clipboard.osc52.control_chars",
    CODE_TOO_LARGE: "clipboard.osc52.too_large",
    CODE_BAD_ENCODING: "clipboard.osc52.bad_encoding",
}


class Osc52Result(NamedTuple):
    """一次渲染的结果（不可变）。

    ``ok``       —— 序列是否构造成功（**不等于**终端已写入）；
    ``code``     —— ``CODE_*`` 之一；
    ``sequence`` —— 完整转义序列；失败时为空串（绝不返回半截）；
    ``payload``  —— base64 正文；失败时为空串；
    ``nbytes``   —— 输入的 UTF-8 字节数；``NOT_SUPPORTED`` 时未计算记 0，
                    无法编码时记 -1；
    ``limit``    —— 本次生效的字节上限。

    ``bool(result)`` 跟随 ``ok``，避免把「结果对象非空」误当成成功。
    """
    ok: bool
    code: str
    sequence: str
    payload: str
    nbytes: int
    limit: int

    def __bool__(self):
        return self.ok

    def i18n_key(self):
        """取该结果对应的 i18n key（不会返回用户可见文本）。"""
        return CODE_I18N_KEYS[self.code]


def _forbidden_control_index(text):
    """返回首个不允许的控制字符下标；没有则 -1。

    拒绝 C0（U+0000–U+001F）、DEL（U+007F）与 C1（U+0080–U+009F）；
    ``\\n`` 与 ``\\t`` 是多行文本的正常组成，放行。CR（``\\r``）不放行：
    它能让终端把光标移回行首，属于看不见的控制行为。
    """
    for i, ch in enumerate(text):
        point = ord(ch)
        if 0x20 <= point <= 0x7E or point >= 0xA0:
            continue
        if ch == "\n" or ch == "\t":
            continue
        return i
    return -1


def _fail(code, nbytes, limit):
    """构造失败结果：正文与序列都是空串，不留半截。"""
    return Osc52Result(False, code, "", "", nbytes, limit)


def render_osc52(text, *, supports_osc52, max_bytes=DEFAULT_MAX_BYTES):
    """把 ``text`` 渲染成 OSC 52 写入序列。

    参数：
      ``text``           —— 待写入文本（``str``，按 UTF-8 编码）；
      ``supports_osc52`` —— 调用方判定的终端能力（显式布尔，模块内不探测）；
      ``max_bytes``      —— UTF-8 字节上限（含），默认 ``DEFAULT_MAX_BYTES``。

    返回 ``Osc52Result``。检查顺序固定为：能力 → 空串 → 编码 → 控制字符 →
    长度。控制字符先于长度检查，避免超长输入把「含注入」这一更严重的问题
    掩盖成 ``TOO_LARGE``。

    本函数不写 stdout、不抛内容相关异常；``max_bytes`` 非正数属调用方编程
    错误，抛 ``ValueError``。
    """
    if max_bytes <= 0:
        raise ValueError("max_bytes must be > 0")
    if not supports_osc52:
        return _fail(CODE_NOT_SUPPORTED, 0, max_bytes)
    if text == "":
        return _fail(CODE_EMPTY, 0, max_bytes)
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        return _fail(CODE_BAD_ENCODING, -1, max_bytes)
    if _forbidden_control_index(text) >= 0:
        return _fail(CODE_CONTROL_CHARS, len(data), max_bytes)
    if len(data) > max_bytes:
        return _fail(CODE_TOO_LARGE, len(data), max_bytes)
    payload = base64.b64encode(data).decode("ascii")
    return Osc52Result(True, CODE_OK, _OSC52_OPEN + payload + _OSC52_CLOSE,
                       payload, len(data), max_bytes)
