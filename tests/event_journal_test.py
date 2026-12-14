# -*- coding: utf-8 -*-
"""``core/event_journal.py`` 契约回归（纯标准库、离线）。

运行：
    python -m unittest tests.event_journal_test -v

覆盖契约：
  · append 落盘字段齐全，seq 从 1 连续，prev_hash 串成链；
  · replay 按 seq 升序、按 session 过滤，拓扑顺序不受写入顺序影响；
  · verify_chain 返回「第一个断点」而非布尔值；
  · 改一行 -> 本行 hash_mismatch，报出该行行号；
  · 删一行 -> 后一行 seq_gap，报出该行行号；
  · 文件里有非 JSON 坏行时 replay 不崩，坏行单列进 bad_lines，其余照常返回；
  · truncate_tail 明确报告丢弃条数，截断后 verify_chain 仍通过；
  · 截断超过总数、负数、空 type、不可序列化 payload 的显式失败；
  · 重新打开实例后 seq 接着文件尾部继续；
  · i18n 回退文案不是裸 key。

数据根隔离：本套件所有路径都显式指向临时目录；仍设置 ``XLLY_DATA`` 防止
被测模块的默认路径解析在将来接入 config 后误写真实数据根。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-event-journal-")
os.environ["XLLY_DATA"] = _DATA_ROOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import event_journal as EJ  # noqa: E402


def tearDownModule():
    """清理本文件创建的临时数据根，避免长期残留。"""
    shutil.rmtree(_DATA_ROOT, ignore_errors=True)


def _read_raw(path):
    with open(path, encoding="utf-8") as fh:
        return fh.readlines()


def _write_raw(path, lines):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.writelines(lines)


def _records(path):
    return [json.loads(line) for line in _read_raw(path) if line.strip()]


class EventJournalChainTestCase(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="xlly-ej-case-")
        self.path = os.path.join(self.dir, "journal.jsonl")
        self.journal = EJ.EventJournal(self.path, clock=lambda: 1700000000.0)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _seed(self, n=3, session_id="s-1"):
        out = []
        for i in range(n):
            out.append(self.journal.append(
                "turn.step", {"i": i}, session_id=session_id, task_id="t-1"))
        return out

    def test_append_writes_required_fields_and_chain(self):
        events = self._seed(3)
        self.assertEqual([e.seq for e in events], [1, 2, 3])
        raw = _records(self.path)
        self.assertEqual(len(raw), 3)
        for rec in raw:
            for field in ("seq", "ts", "session_id", "task_id", "type",
                          "payload", "prev_hash", "hash"):
                self.assertIn(field, rec)
        self.assertEqual(raw[0]["prev_hash"], EJ.GENESIS_HASH)
        self.assertEqual(raw[1]["prev_hash"], raw[0]["hash"])
        self.assertEqual(raw[2]["prev_hash"], raw[1]["hash"])
        report = self.journal.verify_chain()
        self.assertIsInstance(report, EJ.ChainReport)
        self.assertTrue(report.ok)
        self.assertEqual(report.checked, 3)

    def test_replay_filters_session_and_sorts_by_seq(self):
        self.journal.append("a", {"i": 1}, session_id="s-1")
        self.journal.append("b", {"i": 2}, session_id="s-2")
        self.journal.append("c", {"i": 3}, session_id="s-1")
        self.journal.append("d", {"i": 4}, session_id="s-2")
        report = self.journal.replay(session_id="s-2")
        self.assertEqual([e.seq for e in report.events], [2, 4])
        self.assertEqual([e.type for e in report.events], ["b", "d"])
        self.assertEqual(report.bad_lines, ())

    def test_verify_reports_first_break_on_modified_line(self):
        self._seed(3)
        lines = _read_raw(self.path)
        tampered = json.loads(lines[1])
        tampered["payload"]["i"] = 999
        lines[1] = json.dumps(tampered, ensure_ascii=False, sort_keys=True) + "\n"
        _write_raw(self.path, lines)

        report = self.journal.verify_chain()
        self.assertFalse(report.ok)
        self.assertEqual(report.line_no, 2)
        self.assertEqual(report.seq, 2)
        self.assertEqual(report.reason, EJ.REASON_HASH)
        self.assertEqual(report.checked, 1)
        self.assertIn("hash_mismatch", report.reason)

    def test_verify_reports_first_break_on_deleted_line(self):
        self._seed(4)
        lines = _read_raw(self.path)
        del lines[1]                       # 删掉 seq=2 的那一行
        _write_raw(self.path, lines)

        report = self.journal.verify_chain()
        self.assertFalse(report.ok)
        self.assertEqual(report.line_no, 2)   # 现在的第 2 行是原来的第 3 行
        self.assertEqual(report.seq, 3)
        self.assertEqual(report.reason, EJ.REASON_SEQ_GAP)
        self.assertEqual(report.checked, 1)

    def test_replay_survives_bad_json_and_lists_bad_lines(self):
        self._seed(3)
        lines = _read_raw(self.path)
        lines.insert(1, "{ this is not json\n")
        _write_raw(self.path, lines)

        report = self.journal.replay()
        self.assertEqual(len(report.events), 3)
        self.assertEqual([e.seq for e in report.events], [1, 2, 3])
        self.assertEqual(len(report.bad_lines), 1)
        bad = report.bad_lines[0]
        self.assertEqual(bad.line_no, 2)
        self.assertEqual(bad.reason, EJ.REASON_BAD_JSON)
        self.assertIn("not json", bad.raw)

        chain = self.journal.verify_chain()
        self.assertFalse(chain.ok)
        self.assertEqual(chain.line_no, 2)
        self.assertEqual(chain.reason, EJ.REASON_BAD_JSON)

    def test_truncate_tail_reports_dropped_and_keeps_chain_valid(self):
        self._seed(5)
        report = self.journal.truncate_tail(2)
        self.assertIsInstance(report, EJ.TruncateReport)
        self.assertEqual(report.requested, 2)
        self.assertEqual(report.dropped, 2)
        self.assertEqual(report.kept, 3)
        self.assertTrue(self.journal.verify_chain().ok)
        self.assertEqual([e.seq for e in self.journal.replay().events], [1, 2, 3])

        again = self.journal.append("after-truncate", {}, session_id="s-1")
        self.assertEqual(again.seq, 4)
        self.assertTrue(self.journal.verify_chain().ok)

    def test_truncate_more_than_total_reports_actual_count(self):
        self._seed(3)
        report = self.journal.truncate_tail(10)
        self.assertEqual(report.requested, 10)
        self.assertEqual(report.dropped, 3)
        self.assertEqual(report.kept, 0)
        self.assertTrue(self.journal.verify_chain().ok)
        self.assertEqual(self.journal.replay().events, ())

    def test_truncate_rejects_negative_and_bool(self):
        self._seed(1)
        with self.assertRaises(EJ.JournalError):
            self.journal.truncate_tail(-1)
        with self.assertRaises(EJ.JournalError):
            self.journal.truncate_tail(True)

    def test_append_rejects_empty_type(self):
        with self.assertRaises(EJ.JournalError):
            self.journal.append("   ")

    def test_append_rejects_non_json_payload(self):
        with self.assertRaises(EJ.JournalWriteError):
            self.journal.append("bad", object())

    def test_reopen_continues_after_file_tail(self):
        self._seed(2)
        reopened = EJ.EventJournal(self.path)
        event = reopened.append("next", {}, session_id="s-1")
        self.assertEqual(event.seq, 3)
        self.assertTrue(reopened.verify_chain().ok)

    def test_empty_file_chain_is_valid_with_zero_checked(self):
        report = self.journal.verify_chain()
        self.assertTrue(report.ok)
        self.assertEqual(report.checked, 0)

    def test_i18n_messages_are_not_bare_keys(self):
        for reason in (EJ.REASON_HASH, EJ.REASON_SEQ_GAP, EJ.REASON_BAD_JSON):
            text = EJ.reason_text(reason)
            self.assertTrue(text)
            self.assertNotEqual(text, "core.event_journal.reason." + reason)
        self.assertTrue(EJ.TruncateReport(dropped=1, kept=2).message())
        self.assertTrue(EJ.ChainReport(ok=True, checked=1).message())
        self.assertTrue(EJ.ReplayReport(scanned=1).message())


if __name__ == "__main__":
    unittest.main(verbosity=2)
