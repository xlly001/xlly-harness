# -*- coding: utf-8 -*-
r"""``core/heartbeat`` 回归：四态判定、丢失计数、时钟漂移、乱序、快照与 i18n。

运行（三选一，均在仓库根执行）：
    python -m unittest tests.heartbeat_test -v
    python tests\heartbeat_test.py -v
    python -O -m unittest tests.heartbeat_test

覆盖（逐条对应任务契约）：
  1. 四态 ``ALIVE`` / ``STALE`` / ``DEAD`` / ``UNKNOWN`` 互不相同；
     ``UNKNOWN``（信息缺口，``age_ms is None``）与 ``DEAD``（结论，整数间隔）
     有成对断言；
  2. 丢失次数达到 ``dead_after_misses`` 才 ``DEAD``；单次丢包最多 ``STALE``；
     两个阈值必须显式传（漏传 ``TypeError``、传 ``None`` → ``invalid_threshold``）；
     ``stale_after_misses >= dead_after_misses`` 直接配置错误；
  3. 判定用间隔而非绝对时刻；``now < last_seen`` 时 ``age_ms`` 保留负值
     （绝对值即超前毫秒数）、记 ``clock_skew``，``missed`` 按 0 计，
     状态不劣于 ``ALIVE``，绝不因此判死（不静默夹 0）；超前量不另设字段，
     它就是 ``max(0, -age_ms)``；
  4. 同设备 ``seq`` 非递增 → ``duplicate_or_reordered`` 且保留原记录；
     先 seq=5 再收 seq=3，``last_seen`` 仍是 seq=5 那条的时间；
  5. 模块不 import time（AST + globals 双断言），``now`` 必填、``None`` → ``TypeError``；
     无 ``round()`` 调用；
  6. ``snapshot`` 按 device 字典序、每条带状态与毫秒间隔，``UNKNOWN`` 的间隔是
     ``None`` 而不是 ``0``；
  7. 10 语种词条齐备、占位符跨语种一致、辅助函数首参不叫 ``key`` 且为位置-only；
  8. ``threading.Lock`` 是真实锁（结构断言覆盖全部读写入口），模块顶层
     import 集合等于白名单，防止 ``time`` 或其它依赖被重新引回来；
     非重入锁的持锁体内不得再调取锁入口（AST 断言 + 负向对照验证检查器）。

测试只用 ``self.assert*``（无裸 assert），可在 ``python -O`` 下复跑。
``XLLY_DATA`` 在导入包之前钉到独立临时目录，结束自动删除。
"""
import ast
import atexit
import inspect
import json
import os
import shutil
import string
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_BOOT = tempfile.mkdtemp(prefix="xlly-heartbeat-test-")
os.environ["XLLY_DATA"] = _BOOT
os.environ["XLLY_LANG"] = "zh"
atexit.register(shutil.rmtree, _BOOT, True)

from xlly_harness.core import heartbeat as HE  # noqa: E402


def _tracker(**kw):
    """默认台账：周期 1s、2 次丢失判 STALE、5 次判 DEAD。"""
    base = dict(interval_ms=1000, stale_after_misses=2, dead_after_misses=5)
    base.update(kw)
    return HE.HeartbeatTracker(**base)


def _fields(text):
    """``string.Formatter`` 解析出的占位符名列表（含格式说明也取字段名）。"""
    names = []
    for _, field, _, _ in string.Formatter().parse(text):
        if field is not None:
            names.append(field)
    return names


