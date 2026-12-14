# -*- coding: utf-8 -*-
"""记忆检索的**离线固定夹具评测**（2026-11-03 评测驱动·记忆线）。

为什么需要它：
  `layers.recall` 的排序涉及关键词命中、同义词/缩写扩展、longterm 打分
  （IDF × 时间衰减 × 访问加成 × 权重）、层优先级并列规则——改任何一处都
  说不清是变好还是变坏。这里用一组固定条目 + 固定查询，输出
  precision@k / recall@k / hit@k，改检索逻辑前后跑同一夹具即可对比。

约束：
  · 完全离线（本地哈希/关键词检索，不调模型、不联网）；
  · 临时数据根 + 每次重建条目，结果可复现；
  · 不碰用户真实记忆库（结束后恢复 config.ROOT_DIR）。
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time


class _SeedClock:
    """种子阶段用的确定性时钟：每次 `time()` 前进 1ms。

    [2026-11-15 为什么需要] 本机 `time.time()` 只有 ~1ms 粒度（连取 200 次是同一个
    值）。种子 8 条记忆如果写入够快，会拿到**相同 ts**，`recall` 里「近分并列」
    的排序就退化到插入顺序 —— `build 命令` 这类查询的 hit@1 会随写入速度抖。
    固定成「每写一条前进 1ms」后，结果只由夹具内容决定，与 I/O 快慢无关。
    """

    def __init__(self, base):
        self._t = float(base)

    def time(self):
        self._t += 0.001
        return self._t


#: (layer, key, value) —— 每个 key 唯一，查询用 expect 里的 key 判定命中
ITEMS = [
    ("user", "称呼", "用户叫小林，偏好中文回答"),
    ("project", "零第三方依赖", "运行时依赖必须为空，只能标准库（runtime deps）"),
    ("project", "沙箱隔离", "命令在沙箱里执行，危险命令需要审批"),
    ("project", "数据库迁移", "数据库迁移脚本 scripts/migrate.py，用 sqlite 备份"),
    ("user", "配置文件", "配置文件在 config.toml，字段都有默认值"),
    ("workspace", "便携数据", "便携模式，数据跟着盘走"),
    ("session", "回答风格", "回答简短、先给结论"),
    ("user", "构建命令", "构建用 python tests/run_quick.py --strict"),
]

#: {"query": 查询, "expect": [必须出现在 top-k 的 key], "why": 想验证什么}
QUERIES = [
    {"query": "小林 中文", "expect": ["称呼"], "why": "中文精确词"},
    {"query": "标准库 依赖", "expect": ["零第三方依赖"], "why": "关键词组合"},
    {"query": "build 命令", "expect": ["构建命令"], "why": "中英同义词（build↔构建）"},
    {"query": "沙箱 危险命令", "expect": ["沙箱隔离"], "why": "同条多词"},
    {"query": "便携 盘", "expect": ["便携数据"], "why": "跨层（workspace）"},
    {"query": "简短 结论", "expect": ["回答风格"], "why": "跨层（session）"},
    {"query": "db 迁移", "expect": ["数据库迁移"], "why": "缩写（db↔数据库）"},
    {"query": "cfg", "expect": ["配置文件"], "why": "缩写（cfg/config↔配置）"},
    {"query": "runtme", "expect": ["零第三方依赖"], "why": "英文 typo 纠错（runtme→runtime）"},
    {"query": "python", "expect": ["构建命令"], "why": "值里的英文代码 token"},
    {"query": "sqlite", "expect": ["数据库迁移"], "why": "值里的英文技术词"},
    {"query": "危险 审批", "expect": ["沙箱隔离"], "why": "同条中文多词（不依赖 key）"},
    {"query": "量子力学 薛定谔", "expect": [], "why": "无命中查询（不应乱给）"},
]


def _init_stores():
    from ..storage import memory as _M
    from ..storage import vector as _V
    for mod in (_M, _V):
        fn = getattr(mod, "init", None)
        if callable(fn):
            try:
                fn()
            except Exception:                                # noqa: BLE001
                pass


def run(k=5):
    """跑记忆检索夹具，返回 {records, summary}（确定性）。

    隔离要点：`config.MEM_DB` 是**导入时算好的常量**（不像 longterm/vector 用
    `config.ROOT_DIR` 现算），只改 ROOT_DIR 会把夹具写进真实记忆库 —— 所以这里
    同时把 MEM_DB 指到临时库，结束时恢复并关闭临时连接。

    [2026-11-15 QUICK 提速] 整段种子写入 + 13 条查询包在同一次事务里：
    此前每条记忆要 commit 三次（memories / vectors / longterm 各一次）、每次
    longterm 读写都新开一个连接并重跑建表脚本；本夹具单跑 357 次 commit、
    commit 占墙钟近一半（U 盘实测 4.55s/9.17s）。批量化后提交次数与连接数都
    与「几次评测」无关，只剩每库一次。崩溃语义取舍见 `sqlite_conn.batch()`
    与 `longterm.transaction()`：数据根本就是每次重建的临时目录，整批全有或
    全无比「写一条可见一条」更干净。
    """
    from .. import config
    from ..memory import layers as LY
    from ..memory import longterm as _LT
    from ..storage import sqlite_conn as _SC
    tmp = tempfile.mkdtemp(prefix="xlly-eval-mem-")
    old_root = config.ROOT_DIR
    old_mem_db = getattr(config, "MEM_DB", None)
    try:
        config.ROOT_DIR = tmp
        config.MEM_DB = os.path.join(tmp, "memory.db")
        with _SC.batch(), _LT.transaction():
            _init_stores()
            seeded = {}
            # [2026-11-15 确定性] 种子阶段固定时钟（见 _SeedClock），只在写入窗口内生效；
            # 查询阶段的打分仍用真实时钟（decay 只是把 ts 当过去时刻，不影响并列关系）。
            _real_time, _LT.time = _LT.time, _SeedClock(time.time() - 0.05)
            try:
                for layer, key, value in ITEMS:
                    sc = LY.save(layer, key, value)
                    seeded[key] = str(sc)
            finally:
                _LT.time = _real_time
            records = []
            for q in QUERIES:
                rows = LY.recall(q["query"], limit=k)
                got = [{"scope": sc, "key": key, "value": val}
                       for sc, key, val in rows]
                exp = list(q.get("expect") or [])
                hits = [e for e in exp if any(g["key"] == e for g in got)]
                precision = (len(hits) / len(got)) if got else (1.0 if not exp else 0.0)
                recall = (len(hits) / len(exp)) if exp else 1.0
                # [2026-11-03 排名质量] 正确项排第几：rank=1 最好；无 expect 的查询
                # 不进排名统计（否则"空查询"会被算成永远第一）。
                rank = None
                if exp:
                    for i, g in enumerate(got, 1):
                        if g["key"] in exp:
                            rank = i
                            break
                rr = (1.0 / rank) if rank else (1.0 if not exp else 0.0)
                records.append({
                    "query": q["query"],
                    "expect": exp,
                    "why": q.get("why", ""),
                    "got": got,
                    "hits": hits,
                    "precision": round(precision, 3),
                    "recall": round(recall, 3),
                    "rank": rank,
                    "rr": round(rr, 3),
                    "hit": bool(hits) if exp else True,
                })
            n = len(records)
            ranked = [r for r in records if r["expect"]]
            n_ranked = len(ranked) or 1
            return {
                "kind": "memory_recall",
                "k": int(k),
                "seeded": len(seeded),
                "records": records,
                "summary": {
                    "queries": n,
                    "ranked_queries": len(ranked),
                    "macro_precision": round(sum(r["precision"] for r in records) / n, 3) if n else 0.0,
                    "macro_recall": round(sum(r["recall"] for r in records) / n, 3) if n else 0.0,
                    "hit_rate": round(100.0 * sum(1 for r in records if r["hit"]) / n, 1) if n else 0.0,
                    "hit_at_1_rate": round(
                        100.0 * sum(1 for r in ranked if r["rank"] == 1) / n_ranked, 1),
                    "mrr": round(sum(r["rr"] for r in ranked) / n_ranked, 3),
                    "avg_rank": (round(sum(r["rank"] for r in ranked
                                           if r["rank"]) / max(1, sum(
                                               1 for r in ranked if r["rank"])), 2)),
                    "misses": [r["query"] for r in records if not r["hit"]],
                },
            }
    finally:
        config.ROOT_DIR = old_root
        if old_mem_db is not None:
            config.MEM_DB = old_mem_db
        # 关掉临时记忆/向量库连接（sqlite_conn 按路径缓存；不关会占用临时文件）
        try:
            from ..storage import sqlite_conn
            sqlite_conn.close_all()
        except Exception:                                    # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)
