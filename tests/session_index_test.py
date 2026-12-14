#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/session_index_test.py — 会话索引只读视图回归 + 实测性能读数。

覆盖 ``xlly_harness/core/session_index.py`` 的硬契约：
  1. 按 ``state`` / ``parent_id`` / ``project`` / 活跃时间窗做多条件查询；
  2. 只存扁平标量记录，不持有 Session 对象；
  3. ``upsert`` 同 id 是更新不是追加；``remove`` 不存在返回 ``False``；
  4. ``snapshot()`` 深拷贝，改返回值不影响索引；
  5. 查询无结果返回 ``[]``（不是 ``None``）；
  6. 5000 会话 / 10 万次查询的实测耗时与 ``tracemalloc`` 内存读数。

运行：python tests/session_index_test.py
退出码 0 = 全部通过；基准读数会打印在 ``[bench]`` 行。
"""
from __future__ import annotations

import os
import sys
import time
import tracemalloc
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.core.session_index import (  # noqa: E402
    INDEX_FIELDS,
    QUERY_ORDERS,
    SessionIndex,
    normalize_record,
)
from xlly_harness.core.types import SessionState  # noqa: E402

_MIB = 1024.0 * 1024.0
_BASE_TS = 1700000000.0


def _rec(sid, state="running", parent="", project="demo", active=1.0, **extra):
    row = {
        "session_id": sid,
        "state": state,
        "parent_id": parent,
        "project": project,
        "last_active": active,
        "title": "t-" + sid,
    }
    row.update(extra)
    return row


def _ids(rows):
    return [row["session_id"] for row in rows]


def _corpus(count=5000):
    """5000 条确定性语料：5 种状态 / 20 个项目 / 每 3 条 1 条有父会话。"""
    states = ("running", "paused", "done", "failed", "waiting_approval")
    projects = tuple("proj-%02d" % n for n in range(20))
    out = []
    for i in range(count):
        parent = ""
        if i >= 10 and i % 3 == 0:
            parent = "s-%05d" % (i // 10)
        out.append({
            "session_id": "s-%05d" % i,
            "state": states[i % len(states)],
            "parent_id": parent,
            "project": projects[i % len(projects)],
            "last_active": _BASE_TS + i * 1.5,
            "title": "session-%d" % i,
        })
    return out


def _run_queries(index, total):
    """10 万次混合查询：全部带至少两个条件或一个时间窗（贴近大屏检索）。"""
    states = ("running", "paused", "done", "failed", "waiting_approval")
    projects = tuple("proj-%02d" % n for n in range(20))
    hits = 0
    for i in range(total):
        kind = i % 4
        if kind == 0:
            rows = index.query(state=states[i % 5],
                               project=projects[i % 20], limit=20)
        elif kind == 1:
            rows = index.query(state=states[i % 5],
                               parent_id="s-%05d" % ((i * 37) % 500), limit=20)
        elif kind == 2:
            rows = index.query(state=states[(i + 2) % 5],
                               since=_BASE_TS + ((i * 13) % 5000) * 1.5,
                               order="recent", limit=20)
        else:
            rows = index.query(project=projects[(i + 1) % 20],
                               until=_BASE_TS + ((i * 7) % 5000) * 1.5,
                               order="oldest", limit=20)
        hits += len(rows)
    return hits


class SessionIndexContractTest(unittest.TestCase):
    """契约：更新语义 / 删除 / 空结果 / 时间窗 / 排序。"""

    def test_upsert_replaces_instead_of_appending(self):
        idx = SessionIndex()
        idx.upsert(_rec("s-1", state="running", active=1.0))
        idx.upsert(_rec("s-1", state="done", active=9.0, title="v2"))
        self.assertEqual(len(idx), 1)
        self.assertEqual(idx.get("s-1")["state"], "done")
        self.assertEqual(idx.get("s-1")["title"], "v2")
        self.assertEqual(len(idx.snapshot()), 1)
        self.assertEqual(_ids(idx.query()), ["s-1"])

    def test_remove_missing_returns_false(self):
        idx = SessionIndex()
        self.assertFalse(idx.remove("ghost"))
        self.assertIsNone(idx.get("ghost"))
        idx.upsert(_rec("s-1"))
        self.assertTrue(idx.remove("s-1"))
        self.assertFalse(idx.remove("s-1"))
        self.assertEqual(idx.query(), [])

    def test_empty_query_returns_empty_list_not_none(self):
        idx = SessionIndex()
        for kwargs in ({"state": "running"}, {"parent_id": ""},
                       {"project": "nope"}, {"since": 1.0, "until": 2.0},
                       {"state": ("running", "done")}):
            rows = idx.query(**kwargs)
            self.assertIsInstance(rows, list, kwargs)
            self.assertEqual(rows, [], kwargs)

    def test_multi_condition_query(self):
        idx = SessionIndex([
            _rec("a", state="running", project="p1", active=10.0),
            _rec("b", state="running", parent="a", project="p1", active=20.0),
            _rec("c", state="done", parent="a", project="p2", active=30.0),
            _rec("d", state="running", parent="b", project="p2", active=40.0),
        ])
        self.assertEqual(_ids(idx.query(state="running", project="p1")), ["b", "a"])
        self.assertEqual(_ids(idx.query(state="running", project="p1",
                                        parent_id="a")), ["b"])
        self.assertEqual(_ids(idx.query(parent_id="")), ["a"])
        self.assertEqual(_ids(idx.query(project="p2", order="oldest")), ["c", "d"])
        self.assertEqual(_ids(idx.query(order="id")), ["a", "b", "c", "d"])
        self.assertEqual(_ids(idx.query(state=("done", "running"),
                                        project="p2", order="id")), ["c", "d"])

    def test_time_window_is_inclusive(self):
        idx = SessionIndex([
            _rec("a", active=10.0),
            _rec("b", active=20.0),
            _rec("c", active=30.0),
        ])
        self.assertEqual(_ids(idx.query(since=20.0, until=30.0)), ["c", "b"])
        self.assertEqual(_ids(idx.query(since=20.0, until=30.0,
                                        order="oldest")), ["b", "c"])
        self.assertEqual(_ids(idx.query(until=20.0, order="oldest")), ["a", "b"])
        self.assertEqual(_ids(idx.query(since=20.0, order="id")), ["b", "c"])
        self.assertEqual(idx.query(since=31.0), [])

    def test_state_accepts_enum_and_multi_value(self):
        idx = SessionIndex([
            _rec("a", state=SessionState.RUNNING),
            _rec("b", state="done"),
            _rec("c", state="failed"),
        ])
        self.assertEqual(idx.get("a")["state"], "running")
        self.assertEqual(_ids(idx.query(state=SessionState.RUNNING)), ["a"])
        self.assertEqual(_ids(idx.query(state=[SessionState.RUNNING, "failed"],
                                        order="id")), ["a", "c"])
        self.assertEqual(idx.query(state=[]), [])

    def test_limit_and_order_are_validated(self):
        idx = SessionIndex([_rec("a", active=1.0), _rec("b", active=2.0)])
        self.assertEqual(idx.query(limit=0), [])
        self.assertEqual(_ids(idx.query(limit=1)), ["b"])
        for bad in ({"order": "weird"}, {"limit": -1}, {"limit": True},
                    {"limit": 1.5}, {"since": 5.0, "until": 1.0},
                    {"since": "abc"}, {"until": float("inf")}):
            with self.assertRaises(ValueError, msg=str(bad)):
                idx.query(**bad)
        self.assertEqual(_ids(idx.query(order="oldest")), ["a", "b"])
        self.assertEqual(set(QUERY_ORDERS), {"recent", "oldest", "id"})

    def test_snapshot_is_deep_copy(self):
        idx = SessionIndex([_rec("s-1", state="running", active=1.0)])
        snap = idx.snapshot()
        snap[0]["title"] = "hacked"
        snap[0]["state"] = "done"
        snap.append({"session_id": "s-x"})
        snap.clear()
        fresh = idx.snapshot()
        self.assertEqual(len(fresh), 1)
        self.assertEqual(fresh[0]["title"], "t-s-1")
        self.assertEqual(fresh[0]["state"], "running")
        self.assertEqual(len(idx), 1)

    def test_query_results_are_copies(self):
        idx = SessionIndex([_rec("s-1", project="demo")])
        rows = idx.query()
        rows[0]["project"] = "hacked"
        self.assertEqual(idx.get("s-1")["project"], "demo")

    def test_records_are_flat_scalars_only(self):
        idx = SessionIndex()
        bad = [
            "not-a-mapping",
            {"session_id": "x", "nested": {"a": 1}},
            {"session_id": "x", "tags": ["a"]},
            {"session_id": "   "},
            {"session_id": "x", "last_active": float("nan")},
            {"session_id": "x", "epoch": object()},
        ]
        for item in bad:
            with self.assertRaises(ValueError, msg=repr(item)):
                idx.upsert(item)
        self.assertEqual(len(idx), 0)
        idx.upsert({"session_id": "ok", "state": " RUNNING ",
                    "last_active": 5, "epoch": 2})
        stored = idx.get("ok")
        self.assertEqual(stored["state"], "running")
        self.assertEqual(stored["parent_id"], "")
        self.assertEqual(stored["project"], "")
        self.assertEqual(stored["last_active"], 5.0)
        for key in INDEX_FIELDS:
            self.assertIn(key, stored)
        for value in stored.values():
            self.assertTrue(value is None
                            or isinstance(value, (str, int, float, bool)),
                            repr(value))

    def test_normalize_record_is_detached_from_input(self):
        raw = _rec("s-1", state="RUNNING")
        norm = normalize_record(raw)
        raw["state"] = "done"
        raw["title"] = "changed"
        self.assertEqual(norm["state"], "running")
        self.assertEqual(norm["title"], "t-s-1")
        self.assertIsNot(norm, raw)

    def test_module_does_not_import_session_objects(self):
        import xlly_harness.core.session_index as mod
        self.assertFalse(hasattr(mod, "Session"))
        self.assertFalse(hasattr(mod, "SessionManager"))


class SessionIndexBenchmarkTest(unittest.TestCase):
    """实测读数：5000 会话 / 10 万次查询（只打印，不设易抖动的耗时断言）。"""

    def test_benchmark_5000_sessions_100k_queries(self):
        corpus = _corpus(5000)
        tracemalloc.start()
        started = time.perf_counter()
        idx = SessionIndex()
        for record in corpus:
            idx.upsert(record)
        build_secs = time.perf_counter() - started
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        self.assertEqual(len(idx), 5000)

        started = time.perf_counter()
        hits = _run_queries(idx, 100000)
        query_secs = time.perf_counter() - started
        self.assertGreater(hits, 0)

        snapshot = idx.snapshot()
        self.assertEqual(len(snapshot), 5000)
        self.assertEqual(snapshot[0]["session_id"], "s-04999")
        print("\n[bench] sessions=%d upsert_total=%.3fs queries=100000 "
              "query_total=%.3fs qps=%.0f hits=%d mem_current=%.2fMiB "
              "mem_peak=%.2fMiB per_session=%.0fB at=%s"
              % (len(idx), build_secs, query_secs,
                 100000.0 / query_secs if query_secs else 0.0, hits,
                 current / _MIB, peak / _MIB,
                 float(current) / len(idx),
                 time.strftime("%Y-%m-%d %H:%M:%S")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