class StateVocabularyTest(unittest.TestCase):
    """契约 1：四态词表，UNKNOWN 与 DEAD 必须分开。"""

    def test_four_states_are_distinct(self):
        states = (HE.STATE_ALIVE, HE.STATE_STALE, HE.STATE_DEAD,
                  HE.STATE_UNKNOWN)
        self.assertEqual(len(set(states)), 4)
        self.assertEqual(tuple(HE.STATES), states)

    def test_unknown_and_dead_are_different_conclusions(self):
        self.assertNotEqual(HE.STATE_UNKNOWN, HE.STATE_DEAD)
        tracker = _tracker()
        tracker.observe(HE.Heartbeat("box", 0, 1), now=0)
        unknown = tracker.status("ghost", now=5000)
        dead = tracker.status("box", now=5000)
        self.assertEqual(unknown.state, HE.STATE_UNKNOWN)
        self.assertEqual(dead.state, HE.STATE_DEAD)
        self.assertNotEqual(unknown.state, dead.state)

    def test_unknown_has_no_interval_but_dead_has_integer_interval(self):
        tracker = _tracker()
        tracker.observe(HE.Heartbeat("box", 0, 1), now=0)
        unknown = tracker.status("ghost", now=5000)
        dead = tracker.status("box", now=5000)
        self.assertIsNone(unknown.age_ms)
        self.assertIsNone(unknown.missed)
        self.assertEqual(dead.age_ms, 5000)
        self.assertEqual(dead.missed, 5)
        self.assertNotEqual(unknown.age_ms, dead.age_ms)
        self.assertIn(HE.NOTE_NEVER_SEEN, unknown.notes)
        self.assertNotIn(HE.NOTE_NEVER_SEEN, dead.notes)
        self.assertFalse(hasattr(unknown, "skew_ms"))
        self.assertFalse(hasattr(dead, "skew_ms"))


class StateReadingsTest(unittest.TestCase):
    """取证口径：三种输入各自的 (state, age_ms) 读数。"""

    def test_three_requested_readings(self):
        tracker = _tracker()
        tracker.observe(HE.Heartbeat("fresh", 7000, 1), now=7000)
        tracker.observe(HE.Heartbeat("expired", 0, 1), now=0)
        unknown = tracker.status("never", now=7000)
        alive = tracker.status("fresh", now=7000)
        dead = tracker.status("expired", now=7000)
        # 从未有记录 -> UNKNOWN, age_ms=None
        self.assertEqual(unknown.state, HE.STATE_UNKNOWN)
        self.assertIsNone(unknown.age_ms)
        # 有 last_seen 且未超限 -> ALIVE, age_ms 为整数（此处恰好 0）
        self.assertEqual(alive.state, HE.STATE_ALIVE)
        self.assertEqual(alive.age_ms, 0)
        # 有 last_seen 且超限 -> DEAD, age_ms 为整数（此处 7000）
        self.assertEqual(dead.state, HE.STATE_DEAD)
        self.assertEqual(dead.age_ms, 7000)

    def test_none_age_and_zero_age_are_different(self):
        tracker = _tracker()
        tracker.observe(HE.Heartbeat("fresh", 7000, 1), now=7000)
        unknown = tracker.status("ghost", now=7000)
        fresh = tracker.status("fresh", now=7000)
        self.assertIsNone(unknown.age_ms)
        self.assertEqual(fresh.age_ms, 0)
        self.assertNotEqual(unknown.age_ms, fresh.age_ms)
        self.assertFalse(hasattr(unknown, "skew_ms"))
        self.assertFalse(hasattr(fresh, "skew_ms"))


