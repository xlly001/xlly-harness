# -*- coding: utf-8 -*-
"""「这个文件我读过、读到的是什么」的内存台账（内部模块，不是工具）。

为什么需要
----------
write_file / edit_file 是**覆盖**语义，而模型上下文里那份文件内容可能是
几十轮之前读的。期间用户手工改了源码、或另一个进程重写了同一个文件，
模型照着旧内容落盘，别人的改动就被静默抹掉了（0.28 修的真实缺口）。

做法很土但有效：read_file 成功就把当时的 (mtime_ns, size, sha1) 记在内存里；
写前比一次。对得上 = 没人动过，放行；对不上 = 让模型先重新 read_file 再说。

为什么不落盘
------------
这条记录回答的是「**本次会话**里模型到底看过什么」。进程重启后这件事
无从而知，落盘的陈旧记录只会造成「误判放行」——比没有保护更糟。
所以它必须是进程内状态，随会话生灭。

文件名为 `_` 开头：tools/__init__.py 的自动加载会跳过它（它是 helper，
不该注册成工具）。

失败即「未知」，未知按「陈旧」处理
----------------------------------
stat/open 失败、哈希算不出来，一律不抛异常，而是回 ok=False。
宁可多让模型读一次文件，也不能拿一份不可信的记录去放行一次覆盖。
"""
import hashlib
import os
import threading
import time
from ..quiet import note as _qnote

# 台账上限：一条记录不到 200 字节，2000 条 ≈ 400KB，足够覆盖一轮长任务里
# 真正会被反复改的文件；超了按插入顺序丢最旧的（FIFO），避免无界增长。
MAX_ENTRIES = 2000

# sha1 分块大小：一次读 1MB，避免为了算哈希把几百 MB 的文件灌进内存。
_CHUNK = 1 << 20

_LOCK = threading.Lock()
_READS = {}          # key(path) -> {"mtime_ns","size","sha1","ts"}
_ORDER = []          # 插入顺序（key），配合 MAX_ENTRIES 做 FIFO 淘汰
_COUNTS = {"note": 0, "forget": 0, "ok": 0, "stale": 0, "skip": 0}


def _key(path):
    """台账 key：绝对路径 + normcase（Windows 大小写不敏感，避免重复计数）。"""
    try:
        return os.path.normcase(os.path.abspath(str(path)))
    except Exception:
        return str(path)


def _stat_sig(path):
    """取当前 (mtime_ns, size)。失败返回 None（调用方按「未知」处理）。"""
    st = os.stat(path)
    mtime_ns = getattr(st, "st_mtime_ns", None)
    if mtime_ns is None:                       # 极端老平台兜底
        mtime_ns = int(st.st_mtime * 1000000000)
    return int(mtime_ns), int(st.st_size)


def _sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _signature(path):
    """完整签名；任何一步失败都抛给调用方（由调用方兜成 None）。"""
    mtime_ns, size = _stat_sig(path)
    return {"mtime_ns": mtime_ns, "size": size, "sha1": _sha1(path),
            "ts": time.time()}


def _evict_locked():
    """超上限时按插入顺序丢最旧的。调用方必须已持锁。"""
    while len(_ORDER) > MAX_ENTRIES:
        old = _ORDER.pop(0)
        _READS.pop(old, None)


def note_read(path):
    """登记一次成功读取。返回是否登记成功（失败不抛，只回 False）。

    写盘时也算「读过」：内容是我们自己写下去的，模型对它最有把握。
    """
    try:
        sig = _signature(path)
    except Exception:
        return False
    key = _key(path)
    try:
        with _LOCK:
            if key in _READS:
                try:
                    _ORDER.remove(key)
                except ValueError:
                    pass
            _READS[key] = sig
            _ORDER.append(key)
            _evict_locked()
            _COUNTS["note"] += 1
        return True
    except Exception:
        return False


def forget(path):
    """丢掉记录（文件已被我们写坏/改写，旧签名不再代表任何东西）。

    返回是否真的丢掉了记录。
    """
    key = _key(path)
    try:
        with _LOCK:
            had = _READS.pop(key, None) is not None
            if had:
                try:
                    _ORDER.remove(key)
                except ValueError:
                    pass
                _COUNTS["forget"] += 1
        return had
    except Exception:
        return False


