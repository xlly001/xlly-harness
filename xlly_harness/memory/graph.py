# -*- coding: utf-8 -*-
"""记忆关系图：从「平铺 key-value」补一层「谁和谁有关」。

为什么需要（《Agent 能力开发计划 2026-10-31》P2）
-----------------------------------------------
现有五套记忆库都是 `(key, text, ts)` 平铺：能回答「我之前说过什么」，
回答不了「上次改的那个配置跟哪个模块有关」。本模块用 sqlite 建三张表：

    entity(id, name, kind)                 文件 / 配置键 / 工具 / 设备
    relation(src, rel, dst, ts, weight)    实体间有向关系（权重随出现次数累加）
    mention(entity_id, session, turn, ts)  哪一轮提到过它（可溯源、可删）

写入只从**两类高信噪来源**抽取，避免整段日志污染记忆：
  1. 工具调用（工具名 + 参数里的文件路径/配置键）；
  2. 结论句（命中 `context.conclusion_hints()` 的行）。
普通过程日志不抽实体。

零第三方依赖；所有连接走 `storage/sqlite_conn`（WAL + 进程内锁）。
"""
from __future__ import annotations

import json
import os
import re
import time

from .. import config
from ..quiet import note as _qnote

#: 文件路径：覆盖裸文件名、相对路径、Windows 盘符路径与常见代码/文档扩展名。
_FILE_RE = re.compile(
    r"(?i)(?:[A-Za-z]:)?[A-Za-z0-9_./\\-]+\."
    r"(?:py|md|json|toml|yaml|yml|go|js|ts|tsx|vue|sh|bat|cmd|ps1|"
    r"txt|ini|cfg|log|db|sql|html|css)")
#: 配置键：小写点号键（server.port / permission.level）
_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([a-z][a-z0-9_]{2,}(?:\.[a-z][a-z0-9_]{1,}){1,4})"
    r"(?![A-Za-z0-9_])")
#: 大写配置常量（MAX_CONTEXT_CHARS），要求至少一个下划线，避免误吃普通单词
_CONST_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9]*_[A-Z0-9_]+)(?![A-Za-z0-9_])")
#: 裸 snake 配置键（max_steps / tool_timeout）：没有点号，靠下划线识别
_BARE_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9_])([a-z][a-z0-9]*_[a-z0-9_]+)(?![A-Za-z0-9_])")
#: 常见工具名会被裸键正则误吃，显式排除（工具名应由 tool_calls 记录）
_TOOL_NAME_EXCLUDE = frozenset((
    "read_file", "write_file", "edit_file", "apply_patch", "run_shell",
    "run_shell_bg", "list_dir", "grep", "glob", "web_search", "web_fetch",
    "memory_graph",
))
#: 设备名：只认带明确前缀的写法，避免把人名当设备
_DEVICE_RE = re.compile(r"(?:设备|节点)\s*[：:]\s*([A-Za-z0-9_.-]{2,32})")
_EXT_TAIL = frozenset((
    "py", "md", "json", "toml", "yaml", "yml", "go", "js", "ts", "tsx",
    "vue", "sh", "bat", "cmd", "ps1", "txt", "ini", "cfg", "log", "db",
    "sql", "html", "css",
))
#: 单轮最多记多少实体/关系，防止异常长的工具输出把库撑爆
MAX_ENTITIES_PER_TURN = 80
MAX_RELATIONS_PER_TURN = 120


def db_path() -> str:
    """关系库路径（随数据根走；测试可改 `config.ROOT_DIR` 隔离）。"""
    return os.path.join(config.ROOT_DIR, "memory_graph.db")


def _conn():
    from ..storage import sqlite_conn
    return sqlite_conn.get(db_path())