class ThresholdConfigTest(unittest.TestCase):
    """契约 2：阈值显式必填、None 是 invalid_threshold、顺序必须严格。"""

    def test_constructor_arguments_are_required_keyword_only(self):
        sig = inspect.signature(HE.HeartbeatTracker.__init__)
        for name in ("interval_ms", "stale_after_misses", "dead_after_misses"):
            self.assertIn(name, sig.parameters)
            self.assertIs(sig.parameters[name].default, inspect.Parameter.empty)
            self.assertEqual(sig.parameters[name].kind,
                             inspect.Parameter.KEYWORD_ONLY)

    def test_missing_threshold_raises_type_error(self):
        with self.assertRaises(TypeError):
            HE.HeartbeatTracker(interval_ms=1000, stale_after_misses=2)
        with self.assertRaises(TypeError):
            HE.HeartbeatTracker(interval_ms=1000, dead_after_misses=5)

    def test_none_threshold_is_invalid_threshold(self):
        for field in ("stale_after_misses", "dead_after_misses"):
            kw = dict(interval_ms=1000, stale_after_misses=2,
                      dead_after_misses=5)
            kw[field] = None
            with self.subTest(field=field):
                with self.assertRaises(HE.HeartbeatConfigError) as ctx:
                    HE.HeartbeatTracker(**kw)
                self.assertEqual(ctx.exception.code, "invalid_threshold")
                self.assertEqual(ctx.exception.field, field)

    def test_non_positive_threshold_is_invalid_threshold(self):
        cases = ((0, 5), (2, 0), (-1, 5), (True, 5), ("2", 5), (2, 5.0))
        for stale, dead in cases:
            with self.subTest(stale=stale, dead=dead):
                with self.assertRaises(HE.HeartbeatConfigError) as ctx:
                    HE.HeartbeatTracker(interval_ms=1000,
                                        stale_after_misses=stale,
                                        dead_after_misses=dead)
                self.assertEqual(ctx.exception.code, "invalid_threshold")

    def test_equal_or_inverted_thresholds_are_order_errors(self):
        for stale, dead in ((2, 2), (6, 5), (3, 2)):
            with self.subTest(stale=stale, dead=dead):
                with self.assertRaises(HE.HeartbeatConfigError) as ctx:
                    HE.HeartbeatTracker(interval_ms=1000,
                                        stale_after_misses=stale,
                                        dead_after_misses=dead)
                self.assertEqual(ctx.exception.code, "invalid_threshold_order")

    def test_invalid_interval_is_rejected(self):
        for bad in (0, -1, None, True, 1.5, "1000", False):
            with self.subTest(bad=bad):
                with self.assertRaises(HE.HeartbeatConfigError) as ctx:
                    HE.HeartbeatTracker(interval_ms=bad, stale_after_misses=2,
                                        dead_after_misses=5)
                self.assertEqual(ctx.exception.code, "invalid_interval")

    def test_dead_after_one_is_unrepresentable(self):
        # stale 必须 < dead 且 >= 1，所以 dead_after_misses=1 永远构造不出来，
        # 单次丢包判死在这套配置里不可能发生。
        for stale in (1, 2):
            with self.subTest(stale=stale):
                with self.assertRaises(HE.HeartbeatConfigError):
                    HE.HeartbeatTracker(interval_ms=1000,
                                        stale_after_misses=stale,
                                        dead_after_misses=1)

    def test_readers_expose_validated_values(self):
        tracker = _tracker()
        self.assertEqual(tracker.interval_ms, 1000)
        self.assertEqual(tracker.stale_after_misses, 2)
        self.assertEqual(tracker.dead_after_misses, 5)


class MissCountingTest(unittest.TestCase):
    """契约 2：missed 按完整周期计，边界逐点锁定。"""

    def setUp(self):
        self.tracker = _tracker()
        self.tracker.observe(HE.Heartbeat("node", 0, 1), now=0)

    def test_single_miss_is_not_dead(self):
        status = self.tracker.status("node", now=1000)
        self.assertEqual(status.missed, 1)
        self.assertEqual(status.state, HE.STATE_ALIVE)
        self.assertNotEqual(status.state, HE.STATE_DEAD)

    def test_still_alive_just_before_stale_threshold(self):
        status = self.tracker.status("node", now=1999)
        self.assertEqual(status.missed, 1)
        self.assertEqual(status.state, HE.STATE_ALIVE)

    def test_stale_at_exact_threshold(self):
        status = self.tracker.status("node", now=2000)
        self.assertEqual(status.missed, 2)
        self.assertEqual(status.state, HE.STATE_STALE)
        self.assertNotEqual(status.state, HE.STATE_DEAD)

    def test_still_stale_just_before_dead_threshold(self):
        status = self.tracker.status("node", now=4999)
        self.assertEqual(status.missed, 4)
        self.assertEqual(status.state, HE.STATE_STALE)

    def test_dead_at_exact_threshold(self):
        status = self.tracker.status("node", now=5000)
        self.assertEqual(status.missed, 5)
        self.assertEqual(status.state, HE.STATE_DEAD)

    def test_missed_uses_integer_floor(self):
        status = self.tracker.status("node", now=2500)
        self.assertEqual(status.missed, 2)
        self.assertEqual(status.age_ms, 2500)
        self.assertIsInstance(status.missed, int)
        self.assertIsInstance(status.age_ms, int)