def snapshot_of(path):
    """返回登记时的那份签名（副本），没登记过返回 None。"""
    try:
        with _LOCK:
            rec = _READS.get(_key(path))
            return dict(rec) if rec else None
    except Exception:
        return None


def stats():
    """台账概况：给自检/排查用（entries 会不会一路涨到上限）。"""
    try:
        with _LOCK:
            out = {"entries": len(_READS), "cap": MAX_ENTRIES}
            out.update(dict(_COUNTS))
            return out
    except Exception:
        return {"entries": 0, "cap": MAX_ENTRIES}


def check_fresh(path):
    """写前校验：盘上的文件是否还是「模型读过的那一份」。

    返回 (ok, why)：
      ok=True   可以覆盖（why 是给日志看的一句话）
      ok=False  不能覆盖（why 是要讲给模型听的原因）

    判定顺序（便宜的在前）：
      1. 没有记录 + 文件存在   -> 陈旧（本次会话压根没读过）
      2. 没有记录 + 文件不存在 -> 放行（新建文件，没有可覆盖的东西）
      3. 有记录 + stat 失败    -> 陈旧（文件被删/改名/权限变化都算）
      4. mtime_ns 与 size 都没变 -> 放行（**不算 sha1**：FAT32 上算一次
         几十 MB 文件的哈希很贵，而 mtime+size 没动基本可以断定没改）
      5. 变了 -> 才去算 sha1：哈希一致说明只是被 touch / 重写同样内容，
         放行并顺手刷新记录；不一致就是真被改过，拒绝。
    全程不抛异常。
    """
    try:
        rec = snapshot_of(path)
        if rec is None:
            try:
                exists = os.path.exists(path)
            except Exception:
                exists = False
            if not exists:
                return True, "文件尚不存在（按新建处理）"
            try:
                with _LOCK:
                    _COUNTS["stale"] += 1
            except Exception as _e:
                _qnote(_e, "tools/_file_reads.py:183")
            return False, "本次会话还没有读过这个文件，无法确认它现在的样子"

        try:
            mtime_ns, size = _stat_sig(path)
        except Exception:
            try:
                with _LOCK:
                    _COUNTS["stale"] += 1
            except Exception as _e:
                _qnote(_e, "tools/_file_reads.py:193")
            return False, "这个文件现在读不到了（可能已被删除 / 改名 / 权限变化）"

        if mtime_ns == rec.get("mtime_ns") and size == rec.get("size"):
            try:
                with _LOCK:
                    _COUNTS["ok"] += 1
            except Exception as _e:
                _qnote(_e, "tools/_file_reads.py:201")
            return True, "与读到时一致"

        try:
            now_sha = _sha1(path)
        except Exception:
            try:
                with _LOCK:
                    _COUNTS["stale"] += 1
            except Exception as _e:
                _qnote(_e, "tools/_file_reads.py:211")
            return False, "无法计算当前内容指纹，不能确认它没被改过"

        if now_sha == rec.get("sha1"):
            # 内容其实一样（只是被 touch 或重写了一遍）：不算陈旧，
            # 顺手把记录刷成新签名，免得后续每次写都要重算哈希。
            note_read(path)
            try:
                with _LOCK:
                    _COUNTS["ok"] += 1
            except Exception as _e:
                _qnote(_e, "tools/_file_reads.py:222")
            return True, "内容未变（仅时间戳变化）"

        try:
            with _LOCK:
                _COUNTS["stale"] += 1
        except Exception as _e:
            _qnote(_e, "tools/_file_reads.py:229")
        return False, ("文件在读过之后被外部改动过（读到时 %d 字节，"
                       "现在 %d 字节）" % (int(rec.get("size") or 0), size))
    except Exception:
        try:
            with _LOCK:
                _COUNTS["skip"] += 1
        except Exception as _e:
            _qnote(_e, "tools/_file_reads.py:237")
    return False, "无法确认文件是否被改动过（校验过程出错）"
