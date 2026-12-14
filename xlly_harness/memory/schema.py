"""统一的数据结构目录：一份可执行的 schema 事实来源。

为什么需要这个模块
------------------
记忆与存储在 XLLY 里被拆成了 9 个 sqlite 库，每个模块自己写
`CREATE TABLE IF NOT EXISTS ...`，散落在：

    storage/history_db.py    history.db    → messages
    storage/memory.py        memory.db     → memories
    storage/vector.py        vectors.db    → vectors
    events/db.py             events.db     → events
    memory/layers.py         memory.db     → memories（分层记忆复用同一张表，靠 scope 区分）
    memory/episodic.py       episodic.db   → episodes
    memory/longterm.py       longterm.db   → entries
    memory/rag.py            rag.db        → chunks / docs
    memory/user_model/store.py  user_model.db → profile / preferences / context_snap / corrections
    memory/graph.py         memory_graph.db → entity / relation / mention

后果有三个，都是实测踩到的：

1. **没人能一眼看全**：想知道「存的到底是什么结构」得翻 6 个文件；
2. **漂移没人发现**：库里的表跟代码里写的对不上（老版本建的表缺列）时静默继续跑，
   直到某次读写报错才暴露；
3. **孤儿表堆积**：双向同步会留下 `xxx__merge_conflict` 表，删库/改表时没人管，
   实测历史库里堆了 5000+ 行没人处理。

本模块的定位：**只描述、只体检，不改变任何现有行为**。
- 现有模块的 `init()` 保持原样，继续用它们自己的建表语句（默认行为逐字节不变）；
- `check()` 只读，报告「声明的 vs 实际的」差异；
- `ensure()` 只在显式调用时补建**缺失**的表与索引，绝不 DROP、绝不改列。

用法::

    from ..memory import schema
    schema.check()                      # dict 报告
    schema.format_report(schema.check())  # 人看的文本
    schema.ensure()                     # 补齐缺失（幂等）

命令行（只读体检）::

    python -m xlly_harness.memory.schema --check
    python -m xlly_harness.memory.schema --check --json
"""
from __future__ import annotations

import os
import sqlite3

from .. import config

# 目录结构版本：改了 CATALOG 就 +1，便于以后写迁移时判断起点。
# [2026-10-31 P2] 1 -> 2：新增 memory_graph.db（3 表），库数 8 -> 9、表数 12 -> 15。
# [2026-10-31 P3] 2 -> 3：longterm.entries / episodes 补 workspace/session 两列
#（记忆库 ⊃ 工作区库 ⊃ 会话库的层级落在数据里，AI 能定向取，不再靠 scope 猜）。
SCHEMA_VERSION = 3

# 双向同步冲突表的后缀（xlly_sqlite_merge.py 造的）。这些表不属于任何业务结构。
CONFLICT_SUFFIX = "__merge_conflict"


def _col(name, type_, note=""):
    return {"name": name, "type": type_, "note": note}


