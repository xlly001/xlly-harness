# -*- coding: utf-8 -*-
"""checkpoint 存储后端抽象：本地目录实现 + 可插拔接口（将来接远端）。

定位
----
``core/checkpoint.py`` 定义「检查点里有什么、怎么判读、怎么续跑」；
``core/checkpoint_bundle.py`` 定义「整段会话怎么打包迁移」。
本模块只管一件事：**这些字节放在哪里、怎么安全地放进去和取出来**。
它不认识 ``SessionSnapshot``、不认识 DAG 节点，也不做 schema 校验——
那是 ``checkpoint.validate`` / ``SessionSnapshot.from_dict`` 的职责。
分层是单向的：本模块不导入它们，它们将来导入本模块。

四方法接口
----------
抽象基类 :class:`CheckpointStore` 只有四个方法（多一个都算违约）：

==================  ==========================================  ==========
方法                语义                                        失败时
==================  ==========================================  ==========
``put(key, data)``  写入（覆盖）一个 checkpoint，返回落点       抛异常
``get(key)``        读出原始字节                                抛异常
``list()``          列出后端里现有的 key（排序）                抛异常
``delete(key)``     删除；返回是否真的删掉了                    抛异常
==================  ==========================================  ==========

``get`` **永远不会返回 ``None``**：键不存在抛
:class:`CheckpointNotFoundError`。这是刻意与「返回 None 表示没有」反着做的——
上游把 ``None`` 当成「没有 checkpoint」时，一个读失败会静默退化成「从头开始」，
看起来一切正常，实际把上一次的会话状态丢了。

盘上格式（本地后端）
--------------------
一个 key 一个文件，文件名 ``<key>.ckpt``；文件内容是三段::

    XLLY-CKPT-STORE/1\n
    {"schema": "xlly.checkpoint.store", "version": 1, "key": "...",
     "size": 123, "sha256": "...", "created_at": 1700000000.0}\n
    <原始 payload 字节>

为什么要加这层信封而不是裸写 payload：**半截写入会让文件「看起来在」**。
只有 magic、长度、sha256 三者都对得上，``get`` 才交付字节；任何一项不符都抛
:class:`CheckpointCorruptError` 并点名路径与不一致的读数。信封只负责
「字节完整」，不解释 payload 内容。

原子性
------
``put`` 先在**同目录**写 ``.<key>.<pid>-<随机>.tmp``，``flush`` + ``os.fsync``，
再用 ``os.replace`` 换到目标文件。规矩与 ``utils.io.save_json`` 一致，但这里
显式按需求使用 ``*.tmp`` 后缀（而不是 ``.tmp-json-`` 前缀），便于用
``dir/*.tmp`` 一眼看出「有没有写到一半的残留」。目标文件绝不被直接截断：
断电只会留下完整的旧文件或完整的新文件。失败时临时文件在 ``finally`` 清理。

Windows 上目标文件被另一个句柄打开时 ``os.replace`` 会抛
``PermissionError [WinError 5]``（与 ``checkpoint.save`` 的实测结论一致）。
这里只对「被占用」类错误做 :data:`WRITE_RETRY_ATTEMPTS` 次短退避重试，
仍失败则抛 :class:`StoreWriteError` 并点名路径；磁盘满、只读挂载等错误
立即失败，不重试。原文件在失败时保持完整旧内容。

并发语义：不加锁，两个写者各写各的临时文件，``os.replace`` 语义为
**最后写入者胜**。需要历史版本或串行化由上层负责。

可插拔
------
``register_backend(scheme, factory, replace=False)`` 注册 ``scheme://`` 前缀；
``open_store(target)`` 解析目标：无 ``://`` 或 ``file://`` 走本地目录，
其余交给工厂。工厂必须返回 :class:`CheckpointStore` 实例，否则报错
（不去 duck-typing 猜「有没有四个方法」——将来接远端时，缺一个方法应该在
注册/打开时立刻炸，而不是在恢复会话的半路上炸）。

接线（本模块不改 ``session.py`` / ``session_manager.py``；下面是将来接线需要改的两处）
----------------------------------------------------------------------------------
1. **写侧**：``core/session_manager.py::SessionManager.save``（@017395e:728），
   目前在 ``@017395e:741`` 调 ``_atomic_write_json(target, data)``。改成
   ``store = open_store(self.snapshot_dir)`` +
   ``store.put(session_id, json.dumps(data, ensure_ascii=False).encode("utf-8"))``。
   ``snapshot_path()``（@017395e:725）的文件名约定可以保留给界面展示，但不再
   当作「写入地址」的唯一来源。
2. **读侧**：``core/session_manager.py::SessionManager.restore``（@017395e:880），
   目前在 ``@017395e:893`` 调模块级 ``load_snapshot(path)``（@017395e:137）。
   改成 ``raw = open_store(self.snapshot_dir).get(session_id)`` →
   ``json.loads(raw)`` → ``SessionSnapshot.from_dict``。**语义变化必须显式处理**：
   ``load_snapshot`` 对损坏文件是「改名隔离 + 返回默认快照」，本模块是「抛
   CheckpointCorruptError」。接线时要么在外面包一层保留隔离逻辑，要么把异常
   呈现给用户；**禁止**把异常吞成空快照——那正是「看起来有 checkpoint、
   实际没有」的故障形态。``restore`` 里的 epoch 增代、RUNNING→PAUSED、审批转
   ``cursor`` 等语义都在 ``restore`` 本体，不在 ``load_snapshot`` 里，接线只替换
   「读字节 + 反序列化」这一段。

边界（写清楚比声称全覆盖有用）
------------------------------
* ``SessionManager.prune_snapshots`` / 目录枚举仍按文件 glob 走；本模块的
  ``list`` 只回答「后端里有哪些 key」。要统一切换枚举口径必须单独接线，
  不属于上面两处。
* 键名只允许 ``[A-Za-z0-9][A-Za-z0-9._-]{0,127}``：不允许 ``/``、``..``、
  空串，避免 key 变成路径穿越。需要层级请用 ``-`` 或 ``.`` 编码。
* 零第三方依赖；不判断 ``os.name`` / ``platform.system``（``file://`` 的盘符
  归一靠字符串规则，Windows/POSIX 同一套代码）。
"""
from __future__ import annotations