class ClockSkewTest(unittest.TestCase):
    """契约 3：负间隔保留符号、记 clock_skew、不判死；超前量不另设字段。"""

    def setUp(self):
        self.tracker = _tracker()
        self.tracker.observe(HE.Heartbeat("node", 10000, 1), now=10000)

    def test_past_now_keeps_signed_age_and_does_not_kill_device(self):
        status = self.tracker.status("node", now=9000)
        self.assertEqual(status.state, HE.STATE_ALIVE)
        self.assertEqual(status.age_ms, -1000)
        self.assertEqual(status.missed, 0)
        self.assertIn(HE.NOTE_CLOCK_SKEW, status.notes)
        self.assertNotEqual(status.state, HE.STATE_DEAD)

    def test_future_heartbeat_is_accepted_with_note(self):
        observation = self.tracker.observe(HE.Heartbeat("node", 12000, 2),
                                           now=10000)
        self.assertTrue(observation.accepted)
        self.assertEqual(observation.state, HE.STATE_ALIVE)
        self.assertEqual(observation.age_ms, -2000)
        self.assertIn(HE.NOTE_CLOCK_SKEW, observation.notes)
        self.assertEqual(self.tracker.last_seen("node"), 12000)

    def test_requested_reading_future_by_five_seconds(self):
        # 取证口径：last_seen = now + 5000ms -> age_ms = ? -> 状态 = ?
        tracker = _tracker()
        tracker.observe(HE.Heartbeat("node", 5000, 1), now=5000)
        status = tracker.status("node", now=0)
        self.assertEqual(status.age_ms, -5000)
        self.assertEqual(status.state, HE.STATE_ALIVE)
        self.assertEqual(status.missed, 0)
        self.assertIn(HE.NOTE_CLOCK_SKEW, status.notes)
        self.assertNotEqual(status.state, HE.STATE_DEAD)
        self.assertNotEqual(status.age_ms, 0)

    def test_clock_skew_is_not_recorded_for_normal_interval(self):
        status = self.tracker.status("node", now=10500)
        self.assertEqual(status.state, HE.STATE_ALIVE)
        self.assertNotIn(HE.NOTE_CLOCK_SKEW, status.notes)

    def test_three_readings_share_one_signal_and_no_duplicate_field(self):
        """正常偏差 0 / 超前 / 滞后各一组：只有 age_ms 的符号与 notes 两个信号。"""
        tracker = _tracker()
        tracker.observe(HE.Heartbeat("node", 5000, 1), now=5000)
        same = tracker.status("node", now=5000)
        ahead = tracker.status("node", now=0)
        behind = tracker.status("node", now=9000)
        self.assertEqual(same.age_ms, 0)
        self.assertNotIn(HE.NOTE_CLOCK_SKEW, same.notes)
        self.assertEqual(ahead.age_ms, -5000)
        self.assertIn(HE.NOTE_CLOCK_SKEW, ahead.notes)
        self.assertEqual(behind.age_ms, 4000)
        self.assertNotIn(HE.NOTE_CLOCK_SKEW, behind.notes)
        for row in (same, ahead, behind):
            self.assertFalse(hasattr(row, "skew_ms"))
            self.assertFalse(hasattr(row, "clock_ahead_ms"))
        # 超前量可由负的 age_ms 精确还原，不需要冗余字段
        self.assertEqual(max(0, -ahead.age_ms), 5000)
        self.assertEqual(max(0, -behind.age_ms), 0)


