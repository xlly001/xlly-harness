# -*- coding: utf-8 -*-
"""``core/audit_export.py`` 契约回归（纯标准库、离线）。

运行：
    python -m unittest tests.audit_export_test -v

覆盖契约：
  · ndjson 字段顺序按声明顺序（与输入 dict 插入顺序无关），同批输入导出两次
    逐字节相同；
  · csv 固定表头、``csv`` 模块写出（``\\r\\n`` + 逗号/引号/换行正确转义），
    未声明字段进 ``extra`` 列；
  · 时间归一：int 秒 / float 秒 / ISO 字符串（含 ``Z``、无时区），统一微秒精度；
    无法识别或缺失时间戳抛错，绝不填当前时间；
  · 保持声明字段在前、多余字段排序追加；
  · 流式写出 + ``max_records`` 超限时 ``truncated``/``dropped`` 如实上报；
  · 默认脱敏只整键匹配（``token_count`` 不误伤），钩子抛异常保留原记录并标记
    ``redact_failed``；
  · 信封字段齐全，``record_count`` 回读核对，不一致置 ``count_mismatch``；
  · 写盘走原子替换：目标位置被目录占住时明确失败，且不残留 ``.tmp-audit-*``；
  · i18n 回退文案不是裸 key。

数据根隔离：所有导出路径都显式指向临时目录；仍设置 ``XLLY_DATA``，防止将来
模块默认路径接入 config 后误写真实数据根。
"""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

_DATA_ROOT = tempfile.TemporaryDirectory(prefix="xlly-audit-export-")
os.environ["XLLY_DATA"] = _DATA_ROOT.name

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import audit_export as AE  # noqa: E402


def tearDownModule():
    """清理本文件创建的数据根，避免长期残留。"""
    _DATA_ROOT.cleanup()


_FIXED_EPOCH = datetime(2026, 11, 10, 11, 30,
                        tzinfo=timezone(timedelta(hours=8))).timestamp()
#: 本机偏移后缀（``+08:00`` 形式）；不用 epoch 0 反推，Windows 上
#: ``datetime.fromtimestamp(0)`` 会抛 OSError。
_OFFSET_SUFFIX = datetime.now().astimezone().isoformat()[-6:]


def _fixed_clock():
    return _FIXED_EPOCH


def _local_iso(epoch):
    return datetime.fromtimestamp(epoch).astimezone().isoformat(
        timespec="microseconds")


def _records(count, token="s3cr3t"):
    return [{
        "time": int(_FIXED_EPOCH) + i,
        "type": "tool_call",
        "session_id": "s1",
        "task_id": "t%d" % i,
        "tool": "run_shell",
        "status": "ok",
        "payload": {"cmd": "ls", "n": i},
        "token": token,
    } for i in range(count)]


def _read_ndjson(path):
    with open(path, encoding="utf-8") as handle:
        lines = [line for line in handle if line.strip()]
    return json.loads(lines[0]), [json.loads(line) for line in lines[1:]]


def _read_csv(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.reader(handle))


class _CountLiar(AE.AuditExporter):
    """故意让回读自检失败，验证 ``count_mismatch`` 会被上报。"""

    def _verify(self, written, envelope):
        return True