def init():
    """建表（幂等）。"""
    from ..storage import sqlite_conn
    with sqlite_conn.lock():
        c = _conn()
        c.execute("""CREATE TABLE IF NOT EXISTS entity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            created REAL NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS relation (
            src INTEGER NOT NULL,
            rel TEXT NOT NULL,
            dst INTEGER NOT NULL,
            ts REAL NOT NULL,
            weight REAL NOT NULL DEFAULT 1.0,
            PRIMARY KEY (src, rel, dst)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS mention (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_id INTEGER NOT NULL,
            session TEXT,
            turn TEXT,
            ts REAL NOT NULL
        )""")
        # 命名唯一索引：即使表是被 memory/schema.ensure() 先建出来的（没有
        # UNIQUE/PK 约束），关系写入的 ON CONFLICT 与实体去重也仍然成立。
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_entity_name ON entity(name)")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_rel_key ON relation(src, rel, dst)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_ment_entity ON mention(entity_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_ment_session ON mention(session, ts)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_rel_src ON relation(src)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_rel_dst ON relation(dst)")
        c.commit()


# ── 实体抽取（纯规则）──────────────────────────────
def _norm_file(name) -> str:
    s = str(name or "").strip().strip("`'\"()[]{}<>,;:")
    s = s.replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def _is_file_candidate(s) -> bool:
    base = s.replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in base:
        return False
    return base.rsplit(".", 1)[-1].lower() in _EXT_TAIL


def entities_from_text(text, limit=MAX_ENTITIES_PER_TURN) -> list:
    """从一段文本抽实体，返回 [(name, kind)]；不做关系。"""
    text = str(text or "")
    found = []
    for m in _FILE_RE.finditer(text):
        n = _norm_file(m.group(0))
        if n and _is_file_candidate(n):
            found.append((n, "file"))
    for m in _KEY_RE.finditer(text):
        n = m.group(1)
        if n.rsplit(".", 1)[-1].lower() not in _EXT_TAIL:
            found.append((n, "config"))
    for m in _CONST_RE.finditer(text):
        found.append((m.group(1), "config"))
    for m in _BARE_KEY_RE.finditer(text):
        n = m.group(1)
        if n not in _TOOL_NAME_EXCLUDE:
            found.append((n, "config"))
    for m in _DEVICE_RE.finditer(text):
        found.append((m.group(1), "device"))
    out, seen = [], set()
    for name, kind in found:
        key = (name, kind)
        if key in seen:
            continue
        seen.add(key)
        out.append(key)
        if len(out) >= limit:
            break
    return out


def _entities_from_value(value, limit=MAX_ENTITIES_PER_TURN) -> list:
    """递归扫工具参数里的字符串（只认文件路径/配置键）。"""
    out = []

    def walk(v):
        if len(out) >= limit:
            return
        if isinstance(v, str):
            out.extend(entities_from_text(v, limit=limit - len(out)))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)

    walk(value)
    dedup, seen = [], set()
    for item in out:
        if item in seen:
            continue
        seen.add(item)
        dedup.append(item)
    return dedup[:limit]


def _text_of(m) -> str:
    c = m.get("content") if isinstance(m, dict) else None
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(str(b.get("text", "")) for b in c if isinstance(b, dict))
    return "" if c is None else str(c)


def _conclusion_lines(text) -> list:
    """复用 agent/context 的结论词表（单一事实源），只抽命中行。"""
    hints = ("结论", "因此", "所以", "根因", "原因是", "已修复", "已解决",
             "决定", "方案是", "关键", "注意", "务必", "不要", "必须",
             "禁止", "以后", "约定")
    try:
        from ..agent.context import conclusion_hints
        hints = tuple(conclusion_hints())
    except Exception:                                        # noqa: BLE001
        pass
    return [ln.strip() for ln in str(text or "").splitlines()
            if ln.strip() and any(h in ln for h in hints)]


def _groups_from_turn(messages) -> list:
    """把一轮对话拆成若干「共现实体组」，供建关系。

    组来源只有三类：用户文本、工具调用参数、结论句。过程日志不进组。
    """
    groups = []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        text = _text_of(m)
        if role == "user" and text.strip():
            groups.append(entities_from_text(text))
        elif role in ("assistant", "tool") and text.strip():
            for line in _conclusion_lines(text):
                groups.append(entities_from_text(line))
        for tc in (m.get("tool_calls") or []):
            fn = (tc or {}).get("function") or {}
            name = str(fn.get("name") or "").strip()
            if not name:
                continue
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:                                # noqa: BLE001
                args = {}
            touched = _entities_from_value(args)
            # 工具实体与它触碰到的文件/配置建关系；同组内实体也互相关联
            groups.append([(name, "tool")] + touched)
    return [g for g in groups if g]