class HeartbeatOrderingTest(unittest.TestCase):
    """契约 4：seq 非递增 → duplicate_or_reordered，旧包不许冲掉新记录。"""

    def setUp(self):
        self.tracker = _tracker()
        self.tracker.observe(HE.Heartbeat("node", 5000, 5), now=5000)

    def test_older_seq_is_rejected_and_newer_record_kept(self):
        observation = self.tracker.observe(HE.Heartbeat("node", 3000, 3),
                                           now=5000)
        self.assertFalse(observation.accepted)
        self.assertIn(HE.NOTE_DUPLICATE_OR_REORDERED, observation.notes)
        self.assertEqual(observation.seq, 5)
        self.assertEqual(observation.seen_at, 5000)
        self.assertEqual(self.tracker.last_seen("node"), 5000)

    def test_equal_seq_is_duplicate(self):
        observation = self.tracker.observe(HE.Heartbeat("node", 6000, 5),
                                           now=6000)
        self.assertFalse(observation.accepted)
        self.assertEqual(self.tracker.last_seen("node"), 5000)

    def test_old_packet_cannot_refresh_status(self):
        observation = self.tracker.observe(HE.Heartbeat("node", 9000, 4),
                                           now=9000)
        self.assertFalse(observation.accepted)
        self.assertEqual(observation.state, HE.STATE_STALE)
        self.assertNotEqual(observation.state, HE.STATE_ALIVE)

    def test_newer_seq_advances_record(self):
        observation = self.tracker.observe(HE.Heartbeat("node", 9000, 6),
                                           now=9000)
        self.assertTrue(observation.accepted)
        self.assertEqual(observation.seq, 6)
        self.assertEqual(self.tracker.last_seen("node"), 9000)
        self.assertEqual(observation.age_ms, 0)

    def test_first_heartbeat_is_accepted(self):
        tracker = _tracker()
        observation = tracker.observe(HE.Heartbeat("fresh", 500, 0), now=500)
        self.assertTrue(observation.accepted)
        self.assertEqual(observation.seq, 0)
        self.assertEqual(observation.state, HE.STATE_ALIVE)
        self.assertEqual(observation.notes, ())


class HeartbeatPayloadTest(unittest.TestCase):
    """心跳字段校验：脏记录显式报错，不静默丢弃。"""

    def test_device_must_be_non_empty_string(self):
        for bad in ("", "   ", 7, None):
            with self.subTest(bad=bad):
                with self.assertRaises(HE.HeartbeatRecordError) as ctx:
                    HE.Heartbeat(bad, 0, 0)
                self.assertEqual(ctx.exception.code, "invalid_heartbeat")
                self.assertEqual(ctx.exception.field, "device")

    def test_seen_at_must_be_non_negative_int(self):
        for bad in (-1, 1.5, "10", True, None):
            with self.subTest(bad=bad):
                with self.assertRaises(HE.HeartbeatRecordError) as ctx:
                    HE.Heartbeat("node", bad, 0)
                self.assertEqual(ctx.exception.code, "invalid_heartbeat")
                self.assertEqual(ctx.exception.field, "seen_at")

    def test_seq_must_be_non_negative_int(self):
        for bad in (-1, 0.5, "1", False, None):
            with self.subTest(bad=bad):
                with self.assertRaises(HE.HeartbeatRecordError) as ctx:
                    HE.Heartbeat("node", 0, bad)
                self.assertEqual(ctx.exception.code, "invalid_heartbeat")
                self.assertEqual(ctx.exception.field, "seq")

    def test_device_is_stripped(self):
        self.assertEqual(HE.Heartbeat("  node  ", 1, 2).device, "node")

    def test_from_dict_roundtrip(self):
        beat = HE.Heartbeat("node", 123, 7)
        self.assertEqual(HE.Heartbeat.from_dict(beat.to_dict()), beat)

    def test_from_dict_missing_fields_is_record_error(self):
        with self.assertRaises(HE.HeartbeatRecordError):
            HE.Heartbeat.from_dict({"device": "node"})

    def test_devices_string_argument_is_rejected(self):
        # 字符串可迭代：若直接展开会注册成 n/o/d/e 四个设备。
        with self.assertRaises(HE.HeartbeatRecordError):
            HE.HeartbeatTracker(interval_ms=1000, stale_after_misses=2,
                                dead_after_misses=5, devices="node")


class CallerClockTest(unittest.TestCase):
    """契约 5：now 必填、由调用方给；None / 缺失 / 布尔都是 TypeError。"""

    def setUp(self):
        self.tracker = _tracker()

    def test_none_now_is_type_error(self):
        calls = (
            lambda: self.tracker.status("dev", now=None),
            lambda: self.tracker.snapshot(now=None),
            lambda: self.tracker.observe(HE.Heartbeat("dev", 0, 0), now=None),
        )
        for call in calls:
            with self.assertRaises(TypeError):
                call()

    def test_missing_now_is_type_error(self):
        with self.assertRaises(TypeError):
            self.tracker.status("dev")
        with self.assertRaises(TypeError):
            self.tracker.snapshot()
        with self.assertRaises(TypeError):
            self.tracker.observe(HE.Heartbeat("dev", 0, 0))

    def test_boolean_now_is_type_error(self):
        with self.assertRaises(TypeError):
            self.tracker.status("dev", now=True)