class FormatTest(unittest.TestCase):
    """两种格式的确定性、字段顺序与转义。"""

    def test_ndjson_deterministic_and_declared_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = os.path.join(tmp, "a.ndjson")
            second = os.path.join(tmp, "b.ndjson")
            # 反转每条记录的 dict 插入顺序，输出仍必须按声明顺序。
            records = [dict(reversed(list(rec.items()))) for rec in _records(3)]
            for path in (first, second):
                report = AE.AuditExporter(
                    path, source="journal", clock=_fixed_clock).export(records)
                self.assertTrue(report.ok)
                self.assertEqual(3, report.record_count)
            with open(first, "rb") as fh:
                raw_a = fh.read()
            with open(second, "rb") as fh:
                raw_b = fh.read()
            self.assertEqual(raw_a, raw_b)
            # ndjson 行尾固定 LF：不能出现任何 CR，且每行以 LF 收尾。
            self.assertNotIn(b"\r", raw_a)
            self.assertTrue(raw_a.endswith(b"\n"))
            self.assertEqual(5, len(raw_a.split(b"\n")))   # 信封 + 3 条 + 尾部空段
            self.assertEqual(b"", raw_a.split(b"\n")[-1])
            head, rows = _read_ndjson(first)
            self.assertEqual(
                ["schema_version", "exported_at", "record_count", "format",
                 "redacted_keys", "source"], list(head))
            keys = list(rows[0])
            self.assertEqual(list(AE.RECORD_FIELDS),
                             keys[:len(AE.RECORD_FIELDS)])
            self.assertEqual(["token"], keys[len(AE.RECORD_FIELDS):])
            self.assertEqual(AE.REDACT_MARK, rows[0]["token"])
            self.assertEqual(_local_iso(_FIXED_EPOCH), head["exported_at"])
            self.assertEqual("ndjson", head["format"])
            self.assertEqual(3, head["record_count"])

    def test_csv_header_escaping_and_meta_envelope(self):
        payload = 'a,b"c\nd'
        record = {"ts": "2026-11-10T11:30:00+08:00", "type": "tool_call",
                  "payload": payload, "note": "x,y"}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "audit.csv")
            twin = os.path.join(tmp, "audit2.csv")
            AE.AuditExporter(
                twin, fmt=AE.FORMAT_CSV, source="journal",
                clock=_fixed_clock).export([record])
            report = AE.AuditExporter(
                path, fmt=AE.FORMAT_CSV, source="journal",
                clock=_fixed_clock).export([record])
            self.assertTrue(report.ok)
            self.assertEqual(path + ".meta.json", report.meta_path)
            with open(path, "rb") as fh:
                raw = fh.read()
            with open(twin, "rb") as fh:
                self.assertEqual(raw, fh.read())
            with open(report.meta_path, "rb") as fh:
                meta_raw = fh.read()
            with open(twin + ".meta.json", "rb") as fh:
                self.assertEqual(meta_raw, fh.read())
            # 精确校验物理行尾：按 CRLF 切分只能得到「表头 + 1 行 + 尾部空段」。
            # 不做 `b"\r\n" in raw` 这类子串断言——`\r\r\n` 也能让子串检查通过。
            self.assertTrue(raw.endswith(b"\r\n"))
            self.assertNotIn(b"\r\r\n", raw)
            physical = raw.split(b"\r\n")
            self.assertEqual(3, len(physical))
            self.assertEqual(b"", physical[-1])
            self.assertNotIn(b"\r", raw.replace(b"\r\n", b""))
            rows = _read_csv(path)
            self.assertEqual(list(AE.CSV_FIELDS), rows[0])
            self.assertEqual(2, len(rows))
            self.assertEqual(payload, rows[1][AE.RECORD_FIELDS.index("payload")])
            extra = json.loads(rows[1][-1])
            self.assertEqual("x,y", extra["note"])
            with open(report.meta_path, encoding="utf-8") as fh:
                meta = json.load(fh)
            for key in ("schema_version", "exported_at", "record_count",
                        "format", "redacted_keys", "source"):
                self.assertIn(key, meta)
            self.assertEqual(1, meta["record_count"])
            self.assertEqual("csv", meta["format"])
            self.assertEqual("journal", meta["source"])

    def test_empty_export_still_writes_envelope(self):
        with tempfile.TemporaryDirectory() as tmp:
            nd_path = os.path.join(tmp, "empty.ndjson")
            nd_report = AE.AuditExporter(
                nd_path, clock=_fixed_clock).export([])
            self.assertTrue(nd_report.ok)
            head, rows = _read_ndjson(nd_path)
            self.assertEqual(0, head["record_count"])
            self.assertEqual([], rows)
            csv_path = os.path.join(tmp, "empty.csv")
            csv_report = AE.AuditExporter(
                csv_path, fmt=AE.FORMAT_CSV, clock=_fixed_clock).export([])
            self.assertTrue(csv_report.ok)
            self.assertEqual(list(AE.CSV_FIELDS), _read_csv(csv_path)[0])


class TimestampTest(unittest.TestCase):
    """时间口径固定为微秒精度 ISO 8601，不识别就报错。"""

    def test_accepted_inputs(self):
        self.assertEqual(_local_iso(int(_FIXED_EPOCH)),
                         AE.normalize_timestamp(int(_FIXED_EPOCH)))
        self.assertEqual(_local_iso(_FIXED_EPOCH + 0.5),
                         AE.normalize_timestamp(_FIXED_EPOCH + 0.5))
        self.assertEqual(
            "2026-11-10T11:30:00.000000+08:00",
            AE.normalize_timestamp("2026-11-10T11:30:00+08:00"))
        self.assertEqual(
            "2026-11-10T03:30:00.000000+00:00",
            AE.normalize_timestamp("2026-11-10T03:30:00Z"))
        naive = AE.normalize_timestamp("2026-11-10T11:30:00")
        self.assertEqual(2026, datetime.fromisoformat(naive).year)
        self.assertTrue(naive.endswith(_OFFSET_SUFFIX))

    def test_unrecognized_timestamp_raises(self):
        for bad in (None, "", "not-a-time", True, object(), [], {}):
            with self.assertRaises(AE.AuditExportError) as ctx:
                AE.normalize_timestamp(bad)
            text = str(ctx.exception)
            self.assertTrue(text)
            self.assertNotEqual("audit.export.err.bad_timestamp", text)

    def test_missing_timestamp_rejected_and_no_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "missing.ndjson")
            with self.assertRaises(AE.AuditExportError):
                AE.AuditExporter(path, clock=_fixed_clock).export([{"type": "x"}])
            self.assertFalse(os.path.exists(path))


