"""文档 RAG：把本地文档分块、嵌入、存库，支持语义检索。"""
import os
import sqlite3
import hashlib
import struct
import json
from datetime import datetime
from .. import config
from ..storage import sqlite_conn


def _db():
    return os.path.join(config.ROOT_DIR, "rag.db")


def init():
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        conn.execute("""CREATE TABLE IF NOT EXISTS chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_path TEXT,
            chunk_idx INTEGER,
            text TEXT,
            vec BLOB,
            created TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS docs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE,
            size INTEGER,
            chunks INTEGER,
            indexed TEXT
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_doc ON chunks(doc_path)")
        conn.commit()


def _pack(vec):
    return struct.pack(f"{len(vec)}f", *vec)


def _unpack(blob):
    n = len(blob) // 4
    return list(struct.unpack(f"{n}f", blob))


def _read_text(path, max_bytes=200000):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read(max_bytes)
    except Exception:
        return None


def _chunk(text, size=800, overlap=100):
    """按字符切块，重叠 100 字符保上下文。"""
    chunks = []
    i = 0
    n = len(text)
    while i < n:
        chunks.append(text[i:i+size])
        if i + size >= n:
            break
        i += size - overlap
    return [c for c in chunks if c.strip()]


def index_file(path, force=False):
    """索引单个文件。返回 (成功, 消息)。"""
    path = os.path.expanduser(path)
    if not os.path.isfile(path):
        return False, f"不是文件：{path}"

    size = os.path.getsize(path)
    ext = os.path.splitext(path)[1].lower()
    if ext not in ("", ".txt", ".md", ".py", ".js", ".json",
                   ".html", ".css", ".sh", ".yaml", ".yml",
                   ".toml", ".ini", ".conf", ".log", ".csv"):
        return False, f"暂不支持的类型：{ext}"

    # [2026-10-05 性能修复] 原来每次索引都 connect+close（Windows 上约 6ms/次），
    # 且三处早退里各写一次 close（漏一处就成连接泄漏）。改常驻连接 + 锁：
    # 早退直接 return，连接由 sqlite_conn 统一持有。
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        if not force:
            cur = conn.execute("SELECT size FROM docs WHERE path=?", (path,))
            row = cur.fetchone()
            if row and row[0] == size:
                return True, f"未变化，跳过：{path}"

        text = _read_text(path)
        if not text:
            return False, f"读不出内容：{path}"

        chunks = _chunk(text)
        if not chunks:
            return False, f"空文件：{path}"

        from ..llm.embeddings import embed
        conn.execute("DELETE FROM chunks WHERE doc_path=?", (path,))
        for i, c in enumerate(chunks):
            try:
                v = embed(c)
            except Exception as e:
                # [2026-10-13 修·审计发现] 这里原来直接 `return False` —— 但上面那条
                # DELETE 已经在**同一个事务**里执行了，既没 commit 也没 rollback，
                # 于是"旧块已删、新块没写"的半索引状态会跟着后续任意一次 commit
                # 落盘（该文档从此检索不到，而 docs 表还写着它已索引）。
                # 现在显式回滚，保证要么整份更新、要么原样不动。
                try:
                    conn.rollback()
                except Exception as _e_rb:
                    from ..quiet import note as _qnote
                    _qnote(_e_rb, "memory/rag:rollback")
                return False, f"嵌入失败（已回滚，索引未变）：{e}"
            conn.execute(
                "INSERT INTO chunks (doc_path, chunk_idx, text, vec, created) "
                "VALUES (?,?,?,?,?)",
                (path, i, c, _pack(v), datetime.now().isoformat()))
        conn.execute(
            "INSERT OR REPLACE INTO docs (path, size, chunks, indexed) "
            "VALUES (?,?,?,?)",
            (path, size, len(chunks), datetime.now().isoformat()))
        conn.commit()
    return True, f"已索引 {path}（{len(chunks)} 块）"


def index_dir(dir_path, pattern="*.md", recursive=True, limit=50):
    """批量索引目录里的文件。"""
    import glob
    dir_path = os.path.expanduser(dir_path)
    if not os.path.isdir(dir_path):
        return 0, 0, f"不是目录：{dir_path}"
    matches = []
    if recursive:
        matches = glob.glob(os.path.join(dir_path, "**", pattern), recursive=True)
    else:
        matches = glob.glob(os.path.join(dir_path, pattern))
    ok = 0
    skip = 0
    for m in matches[:limit]:
        success, _ = index_file(m)
        if success:
            ok += 1
        else:
            skip += 1
    return ok, skip, f"索引完成：{ok} 成功 / {skip} 跳过（共 {len(matches)} 匹配）"


def search(query, top_k=5, min_score=0.2, rerank=True):
    """语义搜索。

    [2026-10-31 P2] 增加重排：余弦召回先过 `min_score`，再用 `knowledge.rerank`
    综合 BM25 / 时间衰减 / 来源权重排序。返回元组形状不变
    `(score, doc_path, chunk_idx, text)`，`score` 现在是重排分（0~1）。
    需要旧的纯余弦口径时传 `rerank=False`。
    """
    from ..llm.embeddings import embed, cosine
    qtext = str(query or "")
    qv = embed(qtext)
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        cur = conn.execute(
            "SELECT doc_path, chunk_idx, text, vec, created FROM chunks")
        rows = cur.fetchall()
    scored = []
    for path, idx, text, blob, created in rows:
        v = _unpack(blob)
        s = cosine(qv, v)
        if s >= min_score:
            scored.append({"path": path, "idx": idx, "text": text,
                           "score": s, "source": path, "ts": created})
    if not scored:
        return []
    if rerank:
        try:
            from ..knowledge.rerank import rerank as _rerank
            ranked = _rerank(qtext, scored, top_k=top_k)
            return [(c["rerank_score"], c["path"], c["idx"], c["text"])
                    for c in ranked]
        except Exception as _e:                              # noqa: BLE001
            from ..quiet import note as _qnote
            _qnote(_e, "memory/rag:rerank")
    scored.sort(key=lambda x: -x["score"])
    return [(c["score"], c["path"], c["idx"], c["text"])
            for c in scored[:top_k]]


def list_docs():
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        cur = conn.execute(
            "SELECT path, size, chunks, indexed FROM docs ORDER BY indexed DESC")
        rows = cur.fetchall()
    return rows


def remove_doc(path):
    path = os.path.expanduser(path)
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        conn.execute("DELETE FROM chunks WHERE doc_path=?", (path,))
        conn.execute("DELETE FROM docs WHERE path=?", (path,))
        n = conn.total_changes
        conn.commit()
    return n


def clear_all():
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        conn.execute("DELETE FROM chunks")
        conn.execute("DELETE FROM docs")
        conn.commit()