import abc
import hashlib
import json
import os
import re
import time
import uuid
from typing import Callable, Dict, List

__all__ = [
    "CheckpointStore",
    "LocalDirStore",
    "CheckpointStoreError",
    "CheckpointCorruptError",
    "CheckpointNotFoundError",
    "InvalidKeyError",
    "UnsupportedBackendError",
    "StoreWriteError",
    "open_store",
    "register_backend",
    "validate_key",
    "SCHEMA",
    "VERSION",
]

#: 信封的 schema 标识与版本；信封布局变化才升版本。
SCHEMA = "xlly.checkpoint.store"
VERSION = 1
#: 信封首行 magic（含换行）。首行不符即视为不是本后端写的文件。
MAGIC = b"XLLY-CKPT-STORE/1\n"

#: 本地后端的文件名约定：``<key>.ckpt``；临时文件以 ``.tmp`` 结尾。
SUFFIX = ".ckpt"
TMP_SUFFIX = ".tmp"

#: 键名白名单：首字符必须是字母或数字（天然排除 ``.`` / ``..`` / 隐藏文件），
#: 总长上限 128，避免超出常见文件系统的文件名限制。
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
#: scheme 白名单（RFC 3986 的简化子集，只收小写/数字/``+.-``）。
_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]{0,31}$")

#: Windows 目标被读者持有句柄时 os.replace 报 PermissionError；
#: 有限重试后仍失败才转成 StoreWriteError。
WRITE_RETRY_ATTEMPTS = 3
WRITE_RETRY_BACKOFF_S = 0.02
#: 「目标被占用」类失败的识别词（与 ``checkpoint._BUSY_MARKERS`` 同口径）。
#: 中文 Windows 的报错文本形如 ``[WinError 5] 拒绝访问。``，已由 WinError 码覆盖，
#: 故不再放中文字面量（避免静态扫描把匹配词当成未注册 UI 文案）。
_BUSY_MARKERS = ("WinError 5", "WinError 32", "EBUSY", "PermissionError",
                 "being used by another process")


def _tr(msg_key: str, fallback: str, **kw) -> str:
    """i18n 取词；缺 key 时退回英文兜底（与 ``core/checkpoint.py`` 同口径）。

    第一个形参刻意叫 ``msg_key`` 而不是 ``key``：调用方会用 ``key=<chk key>``
    传格式化变量，同名会和位置参数撞出 ``got multiple values``（本轮实测踩过）。
    """
    try:
        from ..i18n import t as _t
        text = _t(msg_key, **kw)
        if text != msg_key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return fallback.format(**kw)
    except (KeyError, IndexError, ValueError):
        return fallback


