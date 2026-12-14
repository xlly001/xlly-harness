# -*- coding: utf-8 -*-
"""`core/context_pack` 契约回归：三档归属 / None 与空清单 / 体积上界 / 可复算 /
确定性 / 无 os 与网络与时钟依赖 / 十语种词条。

为什么叫 `core_context_pack_test`
---------------------------------
仓库根 `tests/context_pack_test.py` 早已存在（已入库、已登记 run_quick），测的是
`tools/context_pack`（任务上下文打包工具），与内核层这个「交接装箱」不是一回事。
[2026-11-10 迁移] 本文件原住 `xlly_harness/tests/context_pack_test.py`——run_quick
只扫仓库根 `tests/`，住包内等于「写了没人跑」；迁出时按「模块所在目录前缀消歧」
改名为 `core_context_pack_test.py`，不覆盖已入库的那一份。

运行::

    cd xlly-harness
    python -m unittest tests.core_context_pack_test -v
    python tests/core_context_pack_test.py
    python -O -m unittest tests.core_context_pack_test -v   # 证明不依赖裸 assert

纪律
----
· 一律 `self.assert*`，没有裸 `assert`；
· 账本断言全部**独立复算**（用 `len()` / UTF-8 编码长度重新计量），不拿被测函数的
  输出自证；
· 不依赖字典插入顺序：比较一律走 `sort_keys=True` 的 JSON 或显式排序键。
"""
import inspect
import json
import os
import string
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.core import context_pack as CP  # noqa: E402

#: 一份覆盖「必带 / 可选 / 禁止」的样本文本；键就是条目名。
SAMPLE_TEXT = {
    "goal": "目标：把这次会话迁移到笔记本 B 继续跑",
    "history": "user: 帮我看下构建脚本" * 4,
    "tools": "run_shell => exit 0",
    "secrets": "sk-live-0123456789abcdef",
    "path": r"C:\Users\alice\project\.env",
}

#: 期望的 dropped 名字集合（样本文本下：一个可选装不下 + 两个禁止项）。
EXPECTED_DROPPED_NAMES = {"tools", "secrets", "path"}


def _sample():
    """返回 (must, optional, forbidden)，顺序固定，供确定性测试翻序对比。"""
    must = (CP.Item("goal", SAMPLE_TEXT["goal"]),)
    optional = (CP.Item("history", SAMPLE_TEXT["history"]),
                CP.Item("tools", SAMPLE_TEXT["tools"]))
    forbidden = (CP.Item("secrets", SAMPLE_TEXT["secrets"]),
                 CP.Item("path", SAMPLE_TEXT["path"]))
    return must, optional, forbidden


def _limit_for(unit: str, reserved: int) -> int:
    """让「必带 + history」刚好装满、tools 必然溢出，同时留出预留额度。"""
    return (CP.units_of(SAMPLE_TEXT["goal"], unit)
            + CP.units_of(SAMPLE_TEXT["history"], unit) + reserved)


class TierContractTest(unittest.TestCase):
    """契约 1：三档是显式枚举，不是 bool。"""

    def test_three_tiers_are_enum_members(self):
        tiers = (CP.KEEP_MUST, CP.KEEP_OPTIONAL, CP.KEEP_FORBIDDEN)
        for tier in tiers:
            self.assertIsInstance(tier, CP.Tier)
            self.assertNotIsInstance(tier, bool)
        self.assertEqual(len(set(tiers)), 3)

    def test_tier_names_and_values_are_stable(self):
        self.assertEqual(CP.KEEP_MUST.name, "KEEP_MUST")
        self.assertEqual(CP.KEEP_OPTIONAL.name, "KEEP_OPTIONAL")
        self.assertEqual(CP.KEEP_FORBIDDEN.name, "KEEP_FORBIDDEN")
        self.assertEqual(CP.KEEP_MUST.value, "must")
        self.assertEqual(CP.KEEP_OPTIONAL.value, "optional")
        self.assertEqual(CP.KEEP_FORBIDDEN.value, "forbidden")

    def test_rank_orders_must_before_optional_before_forbidden(self):
        self.assertEqual(CP.TIER_RANK[CP.KEEP_MUST], 0)
        self.assertEqual(CP.TIER_RANK[CP.KEEP_OPTIONAL], 1)
        self.assertEqual(CP.TIER_RANK[CP.KEEP_FORBIDDEN], 2)
        self.assertLess(CP.TIER_RANK[CP.KEEP_MUST], CP.TIER_RANK[CP.KEEP_OPTIONAL])
        self.assertLess(CP.TIER_RANK[CP.KEEP_OPTIONAL],
                        CP.TIER_RANK[CP.KEEP_FORBIDDEN])


