#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/session_snapshot_migrate_test.py — 会话快照逐级迁移回归。

覆盖 ``xlly_harness/core/session_snapshot_migrate.py`` 的硬契约：
  1. 迁移链 v1→v2→v3 逐级推进，**禁止跳级**（单步越级调用必须拒绝）；
  2. 每级幂等：对已是目标版本的快照再跑一次，输出与输入逐字段相等；
  3. 缺 ``schema_version`` 视为 v1 并记**恰好一条** warning，不猜成最新版；
  4. 未知字段进 ``_unknown``，不静默丢弃；
  5. 任一级失败整体回滚，返回原快照深拷贝 + 结构化 error；
  6. 非 JSON 原生类型（set/bytes/tuple/datetime/NaN/非字符串键/环）结构化拒绝；
  7. v1 直上 v3、已是 v3、版本号是字符串 ``"2"``、版本号缺失等指定场景；
  8. 十语种词条块完整、占位符跨语种一致。

运行：python tests/session_snapshot_migrate_test.py
退出码 0 = 全部通过。

数据根：本模块不落盘；测试仍强制 ``XLLY_DATA`` 指向私有临时根（只在错误路径
解析文案时可能读语言配置），退出时显式清理，避免遗留临时目录。
"""
from __future__ import annotations

import atexit
import copy
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import warnings
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-snapshot-migrate-test-")
os.environ["XLLY_DATA"] = _DATA_ROOT
atexit.register(shutil.rmtree, _DATA_ROOT, True)

from xlly_harness.core.session_snapshot_migrate import (  # noqa: E402
    MESSAGES_L10N,
    MIN_SCHEMA_VERSION,
    SCHEMA_VERSION,
    UNKNOWN_BUCKET,
    SnapshotError,
    SnapshotStructureError,
    SnapshotTypeError,
    SnapshotVersionError,
    detect_version,
    migrate,
    migrate_v1_to_v2,
    migrate_v2_to_v3,
    migrate_verbose,
    validate_json_native,
)
from xlly_harness.i18n import LANGS  # noqa: E402

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def _v1(**over):
    """最小 v1 快照：history + 未知字段 + 旧 extra 桶各一份。"""
    snap = {
        "session_id": "sess-1",
        "state": "running",
        "created_at": 1700000000.0,
        "history": [
            {"role": " User ", "content": "hi"},
            {"role": "ASSISTANT", "content": "hello"},
        ],
        "context": {"model": "m1"},
        "labels": {"project": "demo"},
        "custom_field": {"keep": [1, 2, 3]},
        "extra": {"legacy_note": "from-v1"},
    }
    snap.update(over)
    return snap


def _v2(**over):
    """最小 v2 快照（已是 v2→v3 的合法输入）。"""
    snap = {
        "schema_version": 2,
        "session_id": "sess-2",
        "state": "idle",
        "created_at": 1700000001.0,
        "messages": [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
        ],
        "context": {"model": "m2"},
        "labels": {},
        UNKNOWN_BUCKET: {"kept": True},
    }
    snap.update(over)
    return snap


def _v3(**over):
    """最小 v3 快照（目标版本）。"""
    snap = {
        "schema_version": 3,
        "session_id": "sess-3",
        "state": "idle",
        "created_at": 1700000002.0,
        "messages": [{"role": "user", "content": "hi", "seq": 0}],
        "context": {},
        "labels": {},
        "cursor": {},
        "event_seq": 0,
        "pending_approvals": {},
        UNKNOWN_BUCKET: {},
    }
    snap.update(over)
    return snap


class JsonNativeTest(unittest.TestCase):
    """JSON 原生类型门。"""

    def test_constants(self):
        self.assertEqual(SCHEMA_VERSION, 3)
        self.assertEqual(MIN_SCHEMA_VERSION, 1)
        self.assertEqual(UNKNOWN_BUCKET, "_unknown")

    def test_validate_accepts_json_native(self):
        payload = {
            "s": "x", "i": 3, "f": 1.5, "b": True, "n": None,
            "list": [1, "a", None, {"k": [False]}],
        }
        validate_json_native(payload)      # 不抛 = 通过

    def test_validate_rejects_set(self):
        with self.assertRaises(SnapshotTypeError) as ctx:
            validate_json_native({"a": {"x", "y"}})
        self.assertEqual(ctx.exception.code, "non_json_type")
        self.assertEqual(ctx.exception.path, "$.a")
        self.assertEqual(ctx.exception.type_name, "set")

    def test_validate_rejects_bytes(self):
        with self.assertRaises(SnapshotTypeError) as ctx:
            validate_json_native({"a": [b"\x00\x01"]})
        self.assertEqual(ctx.exception.type_name, "bytes")
        self.assertEqual(ctx.exception.path, "$.a[0]")

    def test_validate_rejects_tuple(self):
        with self.assertRaises(SnapshotTypeError) as ctx:
            validate_json_native((1, 2))
        self.assertEqual(ctx.exception.type_name, "tuple")

    def test_validate_rejects_datetime(self):
        with self.assertRaises(SnapshotTypeError) as ctx:
            validate_json_native({"created_at": datetime(2026, 11, 10)})
        self.assertEqual(ctx.exception.type_name, "datetime")

    def test_validate_rejects_nan_and_inf(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(SnapshotTypeError) as ctx:
                    validate_json_native({"f": value})
                self.assertEqual(ctx.exception.code, "non_finite_float")

    def test_validate_rejects_non_string_key(self):
        with self.assertRaises(SnapshotTypeError) as ctx:
            validate_json_native({1: "x"})
        self.assertEqual(ctx.exception.code, "non_string_key")
        self.assertEqual(ctx.exception.type_name, "int")

    def test_validate_rejects_cycle(self):
        loop = []
        loop.append(loop)
        with self.assertRaises(SnapshotStructureError) as ctx:
            validate_json_native(loop)
        self.assertEqual(ctx.exception.code, "bad_structure")


class DetectVersionTest(unittest.TestCase):
    """版本识别：缺版本= v1 + 一条 warning；字符串/浮点可解析；怪值拒绝。"""

    def test_missing_version_is_v1_with_one_warning(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            version, notes = detect_version(_v1())
        self.assertEqual(version, 1)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["code"], "schema_version_missing")
        self.assertEqual(notes[0]["version"], 1)
        self.assertEqual(len(caught), 1)
        self.assertTrue(issubclass(caught[0].category, UserWarning))

    def test_none_version_treated_as_missing(self):
        version, notes = detect_version(_v1(schema_version=None),
                                        emit_warning=False)
        self.assertEqual(version, 1)
        self.assertEqual(len(notes), 1)

    def test_string_version(self):
        self.assertEqual(detect_version({"schema_version": "2"})[0], 2)
        self.assertEqual(detect_version({"schema_version": " v3 "})[0], 3)

    def test_float_version(self):
        self.assertEqual(detect_version({"schema_version": 2.0})[0], 2)

    def test_invalid_version_rejected(self):
        for raw in ("two", "2.5", -1, 0, True, {}, [2]):
            with self.subTest(raw=raw):
                with self.assertRaises(SnapshotVersionError) as ctx:
                    detect_version({"schema_version": raw})
                self.assertEqual(ctx.exception.code, "version_invalid")

    def test_non_mapping_rejected(self):
        with self.assertRaises(SnapshotTypeError) as ctx:
            detect_version([1, 2, 3])
        self.assertEqual(ctx.exception.code, "not_a_mapping")


class V1ToV2Test(unittest.TestCase):
    """v1 → v2 单步。"""

    def test_renames_history_to_messages(self):
        out = migrate_v1_to_v2(_v1())
        self.assertEqual(out["schema_version"], 2)
        self.assertIn("messages", out)
        self.assertNotIn("history", out)
        self.assertEqual(len(out["messages"]), 2)

    def test_normalizes_role(self):
        out = migrate_v1_to_v2(_v1())
        self.assertEqual(out["messages"][0]["role"], "user")
        self.assertEqual(out["messages"][1]["role"], "assistant")

    def test_unknown_fields_preserved(self):
        out = migrate_v1_to_v2(_v1())
        bucket = out[UNKNOWN_BUCKET]
        self.assertEqual(bucket["custom_field"], {"keep": [1, 2, 3]})
        self.assertEqual(bucket["legacy_note"], "from-v1")

    def test_history_kept_when_messages_also_present(self):
        snap = _v1(messages=[{"role": "user", "content": "new"}])
        out = migrate_v1_to_v2(snap)
        self.assertEqual(out["messages"][0]["content"], "new")
        self.assertEqual(out[UNKNOWN_BUCKET]["history"][0]["content"], "hi")

    def test_rejects_non_dict_message(self):
        snap = _v1(history=[{"role": "user"}, "not-a-dict"])
        with self.assertRaises(SnapshotStructureError) as ctx:
            migrate_v1_to_v2(snap)
        self.assertEqual(ctx.exception.path, "$.messages[1]")

    def test_idempotent_on_v2(self):
        snap = _v2()
        out = migrate_v1_to_v2(snap)
        self.assertEqual(out, snap)        # 逐字段相等
        self.assertIsNot(out, snap)        # 但是独立对象

    def test_rejects_v3(self):
        with self.assertRaises(SnapshotVersionError) as ctx:
            migrate_v1_to_v2(_v3())
        self.assertEqual(ctx.exception.code, "step_out_of_range")


class V2ToV3Test(unittest.TestCase):
    """v2 → v3 单步。"""

    def test_adds_deterministic_seq(self):
        out = migrate_v2_to_v3(_v2())
        self.assertEqual(out["schema_version"], 3)
        self.assertEqual([m["seq"] for m in out["messages"]], [0, 1])

    def test_keeps_existing_seq(self):
        out = migrate_v2_to_v3(_v2(messages=[{"role": "user", "seq": 7}]))
        self.assertEqual(out["messages"][0]["seq"], 7)

    def test_defaults_resume_fields(self):
        snap = _v2()
        snap.pop("cursor", None)
        snap.pop("event_seq", None)
        snap.pop("pending_approvals", None)
        out = migrate_v2_to_v3(snap)
        self.assertEqual(out["cursor"], {})
        self.assertEqual(out["event_seq"], 0)
        self.assertEqual(out["pending_approvals"], {})

    def test_rejects_bad_seq(self):
        for bad in ("0", 1.5, True):
            with self.subTest(bad=bad):
                with self.assertRaises(SnapshotStructureError):
                    migrate_v2_to_v3(_v2(messages=[{"role": "user", "seq": bad}]))

    def test_idempotent_on_v3(self):
        snap = _v3()
        out = migrate_v2_to_v3(snap)
        self.assertEqual(out, snap)

    def test_rejects_v1(self):
        with self.assertRaises(SnapshotVersionError) as ctx:
            migrate_v2_to_v3(_v1())
        self.assertEqual(ctx.exception.level, "v2->v3")

    def test_rejects_non_dict_messages(self):
        with self.assertRaises(SnapshotStructureError):
            migrate_v2_to_v3(_v2(messages="oops"))

    def test_unknown_collision_rejected(self):
        snap = _v2(**{"foo": 2})
        snap[UNKNOWN_BUCKET] = {"foo": 1}
        with self.assertRaises(SnapshotStructureError):
            migrate_v2_to_v3(snap)


class ChainTest(unittest.TestCase):
    """链式入口：完整场景。"""

    def test_v1_straight_to_v3(self):
        ok, out, error = migrate(_v1())
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual(out["schema_version"], 3)
        self.assertEqual([m["role"] for m in out["messages"]],
                         ["user", "assistant"])
        self.assertEqual([m["seq"] for m in out["messages"]], [0, 1])
        self.assertEqual(out[UNKNOWN_BUCKET]["custom_field"],
                         {"keep": [1, 2, 3]})

    def test_already_v3_unchanged(self):
        snap = _v3()
        ok, out, error = migrate(snap)
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual(out, snap)
        self.assertIsNot(out, snap)

    def test_string_version_2(self):
        snap = _v2(schema_version="2")
        ok, out, error = migrate(snap)
        self.assertTrue(ok, error)
        self.assertEqual(out["schema_version"], 3)
        self.assertEqual(out["messages"][1]["seq"], 1)

    def test_missing_version_warns_exactly_once(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            ok, out, error = migrate(_v1())
        self.assertTrue(ok, error)
        self.assertEqual(out["schema_version"], 3)
        self.assertEqual(len(caught), 1)

    def test_rollback_on_step_failure(self):
        snap = _v1(history=[{"role": "user"}, 42])
        ok, out, error = migrate(snap)
        self.assertFalse(ok)
        self.assertEqual(out, snap)                     # 原快照，不是半迁移对象
        self.assertNotIn("schema_version", out)
        self.assertNotIn(UNKNOWN_BUCKET, out)
        self.assertEqual(error["code"], "bad_structure")
        self.assertEqual(error["level"], "v1->v2")
        self.assertEqual(error["path"], "$.messages[1]")

    def test_rollback_returns_independent_copy(self):
        snap = _v1(history=[42])
        ok, out, _error = migrate(snap)
        self.assertFalse(ok)
        out["injected"] = True
        self.assertNotIn("injected", snap)

    def test_version_too_new_rejected(self):
        snap = _v3(schema_version=4)
        ok, out, error = migrate(snap)
        self.assertFalse(ok)
        self.assertEqual(out, snap)
        self.assertEqual(error["code"], "version_too_new")
        self.assertEqual(error["version"], 4)

    def test_non_json_input_rejected(self):
        snap = _v1(context={"bad": {1, 2}})
        ok, out, error = migrate(snap)
        self.assertFalse(ok)
        self.assertEqual(out, snap)
        self.assertEqual(error["code"], "non_json_type")
        self.assertEqual(error["path"], "$.context.bad")

    def test_non_mapping_rejected(self):
        ok, out, error = migrate([1, 2, 3])
        self.assertFalse(ok)
        self.assertEqual(out, [1, 2, 3])
        self.assertEqual(error["code"], "not_a_mapping")

    def test_migrate_returns_three_tuple(self):
        result = migrate(_v1())
        self.assertIsInstance(result, tuple)
        self.assertEqual(len(result), 3)

    def test_verbose_returns_warnings(self):
        ok, _out, error, notes = migrate_verbose(_v1())
        self.assertTrue(ok)
        self.assertIsNone(error)
        self.assertEqual([n["code"] for n in notes], ["schema_version_missing"])

    def test_output_is_json_serializable(self):
        ok, out, _error = migrate(_v1())
        self.assertTrue(ok)
        text = json.dumps(out, allow_nan=False, sort_keys=True)
        self.assertIn('"schema_version": 3', text)

    def test_success_does_not_mutate_input(self):
        snap = _v1()
        before = copy.deepcopy(snap)
        ok, _out, _error = migrate(snap)
        self.assertTrue(ok)
        self.assertEqual(snap, before)

    def test_error_payload_is_json_native(self):
        _ok, _out, error = migrate(_v1(context={"bad": b"x"}))
        validate_json_native(error)        # 结构化 error 自身必须可序列化

    def test_steps_are_individually_idempotent_in_sequence(self):
        v2 = migrate_v1_to_v2(_v1())
        self.assertEqual(migrate_v1_to_v2(v2), v2)
        v3 = migrate_v2_to_v3(v2)
        self.assertEqual(migrate_v2_to_v3(v3), v3)
        self.assertEqual(migrate(v3)[1], v3)


class L10nTest(unittest.TestCase):
    """十语种词条块：语种齐全 + 占位符跨语种一致。"""

    def test_all_languages_present(self):
        self.assertEqual(len(MESSAGES_L10N), 11)
        for key, table in MESSAGES_L10N.items():
            with self.subTest(key=key):
                self.assertEqual(set(table), set(LANGS))
                for lang, text in table.items():
                    self.assertTrue(text.strip(), "%s/%s 为空" % (key, lang))

    def test_placeholders_consistent(self):
        for key, table in MESSAGES_L10N.items():
            with self.subTest(key=key):
                base = set(_PLACEHOLDER.findall(table["zh"]))
                for lang, text in table.items():
                    self.assertEqual(set(_PLACEHOLDER.findall(text)), base,
                                     "%s/%s 占位符不一致" % (key, lang))


if __name__ == "__main__":
    unittest.main(verbosity=2)
