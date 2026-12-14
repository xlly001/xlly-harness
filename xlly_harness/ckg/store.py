# -*- coding: utf-8 -*-
"""CKG 清单（manifest）与向量作用域（scope）的读写。

两个关键决定，写在这儿免得日后被当成实现细节改掉
--------------------------------------------------
1) **索引清单落在 ROOT_DIR/ckg/<name>.json**，而不是数据库里。
   清单要能被人直接打开检查（「到底索引了哪些文件、多少块」是排障第一问），
   而且它跟着数据目录走 —— U 盘换台机器，数据目录还是那一个，清单自然还在。

2) **清单必须原子写**。FAT32 上没有硬链接、没有事务，直接 open(w) 覆写时
   一旦断电/拔盘，留下的是半截 JSON，下次建库直接解析失败，整个索引作废
   （建库是可重算的，但用户会以为「CKG 坏了」）。所以先写同目录临时文件，
   再 os.replace 覆盖 —— 同卷 rename 是 FAT32 也支持的原子操作。
   刻意不用 symlink：FAT32 不支持，而且换机器会断链。

作用域命名固定为 `ckg:<name>`：向量库是所有功能共用的，必须有前缀隔离，
否则 clear 一个 CKG 索引会误删别的功能的向量。
"""
import hashlib
import json
import os
import tempfile
import time

from .. import config
from ..storage import sqlite_conn, vector

SCHEMA = 1
SCOPE_PREFIX = "ckg:"
HASH_CHUNK = 64 * 1024          # sha1 分片大小：512KB 的文件也才 8 次读

# 索引名要变成清单文件名，所以要挡住两类东西：
#   1) 文件系统非法字符与路径分隔符 —— `../../x` 这类名字会把清单写到
#      ROOT_DIR 之外，是实打实的路径穿越；
#   2) Windows 保留设备名（CON/PRN/AUX/NUL/COM1-9/LPT1-9，**带扩展名也算**，
#      `NUL.json` 会被当成空设备，既写不进去也删不掉）。
# 刻意**只挡这两类**，不搞 ASCII 白名单：中文索引名（--name 我的项目）
# 在 FAT32/NTFS 上是合法文件名的，把它哈希成一串乱码，用户只会觉得「索引名
# 怎么变了」，白白丢掉可读性。
_BAD_CHARS = set('/\\:*?"<>|')
_RESERVED_NAMES = {"con", "prn", "aux", "nul"} \
    | {"com%d" % i for i in range(1, 10)} \
    | {"lpt%d" % i for i in range(1, 10)}


def safe_name(name):
    """把索引名消毒成安全的文件名片段（幂等）。空名字回退 "default"。"""
    raw = str(name or "").strip()
    if not raw:
        return "default"
    out = "".join("_" if (c in _BAD_CHARS or ord(c) < 32) else c for c in raw)
    out = out.strip(" .")                 # 首尾的点/空格在 Windows 上会被悄悄吃掉
    if out in ("", ".", ".."):
        out = "default"
    elif out.lower() in _RESERVED_NAMES:
        out = "_" + out
    # 极端情况：名字全是被挡掉的字符（"///"、纯 emoji）。这时它已经退化成
    # 一串下划线/空串，再叫 default 就会和真的 default 撞车（后建的索引
    # 覆盖前一个）。用内容哈希做后缀，既不撞，也仍是合法文件名。
    if not any(c.isalnum() for c in out):
        out = "n" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return out[:64]           # 长度上限：FAT32 下别把文件名撑爆


def scope_of(name):
    """索引名 -> 向量库作用域名。"""
    return SCOPE_PREFIX + safe_name(name)


def ckg_dir():
    """清单目录 `<ROOT_DIR>/ckg`（不存在则建）。"""
    d = os.path.join(config.ROOT_DIR, "ckg")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return d


def manifest_path(name):
    """清单文件绝对路径。"""
    return os.path.join(ckg_dir(), safe_name(name) + ".json")


def file_hash(path):
    """文件内容 sha1（分片读，别把大文件整个读进内存）。失败返回 ""。"""
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            while True:
                b = f.read(HASH_CHUNK)
                if not b:
                    break
                h.update(b)
    except OSError:
        return ""
    return h.hexdigest()


def new_manifest(name, root):
    """空清单骨架。schema 字段是给将来升级用的：读到时对不上就走全量重建。"""
    return {
        "schema": SCHEMA,
        "name": safe_name(name),
        "root": os.path.abspath(root) if root else "",
        "built_at": 0,
        "files": {},
    }


