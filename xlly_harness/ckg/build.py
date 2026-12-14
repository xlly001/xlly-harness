# -*- coding: utf-8 -*-
"""CKG 建库：把源码目录切成块并写入本地向量库。

「不上传源码」是怎么被保证的（这是本模块最重要的一段）
------------------------------------------------------
`storage.vector.upsert()` 内部会调 `llm.embeddings.embed()`，而 embed() 原本
的逻辑是「有 API key 就先发远端 /embeddings，失败才回退本地哈希」——
也就是说，只要用户填了 key，**源码就会被发到云端**。
所以整个建库过程被包在 `embeddings.set_local_only(True)` 里：该开关打开时
embed() 连尝试都不尝试，直接走本地哈希。结束（含异常）后在 finally 里还原
调用前的状态 —— 不能因为 CKG 把用户全局的嵌入策略改掉。

另外，这里刻意**不并发**：向量库是单个 sqlite 连接 + 一把全局锁
（storage/sqlite_conn.py），多线程只会互相等锁；而哈希嵌入是纯 CPU，
并发也快不了多少。串行 + 增量（只算改过的文件）才是真正的性能来源。
"""
import os
import time

from ..llm import embeddings
from ..storage import sqlite_conn, vector
from . import chunker, store
from ..quiet import note as _qnote


def _guard(fn):
    """progress 回调是调用方给的（CLI/TUI），它抛异常不该拖垮建库。"""
    if not fn:
        return
    try:
        fn()
    except Exception as _e:                              # noqa: BLE001
        _qnote(_e, "ckg/build.py:31")


def build(root=".", name="default", force=False, progress=None):
    """建库/增量更新索引。

    参数
    ----
    root      : 要索引的目录（相对当前工作目录即可）
    name      : 索引名，对应向量作用域 `ckg:<name>` 与清单 `<name>.json`
    force     : True 时忽略清单全量重建（改了切块规则、怀疑索引脏了时用）
    progress  : 可选回调 progress(done, total, relpath)，用来在 CLI/TUI 显示进度

    返回
    ----
    {"name","root","files_scanned","files_indexed","chunks","chunks_indexed",
     "skipped","deleted","ignored","failed","errors","elapsed_ms","ok"[,"error"]}

    `chunks` 是本次建完后清单里的**总块数**（稳定值，便于用户对账），
    `chunks_indexed` 才是这一次真正重新写入的块数。两者在首建时相同。

    本函数**永不抛异常**：CKG 是助手功能，它坏掉不能让 agent 或 CLI 崩。
    """
    t0 = time.time()
    nm = store.safe_name(name)
    root_abs = os.path.abspath(root)
    summary = {
        "name": nm, "root": root_abs,
        "files_scanned": 0, "files_indexed": 0,
        "chunks": 0, "chunks_indexed": 0,
        "skipped": 0, "deleted": 0, "ignored": 0, "failed": 0,
        "errors": [], "elapsed_ms": 0, "ok": False,
    }

    # 保存调用前的本地化状态并强制打开；finally 里还原（见模块 docstring）
    prev_local = embeddings.is_local_only()
    embeddings.set_local_only(True)
    try:
        if not os.path.isdir(root_abs):
            summary["error"] = "目录不存在或不是目录：%s" % root_abs
            return summary                          # return 也会走 finally

        man = store.load_manifest(nm)
        # 换了索引根：旧清单里的相对路径/行号全部对应不上新目录，
        # 增量比对会得出「文件全变了」的错误结论，直接全量重建最干净。
        if man.get("root") and os.path.abspath(man["root"]) != root_abs:
            force = True
        if force:
            store.clear(nm)
            man = store.new_manifest(nm, root_abs)
        old_files = man.get("files") or {}
        new_files = {}

        vector.init()                               # 确保 vectors 表存在
        paths = list(chunker.iter_files(root_abs))
        total = len(paths)
        summary["files_scanned"] = total

        for i, p in enumerate(paths, 1):
            rel = chunker.rel_posix(root_abs, p)
            if progress:
                _guard(lambda i=i, rel=rel: progress(i, total, rel))
            try:
                h = store.file_hash(p)
                if not h:
                    summary["ignored"] += 1
                    continue
                size = os.path.getsize(p)
                old = old_files.get(rel)
                if (not force) and old and old.get("hash") == h:
                    # 内容 sha1 一模一样 —— 跳过是最重要的优化：
                    # 重复建库时真正的工作量应该趋近于 0。
                    new_files[rel] = {"hash": h,
                                      "chunks": int(old.get("chunks") or 0),
                                      "size": size}
                    summary["skipped"] += 1
                    continue

                # 改过的文件：先按 key 前缀删掉旧块，再写新块（不删会留幽灵命中）。
                # [2026-11-15 提速] 每文件的「删 + 写」合成一次提交（原每条 upsert
                # 各提交一次，U 盘 3–13ms/条，崩在中途还会剩半个文件）；切块是纯
                # CPU，放事务外。崩溃取舍见 sqlite_conn.batch()。
                chunks = chunker.chunks_for_file(root_abs, p)
                with sqlite_conn.lock(), sqlite_conn.batch():
                    store.delete_prefix(nm, rel + ":")
                    for c in chunks:
                        vector.upsert(store.scope_of(nm), c["key"], c["text"])
                new_files[rel] = {"hash": h, "chunks": len(chunks), "size": size}
                summary["files_indexed"] += 1
                summary["chunks_indexed"] += len(chunks)
            except Exception as e:                  # noqa: BLE001
                # 单个文件失败（坏编码、超大 AST、磁盘抖动）不该毁掉整次建库
                summary["failed"] += 1
                if len(summary["errors"]) < 5:
                    summary["errors"].append("%s: %s: %s"
                                             % (rel, type(e).__name__, e))

        # 源文件被删了：它的块也要跟着走，否则检索会命中不存在的文件
        for rel in list(old_files.keys()):
            if rel not in new_files:
                try:
                    store.delete_prefix(nm, rel + ":")
                    summary["deleted"] += 1
                except Exception:                   # noqa: BLE001
                    summary["failed"] += 1

        man["files"] = new_files
        man["root"] = root_abs
        man["name"] = nm
        man["built_at"] = store.now_ts()
        if not store.save_manifest(nm, man):
            summary["errors"].append("清单写入失败（索引仍已写入向量库）")

        summary["chunks"] = sum(int((e or {}).get("chunks") or 0)
                                for e in new_files.values())
        summary["ok"] = True
    except Exception as e:                          # noqa: BLE001
        summary["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        # 无论成败都要还原：CKG 不该把用户全局的嵌入策略留在「仅本地」
        embeddings.set_local_only(prev_local)
        summary["elapsed_ms"] = int((time.time() - t0) * 1000)
    return summary


def summarize(summary):
    """把 build() 的返回值变成一句中文人话（工具与 CLI 共用，避免两处口径不一）。"""
    if not isinstance(summary, dict):
        return "[错误] 建库返回了意外的结果"
    if summary.get("error"):
        return "[错误] 建库失败：%s" % summary["error"]
    return ("[ok] CKG 索引 %s 建库完成：扫描 %d 个文件，"
            "本次索引 %d 个（新增写入 %d 块），跳过未变 %d 个，"
            "清理已删 %d 个，索引总块数 %d，耗时 %dms"
            % (summary.get("name"), summary.get("files_scanned", 0),
               summary.get("files_indexed", 0), summary.get("chunks_indexed", 0),
               summary.get("skipped", 0), summary.get("deleted", 0),
               summary.get("chunks", 0), summary.get("elapsed_ms", 0)))
