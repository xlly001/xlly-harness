# -*- coding: utf-8 -*-
"""内容寻址上下文缓存（Super-agent 对齐 P0 的第一步）。

背景
----
上下文压缩现在是**破坏性**的：`agent/context.py::clean()` 把超长工具输出折成
摘要 + `tool_out/<文件>` 路径，原文只能靠文件名找回来，同一段内容在不同会话里
各存一份。

本模块把「原文」变成**内容寻址**的：`put(text)` 返回 `cc:<sha256>`，`get(ref)`
原样取回。上下文里只留引用（几十字节），原文按需读；同一内容只落一次盘，
可跨会话 / 跨 worker 复用。

边界（这一版只做存储，不做策略）
--------------------------------
· 零第三方依赖：hashlib / os / threading / time / re；
· 不做分层保留与压缩决策（在 `agent/context.py`，本模块只负责「存 + 按引用取」）；
· 容量上限默认 64 MB，超限按**最近使用时间**（mtime，get 会 touch）淘汰；
· 目录默认 `<数据根>/ctx-cache`，可用 `XLLY_CTX_CACHE_DIR` 覆盖（测试/隔离用）；
· 容量用 `XLLY_CTX_CACHE_MAX_MB` 覆盖，`0` 表示不限制（慎用）。

对外：
    make_ref(text) -> "cc:<sha256>"
    put(text)      -> {ref, chars, bytes, dedupe, path, evicted}
    get(ref, limit=0) -> {ref, text, chars, truncated}
    stats()        -> {entries, bytes, max_bytes, ratio, oldest, newest, root}
    gc(max_age_days=None) -> {removed, freed, scanned}
    list_entries(limit=20) -> [{ref, bytes, mtime}]
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time

_PREFIX = "cc:"
_HEX = re.compile(r"^[0-9a-f]{64}$")
_LOCK = threading.RLock()
_SUFFIX = ".txt"


# ── 目录 / 容量 ──────────────────────────────────────────────

def cache_root() -> str:
    """缓存根目录。每次调用重读配置，测试可临时改 `config.ROOT_DIR`。"""
    env = (os.environ.get("XLLY_CTX_CACHE_DIR") or "").strip()
    if env:
        return os.path.abspath(env)
    from .. import config
    return os.path.join(config.ROOT_DIR, "ctx-cache")


def _max_bytes() -> int:
    """容量上限（字节）。0 = 不限。读不到就用默认 64 MB。"""
    try:
        env = (os.environ.get("XLLY_CTX_CACHE_MAX_MB") or "").strip()
        if env:
            mb = float(env)
        else:
            from .. import config
            mb = float(getattr(config, "CTX_CACHE_MAX_MB", 64) or 0)
    except Exception:                                        # noqa: BLE001
        mb = 64.0
    return int(max(0.0, mb) * 1024 * 1024)


# ── 引用 ────────────────────────────────────────────────────

def digest(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def make_ref(text: str) -> str:
    return _PREFIX + digest(text)


def parse_ref(ref: str) -> str:
    """把 `cc:<hex>` / `<hex>` / `<路径>/<hex>.txt` 统一成 64 位 hex。

    宽松解析是为了让模型从上下文里抄来的任何形态都能用（引用、路径、裸 hash）。
    """
    s = str(ref or "").strip().strip('"\'')
    if s.lower().startswith(_PREFIX):
        s = s[len(_PREFIX):]
    if os.sep in s or "/" in s:
        s = os.path.basename(s.replace("\\", "/"))
    if s.endswith(_SUFFIX):
        s = s[: -len(_SUFFIX)]
    s = s.lower()
    if not _HEX.match(s):
        raise ValueError("无效的上下文引用：%r（期望 cc:<64 位 hex>）" % (ref,))
    return s


def path_for(hexdigest: str) -> str:
    h = parse_ref(hexdigest)
    return os.path.join(cache_root(), h[:2], h + _SUFFIX)


# ── 写入 / 读取 ─────────────────────────────────────────────

def put(text: str) -> dict:
    """存一段原文，返回引用。同内容不重复写盘（返回 dedupe=True）。"""
    if not isinstance(text, str):
        raise TypeError("put() 只接受 str，收到 %s" % type(text).__name__)
    raw = text.encode("utf-8")
    h = hashlib.sha256(raw).hexdigest()
    with _LOCK:
        p = path_for(h)
        dedupe = os.path.exists(p)
        if dedupe:
            try:
                os.utime(p, None)          # 视为一次使用，参与 LRU
            except OSError:
                pass
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = "%s.tmp-%d-%d" % (p, os.getpid(), int(time.time() * 1000))
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, p)             # 原子替换，读到一半不会见到半截文件
        evicted = _enforce_cap(keep=h) if not dedupe else 0
    return {"ref": _PREFIX + h, "chars": len(text), "bytes": len(raw),
            "dedupe": dedupe, "path": p, "evicted": evicted}


def get(ref: str, limit: int = 0) -> dict:
    """按引用取回原文。limit>0 时截断并标记 truncated（原文仍在盘上）。"""
    h = parse_ref(ref)
    p = path_for(h)
    with _LOCK:
        if not os.path.isfile(p):
            raise FileNotFoundError("引用不存在：cc:%s" % h)
        try:
            os.utime(p, None)
        except OSError:
            pass
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    truncated = False
    if limit and int(limit) > 0 and len(text) > int(limit):
        text = text[: int(limit)]
        truncated = True
    return {"ref": _PREFIX + h, "text": text, "chars": len(text),
            "truncated": truncated}


# ── 统计 / 回收 ─────────────────────────────────────────────

def _walk_entries() -> list:
    """返回 [(path, size, mtime)]，只扫正式 .txt（跳过 .tmp- 残留）。"""
    root = cache_root()
    out = []
    if not os.path.isdir(root):
        return out
    for shard in os.scandir(root):
        if not shard.is_dir():
            continue
        try:
            for f in os.scandir(shard.path):
                if not f.is_file() or not f.name.endswith(_SUFFIX):
                    continue
                try:
                    st = f.stat()
                except OSError:
                    continue
                out.append((f.path, st.st_size, st.st_mtime))
        except OSError:
            continue
    return out


def stats() -> dict:
    entries = _walk_entries()
    total = sum(e[1] for e in entries)
    cap = _max_bytes()
    oldest = min((e[2] for e in entries), default=0)
    newest = max((e[2] for e in entries), default=0)
    return {"entries": len(entries), "bytes": total, "max_bytes": cap,
            "ratio": round(total * 100.0 / cap, 1) if cap else 0.0,
            "oldest": oldest, "newest": newest, "root": cache_root()}


def _enforce_cap(keep: str = "") -> int:
    """超限时按 mtime 从旧到新删除，直到回落到上限的 90%。返回删除条数。"""
    cap = _max_bytes()
    if cap <= 0:
        return 0
    entries = _walk_entries()
    total = sum(e[1] for e in entries)
    if total <= cap:
        return 0
    target = int(cap * 0.9)
    removed = 0
    for path, size, _mtime in sorted(entries, key=lambda e: e[2]):
        if total <= target:
            break
        if keep and os.path.basename(path) == keep + _SUFFIX:
            continue
        try:
            os.remove(path)
            total -= size
            removed += 1
        except OSError:
            continue
    return removed


def gc(max_age_days=None) -> dict:
    """按时间回收（max_age_days <= 0 / None 表示只按容量回收），再兜一次容量上限。"""
    removed = 0
    freed = 0
    scanned = 0
    entries = _walk_entries()
    scanned = len(entries)
    cutoff = 0.0
    if max_age_days is not None and float(max_age_days) > 0:
        cutoff = time.time() - float(max_age_days) * 86400.0
    with _LOCK:
        for path, size, mtime in entries:
            if cutoff and mtime >= cutoff:
                continue
            try:
                os.remove(path)
                removed += 1
                freed += size
            except OSError:
                continue
        if not cutoff:
            removed = _enforce_cap()
            freed = 0
    return {"removed": removed, "freed": freed, "scanned": scanned}


def list_entries(limit: int = 20) -> list:
    entries = sorted(_walk_entries(), key=lambda e: e[2], reverse=True)
    out = []
    for path, size, mtime in entries[: max(1, int(limit or 20))]:
        name = os.path.basename(path)
        out.append({"ref": _PREFIX + name[: -len(_SUFFIX)], "bytes": size,
                    "mtime": mtime})
    return out