def _text(value) -> str:
    if value is None:
        return ""
    return value if isinstance(value, str) else str(value)


class CheckpointStoreError(Exception):
    """存储层失败基类；``path`` / ``key`` 便于日志与用户提示定位。"""

    def __init__(self, message: str, *, path: str = "", key: str = ""):
        super().__init__(message)
        self.path = path
        self.key = key


class CheckpointCorruptError(CheckpointStoreError):
    """字节不完整、信封不合法、校验和不符或版本高于本机（fail-closed）。"""


class CheckpointNotFoundError(CheckpointStoreError):
    """``get`` 的 key 不存在；**不等于**「读失败」，更不等于「没有 checkpoint」。"""


class InvalidKeyError(CheckpointStoreError):
    """key 不在白名单内（空串、含 ``/``、``..``、过长等）。"""


class UnsupportedBackendError(CheckpointStoreError):
    """``open_store`` 遇到未注册的 scheme。"""


class StoreWriteError(CheckpointStoreError):
    """``put`` / ``delete`` 的落盘失败（含被占用、磁盘满、只读挂载）。"""


def validate_key(key) -> str:
    """校验并返回 key；不合法直接抛 :class:`InvalidKeyError`（不静默改写）。"""
    text = key if isinstance(key, str) else ""
    if not _KEY_RE.match(text):
        raise InvalidKeyError(
            _tr("checkpoint.store.bad_key",
                "invalid checkpoint key {key!r}: only [A-Za-z0-9._-] allowed, "
                "first char must be alphanumeric, max 128 chars", key=key),
            key=text)
    return text


def _payload(data) -> bytes:
    """把 ``bytes`` / ``str`` 归一成非空字节；其它类型直接 TypeError。"""
    if isinstance(data, str):
        raw = data.encode("utf-8")
    elif isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
    else:
        raise TypeError(_tr(
            "checkpoint.store.bad_payload",
            "checkpoint payload must be bytes or str, got {type}",
            type=type(data).__name__))
    if not raw:
        raise CheckpointStoreError(_tr(
            "checkpoint.store.empty_payload",
            "refusing to store an empty checkpoint: an empty file would be "
            "mistaken for an existing checkpoint"))
    return raw