def _pair_relations(group) -> list:
    """组内两两建 related（只连非工具实体，工具用 uses 单独连）。"""
    plain = [(n, k) for n, k in group if k != "tool"]
    out = []
    for i in range(len(plain)):
        for j in range(i + 1, len(plain)):
            a, b = plain[i][0], plain[j][0]
            if a != b:
                out.append((a, "related", b))
    return out


def _tool_relations(group) -> list:
    tools = [n for n, k in group if k == "tool"]
    others = [n for n, k in group if k != "tool"]
    return [(t, "uses", o) for t in tools for o in others if t != o]


# ── 写入 ───────────────────────────────────────────
def _entity_id(c, name, kind, ts) -> int:
    c.execute("INSERT OR IGNORE INTO entity (name, kind, created) VALUES (?,?,?)",
              (name, kind, ts))
    cur = c.execute("SELECT id FROM entity WHERE name=?", (name,))
    row = cur.fetchone()
    if not row:
        return 0
    try:
        c.execute("UPDATE entity SET kind=? WHERE id=? AND kind!=?",
                  (kind, row[0], kind))
    except Exception as _e:                                    # noqa: BLE001
        _qnote(_e, "memory/graph:kind")
    return int(row[0])


def _add_relation(c, src, rel, dst, ts):
    c.execute("""INSERT INTO relation (src, rel, dst, ts, weight)
                 VALUES (?,?,?,?,1.0)
                 ON CONFLICT(src, rel, dst)
                 DO UPDATE SET weight=relation.weight+1.0, ts=excluded.ts""",
              (src, rel, dst, ts))


def record_messages(session, turn, messages, ts=None) -> dict:
    """把一轮对话里「工具调用 + 结论句」抽成实体/关系/mention。

    `messages` 只应包含本轮消息（调用方在 run_agent 前记录起点长度）。
    失败绝不影响主流程 —— 调用方包 try/except，本函数也内部兜底。
    """
    init()
    now = float(ts if ts is not None else time.time())
    groups = _groups_from_turn(messages or [])
    if not groups:
        return {"entities": 0, "relations": 0, "mentions": 0}
    entity_keys, relations = [], []
    for g in groups:
        for item in g:
            if item not in entity_keys:
                entity_keys.append(item)
            if len(entity_keys) >= MAX_ENTITIES_PER_TURN:
                break
        relations.extend(_tool_relations(g))
        relations.extend(_pair_relations(g))
        if len(relations) >= MAX_RELATIONS_PER_TURN:
            break
    relations = relations[:MAX_RELATIONS_PER_TURN]
    from ..storage import sqlite_conn
    with sqlite_conn.lock():
        c = _conn()
        ids, mentioned, n_rel = {}, set(), 0
        for name, kind in entity_keys[:MAX_ENTITIES_PER_TURN]:
            eid = _entity_id(c, name, kind, now)
            if not eid:
                continue
            ids[name] = eid
            if eid not in mentioned:
                c.execute("INSERT INTO mention (entity_id, session, turn, ts) "
                          "VALUES (?,?,?,?)", (eid, str(session or ""),
                                               str(turn or ""), now))
                mentioned.add(eid)
        for a, rel, b in relations:
            if a in ids and b in ids:
                _add_relation(c, ids[a], rel, ids[b], now)
                n_rel += 1
        c.commit()
    return {"entities": len(ids), "relations": n_rel,
            "mentions": len(mentioned)}


# ── 读取（只读）──────────────────────────────────
def _mention_stats(c, eid):
    cur = c.execute("SELECT COUNT(*), MAX(ts) FROM mention WHERE entity_id=?",
                    (eid,))
    row = cur.fetchone() or (0, None)
    return int(row[0] or 0), row[1]


def _seed_ids(c, query):
    names = [n for n, _ in entities_from_text(query)]
    ids = set()
    for n in names:
        cur = c.execute("SELECT id FROM entity WHERE name=?", (n,))
        row = cur.fetchone()
        if row:
            ids.add(int(row[0]))
    q = str(query or "").strip()
    if q and len(q) <= 40:
        cur = c.execute("SELECT id FROM entity WHERE name LIKE ? LIMIT 20",
                        ("%" + q + "%",))
        ids.update(int(x[0]) for x in cur.fetchall())
    return ids