class NoClockTest(unittest.TestCase):
    """契约 5：源码不 import time、不调用 round()。"""

    @staticmethod
    def _imported_modules():
        tree = ast.parse(inspect.getsource(HE))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    names.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module \
                    and not node.level:
                names.add(node.module.split(".")[0])
        return names

    def test_module_does_not_import_time(self):
        self.assertNotIn("time", self._imported_modules())
        self.assertNotIn("time", vars(HE))

    def test_top_level_imports_match_whitelist(self):
        """顶层 import 白名单：多一个依赖都要先解释，``time`` 因此进不来。"""
        self.assertEqual(
            self._imported_modules(),
            {"__future__", "threading", "dataclasses", "typing"})

    def test_module_has_no_round_calls(self):
        tree = ast.parse(inspect.getsource(HE))
        lines = [node.lineno for node in ast.walk(tree)
                 if isinstance(node, ast.Call)
                 and isinstance(node.func, ast.Name)
                 and node.func.id == "round"]
        self.assertEqual(lines, [])


class ThreadingLockTest(unittest.TestCase):
    """``threading`` 不是遗留 import：锁必须真实存在，且包住全部读写入口。

    安全承诺的范围写在模块 docstring：「同一进程内多线程共享同一实例」；
    跨进程 / 跨设备 / 时钟正确性都不在承诺内。这里只做结构断言，避免
    「代码里有 threading、docstring 里却没承诺」或反过来的空头支票。

    另有一条更硬的约束：``threading.Lock`` **不可重入**，持锁体内若再调
    ``self.status()`` / ``self.snapshot()`` 等取锁入口，会在自己持有的锁上
    再取一次而**永久挂死**——这种死锁在单线程测试里一调就挂，跑不到断言，
    所以只能用 AST 静态钉住，并用负向对照证明检查器本身会报红。
    """

    LOCKED_METHODS = ("register", "devices", "last_seen",
                      "status", "observe", "snapshot")

    @staticmethod
    def _class_methods():
        """``HeartbeatTracker`` 的方法名 -> ``with self._lock:`` 出现次数。"""
        tree = ast.parse(inspect.getsource(HE))
        found = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef) \
                    or node.name != "HeartbeatTracker":
                continue
            for item in node.body:
                if not isinstance(item, ast.FunctionDef):
                    continue
                count = 0
                for inner in ast.walk(item):
                    if not isinstance(inner, ast.With):
                        continue
                    for expr in inner.items:
                        ctx = expr.context_expr
                        if isinstance(ctx, ast.Attribute) \
                                and ctx.attr == "_lock" \
                                and isinstance(ctx.value, ast.Name) \
                                and ctx.value.id == "self":
                            count += 1
                found[item.name] = count
        return found

    def test_every_entry_point_holds_the_lock(self):
        counts = self._class_methods()
        for name in self.LOCKED_METHODS:
            with self.subTest(method=name):
                self.assertGreaterEqual(counts.get(name, 0), 1)

    def test_lock_is_created_exactly_once_in_init(self):
        tree = ast.parse(inspect.getsource(HE))
        hits = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or node.name != "__init__":
                continue
            for inner in ast.walk(node):
                if not isinstance(inner, ast.Assign):
                    continue
                for target in inner.targets:
                    if isinstance(target, ast.Attribute) \
                            and target.attr == "_lock" \
                            and isinstance(target.value, ast.Name) \
                            and target.value.id == "self":
                        hits += 1
        self.assertEqual(hits, 1)

    @staticmethod
    def _self_calls_inside_lock(source_text):
        """扫描源码：锁体内出现的 ``self.<name>(...)`` -> ``(方法, 被调, 行号)``。

        锁 = ``with self._lock:`` 的 ``ast.With`` 节点；只看方法调用
        （``Attribute`` 且值为 ``self``）。按 ``(方法, 被调, 行号)`` 去重，
        防止外层 ``with`` 递归扫到内层 ``with`` 的调用而重复计数。
        """
        tree = ast.parse(source_text)
        hits = []
        seen = set()
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef):
                continue
            for item in cls.body:
                if not isinstance(item, ast.FunctionDef):
                    continue
                for inner in ast.walk(item):
                    if not isinstance(inner, ast.With):
                        continue
                    locked = any(
                        isinstance(expr.context_expr, ast.Attribute)
                        and expr.context_expr.attr == "_lock"
                        and isinstance(expr.context_expr.value, ast.Name)
                        and expr.context_expr.value.id == "self"
                        for expr in inner.items)
                    if not locked:
                        continue
                    for call in ast.walk(inner):
                        if not isinstance(call, ast.Call):
                            continue
                        func = call.func
                        if not (isinstance(func, ast.Attribute)
                                and isinstance(func.value, ast.Name)
                                and func.value.id == "self"):
                            continue
                        key = (item.name, func.attr, call.lineno)
                        if key not in seen:
                            seen.add(key)
                            hits.append(key)
        return hits

    def test_locked_bodies_never_call_another_locking_entry_point(self):
        """非重入锁：持锁体内再调六个取锁入口之一 -> 永久挂死，结构上禁止。"""
        offenders = [
            (method, callee, line)
            for method, callee, line in self._self_calls_inside_lock(
                inspect.getsource(HE))
            if callee in self.LOCKED_METHODS]
        self.assertEqual(offenders, [])

    def test_scanner_flags_a_planted_violation(self):
        """负向对照：只报绿的检查器等于没有检查器。"""
        planted = inspect.getsource(HE) + (
            "\n\nclass _PlantedTracker:\n"
            "    def probe(self, dev, now):\n"
            "        with self._lock:\n"
            "            return self.status(dev, now=now)\n")
        offenders = [
            (method, callee)
            for method, callee, _line in self._self_calls_inside_lock(planted)
            if callee in self.LOCKED_METHODS]
        self.assertEqual(offenders, [("probe", "status")])