def load_manifest(name):
    """读清单。不存在 / 坏掉 / schema 不认 —— 一律返回空骨架（触发全量重建）。

    为什么坏清单不报错：清单是**派生数据**，丢掉只意味着下次多花点时间重建，
    而报错会让用户面对一个「永远建不了库」的状态。宁可慢，不可死。
    """
    p = manifest_path(name)
    if not os.path.isfile(p):
        return new_manifest(name, "")
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return new_manifest(name, "")
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return new_manifest(name, "")
    if not isinstance(data.get("files"), dict):
        data["files"] = {}
    data.setdefault("name", safe_name(name))
    data.setdefault("root", "")
    data.setdefault("built_at", 0)
    return data


def save_manifest(name, data):
    """原子写清单（同目录临时文件 + os.replace）。返回 True/False，不抛。"""
    p = manifest_path(name)
    d = os.path.dirname(p)
    fd = None
    tmp = None
    try:
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".ckg-", suffix=".tmp", dir=d)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            fd = None                      # fdopen 接管后不能再 close(fd)
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            try:
                os.fsync(f.fileno())       # U 盘场景：落盘后再 replace 才安全
            except OSError:
                pass
        os.replace(tmp, p)
        return True
    except OSError:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        # 临时文件没被 replace 掉就清掉，别在数据目录里留垃圾
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _conn():
    """取向量库连接（先确保表存在）。"""
    vector.init()
    return sqlite_conn.get(vector._db_path())


def count_scope(name):
    """该作用域里的向量条数（直接查 sqlite）。查不了返回 -1。"""
    try:
        with sqlite_conn.lock():
            conn = _conn()
            cur = conn.execute("SELECT COUNT(*) FROM vectors WHERE scope=?",
                               (scope_of(name),))
            row = cur.fetchone()
        return int(row[0]) if row else 0
    except Exception:                              # noqa: BLE001
        return -1


def delete_prefix(name, prefix):
    """删掉该作用域里 key 以 prefix 开头的所有向量，返回删除条数。

    为什么按前缀删：一个文件的所有块 key 都是 `<relpath>:...`，
    前缀就是文件身份。改过的文件先删旧块再写新块，否则旧块会残留成
    「幽灵命中」——检索里能搜到一个早就不存在的函数，最误导人。

    前缀里的 LIKE 通配符要转义：文件名里可能有 _ 或 %（_ 在 LIKE 里是
    「任意单字符」，会把 a_b.py 的旧块误删到 aXb.py 头上）。
    """
    esc = (prefix.replace("\\", "\\\\")
                 .replace("%", "\\%")
                 .replace("_", "\\_"))
    try:
        with sqlite_conn.lock():
            conn = _conn()
            cur = conn.execute(
                "DELETE FROM vectors WHERE scope=? AND key LIKE ? ESCAPE '\\'",
                (scope_of(name), esc + "%"))
            n = cur.rowcount
            sqlite_conn.commit(conn)
        return int(n or 0)
    except Exception:                              # noqa: BLE001
        return 0


def clear(name="default"):
    """清掉一个索引：作用域内全部向量 + 清单文件。

    这是「删派生数据」，不动任何源码，所以不需要二次确认。
    返回 {"name","vectors_removed","manifest_removed"}。
    """
    nm = safe_name(name)
    removed = 0
    try:
        with sqlite_conn.lock():
            conn = _conn()
            cur = conn.execute("DELETE FROM vectors WHERE scope=?",
                               (scope_of(nm),))
            removed = int(cur.rowcount or 0)
            sqlite_conn.commit(conn)
    except Exception:                              # noqa: BLE001
        removed = 0
    p = manifest_path(nm)
    had = os.path.isfile(p)
    if had:
        try:
            os.remove(p)
        except OSError:
            had = False
    return {"name": nm, "vectors_removed": removed, "manifest_removed": had}


def status(name="default"):
    """一个索引的现状：清单记录 vs 库里实际条数。

    两个数字**故意都给**：它们不相等就说明上次建库中途失败了
    （清单写了但向量没写完，或反过来），这是最有用的自检信号。
    """
    nm = safe_name(name)
    man = load_manifest(nm)
    files = man.get("files") or {}
    chunks = 0
    for e in files.values():
        try:
            chunks += int((e or {}).get("chunks") or 0)
        except (TypeError, ValueError):
            continue
    return {
        "name": nm,
        "enabled": bool(getattr(config, "CKG_ENABLED", False)),
        "scope": scope_of(nm),
        "manifest": os.path.isfile(manifest_path(nm)),
        "manifest_path": manifest_path(nm),
        "root": man.get("root") or "",
        "built_at": man.get("built_at") or 0,
        "files": len(files),
        "chunks": chunks,
        "vectors": count_scope(nm),
    }


def now_ts():
    """秒级时间戳（清单 built_at 用；本地时区显示交给调用方）。"""
    return int(time.time())


# 别名：任务约定里这两个 helper 叫 clear_scope / stats，而公开 API 的约定名是
# clear / status。两个名字都留着 —— 免得日后有人 import 不到就再实现一份，
# 那才是真的会分叉。
clear_scope = clear
stats = status
