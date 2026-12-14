# -*- coding: utf-8 -*-
"""兼容转发：多语言底座已下沉到 `xlly_harness.i18n`（2026-11-08）。

为什么保留本文件
----------------
服务端 `server/routes_chat.py` 的面向用户错误文案也需要多语言，但分层守护
禁止 `server`(5) 反向 import `cli`(7)。底座下沉到根层后，`server` 与 `cli`
都可向下引用；本模块只做转发，保证既有
`from .tui_i18n import t` 与测试里的
`from xlly_harness.cli import tui_i18n as I` 全部继续可用（含 `_MESSAGES`）。

新代码请直接 `from ..i18n import t`（server/cli 子包内）。
"""
from __future__ import annotations

from ..i18n import (  # noqa: F401
    DEFAULT_LANG,
    LANGS,
    NAMES,
    _MESSAGES,
    available,
    current,
    language_name,
    load_all_languages,
    missing_keys,
    normalize,
    reset_override,
    set_language,
    t,
)

__all__ = [
    "DEFAULT_LANG",
    "LANGS",
    "NAMES",
    "available",
    "current",
    "language_name",
    "load_all_languages",
    "missing_keys",
    "normalize",
    "reset_override",
    "set_language",
    "t",
]
