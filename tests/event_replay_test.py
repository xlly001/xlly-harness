# -*- coding: utf-8 -*-
"""``core/event_replay`` 回归：只读回放 + 三种时间戳形态 + 乱序两态 + 确定性。

运行：
    python -m unittest tests.event_replay_test -v
    python tests/event_replay_test.py

覆盖要点：
  · ``(ts, seq)`` 排序；同一时刻缺 seq 时保留输入相对顺序并记 ``order_inferred``；
  · ``seq`` 重复如实上报、两条都保留（不去重）；
  · 三种时间戳形态：带偏移（转 UTC 后比较）、naive（不假设本地时区）、
    解析失败/缺失（不丢弃、不回填当前时间）；
  · ``strict`` 两态：ts 回退抛结构化错误 / 记录 ``out_of_order``；
  · 缺口按 ``seq_start`` 给出区间；``seq_start`` 必须显式给；
  · 未知类型保留原事件、只计数并列名；
  · 空输入、单事件、全 naive、全非法；
  · 两个不同 ``PYTHONHASHSEED`` 的子进程输出逐字节一致；
  · ``ts: None``（值非法）与缺 ``ts`` 键（缺字段）结论不同；
  · i18n：词条十语种齐全、占位符跨语种一致、辅助函数首参名为 ``msg_key``；
  · 源码纪律：无平台分支、不 import 事件总线/会话管理、行数上限达标。

被测模块无 I/O；仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import ast
import atexit
import copy
import inspect
import json
import os
import shutil
import string
import subprocess
import sys
import tempfile
import unittest
from collections import UserDict

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-event-replay-")
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import i18n as I18N  # noqa: E402
from xlly_harness.core import event_replay as ER  # noqa: E402

_MISSING = object()


def _ev(ts=_MISSING, seq=_MISSING, type="goal.step"):
    """构造事件；``_MISSING`` 表示「键不存在」，与 ``None`` 严格区分。"""
    event = {}
    if ts is not _MISSING:
        event["ts"] = ts
    if seq is not _MISSING:
        event["seq"] = seq
    if type is not _MISSING:
        event["type"] = type
    return event


def _indices(result):
    return [e.index for e in result.events]


def _gaps(result):
    return [(g.start, g.end) for g in result.gaps]


class ParseTsTest(unittest.TestCase):
    def test_offset_and_utc_are_the_same_instant(self):
        offset = ER.parse_ts("2026-11-10T11:30:00.000000+08:00")
        utc = ER.parse_ts("2026-11-10T03:30:00.000000+00:00")
        self.assertEqual(offset.status, ER.STATUS_OK)
        self.assertEqual(utc.status, ER.STATUS_OK)
        self.assertEqual(offset.instant, utc.instant)

    def test_offset_is_normalised_to_utc_text(self):
        parsed = ER.parse_ts("2026-11-10T11:30:00+08:00")
        self.assertTrue(parsed.text.startswith("2026-11-10T03:30:00"),
                        msg=parsed.text)
        self.assertTrue(parsed.text.endswith("+00:00"), msg=parsed.text)

    def test_naive_is_marked_and_not_assumed_local(self):
        parsed = ER.parse_ts("2026-11-10T09:00:00")
        self.assertEqual(parsed.status, ER.STATUS_TZ_NAIVE)
        self.assertIsNone(parsed.instant)

    def test_z_suffix_is_utc(self):
        parsed = ER.parse_ts("2026-11-10T03:30:00Z")
        self.assertEqual(parsed.status, ER.STATUS_OK)
        self.assertEqual(parsed.text, "2026-11-10T03:30:00+00:00")

    def test_none_is_invalid_value(self):
        parsed = ER.parse_ts(None)
        self.assertEqual(parsed.status, ER.STATUS_TS_INVALID)
        self.assertEqual(parsed.reason, ER.TS_REASON_INVALID)

    def test_string_number_is_rejected(self):
        parsed = ER.parse_ts("1700000000")
        self.assertEqual(parsed.status, ER.STATUS_TS_INVALID)

    def test_numeric_epoch_is_utc(self):
        parsed = ER.parse_ts(1700000000)
        self.assertEqual(parsed.status, ER.STATUS_OK)
        self.assertEqual(parsed.text, "2023-11-14T22:13:20+00:00")

    def test_bool_is_rejected(self):
        self.assertEqual(ER.parse_ts(True).status, ER.STATUS_TS_INVALID)

    def test_nan_and_infinity_are_rejected(self):
        self.assertEqual(ER.parse_ts(float("nan")).status, ER.STATUS_TS_INVALID)
        self.assertEqual(ER.parse_ts(float("inf")).status, ER.STATUS_TS_INVALID)

    def test_naive_datetime_object_is_marked(self):
        from datetime import datetime
        parsed = ER.parse_ts(datetime(2026, 11, 10, 9, 0, 0))
        self.assertEqual(parsed.status, ER.STATUS_TZ_NAIVE)

    def test_empty_string_is_invalid(self):
        self.assertEqual(ER.parse_ts("   ").status, ER.STATUS_TS_INVALID)


class OrderingTest(unittest.TestCase):
    def test_sorted_by_ts_then_seq(self):
        events = [
            _ev("2026-11-10T03:00:00+00:00", 2),
            _ev("2026-11-10T01:00:00+00:00", 1),
        ]
        result = ER.replay(events, seq_start=1)
        self.assertEqual(_indices(result), [1, 0])
        self.assertEqual(result.stats.ordered, 2)

    def test_same_ts_is_sorted_by_seq(self):
        ts = "2026-11-10T03:00:00+00:00"
        result = ER.replay([_ev(ts, 2), _ev(ts, 1)], seq_start=1)
        self.assertEqual(_indices(result), [1, 0])
        self.assertFalse(result.has_order_inferred)

    def test_same_ts_missing_seq_keeps_input_order(self):
        ts = "2026-11-10T03:00:00+00:00"
        result = ER.replay([_ev(ts), _ev(ts, 0)], seq_start=1)
        self.assertEqual(_indices(result), [0, 1])
        self.assertEqual(len(result.order_inferred), 1)

    def test_order_inferred_marks_the_pair(self):
        ts = "2026-11-10T03:00:00+00:00"
        result = ER.replay([_ev(ts, 5), _ev(ts)], seq_start=1)
        pair = result.order_inferred[0]
        self.assertEqual((pair.left_index, pair.right_index), (0, 1))
        self.assertEqual(pair.ts_utc, ts)
        self.assertTrue(result.has_order_inferred)

    def test_naive_events_come_after_ordered(self):
        result = ER.replay(
            [_ev("2026-11-10T09:00:00"), _ev("2026-11-10T03:00:00+00:00", 1)],
            seq_start=1)
        self.assertEqual(_indices(result), [1, 0])
        self.assertEqual(len(result.tz_naive), 1)
        self.assertTrue(result.events[1].ts_status == ER.STATUS_TZ_NAIVE)

    def test_invalid_events_come_after_naive(self):
        result = ER.replay(
            [_ev("nope"), _ev("2026-11-10T09:00:00"),
             _ev("2026-11-10T03:00:00+00:00", 1)],
            seq_start=1)
        self.assertEqual(_indices(result), [2, 1, 0])

    def test_index_is_original_position(self):
        result = ER.replay(
            [_ev("2026-11-10T05:00:00+00:00", 1),
             _ev("2026-11-10T04:00:00+00:00", 2)],
            seq_start=1)
        self.assertEqual(result.events[0].index, 1)
        self.assertEqual(result.events[1].index, 0)

    def test_input_order_restores_original_sequence(self):
        events = [
            _ev("2026-11-10T05:00:00+00:00", 1),
            _ev("2026-11-10T04:00:00+00:00", 2),
            _ev("2026-11-10T06:00:00+00:00", 3),
        ]
        result = ER.replay(events, seq_start=1)
        self.assertEqual([e.index for e in result.input_order()], [0, 1, 2])

    def test_reordered_flag_reports_replay_vs_input(self):
        ordered = ER.replay([_ev("2026-11-10T04:00:00+00:00", 1),
                             _ev("2026-11-10T05:00:00+00:00", 2)], seq_start=1)
        self.assertFalse(ordered.reordered)
        shuffled = ER.replay([_ev("2026-11-10T05:00:00+00:00", 2),
                              _ev("2026-11-10T04:00:00+00:00", 1)], seq_start=1)
        self.assertTrue(shuffled.reordered)


class TimestampFormsTest(unittest.TestCase):
    def test_offset_and_utc_sort_by_real_instant_not_text(self):
        # 字面上 "11:30+08:00" > "04:00+00:00"，但真实时刻是 03:30Z < 04:00Z。
        events = [
            _ev("2026-11-10T11:30:00+08:00", 1),
            _ev("2026-11-10T04:00:00+00:00", 2),
        ]
        result = ER.replay(events, seq_start=1)
        self.assertEqual(_indices(result), [0, 1])
        self.assertEqual(result.events[0].ts_utc, "2026-11-10T03:30:00+00:00")

    def test_naive_pair_is_not_reordered(self):
        events = [_ev("2026-11-10T09:00:00"), _ev("2026-11-10T08:00:00")]
        result = ER.replay(events, seq_start=1)
        self.assertEqual(_indices(result), [0, 1])
        self.assertEqual(result.stats.ordered, 0)
        self.assertEqual(result.stats.tz_naive, 2)

    def test_all_invalid_still_returns_every_event(self):
        events = [_ev("bad"), _ev(""), _ev("2026-13-40T99:99:99+00:00")]
        result = ER.replay(events, seq_start=1)
        self.assertEqual(len(result.events), 3)
        self.assertEqual(result.stats.ts_invalid, 3)

    def test_all_naive_listed_separately(self):
        events = [_ev("2026-11-10T09:00:00"), _ev("2026-11-10T10:00:00")]
        result = ER.replay(events, seq_start=1)
        self.assertEqual(len(result.tz_naive), 2)
        self.assertEqual(len(result.ts_invalid), 0)

    def test_none_and_missing_ts_have_different_reasons(self):
        events = [_ev(None, 1), _ev(seq=2)]
        result = ER.replay(events, seq_start=1)
        pairs = {(x.index, x.status, x.reason) for x in result.ts_invalid}
        self.assertIn((0, ER.STATUS_TS_INVALID, ER.TS_REASON_INVALID), pairs)
        self.assertIn((1, ER.STATUS_TS_INVALID, ER.TS_REASON_MISSING), pairs)
        self.assertEqual(len(result.ts_invalid), 2)

    def test_missing_ts_is_a_subset_of_invalid(self):
        result = ER.replay([_ev(None, 1), _ev(seq=2)], seq_start=1)
        self.assertEqual(result.stats.ts_invalid, 2)
        self.assertEqual(result.stats.ts_missing, 1)


class StrictTest(unittest.TestCase):
    def test_strict_raises_on_ts_regression(self):
        events = [_ev("2026-11-10T04:00:00+00:00", 1),
                  _ev("2026-11-10T03:00:00+00:00", 2)]
        with self.assertRaises(ER.OutOfOrderError):
            ER.replay(events, seq_start=1, strict=True)

    def test_strict_error_carries_the_pair_and_times(self):
        events = [_ev("2026-11-10T04:00:00+00:00", 1),
                  _ev("2026-11-10T03:00:00+00:00", 2)]
        try:
            ER.replay(events, seq_start=1, strict=True)
        except ER.OutOfOrderError as exc:
            detail = exc.to_dict()
            self.assertEqual(detail["prev_index"], 0)
            self.assertEqual(detail["curr_index"], 1)
            self.assertEqual(detail["prev_ts_utc"], "2026-11-10T04:00:00+00:00")
            self.assertEqual(detail["curr_ts_utc"], "2026-11-10T03:00:00+00:00")
            self.assertEqual(detail["prev_seq"], 1)
            self.assertEqual(exc.msg_key, "core.event_replay.err.out_of_order")
        else:
            self.fail("strict=True 未抛 OutOfOrderError")

    def test_non_strict_records_out_of_order(self):
        events = [_ev("2026-11-10T04:00:00+00:00", 1),
                  _ev("2026-11-10T03:00:00+00:00", 2)]
        result = ER.replay(events, seq_start=1, strict=False)
        self.assertEqual(len(result.out_of_order), 1)
        self.assertEqual(result.out_of_order[0].kind,
                         ER.OO_KIND_TS_REGRESSION)

    def test_non_strict_keeps_every_event_and_replays_by_time(self):
        events = [_ev("2026-11-10T04:00:00+00:00", 1),
                  _ev("2026-11-10T03:00:00+00:00", 2)]
        result = ER.replay(events, seq_start=1, strict=False)
        self.assertEqual(len(result.events), 2)
        self.assertEqual(_indices(result), [1, 0])

    def test_strict_accepts_sorted_input(self):
        events = [_ev("2026-11-10T03:00:00+00:00", 1),
                  _ev("2026-11-10T04:00:00+00:00", 2)]
        result = ER.replay(events, seq_start=1, strict=True)
        self.assertEqual(len(result.out_of_order), 0)
        self.assertEqual(_indices(result), [0, 1])

    def test_input_events_are_not_mutated(self):
        events = [_ev("2026-11-10T04:00:00+00:00", 2),
                  _ev("2026-11-10T03:00:00+00:00", 1)]
        snapshot = copy.deepcopy(events)
        ER.replay(events, seq_start=1, strict=False)
        self.assertEqual(events, snapshot)

    def test_same_ts_seq_regression_is_recorded_not_raised(self):
        ts = "2026-11-10T03:00:00+00:00"
        result = ER.replay([_ev(ts, 2), _ev(ts, 1)], seq_start=1, strict=True)
        self.assertEqual(len(result.out_of_order), 1)
        self.assertEqual(result.out_of_order[0].kind,
                         ER.OO_KIND_SEQ_REGRESSION)
        self.assertEqual(_indices(result), [1, 0])


class GapTest(unittest.TestCase):
    def test_gap_is_an_interval(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", 1),
                            _ev("2026-11-10T02:00:00+00:00", 2),
                            _ev("2026-11-10T03:00:00+00:00", 5)], seq_start=1)
        self.assertEqual(_gaps(result), [(3, 4)])
        self.assertEqual(result.gaps[0].size, 2)

    def test_multiple_gaps(self):
        values = [1, 3, 6]
        gaps = ER.seq_gaps(values, 1)
        self.assertEqual([(g.start, g.end) for g in gaps], [(2, 2), (4, 5)])

    def test_contiguous_seq_has_no_gap(self):
        gaps = ER.seq_gaps([1, 2, 3], 1)
        self.assertEqual(len(gaps), 0)

    def test_seq_start_zero(self):
        gaps = ER.seq_gaps([0, 2], 0)
        self.assertEqual([(g.start, g.end) for g in gaps], [(1, 1)])

    def test_seq_start_is_required(self):
        with self.assertRaises(TypeError):
            ER.replay([])

    def test_bad_seq_start_is_rejected(self):
        for bad in (2, -1, True, "1", 1.0):
            with self.assertRaises(ER.ReplayError):
                ER.replay([], seq_start=bad)

    def test_seq_below_start_is_not_a_gap(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", 0),
                            _ev("2026-11-10T02:00:00+00:00", 2)], seq_start=1)
        self.assertEqual(_gaps(result), [(1, 1)])
        self.assertEqual(result.seq_out_of_range, (0,))
        self.assertEqual(result.stats.seq_out_of_range, 1)

    def test_gap_missing_totals_all_values(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", 1),
                            _ev("2026-11-10T02:00:00+00:00", 5)], seq_start=1)
        self.assertEqual(result.stats.gap_missing, 3)


class SeqTest(unittest.TestCase):
    def test_duplicate_seq_reported(self):
        ts = "2026-11-10T01:00:00+00:00"
        result = ER.replay([_ev(ts, 1), _ev(ts, 1)], seq_start=1)
        self.assertEqual(len(result.duplicate_seq), 1)
        self.assertEqual(result.duplicate_seq[0].seq, 1)
        self.assertEqual(result.duplicate_seq[0].indices, (0, 1))

    def test_duplicate_events_are_both_kept(self):
        ts = "2026-11-10T01:00:00+00:00"
        result = ER.replay([_ev(ts, 1), _ev(ts, 1)], seq_start=1)
        self.assertEqual(len(result.events), 2)
        self.assertTrue(result.events[0].duplicate_seq)
        self.assertTrue(result.events[1].duplicate_seq)

    def test_string_seq_is_rejected(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", "1")], seq_start=1)
        self.assertIsNone(result.events[0].seq)
        self.assertEqual(result.events[0].seq_status, ER.SEQ_INVALID)

    def test_bool_seq_is_rejected(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", True)], seq_start=1)
        self.assertEqual(result.events[0].seq_status, ER.SEQ_INVALID)

    def test_missing_seq_is_distinct_from_invalid(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00")], seq_start=1)
        self.assertEqual(result.events[0].seq_status, ER.SEQ_MISSING)
        self.assertIsNone(result.events[0].seq)

    def test_duplicate_count_is_distinct_values(self):
        ts = "2026-11-10T01:00:00+00:00"
        result = ER.replay([_ev(ts, 1), _ev(ts, 1), _ev(ts, 1)], seq_start=1)
        self.assertEqual(result.stats.duplicate_seq, 1)
        self.assertEqual(len(result.duplicate_seq[0].indices), 3)


class UnknownTypeTest(unittest.TestCase):
    def test_unknown_types_are_sorted_and_deduplicated(self):
        events = [_ev("2026-11-10T01:00:00+00:00", 1, "z"),
                  _ev("2026-11-10T02:00:00+00:00", 2, "a"),
                  _ev("2026-11-10T03:00:00+00:00", 3, "m"),
                  _ev("2026-11-10T04:00:00+00:00", 4, "z")]
        result = ER.replay(events, seq_start=1, known_types=("a", "b"))
        self.assertEqual(result.unknown_type, ("m", "z"))
        self.assertEqual(result.stats.unknown_type, 3)

    def test_unknown_event_is_kept_unchanged(self):
        event = _ev("2026-11-10T01:00:00+00:00", 1, "who.knows")
        result = ER.replay([event], seq_start=1, known_types=("a",))
        self.assertIs(result.events[0].raw, event)
        self.assertEqual(result.events[0].type, "who.knows")
        self.assertTrue(result.events[0].unknown_type)

    def test_without_known_types_nothing_is_unknown(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", 1, "x")],
                           seq_start=1)
        self.assertEqual(result.unknown_type, ())
        self.assertEqual(result.stats.unknown_type, 0)

    def test_missing_type_counts_as_unknown(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", 1, _MISSING)],
                           seq_start=1, known_types=("a",))
        self.assertEqual(result.unknown_type, ("",))
        self.assertEqual(result.stats.unknown_type, 1)

    def test_non_string_type_is_normalised_without_addresses(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", 1, 9)],
                           seq_start=1, known_types=("a",))
        self.assertEqual(result.events[0].type, "")
        self.assertNotIn("object at", result.events[0].type)


class EdgeTest(unittest.TestCase):
    def test_empty_input(self):
        result = ER.replay([], seq_start=1)
        self.assertTrue(result.empty)
        self.assertEqual(result.stats.total, 0)
        self.assertEqual(len(result.to_dict()["events"]), 0)

    def test_single_event(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", 1)], seq_start=1)
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.stats.ordered, 1)
        self.assertEqual(len(result.out_of_order), 0)

    def test_non_mapping_event_is_rejected(self):
        with self.assertRaises(ER.ReplayError):
            ER.replay([1], seq_start=1)

    def test_non_iterable_events_is_rejected(self):
        with self.assertRaises(ER.ReplayError):
            ER.replay(5, seq_start=1)

    def test_known_types_string_is_rejected(self):
        with self.assertRaises(ER.ReplayError):
            ER.replay([], seq_start=1, known_types="goal")

    def test_mapping_subclass_is_accepted(self):
        event = UserDict({"ts": "2026-11-10T01:00:00+00:00",
                          "seq": 1, "type": "a"})
        result = ER.replay([event], seq_start=1)
        self.assertEqual(len(result.events), 1)

    def test_summary_is_non_empty_and_rendered(self):
        result = ER.replay([_ev("2026-11-10T01:00:00+00:00", 1)], seq_start=1)
        text = result.summary()
        self.assertTrue(text)
        self.assertNotEqual(text, "core.event_replay.summary")


class DeterminismTest(unittest.TestCase):
    def test_two_hash_seeds_produce_identical_output(self):
        payload = [
            {"ts": "2026-11-10T11:30:00+08:00", "seq": 2, "type": "a"},
            {"ts": "2026-11-10T03:30:00+00:00", "seq": 1, "type": "b"},
            {"ts": "2026-11-10T03:30:00", "seq": 3, "type": "c"},
            {"ts": None, "seq": 3, "type": "unknown.z"},
            {"seq": 5, "type": "a"},
            {"ts": "bad", "seq": "7", "type": 9},
        ]
        code = (
            "import json,sys;"
            "from xlly_harness.core.event_replay import replay;"
            "data=json.loads(sys.argv[1]);"
            "r=replay(data,seq_start=1,known_types=('a','b'));"
            "print(json.dumps(r.to_dict(),ensure_ascii=False,separators=(',',':')))"
        )
        outputs = []
        for seed in ("0", "12345"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
            proc = subprocess.run(
                [sys.executable, "-c", code, json.dumps(payload)],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            outputs.append(proc.stdout.strip())
        self.assertEqual(outputs[0], outputs[1])
        self.assertTrue(outputs[0].startswith("{"))

    def test_to_dict_is_repeatable(self):
        events = [_ev("2026-11-10T01:00:00+00:00", 1, "a"),
                  _ev("2026-11-10T02:00:00+00:00", 3, "z")]
        result = ER.replay(events, seq_start=1, known_types=("a",))
        self.assertEqual(result.to_dict(), result.to_dict())


class I18nTest(unittest.TestCase):
    def test_all_ten_languages_present(self):
        for msg_key, item in ER.I18N_ENTRIES.items():
            self.assertEqual(set(item), set(I18N.LANGS), msg=msg_key)
            for lang, text in item.items():
                self.assertTrue(text.strip(), msg="%s/%s" % (msg_key, lang))

    def test_placeholders_match_across_languages(self):
        fmt = string.Formatter()
        for msg_key, item in ER.I18N_ENTRIES.items():
            expected = None
            for lang, text in item.items():
                fields = {name for _, name, _, _ in fmt.parse(text) if name}
                if expected is None:
                    expected = fields
                self.assertEqual(fields, expected,
                                 msg="%s/%s" % (msg_key, lang))

    def test_status_text_uses_entries(self):
        self.assertEqual(
            ER.status_text(ER.STATUS_OK),
            ER.I18N_ENTRIES["core.event_replay.status.ok"]["zh"])

    def test_unknown_status_passes_through(self):
        self.assertEqual(ER.status_text("weird"), "weird")

    def test_reason_text_is_translated(self):
        self.assertEqual(
            ER.reason_text(ER.TS_REASON_MISSING),
            ER.I18N_ENTRIES["core.event_replay.reason.ts_missing"]["zh"])

    def test_msg_first_parameter_is_named_msg_key(self):
        params = list(inspect.signature(ER._msg).parameters)
        self.assertEqual(params[0], "msg_key")

    def test_status_keys_are_covered_by_entries(self):
        for msg_key in ER._STATUS_KEYS.values():
            self.assertIn(msg_key, ER.I18N_ENTRIES)


class SourceDisciplineTest(unittest.TestCase):
    def setUp(self):
        with open(ER.__file__, encoding="utf-8") as handle:
            self.source = handle.read()

    def test_no_platform_branches(self):
        for needle in ("os.name", "sys.platform", "platform.system"):
            self.assertNotIn(needle, self.source)

    def test_no_event_bus_or_session_imports(self):
        tree = ast.parse(self.source)
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    modules.add(alias.name)
        for module in modules:
            tail = module.split(".")[-1]
            self.assertNotIn(tail, ("event_bus", "session", "session_manager"),
                             msg=module)

    def test_no_file_io_imports(self):
        tree = ast.parse(self.source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name, ("os", "io", "pathlib"),
                                     msg=alias.name)

    def test_every_function_is_within_120_lines(self):
        tree = ast.parse(self.source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = node.end_lineno - node.lineno
                self.assertLessEqual(span, 120, msg=node.name)

    def test_file_is_within_1200_lines(self):
        self.assertLessEqual(len(self.source.splitlines()), 1200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