# ---------------------------------------------------------------------------
# 目录：库 -> 表 -> 列/索引
# 列的 type 用 sqlite 的亲和类型大写写法，与实际建表语句保持一致（便于比对）。
# ---------------------------------------------------------------------------
CATALOG = {
    "history.db": {
        "purpose": "会话消息流水：按 (工作区, 会话, 序号) 存每一条消息",
        "owner": "storage/history_db.py",
        "tables": {
            "messages": {
                "purpose": "一条消息一行；撤回靠删行，历史靠读这个表",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("ws", "TEXT", "工作区名"),
                    _col("sn", "TEXT", "会话名"),
                    _col("seq", "INTEGER", "会话内递增序号"),
                    _col("role", "TEXT", "user / assistant / tool / system"),
                    _col("content", "TEXT", "正文"),
                    _col("ts", "REAL", "时间戳（秒）"),
                    _col("turn_id", "TEXT", "同一轮的标识，用来把一轮里的多条消息串起来"),
                ],
                "indexes": [
                    {"name": "idx_msg_uniq", "unique": True, "columns": ["ws", "sn", "seq"]},
                    {"name": "idx_msg_time", "unique": False, "columns": ["ws", "sn", "ts"]},
                ],
            },
        },
    },
    "events.db": {
        "purpose": "事件流：所有自检、定时、系统动作留痕（只增不改，可按 kind 订阅）",
        "owner": "events/db.py",
        "tables": {
            "events": {
                "purpose": "一条事件一行，data 是 JSON 字符串",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("kind", "TEXT", "事件类型，订阅时按它匹配"),
                    _col("source", "TEXT", "来源模块"),
                    _col("data", "TEXT", "JSON 负载"),
                    _col("ts", "TEXT", "ISO 时间"),
                ],
                "indexes": [
                    {"name": "idx_kind", "unique": False, "columns": ["kind"]},
                    {"name": "idx_ts", "unique": False, "columns": ["ts"]},
                ],
            },
        },
    },
    "memory.db": {
        "purpose": "键值型记忆：四层作用域（user / project / workspace / session）靠 scope 区分",
        "owner": "storage/memory.py + memory/layers.py",
        "tables": {
            "memories": {
                "purpose": "键值对，同 scope 下 key 唯一（写入是 DELETE + INSERT，不是 UPDATE）",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("scope", "TEXT", "作用域：user / project:<名> / workspace:<名> / session:<名>"),
                    _col("key", "TEXT", "记忆键"),
                    _col("value", "TEXT", "记忆值（纯文本，长内容会被 prompt_block 截断）"),
                    _col("created_at", "TEXT", "ISO 时间"),
                ],
                "indexes": [],
            },
        },
    },
    "episodic.db": {
        "purpose": "情节记忆：带重要性权重与时间衰减，久不用的自动淡出",
        "owner": "memory/episodic.py",
        "tables": {
            "episodes": {
                "purpose": "一件事一行，检索分 = importance + 访问加分 - 时间衰减",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("scope", "TEXT", "作用域，默认 global"),
                    _col("summary", "TEXT", "一句话摘要"),
                    _col("detail", "TEXT", "详情"),
                    _col("importance", "REAL", "初始重要性 0.0~1.0"),
                    _col("accesses", "INTEGER", "被召回次数"),
                    _col("created", "TEXT", "创建时间 ISO"),
                    _col("last_access", "TEXT", "最近召回时间 ISO"),
                    _col("workspace", "TEXT", "所属工作区（NULL=全局）"),
                    _col("session", "TEXT", "所属会话（NULL=跨会话）"),
                ],
                "indexes": [
                    {"name": "idx_scope", "unique": False, "columns": ["scope"]},
                    {"name": "idx_ep_ws", "unique": False, "columns": ["workspace"]},
                    {"name": "idx_ep_sn", "unique": False, "columns": ["session"]},
                ],
            },
        },
    },
    "longterm.db": {
        "purpose": "长期事实记忆：按相关度（BM25 风格词频打分）+ 时间衰减注入上下文",
        "owner": "memory/longterm.py",
        "tables": {
            "entries": {
                "purpose": "一条事实一行；(scope, text) 唯一，重复写会被去重索引挡住",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("scope", "TEXT", "作用域"),
                    _col("kind", "TEXT", "类别：fact / pref / event ..."),
                    _col("text", "TEXT", "记忆正文"),
                    _col("tags", "TEXT", "逗号分隔标签"),
                    _col("ts", "REAL", "写入时间戳（秒）"),
                    _col("accesses", "INTEGER", "被召回次数"),
                    _col("last_access", "REAL", "最近召回时间戳（秒）"),
                    _col("weight", "REAL", "权重，默认 1.0"),
                    _col("workspace", "TEXT", "所属工作区（NULL=该层全局事实）"),
                    _col("session", "TEXT", "所属会话（NULL=跨会话）"),
                ],
                "indexes": [
                    {"name": "idx_entries_scope", "unique": False, "columns": ["scope"]},
                    {"name": "idx_entries_ts", "unique": False, "columns": ["ts"]},
                    {"name": "idx_entries_ws", "unique": False, "columns": ["workspace"]},
                    {"name": "idx_entries_sn", "unique": False, "columns": ["session"]},
                    {"name": "idx_entries_dedupe", "unique": True, "columns": ["scope", "text"]},
                ],
            },
        },
    },
    "vectors.db": {
        "purpose": "文本向量库：(scope, key) 唯一，写入先删后插（upsert 语义）",
        "owner": "storage/vector.py",
        "tables": {
            "vectors": {
                "purpose": "一行一个向量；vec 是 float32 打包的 BLOB（struct '<Nf'）",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("scope", "TEXT", "作用域"),
                    _col("key", "TEXT", "业务键"),
                    _col("text", "TEXT", "被向量化的原文"),
                    _col("vec", "BLOB", "float32 向量"),
                    _col("created_at", "TEXT", "写入时间"),
                ],
                "indexes": [
                    {"name": "idx_scope", "unique": False, "columns": ["scope"]},
                ],
            },
        },
    },
    "rag.db": {
        "purpose": "知识库：文档分块 + 向量，按语义检索（索引全本地做，不上传）",
        "owner": "memory/rag.py",
        "tables": {
            "docs": {
                "purpose": "一篇文档一行，path 唯一",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("path", "TEXT", "文档绝对路径"),
                    _col("size", "INTEGER", "字节数"),
                    _col("chunks", "INTEGER", "分块数"),
                    _col("indexed", "TEXT", "索引时间 ISO"),
                ],
                "indexes": [],
            },
            "chunks": {
                "purpose": "切块后的正文 + 向量，一篇文档多行",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("doc_path", "TEXT", "所属文档路径"),
                    _col("chunk_idx", "INTEGER", "块序号"),
                    _col("text", "TEXT", "块正文"),
                    _col("vec", "BLOB", "float32 向量"),
                    _col("created", "TEXT", "写入时间"),
                ],
                "indexes": [
                    {"name": "idx_doc", "unique": False, "columns": ["doc_path"]},
                ],
            },
        },
    },
    "user_model.db": {
        "purpose": "用户模型：画像 / 偏好 / 纠正 / 近期上下文快照，用来「更懂主人」",
        "owner": "memory/user_model/store.py",
        "tables": {
            "profile": {
                "purpose": "画像键值：(key) 主键，带置信度与命中次数",
                "columns": [
                    _col("key", "TEXT", "画像键，如 lang.zh / stack.python"),
                    _col("value", "TEXT", "值"),
                    _col("confidence", "REAL", "置信度 0~1"),
                    _col("hits", "INTEGER", "累计命中次数"),
                    _col("updated", "REAL", "更新时间戳"),
                ],
                "indexes": [],
            },
            "preferences": {
                "purpose": "偏好三元组：域 + 键 + 值，带权重",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("domain", "TEXT", "域：style / naming / output ..."),
                    _col("pref_key", "TEXT", "偏好键，如 length"),
                    _col("pref_value", "TEXT", "偏好值，如 verbose"),
                    _col("evidence", "TEXT", "证据原文"),
                    _col("weight", "REAL", "权重，越高越可信"),
                    _col("updated", "REAL", "更新时间戳"),
                ],
                "indexes": [],
            },
            "context_snap": {
                "purpose": "近期上下文快照：会话 / 任务 / 情绪 / 工具栈",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("session", "TEXT", "会话名"),
                    _col("ts", "REAL", "时间戳"),
                    _col("task", "TEXT", "当前任务"),
                    _col("mood", "TEXT", "情绪标签"),
                    _col("stack", "TEXT", "技术栈 JSON"),
                    _col("recent_tools", "TEXT", "最近工具 JSON"),
                ],
                "indexes": [],
            },
            "corrections": {
                "purpose": "历史纠正：错→对，用来避免重复犯错（会注入上下文）",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("ts", "REAL", "时间戳"),
                    _col("wrong", "TEXT", "错误做法"),
                    _col("right", "TEXT", "正确做法"),
                    _col("domain", "TEXT", "领域"),
                    _col("hits", "INTEGER", "被引用次数"),
                ],
                "indexes": [],
            },
        },
    },
    # [2026-10-31 P2] 关系图库：实体/关系/提及；由 memory/graph.py 维护。
    "memory_graph.db": {
        "purpose": "记忆关系图：实体、关系、提及；支持 1-hop 召回与只读接口",
        "owner": "memory/graph.py",
        "tables": {
            "entity": {
                "purpose": "实体：文件 / 配置键 / 工具 / 设备",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("name", "TEXT", "实体名（文件路径已归一为 /）"),
                    _col("kind", "TEXT", "file / config / tool / device"),
                    _col("created", "REAL", "首次出现时间戳"),
                ],
                "indexes": [
                    {"name": "idx_entity_name", "unique": True,
                     "columns": ["name"]},
                ],
            },
            "relation": {
                "purpose": "实体间有向关系，weight 随重复出现累加",
                "columns": [
                    _col("src", "INTEGER", "起点实体 id"),
                    _col("rel", "TEXT", "关系名：related / uses"),
                    _col("dst", "INTEGER", "终点实体 id"),
                    _col("ts", "REAL", "最近一次出现时间戳"),
                    _col("weight", "REAL", "权重（累加）"),
                ],
                "indexes": [
                    {"name": "idx_rel_src", "unique": False, "columns": ["src"]},
                    {"name": "idx_rel_dst", "unique": False, "columns": ["dst"]},
                    {"name": "idx_rel_key", "unique": True,
                     "columns": ["src", "rel", "dst"]},
                ],
            },
            "mention": {
                "purpose": "哪一轮提到过某实体（可溯源、可按实体删除）",
                "columns": [
                    _col("id", "INTEGER", "主键"),
                    _col("entity_id", "INTEGER", "实体 id"),
                    _col("session", "TEXT", "会话名"),
                    _col("turn", "TEXT", "回合标识"),
                    _col("ts", "REAL", "时间戳"),
                ],
                "indexes": [
                    {"name": "idx_ment_entity", "unique": False,
                     "columns": ["entity_id"]},
                    {"name": "idx_ment_session", "unique": False,
                     "columns": ["session", "ts"]},
                ],
            },
        },
    },
}


