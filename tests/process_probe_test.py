# -*- coding: utf-8 -*-
"""进程存活探测（``core.process_probe``）验收测试。

钉住的行为：
  1. 四态互不相同；``ProbeResult`` 的 ``bool()`` 被禁止，只能走语义方法；
  2. ``now`` 必传、``stale_after`` 必为正数，非法输入抛 ``ProbeError``；
  3. 心跳陈旧 -> ``STALE``；时钟回拨 -> ``STALE`` + ``clock_backwards``；
  4. 启动指纹不一致 -> ``PID_REUSED``（instance / started_at 两条路径）；
  5. 锁文件不存在 -> ``DEAD``；锁在 -> 继续用心跳判定；
  6. ``beat`` 原子写 + 同实例 ``min_interval`` 节流；
  7. 模块源码不出现向 pid 发信号 / 第三方进程库 / 读系统时钟 / 平台分支。

运行：``python tests/process_probe_test.py``
"""
import json
import os
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

# 独立数据根：不碰真实用户目录，进程退出时自动清理。
_DATA_ROOT = tempfile.TemporaryDirectory(prefix="xlly-process-probe-")
os.environ["XLLY_DATA"] = _DATA_ROOT.name

from xlly_harness.core import process_probe as PP  # noqa: E402


class ProcessProbeTest(unittest.TestCase):
    """全部用例只操作 ``TemporaryDirectory``，不向仓库写文件。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="probe-case-")
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.rec = os.path.join(self.dir, "node.probe.json")
        self.lock = self.rec + ".lock"

    def _seed(self, *, instance_id="inst-a", started_at=100.0,
              last_beat=900.0, pid=4242, schema=PP.PROBE_SCHEMA):
        record = {
            "schema": schema,
            "version": PP.PROBE_VERSION,
            "instance_id": instance_id,
            "started_at": started_at,
            "last_beat": last_beat,
            "pid": pid,
        }
        with open(self.rec, "w", encoding="utf-8") as handle:
            json.dump(record, handle)

    def _read(self):
        with open(self.rec, encoding="utf-8") as handle:
            return json.load(handle)

    def _hold_lock(self):
        with open(self.lock, "w", encoding="utf-8") as handle:
            handle.write("held")
        self.addCleanup(lambda: os.path.exists(self.lock)
                        and os.remove(self.lock))

    # ---------------------------------------------------------- 四态
    def test_states_are_distinct_and_bool_is_blocked(self):
        self.assertEqual(len(set(PP.STATES)), 4)
        self.assertEqual(set(PP.STATES),
                         {PP.ALIVE, PP.STALE, PP.PID_REUSED, PP.DEAD})
        self._seed()
        alive = PP.probe(self.rec, now=910.0, stale_after=30.0,
                         expected_instance_id="inst-a",
                         expected_started_at=100.0)
        self.assertEqual(alive.state, PP.ALIVE)
        self.assertTrue(alive.is_usable())
        self.assertFalse(alive.is_gone())
        self.assertFalse(alive.is_stale())
        with self.assertRaises(TypeError):
            bool(alive)
        stale = PP.probe(self.rec, now=1000.0, stale_after=30.0,
                         expected_instance_id="inst-a")
        self.assertEqual(stale.state, PP.STALE)
        self.assertFalse(stale.is_usable())
        self.assertFalse(stale.is_gone())
        with self.assertRaises(TypeError):
            bool(stale)

    def test_to_dict_is_json_serializable(self):
        self._seed()
        result = PP.probe(self.rec, now=910.0, stale_after=30.0)
        payload = result.to_dict()
        json.dumps(payload)
        self.assertEqual(payload["state"], PP.ALIVE)
        self.assertTrue(payload["usable"])
        self.assertTrue(payload["message_key"].startswith("proc.probe."))

    # ---------------------------------------------------------- 时间入参
    def test_now_is_required(self):
        self._seed()
        with self.assertRaises(PP.ProbeError) as ctx:
            PP.probe(self.rec)
        self.assertEqual(ctx.exception.message_key,
                         "proc.probe.error.missing_now")
        with self.assertRaises(PP.ProbeError) as ctx:
            PP.probe(self.rec, now=None)
        self.assertEqual(ctx.exception.message_key,
                         "proc.probe.error.missing_now")
        with self.assertRaises(PP.ProbeError) as ctx:
            PP.beat(self.rec, "inst-a")
        self.assertEqual(ctx.exception.message_key,
                         "proc.probe.error.missing_now")

    def test_bad_now_and_stale_after_raise(self):
        self._seed()
        for bad in ("now", float("nan"), float("inf"), True, [1]):
            with self.assertRaises(PP.ProbeError) as ctx:
                PP.probe(self.rec, now=bad)
            self.assertEqual(ctx.exception.message_key,
                             "proc.probe.error.bad_now")
        for bad in (0, -1, "5", None, True, float("nan"), float("inf")):
            with self.assertRaises(PP.ProbeError) as ctx:
                PP.probe(self.rec, now=1000.0, stale_after=bad)
            self.assertEqual(ctx.exception.message_key,
                             "proc.probe.error.bad_stale_after")

    def test_same_now_is_deterministic(self):
        self._seed()
        first = PP.probe(self.rec, now=1234.5, stale_after=30.0).to_dict()
        second = PP.probe(self.rec, now=1234.5, stale_after=30.0).to_dict()
        self.assertEqual(first, second)
        self.assertEqual(first["evidence"]["now"], 1234.5)

    # ---------------------------------------------------------- 心跳
    def test_heartbeat_boundary_and_stale(self):
        self._seed(last_beat=900.0)
        fresh = PP.probe(self.rec, now=930.0, stale_after=30.0)
        self.assertEqual(fresh.state, PP.ALIVE)
        self.assertAlmostEqual(fresh.evidence["heartbeat_age"], 30.0)
        stale = PP.probe(self.rec, now=930.001, stale_after=30.0)
        self.assertEqual(stale.state, PP.STALE)
        self.assertEqual(stale.reason, "heartbeat_stale")
        self.assertAlmostEqual(stale.evidence["heartbeat_age"], 30.001)

    def test_clock_backwards_is_stale(self):
        self._seed(last_beat=1000.0)
        result = PP.probe(self.rec, now=900.0, stale_after=30.0)
        self.assertEqual(result.state, PP.STALE)
        self.assertEqual(result.reason, "clock_backwards")
        self.assertTrue(result.evidence["clock_backwards"])
        self.assertAlmostEqual(result.evidence["heartbeat_age"], -100.0)

    # ---------------------------------------------------------- 指纹
    def test_instance_mismatch_is_pid_reused(self):
        self._seed(instance_id="inst-old")
        result = PP.probe(self.rec, now=910.0, stale_after=30.0,
                          expected_instance_id="inst-new")
        self.assertEqual(result.state, PP.PID_REUSED)
        self.assertEqual(result.reason, "instance_mismatch")
        self.assertEqual(result.evidence["identity"], "instance_mismatch")
        self.assertEqual(result.evidence["instance_expected"], "inst-new")
        self.assertEqual(result.evidence["instance_actual"], "inst-old")
        self.assertTrue(result.is_gone())

    def test_started_at_mismatch_is_pid_reused(self):
        self._seed(instance_id="inst-a", started_at=100.0)
        result = PP.probe(self.rec, now=910.0, stale_after=30.0,
                          expected_instance_id="inst-a",
                          expected_started_at=250.0)
        self.assertEqual(result.state, PP.PID_REUSED)
        self.assertEqual(result.reason, "started_at_mismatch")
        self.assertEqual(result.evidence["identity"], "started_at_mismatch")
        self.assertEqual(result.evidence["started_at_expected"], 250.0)
        self.assertEqual(result.evidence["started_at_actual"], 100.0)

    def test_identity_precedes_heartbeat(self):
        self._seed(instance_id="inst-old", last_beat=100.0)
        result = PP.probe(self.rec, now=1000.0, stale_after=30.0,
                          expected_instance_id="inst-new")
        self.assertEqual(result.state, PP.PID_REUSED)
        self.assertEqual(result.reason, "instance_mismatch")

    def test_unchecked_identity_is_recorded(self):
        self._seed()
        result = PP.probe(self.rec, now=910.0, stale_after=30.0)
        self.assertEqual(result.evidence["identity"], "unchecked")
        self.assertEqual(result.state, PP.ALIVE)

    # ---------------------------------------------------------- 锁
    def test_lock_free_is_dead(self):
        self._seed()
        result = PP.probe(self.rec, now=910.0, stale_after=30.0,
                          check_lock=True)
        self.assertEqual(result.state, PP.DEAD)
        self.assertEqual(result.reason, "lock_free")
        self.assertFalse(result.is_usable())
        self.assertTrue(result.is_gone())
        self.assertFalse(os.path.exists(self.lock))

    def test_lock_held_keeps_heartbeat_judgement(self):
        self._seed()
        self._hold_lock()
        result = PP.probe(self.rec, now=910.0, stale_after=30.0,
                          check_lock=True)
        self.assertEqual(result.state, PP.ALIVE)
        self.assertEqual(result.evidence["lock"], "held")

    def test_lock_held_but_heartbeat_old_is_stale(self):
        self._seed(last_beat=100.0)
        self._hold_lock()
        result = PP.probe(self.rec, now=1000.0, stale_after=30.0,
                          check_lock=True)
        self.assertEqual(result.state, PP.STALE)
        self.assertEqual(result.reason, "heartbeat_stale")
        self.assertEqual(result.evidence["lock"], "held")

    def test_lock_unreadable_raises(self):
        self._seed()
        missing_dir = os.path.join(self.dir, "nope", "x.lock")
        with self.assertRaises(PP.ProbeError) as ctx:
            PP.probe(self.rec, now=910.0, stale_after=30.0,
                     check_lock=True, lock_path=missing_dir)
        self.assertEqual(ctx.exception.message_key,
                         "proc.probe.error.lock_unreadable")

    # ---------------------------------------------------------- 记录异常
    def test_missing_record_is_dead(self):
        result = PP.probe(self.rec, now=1000.0, stale_after=30.0)
        self.assertEqual(result.state, PP.DEAD)
        self.assertEqual(result.reason, "record_missing")
        self.assertIsNone(result.evidence["last_beat"])

    def test_corrupt_record_is_dead(self):
        with open(self.rec, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        result = PP.probe(self.rec, now=1000.0, stale_after=30.0)
        self.assertEqual(result.state, PP.DEAD)
        self.assertEqual(result.reason, "record_corrupt")
        self.assertTrue(result.evidence["detail"].startswith("unreadable:"))

    def test_schema_mismatch_is_dead(self):
        self._seed(schema="other.schema")
        result = PP.probe(self.rec, now=910.0, stale_after=30.0)
        self.assertEqual(result.state, PP.DEAD)
        self.assertEqual(result.reason, "record_corrupt")
        self.assertEqual(result.evidence["detail"], "schema_mismatch")

    # ---------------------------------------------------------- 心跳写入
    def test_beat_writes_atomic_record(self):
        out = PP.beat(self.rec, "inst-a", 1000.0, started_at=100.0, pid=4242)
        self.assertTrue(out["ok"])
        self.assertTrue(out["written"])
        self.assertFalse(out["throttled"])
        record = self._read()
        self.assertEqual(record["schema"], PP.PROBE_SCHEMA)
        self.assertEqual(record["version"], PP.PROBE_VERSION)
        self.assertEqual(record["instance_id"], "inst-a")
        self.assertEqual(record["started_at"], 100.0)
        self.assertEqual(record["last_beat"], 1000.0)
        self.assertEqual(record["pid"], 4242)
        self.assertEqual(os.listdir(self.dir), ["node.probe.json"])

    def test_beat_throttles_same_instance(self):
        PP.beat(self.rec, "inst-a", 1000.0, min_interval=10.0)
        out = PP.beat(self.rec, "inst-a", 1005.0, min_interval=10.0)
        self.assertTrue(out["throttled"])
        self.assertFalse(out["written"])
        self.assertEqual(out["last_beat"], 1000.0)
        self.assertEqual(self._read()["last_beat"], 1000.0)
        later = PP.beat(self.rec, "inst-a", 1011.0, min_interval=10.0)
        self.assertTrue(later["written"])
        self.assertEqual(self._read()["last_beat"], 1011.0)

    def test_beat_other_instance_not_throttled(self):
        PP.beat(self.rec, "inst-a", 1000.0, min_interval=10.0)
        out = PP.beat(self.rec, "inst-b", 1005.0, min_interval=10.0)
        self.assertTrue(out["written"])
        record = self._read()
        self.assertEqual(record["instance_id"], "inst-b")
        self.assertEqual(record["started_at"], 1005.0)

    def test_beat_preserves_started_at_for_same_instance(self):
        PP.beat(self.rec, "inst-a", 100.0, started_at=100.0)
        PP.beat(self.rec, "inst-a", 200.0)
        self.assertEqual(self._read()["started_at"], 100.0)

    def test_beat_roundtrip_probe(self):
        instance = "inst-" + os.urandom(8).hex()
        PP.beat(self.rec, instance, 500.0)
        result = PP.probe(self.rec, now=510.0, stale_after=30.0,
                          expected_instance_id=instance,
                          expected_started_at=500.0, check_lock=True)
        # 没有锁文件 -> 确定性不在场证明，即使心跳很新也判 DEAD。
        self.assertEqual(result.state, PP.DEAD)
        self.assertEqual(result.reason, "lock_free")

    def test_beat_validation(self):
        for kwargs in ({"instance_id": ""}, {"instance_id": None},
                       {"instance_id": "x", "min_interval": -1},
                       {"instance_id": "x", "pid": 0},
                       {"instance_id": "x", "pid": True},
                       {"instance_id": "x", "started_at": "y"},
                       {"instance_id": "x", "extra": []}):
            with self.assertRaises(PP.ProbeError):
                PP.beat(self.rec, kwargs.pop("instance_id"), 1000.0,
                        **kwargs)
        with self.assertRaises(PP.ProbeError) as ctx:
            PP.beat("", "inst-a", 1000.0)
        self.assertEqual(ctx.exception.message_key,
                         "proc.probe.error.bad_path")

    def test_probe_validation(self):
        self._seed()
        with self.assertRaises(PP.ProbeError) as ctx:
            PP.probe(self.rec, now=1000.0, expected_instance_id="")
        self.assertEqual(ctx.exception.message_key,
                         "proc.probe.error.bad_expected_instance")
        with self.assertRaises(PP.ProbeError) as ctx:
            PP.probe(self.rec, now=1000.0, expected_started_at="x")
        self.assertEqual(ctx.exception.message_key,
                         "proc.probe.error.bad_started_at")

    # ---------------------------------------------------------- 源码红线
    def test_source_has_no_forbidden_probe(self):
        with open(PP.__file__, encoding="utf-8") as handle:
            source = handle.read()
        for token in ("os.kill", "psutil", "time.time(", "os.name",
                      "sys.platform", "platform.system"):
            self.assertNotIn(token, source)
        self.assertNotIn("print(", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
