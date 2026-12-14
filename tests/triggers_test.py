# -*- coding: utf-8 -*-
"""信号驱动自主动作（core/triggers.py）验收套件。

对应规格 R136.79 / 任务 T589-T593 / 验收 AC136.79.1-.8。

覆盖的四个核心反例（全部实测）：
  AC136.79.1 信号风暴：1 秒内 100 次文件改动 → 只触发 1 次，并记录被合并的 99 次
  AC136.79.2 同一信号重复到达（同一文件同一内容）→ 不重复触发
  AC136.79.3 连续失败达上限 → 停止触发并产出「已停止：原因」（重启后仍停着）
  AC136.79.4 判定不了（信息不足）→ ask_user，且不自己猜

另外覆盖：三路判定（local / delegate / ask_user 都真的会出现）、四道上限、
最小触发间隔、三类信号源、冷启动去重、损坏状态自愈、原子落盘。

全程离线、纯标准库、不连外网、不调模型。
运行：python tests/triggers_test.py -v
"""
import dataclasses
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# 独立临时数据根：绝不落到真实用户目录（共享根污染是本项目的历史故障形态）。
# 跑完恢复原值，避免同进程里的其他套件被本套件的环境变量带偏。
_PRIVATE_ROOT = tempfile.mkdtemp(prefix="xlly-triggers-test-")
_PREV_DATA = os.environ.get("XLLY_DATA")
os.environ["XLLY_DATA"] = _PRIVATE_ROOT

from xlly_harness.core import triggers as T  # noqa: E402


def tearDownModule():
    shutil.rmtree(_PRIVATE_ROOT, ignore_errors=True)
    if _PREV_DATA is None:
        os.environ.pop("XLLY_DATA", None)
    else:
        os.environ["XLLY_DATA"] = _PREV_DATA


def _engine(tmp, **overrides):
    """构造一个宽松护栏的引擎；各用例按需覆盖。"""
    limits = overrides.pop(
        "limits",
        T.Limits(per_signal=1000, window_count=1000, window_s=3600,
                 consecutive_failures=99, budget=1000),
    )
    policies = {
        T.SOURCE_FILE: T.SourcePolicy(debounce_s=0.2, min_interval_s=0.0, dedupe_hint="file"),
        T.SOURCE_SCHEDULE: T.SourcePolicy(debounce_s=0.0, min_interval_s=0.0, dedupe_hint="schedule"),
        T.SOURCE_INSPECT: T.SourcePolicy(debounce_s=0.0, min_interval_s=0.0, dedupe_hint="inspect"),
    }
    policies.update(overrides.pop("policies", {}))
    return T.TriggerEngine(
        state_path=os.path.join(tmp, "triggers", "state.json"),
        limits=limits,
        policies=policies,
        local_capabilities=overrides.pop("local_capabilities", lambda: ("shell", "read")),
        peer_capabilities=overrides.pop("peer_capabilities", lambda: []),
        **overrides,
    )


def _file_signal(path, digest, **kw):
    return T.Signal.file(path, digest, **kw)