# ---------------------------------------------------------------------------
# 路径与只读连接
# ---------------------------------------------------------------------------
def db_path(name):
    """某个库的绝对路径（基于数据根 config.ROOT_DIR）。"""
    return os.path.join(config.ROOT_DIR, name)


def _ro_connect(path):
    """只读连接：体检绝不能因为「顺手建了个空库」而污染数据目录。"""
    uri = "file:%s?mode=ro" % path.replace("\\", "/")
    return sqlite3.connect(uri, uri=True, timeout=5)


def _actual_tables(conn):
    return {r[0] for r in conn.execute(
        "select name from sqlite_master where type='table'")}


def _actual_columns(conn, table):
    return {r[1] for r in conn.execute('PRAGMA table_info("%s")' % table)}


def _actual_indexes(conn):
    out = {}
    for name, tbl, unique in conn.execute(
            "select name, tbl_name, \"unique\" from sqlite_master where type='index'"):
        out[name] = {"table": tbl, "unique": bool(unique)}
    return out


def _rowcount(conn, table):
    return conn.execute('select count(*) from "%s"' % table).fetchone()[0]


# ---------------------------------------------------------------------------
# 体检
# ---------------------------------------------------------------------------
def check(only=None):
    """只读体检：声明结构 vs 实际结构。

    返回 dict::

        {
          "schema_version": 1,
          "data_root": "...",
          "dbs": {
            "history.db": {
              "exists": True,
              "ok": True,
              "problems": [...],       # 缺表 / 缺列 / 缺索引 / 冲突表堆积 / 空库
              "tables": {"messages": {"rows": 12737, "missing_columns": []}},
              "conflict_tables": {"messages__merge_conflict": 5162},
            }, ...
          },
          "problems_total": 3,
        }
    """
    names = [n for n in CATALOG if only is None or n in only]
    report = {"schema_version": SCHEMA_VERSION, "data_root": config.ROOT_DIR,
              "dbs": {}, "problems_total": 0}

    for name in names:
        spec = CATALOG[name]
        path = db_path(name)
        info = {"exists": os.path.exists(path), "ok": True,
                "problems": [], "tables": {}, "conflict_tables": {}}

        if not info["exists"]:
            info["ok"] = False
            info["problems"].append("库文件不存在（尚未初始化）：%s" % name)
            report["dbs"][name] = info
            report["problems_total"] += 1
            continue

        try:
            conn = _ro_connect(path)
        except Exception as e:  # noqa: BLE001 —— 打不开就如实报，不假装正常
            info["ok"] = False
            info["problems"].append("打不开：%s" % e)
            report["dbs"][name] = info
            report["problems_total"] += 1
            continue

        try:
            actual = _actual_tables(conn)
            idx = _actual_indexes(conn)

            # 1) 缺表
            for tname, tspec in spec["tables"].items():
                if tname not in actual:
                    info["problems"].append("缺表：%s" % tname)
                    info["tables"][tname] = {"rows": None, "missing_columns": []}
                    continue

                # 2) 缺列（老版本建的表漂移）
                have = _actual_columns(conn, tname)
                miss = [c["name"] for c in tspec["columns"] if c["name"] not in have]
                try:
                    rows = _rowcount(conn, tname)
                except Exception as e:  # noqa: BLE001
                    rows = None
                    info["problems"].append("读不了行数：%s（%s）" % (tname, e))
                info["tables"][tname] = {"rows": rows, "missing_columns": miss}
                if miss:
                    info["problems"].append("缺列：%s 少 %s" % (tname, ", ".join(miss)))

                # 3) 缺索引
                for ispec in tspec["indexes"]:
                    if ispec["name"] not in idx:
                        info["problems"].append(
                            "缺索引：%s（%s）" % (ispec["name"], tname))

            # 4) 冲突表（同步残留），按表名归并计数
            for t in sorted(actual):
                if t.endswith(CONFLICT_SUFFIX):
                    try:
                        info["conflict_tables"][t] = _rowcount(conn, t)
                    except Exception:  # noqa: BLE001
                        info["conflict_tables"][t] = None

            # 5) 未声明的其它表（可能是新加的，也可能是不该存在的）
            declared = set(spec["tables"])
            extra = sorted(t for t in actual
                           if t not in declared and not t.endswith(CONFLICT_SUFFIX)
                           and not t.startswith("sqlite_"))
            if extra:
                info["extra_tables"] = extra
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

        if info["problems"]:
            info["ok"] = False
            report["problems_total"] += len(info["problems"])
        report["dbs"][name] = info

    return report