def recall(query, session=None, limit=20) -> list:
    """先按实体名/子串找种子，再 1-hop 展开；返回可直接给模型看的字典列表。"""
    init()
    limit = max(1, int(limit or 20))
    from ..storage import sqlite_conn
    with sqlite_conn.lock():
        c = _conn()
        seeds = _seed_ids(c, query)
        if not seeds:
            return []
        rows = {}
        for eid in seeds:
            cur = c.execute("SELECT id, name, kind FROM entity WHERE id=?", (eid,))
            r = cur.fetchone()
            if r:
                rows[int(r[0])] = {"id": int(r[0]), "name": r[1], "kind": r[2],
                                   "depth": 0, "via": ""}
        for eid in list(seeds):
            cur = c.execute(
                "SELECT src, rel, dst FROM relation WHERE src=? OR dst=?",
                (eid, eid))
            for src, rel, dst in cur.fetchall():
                other = dst if int(src) == int(eid) else src
                if int(other) in rows:
                    continue
                cur2 = c.execute("SELECT id, name, kind FROM entity WHERE id=?",
                                 (int(other),))
                r2 = cur2.fetchone()
                if r2:
                    rows[int(r2[0])] = {
                        "id": int(r2[0]), "name": r2[1], "kind": r2[2],
                        "depth": 1, "via": rows[int(eid)]["name"], "rel": rel}
        out = []
        for info in rows.values():
            n, last = _mention_stats(c, info["id"])
            info["mentions"] = n
            info["last_ts"] = last
            out.append(info)
    out.sort(key=lambda x: (x["depth"], -x["mentions"], x["name"]))
    return out[:limit]


def snapshot(limit=200) -> dict:
    """只读快照：实体 + 关系（名字而不是 id，便于三界面直接展示）。"""
    init()
    limit = max(1, int(limit or 200))
    from ..storage import sqlite_conn
    with sqlite_conn.lock():
        c = _conn()
        cur = c.execute("SELECT id, name, kind, created FROM entity "
                        "ORDER BY id DESC LIMIT ?", (limit,))
        ents = [{"id": r[0], "name": r[1], "kind": r[2], "created": r[3]}
                for r in cur.fetchall()]
        by_id = {e["id"]: e["name"] for e in ents}
        cur = c.execute("SELECT src, rel, dst, weight, ts FROM relation "
                        "ORDER BY weight DESC LIMIT ?", (limit,))
        rels = []
        for src, rel, dst, weight, ts in cur.fetchall():
            if int(src) not in by_id or int(dst) not in by_id:
                continue
            rels.append({"src": by_id[int(src)], "rel": rel,
                         "dst": by_id[int(dst)], "weight": weight, "ts": ts})
        for e in ents:
            n, last = _mention_stats(c, e["id"])
            e["mentions"] = n
            e["last_ts"] = last
    return {"entities": ents, "relations": rels}


def stats() -> dict:
    """行数统计（只读，供体检/接口用）。"""
    init()
    from ..storage import sqlite_conn
    with sqlite_conn.lock():
        c = _conn()
        out = {}
        for name in ("entity", "relation", "mention"):
            cur = c.execute("SELECT COUNT(*) FROM %s" % name)
            out[name] = int((cur.fetchone() or [0])[0] or 0)
    return out


def delete_entity(name) -> bool:
    """按名字删实体及其关系/提及（mention 溯源可删）。"""
    init()
    from ..storage import sqlite_conn
    with sqlite_conn.lock():
        c = _conn()
        cur = c.execute("SELECT id FROM entity WHERE name=?", (str(name),))
        row = cur.fetchone()
        if not row:
            return False
        eid = int(row[0])
        c.execute("DELETE FROM mention WHERE entity_id=?", (eid,))
        c.execute("DELETE FROM relation WHERE src=? OR dst=?", (eid, eid))
        c.execute("DELETE FROM entity WHERE id=?", (eid,))
        c.commit()
    return True