def _encode(key: str, raw: bytes) -> bytes:
    """payload -> 带 magic / 长度 / sha256 的信封字节。"""
    meta = {
        "schema": SCHEMA,
        "version": VERSION,
        "key": key,
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "created_at": time.time(),
    }
    line = json.dumps(meta, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return MAGIC + line + b"\n" + raw


def _corrupt(path: str, key: str, reason: str) -> None:
    """抛统一的损坏异常（消息必带路径）。

    ``reason`` 是给运维看的机器诊断（含具体读数），保持英文原样；它不当作 UI
    文案翻译，因此这里只翻译模板本身，``{reason}`` 原样透传。
    """
    raise CheckpointCorruptError(
        _tr("checkpoint.store.corrupt",
            "checkpoint is corrupt ({path}): {reason}",
            path=path, key=key, reason=reason),
        path=path, key=key)


def _parse_meta(key: str, line: bytes, path: str) -> dict:
    """解析并硬校验信封元数据；任何一项不符都抛损坏异常。"""
    try:
        meta = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        _corrupt(path, key,
                 "metadata line is not valid UTF-8 JSON: %s" % exc)
    if not isinstance(meta, dict):
        _corrupt(path, key, "metadata is not a JSON object")
    if _text(meta.get("schema")) != SCHEMA:
        _corrupt(path, key, "schema mismatch: %r (expected %r)"
                 % (meta.get("schema"), SCHEMA))
    version = meta.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        _corrupt(path, key, "bad version: %r" % (version,))
    if version > VERSION:
        _corrupt(path, key,
                 "version %r is newer than this build supports (%r); "
                 "upgrade before reading" % (version, VERSION))
    if _text(meta.get("key")) != key:
        _corrupt(path, key, "stored key %r does not match requested key %r"
                 % (meta.get("key"), key))
    size = meta.get("size")
    digest = meta.get("sha256")
    if (not isinstance(size, int) or isinstance(size, bool) or size < 0
            or not isinstance(digest, str) or len(digest) != 64):
        _corrupt(path, key, "size/sha256 fields are missing or malformed")
    return meta


def _decode(key: str, raw: bytes, path: str) -> bytes:
    """信封字节 -> payload；完整性四项（magic/元数据/长度/sha256）全过才交付。"""
    head, sep, rest = raw.partition(b"\n")
    if not sep or head + b"\n" != MAGIC:
        _corrupt(path, key,
                 "missing magic header (file was not written by this backend)")
    line, sep2, payload = rest.partition(b"\n")
    if not sep2:
        _corrupt(path, key, "truncated before the metadata line ended")
    meta = _parse_meta(key, line, path)
    if meta["size"] != len(payload):
        _corrupt(path, key,
                 "payload is %d bytes but metadata says %d (truncated?)"
                 % (len(payload), meta["size"]))
    if hashlib.sha256(payload).hexdigest() != meta["sha256"]:
        _corrupt(path, key,
                 "sha256 mismatch (payload was modified after writing)")
    return payload


def _is_busy(detail: str) -> bool:
    """写入失败是否属于「目标被占用」；只有这类失败值得退避重试。"""
    return any(marker in (detail or "") for marker in _BUSY_MARKERS)


def _replace(src: str, dst: str) -> None:
    """``os.replace`` + 占用重试；失败抛 :class:`StoreWriteError`（点名路径）。"""
    for attempt in range(1, WRITE_RETRY_ATTEMPTS + 1):
        try:
            os.replace(src, dst)
            return
        except OSError as exc:
            detail = "%s: %s" % (type(exc).__name__, exc)
            if not _is_busy(detail):
                raise StoreWriteError(_tr(
                    "checkpoint.store.write_failed",
                    "checkpoint write failed ({path}): {err}",
                    path=dst, err=detail), path=dst) from exc
            if attempt >= WRITE_RETRY_ATTEMPTS:
                raise StoreWriteError(_tr(
                    "checkpoint.store.write_busy",
                    "checkpoint write failed: file is in use ({path}); "
                    "retried {attempts} times and still could not replace it. "
                    "Underlying error: {err}",
                    path=dst, attempts=WRITE_RETRY_ATTEMPTS,
                    err=detail), path=dst) from exc
            time.sleep(WRITE_RETRY_BACKOFF_S)


class CheckpointStore(abc.ABC):
    """checkpoint 存储后端接口：**只有四个方法**，实现方不得加第五个必需方法。"""

    @abc.abstractmethod
    def put(self, key: str, data) -> str:
        """写入（覆盖）一个 checkpoint，返回落点（本地为绝对路径）。"""

    @abc.abstractmethod
    def get(self, key: str) -> bytes:
        """读出原始 payload；不存在或损坏都抛异常，**不返回 None**。"""

    @abc.abstractmethod
    def list(self) -> List[str]:
        """列出后端中现有的 key（升序）；目录不存在返回空列表。"""

    @abc.abstractmethod
    def delete(self, key: str) -> bool:
        """删除 key；删到返回 True，本来就不存在返回 False。"""


class LocalDirStore(CheckpointStore):
    """本地目录实现：一个 key 一个 ``<key>.ckpt`` 文件。"""

    def __init__(self, root):
        self.root = os.path.abspath(os.fspath(root))

    def __repr__(self) -> str:                              # pragma: no cover
        return "LocalDirStore(%r)" % self.root

    def _path(self, key: str) -> str:
        return os.path.join(self.root, key + SUFFIX)

    def put(self, key, data) -> str:
        key = validate_key(key)
        blob = _encode(key, _payload(data))
        target = self._path(key)
        tmp = ""
        try:
            os.makedirs(self.root, exist_ok=True)
            tmp = os.path.join(self.root, ".%s.%d-%s%s" % (
                key, os.getpid(), uuid.uuid4().hex[:8], TMP_SUFFIX))
            with open(tmp, "wb") as fh:
                fh.write(blob)
                fh.flush()
                os.fsync(fh.fileno())
            _replace(tmp, target)
            tmp = ""
            return target
        except CheckpointStoreError:
            raise
        except OSError as exc:
            raise StoreWriteError(_tr(
                "checkpoint.store.write_failed",
                "checkpoint write failed ({path}): {err}",
                path=target, err="%s: %s" % (type(exc).__name__, exc)),
                path=target, key=key) from exc
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def get(self, key) -> bytes:
        key = validate_key(key)
        target = self._path(key)
        try:
            with open(target, "rb") as fh:
                raw = fh.read()
        except FileNotFoundError as exc:
            raise CheckpointNotFoundError(_tr(
                "checkpoint.store.not_found",
                "checkpoint not found ({path}); this is not the same as "
                "'no checkpoint', handle it explicitly", path=target),
                path=target, key=key) from exc
        except OSError as exc:
            raise CheckpointStoreError(_tr(
                "checkpoint.store.read_failed",
                "could not read checkpoint ({path}): {err}",
                path=target, err="%s: %s" % (type(exc).__name__, exc)),
                path=target, key=key) from exc
        return _decode(key, raw, target)

    def list(self) -> List[str]:
        try:
            names = os.listdir(self.root)
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise CheckpointStoreError(_tr(
                "checkpoint.store.read_failed",
                "could not read checkpoint store data ({path}): {err}",
                path=self.root, err="%s: %s" % (type(exc).__name__, exc)),
                path=self.root) from exc
        keys = []
        for name in names:
            if not name.endswith(SUFFIX):
                continue
            key = name[:-len(SUFFIX)]
            if _KEY_RE.match(key):
                keys.append(key)
        return sorted(keys)

    def delete(self, key) -> bool:
        key = validate_key(key)
        target = self._path(key)
        try:
            os.remove(target)
            return True
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise CheckpointStoreError(_tr(
                "checkpoint.store.delete_failed",
                "could not delete checkpoint ({path}): {err}",
                path=target, err="%s: %s" % (type(exc).__name__, exc)),
                path=target, key=key) from exc


#: 已注册的 scheme -> 工厂（工厂签名 ``(location) -> CheckpointStore``）。
_BACKENDS: Dict[str, Callable[[str], CheckpointStore]] = {"file": LocalDirStore}


def register_backend(scheme, factory, *, replace: bool = False) -> None:
    """注册 ``scheme://`` 后端；重复注册默认报错，显式 ``replace=True`` 才覆盖。"""
    name = _text(scheme).strip().lower()
    if not _SCHEME_RE.match(name):
        raise UnsupportedBackendError(_tr(
            "checkpoint.store.unsupported_scheme",
            "unsupported backend scheme {scheme!r}; registered: {schemes}",
            scheme=scheme, schemes=", ".join(sorted(_BACKENDS))),
            key=name)
    if not callable(factory):
        raise TypeError(_tr(
            "checkpoint.store.bad_factory",
            "backend factory for {scheme!r} must be callable, got {type}",
            scheme=name, type=type(factory).__name__))
    if name in _BACKENDS and not replace:
        raise ValueError(_tr(
            "checkpoint.store.duplicate_scheme",
            "backend scheme {scheme!r} is already registered; pass "
            "replace=True to override", scheme=name))
    _BACKENDS[name] = factory


def _local_location(rest: str) -> str:
    """``file://`` 的 location -> 本地路径（``/E:/x`` -> ``E:/x``）。"""
    if rest.startswith("//"):
        rest = rest[2:]
    if len(rest) > 2 and rest[0] == "/" and rest[2] == ":":
        return rest[1:]
    return rest


def open_store(target) -> CheckpointStore:
    """按目标打开后端：普通路径 / ``file://`` 走本地，其余按 scheme 查工厂。"""
    text = os.fspath(target)
    if isinstance(text, bytes):
        text = text.decode("utf-8", "surrogateescape")
    scheme, sep, rest = text.partition("://")
    if not sep:
        return LocalDirStore(text)
    name = scheme.strip().lower()
    factory = _BACKENDS.get(name)
    if factory is None:
        raise UnsupportedBackendError(_tr(
            "checkpoint.store.unsupported_scheme",
            "unsupported backend scheme {scheme!r}; registered: {schemes}",
            scheme=scheme, schemes=", ".join(sorted(_BACKENDS))), key=name)
    store = factory(_local_location(rest))
    if not isinstance(store, CheckpointStore):
        raise TypeError(_tr(
            "checkpoint.store.bad_factory",
            "backend factory for {scheme!r} must return a CheckpointStore, "
            "got {type}", scheme=name, type=type(store).__name__))
    return store
