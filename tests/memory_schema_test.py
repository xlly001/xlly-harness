# -*- coding: utf-8 -*-
"""记忆库的数据结构与统一门面（2026-10-29 用户要求：「做数据结构和记忆库模块」）。

钉住六件事：
1. 目录完整性：9 个库全部在 schema.CATALOG 里有声明，每库至少一张表、每表至少一列；
2. 空数据根体检：库文件不存在时如实报「不存在」，不假装正常，也不顺手建库；
3. ensure 幂等：建完之后所有问题归零，再跑一次没有任何动作；
4. 冲突表识别：模拟的 xxx__merge_conflict 表能被发现并计入行数；
5. 写入路由：fact → longterm、episode → episodic、kv → layers，走错不静默；
6. 跨库召回：按来源分组返回，单个来源出错只记 errors、不影响其它来源。

跑在临时 XLLY_DATA 下，不碰真实记忆库；不联网、不调模型。
"""
import json
import os
import sqlite3
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-memschema-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xlly_harness.memory import schema, store    # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _wipe():
    """清掉临时数据根里的库文件，保证每个用例从零开始。"""
    for name in schema.CATALOG:
        p = os.path.join(_TMP, name)
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(p + suffix)
            except OSError:
                pass


def test_catalog_complete():
    check("目录覆盖 9 个库", len(schema.CATALOG) == 9, len(schema.CATALOG))
    want = {"history.db", "events.db", "memory.db", "episodic.db",
            "longterm.db", "vectors.db", "rag.db", "user_model.db",
            "memory_graph.db"}
    check("库名与实测一致", set(schema.CATALOG) == want,
          set(schema.CATALOG) ^ want)
    bad = []
    for db, spec in schema.CATALOG.items():
        if not spec.get("tables"):
            bad.append("%s 没有表" % db)
        if not spec.get("purpose") or not spec.get("owner"):
            bad.append("%s 缺 purpose/owner" % db)
        for t, ts in spec["tables"].items():
            if not ts.get("columns"):
                bad.append("%s.%s 没有列" % (db, t))
            if not ts.get("purpose"):
                bad.append("%s.%s 没有说明" % (db, t))
    check("每库每表都有说明与列", not bad, bad)


def test_check_empty_root():
    _wipe()
    rep = schema.check()
    check("空根：所有库报不存在",
          all(not i["exists"] for i in rep["dbs"].values()),
          [k for k, v in rep["dbs"].items() if v["exists"]])
    check("空根：不顺手创建库文件",
          not any(os.path.exists(os.path.join(_TMP, n)) for n in schema.CATALOG))
    check("空根：问题数 = 库数", rep["problems_total"] == len(schema.CATALOG),
          rep["problems_total"])
    txt = schema.format_report(rep)
    check("报告里写了数据根", _TMP.replace("\\", "/") in txt.replace("\\", "/"))


def test_ensure_idempotent():
    _wipe()
    done = schema.ensure()
    check("ensure 有动作", len(done) > 0, len(done))
    rep = schema.check()
    check("ensure 后问题归零", rep["problems_total"] == 0,
          {k: v.get("problems") for k, v in rep["dbs"].items() if v.get("problems")})
    again = schema.ensure()
    check("ensure 幂等（第二次无动作）", not again, again)
    # 每张声明过的表都真的建出来了
    missing = []
    for db, spec in schema.CATALOG.items():
        p = os.path.join(_TMP, db)
        c = sqlite3.connect(p)
        have = {r[0] for r in c.execute(
            "select name from sqlite_master where type='table'")}
        c.close()
        for t in spec["tables"]:
            if t not in have:
                missing.append("%s.%s" % (db, t))
    check("声明的表全部落地", not missing, missing)


def test_conflict_detected():
    _wipe()
    schema.ensure()
    p = os.path.join(_TMP, "history.db")
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE messages__merge_conflict (side TEXT, row_json TEXT)")
    c.execute("INSERT INTO messages__merge_conflict VALUES ('A','[]')")
    c.execute("INSERT INTO messages__merge_conflict VALUES ('B','[]')")
    c.commit()
    c.close()
    rep = schema.check(only=["history.db"])
    got = rep["dbs"]["history.db"]["conflict_tables"].get("messages__merge_conflict")
    check("冲突表被识别且行数正确", got == 2, got)
    h = store.health()
    check("health 汇总出冲突行数",
          h["dbs"]["history.db"]["conflict_rows"] == 2,
          h["dbs"]["history.db"]["conflict_rows"])


def test_remember_routing():
    _wipe()
    schema.ensure()

    r = store.remember("端口约定：后端 8765，前端 5173", kind="fact", scope="project")
    check("fact 落到 longterm", r.get("stored") and r.get("target") == "longterm", r)
    c = sqlite3.connect(os.path.join(_TMP, "longterm.db"))
    n = c.execute("select count(*) from entries").fetchone()[0]
    c.close()
    check("longterm.entries 有 1 行", n == 1, n)

    r = store.remember("今天把云 agent 的隧道修好了", kind="episode",
                       scope="workspace", importance=0.8)
    check("episode 落到 episodic", r.get("stored") and r.get("target") == "episodic", r)
    c = sqlite3.connect(os.path.join(_TMP, "episodic.db"))
    n = c.execute("select count(*) from episodes").fetchone()[0]
    c.close()
    check("episodic.episodes 有 1 行", n == 1, n)

    r = store.remember("主人喜欢详细回答", kind="kv", layer="user", key="style.length")
    check("kv 落到 layers", r.get("stored") and r.get("target") == "layers", r)

    r = store.remember("缺 layer 的 kv", kind="kv")
    check("kv 缺 layer/key 明确报错", not r.get("stored") and "layer" in r.get("error", ""), r)

    r = store.remember("", kind="fact")
    check("空内容拒绝写入", not r.get("stored"), r)

    r = store.remember("随便什么", kind="不存在")
    check("未知类型明确报错", not r.get("stored") and "未知" in r.get("error", ""), r)


