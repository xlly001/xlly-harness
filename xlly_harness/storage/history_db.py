"""会话历史的 SQLite 存储层。

[2026-10-02 新增 · 按用户要求「做数据库」]

为什么在 JSON 之外再加一层 DB：
    · JSON 是「整份覆盖写」——写一半崩了，整份历史就没了；
    · JSON 没有索引——想按时间/角色/关键词查，只能全量加载再筛；
    · 消息上千条后，每次 load 都要解析整份文本。

本层解决这三件事，但**不替代 JSON**：
    JSON 继续写（老版本、外部工具还认它），DB 是并行的一份索引化副本。
    任何一边坏了，另一边都还能把对话捞回来——这是刻意的冗余。

设计取舍（都写清楚，免得后面有人踩）：
    · 幂等写入：唯一键 (ws, sn, seq)，重复写同一批消息不会产生重复行；
    · seq 从 0 递增，代表消息在会话里的位置，用它做增量读取；
    · sqlite3 是标准库，跨平台、零依赖——不引入任何第三方包；
    · 存储层只记「消息」，不记业务状态；出问题不许抛给上层，一律吞掉。

表结构：
    messages(id INTEGER PK, ws TEXT, sn TEXT, seq INT, role TEXT,
             content TEXT, ts REAL, turn_id TEXT)
    唯一索引 (ws, sn, seq)
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from ..quiet import note as _qnote

_LOCK = threading.RLock()
_CONN = None
_CONN_PATH = None


def _db_path():
    """库文件位置：跟会话目录同级，叫 history.db。"""
    try:
        from . import sessions as _ss
        root = os.path.dirname(_ss._root())      # sessions 的上一层 = data 目录
    except Exception:
        root = os.path.join(
            os.environ.get("XLLY_DATA")
            or os.path.join(os.path.expanduser("~"), ".xlly_harness"), "")
    try:
        os.makedirs(root, exist_ok=True)
    except Exception as _e:
        _qnote(_e, "storage/history_db.py:49")
        # [2026-10-11] 建目录失败就别返回一个必然写不进去的路径：
        # 退回临时目录，DB 至少还可用（连接失败会在此处变成明确报错，
        # 而不是拖到几十行外的 sqlite3.connect 才炸出模糊异常）。
        import tempfile as _tempfile_db
        root = _tempfile_db.gettempdir()
    return os.path.join(root, "history.db")


def _conn():
    """取连接（懒建 + 缓存）。线程安全靠外层锁。"""
    global _CONN, _CONN_PATH
    p = _db_path()
    if _CONN is not None and _CONN_PATH == p:
        return _CONN
    if _CONN is not None:
        try:
            _CONN.close()
        except Exception as _e:
            _qnote(_e, "storage/history_db.py:63")
        _CONN = None
    c = sqlite3.connect(p, timeout=10, check_same_thread=False)
    # [2026-10-02 跨平台加固] WAL 在 FAT32（U 盘常见）上可能不被支持，
    # 而便携版的数据目录恰恰就在 U 盘里。所以这两条 PRAGMA 允许失败：
    # 退回默认的 DELETE 日志模式一样能用，只是并发差一点。
    # 绝不能让它们把建表流程带崩——那会让 DB 整层不可用。
    for _pragma in ("PRAGMA journal_mode=WAL",
                    "PRAGMA synchronous=NORMAL",
                    "PRAGMA busy_timeout=5000"):
        try:
            c.execute(_pragma)
        except Exception as _e:
            _qnote(_e, "storage/history_db.py:76")
    c.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            ws      TEXT NOT NULL,
            sn      TEXT NOT NULL,
            seq     INTEGER NOT NULL,
            role    TEXT NOT NULL,
            content TEXT NOT NULL,
            ts      REAL,
            turn_id TEXT
        )""")
    try:
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_msg_uniq "
                  "ON messages(ws, sn, seq)")
    except sqlite3.IntegrityError as _e:
        # [2026-10-20 修·实测] 老数据里可能有重复 (ws,sn,seq) 行：唯一索引建不起来，
        # 于**每次** save_messages 都失败（返回 -1），撤回/清空/正常落盘全被当成写失败。
        # 这里先按 rowid 保留每组最后一条，再重建索引（留审计，不静默）。
        _qnote(_e, "storage/history_db:index-dedupe")
        c.execute("DELETE FROM messages WHERE rowid NOT IN "
                  "(SELECT MAX(rowid) FROM messages GROUP BY ws, sn, seq)")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_msg_uniq "
                  "ON messages(ws, sn, seq)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_msg_time ON messages(ws, sn, ts)")
    c.commit()
    _CONN, _CONN_PATH = c, p
    return c