def format_report(report):
    """把 check() 的结果排成人能读的文本（CLI 与自检报告共用）。"""
    lines = ["数据结构体检  schema v%s   数据根：%s"
             % (report.get("schema_version"), report.get("data_root")),
             ""]
    for name, info in report.get("dbs", {}).items():
        spec = CATALOG.get(name, {})
        mark = "ok" if info.get("ok") else "!!"
        lines.append("[%s] %s —— %s" % (mark, name, spec.get("purpose", "")))
        if not info.get("exists"):
            lines.append("     库不存在（还没初始化过）")
            continue
        for tname, tinfo in info.get("tables", {}).items():
            rows = tinfo.get("rows")
            rows_txt = "?" if rows is None else str(rows)
            line = "     %-16s %8s 行" % (tname, rows_txt)
            if tinfo.get("missing_columns"):
                line += "   缺列：" + ",".join(tinfo["missing_columns"])
            lines.append(line)
        for t, n in (info.get("conflict_tables") or {}).items():
            lines.append("     %-16s %8s 行  <- 同步冲突残留" % (t, "?" if n is None else n))
        for tbl in info.get("extra_tables") or []:
            lines.append("     %-16s 未在目录中声明" % tbl)
        for p in info.get("problems", []):
            lines.append("     !! %s" % p)
        lines.append("")
    total = report.get("problems_total", 0)
    lines.append("问题合计：%d" % total)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 补建（只在显式调用时执行；只补缺，不删不改）
