# -*- coding: utf-8 -*-
"""终端图形化（路线 B）文案入口：``gfx.*`` 键的转发层（R136.61 收尾）。

这 10 个 key 已并入根层 ``xlly_harness/i18n.py`` 的 ``_MESSAGES``（zh/en）
与 ``i18n_data/<lang>.py``（其余八语种）。本模块不再维护副本，只把
``text()`` / ``missing()`` 转发到根层，保持既有调用点（``chain.py``）不变。
"""

from __future__ import annotations

from typing import Any, List

#: 本模块负责的键前缀（用于把根层缺口列表收窄到本线）。
PREFIX = "gfx."


def text(key: str, **kwargs: Any) -> str:
    """取当前语种的 ``gfx.*`` 文案；缺 key 时返回 key 本身（与根 ``t()`` 一致）。"""
    from ...i18n import t

    return t(key, **kwargs)


def missing() -> List[str]:
    """返回 ``gfx.*`` 的 ``key:lang`` 缺口；全齐时为空列表。"""
    from ...i18n import missing_keys

    return [gap for gap in missing_keys() if gap.startswith(PREFIX)]