class NoneVersusEmptyTest(unittest.TestCase):
    """契约 2：``None`` 是漏传，``()`` 是明确声明「没有」。"""

    def test_must_none_raises_config_error(self):
        with self.assertRaises(CP.PackConfigError) as ctx:
            CP.pack(None, (), limit_units=10, unit="char")
        self.assertEqual(ctx.exception.msg_key, "pack.err.missing_list")
        self.assertEqual(ctx.exception.params["field"], "must")

    def test_must_empty_tuple_is_accepted(self):
        res = CP.pack((), (), limit_units=0, unit="char")
        self.assertEqual(res.declared_units, 0)
        self.assertEqual(res.packed, ())
        self.assertEqual(res.dropped, ())

    def test_optional_none_raises_config_error(self):
        with self.assertRaises(CP.PackConfigError) as ctx:
            CP.pack((), None, limit_units=10, unit="char")
        self.assertEqual(ctx.exception.msg_key, "pack.err.missing_list")
        self.assertEqual(ctx.exception.params["field"], "optional")

    def test_optional_empty_tuple_is_accepted(self):
        res = CP.pack((), (), limit_units=10, unit="char")
        self.assertEqual(res.declared_units, 0)

    def test_forbidden_none_also_raises(self):
        with self.assertRaises(CP.PackConfigError) as ctx:
            CP.pack((), (), limit_units=10, unit="char", forbidden=None)
        self.assertEqual(ctx.exception.msg_key, "pack.err.missing_list")
        self.assertEqual(ctx.exception.params["field"], "forbidden")


class ForbiddenTierTest(unittest.TestCase):
    """契约 1（禁止档）：装得下也不许进箱子。"""

    def test_forbidden_items_never_packed(self):
        must, optional, forbidden = _sample()
        res = CP.pack(must, optional, forbidden=forbidden,
                      limit_units=10 ** 6, unit="char")
        packed_names = [entry["name"] for entry in res.packed]
        self.assertNotIn("secrets", packed_names)
        self.assertNotIn("path", packed_names)
        self.assertEqual(packed_names, ["goal", "history", "tools"])

    def test_forbidden_items_are_reported_with_reason(self):
        must, optional, forbidden = _sample()
        res = CP.pack(must, optional, forbidden=forbidden,
                      limit_units=10 ** 6, unit="char")
        by_name = {entry["name"]: entry for entry in res.dropped}
        self.assertEqual(set(by_name), {"secrets", "path"})
        for name in ("secrets", "path"):
            self.assertEqual(by_name[name]["reason"], CP.DROP_FORBIDDEN)
            self.assertEqual(by_name[name]["reason"], "forbidden")
            self.assertEqual(by_name[name]["tier"], "forbidden")
            self.assertEqual(by_name[name]["units"],
                             len(SAMPLE_TEXT[name]))


