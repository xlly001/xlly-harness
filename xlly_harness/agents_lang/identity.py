# -*- coding: utf-8 -*-
"""跨设备稳定身份：每台设备一个 device_id。

只依赖标准库；文件放在数据根 `<data_root>/device_id`，不是 secrets。
同一数据根重启不变；换数据根重新生成。写入走 tmp+fsync+os.replace。
"""
from __future__ import annotations

import os
import re
import uuid

from ..quiet import note as _qnote

_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def _root(root=None):
    if root:
        return str(root)
    from .. import config as _c
    return str(_c.ROOT_DIR)


def _path(root=None):
    return os.path.join(_root(root), "device_id")


def _is_valid(value) -> bool:
    return bool(_ID_RE.match(str(value or "").strip()))


def _write(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.tmp-%d" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(str(value) + "\n")
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError as e:
                _qnote(e, "agents_lang/identity.py:fsync")
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError as e:
            _qnote(e, "agents_lang/identity.py:chmod")
        return True
    except OSError as e:
        _qnote(e, "agents_lang/identity.py:write")
        try:
            os.remove(tmp)
        except OSError as e2:
            _qnote(e2, "agents_lang/identity.py:cleanup")
        return False


def device_id(root=None) -> str:
    """读取或生成稳定 device_id；写盘失败也返回本次可用值。"""
    p = _path(root)
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            got = f.read(128).strip()
        if _is_valid(got):
            return got
    except OSError as e:
        _qnote(e, "agents_lang/identity.py:read")
    value = "dev-" + uuid.uuid4().hex[:20]
    _write(p, value)
    return value