def test_recall_all_grouped():
    _wipe()
    schema.ensure()
    store.remember("隧道要常驻，断了就重连", kind="fact", scope="project")
    store.remember("隧道当时是手动起的", kind="episode", scope="workspace")

    res = store.recall_all("隧道", top=5)
    check("有 groups 与 errors 两个字段",
          "groups" in res and "errors" in res, list(res))
    check("按来源分组（不混排）",
          set(res["groups"]) <= set(store._SOURCES), list(res["groups"]))
    hit = res["groups"].get("longterm") or []
    check("longterm 召回到刚写的那条",
          any("常驻" in h["text"] for h in hit), hit)

    # 单个来源坏掉不影响其它来源
    orig = store._SOURCES["rag"]
    store._SOURCES["rag"] = lambda q, t: (_ for _ in ()).throw(RuntimeError("炸了"))
    try:
        res2 = store.recall_all("隧道", top=3, sources=["longterm", "rag"])
        check("坏掉的来源只进 errors", "rag" in res2["errors"], res2["errors"])
        check("其它来源照常返回", "longterm" in res2["groups"], list(res2["groups"]))
    finally:
        store._SOURCES["rag"] = orig

    txt = store.format_recall(res)
    check("format_recall 输出非空文本", isinstance(txt, str) and len(txt) > 0)


def test_stats_and_empty():
    _wipe()
    schema.ensure()
    store.remember("一条事实", kind="fact")
    st = store.stats()
    check("stats 覆盖全部库", set(st) == set(schema.CATALOG), set(st) ^ set(schema.CATALOG))
    check("longterm 记到 1 行", st["longterm.db"]["tables"].get("entries") == 1,
          st["longterm.db"]["tables"])
    empties = store.empty_stores()
    check("空表清单里有 rag.docs", "rag.db.docs" in empties, empties)
    check("刚写过的不算空表", "longterm.db.entries" not in empties, empties)


def test_describe():
    d = schema.describe()
    check("describe() 列出所有库用途", len(d) == len(schema.CATALOG))
    one = schema.describe("history.db", "messages")
    check("describe 单表返回列定义", one and len(one["columns"]) == 8,
          one and len(one["columns"]))
    check("describe 未知库返回 None", schema.describe("nope.db") is None)


def test_db_query_hierarchy():
    """记忆库 ⊃ 工作区库 ⊃ 会话库：db_query 按层级定向查，不混层。"""
    _wipe()
    from xlly_harness.memory import layers
    from xlly_harness.tools.memory_tools import _db_query
    layers.save("user", "偏好", "回答要简短")
    layers.save("workspace", "进展", "在修上下文进度条")
    out = _db_query("简短", level="user")
    check("按用户层定向命中", "回答要简短" in out, out)
    out2 = _db_query("进度条", level="workspace")
    check("按工作区层定向命中", "在修上下文进度条" in out2, out2)
    out3 = _db_query("进度条", level="session")
    check("层级隔离：session 层查不到工作区记忆", "没有命中" in out3, out3)
    ov = _db_query()
    check("总览写明三级层级", "记忆库 ⊃ 工作区库 ⊃ 会话库" in ov, ov[:120])
    check("总览列工作区/会话清单", "工作区库" in ov and "会话" in ov, ov[-160:])

    # [2026-10-31 用户「优化数据结构，让 AI 更容易读到想要的信息」]
    # ① 结构化输出：JSON 带 id/scope/workspace/session，便于再按 id 精确操作
    import json as _j
    store.remember("ws-1 的端口是 9001", kind="fact", scope="workspace",
                   workspace="ws-1", session="s-1")
    raw = _db_query("端口 9001", level="workspace", workspace="ws-1",
                    as_json=True)
    d = _j.loads(raw)
    check("db_query 输出结构化 JSON", d.get("ok") is True and
          isinstance(d.get("counts"), dict), raw[:160])
    lt = d.get("longterm") or []
    check("JSON 里带 id 与所属工作区/会话",
          bool(lt) and lt[0].get("id") and lt[0].get("workspace") == "ws-1"
          and lt[0].get("session") == "s-1", lt[:1])
    # ② 总览 JSON 是层级树
    ovd = _j.loads(_db_query(as_json=True))
    check("总览 JSON 有库清单与工作区树",
          isinstance(ovd.get("databases"), dict)
          and isinstance(ovd.get("workspaces"), list), ovd.keys())


def main():
    tests = [test_catalog_complete, test_check_empty_root, test_ensure_idempotent,
             test_conflict_detected, test_remember_routing, test_recall_all_grouped,
             test_stats_and_empty, test_describe, test_db_query_hierarchy]
    for t in tests:
        print("[%s]" % t.__name__)
        try:
            t()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            FAILS.append("%s 抛异常：%s" % (t.__name__, e))
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), json.dumps(FAILS, ensure_ascii=False)))
        return 1
    print("全部通过（%d 组）" % len(tests))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