def close():
    """关闭并清空常驻连接（服务关停 / 测试换数据根时调用）。

    ``sqlite3`` 连接的事务上下文不会替我们关闭连接；若不在最后一个引用
    消失前显式 close，Windows 会占用 history.db，WAL 也可能无法 checkpoint。
    重复调用是安全的，close 后下一次 ``_conn()`` 会按当前路径重新建连。
    """
    global _CONN, _CONN_PATH
    with _LOCK:
        conn = _CONN
        _CONN = None
        _CONN_PATH = None
    if conn is not None:
        conn.close()


def save_messages(ws, sn, history, turn_id=""):
    """把整份 history 同步进 DB。返回写入条数。

    按 (ws, sn, seq) 去重：同一条消息重复写只会更新内容，不会多出副本。
    这样「每轮全量 save」的老调用方式不用改，代价只是写一次 upsert。

    返回语义（[2026-10-15] 明确化）：
      · >0 = 写入成功，条数就是这就是几条；
      ·  0 = 没有可写的行（history 空 / 全是 system）；
      · -1 = **写库失败**（异常被兜住并留了审计）。调用方必须区分 0 与 -1，
        否则"写失败"会被当成"没东西写"。
    """
    if not isinstance(history, (list, tuple)):
        return 0
    rows = []
    for i, m in enumerate(history):
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        if role in ("", "system"):        # 系统提示词不进库（不是对话内容）
            continue
        content = m.get("content")
        if content is None:
            content = ""
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        # [D4.5] 会话历史落库前统一脱敏：用户粘贴/模型回复/工具结果都可能
        # 夹带凭据（sk-xxx、Bearer、api_key=...），与日志同一套规则抹一遍。
        try:
            from ..logger import redact as _redact
            content = _redact(content)
        except Exception:                                      # noqa: BLE001
            # 有意 best-effort：脱敏失败时保留原文（宁可见原文，也不丢对话）
            pass
        try:
            ts = float(m.get("ts") or 0) or time.time()
        except (TypeError, ValueError):
            ts = time.time()
        rows.append((ws, sn, i, role, content, ts, turn_id or ""))
    if not rows:
        # [2026-10-20 修·undo/clear] 空 history 是**权威状态**：要把 DB 里该会话的
        # 旧行删掉，否则 load_fast 仍然读回旧消息（清空/撤回看起来没生效）。
        try:
            with _LOCK:
                c = _conn()
                c.execute("DELETE FROM messages WHERE ws=? AND sn=?", (ws, sn))
                c.commit()
        except Exception as _e:
            _qnote(_e, "storage/history_db:save_messages-clear")
            return -1
        return 0
    try:
        with _LOCK:
            c = _conn()
            c.executemany(
                "INSERT INTO messages(ws, sn, seq, role, content, ts, turn_id) "
                "VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(ws, sn, seq) DO UPDATE SET "
                "content=excluded.content, role=excluded.role, ts=excluded.ts",
                rows)
            # [2026-10-20 修·undo] 历史变短（撤回）时要删掉尾部的陈旧行，
            # 否则 DB 比 JSON 长，load_fast 会把撤掉的消息又读回来。
            c.execute("DELETE FROM messages WHERE ws=? AND sn=? AND seq>=?",
                      (ws, sn, len(rows)))
            c.commit()
        return len(rows)
    except Exception as _e:
        # [2026-10-15 修·实跑发现] 原来是裸 `except Exception: return 0` —— **全静默**：
        # 调用方（sessions.save）看到 0 也没法区分"没有可写的行"和"写库失败"，
        # 而 sessions.save 又从不看返回值 → 写库失败会被当成"历史已保存"。
        # 现在：留一条审计，并返回 **-1** 表示"写了但失败"（0 只表示没有可写的行）。
        _qnote(_e, "storage/history_db:save_messages")
        return -1