class SnapshotTest(unittest.TestCase):
    """契约 6：字典序、毫秒间隔、UNKNOWN 的间隔是 None 不是 0。"""

    def setUp(self):
        self.tracker = HE.HeartbeatTracker(
            interval_ms=1000, stale_after_misses=2, dead_after_misses=5,
            devices=("beta", "alpha"))
        self.tracker.observe(HE.Heartbeat("gamma", 2000, 1), now=2000)
        self.rows = self.tracker.snapshot(now=3000)
        self.by_name = {row.device: row for row in self.rows}

    def test_sorted_by_device(self):
        self.assertEqual([row.device for row in self.rows],
                         ["alpha", "beta", "gamma"])

    def test_unknown_interval_is_none_not_zero(self):
        alpha = self.by_name["alpha"]
        self.assertEqual(alpha.state, HE.STATE_UNKNOWN)
        self.assertIsNone(alpha.age_ms)
        self.assertNotEqual(alpha.age_ms, 0)
        self.assertIsNone(alpha.missed)
        self.assertIsNone(alpha.seen_at)
        self.assertIn(HE.NOTE_NEVER_SEEN, alpha.notes)

    def test_known_device_has_integer_age(self):
        gamma = self.by_name["gamma"]
        self.assertEqual(gamma.state, HE.STATE_ALIVE)
        self.assertEqual(gamma.age_ms, 1000)
        self.assertEqual(gamma.missed, 1)
        self.assertIsInstance(gamma.age_ms, int)

    def test_registered_and_observed_devices_both_listed(self):
        self.assertEqual(self.tracker.devices(), ("alpha", "beta", "gamma"))
        self.assertIsNone(self.tracker.last_seen("alpha"))
        self.assertEqual(self.tracker.last_seen("gamma"), 2000)

    def test_snapshot_is_json_safe(self):
        payload = json.dumps([row.to_dict() for row in self.rows])
        self.assertIn('"age_ms": null', payload)

    def test_register_reports_only_new_devices(self):
        self.assertEqual(self.tracker.register("alpha"), ())
        self.assertEqual(self.tracker.register("delta"), ("delta",))
        self.assertIn("delta", self.tracker.devices())

    def test_unregistered_ghost_is_not_in_snapshot(self):
        status = self.tracker.status("ghost", now=3000)
        self.assertEqual(status.state, HE.STATE_UNKNOWN)
        self.assertNotIn("ghost", [row.device for row in self.rows])