class LimitPerUnitTest(unittest.TestCase):
    """契约 3：三种口径都比，超界降级并写 dropped。"""

    def test_char_limit_degrades_optional(self):
        must, optional, forbidden = _sample()
        res = CP.pack(must, optional, forbidden=forbidden,
                      limit_units=_limit_for("char", 0), unit="char")
        self.assertEqual(res.unit, "char")
        self.assertEqual([entry["name"] for entry in res.packed],
                         ["goal", "history"])
        self.assertEqual([entry["name"] for entry in res.dropped],
                         ["tools", "path", "secrets"])
        tools = [e for e in res.dropped if e["name"] == "tools"][0]
        self.assertEqual(tools["reason"], CP.DROP_OVER_LIMIT)
        self.assertEqual(tools["reason"], "over_limit")
        self.assertEqual(tools["units"], len(SAMPLE_TEXT["tools"]))

    def test_byte_limit_uses_utf8_length(self):
        text = "中文"
        self.assertEqual(CP.units_of(text, "byte"), len(text.encode("utf-8")))
        self.assertEqual(CP.units_of(text, "byte"), 6)
        res = CP.pack((CP.Item("must", text),), (CP.Item("opt", text),),
                      limit_units=6, unit="byte")
        self.assertEqual([e["name"] for e in res.packed], ["must"])
        self.assertEqual([e["name"] for e in res.dropped], ["opt"])
        self.assertEqual(res.dropped[0]["units"], 6)

    def test_item_limit_counts_entries(self):
        res = CP.pack((CP.Item("m1", "x"),), (CP.Item("o1", "y"),),
                      limit_units=2, unit="item")
        self.assertEqual([e["name"] for e in res.packed], ["m1", "o1"])
        res2 = CP.pack((CP.Item("m1", "x"),), (CP.Item("o1", "y"),),
                       limit_units=1, unit="item")
        self.assertEqual([e["name"] for e in res2.packed], ["m1"])
        self.assertEqual([e["name"] for e in res2.dropped], ["o1"])
        self.assertEqual(res2.dropped[0]["units"], 1)

    def test_dropped_entries_carry_required_fields(self):
        # 额度必须**恰好**放下全部必带项（goal），否则这个案例验证的是「必带超界」
        # 而不是「可选降级」：limit 一旦小于必带合计，pack() 会在分配前抛
        # PackError，根本走不到可选条目那条路径，断言 dropped 非空也就永远不成立。
        # 别把这个 len(...) 随手改回字面量——它是「必带刚好装满」的精确额度。
        must, optional, _ = _sample()
        res = CP.pack(must, optional, limit_units=len(SAMPLE_TEXT["goal"]),
                      unit="char")
        self.assertGreater(len(res.dropped), 0)
        for entry in res.dropped:
            self.assertEqual({"name", "units", "reason"} - set(entry), set())
            self.assertIsInstance(entry["units"], int)


class MustOverLimitTest(unittest.TestCase):
    """契约 3（红线）：必带项超界不许丢，必须抛带实测数字的错误。"""

    def test_must_overflow_raises_with_measured_numbers(self):
        must = (CP.Item("a", "a" * 6), CP.Item("b", "b" * 6))
        with self.assertRaises(CP.PackError) as ctx:
            CP.pack(must, (), limit_units=10, unit="char")
        exc = ctx.exception
        self.assertEqual(exc.msg_key, "pack.err.must_over_limit")
        self.assertNotIsInstance(exc, CP.PackConfigError)
        self.assertEqual(exc.params["need"], 12)
        self.assertEqual(exc.params["cap"], 10)
        self.assertIn("12", str(exc))
        self.assertIn("10", str(exc))
        self.assertIn("必带项合计 12 单位 > 上界 10 单位", str(exc))

    def test_must_overflow_accounts_for_reserve(self):
        must = (CP.Item("a", "a" * 12),)
        with self.assertRaises(CP.PackError) as ctx:
            CP.pack(must, (), limit_units=12, unit="char", reserved_units=2)
        exc = ctx.exception
        self.assertEqual(exc.params["need"], 12)
        self.assertEqual(exc.params["cap"], 10)
        self.assertEqual(exc.params["limit"], 12)
        self.assertEqual(exc.params["reserved"], 2)

    def test_exact_fit_is_not_an_overflow(self):
        res = CP.pack((CP.Item("a", "a" * 10),), (), limit_units=10, unit="char")
        self.assertEqual(res.packed_units, 10)
        self.assertEqual(res.dropped, ())


