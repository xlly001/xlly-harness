# -*- coding: utf-8 -*-
"""交接协议测试：JSON 封包硬校验 / 能力协商 / 版本拒绝 / 幂等重放 / 两进程模拟。

运行：
    python -m unittest tests.handoff_protocol_test -v

关注四类反例：
  1. 不可序列化字段必须在打包时点名（不 ``default=str`` 悄悄转字符串）；
  2. 版本不匹配只有「拒绝」一种行为（``degraded=False``），不降级；
  3. 同一 ``handoff_id`` 重复投递时续跑回调只被调用一次；
  4. 两个真实进程：B 先报能力 → A 协商并落盘 → B 解包续跑 → 报告完成，
     再投一次同一封包，验证被幂等台账挡住。

数据根隔离：全部落在本测试私有临时目录，结束后删除。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

PORTABLE = os.path.dirname(ROOT)
TMP_ROOT = os.path.join(PORTABLE, "runtime", "tmp", "handoff-protocol")
os.makedirs(TMP_ROOT, exist_ok=True)

from xlly_harness.core import handoff_protocol as HP            # noqa: E402

#: 子进程脚本：模拟「另一台设备 B」——先报能力，再收包续跑并回报。
CHILD_SRC = r'''
import json, os, sys
from xlly_harness.core import handoff_protocol as HP

mode, envelope_path, ledger_root, out_path = sys.argv[1:5]
if mode == "caps":
    data = HP.local_capabilities()
elif mode == "receive":
    envelope = HP.load_envelope(envelope_path)
    ledger = HP.IdempotencyLedger(ledger_root)
    marker = os.path.join(ledger_root, "resume-runs.log")

    def resume(payload):
        with open(marker, "a", encoding="utf-8") as f:
            f.write(str(payload.get("task_id", "")) + "\n")
        return {"resumed": payload.get("task_id", "")}

    data = HP.receive(envelope, ledger, resume=resume)
else:
    raise SystemExit("bad mode: %s" % mode)

with open(out_path, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False)
'''


def _payload(task_id="T-42"):
    return {
        "task_id": task_id,
        "steps": [
            {"id": "n1", "state": "SUCCESS", "output": "ok"},
            {"id": "n2", "state": "PENDING"},
        ],
    }


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hproto-", dir=TMP_ROOT)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _child(self, mode, envelope, ledger, out):
        env = dict(os.environ)
        env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
        env["XLLY_DATA"] = os.path.join(self.dir, "data")
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(
            [sys.executable, "-c", CHILD_SRC, mode, envelope, ledger, out],
            cwd=ROOT, env=env, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=120)
        self.assertEqual(proc.returncode, 0,
                         proc.stderr.decode("utf-8", "replace"))
        with open(out, encoding="utf-8") as f:
            return json.load(f)

    def _path(self, name):
        return os.path.join(self.dir, name)

    @staticmethod
    def _lines(path):
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            return [x for x in f.read().splitlines() if x]


class EnvelopeJsonSafetyTest(_Base):
    """封包必须可 json.dumps；不可序列化字段点名，不 default=str。"""

    def test_pack_is_json_dumps_and_checksum_matches(self):
        env = HP.pack(_payload(), handoff_id="h-1", session_id="S-1",
                      origin="A", target="B", now=1794200000.0)
        text = json.dumps(env, ensure_ascii=False, allow_nan=False)
        self.assertIn('"handoff_id": "h-1"', text)
        self.assertEqual(env["checksum"]["algo"], "sha256")
        self.assertEqual(env["checksum"]["value"],
                         HP.checksum_of(env["payload"]))
        info = HP.unpack(env)
        self.assertEqual(info["handoff_id"], "h-1")
        self.assertEqual(info["payload"]["task_id"], "T-42")

    def test_unserializable_fields_named(self):
        cases = [
            ({"session": {"hook": lambda x: x}}, "payload.session.hook",
             "function"),
            ({"blob": b"raw"}, "payload.blob", "bytes"),
            ({"tags": {"a", "b"}}, "payload.tags", "set"),
            ({"pair": ("a", "b")}, "payload.pair", "tuple"),
            ({"ratio": float("nan")}, "payload.ratio", "non_finite_float"),
            ({"inf": float("inf")}, "payload.inf", "non_finite_float"),
        ]
        for payload, field, kind in cases:
            with self.subTest(field=field):
                with self.assertRaises(HP.UnserializableFieldError) as ctx:
                    HP.pack(payload, handoff_id="h-1")
                self.assertEqual(ctx.exception.field, field)
                self.assertEqual(ctx.exception.kind, kind)
                self.assertIn(field, str(ctx.exception))
                self.assertEqual(ctx.exception.code, "unserializable_field")

    def test_non_str_key_rejected_not_coerced(self):
        with self.assertRaises(HP.UnserializableFieldError) as ctx:
            HP.pack({1: "x"}, handoff_id="h-1")
        self.assertEqual(ctx.exception.kind, "non_str_key")
        self.assertTrue(ctx.exception.field.startswith("payload"))

    def test_top_level_object_rejected(self):
        with self.assertRaises(HP.UnserializableFieldError) as ctx:
            HP.pack(object(), handoff_id="h-1")
        self.assertEqual(ctx.exception.field, "payload")
        self.assertEqual(ctx.exception.kind, "object")

    def test_nested_bad_field_path_is_exact(self):
        payload = {"session": {"history": [{"role": "user"}, {"bad": object()}]}}
        with self.assertRaises(HP.UnserializableFieldError) as ctx:
            HP.pack(payload, handoff_id="h-1")
        self.assertEqual(ctx.exception.field, "payload.session.history[1].bad")


class NegotiationTest(_Base):
    """能力协商：先问对端能不能接，任何不满足都拒绝且不降级。"""

    def test_local_capabilities_accept(self):
        caps = HP.local_capabilities()
        out = HP.negotiate(caps)
        self.assertTrue(out["ok"])
        self.assertFalse(out["degraded"])
        self.assertEqual(out["envelope_version"], HP.VERSION)
        self.assertEqual(out["code"], "ok")

    def test_rejections_are_not_degraded(self):
        base = HP.local_capabilities()
        cases = []
        caps = dict(base)
        caps["protocol"] = "other.protocol"
        cases.append((caps, "protocol_mismatch"))
        caps = dict(base)
        caps["protocol_version"] = 2
        cases.append((caps, "protocol_version_mismatch"))
        caps = dict(base)
        caps["envelope_schema"] = "other.schema"
        cases.append((caps, "schema_mismatch"))
        caps = dict(base)
        caps["envelope_version"] = HP.VERSION - 1
        cases.append((caps, "version_mismatch"))
        caps = dict(base)
        caps["features"] = ["json_envelope"]
        cases.append((caps, "missing_features"))
        for caps, code in cases:
            with self.subTest(code=code):
                out = HP.negotiate(caps)
                self.assertFalse(out["ok"])
                self.assertEqual(out["code"], code)
                self.assertFalse(out["degraded"])
                self.assertEqual(out["policy"], "reject")
                self.assertTrue(out["notice"])


class EnvelopeVerifyTest(_Base):
    """schema / 版本 / 校验和；版本不匹配写死为拒绝。"""

    def _env(self):
        return HP.pack(_payload(), handoff_id="h-1", session_id="S-1")

    def test_schema_mismatch(self):
        env = self._env()
        env["schema"] = "other.module"
        out = HP.verify_result(env)
        self.assertFalse(out["ok"])
        self.assertEqual(out["code"], "schema_mismatch")
        self.assertFalse(out["degraded"])

    def test_version_policy_is_reject_both_directions(self):
        self.assertEqual(HP.VERSION_MISMATCH_POLICY, "reject")
        for bad in (HP.VERSION + 1, HP.MIN_VERSION - 1, "2", True):
            with self.subTest(version=bad):
                env = self._env()
                env["version"] = bad
                out = HP.verify_result(env)
                self.assertFalse(out["ok"])
                self.assertEqual(out["code"], "version_mismatch")
                self.assertFalse(out["degraded"])
                self.assertEqual(out["policy"], "reject")

    def test_version_mismatch_never_calls_resume(self):
        env = self._env()
        env["version"] = HP.VERSION + 1
        ledger = HP.IdempotencyLedger(self._path("ledger"))
        called = []
        with self.assertRaises(HP.VersionMismatch):
            HP.receive(env, ledger, resume=lambda p: called.append(p))
        self.assertEqual(called, [])
        self.assertFalse(os.path.exists(ledger.path))

    def test_checksum_tamper_rejected(self):
        env = self._env()
        env["payload"]["task_id"] = "T-99"
        out = HP.verify_result(env)
        self.assertFalse(out["ok"])
        self.assertEqual(out["code"], "checksum_mismatch")
        self.assertEqual(out["field"], "checksum")

    def test_save_and_load_envelope(self):
        env = self._env()
        path = HP.save_envelope(env, self._path("envelope.json"))
        loaded = HP.load_envelope(path)
        self.assertEqual(loaded["handoff_id"], "h-1")


class IdempotencyTest(_Base):
    """同一 handoff_id 只生效一次；改包重放判冲突。"""

    def test_duplicate_is_blocked(self):
        env = HP.pack(_payload(), handoff_id="h-dup")
        ledger = HP.IdempotencyLedger(self._path("root"))
        calls = []

        def resume(payload):
            calls.append(payload["task_id"])
            return {"done": True}

        first = HP.receive(env, ledger, resume=resume)
        second = HP.receive(env, ledger, resume=resume)
        self.assertTrue(first["applied"])
        self.assertEqual(first["code"], "applied")
        self.assertFalse(second["applied"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["code"], "duplicate")
        self.assertEqual(calls, ["T-42"])
        stats = ledger.stats()
        self.assertEqual(stats["applied_total"], 1)
        self.assertEqual(stats["duplicate_total"], 1)
        self.assertEqual(stats["entries"], 1)

    def test_same_id_different_checksum_conflicts(self):
        ledger = HP.IdempotencyLedger(self._path("root"))
        first = HP.pack(_payload("T-1"), handoff_id="h-x")
        second = HP.pack(_payload("T-2"), handoff_id="h-x")
        self.assertTrue(HP.receive(first, ledger)["applied"])
        out = HP.receive(second, ledger)
        self.assertFalse(out["ok"])
        self.assertFalse(out["applied"])
        self.assertEqual(out["code"], "idempotency_conflict")
        self.assertEqual(ledger.stats()["applied_total"], 1)

    def test_resume_failure_allows_retry(self):
        env = HP.pack(_payload(), handoff_id="h-retry")
        ledger = HP.IdempotencyLedger(self._path("root"))
        attempts = []

        def boom(payload):
            attempts.append(1)
            raise RuntimeError("resume exploded")

        with self.assertRaises(RuntimeError):
            HP.receive(env, ledger, resume=boom)
        self.assertEqual(ledger.lookup("h-retry")["status"], "failed")
        out = HP.receive(env, ledger, resume=lambda p: {"ok": True})
        self.assertTrue(out["applied"])
        self.assertEqual(out["code"], "applied")

    def test_corrupt_ledger_is_quarantined(self):
        root = self._path("root")
        ledge_dir = os.path.join(root, HP.LEDGER_DIRNAME)
        os.makedirs(ledge_dir, exist_ok=True)
        bad_path = os.path.join(ledge_dir, HP.LEDGER_FILENAME)
        with open(bad_path, "w", encoding="utf-8") as f:
            f.write("{not-json")
        ledger = HP.IdempotencyLedger(root)
        self.assertEqual(ledger.stats()["entries"], 0)
        names = os.listdir(ledge_dir)
        self.assertTrue(any(n.startswith(HP.LEDGER_FILENAME + ".corrupt-")
                            for n in names), names)
        self.assertFalse(os.path.exists(bad_path))
        self.assertIn("corrupt", ledger.last_notice.lower())


class TwoProcessSimulationTest(_Base):
    """真两进程：B 报能力 → A 协商打包落盘 → B 解包续跑 → 重放被挡。"""

    def test_handoff_then_replay(self):
        caps_path = self._path("caps.json")
        caps = self._child("caps", "-", "-", caps_path)
        self.assertEqual(caps["protocol"], HP.PROTOCOL)
        negotiated = HP.negotiate(caps)
        self.assertTrue(negotiated["ok"])

        envelope_path = self._path("envelope.json")
        envelope = HP.pack(_payload(), handoff_id="hid-2026-1110",
                           session_id="S-1", origin="device-A",
                           target="device-B")
        HP.save_envelope(envelope, envelope_path)

        ledger_root = self._path("device-b")
        first = self._child("receive", envelope_path, ledger_root,
                            self._path("report-1.json"))
        self.assertTrue(first["ok"])
        self.assertTrue(first["applied"])
        self.assertFalse(first["duplicate"])
        self.assertEqual(first["code"], "applied")
        self.assertEqual(first["handoff_id"], "hid-2026-1110")
        self.assertEqual(first["result"], {"resumed": "T-42"})
        marker = os.path.join(ledger_root, "resume-runs.log")
        self.assertEqual(self._lines(marker), ["T-42"])

        second = self._child("receive", envelope_path, ledger_root,
                             self._path("report-2.json"))
        self.assertTrue(second["ok"])
        self.assertFalse(second["applied"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["code"], "duplicate")
        self.assertEqual(self._lines(marker), ["T-42"])

        stats = HP.IdempotencyLedger(ledger_root).stats()
        self.assertEqual(stats["applied_total"], 1)
        self.assertEqual(stats["duplicate_total"], 1)
        self.assertEqual(stats["entries"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
