# -*- coding: utf-8 -*-
"""DAG 计划复用缓存（core/plan_cache.py）回归测试。

覆盖（逐条对应本批任务书）：
  A. 指纹 = 目标归一化 + 工具集版本：空白/礼貌语/标点差异归一同指纹；
  B. 同指纹命中返回已存子图，且返回值是深拷贝（改返回值不污染原件）；
  C. 三条失效策略：TTL / 显式 invalidate(goal) / 工具集合变更整体失效；
  D. 统计口径：hits / misses / invalidations 分开计，并给分因拆解；
  E. 不该缓存的场景在 put 阶段直接拒收：一次性外部副作用、含审批节点、
     显式 cacheable=False；
  F. 非纯 JSON 计划拒收并点名键路径（句柄 / NaN / 非字符串键 / 非 dict）。

本文件只测 ``core/plan_cache.py``，不接真实工具注册表与真实时钟：
时间用可拨动的假钟，工具集版本用字符串常量。
``XLLY_DATA`` 在导入前钉到独立临时目录，测试不碰真实数据根。
"""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_BOOT = tempfile.mkdtemp(prefix="xlly-plan-cache-test-")
os.environ["XLLY_DATA"] = _BOOT

from xlly_harness.core import plan_cache as PC                    # noqa: E402


def tearDownModule():
    shutil.rmtree(_BOOT, ignore_errors=True)


class Clock:
    """可拨动的假时钟（秒）。"""

    def __init__(self, now=1000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)
        return self.now


def plan_of(*nodes):
    """构造一张最小可缓存子图；节点为 dict 或对象。"""
    return {"nodes": list(nodes)}


def executable(node_id, **meta):
    return {"id": node_id, "kind": "tool", "meta": dict(meta)}


class NormalizeTest(unittest.TestCase):
    def test_whitespace_politeness_punctuation_collapse(self):
        variants = [
            "请帮我 修复 登录！",
            "麻烦你修复登录。",
            "  修复登录  ",
            "Fix Login, please",
            "Please  fix   login.",
        ]
        expected = {"修复登录", "修复登录", "修复登录", "fixlogin", "fixlogin"}
        got = {PC.normalize_goal(text) for text in variants}
        self.assertEqual(got, expected)
        self.assertEqual(PC.normalize_goal("请帮我 修复 登录！"), "修复登录")

    def test_different_goals_differ(self):
        self.assertNotEqual(PC.normalize_goal("修复登录"),
                            PC.normalize_goal("修复注册"))

    def test_empty_and_non_string_goal_rejected(self):
        for bad in ("", "   ", "请帮我", 123, None):
            with self.assertRaises(PC.PlanCacheError):
                PC.normalize_goal(bad)


class FingerprintTest(unittest.TestCase):
    def setUp(self):
        self.cache = PC.PlanCache(toolset_version="ts-v1")

    def test_same_normalized_goal_same_fingerprint(self):
        first = self.cache.fingerprint("请帮我修复 登录！")
        second = self.cache.fingerprint("修复登录")
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("g-"))

    def test_toolset_version_participates(self):
        before = self.cache.fingerprint("修复登录")
        self.cache.set_toolset("ts-v2")
        self.assertNotEqual(before, self.cache.fingerprint("修复登录"))

    def test_compute_toolset_version(self):
        base = PC.compute_toolset_version({"b": "2", "a": "1"})
        self.assertEqual(base, PC.compute_toolset_version({"a": "1", "b": "2"}))
        self.assertEqual(
            base, PC.compute_toolset_version([("a", "1"), ("b", "2")]))
        self.assertNotEqual(base, PC.compute_toolset_version({"a": "1"}))
        self.assertNotEqual(
            base, PC.compute_toolset_version({"a": "1x", "b": "2"}))
        self.assertEqual(PC.compute_toolset_version(["a", "b"]),
                         PC.compute_toolset_version({"a": "", "b": ""}))
        self.assertTrue(base.startswith("ts-"))


class HitAndCopyTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.cache = PC.PlanCache(toolset_version="ts-v1", clock=self.clock)
        self.plan = plan_of(executable("n1"), executable("n2"))

    def test_put_then_get_returns_stored_subgraph(self):
        fingerprint = self.cache.put("请帮我 跑 部署", self.plan)
        self.assertEqual(fingerprint,
                         self.cache.fingerprint("跑部署"))
        got = self.cache.get("跑部署")
        self.assertEqual(got, self.plan)
        self.assertEqual(self.cache.stats()["hits"], 1)
        self.assertEqual(self.cache.stats()["misses"], 0)

    def test_get_returns_deep_copy(self):
        self.cache.put("跑部署", self.plan)
        got = self.cache.get("跑部署")
        got["nodes"][0]["meta"]["tampered"] = True
        again = self.cache.get("跑部署")
        self.assertEqual(again, self.plan)
        self.assertNotIn("tampered", again["nodes"][0]["meta"])

    def test_miss_returns_default(self):
        marker = {"empty": True}
        self.assertEqual(self.cache.get("没存过", default=marker), marker)
        self.assertIsNone(self.cache.get("没存过"))
        self.assertEqual(self.cache.stats()["misses"], 2)
        self.assertEqual(self.cache.stats()["hits"], 0)

    def test_rewrite_same_fingerprint_keeps_single_entry(self):
        self.cache.put("跑部署", self.plan)
        new_plan = plan_of(executable("n9"))
        self.cache.put("请 跑部署", new_plan)
        self.assertEqual(len(self.cache), 1)
        self.assertEqual(self.cache.get("跑部署"), new_plan)


class ExpiryTest(unittest.TestCase):
    def test_ttl_expires_and_counts_both_dimensions(self):
        clock = Clock(100.0)
        cache = PC.PlanCache(ttl_s=10, toolset_version="ts-v1", clock=clock)
        cache.put("跑部署", plan_of(executable("n1")))
        clock.advance(9.9)
        self.assertIsNotNone(cache.get("跑部署"))
        clock.advance(0.2)
        self.assertIsNone(cache.get("跑部署"))
        stats = cache.stats()
        self.assertEqual(stats["hits"], 1)
        self.assertEqual(stats["misses"], 1, "过期后的一次查询要算 miss")
        self.assertEqual(stats["invalidations"], 1)
        self.assertEqual(stats["invalidations_by_reason"]["ttl"], 1)
        self.assertEqual(stats["entries"], 0)

    def test_non_positive_ttl_never_expires(self):
        clock = Clock(100.0)
        cache = PC.PlanCache(ttl_s=0, toolset_version="ts-v1", clock=clock)
        cache.put("跑部署", plan_of(executable("n1")))
        clock.advance(10 ** 6)
        self.assertIsNotNone(cache.get("跑部署"))
        self.assertEqual(cache.stats()["invalidations"], 0)

    def test_prune_drops_other_expired_entries_too(self):
        clock = Clock(100.0)
        cache = PC.PlanCache(ttl_s=5, toolset_version="ts-v1", clock=clock)
        cache.put("目标甲", plan_of(executable("n1")))
        cache.put("目标乙", plan_of(executable("n2")))
        clock.advance(6)
        self.assertIsNone(cache.get("目标甲"))
        stats = cache.stats()
        self.assertEqual(stats["entries"], 0, "其它过期条目在下次操作时一并回收")
        self.assertEqual(stats["invalidations_by_reason"]["ttl"], 2)


class InvalidateTest(unittest.TestCase):
    def test_explicit_invalidate_only_hits_target(self):
        cache = PC.PlanCache(toolset_version="ts-v1")
        cache.put("目标甲", plan_of(executable("n1")))
        cache.put("目标乙", plan_of(executable("n2")))
        self.assertTrue(cache.invalidate("目标甲"))
        self.assertFalse(cache.invalidate("目标甲"), "重复失效不应再计数")
        self.assertEqual(len(cache), 1)
        self.assertIsNone(cache.get("目标甲"))
        self.assertIsNotNone(cache.get("目标乙"))
        stats = cache.stats()
        self.assertEqual(stats["invalidations_by_reason"]["explicit"], 1)
        self.assertEqual(stats["invalidations"], 1)

    def test_toolset_change_invalidates_everything(self):
        cache = PC.PlanCache(toolset_version="ts-v1")
        cache.put("目标甲", plan_of(executable("n1")))
        cache.put("目标乙", plan_of(executable("n2")))
        self.assertEqual(cache.set_toolset("ts-v1"), 0, "同版本是空操作")
        self.assertEqual(len(cache), 2)
        self.assertEqual(cache.set_toolset("ts-v2"), 2)
        self.assertEqual(len(cache), 0)
        self.assertIsNone(cache.get("目标甲"), "旧工具集下的计划不可复用")
        stats = cache.stats()
        self.assertEqual(stats["invalidations_by_reason"]["toolset"], 2)
        self.assertEqual(stats["invalidations"], 2)
        self.assertEqual(stats["toolset_changes"], 1)
        self.assertEqual(stats["toolset_version"], "ts-v2")