class ReservedSemanticsTest(unittest.TestCase):
    """`reserved_units` 是**分配前声明值**，不是分配后测出的必带占用。

    判据很直接：声明 10、必带项实际只用 4，输出必须仍是 10。若输出 4，说明它在
    分配后被重算过，名字该改叫 ``used_by_must``。
    """

    def test_reserved_is_echoed_not_measured(self):
        res = CP.pack((CP.Item("must", "m" * 4),), (),
                      limit_units=100, unit="char", reserved_units=10)
        self.assertEqual(res.packed_units, 4)          # 必带项实际占用
        self.assertEqual(res.reserved_units, 10)       # 声明值原样回显，不是 4
        self.assertEqual(res.capacity_units, 90)
        self.assertEqual(res.total_units, 4 + 10)

    def test_total_can_never_fall_below_reserved(self):
        # total = declared + reserved 且 declared >= 0，所以 total >= reserved 恒成立；
        # 「total < reserved」不是可夹取的边界，而是构造上无法出现的状态。
        for declared_units, reserved in ((0, 10), (4, 10), (6, 10), (50, 10)):
            with self.subTest(declared=declared_units, reserved=reserved):
                res = CP.pack((CP.Item("m", "m" * declared_units),), (),
                              limit_units=100, unit="char",
                              reserved_units=reserved)
                self.assertEqual(res.declared_units, declared_units)
                self.assertEqual(res.total_units, declared_units + reserved)
                self.assertGreaterEqual(res.total_units, res.reserved_units)

    def test_reserved_beyond_limit_raises_instead_of_clamping(self):
        # 预留比整个箱子还大：必须抛错，不许静默夹到 limit_units 后继续。
        with self.assertRaises(CP.PackConfigError) as ctx:
            CP.pack((CP.Item("m", "m" * 6),), (), limit_units=6, unit="char",
                    reserved_units=10)
        exc = ctx.exception
        self.assertEqual(exc.msg_key, "pack.err.reserve_exceeds")
        self.assertEqual(exc.params["reserved"], 10)
        self.assertEqual(exc.params["limit"], 6)
        self.assertIn("10", str(exc))
        self.assertIn("6", str(exc))

    def test_reserve_larger_than_cargo_is_legal_and_not_clamped(self):
        # 外壳比货物大是合法配置：不报错、不夹取，账本照常闭合。
        res = CP.pack((CP.Item("m", "m" * 4),), (),
                      limit_units=100, unit="char", reserved_units=10)
        self.assertEqual(res.reserved_units, 10)
        self.assertGreater(res.reserved_units, res.declared_units)
        self.assertEqual(res.packed_units + res.dropped_units
                         + res.reserved_units, res.total_units)


class LedgerInvariantTest(unittest.TestCase):
    """契约 4：packed + dropped + reserved == total，三口径各验一遍。"""

    def test_invariant_holds_in_all_three_units(self):
        for unit in CP.UNITS:
            with self.subTest(unit=unit):
                must, optional, forbidden = _sample()
                reserved = 3
                res = CP.pack(must, optional, forbidden=forbidden,
                              limit_units=_limit_for(unit, reserved),
                              unit=unit, reserved_units=reserved)
                # 恒等式本身
                self.assertEqual(
                    res.packed_units + res.dropped_units + res.reserved_units,
                    res.total_units)
                self.assertEqual(
                    res.packed_units + res.dropped_units, res.declared_units)
                self.assertEqual(res.reserved_units, reserved)
                self.assertEqual(res.capacity_units,
                                 res.limit_units - reserved)
                # 独立复算：不拿被测函数的 units 自证
                self.assertEqual(
                    res.declared_units,
                    sum(CP.units_of(SAMPLE_TEXT[name], unit)
                        for name in SAMPLE_TEXT))
                self.assertEqual(
                    res.packed_units,
                    sum(CP.units_of(SAMPLE_TEXT[e["name"]], unit)
                        for e in res.packed))
                self.assertEqual(
                    res.dropped_units,
                    sum(CP.units_of(SAMPLE_TEXT[e["name"]], unit)
                        for e in res.dropped))
                self.assertLessEqual(res.packed_units, res.capacity_units)
                self.assertEqual(
                    {e["name"] for e in res.dropped}, EXPECTED_DROPPED_NAMES)
                self.assertEqual(
                    {e["name"] for e in res.packed}, {"goal", "history"})

    def test_zero_volume_still_balances(self):
        res = CP.pack((), (), limit_units=0, unit="item", reserved_units=0)
        self.assertEqual(res.packed_units + res.dropped_units
                         + res.reserved_units, res.total_units)
        self.assertEqual(res.total_units, 0)