class I18nTest(unittest.TestCase):
    """契约 7：10 语种齐备、占位符一致、辅助函数首参不叫 key。"""

    def test_all_ten_languages_present_for_every_key(self):
        self.assertEqual(tuple(HE.SUPPORTED_LANGS),
                         ("zh", "en", "ja", "ko", "es", "fr", "de", "ru",
                          "pt", "zh-TW"))
        self.assertEqual(len(HE.SUPPORTED_LANGS), 10)
        self.assertTrue(HE.MESSAGE_TEXTS)
        for message_key, texts in HE.MESSAGE_TEXTS.items():
            with self.subTest(message_key=message_key):
                self.assertEqual(set(texts), set(HE.SUPPORTED_LANGS))
                for lang, text in texts.items():
                    self.assertTrue(str(text).strip())

    def test_placeholders_are_identical_across_languages(self):
        for message_key, texts in HE.MESSAGE_TEXTS.items():
            expected = _fields(texts["zh"])
            self.assertNotIn("", expected)
            for lang in HE.SUPPORTED_LANGS:
                with self.subTest(message_key=message_key, lang=lang):
                    self.assertEqual(_fields(texts[lang]), expected)

    def test_every_state_and_note_has_message_key(self):
        for state in HE.STATES:
            self.assertIn("heartbeat.state." + state, HE.MESSAGE_TEXTS)
        for note in HE.NOTES:
            self.assertIn("heartbeat.note." + note, HE.MESSAGE_TEXTS)

    def test_helper_first_parameter_is_not_key(self):
        params = list(inspect.signature(HE.render_message).parameters.values())
        self.assertTrue(params)
        self.assertNotEqual(params[0].name, "key")
        self.assertEqual(params[0].kind, inspect.Parameter.POSITIONAL_ONLY)

    def test_keyword_argument_named_key_is_safe(self):
        text = HE.render_message("heartbeat.state.alive", lang="zh",
                                 key="anything")
        self.assertEqual(text, HE.MESSAGE_TEXTS["heartbeat.state.alive"]["zh"])

    def test_render_message_uses_requested_language(self):
        zh = HE.render_message("heartbeat.state.dead", lang="zh")
        en = HE.render_message("heartbeat.state.dead", lang="en")
        self.assertNotEqual(zh, en)
        self.assertEqual(zh, HE.MESSAGE_TEXTS["heartbeat.state.dead"]["zh"])

    def test_render_message_formats_placeholders(self):
        text = HE.render_message("heartbeat.error.invalid_interval", lang="en",
                                 value="abc")
        self.assertIn("abc", text)
        self.assertNotIn("{value}", text)

    def test_render_unknown_key_returns_key(self):
        self.assertEqual(HE.render_message("heartbeat.no.such.key", lang="zh"),
                         "heartbeat.no.such.key")

    def test_state_label_covers_all_states(self):
        for state in HE.STATES:
            with self.subTest(state=state):
                text = HE.state_label(state, "zh")
                self.assertTrue(text)
                self.assertNotEqual(text, "heartbeat.state." + state)

    def test_unknown_state_label_is_config_error(self):
        with self.assertRaises(HE.HeartbeatConfigError) as ctx:
            HE.state_label("zombie", "zh")
        self.assertEqual(ctx.exception.code, "unknown_state")

    def test_note_text_covers_known_notes(self):
        for note in HE.NOTES:
            with self.subTest(note=note):
                self.assertNotEqual(HE.note_text(note, "en"), note)
        self.assertEqual(HE.note_text("future_note", "en"), "future_note")


if __name__ == "__main__":
    unittest.main(verbosity=2)