class StreamingTest(unittest.TestCase):
    """上限、截断与丢弃条数必须明确上报。"""

    def test_max_records_reports_truncation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "limited.ndjson")
            report = AE.AuditExporter(
                path, max_records=2, clock=_fixed_clock).export(_records(5))
            self.assertTrue(report.ok)
            self.assertTrue(report.truncated)
            self.assertEqual(2, report.record_count)
            self.assertEqual(3, report.dropped)
            _, rows = _read_ndjson(path)
            self.assertEqual(2, len(rows))
            self.assertNotEqual("audit.export.report.truncated",
                                report.message())
            self.assertIn("2", report.message())


class RedactionTest(unittest.TestCase):
    """默认脱敏整键匹配；钩子失败不丢行。"""

    def test_default_redactor_exact_keys(self):
        record = {"ts": int(_FIXED_EPOCH), "type": "tool_call",
                  "payload": {"token": "nested-untouched"},
                  "token": "t", "secret": "s", "password": "p",
                  "api_key": "k", "authorization": "Bearer x",
                  "token_count": 7}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "redacted.ndjson")
            report = AE.AuditExporter(
                path, clock=_fixed_clock).export([record])
            _, rows = _read_ndjson(path)
            row = rows[0]
            for key in ("token", "secret", "password", "api_key",
                        "authorization"):
                self.assertEqual(AE.REDACT_MARK, row[key])
            self.assertEqual(7, row["token_count"])
            self.assertEqual({"token": "nested-untouched"}, row["payload"])
            self.assertEqual(
                tuple(sorted(("token", "secret", "password", "api_key",
                              "authorization"))), report.redacted_keys)

    def test_redactor_failure_keeps_record(self):
        def broken(record):
            raise RuntimeError("boom")

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "broken.ndjson")
            report = AE.AuditExporter(
                path, redactor=broken, clock=_fixed_clock).export(_records(1))
            self.assertTrue(report.ok)
            self.assertEqual(1, report.record_count)
            self.assertEqual(1, report.redact_failed)
            _, rows = _read_ndjson(path)
            self.assertEqual("s3cr3t", rows[0]["token"])
            self.assertTrue(rows[0]["redact_failed"])

    def test_custom_redactor_keys_are_tracked(self):
        def mask(record):
            out = dict(record)
            out["token"] = "***"
            return out

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "masked.ndjson")
            report = AE.AuditExporter(
                path, redactor=mask, clock=_fixed_clock).export(_records(1))
            self.assertEqual(("token",), report.redacted_keys)
            self.assertEqual(0, report.redact_failed)


class EnvelopeTest(unittest.TestCase):
    """信封自检与原子失败路径。"""

    def test_count_mismatch_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "liar.ndjson")
            report = _CountLiar(path, clock=_fixed_clock).export(_records(2))
            self.assertTrue(report.count_mismatch)
            self.assertFalse(report.ok)
            self.assertNotEqual("audit.export.report.count_mismatch",
                                report.message())

    def test_replace_failure_leaves_no_partial_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "occupied.ndjson")
            os.makedirs(target)                    # 目录占住目标位置，os.replace 必失败
            with self.assertRaises(AE.AuditExportError) as ctx:
                AE.AuditExporter(target, clock=_fixed_clock).export(_records(1))
            self.assertNotEqual("audit.export.err.write_failed",
                                str(ctx.exception))
            self.assertTrue(
                "PermissionError" in str(ctx.exception)
                or "IsADirectoryError" in str(ctx.exception),
                str(ctx.exception))
            self.assertTrue(os.path.isdir(target))
            leftovers = [name for name in os.listdir(tmp)
                         if name.startswith(".tmp-audit-")]
            self.assertEqual([], leftovers)

    def test_bad_arguments_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.ndjson")
            bad = (
                dict(fmt="xml"),
                dict(max_records=-1),
                dict(max_records=True),
                dict(flush_every=0),
                dict(redactor=1),
                dict(clock=1),
            )
            for kwargs in bad:
                with self.assertRaises(AE.AuditExportError):
                    AE.AuditExporter(path, **kwargs)

    def test_every_fallback_key_is_not_a_bare_key(self):
        self.assertTrue(AE._FALLBACK)
        for key in AE._FALLBACK:
            self.assertTrue(key.startswith("audit.export."))
            self.assertNotEqual(key, AE._msg(key))


if __name__ == "__main__":
    unittest.main()