class StatsSeparationTest(unittest.TestCase):
    def test_three_counters_are_independent(self):
        cache = PC.PlanCache(toolset_version="ts-v1")
        cache.put("目标甲", plan_of(executable("n1")))
        cache.get("目标甲")
        cache.get("目标甲")
        cache.get("目标乙")
        cache.invalidate("目标甲")
        self.assertEqual(cache.invalidate("目标乙"), False)
        stats = cache.stats()
        self.assertEqual(stats["hits"], 2)
        self.assertEqual(stats["misses"], 1)
        self.assertEqual(stats["invalidations"], 1)
        self.assertEqual(stats["rejected"], 0)
        self.assertAlmostEqual(stats["hit_rate"], 2 / 3)
        self.assertEqual(stats["hits"] + stats["misses"], 3,
                         "命中率分母只由查询次数构成，不受失效次数影响")

    def test_empty_cache_stats(self):
        stats = PC.PlanCache().stats()
        self.assertEqual((stats["hits"], stats["misses"],
                          stats["invalidations"], stats["rejected"]),
                         (0, 0, 0, 0))
        self.assertEqual(stats["hit_rate"], 0.0)


class UncacheableTest(unittest.TestCase):
    def setUp(self):
        self.cache = PC.PlanCache(toolset_version="ts-v1")

    def _assert_rejected(self, plan):
        with self.assertRaises(PC.UncacheablePlanError) as ctx:
            self.cache.put("危险目标", plan)
        self.assertTrue(str(ctx.exception).strip())
        self.assertEqual(len(self.cache), 0, "拒收必须不写任何条目")
        return str(ctx.exception)

    def test_approval_node_kind(self):
        self._assert_rejected(plan_of({"id": "a", "kind": "approval"}))
        self._assert_rejected(plan_of({"id": "b", "type": "confirm"}))
        self.assertEqual(self.cache.stats()["rejected"], 2)

    def test_approval_requires_flag_on_node_meta(self):
        self._assert_rejected(
            plan_of(executable("a", requires_approval=True)))

    def test_plan_level_requires_approval(self):
        self._assert_rejected({"nodes": [], "requires_approval": True})

    def test_one_off_side_effect_on_node(self):
        self._assert_rejected(
            plan_of(executable("pay", side_effect="one_off")))
        self._assert_rejected(
            plan_of(executable("pay", side_effects=["irreversible"])))

    def test_one_off_side_effect_on_plan(self):
        self._assert_rejected({"nodes": [], "side_effects": ["一次性"]})
        self._assert_rejected({"nodes": [], "one_off": True})

    def test_explicit_cacheable_false(self):
        self._assert_rejected({"nodes": [], "cacheable": False})
        self._assert_rejected(
            plan_of(executable("a", cacheable=False)))

    def test_normal_plan_is_cacheable(self):
        self.assertEqual(PC.uncacheable_reason(
            plan_of(executable("a"), executable("b"))), "")
        self.cache.put("安全目标", plan_of(executable("a")))
        self.assertEqual(self.cache.stats()["rejected"], 0)

    def test_rejected_does_not_pollute_counters(self):
        with self.assertRaises(PC.UncacheablePlanError):
            self.cache.put("危险目标", {"nodes": [], "one_off": True})
        stats = self.cache.stats()
        self.assertEqual((stats["hits"], stats["misses"],
                          stats["invalidations"]), (0, 0, 0))


class PlanJsonTest(unittest.TestCase):
    def setUp(self):
        self.cache = PC.PlanCache(toolset_version="ts-v1")

    def test_non_dict_plan_rejected(self):
        for bad in ([], "plan", 3, None):
            with self.assertRaises(PC.PlanCacheError):
                self.cache.put("目标", bad)

    def test_handle_rejected_with_path(self):
        with self.assertRaises(PC.PlanCacheError) as ctx:
            self.cache.put("目标", {"nodes": [{"id": "a", "cb": object()}]})
        text = str(ctx.exception)
        self.assertIn("plan.nodes[0].cb", text, "必须点名键路径")
        self.assertIn("object", text)

    def test_nan_and_non_string_key_rejected(self):
        with self.assertRaises(PC.PlanCacheError):
            self.cache.put("目标", {"nodes": [], "budget": float("nan")})
        with self.assertRaises(PC.PlanCacheError):
            self.cache.put("目标", {"nodes": [], 1: "x"})

    def test_round_keeps_unicode_and_tuples_become_lists(self):
        self.cache.put("目标", {"nodes": [("n1", "n2")], "note": "中文"})
        got = self.cache.get("目标")
        self.assertEqual(got["nodes"], [["n1", "n2"]])
        self.assertEqual(got["note"], "中文")


if __name__ == "__main__":
    unittest.main(verbosity=2)