class DeterminismTest(unittest.TestCase):
    """契约 5：同输入两次逐字节相同；排序键显式为 (tier_rank, name)。"""

    def _pack(self, must, optional, forbidden, lang="zh"):
        return CP.pack(must, optional, forbidden=forbidden,
                       limit_units=_limit_for("char", 0), unit="char", lang=lang)

    def test_two_runs_share_the_same_digest(self):
        must, optional, forbidden = _sample()
        first = self._pack(must, optional, forbidden)
        second = self._pack(must, optional, forbidden)
        self.assertEqual(first.to_dict(), second.to_dict())
        self.assertEqual(first.digest(), second.digest())
        self.assertEqual(len(first.digest()), 64)

    def test_input_order_does_not_change_the_digest(self):
        must, optional, forbidden = _sample()
        shuffled_optional = tuple(reversed(optional))
        shuffled_forbidden = tuple(reversed(forbidden))
        self.assertEqual(
            self._pack(must, optional, forbidden).digest(),
            self._pack(must, shuffled_optional, shuffled_forbidden).digest())

    def test_digest_uses_sorted_json_not_insertion_order(self):
        must, optional, forbidden = _sample()
        res = self._pack(must, optional, forbidden)
        as_dict = res.to_dict()
        reordered = dict(reversed(list(as_dict.items())))
        self.assertEqual(
            json.dumps(as_dict, sort_keys=True, ensure_ascii=False),
            json.dumps(reordered, sort_keys=True, ensure_ascii=False))
        blob = json.dumps(as_dict, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"))
        import hashlib  # 局部导入：只在本断言里用，不进模块命名空间
        self.assertEqual(hashlib.sha256(blob.encode("utf-8")).hexdigest(),
                         res.digest())

    def test_packed_order_follows_tier_rank_then_name(self):
        must, optional, forbidden = _sample()
        res = self._pack(must, optional, forbidden)
        actual = [(CP.TIER_RANK[CP.Tier(e["tier"])], e["name"])
                  for e in res.packed]
        self.assertEqual(actual, sorted(actual))
        # 同档内按名字：把两个可选条目换序，输出仍按名字排
        res2 = CP.pack(must, (CP.Item("tools", SAMPLE_TEXT["tools"]),
                              CP.Item("history", SAMPLE_TEXT["history"])),
                       forbidden=forbidden, limit_units=10 ** 6, unit="char")
        self.assertEqual([e["name"] for e in res2.packed],
                         ["goal", "history", "tools"])

    def test_digest_is_language_independent(self):
        must, optional, forbidden = _sample()
        self.assertEqual(self._pack(must, optional, forbidden, lang="zh").digest(),
                         self._pack(must, optional, forbidden, lang="en").digest())


class NoOsNetworkTimeTest(unittest.TestCase):
    """契约 6：模块命名空间里不许出现 os / 网络 / 时钟模块。"""

    FORBIDDEN = ("os", "time", "socket", "ssl", "select", "dns",
                 "http", "urllib", "requests", "asyncio", "subprocess")

    def test_no_forbidden_module_in_namespace(self):
        namespace = vars(CP)
        for name in self.FORBIDDEN:
            self.assertNotIn(name, namespace, name)

    def test_no_clock_is_required(self):
        params = inspect.signature(CP.pack).parameters
        self.assertNotIn("now", params)
        self.assertNotIn("time", params)

    def test_limit_and_unit_carry_no_defaults(self):
        params = inspect.signature(CP.pack).parameters
        for name in ("limit_units", "unit"):
            self.assertIn(name, params)
            self.assertEqual(params[name].kind, inspect.Parameter.KEYWORD_ONLY)
            self.assertIs(params[name].default, inspect.Parameter.empty)


class I18nTest(unittest.TestCase):
    """契约 7：十语种齐全、占位符一致、辅助函数首参不叫 key。"""

    def test_all_ten_languages_present(self):
        self.assertEqual(CP.LANGS,
                         ("zh", "en", "ja", "ko", "es", "fr", "de", "ru",
                          "pt", "zh-TW"))
        self.assertEqual(CP.missing_texts(), [])
        for msg_key, row in CP.message_table().items():
            self.assertEqual(set(row), set(CP.LANGS), msg_key)

    def test_placeholders_match_across_languages(self):
        parser = string.Formatter()
        for msg_key, row in CP.message_table().items():
            per_lang = {}
            for lang, text in row.items():
                per_lang[lang] = {name for _lit, name, _spec, _conv
                                  in parser.parse(text) if name}
            first = per_lang[CP.DEFAULT_LANG]
            for lang in CP.LANGS:
                self.assertEqual(per_lang[lang], first, (msg_key, lang))

    def test_helper_first_parameter_is_not_key(self):
        first = list(inspect.signature(CP.pack_text).parameters)[0]
        self.assertEqual(first, "msg_key")
        self.assertNotEqual(first, "key")

    def test_unknown_key_raises_instead_of_empty(self):
        with self.assertRaises(KeyError):
            CP.pack_text("pack.err.not_a_real_key")

    def test_unknown_language_falls_back_to_zh(self):
        self.assertEqual(CP.pack_text("pack.err.bad_unit", lang="xx", unit="em"),
                         CP.pack_text("pack.err.bad_unit", unit="em"))

    def test_error_text_is_localized(self):
        with self.assertRaises(CP.PackConfigError) as ctx:
            CP.pack(None, (), limit_units=1, unit="char", lang="ja")
        self.assertEqual(ctx.exception.lang, "ja")
        self.assertEqual(str(ctx.exception),
                         CP.pack_text("pack.err.missing_list", lang="ja",
                                      field="must"))

    def test_describe_drop_is_localized(self):
        res = CP.pack((), (CP.Item("hist", "h"),), limit_units=0, unit="char")
        self.assertEqual(len(res.dropped), 1)
        line_en = CP.describe_drop(res.dropped[0], lang="en")
        self.assertIn("hist", line_en)
        self.assertIn(CP.pack_text("pack.reason.over_limit", lang="en"), line_en)
        line_zh = CP.describe_drop(res.dropped[0], lang="zh")
        self.assertIn(CP.pack_text("pack.reason.over_limit", lang="zh"), line_zh)


class ConfigErrorTest(unittest.TestCase):
    """参数面守卫：每种非法输入都要有明确词条，不许静默放过。"""

    def _assert_key(self, msg_key, func):
        with self.assertRaises(CP.PackConfigError) as ctx:
            func()
        self.assertEqual(ctx.exception.msg_key, msg_key)

    def test_bad_list_type(self):
        self._assert_key("pack.err.bad_list",
                         lambda: CP.pack("abc", (), limit_units=1, unit="char"))

    def test_bad_item_type(self):
        self._assert_key(
            "pack.err.bad_item",
            lambda: CP.pack((("name", "text"),), (), limit_units=1, unit="char"))

    def test_bad_name(self):
        self._assert_key(
            "pack.err.bad_name",
            lambda: CP.pack((CP.Item("", "x"),), (), limit_units=1, unit="char"))

    def test_bad_text(self):
        self._assert_key(
            "pack.err.bad_text",
            lambda: CP.pack((CP.Item("a", None),), (), limit_units=1, unit="char"))

    def test_duplicate_across_buckets(self):
        self._assert_key(
            "pack.err.duplicate",
            lambda: CP.pack((CP.Item("dup", "x"),), (CP.Item("dup", "y"),),
                            limit_units=10, unit="char"))

    def test_bad_unit(self):
        self._assert_key("pack.err.bad_unit",
                         lambda: CP.pack((), (), limit_units=1, unit="width"))

    def test_bad_limit(self):
        self._assert_key("pack.err.bad_limit",
                         lambda: CP.pack((), (), limit_units=True, unit="char"))

    def test_bad_reserved(self):
        self._assert_key(
            "pack.err.bad_reserved",
            lambda: CP.pack((), (), limit_units=1, unit="char", reserved_units=-1))

    def test_reserve_exceeds_limit(self):
        self._assert_key(
            "pack.err.reserve_exceeds",
            lambda: CP.pack((), (), limit_units=1, unit="char", reserved_units=2))

    def test_config_error_is_a_pack_error(self):
        self.assertTrue(issubclass(CP.PackConfigError, CP.PackError))

    def test_units_of_rejects_unknown_unit(self):
        self._assert_key("pack.err.bad_unit",
                         lambda: CP.units_of("x", "width"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
