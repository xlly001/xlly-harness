# -*- coding: utf-8 -*-
"""lesson_store 回归：只追加、与 failure_ledger 的边界、字段、检索、空值、i18n。

运行（Windows 实跑）：
    cd xlly-harness
    python -m unittest tests.lesson_store_test -v
    python tests/lesson_store_test.py
    python -O -m unittest tests.lesson_store_test -v

覆盖：
  · 同 subject 写 3 条后历史长度仍为 3，原条目逐字段不变；
  · first_at 固定、last_at 前进、occurrences 是聚合视图而非原地改历史；
  · 模块不 import time、不实现冷却/重试、不用 round()；
  · evidence 空元组、tags=None 与 frozenset() 严格分开；
  · 时间戳由调用方注入，回拨拒绝且不追加；
  · recall 每条命中带 score / matched_by / evidence，低于阈值返回
    below_threshold 空列表；三通道同为词级覆盖率（0..10000），
    排序用**有意的类别先验**而非「不可比」，keyword 满分也排在 subject 之后；
  · 中文二元组不重复计入分母：「连接超时」= 3 个词，部分重合 1/3 = 3333；
  · recall("") 返回 empty_query，recall(None) 抛 TypeError；
  · i18n 10 语种齐全、占位符跨语种一致、helper 首参叫 msg_key；
  · 模块 ≤1200 行、单函数 ≤120 行、零第三方依赖、测试无裸 assert。

被测模块无 I/O；仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import ast
import atexit
import inspect
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from dataclasses import fields as dataclass_fields

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-lesson-store-")
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import lesson_store as LS  # noqa: E402

MODULE_PATH = os.path.abspath(LS.__file__)
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::[^{}]*)?\}")
_DUMMY = {
    "subject": "svc", "count": 2, "query": "q", "considered": 2, "dropped": 1,
    "min_score": 6000, "occurrences": 1, "first_at": 1, "last_at": 2,
    "at": 1, "value": "v",
}


def fresh():
    """每个用例一个全新内存库，避免跨用例状态残留。"""
    return LS.LessonStore()


def add(store, subject="svc", at=1.0, **kwargs):
    """追加一条合法教训；只覆盖调用方显式给出的字段。"""
    data = {
        "symptom": "connection reset",
        "cause": "proxy not running",
        "fix": "start proxy first",
    }
    data.update(kwargs)
    return store.append(subject, at=at, **data)


class AppendOnlyTest(unittest.TestCase):
    """同一 subject 允许多条，写入只追加、不改写历史。"""

    def test_three_records_same_subject_keep_history_length(self):
        store = fresh()
        for index, at in enumerate((1.0, 2.0, 3.0), start=1):
            result = add(store, at=at, symptom="symptom-%d" % index)
            self.assertTrue(result.ok)
            self.assertEqual(result.reason, LS.REASON_APPENDED)
            self.assertEqual(result.history_length, index)
        self.assertEqual(len(store), 3)
        self.assertEqual(len(store.history()), 3)
        self.assertEqual([item.occurrences for item in store.history()],
                         [1, 2, 3])

    def test_original_entry_fields_unchanged_after_more_appends(self):
        store = fresh()
        add(store, at=1.0, evidence=("log:1",), tags=frozenset({"timeout"}))
        before = store.history()[0]
        before_dict = before.to_dict()
        add(store, at=2.0)
        add(store, at=3.0)
        after = store.history()[0]
        self.assertEqual(after, before)
        self.assertEqual(after.to_dict(), before_dict)
        for item in dataclass_fields(LS.LessonEntry):
            self.assertEqual(getattr(after, item.name),
                             getattr(before, item.name), item.name)

    def test_history_grows_by_exact_prefix(self):
        store = fresh()
        add(store, at=1.0)
        first = store.history()
        add(store, at=2.0)
        second = store.history()
        self.assertEqual(len(second), len(first) + 1)
        self.assertEqual(second[:len(first)], first)

    def test_first_at_fixed_while_last_at_advances(self):
        store = fresh()
        for at in (5.0, 9.0, 12.0):
            add(store, at=at)
        history = store.history()
        self.assertEqual([item.first_at for item in history], [5.0, 5.0, 5.0])
        self.assertEqual([item.last_at for item in history], [5.0, 9.0, 12.0])
        summary = store.summary("svc")
        self.assertEqual(summary.first_at, 5.0)
        self.assertEqual(summary.last_at, 12.0)
        self.assertEqual(summary.occurrences, 3)

    def test_summary_changes_but_history_records_do_not(self):
        store = fresh()
        add(store, at=1.0)
        before_history = [item.to_dict() for item in store.history()]
        before_summary = store.summary("svc")
        self.assertEqual(before_summary.occurrences, 1)
        add(store, at=2.0)
        after_summary = store.summary("svc")
        self.assertEqual(after_summary.occurrences, 2)
        self.assertNotEqual(before_summary.occurrences, after_summary.occurrences)
        self.assertEqual([item.to_dict() for item in store.history()[:1]],
                         before_history)
        self.assertEqual(store.history()[0].occurrences, 1)

    def test_snapshot_is_detached_and_deterministic(self):
        store = fresh()
        add(store, at=1.0)
        add(store, at=2.0)
        first = store.snapshot()
        second = store.snapshot()
        self.assertEqual(first, second)
        self.assertEqual(json.dumps(first, sort_keys=True),
                         json.dumps(second, sort_keys=True))
        first["svc"][0]["symptom"] = "mutated"
        self.assertEqual(store.history()[0].symptom, "connection reset")


class BoundaryTest(unittest.TestCase):
    """与 failure_ledger 的边界：只管内容，不管次数/冷却/重试。"""

    def test_docstring_states_failure_ledger_boundary(self):
        doc = LS.__doc__ or ""
        self.assertIn("failure_ledger", doc)
        self.assertIn("冷却", doc)
        self.assertIn("重试", doc)
        self.assertIn("内容", doc)

    def test_module_never_imports_time(self):
        self.assertNotIn("time", vars(LS))
        self.assertFalse(hasattr(LS, "time"))
        module_names = [name for name, _ in inspect.getmembers(LS, inspect.ismodule)]
        self.assertNotIn("time", module_names)
        source = inspect.getsource(LS)
        self.assertNotIn("import time", source)
        self.assertNotIn("from time", source)

    def test_no_cooldown_or_retry_surface(self):
        store = fresh()
        for name in ("status", "prune", "reset", "cooldown", "retry", "ready"):
            self.assertFalse(hasattr(store, name), name)

    def test_no_round_call(self):
        self.assertNotIn("round(", inspect.getsource(LS))

    def test_no_platform_branch(self):
        source = inspect.getsource(LS)
        self.assertNotIn("os.name", source)
        self.assertNotIn("platform.system", source)


class FieldTest(unittest.TestCase):
    """记录字段、两类空值、严格类型校验。"""

    def test_defaults_are_empty_evidence_and_undeclared_tags(self):
        store = fresh()
        self.assertTrue(add(store, at=1.0).ok)
        entry = store.history()[0]
        self.assertEqual(entry.evidence, ())
        self.assertIsNone(entry.tags)

    def test_entry_field_set_matches_contract(self):
        names = {item.name for item in dataclass_fields(LS.LessonEntry)}
        self.assertEqual(names, {
            "subject", "symptom", "cause", "fix", "evidence", "tags",
            "first_at", "last_at", "occurrences",
        })

    def test_occurrences_docstring_says_snapshot_not_frequency(self):
        """``occurrences`` 同名不同义：条目上是快照，聚合上才是最终次数。"""
        doc = LS.LessonEntry.__doc__ or ""
        self.assertIn("写入当时的历史快照", doc)
        self.assertIn("不是该条目的频次", doc)
        self.assertIn("求本字段之和没有意义", doc)
        self.assertIn("1+2+3=6", doc)

    def test_none_tags_differs_from_empty_frozenset(self):
        undeclared = fresh()
        add(undeclared, subject="same", at=1.0, tags=None)
        explicit = fresh()
        add(explicit, subject="same", at=1.0, tags=frozenset())
        self.assertIsNone(undeclared.history()[0].tags)
        self.assertEqual(explicit.history()[0].tags, frozenset())
        self.assertIsNotNone(explicit.history()[0].tags)
        self.assertNotEqual(undeclared.snapshot(), explicit.snapshot())
        self.assertIsNone(undeclared.snapshot()["same"][0]["tags"])
        self.assertEqual(explicit.snapshot()["same"][0]["tags"], [])

    def test_later_declared_tags_do_not_erase_earlier_declaration(self):
        store = fresh()
        add(store, at=1.0, tags=frozenset({"timeout"}))
        add(store, at=2.0, tags=None)
        self.assertEqual(store.summary("svc").tags, frozenset({"timeout"}))
        add(store, at=3.0, tags=frozenset())
        self.assertEqual(store.summary("svc").tags, frozenset())

    def test_tags_must_be_frozenset(self):
        store = fresh()
        for bad in ({"timeout"}, ["timeout"], "timeout", 1):
            result = add(store, at=1.0, tags=bad)
            self.assertFalse(result.ok, repr(bad))
            self.assertEqual(result.reason, LS.REASON_BAD_TAGS)
        self.assertEqual(len(store), 0)

    def test_evidence_must_be_tuple_of_nonempty_strings(self):
        store = fresh()
        for bad in (["log:1"], "log:1", (1,), ("",), ("  ",), None):
            result = add(store, at=1.0, evidence=bad)
            self.assertFalse(result.ok, repr(bad))
            self.assertEqual(result.reason, LS.REASON_BAD_EVIDENCE)
        self.assertEqual(len(store), 0)

    def test_empty_text_fields_rejected(self):
        cases = (
            ("subject", {"subject": ""}),
            ("symptom", {"symptom": "   "}),
            ("cause", {"cause": ""}),
            ("fix", {"fix": "\t"}),
        )
        for expected, override in cases:
            store = fresh()
            result = add(store, at=1.0, **override)
            self.assertFalse(result.ok)
            self.assertEqual(result.reason, "bad_" + expected)
            self.assertEqual(len(store), 0)

    def test_timestamp_must_be_finite_number_not_bool(self):
        for bad in (True, "1", None, float("nan"), float("inf")):
            store = fresh()
            result = add(store, at=bad)
            self.assertFalse(result.ok, repr(bad))
            self.assertEqual(result.reason, LS.REASON_BAD_AT)
            self.assertEqual(len(store), 0)

    def test_clock_backwards_refused_without_append(self):
        store = fresh()
        add(store, at=5.0)
        before = store.history()
        result = add(store, at=4.0)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, LS.REASON_CLOCK_BACKWARDS)
        self.assertEqual(result.entry, None)
        self.assertEqual(result.history_length, len(before))
        self.assertEqual(result.message_key,
                         LS.MESSAGE_KEYS[LS.REASON_CLOCK_BACKWARDS])
        self.assertEqual(store.history(), before)
        self.assertEqual(len(store), 1)
        corrected = add(store, at=5.0)
        self.assertTrue(corrected.ok)
        self.assertEqual(corrected.occurrences, 2)
        self.assertEqual(len(store), 2)

    def test_direct_entry_construction_is_validated(self):
        with self.assertRaises(LS.LessonConfigError):
            LS.LessonEntry(subject="", symptom="s", cause="c", fix="f",
                           first_at=1.0, last_at=1.0, occurrences=1)
        with self.assertRaises(LS.LessonConfigError):
            LS.LessonEntry(subject="s", symptom="s", cause="c", fix="f",
                           first_at=1.0, last_at=1.0, occurrences=1,
                           tags={"x"})

    def test_evidence_and_tags_roundtrip(self):
        store = fresh()
        add(store, at=1.0, evidence=("log:1", "trace:2"),
            tags=frozenset({"timeout", "proxy"}))
        entry = store.history()[0]
        self.assertEqual(entry.evidence, ("log:1", "trace:2"))
        self.assertEqual(entry.tags, frozenset({"timeout", "proxy"}))
        self.assertEqual(entry.to_dict()["tags"], ["proxy", "timeout"])


class RecallTest(unittest.TestCase):
    """检索必须带分数、命中方式、证据；低于阈值不硬凑。"""

    def test_tag_hit_carries_score_kind_and_evidence(self):
        store = fresh()
        add(store, subject="proxy", at=1.0, tags=frozenset({"timeout"}),
            evidence=("log: connection reset",))
        result = store.recall("timeout")
        self.assertTrue(result.ok)
        self.assertEqual(result.reason, LS.REASON_OK)
        self.assertEqual(len(result.hits), 1)
        hit = result.hits[0]
        self.assertEqual(hit.subject, "proxy")
        self.assertEqual(hit.matched_by, "tag")
        self.assertEqual(hit.score, LS.SCORE_SCALE)
        self.assertEqual(hit.evidence, ("log: connection reset",))
        self.assertEqual(hit.entry.fix, "start proxy first")

    def test_subject_hit(self):
        store = fresh()
        add(store, subject="proxy_timeout", at=1.0, symptom="x")
        hit = store.recall("proxy").hits[0]
        self.assertEqual(hit.matched_by, "subject")
        self.assertEqual(hit.score, LS.SCORE_SCALE)

    def test_keyword_hit_needs_enough_coverage(self):
        store = fresh()
        add(store, subject="network", at=1.0, symptom="connection timeout",
            cause="routes stale", fix="refresh routes")
        result = store.recall("connection timeout")
        self.assertEqual(result.reason, LS.REASON_OK)
        hit = result.hits[0]
        self.assertEqual(hit.matched_by, "keyword")
        self.assertEqual(hit.score, LS.SCORE_SCALE)

    def test_below_threshold_returns_empty_list_and_reason(self):
        store = fresh()
        add(store, subject="network", at=1.0, symptom="connection timeout")
        result = store.recall("timeout retry")
        self.assertTrue(result.ok)
        self.assertEqual(result.hits, ())
        self.assertEqual(result.reason, LS.REASON_BELOW_THRESHOLD)
        self.assertEqual(result.considered, 1)
        self.assertEqual(result.dropped, 1)

    def test_custom_threshold_can_accept_weak_keyword(self):
        store = fresh()
        add(store, subject="network", at=1.0, symptom="connection timeout")
        result = store.recall("timeout retry", min_score=4000)
        self.assertEqual(result.reason, LS.REASON_OK)
        self.assertEqual(result.hits[0].score, 5000)

    def test_chinese_phrase_hits_keyword_channel(self):
        store = fresh()
        add(store, subject="代理故障", at=1.0,
            symptom="连接超时后代理退出", cause="代理进程没有启动",
            fix="先启动代理再重试")
        result = store.recall("连接超时")
        self.assertEqual(result.reason, LS.REASON_OK)
        hit = result.hits[0]
        self.assertEqual(hit.matched_by, "keyword")
        self.assertEqual(hit.score, LS.SCORE_SCALE)

    def test_chinese_two_char_query_hits_keyword_channel(self):
        store = fresh()
        add(store, subject="proxy-fault", at=1.0,
            symptom="连接超时后代理退出", cause="代理进程没有启动",
            fix="先启动代理再重试")
        result = store.recall("代理")
        self.assertEqual(result.reason, LS.REASON_OK)
        hit = result.hits[0]
        self.assertEqual(hit.matched_by, "keyword")
        self.assertEqual(hit.score, LS.SCORE_SCALE)

    def test_chinese_partial_overlap_is_honestly_below_threshold(self):
        store = fresh()
        add(store, subject="proxy-fault", at=1.0,
            symptom="连接被重置", cause="代理进程没有启动",
            fix="先启动代理再重试")
        result = store.recall("连接超时")
        self.assertEqual(result.hits, ())
        self.assertEqual(result.reason, LS.REASON_BELOW_THRESHOLD)
        self.assertEqual(result.considered, 1)
        self.assertEqual(result.dropped, 1)

    def test_chinese_bigrams_do_not_inflate_the_denominator(self):
        """「连接超时」是 3 个检索词（三个二元组），不是「整段 + 三个二元组」4 个。"""
        self.assertEqual(LS._keyword_terms(("连接超时",)),
                         ("连接", "接超", "超时"))
        self.assertEqual(len(LS._keyword_terms(("连接超时",))), 3)
        self.assertEqual(LS._keyword_terms(("timeout",)), ("timeout",))
        self.assertEqual(LS._keyword_terms(()), ())

    def test_chinese_partial_overlap_score_is_3333(self):
        """「连接超时」查「连接被重置」：共享 1 个二元组 / 3 个 → 3333。

        默认阈值 6000 下走 ``below_threshold``；把阈值降到 0 才看得到分数，
        证明低分来自覆盖率不足，而不是计分坏了。
        """
        store = fresh()
        add(store, subject="proxy-fault", at=1.0,
            symptom="连接被重置", cause="c", fix="f")
        hit = store.recall("连接超时", min_score=0).hits[0]
        self.assertEqual(hit.matched_by, "keyword")
        self.assertEqual(hit.score, 3333)
        self.assertEqual(store.recall("连接超时").reason,
                         LS.REASON_BELOW_THRESHOLD)

    def test_chinese_reverse_query_score_is_2500(self):
        """反查：5 字查询「连接被重置」拆 4 个二元组，正文只有「连接」→ 2500。"""
        store = fresh()
        add(store, subject="proxy-fault", at=1.0,
            symptom="连接超时", cause="c", fix="f")
        hit = store.recall("连接被重置", min_score=0).hits[0]
        self.assertEqual(hit.matched_by, "keyword")
        self.assertEqual(hit.score, 2500)
        self.assertEqual(store.recall("连接被重置").reason,
                         LS.REASON_BELOW_THRESHOLD)

    def test_documented_3333_threshold_is_the_accept_boundary(self):
        """docstring 给出的 3333 必须真能放行弱重合，3334 必须拒绝。"""
        store = fresh()
        add(store, subject="proxy-fault", at=1.0,
            symptom="连接被重置", cause="c", fix="f")
        accepted = store.recall("连接超时", min_score=3333)
        self.assertEqual(accepted.reason, LS.REASON_OK)
        self.assertEqual(accepted.hits[0].score, 3333)
        self.assertEqual(store.recall("连接超时", min_score=3334).reason,
                         LS.REASON_BELOW_THRESHOLD)

    def test_chinese_unrelated_query_does_not_match(self):
        store = fresh()
        add(store, subject="proxy-fault", at=1.0,
            symptom="连接超时后代理退出", cause="代理进程没有启动",
            fix="先启动代理再重试")
        result = store.recall("磁盘写满")
        self.assertEqual(result.hits, ())
        self.assertEqual(result.reason, LS.REASON_NO_MATCH)

    def test_score_orders_candidates_within_same_category(self):
        store = fresh()
        add(store, subject="alpha beta", at=1.0, symptom="x")
        add(store, subject="alpha", at=2.0, symptom="y")
        result = store.recall("alpha beta gamma", min_score=0)
        self.assertEqual([hit.matched_by for hit in result.hits],
                         ["subject", "subject"])
        self.assertEqual([hit.score for hit in result.hits], [6666, 3333])
        self.assertEqual([hit.subject for hit in result.hits],
                         ["alpha beta", "alpha"])

    def test_no_match_reason(self):
        store = fresh()
        add(store, subject="network", at=1.0, symptom="connection timeout")
        result = store.recall("zzz")
        self.assertEqual(result.hits, ())
        self.assertEqual(result.reason, LS.REASON_NO_MATCH)
        self.assertEqual(result.considered, 0)
        self.assertEqual(result.dropped, 0)

    def test_empty_store_reason(self):
        result = fresh().recall("timeout")
        self.assertEqual(result.hits, ())
        self.assertEqual(result.reason, LS.REASON_EMPTY_STORE)

    def test_category_prior_beats_higher_keyword_score(self):
        """keyword 满分排在 subject/tag 次分之后，理由是**有意的类别先验**。

        三个通道都是检索词级覆盖率，同处 0..10000 区间（下面逐条断言），
        所以这里的顺序不是「量纲不同不可比」，而是 :data:`MATCH_RANK` 写死的
        优先序。若将来改成纯分数排序，必须先重做三通道标定。
        """
        store = fresh()
        add(store, subject="run_shell timeout", at=1.0, symptom="a",
            cause="b", fix="c")
        add(store, subject="proxy", at=2.0, symptom="d",
            tags=frozenset({"timeout", "retry"}))
        add(store, subject="network", at=3.0, symptom="timeout retry run",
            cause="e", fix="f")
        result = store.recall("timeout retry run", min_score=0)
        self.assertEqual([hit.matched_by for hit in result.hits],
                         ["subject", "tag", "keyword"])
        self.assertEqual([hit.score for hit in result.hits],
                         [6666, 6666, LS.SCORE_SCALE])
        self.assertGreater(result.hits[2].score, result.hits[0].score)
        for hit in result.hits:
            self.assertGreaterEqual(hit.score, 0, hit.subject)
            self.assertLessEqual(hit.score, LS.SCORE_SCALE, hit.subject)
        self.assertLess(LS.MATCH_RANK["subject"], LS.MATCH_RANK["tag"])
        self.assertLess(LS.MATCH_RANK["tag"], LS.MATCH_RANK["keyword"])

    def test_three_channels_share_term_level_coverage_ruler(self):
        """三个通道同尺：命中检索词数 / 检索词总数，同一查询得同一分数。"""
        query = "alpha beta gamma"
        subject_store = fresh()
        add(subject_store, subject="alpha beta", at=1.0, symptom="x")
        tag_store = fresh()
        add(tag_store, subject="svc", at=1.0, symptom="x",
            tags=frozenset({"alpha", "beta"}))
        keyword_store = fresh()
        add(keyword_store, subject="svc", at=1.0, symptom="alpha beta",
            cause="x", fix="y")
        readings = []
        for store in (subject_store, tag_store, keyword_store):
            hit = store.recall(query, min_score=0).hits[0]
            readings.append((hit.matched_by, hit.score))
        self.assertEqual(readings, [("subject", 6666), ("tag", 6666),
                                    ("keyword", 6666)])

    def test_evidence_is_aggregated_across_history(self):
        store = fresh()
        add(store, subject="proxy", at=1.0, tags=frozenset({"timeout"}),
            evidence=("log:1", "trace:1"))
        add(store, subject="proxy", at=2.0, tags=frozenset({"timeout"}),
            evidence=("log:2", "log:1"))
        hit = store.recall("timeout").hits[0]
        self.assertEqual(hit.evidence, ("log:1", "trace:1", "log:2"))
        self.assertEqual(hit.occurrences, 2)

    def test_empty_evidence_stays_empty_tuple(self):
        store = fresh()
        add(store, subject="proxy", at=1.0, tags=frozenset({"timeout"}))
        hit = store.recall("timeout").hits[0]
        self.assertEqual(hit.evidence, ())
        self.assertIsInstance(hit.evidence, tuple)

    def test_scores_are_integer_basis_points(self):
        store = fresh()
        add(store, subject="proxy", at=1.0, tags=frozenset({"timeout"}))
        result = store.recall("timeout", min_score=0)
        for hit in result.hits:
            self.assertIsInstance(hit.score, int)
            self.assertNotIsInstance(hit.score, bool)
            self.assertGreater(hit.score, 0)
            self.assertLessEqual(hit.score, LS.SCORE_SCALE)

    def test_hits_are_deterministic(self):
        store = fresh()
        add(store, subject="b", at=1.0, tags=frozenset({"timeout"}))
        add(store, subject="a", at=2.0, tags=frozenset({"timeout"}))
        first = store.recall("timeout", min_score=0)
        second = store.recall("timeout", min_score=0)
        self.assertEqual(first.hits, second.hits)
        self.assertEqual([hit.subject for hit in first.hits], ["a", "b"])


class NoneVsEmptyTest(unittest.TestCase):
    """``recall("")`` 与 ``recall(None)`` 必须是两件事。"""

    def test_empty_string_is_empty_query(self):
        result = fresh().recall("")
        self.assertTrue(result.ok)
        self.assertEqual(result.hits, ())
        self.assertEqual(result.reason, LS.REASON_EMPTY_QUERY)

    def test_whitespace_and_punctuation_are_empty_query(self):
        for query in ("   ", "\t\n", "!!!", "---", "。。。", "；：、—"):
            result = fresh().recall(query)
            self.assertEqual(result.reason, LS.REASON_EMPTY_QUERY, repr(query))

    def test_empty_or_punctuation_query_never_divides_by_zero(self):
        """空检索词在计分前就被拦下：不崩、没有 0/0、也没有吞 ZeroDivisionError。

        库里有一条真实教训时也必须返回 ``empty_query``，不能被当成「查全部」。
        """
        store = fresh()
        add(store, subject="proxy", at=1.0, tags=frozenset({"timeout"}))
        for query in ("", "。。。", "!!!", "   ", "；：、—"):
            result = store.recall(query)
            self.assertTrue(result.ok, repr(query))
            self.assertEqual(result.reason, LS.REASON_EMPTY_QUERY, repr(query))
            self.assertEqual(result.hits, (), repr(query))
            self.assertEqual(result.considered, 0, repr(query))
        # 不是靠 try/except ZeroDivisionError 兜着（那样错误原因就丢了）：
        # 全模块的 except 子句里不许出现 ZeroDivisionError。
        with open(MODULE_PATH, "r", encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        guarded = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                caught = ast.unparse(node.type) if node.type else "<bare>"
                if "ZeroDivisionError" in caught:
                    guarded.append((node.lineno, caught))
        self.assertEqual(guarded, [])

    def test_none_query_raises_type_error(self):
        with self.assertRaises(TypeError):
            fresh().recall(None)

    def test_non_string_query_raises_type_error(self):
        for query in (123, 1.5, b"timeout", ["timeout"]):
            with self.assertRaises(TypeError):
                fresh().recall(query)

    def test_bad_min_score_raises_config_error(self):
        for bad in (True, -1, LS.SCORE_SCALE + 1, 1.5, "6000", None):
            with self.assertRaises(LS.LessonConfigError):
                fresh().recall("timeout", min_score=bad)

    def test_zero_threshold_accepts_all_but_none_is_not_zero(self):
        store = fresh()
        add(store, subject="network", at=1.0, symptom="connection timeout")
        accepted = store.recall("timeout retry", min_score=0)
        self.assertEqual(accepted.reason, LS.REASON_OK)
        self.assertEqual(accepted.hits[0].score, 5000)
        with self.assertRaises(LS.LessonConfigError):
            store.recall("timeout retry", min_score=None)

    def test_empty_query_is_not_treated_as_recall_all(self):
        store = fresh()
        add(store, subject="proxy", at=1.0, tags=frozenset({"timeout"}))
        self.assertEqual(store.recall("").hits, ())
        self.assertEqual(store.recall("").reason, LS.REASON_EMPTY_QUERY)


class I18nTest(unittest.TestCase):
    """10 语种词条齐全、占位符一致、helper 首参不叫 key。"""

    def test_language_keys_are_the_ten_presets(self):
        self.assertEqual(tuple(LS.LANG_KEYS),
                         ("zh", "en", "ja", "ko", "es", "fr", "de", "ru",
                          "pt", "zh-TW"))
        self.assertEqual(len(LS.LANG_KEYS), 10)
        self.assertEqual(len(set(LS.LANG_KEYS)), 10)

    def test_every_entry_has_all_languages_and_same_placeholders(self):
        for msg_key, entry in LS.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(LS.LANG_KEYS), msg_key)
            for lang in LS.LANG_KEYS:
                self.assertTrue(entry[lang].strip(), (msg_key, lang))
            baseline = frozenset(_PLACEHOLDER_RE.findall(entry["zh"]))
            for lang in LS.LANG_KEYS:
                self.assertEqual(
                    frozenset(_PLACEHOLDER_RE.findall(entry[lang])),
                    baseline, (msg_key, lang))

    def test_message_keys_cover_all_reasons(self):
        self.assertEqual(set(LS.MESSAGE_KEYS), set(LS.REASON_CODES))
        for reason, msg_key in LS.MESSAGE_KEYS.items():
            self.assertIn(msg_key, LS.I18N_ENTRIES, reason)

    def test_helper_first_parameter_is_not_key(self):
        params = list(inspect.signature(LS.format_message).parameters)
        self.assertEqual(params[0], "msg_key")
        self.assertNotIn("key", params)

    def test_format_message_renders_every_language(self):
        for msg_key, entry in LS.I18N_ENTRIES.items():
            for lang in LS.LANG_KEYS:
                names = _PLACEHOLDER_RE.findall(entry[lang])
                params = {name: _DUMMY.get(name, "x") for name in names}
                text = LS.format_message(msg_key, lang, **params)
                self.assertNotEqual(text, msg_key, (msg_key, lang))
                self.assertNotIn("{", text, (msg_key, lang))

    def test_format_message_fallbacks(self):
        self.assertEqual(LS.format_message("no.such.key", "en"), "no.such.key")
        msg_key = LS.MESSAGE_KEYS[LS.REASON_OK]
        zh_text = LS.format_message(msg_key, "zh", query="q", count=1)
        fallback = LS.format_message(msg_key, "xx", query="q", count=1)
        self.assertEqual(fallback, zh_text)
        self.assertEqual(LS.format_message(123, "zh"), "")


class BudgetAndSourceTest(unittest.TestCase):
    """模块预算、依赖面与测试自身的裸 assert 检查。"""

    def _tree(self, path):
        with open(path, "r", encoding="utf-8") as handle:
            return ast.parse(handle.read())

    def test_module_under_line_limit(self):
        with open(MODULE_PATH, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertLessEqual(len(lines), 1200)

    def test_every_function_under_line_limit(self):
        tree = self._tree(MODULE_PATH)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = node.end_lineno - node.lineno + 1
                self.assertLessEqual(span, 120, node.name)

    def test_only_standard_library_imports(self):
        allowed = {"__future__", "math", "re", "dataclasses", "typing"}
        tree = self._tree(MODULE_PATH)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], allowed, alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split(".")[0], allowed, node.module)

    def test_test_file_has_no_bare_assert_statement(self):
        tree = self._tree(os.path.abspath(__file__))
        bare = [node.lineno for node in ast.walk(tree)
                if isinstance(node, ast.Assert)]
        self.assertEqual(bare, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