class StormAndDuplicateTest(unittest.TestCase):
    """AC136.79.1 / AC136.79.2：风暴只触发一次；同内容不重复。"""

    def test_100_changes_in_one_second_trigger_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = _engine(tmp)
            path = os.path.join(tmp, "watched.txt")
            for i in range(100):
                eng.observe(_file_signal(path, "sha256:%03d" % i), now=0.50 + i * 0.01)
            report = eng.pump(now=1.60)
            self.assertEqual(1, len(report.outcomes), "风暴必须只产生 1 次触发")
            self.assertEqual(99, report.outcomes[0].merged, "必须记录被合并的 99 次")
            st = eng.status()
            self.assertEqual(99, st["counters"]["merged"])
            self.assertEqual(1, st["counters"]["triggered"])
            self.assertEqual(1, st["processed_keys"])

    def test_same_file_same_content_not_retriggered(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = _engine(tmp)
            path = os.path.join(tmp, "same.txt")
            sig = _file_signal(path, "sha256:aaaa")
            eng.observe(sig, now=10.0)
            self.assertEqual(1, len(eng.pump(now=10.3).outcomes))
            again = eng.observe(sig, now=20.0)
            self.assertEqual(T.OBS_DUPLICATE, again.status)
            self.assertIn("同一信号已处理过", again.reason)
            self.assertEqual([], eng.pump(now=20.3).outcomes)

    def test_file_source_ignores_touch_without_content_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "f.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("A")
            src = T.FileSource([path])
            self.assertEqual([], src.scan(), "首轮只建立基线")
            with open(path, "w", encoding="utf-8") as f:
                f.write("B")
            changed = src.scan()
            self.assertEqual(1, len(changed))
            self.assertIn("sha256:", changed[0].dedupe)
            os.utime(path, (time.time() + 10, time.time() + 10))
            self.assertEqual([], src.scan(), "只改 mtime、不改内容不应产生信号")


class CircuitBreakerTest(unittest.TestCase):
    """AC136.79.3：连续失败触顶 → 停机 + 可读原因 + 持久化。"""

    def test_consecutive_failures_halts_with_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            def boom(_signal):
                return "[失败] 模拟执行失败"

            limits = T.Limits(per_signal=100, window_count=100, window_s=3600,
                              consecutive_failures=2, budget=100)
            eng = _engine(tmp, limits=limits, local_executor=boom)
            for i, at in enumerate((1.0, 2.0)):
                eng.observe(_file_signal(os.path.join(tmp, "f%d.txt" % i), "d%d" % i), now=at)
                eng.pump(now=at + 0.3)
            halt = eng.stop_reason()
            self.assertIsNotNone(halt)
            self.assertEqual("consecutive_failures", halt["reason_code"])
            self.assertIn("已停止", halt["message"])
            self.assertIn("连续失败", halt["message"])

            blocked = eng.observe(_file_signal(os.path.join(tmp, "f9.txt"), "d9"), now=3.0)
            self.assertEqual(T.OBS_HALTED, blocked.status)
            self.assertIn("已停止", blocked.reason)
            report = eng.pump(now=3.3)
            self.assertEqual([], report.outcomes)
            self.assertIsNotNone(report.halted)

            again = _engine(tmp)
            self.assertEqual("consecutive_failures", again.stop_reason()["reason_code"],
                             "停机状态必须跨重启保留，重启不能绕过护栏")

    def test_success_resets_consecutive_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = iter(["[失败] 第一次", "ok", "[失败] 第三次"])
            limits = T.Limits(per_signal=100, window_count=100, window_s=3600,
                              consecutive_failures=2, budget=100)
            eng = _engine(tmp, limits=limits, local_executor=lambda _s: next(results))
            for i, at in enumerate((1.0, 2.0, 3.0)):
                eng.observe(_file_signal(os.path.join(tmp, "s%d.txt" % i), "s%d" % i), now=at)
                eng.pump(now=at + 0.3)
            self.assertIsNone(eng.stop_reason(), "中间成功一次就应清零，不该停机")


class ThreeWayDecisionTest(unittest.TestCase):
    """AC136.79.8：三路判定都必须真实出现，且理由可读。"""

    def test_local_delegate_ask_user_all_reachable(self):
        with tempfile.TemporaryDirectory() as tmp:
            peers = [{"name": "dev-b", "tags": ["gpu", "cuda"]}]
            eng = _engine(tmp, peer_capabilities=lambda: peers)
            base = T.Signal.file(os.path.join(tmp, "x.txt"), "sha256:x")

            local = eng.decide(dataclasses.replace(base, requires=("shell",)))
            self.assertEqual(T.ACTION_LOCAL, local.action)
            self.assertIn("本地", local.reason)

            delegate = eng.decide(dataclasses.replace(base, requires=("gpu", "cuda")))
            self.assertEqual(T.ACTION_DELEGATE, delegate.action)
            self.assertEqual("dev-b", delegate.target)
            self.assertIn("本地缺少能力", delegate.reason)
            self.assertIn("dev-b", delegate.reason)

            ask = _engine(tmp, peer_capabilities=lambda: []).decide(
                dataclasses.replace(base, requires=("gpu",)))
            self.assertEqual(T.ACTION_ASK_USER, ask.action)
            self.assertEqual("no_capable_peer", ask.reason_code)
            self.assertIn("先询问用户", ask.reason)

            actions = {local.action, delegate.action, ask.action}
            self.assertEqual({T.ACTION_LOCAL, T.ACTION_DELEGATE, T.ACTION_ASK_USER}, actions,
                             "判定不允许写死成一律本地")

    def test_missing_info_goes_ask_user_without_guessing(self):
        with tempfile.TemporaryDirectory() as tmp:
            called = []
            eng = _engine(tmp, local_executor=lambda s: called.append(s) or "ok")
            sig = dataclasses.replace(
                T.Signal.file(os.path.join(tmp, "a.txt"), "sha256:a"),
                missing_info=("目标设备", "期望完成时间"),
            )
            decision = eng.decide(sig)
            self.assertEqual(T.ACTION_ASK_USER, decision.action)
            self.assertEqual("missing_info", decision.reason_code)
            self.assertIn("信息不足", decision.reason)
            self.assertIn("目标设备", decision.reason)
            self.assertIn("不自行猜测", decision.reason)

            eng.observe(sig, now=1.0)
            report = eng.pump(now=1.3)
            self.assertEqual(T.OUT_ASKED, report.outcomes[0].status)
            self.assertEqual([], called, "判定不了时绝不能偷偷本地执行")

    def test_needs_human_flag_goes_ask_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = _engine(tmp)
            sig = dataclasses.replace(
                T.Signal.file(os.path.join(tmp, "b.txt"), "sha256:b"),
                needs_human=True,
                human_question="是否覆盖生产配置？",
            )
            decision = eng.decide(sig)
            self.assertEqual(T.ACTION_ASK_USER, decision.action)
            self.assertIn("是否覆盖生产配置？", decision.reason)


class LimitsTest(unittest.TestCase):
    """四道上限：单信号 / 单位时间 / 预算。"""

    def test_per_signal_limit_halts(self):
        with tempfile.TemporaryDirectory() as tmp:
            limits = T.Limits(per_signal=2, window_count=100, window_s=3600,
                              consecutive_failures=99, budget=100)
            eng = _engine(tmp, limits=limits)
            path = os.path.join(tmp, "hot.txt")
            for i, at in enumerate((1.0, 2.0)):
                eng.observe(_file_signal(path, "v%d" % i), now=at)
                self.assertEqual(1, len(eng.pump(now=at + 0.3).outcomes))
            eng.observe(_file_signal(path, "v3"), now=3.0)
            report = eng.pump(now=3.3)
            self.assertEqual([], report.outcomes)
            self.assertEqual("per_signal", report.halted["reason_code"])
            self.assertIn("单信号上限", report.halted["message"])

    def test_window_limit_halts(self):
        with tempfile.TemporaryDirectory() as tmp:
            limits = T.Limits(per_signal=100, window_count=2, window_s=60,
                              consecutive_failures=99, budget=100)
            eng = _engine(tmp, limits=limits)
            for i, at in enumerate((1.0, 2.0)):
                eng.observe(_file_signal(os.path.join(tmp, "w%d.txt" % i), "w%d" % i), now=at)
                self.assertEqual(1, len(eng.pump(now=at + 0.3).outcomes))
            eng.observe(_file_signal(os.path.join(tmp, "w9.txt"), "w9"), now=3.0)
            report = eng.pump(now=3.3)
            self.assertEqual("window", report.halted["reason_code"])
            self.assertIn("单位时间上限", report.halted["message"])

    def test_budget_limit_halts(self):
        with tempfile.TemporaryDirectory() as tmp:
            limits = T.Limits(per_signal=100, window_count=100, window_s=3600,
                              consecutive_failures=99, budget=2)
            eng = _engine(tmp, limits=limits, local_executor=lambda _s: "ok")
            for i, at in enumerate((1.0, 2.0)):
                eng.observe(_file_signal(os.path.join(tmp, "b%d.txt" % i), "b%d" % i), now=at)
                self.assertEqual(1, len(eng.pump(now=at + 0.3).outcomes))
            self.assertEqual(2, eng.status()["budget"]["used"])
            eng.observe(_file_signal(os.path.join(tmp, "b9.txt"), "b9"), now=3.0)
            report = eng.pump(now=3.3)
            self.assertEqual("budget", report.halted["reason_code"])
            self.assertIn("预算上限", report.halted["message"])

    def test_min_interval_keeps_signal_pending_instead_of_dropping(self):
        with tempfile.TemporaryDirectory() as tmp:
            policies = {T.SOURCE_FILE: T.SourcePolicy(0.0, 10.0, "file")}
            eng = _engine(tmp, policies=policies)
            path = os.path.join(tmp, "m.txt")
            eng.observe(_file_signal(path, "m1"), now=0.0)
            self.assertEqual(1, len(eng.pump(now=0.0).outcomes))
            eng.observe(_file_signal(path, "m2"), now=1.0)
            self.assertEqual([], eng.pump(now=1.0).outcomes, "未到最小间隔不触发")
            self.assertEqual(1, len(eng.status()["pending"]), "但也不能丢，应继续等待")
            self.assertEqual(1, len(eng.pump(now=11.0).outcomes), "到点后补触发")


class ColdStartAndRecoveryTest(unittest.TestCase):
    """AC136.79.5-.6：重启不重复、原子落盘、损坏自愈。"""

    def test_restart_does_not_replay_processed_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = _engine(tmp, local_executor=lambda _s: "ok")
            path = os.path.join(tmp, "r.txt")
            sig = _file_signal(path, "sha256:r")
            eng.observe(sig, now=1.0)
            eng.pump(now=1.3)

            reopened = _engine(tmp)
            obs = reopened.observe(sig, now=5.0)
            self.assertEqual(T.OBS_DUPLICATE, obs.status)
            st = reopened.status()
            self.assertEqual(1, st["counters"]["triggered"])
            self.assertEqual(1, st["budget"]["used"], "预算也必须跨重启累计")

    def test_state_json_is_valid_and_no_tmp_left(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = _engine(tmp)
            eng.observe(_file_signal(os.path.join(tmp, "p.txt"), "p"), now=1.0)
            eng.pump(now=1.3)
            state_path = eng.status()["state_path"]
            with open(state_path, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(T.STATE_VERSION, data["version"])
            self.assertEqual(1, len(data["processed"]))
            leftovers = [n for n in os.listdir(os.path.dirname(state_path))
                         if n.startswith(".tmp-json-")]
            self.assertEqual([], leftovers, "原子写不应遗留临时文件")
            self.assertEqual("", eng.status()["last_save_error"])

    def test_corrupt_primary_is_quarantined_and_engine_starts_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "triggers", "state.json")
            os.makedirs(os.path.dirname(state_path))
            with open(state_path, "w", encoding="utf-8") as f:
                f.write("{ this is not json")
            eng = T.TriggerEngine(state_path=state_path)
            st = eng.status()
            self.assertTrue(st["recovered_from_corruption"])
            self.assertIn("留档", st["recovery_note"])
            names = os.listdir(os.path.dirname(state_path))
            self.assertTrue(any(".corrupt-" in n for n in names), "损坏文件必须改名留档")

    def test_corrupt_primary_recovers_from_bak(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "triggers", "state.json")
            os.makedirs(os.path.dirname(state_path))
            with open(state_path, "w", encoding="utf-8") as f:
                f.write("garbage")
            with open(state_path + ".bak", "w", encoding="utf-8") as f:
                json.dump({"version": 1, "processed": ["file:/x:y"]}, f)
            eng = T.TriggerEngine(state_path=state_path)
            self.assertTrue(eng.status()["recovered_from_corruption"])
            self.assertIn(".bak", eng.status()["recovery_note"])
            sig = T.Signal(source=T.SOURCE_FILE, subject="/x", scope="file:/x",
                           dedupe="file:/x:y")
            self.assertEqual(T.OBS_DUPLICATE, eng.observe(sig, now=1.0).status)


class SourceAndResumeTest(unittest.TestCase):
    """三类信号源与显式恢复。"""

    def test_inspect_edge_trigger_and_rearm(self):
        rule = T.ThresholdRule(name="cpu", metric="cpu_percent", op="gt",
                               threshold=90.0, level="warn", rearm=5.0)
        src = T.InspectSource([rule])
        self.assertIsNone(src.observe("cpu", 80))
        first = src.observe("cpu", 95)
        self.assertIsNotNone(first)
        self.assertEqual("inspect:cpu:warn:95.000", first.dedupe)
        self.assertIsNone(src.observe("cpu", 96), "持续异常不应每秒重复报警")
        self.assertIsNone(src.observe("cpu", 88), "尚未退出滞回带")
        self.assertIsNone(src.observe("cpu", 84), "退出滞回带只负责重新武装")
        self.assertIsNotNone(src.observe("cpu", 95), "重新武装后再次越线应产生新信号")

    def test_inspect_same_value_deduped_by_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = _engine(tmp)
            src = T.InspectSource([T.ThresholdRule("disk", "disk_used", "gte", 95.0)])
            sig = src.observe("disk", 97)
            eng.observe(sig, now=1.0)
            self.assertEqual(1, len(eng.pump(now=1.0).outcomes))
            sig2 = T.Signal.inspect("disk", "warn", 97)
            self.assertEqual(sig.dedupe, sig2.dedupe)
            self.assertEqual(T.OBS_DUPLICATE, eng.observe(sig2, now=2.0).status)

    def test_schedule_source_reuses_expr_and_dedupes_slot(self):
        tasks = [
            {"id": "t1", "expr": "every 1h", "enabled": True,
             "created": "2026-01-01 10:00:00", "prompt": "巡检", "name": "hourly"},
            {"id": "off", "expr": "every 1h", "enabled": False,
             "created": "2026-01-01 10:00:00"},
            {"id": "once", "expr": "once 2026-01-01 09:00:00", "enabled": True,
             "last_run": "2026-01-01 09:00:00"},
            {"id": "later", "expr": "every 1h", "enabled": True,
             "created": "2026-01-01 11:30:00"},
        ]
        src = T.ScheduleSource(lambda: tasks)
        due = src.due(now=datetime(2026, 1, 1, 12, 0, 0).timestamp())
        self.assertEqual(1, len(due), "只有 t1 到点；禁用/已跑/未到点都不算")
        self.assertIn("schedule:t1:", due[0].dedupe)
        self.assertIn("12:00:00", due[0].dedupe, "取最近一个已到点槽位作为去重键")

        with tempfile.TemporaryDirectory() as tmp:
            eng = _engine(tmp)
            eng.observe(due[0], now=1.0)
            self.assertEqual(1, len(eng.pump(now=1.0).outcomes))
            self.assertEqual(T.OBS_DUPLICATE, eng.observe(due[0], now=2.0).status,
                             "同一槽位不得二次触发")

    def test_resume_clears_halt_and_keeps_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            limits = T.Limits(per_signal=1, window_count=100, window_s=3600,
                              consecutive_failures=99, budget=100)
            eng = _engine(tmp, limits=limits)
            path = os.path.join(tmp, "h.txt")
            eng.observe(_file_signal(path, "h1"), now=1.0)
            eng.pump(now=1.3)
            eng.observe(_file_signal(path, "h2"), now=2.0)
            self.assertEqual("per_signal", eng.pump(now=2.3).halted["reason_code"])

            out = eng.resume(reason="人工确认后继续")
            self.assertTrue(out["resumed"])
            self.assertIsNone(eng.stop_reason())
            self.assertEqual(1, eng.status()["per_signal"].get("file:" + path),
                             "默认保留计数：防止一恢复就再次超限")

            reset = eng.resume(reason="人工确认并重置配额", reset_budget=True)
            self.assertTrue(reset["reset_budget"])
            eng.observe(_file_signal(os.path.join(tmp, "other.txt"), "o1"), now=3.0)
            report = eng.pump(now=3.3)
            self.assertGreaterEqual(len(report.outcomes), 1, "重置配额后应能继续工作")
            self.assertIsNone(report.halted)

    def test_invalid_signal_is_reported_not_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = _engine(tmp)
            self.assertEqual(T.OBS_INVALID, eng.observe("not-a-signal").status)
            bad = T.Signal(source="unknown", subject="x", scope="x", dedupe="x")
            obs = eng.observe(bad)
            self.assertEqual(T.OBS_INVALID, obs.status)
            self.assertIn("未知信号源", obs.reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)
