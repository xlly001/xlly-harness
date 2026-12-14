# -*- coding: utf-8 -*-
"""会话租约与双端并发冲突测试（R136.80 / T594–T598）。

覆盖四类核心反例：
  1. 两进程真并发抢锁 → 只有一个赢，另一个 denied（含持有者与到期时间）；
  2. 持有者被杀 + 租约到期 → 接管成功、epoch+1、旧持有者写入被 fence；
  3. 心跳续约写盘失败 → 本地立即降级，不再认为自己持有；
  4. 时钟回拨 → 单调量兜底，不允许无限延长租约。

另外覆盖：字段齐备、损坏文件 fail-closed、跨主机回拨 fail-closed、
释放/非持有者拒绝、接管时的 inflight_tools 对接（不改 checkpoint_bundle 口径）。

运行：``python tests/session_lease_test.py``
"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(TESTS_DIR)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

BASE = os.path.join(REPO, "runtime", "tmp", "session-lease")
os.makedirs(BASE, exist_ok=True)
# 测试用独立数据根，禁止污染真实用户目录。
_DATA_ROOT = tempfile.mkdtemp(prefix="lease-data-", dir=BASE)
os.environ["XLLY_DATA"] = _DATA_ROOT
# [P0-12 C3] 每跑一次曾漏一个 `lease-data-*`：`setUp` 只清 `case-*`，模块根从不回收。
# 用 `arg_parser_test.py:28-30` 的模板收口（父目录 BASE 保留，只删自己这个子目录）。
atexit.register(shutil.rmtree, _DATA_ROOT, True)

from xlly_harness.core import checkpoint_bundle as CK   # noqa: E402
from xlly_harness.core import session_lease as SL      # noqa: E402

CHILD_SRC = r'''# -*- coding: utf-8 -*-
import json
import os
import sys
import time

mode = sys.argv[1]
repo = sys.argv[2]
sys.path.insert(0, repo)
os.environ["XLLY_DATA"] = sys.argv[3]
from xlly_harness.core import session_lease as SL


def emit(path, payload):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


if mode == "race":
    lease_path, owner, ready, go, out = sys.argv[4:9]
    emit(ready, {"ready": 1})
    deadline = time.time() + 15.0
    while not os.path.exists(go) and time.time() < deadline:
        time.sleep(0.002)
    handle = SL.acquire("race-session", owner, path=lease_path, ttl=60.0,
                        tolerance=0.05)
    payload = handle.to_dict()
    payload["pid"] = os.getpid()
    emit(out, payload)
    if handle.ok:
        time.sleep(0.4)          # 赢家把租约保持到输家完成判定
elif mode == "hold":
    lease_path, sid, owner, ttl, out = sys.argv[4:9]
    handle = SL.acquire(sid, owner, path=lease_path, ttl=float(ttl),
                        tolerance=0.05)
    emit(out, handle.to_dict())
    time.sleep(60)               # 等父进程杀掉
elif mode == "take":
    lease_path, sid, owner, ttl, out, snapshot = sys.argv[4:10]
    handle = SL.acquire(sid, owner, path=lease_path, ttl=float(ttl),
                        tolerance=0.05, snapshot=json.loads(snapshot))
    emit(out, handle.to_dict())
else:
    raise SystemExit("unknown mode: %s" % mode)
'''


def _write_child():
    path = os.path.join(BASE, "lease_child_%d.py" % os.getpid())
    with open(path, "w", encoding="utf-8") as f:
        f.write(CHILD_SRC)
    return path


def _spawn(child, mode, lease_path, *extra):
    cmd = [sys.executable, child, mode, REPO, _DATA_ROOT, lease_path]
    cmd.extend(str(x) for x in extra)
    return subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace")


def _wait_file(path, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(path):
            return True
        time.sleep(0.005)
    return False


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _proc_text(proc):
    try:
        out, err = proc.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
    return out, err


class LeaseTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="case-", dir=BASE)
        self.path = os.path.join(self.dir, "lease.json")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def acquire(self, **kw):
        kw.setdefault("session_id", "s1")
        kw.setdefault("owner", "p1")
        kw.setdefault("path", self.path)
        return SL.acquire(**kw)


class TestRecordAndRelease(LeaseTestBase):
    def test_required_fields_on_disk(self):
        h = self.acquire(ttl=30.0)
        self.assertTrue(h.ok, h.result)
        self.assertEqual(h.result["status"], "acquired")
        self.assertEqual(h.result["epoch"], 1)
        disk = _load(self.path)
        for key in SL.REQUIRED_FIELDS:
            self.assertIn(key, disk)
        self.assertEqual(disk["session_id"], "s1")
        self.assertEqual(disk["owner"], "p1")
        self.assertEqual(disk["epoch"], 1)
        self.assertGreater(disk["expires_at"], disk["acquired_at"])
        self.assertGreaterEqual(disk["heartbeat"], disk["acquired_at"])
        self.assertTrue(disk["host"])
        self.assertIsInstance(disk["mono"], float)
        self.assertEqual(disk["pid"], os.getpid())

    def test_release_then_reacquire_resets_epoch(self):
        h = self.acquire(ttl=30.0)
        denied = SL.release(self.path, "s1", "other", h.epoch)
        self.assertFalse(denied["ok"])
        self.assertEqual(denied["reason"], "not_owner")
        released = h.release()
        self.assertTrue(released["ok"], released)
        self.assertEqual(released["status"], "released")
        self.assertEqual(SL.inspect(self.path)["state"], "free")
        h2 = SL.acquire("s1", "p2", path=self.path, ttl=30.0)
        self.assertTrue(h2.ok, h2.result)
        self.assertEqual(h2.epoch, 1)

    def test_corrupt_file_fails_closed_without_overwrite(self):
        os.makedirs(self.dir, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not-json")
        h = self.acquire(ttl=30.0)
        self.assertFalse(h.ok)
        self.assertEqual(h.result["status"], "denied")
        self.assertEqual(h.result["reason"], "corrupt")
        self.assertTrue(h.result["fail_closed"])
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not-json")


class TestTwoProcessRace(LeaseTestBase):
    def test_only_one_wins_and_loser_reports_holder(self):
        child = _write_child()
        self.addCleanup(lambda: os.path.exists(child) and os.remove(child))
        for round_no in range(4):
            case_dir = os.path.join(self.dir, "race-%d" % round_no)
            os.makedirs(case_dir)
            lease = os.path.join(case_dir, "lease.json")
            go = os.path.join(case_dir, "go")
            procs, outs, readies = [], [], []
            for idx in range(2):
                ready = os.path.join(case_dir, "ready-%d" % idx)
                out = os.path.join(case_dir, "out-%d.json" % idx)
                readies.append(ready)
                outs.append(out)
                procs.append(_spawn(child, "race", lease, "p%d" % idx,
                                    ready, go, out))
            for ready in readies:
                self.assertTrue(_wait_file(ready),
                                "子进程未就绪：%s" % readies)
            with open(go, "w", encoding="utf-8") as f:
                f.write("1")
            results = []
            for proc, out in zip(procs, outs):
                stdout, stderr = _proc_text(proc)
                self.assertEqual(proc.returncode, 0,
                                 "子进程失败：%s\n%s" % (stdout, stderr))
                self.assertTrue(_wait_file(out), "缺少子进程结果：%s" % out)
                results.append(_load(out))
            winners = [r for r in results if r.get("ok")]
            losers = [r for r in results if not r.get("ok")]
            self.assertEqual(len(winners), 1,
                             "第 %d 轮赢家数不是 1：%r" % (round_no, results))
            self.assertEqual(len(losers), 1,
                             "第 %d 轮输家数不是 1：%r" % (round_no, results))
            win, lose = winners[0], losers[0]
            self.assertIn(win["status"], ("acquired", "taken_over"))
            self.assertEqual(win["epoch"], 1)
            self.assertEqual(lose["status"], "denied")
            self.assertEqual(lose["reason"], "held")
            self.assertEqual(lose["holder"], win["owner"])
            self.assertAlmostEqual(lose["expires_at"], win["expires_at"],
                                   places=6)
            self.assertEqual(lose["message_key"], "lease.denied.held")
            self.assertIn("owner=", lose["detail"])
            self.assertIn("expires_at=", lose["detail"])


class TestTakeoverAfterHolderDeath(LeaseTestBase):
    def test_expired_takeover_increments_epoch_and_fences_old_writer(self):
        child = _write_child()
        self.addCleanup(lambda: os.path.exists(child) and os.remove(child))
        out = os.path.join(self.dir, "hold.json")
        proc = _spawn(child, "hold", self.path, "s1", "old-holder", "1.0", out)
        self.assertTrue(_wait_file(out), "持有者未写出结果")
        held = _load(out)
        self.assertTrue(held["ok"], held)
        self.assertEqual(held["epoch"], 1)
        proc.kill()
        proc.wait(timeout=20)
        try:
            proc.communicate(timeout=20)         # 关闭管道，避免 ResourceWarning
        except subprocess.TimeoutExpired:
            pass
        time.sleep(1.3)                          # ttl=1.0 + 容差 0.05 + 余量

        clean = {"session_id": "s1", "cursor": {"inflight_tools": {}}}
        take_out = os.path.join(self.dir, "take.json")
        taker = _spawn(child, "take", self.path, "s1", "new-holder", "30.0",
                       take_out, json.dumps(clean))
        stdout, stderr = _proc_text(taker)
        self.assertEqual(taker.returncode, 0, "%s\n%s" % (stdout, stderr))
        taken = _load(take_out)
        self.assertTrue(taken["ok"], taken)
        self.assertEqual(taken["status"], "taken_over")
        self.assertEqual(taken["epoch"], 2)
        self.assertEqual(taken["previous_owner"], "old-holder")
        self.assertEqual(taken["previous_epoch"], 1)
        self.assertFalse(taken["needs_confirmation"])

        old_renew = SL.renew(self.path, "s1", "old-holder", 1, tolerance=0.05)
        self.assertEqual(old_renew["status"], "lost")
        self.assertEqual(old_renew["reason"], "fenced")
        old_check = SL.check_write(self.path, "s1", "old-holder", 1,
                                   tolerance=0.05)
        self.assertFalse(old_check["ok"])
        fenced = SL.check_write(self.path, "s1", "new-holder", 1,
                                tolerance=0.05)
        self.assertEqual(fenced["reason"], "fenced")
        fresh = SL.check_write(self.path, "s1", "new-holder", 2,
                               tolerance=0.05)
        self.assertTrue(fresh["ok"], fresh)

        wrote = []
        if old_check["ok"]:                      # 旧持有者若不过闸门就会写
            wrote.append("payload")
        self.assertEqual(wrote, [])
        self.assertEqual(_load(self.path)["epoch"], 2)
        self.assertEqual(_load(self.path)["owner"], "new-holder")


class TestHeartbeatFailure(LeaseTestBase):
    def test_write_failure_degrades_locally_immediately(self):
        h = self.acquire(ttl=30.0)
        self.assertTrue(h.ok, h.result)
        self.assertTrue(h.assert_writable()["ok"])
        original = SL._write_record

        def boom(path, record):
            return False, "模拟：租约目录写不进去"

        SL._write_record = boom
        try:
            out = h.renew()
        finally:
            SL._write_record = original
        self.assertEqual(out["status"], "lost")
        self.assertEqual(out["reason"], "write_failed")
        self.assertTrue(out["fail_closed"])
        self.assertTrue(h.lost)
        gate = h.assert_writable()
        self.assertFalse(gate["ok"])
        self.assertEqual(gate["reason"], "local_lost")
        self.assertEqual(gate["message_key"], "lease.error.lost")
        disk = _load(self.path)
        self.assertEqual(disk["owner"], "p1")
        self.assertEqual(disk["epoch"], 1)


class TestClockRollback(LeaseTestBase):
    def test_monotonic_backstop_blocks_extension(self):
        h = self.acquire(ttl=60.0, now=1000.0, mono=100.0, host="h1")
        self.assertTrue(h.ok, h.result)
        still = SL.inspect(self.path, now=1050.0, mono=150.0, host="h1")
        self.assertEqual(still["state"], "held")
        rolled = SL.inspect(self.path, now=500.0, mono=200.0, host="h1")
        self.assertEqual(rolled["state"], "expired")
        self.assertEqual(rolled["reason"], "wall_rollback_expired")
        taken = SL.acquire("s1", "p2", path=self.path, ttl=60.0,
                           now=500.0, mono=200.0, host="h1",
                           snapshot={"session_id": "s1",
                                     "cursor": {"inflight_tools": {}}})
        self.assertTrue(taken.ok, taken.result)
        self.assertEqual(taken.result["status"], "taken_over")
        self.assertEqual(taken.result["epoch"], 2)

    def test_rollback_with_small_mono_elapsed_still_held(self):
        h = self.acquire(ttl=60.0, now=1000.0, mono=100.0, host="h1")
        self.assertTrue(h.ok)
        held = SL.inspect(self.path, now=500.0, mono=110.0, host="h1")
        self.assertEqual(held["state"], "held")
        self.assertEqual(held["reason"], "wall_rollback")
        expired = SL.inspect(self.path, now=500.0, mono=170.0, host="h1")
        self.assertEqual(expired["state"], "expired")

    def test_cross_host_rollback_fails_closed(self):
        h = self.acquire(ttl=60.0, now=1000.0, mono=100.0, host="h1")
        self.assertTrue(h.ok)
        info = SL.inspect(self.path, now=500.0, mono=200.0, host="h2")
        self.assertEqual(info["state"], "anomaly")
        self.assertEqual(info["reason"], "clock_rollback")
        denied = SL.acquire("s1", "p2", path=self.path, ttl=60.0,
                            now=500.0, mono=200.0, host="h2")
        self.assertFalse(denied.ok)
        self.assertEqual(denied.result["reason"], "clock")
        self.assertTrue(denied.result["fail_closed"])
        self.assertEqual(_load(self.path)["epoch"], 1)


class TestTakeoverSnapshot(LeaseTestBase):
    def _take_over(self, snapshot):
        first = self.acquire(ttl=1.0, now=2000.0, mono=0.0, host="h1")
        self.assertTrue(first.ok, first.result)
        return SL.acquire("s1", "p2", path=self.path, ttl=60.0,
                          now=2002.0, mono=2.5, host="h1",
                          snapshot=snapshot)

    def test_inflight_tools_force_confirmation(self):
        snap = {"session_id": "s1",
                "cursor": {"inflight_tools": {
                    "n2": {"tool": "write_file",
                           "effect": "side_effect_unknown"}}}}
        rows = CK.compute_unresumable(snap)
        items = []
        for row in rows:
            if row.get("kind") == "inflight_tool":
                items = row.get("items")
        self.assertEqual(items, ["n2"])          # 口径来自检查点模块，未被改写
        taken = self._take_over(snap)
        self.assertTrue(taken.ok, taken.result)
        self.assertEqual(taken.result["status"], "taken_over")
        self.assertTrue(taken.result["needs_confirmation"])
        self.assertEqual(taken.result["inflight_tools"], ["n2"])
        self.assertEqual(taken.result["message_key"],
                         "lease.taken_over.needs_confirmation")

    def test_clean_snapshot_allows_resume(self):
        taken = self._take_over({"session_id": "s1",
                                 "cursor": {"inflight_tools": {}}})
        self.assertTrue(taken.ok, taken.result)
        self.assertFalse(taken.result["needs_confirmation"])
        self.assertEqual(taken.result["inflight_tools"], [])
        self.assertEqual(taken.result["message_key"], "lease.taken_over")

    def test_missing_snapshot_is_fail_closed(self):
        taken = self._take_over(None)
        self.assertTrue(taken.ok, taken.result)
        self.assertTrue(taken.result["needs_confirmation"])
        self.assertFalse(taken.result["snapshot_checked"])
        self.assertTrue(taken.result["plan_why"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
