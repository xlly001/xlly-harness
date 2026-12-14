# -*- coding: utf-8 -*-
"""checkpoint 存储后端（core/checkpoint_store.py）回归测试。

覆盖：
  A. 真实跨进程往返：父进程 ``put`` -> 子进程 ``get`` -> 反序列化 -> 字段逐项比对；
  B. 原子性：目标文件不被直接覆盖（先 ``*.tmp`` 再 ``os.replace``）；replace
     失败时旧内容完好、临时文件清零、异常点名路径；
  C. 损坏必须报错：缺键、截断、校验和翻转、magic 损坏、key 错位都抛异常并带路径；
  D. key 白名单：``..`` / ``/`` / 空串 / 超长 / 空格一律 InvalidKeyError；
  E. list / delete：只认 ``*.ckpt``，临时文件与无关文件不进列表，删除幂等；
  F. 可插拔：``file://``、未注册 scheme、工厂返回值类型校验、重复注册保护。

数据根与临时产物全部落在独立临时目录，不碰真实 data/。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

# 导入 xlly_harness 前先钉住私有数据根，避免污染真实 data/。
_BOOT_ROOT = tempfile.mkdtemp(prefix="xlly-checkpoint-store-test-")
os.environ["XLLY_DATA"] = _BOOT_ROOT

from xlly_harness.core import checkpoint_store as CS  # noqa: E402

#: 子进程脚本：**只经存储后端**读字节并反序列化，不共享父进程任何对象。
_CHILD = """
import json
import sys

from xlly_harness.core.checkpoint_store import open_store

store = open_store(sys.argv[1])
raw = store.get(sys.argv[2])
sys.stdout.write(json.dumps(json.loads(raw.decode("utf-8")),
                            ensure_ascii=False, sort_keys=True))
