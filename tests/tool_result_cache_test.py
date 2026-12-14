# -*- coding: utf-8 -*-
"""``core/tool_result_cache`` 回归测试。

运行：
    python tests/tool_result_cache_test.py -v

覆盖（逐条对应本批任务书）：
  A. 幂等键：键序无关；浮点统一 repr；``1`` / ``True`` / ``"1"`` 三对断言
     互不同键；元组按 JSON 语义同列表；非法值显式报错；
  B. TTL：过期 get 记 ``expired_hits``；``ttl_s <= 0`` 不过期；单条覆盖；
     主动 ``sweep_expired`` 只动 ``expired_removals``；
  C. 容量：超限按 LRU 逐出，``get`` 会刷新位置；过期条目腾位记
     ``expired_removals`` 而非 ``evictions``；
  D. 统计：``gets == hits + misses + expired_hits``；逐出与过期清理分账；
  E. 哨兵：未命中返回 ``MISS``（非 None、假值）；缓存过 None 走命中；
  F. 1 万条插入 + 1 万次查询：命中率 0.8 对账，并打印耗时读数。

本文件只测单个新模块，不接真实工具注册表与真实时钟；``XLLY_DATA`` 在
导入前钉到独立临时目录，结束即删。
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401  （确保仓库根在 sys.path）

_BOOT = tempfile.mkdtemp(prefix="xlly-tool-result-cache-test-")
os.environ["XLLY_DATA"] = _BOOT

from xlly_harness.core import tool_result_cache as C  # noqa: E402


def tearDownModule():
    shutil.rmtree(_BOOT, ignore_errors=True)


class FakeClock:
    """可拨动的假时钟（秒）；测试不睡觉、不读真实时间。"""

    def __init__(self, now=1000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)
        return self.now


class KeyCanonicalizationTest(unittest.TestCase):
    def test_key_ignores_mapping_order(self):
        left = C.cache_key("read_file", {"path": "a", "limit": 10})
        right = C.cache_key("read_file", {"limit": 10, "path": "a"})
        self.assertEqual(left, right)
        self.assertIsInstance(left, str)
        self.assertTrue(left.startswith("read_file" + C._KEY_SEP))

    def test_float_uses_repr(self):
        base = C.cache_key("calc", {"v": 1.0})
        self.assertEqual(base, C.cache_key("calc", {"v": 1.00}))
        self.assertEqual(base, C.cache_key("calc", {"v": float("1.0")}))
        self.assertEqual(C.cache_key("calc", {"v": 0.1}),
                         C.cache_key("calc", {"v": float("0.1")}))
        # 浮点与整数仍是不同类型：类型标签必须保留
        self.assertNotEqual(base, C.cache_key("calc", {"v": 1}))

    def test_int_bool_str_are_distinct(self):
        """任务书要求的三条断言：1 / True / "1" 两两不同键。"""
        key_int = C.cache_key("echo", {"v": 1})
        key_bool = C.cache_key("echo", {"v": True})
        key_str = C.cache_key("echo", {"v": "1"})
        self.assertNotEqual(key_int, key_bool)
        self.assertNotEqual(key_int, key_str)
        self.assertNotEqual(key_bool, key_str)

    def test_tool_name_is_part_of_key(self):
        self.assertNotEqual(C.cache_key("tool_a", {"x": 1}),
                            C.cache_key("tool_b", {"x": 1}))

    def test_tuple_matches_list(self):
        self.assertEqual(C.cache_key("t", {"xs": [1, 2]}),
                         C.cache_key("t", {"xs": (1, 2)}))

    def test_nested_structures_are_stable(self):
        left = {"outer": {"b": [1, {"z": None, "a": True}], "a": 2}}
        right = {"outer": {"a": 2, "b": [1, {"a": True, "z": None}]}}
        self.assertEqual(C.cache_key("t", left), C.cache_key("t", right))

    def test_none_args_equals_empty_mapping(self):
        self.assertEqual(C.cache_key("t", None), C.cache_key("t", {}))

    def test_unsupported_values_rejected(self):
        with self.assertRaises(C.ToolCacheError):
            C.cache_key("t", {"s": {1, 2}})
        with self.assertRaises(C.ToolCacheError):
            C.cache_key("t", {"o": object()})
        with self.assertRaises(C.ToolCacheError):
            C.cache_key("t", {"b": b"raw"})

    def test_non_string_key_rejected(self):
        with self.assertRaises(C.ToolCacheError):
            C.cache_key("t", {1: "x"})

    def test_non_finite_float_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(C.ToolCacheError):
                C.cache_key("t", {"v": bad})

    def test_reference_cycle_rejected(self):
        loop = {}
        loop["self"] = loop
        with self.assertRaises(C.ToolCacheError):
            C.cache_key("t", loop)

    def test_bad_tool_name_rejected(self):
        for bad in ("", "   ", None, 123):
            with self.assertRaises(C.ToolCacheError):
                C.cache_key(bad, {})

    def test_bad_arguments_type_rejected(self):
        with self.assertRaises(C.ToolCacheError):
            C.cache_key("t", [1, 2])


class NoneSemanticsTest(unittest.TestCase):
    def test_cached_none_is_hit_not_miss(self):
        cache = C.ToolResultCache()
        cache.put("noop", {"x": 1}, None)
        result = cache.get("noop", {"x": 1})
        self.assertIsNone(result)
        self.assertIsNot(result, C.MISS)
        stats = cache.stats()
        self.assertEqual((stats.hits, stats.misses, stats.expired_hits),
                         (1, 0, 0))

    def test_absent_key_returns_miss_sentinel(self):
        cache = C.ToolResultCache()
        result = cache.get("never", {"x": 1})
        self.assertIs(result, C.MISS)
        self.assertIsNotNone(result)
        self.assertFalse(result)
        self.assertEqual(repr(result), "MISS")
        stats = cache.stats()
        self.assertEqual((stats.hits, stats.misses, stats.expired_hits),
                         (0, 1, 0))

    def test_store_miss_sentinel_rejected(self):
        cache = C.ToolResultCache()
        with self.assertRaises(C.ToolCacheError):
            cache.put("t", {}, C.MISS)

    def test_contains_distinguishes_none_from_absent(self):
        cache = C.ToolResultCache()
        cache.put("t", {"k": 1}, None)
        self.assertTrue(cache.contains("t", {"k": 1}))
        self.assertFalse(cache.contains("t", {"k": 2}))
        # contains 不记 get 三类统计
        stats = cache.stats()
        self.assertEqual((stats.gets, stats.hits, stats.misses), (0, 0, 0))


class TTLTest(unittest.TestCase):
    def test_expired_get_is_third_class(self):
        clock = FakeClock()
        cache = C.ToolResultCache(ttl_s=10.0, clock=clock)
        cache.put("t", {"k": 1}, "v")
        clock.advance(9.0)
        self.assertEqual(cache.get("t", {"k": 1}), "v")
        clock.advance(2.0)                      # 第 11 秒：已过期
        self.assertIs(cache.get("t", {"k": 1}), C.MISS)
        stats = cache.stats()
        self.assertEqual(stats.gets, 2)
        self.assertEqual(stats.hits, 1)
        self.assertEqual(stats.misses, 0)
        self.assertEqual(stats.expired_hits, 1)
        self.assertEqual(stats.expired_removals, 1)
        self.assertEqual(stats.evictions, 0)
        self.assertEqual(len(cache), 0)

    def test_ttl_zero_or_negative_never_expires(self):
        for ttl in (0, 0.0, -1.0):
            clock = FakeClock()
            cache = C.ToolResultCache(ttl_s=ttl, clock=clock)
            cache.put("t", {"k": 1}, "v")
            clock.advance(10 ** 9)
            self.assertEqual(cache.get("t", {"k": 1}), "v")

    def test_per_put_ttl_overrides_default(self):
        clock = FakeClock()
        cache = C.ToolResultCache(ttl_s=100.0, clock=clock)
        cache.put("t", {"k": "short"}, "v", ttl_s=1.0)
        cache.put("t", {"k": "default"}, "v")
        clock.advance(2.0)
        self.assertIs(cache.get("t", {"k": "short"}), C.MISS)
        self.assertEqual(cache.get("t", {"k": "default"}), "v")

    def test_sweep_expired_only_counts_removals(self):
        clock = FakeClock()
        cache = C.ToolResultCache(ttl_s=1.0, clock=clock)
        cache.put("t", {"k": 1}, "v")
        cache.put("t", {"k": 2}, "v")
        clock.advance(5.0)
        self.assertEqual(cache.sweep_expired(), 2)
        self.assertEqual(cache.sweep_expired(), 0)
        stats = cache.stats()
        self.assertEqual(stats.expired_removals, 2)
        self.assertEqual((stats.gets, stats.hits, stats.misses,
                          stats.expired_hits), (0, 0, 0, 0))
        self.assertEqual(stats.evictions, 0)

    def test_contains_treats_expired_as_absent(self):
        clock = FakeClock()
        cache = C.ToolResultCache(ttl_s=1.0, clock=clock)
        cache.put("t", {"k": 1}, "v")
        clock.advance(2.0)
        self.assertFalse(cache.contains("t", {"k": 1}))
        self.assertEqual(cache.stats().expired_removals, 1)
        self.assertEqual(cache.stats().gets, 0)


class CapacityLRUTest(unittest.TestCase):
    def test_lru_eviction_follows_access_order(self):
        cache = C.ToolResultCache(max_entries=3, ttl_s=0.0)
        for name in ("a", "b", "c"):
            cache.put("t", {"k": name}, name)
        self.assertEqual(cache.get("t", {"k": "a"}), "a")   # a 变最近使用
        cache.put("t", {"k": "d"}, "d")                    # 应淘汰 b
        self.assertTrue(cache.contains("t", {"k": "a"}))
        self.assertFalse(cache.contains("t", {"k": "b"}))
        self.assertTrue(cache.contains("t", {"k": "c"}))
        self.assertTrue(cache.contains("t", {"k": "d"}))
        self.assertEqual(cache.stats().evictions, 1)

    def test_update_existing_key_does_not_grow(self):
        cache = C.ToolResultCache(max_entries=2, ttl_s=0.0)
        cache.put("t", {"k": "a"}, 1)
        cache.put("t", {"k": "b"}, 2)
        cache.put("t", {"k": "a"}, 3)                      # 更新 + 刷新 LRU
        stats = cache.stats()
        self.assertEqual(len(cache), 2)
        self.assertEqual(stats.puts, 3)
        self.assertEqual(stats.updates, 1)
        self.assertEqual(stats.evictions, 0)
        self.assertEqual(cache.get("t", {"k": "a"}), 3)

    def test_put_evicting_expired_entry_is_not_eviction(self):
        clock = FakeClock()
        cache = C.ToolResultCache(max_entries=2, ttl_s=5.0, clock=clock)
        cache.put("t", {"k": "old"}, "v")                  # 最旧，会过期
        cache.put("t", {"k": "live"}, "v", ttl_s=0.0)      # 永不过期
        clock.advance(10.0)
        cache.put("t", {"k": "new"}, "v", ttl_s=0.0)       # 腾位时淘汰 old
        stats = cache.stats()
        self.assertEqual(stats.expired_removals, 1)
        self.assertEqual(stats.evictions, 0)
        self.assertEqual(len(cache), 2)
        self.assertTrue(cache.contains("t", {"k": "live"}))
        self.assertTrue(cache.contains("t", {"k": "new"}))

    def test_max_entries_validation(self):
        for bad in (0, -1, 1.5, True, "3"):
            with self.assertRaises(C.ToolCacheError):
                C.ToolResultCache(max_entries=bad)
        with self.assertRaises(C.ToolCacheError):
            C.ToolResultCache(ttl_s=float("nan"))


class StatsSeparationTest(unittest.TestCase):
    def test_get_outcomes_are_partitioned(self):
        clock = FakeClock()
        cache = C.ToolResultCache(ttl_s=1.0, clock=clock)
        cache.put("t", {"k": "hit"}, "v")
        cache.put("t", {"k": "dead"}, "v")
        cache.get("t", {"k": "hit"})                       # hit
        cache.get("t", {"k": "absent"})                    # miss
        clock.advance(2.0)
        cache.get("t", {"k": "dead"})                      # expired
        stats = cache.stats()
        self.assertEqual(stats.gets,
                         stats.hits + stats.misses + stats.expired_hits)
        self.assertEqual((stats.hits, stats.misses, stats.expired_hits),
                         (1, 1, 1))
        self.assertAlmostEqual(stats.hit_rate, 1.0 / 3.0, places=6)

    def test_evictions_and_expired_removals_are_independent(self):
        clock = FakeClock()
        cache = C.ToolResultCache(max_entries=2, ttl_s=100.0, clock=clock)
        cache.put("t", {"k": "a"}, "v")
        cache.put("t", {"k": "b"}, "v")
        cache.put("t", {"k": "c"}, "v")                    # 容量逐出 a
        self.assertEqual(cache.stats().evictions, 1)
        self.assertEqual(cache.stats().expired_removals, 0)
        clock.advance(101.0)                               # b、c 全部过期
        self.assertEqual(cache.sweep_expired(), 2)
        self.assertEqual(cache.stats().evictions, 1)
        self.assertEqual(cache.stats().expired_removals, 2)

    def test_hit_rate_zero_when_no_gets(self):
        cache = C.ToolResultCache()
        self.assertEqual(cache.stats().hit_rate, 0.0)

    def test_invalidate_and_clear_counts(self):
        cache = C.ToolResultCache(ttl_s=0.0)
        cache.put("t", {"k": 1}, "v")
        cache.put("t", {"k": 2}, "v")
        self.assertTrue(cache.invalidate("t", {"k": 1}))
        self.assertFalse(cache.invalidate("t", {"k": 1}))
        self.assertEqual(cache.stats().invalidations, 1)
        self.assertEqual(cache.clear(), 1)
        self.assertEqual(cache.stats().invalidations, 2)
        self.assertEqual(len(cache), 0)

    def test_snapshot_and_describe(self):
        cache = C.ToolResultCache(ttl_s=0.0)
        cache.put("t", {"k": 1}, "v")
        cache.get("t", {"k": 1})
        data = cache.stats().as_dict()
        self.assertEqual(data["schema"], C.SCHEMA)
        self.assertEqual(data["entries"], 1)
        self.assertEqual(data["hit_rate"], 1.0)
        text = cache.stats().describe()
        self.assertIsInstance(text, str)
        self.assertNotIn("tool_cache.stats.summary", text)
        self.assertIn("hit rate", text)


class BenchmarkTest(unittest.TestCase):
    def test_benchmark_10k_insert_10k_query(self):
        result = C.benchmark(10000)
        self.assertEqual(result["n"], 10000)
        self.assertEqual(result["entries"], 10000)
        self.assertEqual(result["hits"], 8000)
        self.assertEqual(result["misses"], 2000)
        self.assertEqual(result["expired_hits"], 0)
        self.assertEqual(result["evictions"], 0)
        self.assertAlmostEqual(result["hit_rate"],
                               result["expected_hit_rate"], places=9)
        self.assertGreater(result["insert_s"], 0.0)
        self.assertGreater(result["query_s"], 0.0)

        print("\n[benchmark] schema=%s n=%d max_entries=%d ttl_s=%s"
              % (result["schema"], result["n"], result["max_entries"],
                 result["ttl_s"]))
        print("[benchmark] insert: %.4f s total, %.3f us/op"
              % (result["insert_s"], result["insert_per_op_us"]))
        print("[benchmark] query : %.4f s total, %.3f us/op"
              % (result["query_s"], result["query_per_op_us"]))
        print("[benchmark] stats : hits=%d misses=%d expired=%d "
              "hit_rate=%.4f expected=%.4f"
              % (result["hits"], result["misses"], result["expired_hits"],
                 result["hit_rate"], result["expected_hit_rate"]))
        print("[benchmark] cache : evictions=%d expired_removals=%d entries=%d"
              % (result["evictions"], result["expired_removals"],
                 result["entries"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