# ---------------------------------------------------------------------------
def _create_sql(dbname, tname):
    """由目录反推 CREATE TABLE 语句。

    只用亲和类型 + 主键的通用写法：目录里的列顺序与真实建表顺序一致，
    所以补出来的表结构等价于各模块原本的建表语句（不保证字符串逐字相同）。
    """
    cols = CATALOG[dbname]["tables"][tname]["columns"]
    parts = []
    for c in cols:
        if c["name"] == "id":
            parts.append("id INTEGER PRIMARY KEY AUTOINCREMENT")
        else:
            parts.append("%s %s" % (c["name"], c["type"]))
    return 'CREATE TABLE IF NOT EXISTS "%s" (%s)' % (tname, ", ".join(parts))


def ensure(only=None, dry_run=False):
    """补齐缺失的表与索引（幂等）。

    **不删表、不改列、不碰冲突表** —— 列漂移只报告，由人决定怎么迁移。
    返回 [(db, 动作)] 列表。
    """
    done = []
    for name, spec in CATALOG.items():
        if only is not None and name not in only:
            continue
        path = db_path(name)
        if not os.path.exists(path) and dry_run:
            done.append((name, "将创建库文件"))
            continue
        if dry_run:
            continue
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        try:
            actual = _actual_tables(conn)
            idx = _actual_indexes(conn)
            for tname, tspec in spec["tables"].items():
                if tname not in actual:
                    conn.execute(_create_sql(name, tname))
                    done.append((name, "建表 %s" % tname))
                for ispec in tspec["indexes"]:
                    if ispec["name"] in idx:
                        continue
                    sql = "CREATE %sINDEX IF NOT EXISTS %s ON %s(%s)" % (
                        "UNIQUE " if ispec["unique"] else "",
                        ispec["name"], tname, ", ".join(ispec["columns"]))
                    try:
                        conn.execute(sql)
                        done.append((name, "建索引 %s" % ispec["name"]))
                    except Exception as e:  # noqa: BLE001 —— 唯一索引可能因老数据重复建不起来
                        done.append((name, "索引建失败 %s：%s" % (ispec["name"], e)))
            conn.commit()
        finally:
            conn.close()
    return done