"""


def tearDownModule():
    shutil.rmtree(_BOOT_ROOT, ignore_errors=True)


class MemoryStore(CS.CheckpointStore):
    """测试用的最小可插拔后端（验证接口可被第三方实现）。"""

    def __init__(self, location):
        self.location = location
        self.data = {}

    def put(self, key, data):
        key = CS.validate_key(key)
        self.data[key] = bytes(data)
        return "mem://%s/%s" % (self.location, key)

    def get(self, key):
        return self.data[CS.validate_key(key)]

    def list(self):
        return sorted(self.data)

    def delete(self, key):
        return self.data.pop(CS.validate_key(key), None) is not None


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="case-", dir=_BOOT_ROOT)
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = CS.LocalDirStore(self.dir)

    def _path(self, key):
        return os.path.join(self.dir, key + CS.SUFFIX)

    def _overwrite(self, key, blob):
        with open(self._path(key), "wb") as fh:
            fh.write(blob)

    def _read(self, key):
        with open(self._path(key), "rb") as fh:
            return fh.read()


class RoundTripTest(_Base):
    """A. 真实跨进程往返。"""

    def test_put_get_in_new_process_fields_equal(self):
        doc = {
            "session_id": "sess-往返-01",
            "state": "paused",
            "created_at": 1700000000.5,
            "epoch": 7,
            "context": {"messages": [{"role": "user", "content": "跑长任务"}],
                        "n": 2},
            "cursor": {"seq": 42},
            "dag": {"n1": {"state": "success", "attempts": 2}},
        }
        key = "sess-roundtrip-01"
        path = self.store.put(key, json.dumps(doc, ensure_ascii=False))
        self.assertTrue(os.path.isabs(path))
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.path.basename(path), key + CS.SUFFIX)

        env = dict(os.environ)
        env["PYTHONPATH"] = REPO + os.pathsep + env.get("PYTHONPATH", "")
        env["XLLY_DATA"] = _BOOT_ROOT
        out = subprocess.run(
            [sys.executable, "-c", _CHILD, self.dir, key],
            cwd=REPO, env=env, capture_output=True, text=True,
            encoding="utf-8", timeout=120)
        self.assertEqual(out.returncode, 0,
                         "child stderr:\n%s" % (out.stderr or ""))
        got = json.loads(out.stdout)
        for field in doc:
            with self.subTest(field=field):
                self.assertEqual(got[field], doc[field])
        self.assertEqual(got, doc)

    def test_str_payload_is_utf8_encoded(self):
        self.store.put("text-key", "中文 payload")
        self.assertEqual(self.store.get("text-key").decode("utf-8"),
                         "中文 payload")


class AtomicityTest(_Base):
    """B. 原子性：先 tmp 再 replace；失败不破坏旧文件。"""

    def test_put_writes_tmp_then_replaces(self):
        seen = []
        real = os.replace

        def spy(src, dst):
            seen.append((os.path.basename(src), os.path.basename(dst)))
            self.assertTrue(src.endswith(CS.TMP_SUFFIX),
                            "临时文件必须以 .tmp 结尾：%s" % src)
            return real(src, dst)

        with mock.patch.object(CS.os, "replace", side_effect=spy):
            self.store.put("k1", b"payload-1")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][1], "k1" + CS.SUFFIX)

    def test_replace_failure_keeps_old_file_and_cleans_tmp(self):
        key = "atomic-01"
        self.store.put(key, b'{"v": 1}')
        before = self.store.get(key)
        with mock.patch.object(CS.os, "replace",
                               side_effect=OSError(28, "disk full")):
            with self.assertRaises(CS.StoreWriteError) as ctx:
                self.store.put(key, b'{"v": 2}')
        self.assertIn(self._path(key), str(ctx.exception))
        self.assertEqual(self.store.get(key), before)
        leftovers = [n for n in os.listdir(self.dir)
                     if n.endswith(CS.TMP_SUFFIX)]
        self.assertEqual(leftovers, [])


class CorruptionTest(_Base):
    """C. 损坏必须报错，绝不返回 None。"""

    def test_missing_key_raises_with_path(self):
        target = self._path("nope")
        with self.assertRaises(CS.CheckpointNotFoundError) as ctx:
            self.store.get("nope")
        self.assertIn(target, str(ctx.exception))
        self.assertEqual(ctx.exception.path, target)
        self.assertEqual(ctx.exception.key, "nope")

    def test_truncated_file_raises_with_path(self):
        self.store.put("trunc", b'{"a": 1}')
        raw = self._read("trunc")
        self._overwrite("trunc", raw[:-5])
        with self.assertRaises(CS.CheckpointCorruptError) as ctx:
            self.store.get("trunc")
        self.assertIn(self._path("trunc"), str(ctx.exception))

    def test_checksum_flip_raises(self):
        self.store.put("flip", b'{"a": 1}')
        raw = bytearray(self._read("flip"))
        raw[-1] ^= 0xFF
        self._overwrite("flip", bytes(raw))
        with self.assertRaises(CS.CheckpointCorruptError) as ctx:
            self.store.get("flip")
        self.assertIn("sha256", str(ctx.exception))

    def test_bad_magic_raises(self):
        self.store.put("magic", b"x")
        raw = self._read("magic")
        self._overwrite("magic", b"NOT-A-CHECKPOINT\n" + raw)
        with self.assertRaises(CS.CheckpointCorruptError):
            self.store.get("magic")

    def test_key_mismatch_raises(self):
        self.store.put("alpha", b"alpha-payload")
        shutil.copyfile(self._path("alpha"), self._path("beta"))
        with self.assertRaises(CS.CheckpointCorruptError) as ctx:
            self.store.get("beta")
        self.assertIn("does not match", str(ctx.exception))

    def test_empty_payload_rejected(self):
        with self.assertRaises(CS.CheckpointStoreError):
            self.store.put("empty", b"")

    def test_non_bytes_payload_rejected(self):
        with self.assertRaises(TypeError):
            self.store.put("bad-type", 123)


class KeyValidationTest(_Base):
    """D. key 白名单（防路径穿越）。"""

    BAD_KEYS = ("", "..", "../x", "a/b", ".hidden", "x y", "a" * 129, "k?x")

    def test_bad_keys_rejected_everywhere(self):
        for key in self.BAD_KEYS:
            with self.subTest(key=key):
                with self.assertRaises(CS.InvalidKeyError):
                    self.store.put(key, b"x")
                with self.assertRaises(CS.InvalidKeyError):
                    self.store.get(key)
                with self.assertRaises(CS.InvalidKeyError):
                    self.store.delete(key)

    def test_good_key_roundtrip(self):
        for key in ("a", "S-01", "sess.2026-11-10_x"):
            with self.subTest(key=key):
                self.store.put(key, b"v")
                self.assertEqual(self.store.get(key), b"v")


class ListDeleteTest(_Base):
    """E. list / delete 口径。"""

    def test_list_only_ckpt_and_delete_idempotent(self):
        self.store.put("b", b"2")
        self.store.put("a", b"1")
        with open(os.path.join(self.dir, "notes.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("x")
        with open(os.path.join(self.dir, ".a.1-x" + CS.TMP_SUFFIX), "wb") as fh:
            fh.write(b"x")
        self.assertEqual(self.store.list(), ["a", "b"])
        self.assertTrue(self.store.delete("b"))
        self.assertFalse(self.store.delete("b"))
        self.assertEqual(self.store.list(), ["a"])

    def test_missing_dir_lists_empty_and_put_creates_it(self):
        missing = CS.LocalDirStore(os.path.join(self.dir, "absent"))
        self.assertEqual(missing.list(), [])
        missing.put("k", b"v")
        self.assertEqual(missing.list(), ["k"])


class BackendFactoryTest(_Base):
    """F. 可插拔后端。"""

    def test_open_plain_path(self):
        store = CS.open_store(self.dir)
        self.assertIsInstance(store, CS.LocalDirStore)
        self.assertEqual(store.root, os.path.abspath(self.dir))

    def test_open_file_uri(self):
        uri = Path(self.dir).as_uri()
        store = CS.open_store(uri)
        self.assertIsInstance(store, CS.LocalDirStore)
        self.assertEqual(store.root, os.path.abspath(self.dir))

    def test_unknown_scheme_raises(self):
        with self.assertRaises(CS.UnsupportedBackendError) as ctx:
            CS.open_store("s3://bucket/key")
        self.assertIn("s3", str(ctx.exception))

    def test_register_and_open_custom_backend(self):
        CS.register_backend("memx", MemoryStore)
        try:
            store = CS.open_store("memx://bucket")
            self.assertIsInstance(store, MemoryStore)
            self.assertEqual(store.location, "bucket")
            store.put("k", b"v")
            self.assertEqual(store.get("k"), b"v")
            with self.assertRaises(ValueError):
                CS.register_backend("memx", MemoryStore)
            CS.register_backend("memx", MemoryStore, replace=True)
        finally:
            CS._BACKENDS.pop("memx", None)

    def test_bad_factory_result_rejected(self):
        CS.register_backend("badx", lambda location: object())
        try:
            with self.assertRaises(TypeError):
                CS.open_store("badx://x")
        finally:
            CS._BACKENDS.pop("badx", None)

    def test_invalid_scheme_name_rejected(self):
        with self.assertRaises(CS.UnsupportedBackendError):
            CS.register_backend("bad scheme", MemoryStore)


if __name__ == "__main__":
    unittest.main(verbosity=2)
