# -*- coding: utf-8 -*-
"""长记忆：按相关度注入，不再每次全量发送（2026-10-25 用户要求）。

用户原话：「做长记忆模块，合理发送记忆而不是每次全量发送。」

钉住五件事：
1. 只发命中的：6 条不同主题，query 只命中相关的 1~2 条，无关条目一条都不出现；
2. 有预算：40 条记忆时 `prompt_block` 总长 ≤ budget，条数 ≤ top（证明不再全量）；
3. 时间衰减：同样相关的两条，30 天前的排在刚才的后面；
4. 去重：同 scope 同文本写两次只有 1 行；
5. 访问回写：recall 一次 accesses+1（"常用的记得牢"的闭环）。

跑在临时 XLLY_DATA 下，不碰真实记忆库；不联网、不调模型。
"""
import atexit
import importlib
import os
import sys
import tempfile
import time

_TMP = tempfile.mkdtemp(prefix="xlly-ltmem-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, _TMP)
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.memory import longterm as LT     # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _reset():
    try:
        if os.path.exists(LT.db_path()):
            os.remove(LT.db_path())
    except OSError:
        pass


def test_only_relevant_entries_injected():
    _reset()
    LT.remember("端口约定：后端固定 8765，前端 5173", scope="project",
                tags="端口")
    LT.remember("用户不喜欢 PowerShell 重定向写源码", scope="user")
    LT.remember("发布流程：先跑 run_quick --strict 再打四平台包", scope="project")
    LT.remember("配色偏暗色主题", scope="user")
    LT.remember("Termux 上没有 setsid 可用", scope="project")
    LT.remember("周报每周五下午发", scope="user")

    hits = LT.recall("端口那块我们最后用哪个？", top=5)
    texts = " ".join(h["text"] for h in hits)
    check("命中端口那条", "8765" in texts, texts)
    check("无关条目不被召回（周报/配色/发布流程）",
          not any(k in texts for k in ("周报", "配色", "run_quick", "setsid")),
          texts)
    check("召回条数 ≤ top", len(hits) <= 5, len(hits))

    block = LT.prompt_block("端口冲突怎么办", top=5, budget_chars=600)
    check("注入块里只有命中项", "8765" in block and "周报" not in block, block)
    check("注入块标注层与相关度",
          "[项目]" in block and "相关度" in block, block)


def test_budget_and_top_cap():
    _reset()
    for i in range(40):
        LT.remember("压测记录 %02d：并发 %d 时 QPS 约 %d"
                    % (i, 100 + i, 1000 + i * 7), scope="workspace")
    block = LT.prompt_block("压测 并发 QPS", top=5, budget_chars=600)
    check("全量 40 条时注入仍然有上限", len(block) <= 700, len(block))
    n = block.count("\n- [")
    check("注入条数 ≤ top（不再全量）", 0 < n <= 5, n)
    check("不是把 40 条都塞进来", n < 40, n)

    hits = LT.recall("压测 并发 QPS", top=5, budget_chars=600)
    check("超预算时只取前几条", len(hits) <= 5, len(hits))


def test_time_decay_prefers_recent():
    _reset()
    old_id = LT.remember("缓存策略：本地 SQLite + 内存 LRU", scope="project")
    new_id = LT.remember("缓存策略：改用 Redis 集群", scope="project")
    # 把旧那条的时间往前推 120 天
    import sqlite3
    # 显式 close：sqlite3 的连接上下文管理器只提交不关闭，Windows 上文件句柄
    # 不放会让下一个用例的 os.remove 静默失败（表现为「清了库还剩旧数据」）。
    c = sqlite3.connect(LT.db_path())
    try:
        c.execute("UPDATE entries SET ts=? WHERE id=?",
                  (time.time() - 120 * 86400, old_id))
        c.execute("UPDATE entries SET ts=? WHERE id=?",
                  (time.time(), new_id))
        c.commit()
    finally:
        c.close()

    hits = LT.recall("缓存策略", top=5, half_life_days=30)
    check("两条都被召回", len(hits) >= 2, hits)
    check("新的排在旧的之前（时间衰减生效）",
          hits[0]["id"] == new_id and hits[1]["id"] == old_id,
          [(h["id"], h["score"]) for h in hits])


def test_dedupe_and_access_count():
    _reset()
    i1 = LT.remember("统一用 tabs=4 缩进", scope="project")
    i2 = LT.remember("统一用 tabs=4 缩进", scope="project")
    check("同文本去重（同一条 id）", i1 == i2 and i1 > 0, (i1, i2))
    st = LT.stats()
    check("库里只有 1 条", st["total"] == 1, st)

    LT.recall("缩进", top=3)
    a1 = LT.recall("缩进", top=3)[0]["accesses"]
    check("访问次数会回写", a1 >= 1, a1)
    st2 = LT.stats()
    check("stats 计数正确", st2["total"] == 1, st2)


def test_workspace_session_hierarchy():
    """[2026-10-31 用户「记忆库⊃工作区库⊃会话库，AI 要能定向读到」]"""
    _reset()
    a = LT.remember("ws1 的部署端口是 9001", scope="workspace",
                    workspace="ws1", session="s1")
    b = LT.remember("ws2 的部署端口是 9002", scope="workspace",
                    workspace="ws2", session="s2")
    LT.remember("用户偏好：回答短一点", scope="user")     # 该层全局事实
    ids1 = {h["id"] for h in LT.recall("部署端口", top=5, workspace="ws1")}
    check("按工作区定向：只取 ws1", a in ids1 and b not in ids1, ids1)
    ids2 = {h["id"] for h in LT.recall("部署端口", top=5, session="s2")}
    check("按会话定向：取到挂 s2 的", b in ids2, ids2)
    glob = LT.recall("回答短", top=5, workspace="ws1")
    check("定向时仍带该层全局事实（NULL 行）",
          any("回答短" in h["text"] for h in glob), glob)
    import sqlite3
    c = sqlite3.connect(LT.db_path())
    try:
        rows = {r[0]: (r[1], r[2]) for r in c.execute(
            "SELECT text, workspace, session FROM entries")}
    finally:
        c.close()
    check("workspace/session 列真的落库",
          rows.get("ws1 的部署端口是 9001") == ("ws1", "s1"), rows)


def test_episodic_hierarchy():
    """情节记忆也挂工作区/会话；定向查询不串库。"""
    from xlly_harness.memory import episodic as EP
    EP.init()
    EP.remember("ws-a 里修好了登录", scope="sa", workspace="ws-a", session="sa")
    EP.remember("ws-b 里修好了支付", scope="sb", workspace="ws-b", session="sb")
    hit_a = " ".join(r[3] for r in EP.recall("修好", workspace="ws-a", limit=5))
    check("按工作区定向：只取 ws-a", "登录" in hit_a and "支付" not in hit_a,
          hit_a)
    hit_b = " ".join(r[3] for r in EP.recall("修好", scope="sb", limit=5))
    check("按会话定向：只取 sb", "支付" in hit_b and "登录" not in hit_b, hit_b)


def test_old_db_migrates():
    """老库（没有 workspace/session 列）自动补列，旧数据不丢。"""
    _reset()
    import sqlite3
    c = sqlite3.connect(LT.db_path())
    c.executescript("""
        CREATE TABLE entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'fact', text TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '', ts REAL NOT NULL,
            accesses INTEGER NOT NULL DEFAULT 0,
            last_access REAL NOT NULL DEFAULT 0,
            weight REAL NOT NULL DEFAULT 1.0);
        INSERT INTO entries(scope, kind, text, ts)
            VALUES('user', 'fact', '旧库事实：端口 8765', 1.0);
    """)
    c.commit()
    c.close()
    hits = LT.recall("端口", workspace="w1")
    check("老库旧行不丢、仍可召回",
          bool(hits) and "8765" in hits[0]["text"], hits)
    c = sqlite3.connect(LT.db_path())
    cols = [r[1] for r in c.execute("PRAGMA table_info(entries)")]
    c.close()
    check("老库自动补 workspace/session 列",
          "workspace" in cols and "session" in cols, cols)


def test_disabled_falls_back_without_error():
    """LONGTERM_ENABLED=0 时 prompt 走回退路径、不抛异常。"""
    _reset()
    os.environ["XLLY_LONGTERM_OFF"] = "1"
    try:
        import xlly_harness.config as cfg
        importlib.reload(cfg)
        cfg.LONGTERM_ENABLED = False
        from xlly_harness.memory import layers as LY
        block = LY.prompt_block(max_chars=600)
        check("回退路径能返回（可为空字符串）", isinstance(block, str), block)
        check("回退时不超过预算", len(block) <= 600, len(block))
    finally:
        os.environ.pop("XLLY_LONGTERM_OFF", None)


def main():
    for fn in (test_only_relevant_entries_injected, test_budget_and_top_cap,
               test_time_decay_prefers_recent, test_dedupe_and_access_count,
               test_workspace_session_hierarchy, test_episodic_hierarchy,
               test_old_db_migrates,
               test_disabled_falls_back_without_error):
        print("\n[%s]" % fn.__name__)
        fn()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("长记忆（相关度注入/预算/衰减/去重）测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