def load_messages(ws, sn, limit=None, order="asc"):
    """从 DB 读消息（dict 列表，与 JSON 结构一致，可直接喂渲染器）。

    limit 给「只看最近 N 条」用；order=desc 时先取尾部再反转，
    这样大会话取尾部不用全表扫。
    """
    try:
        with _LOCK:
            c = _conn()
            if limit and limit > 0:
                if order == "desc":
                    cur = c.execute(
                        "SELECT role, content, ts FROM messages "
                        "WHERE ws=? AND sn=? ORDER BY seq DESC LIMIT ?",
                        (ws, sn, int(limit)))
                    rows = list(cur)
                    rows.reverse()
                else:
                    rows = list(c.execute(
                        "SELECT role, content, ts FROM messages "
                        "WHERE ws=? AND sn=? ORDER BY seq ASC LIMIT ?",
                        (ws, sn, int(limit))))
            else:
                rows = list(c.execute(
                    "SELECT role, content, ts FROM messages "
                    "WHERE ws=? AND sn=? ORDER BY seq ASC", (ws, sn)))
        return [{"role": r[0], "content": r[1], "ts": r[2]} for r in rows]
    except Exception as _e:
        # [2026-10-16 修·与写路径对齐] 写入路径 save_messages 早已改成"吞掉但留痕"
        # （见它上面的注释：原来是裸 `except Exception: return 0` —— 全静默），
        # **读路径却漏了**：DB 坏掉时 load_messages 返回空列表，看起来只是
        # 「这次会话没有历史」—— 模型会据此以为对话是新的（比不报错更坏）。
        # 行为仍是吞（本模块明确"出问题不许抛给上层"），但必须留下可审计的痕迹。
        _qnote(_e, "storage/history_db:load_messages")
        return []


def count(ws=None, sn=None):
    """消息条数（可按工作区/会话过滤）。"""
    try:
        with _LOCK:
            c = _conn()
            q = "SELECT COUNT(*) FROM messages"
            args = []
            cond = []
            if ws:
                cond.append("ws=?")
                args.append(ws)
            if sn:
                cond.append("sn=?")
                args.append(sn)
            if cond:
                q += " WHERE " + " AND ".join(cond)
            return int(list(c.execute(q, args))[0][0])
    except Exception as _e:
        # 同上：失败伪装成 0 条同样会误导（"这轮没记进库"看起来像"没说过话"）
        _qnote(_e, "storage/history_db:count")
        return 0


def import_from_json(ws, sn, path):
    """把既有 JSON 会话导进 DB（迁移用）。返回导入条数。"""
    try:
        with open(path, encoding="utf-8") as f:
            h = json.load(f)
    except Exception as _e:
        # 读不出老 JSON 就说"导入了 0 条"是谎报；留痕以便排查是文件坏了还是真为空
        _qnote(_e, "storage/history_db:import_from_json")
        return 0
    return save_messages(ws, sn, h)


def import_all():
    """把现有所有 JSON 会话都导进 DB。返回 (会话数, 消息数)。

    幂等：已导入过的再导一次也不会重复（靠唯一键兜住）。
    所以可以放心在启动时调用，代价只是一次全量 upsert。
    """
    n_sess = n_msg = 0
    try:
        from . import sessions as _ss
        for ws in _ss.list_workspaces():
            try:
                names = _ss.list_sessions(ws)
            except Exception as _e_ls:
                # 某个工作区列不出来就跳过它，但不能一声不响（迁移的完整性全靠这里）
                _qnote(_e_ls, "storage/history_db:import_all:list_sessions")
                continue
            for sn in names:
                p = _ss._path(ws, sn)
                if not os.path.exists(p):
                    continue
                got = import_from_json(ws, sn, p)
                if got:
                    n_sess += 1
                    n_msg += got
    except Exception as _e:
        _qnote(_e, "storage/history_db.py:219")
    return n_sess, n_msg


def stats():
    """一句话概况，供 /resume 或自检展示。"""
    try:
        p = _db_path()
        size = os.path.getsize(p) if os.path.exists(p) else 0
        with _LOCK:
            c = _conn()
            sess = list(c.execute(
                "SELECT COUNT(DISTINCT ws || '/' || sn) FROM messages"))[0][0]
        return {"path": p, "size": size, "sessions": int(sess),
                "messages": count()}
    except Exception as e:
        return {"path": "", "size": 0, "sessions": 0, "messages": 0,
                "error": "%s: %s" % (type(e).__name__, e)}