def describe(dbname=None, table=None):
    """取目录里的结构描述（给「这个库/表存什么」这类问题用）。"""
    if dbname is None:
        return {k: v["purpose"] for k, v in CATALOG.items()}
    spec = CATALOG.get(dbname)
    if spec is None:
        return None
    if table is None:
        return spec
    return spec["tables"].get(table)


# ---------------------------------------------------------------------------
# CLI：python -m xlly_harness.memory.schema --check [--json] [--ensure]
# ---------------------------------------------------------------------------
def _main(argv=None):
    import argparse
    import json
    import sys

    ap = argparse.ArgumentParser(prog="memory.schema",
                                 description="记忆/存储的 schema 目录与体检（默认只读）")
    ap.add_argument("--check", action="store_true", help="体检（默认动作）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--ensure", action="store_true", help="补齐缺失的表/索引（会写库）")
    ap.add_argument("--only", default="", help="只看某个库，如 history.db")
    args = ap.parse_args(argv)

    only = [x.strip() for x in args.only.split(",") if x.strip()] or None

    if args.ensure:
        done = ensure(only=only)
        for db, act in done:
            print("[fix] %s  %s" % (db, act))
        if not done:
            print("[ok] 结构已完整，无需补建")
        return 0

    report = check(only=only)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_report(report))
    return 0 if report["problems_total"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(_main())
