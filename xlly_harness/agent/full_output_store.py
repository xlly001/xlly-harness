# -*- coding: utf-8 -*-
"""会话内完整输出的有界内存副本（S1，2026-11-15）。

为什么要有它
------------
`agent/turn_io.py` 以前把超长工具输出写进 ``<数据根>/tool_out/``，再把
``完整输出：<path>`` 塞进 history。两个后果：① 每来一条长输出就多一个文件，
而 ``tool_out/`` 没有回收策略，实测能堆到几十 MB；② 模型把路径当「随时可读」，
目录一旦被清理，指针就成了死链。

S1 的口径（用户裁定）：**默认不落盘**，只在会话内存里留一份**有上限**的副本，
供界面展开（Ctrl+O / 工具详情）。所以这里只是一个进程内的环形表：

  · 最多 ``MAX_ENTRIES`` 条，超出按**最旧淘汰**（FIFO，不看命中）；
  · 单条最多 ``MAX_CHARS`` 字符，超出用 ``core.output_truncator`` 的头尾保留
    切法截断——省略标记走既有 i18n key ``core.output_truncator.chars``，
    本模块**不新造文案**；
  · 纯内存：不写盘、不联网、零第三方依赖；带锁，允许并发工具调用同时写入。

它不是缓存层，也不做跨进程共享：TUI 走 SSE 时拿到的是事件里的 ``preview``，
不是这里的副本。要让另一个进程展开全文，正确做法是在 ``tool_result`` 事件里
加字段，而不是让消费端去猜这块内存。
"""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

__all__ = ["MAX_ENTRIES", "MAX_CHARS", "make_key", "put", "get", "latest",
           "clear", "stats", "caps"]

#: 最多保留多少条（按最旧淘汰）。
MAX_ENTRIES = 20

#: 单条最多多少字符（超出按头尾保留切，标记计入这份上限）。
MAX_CHARS = 20000

_LOCK = threading.Lock()
_ITEMS = OrderedDict()          # key -> (name, text)
_STATS = {"put": 0, "evicted": 0, "clipped": 0, "hits": 0, "misses": 0}


def make_key(name, text):
    """稳定键：``<工具名>-<内容 md5 前 8 位>``。

    与旧落盘文件名同一套指纹规则（内容相同则键相同），所以同一结果的
    重复写入不会占两格，也不会把上一次的内容顶掉。
    """
    h = hashlib.md5(str(text).encode("utf-8", "replace")).hexdigest()[:8]
    return "%s-%s" % (str(name or "tool"), h)


def _clip(text):
    """超 ``MAX_CHARS`` 时按头尾保留切；切不动（模块异常）就硬切头部。"""
    try:
        from ..core.output_truncator import truncate_chars
        return str(truncate_chars(text, MAX_CHARS))
    except Exception:                                        # noqa: BLE001
        return text[:MAX_CHARS]


def put(text, name="tool"):
    """存一份副本，返回键。存的是**截断后**的副本，调用方拿不到原文。"""
    text = str(text)
    key = make_key(name, text)
    clipped = len(text) > MAX_CHARS
    if clipped:
        text = _clip(text)
    with _LOCK:
        if key in _ITEMS:
            _ITEMS.move_to_end(key)
            _ITEMS[key] = (str(name or "tool"), text)
        else:
            _ITEMS[key] = (str(name or "tool"), text)
            while len(_ITEMS) > MAX_ENTRIES:
                _ITEMS.popitem(last=False)
                _STATS["evicted"] += 1
        _STATS["put"] += 1
        if clipped:
            _STATS["clipped"] += 1
    return key


def get(key):
    """按键取副本；没有就返回空串（不抛）。"""
    with _LOCK:
        hit = _ITEMS.get(str(key))
        if hit is None:
            _STATS["misses"] += 1
            return ""
        _STATS["hits"] += 1
        return hit[1]


def latest(name=None):
    """取最近一条副本（``name`` 非空则只看该工具）；没有就返回空串。"""
    with _LOCK:
        for key in reversed(list(_ITEMS)):
            item_name, text = _ITEMS[key]
            if name and item_name != str(name):
                continue
            _STATS["hits"] += 1
            return text
        _STATS["misses"] += 1
        return ""


def clear():
    """清空会话副本（换会话 / 测试用）。"""
    with _LOCK:
        _ITEMS.clear()


def stats():
    """返回计数快照（拷贝，调用方改不动内部）。"""
    with _LOCK:
        return dict(_STATS)


def caps():
    """返回两条上限，供界面/文档引用，避免各处再抄一遍数字。"""
    return {"entries": MAX_ENTRIES, "chars": MAX_CHARS}
