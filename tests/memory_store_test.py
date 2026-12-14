# -*- coding: utf-8 -*-
"""跨会话记忆存取（memory_store）回归测试（2026-11-10）。

锁死的契约
----------
1. 三层作用域按「会话 → 项目 → 用户」叠加；同名 key 多层并存时**每层都
   可见**，结果对象不提供会静默取第一个的 ``value`` / ``first()``，而是用
   ``count`` 与 ``exactly_one()`` 把 0 / 1 / 多候选三种状态分开；
2. ``None`` / ``""`` / 缺失三态可分，靠独立哨兵 ``MISSING`` 与 ``is_missing``；
   哨兵经 ``copy`` / ``deepcopy`` / ``pickle`` 后仍是同一身份；
3. ``expires_at=None``（永不过期）与 ``0``（立即过期）分开；过期返回
   ``expired`` 而不是 ``missing``，且不交付过期值但保留来源；
4. ``put`` 的 ``mode`` 必填：漏传 ``TypeError``、``None`` → ``invalid_mode``、
   三个合法枚举各自走通；
5. ``search`` 的每条命中都带非空 ``source``；``source=""`` → ``invalid_source``；
6. 容量满抛 ``StoreFull``（带本视图条数、后端条数与上限），不做 LRU
   静默淘汰；``max_entries=None`` 不限、``0`` 一条都不许写；
7. 10 语种词条齐全、占位符跨语种一致、取词辅助函数第一个形参不叫 ``key``；
8. 模块不 import ``time``、不使用 ``round()``、单文件/单函数行数达标；
9. ``view(session_id=..., project_id=...)`` 的隔离是键级的：跨 session /
   跨 project 未命中，同 project 跨 session 命中，global 任意命中；
10. 同 key 再次写入覆盖旧值并累加 ``write_count``；保留/拒绝写入不加计数，
    该计数的维度是 ``(scope, owner, key)``，两层读数不可相加；
11. ``len()`` / ``stats()`` / ``purge_expired()`` 是视图级的：只覆盖本视图
    可见的 ``(scope, owner)`` 桶，别的 session 存了多少条不可见；
12. 容量仍是共享物理约束：``StoreFull.count`` 与 ``len()`` 同口径（本视图
    条数），``StoreFull.backend_count`` 才是后端存量，二者不可互换。

运行：
    python tests/memory_store_test.py
    python -m unittest tests.memory_store_test -v
    python -O -m unittest tests.memory_store_test
（测试全部使用 ``self.assert*``，``-O`` 下不会退化。）
"""
from __future__ import annotations

import ast
import copy
import inspect
import json
import os
import pickle
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401  （导入即把仓库根写入 sys.path）

from xlly_harness.core import memory_store as ms   # noqa: E402

NOW = 1000.0


def _put(store, scope, key, value, *, mode=ms.MODE_REPLACE,
         source="writer", expires_at=None, now=NOW):
    """测试内的薄包装：只为减少重复关键字，不改变被测语义。"""
    return store.put(scope, key, value, mode=mode, source=source,
                     expires_at=expires_at, now=now)


class TestContractSurface(unittest.TestCase):
    """哨兵、签名、i18n 与源码纪律。"""

    def test_missing_sentinel_is_not_none_or_empty(self):
        self.assertTrue(ms.is_missing(ms.MISSING))
        self.assertFalse(ms.is_missing(None))
        self.assertFalse(ms.is_missing(""))
        self.assertFalse(ms.is_missing(0))
        self.assertFalse(ms.is_missing(False))
        self.assertIsNot(ms.MISSING, None)

    def test_put_requires_mode_source_and_now(self):
        sig = inspect.signature(ms.MemoryStore.put)
        for name in ("mode", "source", "now"):
            param = sig.parameters[name]
            self.assertIs(param.kind, inspect.Parameter.KEYWORD_ONLY, name)
            self.assertIs(param.default, inspect.Parameter.empty, name)
        store = ms.MemoryStore()
        with self.assertRaises(TypeError):
            store.put(ms.SCOPE_USER, "k", 1, source="s", now=NOW)
        with self.assertRaises(TypeError):
            store.put(ms.SCOPE_USER, "k", 1, mode=ms.MODE_REPLACE, now=NOW)
        with self.assertRaises(TypeError):
            store.put(ms.SCOPE_USER, "k", 1, mode=ms.MODE_REPLACE,
                      source="s")

    def test_text_helper_first_parameter_is_not_key(self):
        params = list(inspect.signature(ms._text).parameters)
        self.assertEqual(params[0], "message_key")
        self.assertNotEqual(params[0], "key")

    def test_all_languages_present_and_placeholders_consistent(self):
        self.assertEqual(ms.missing_translations(), {})
        self.assertEqual(len(ms.LANGS), 10)
        pattern = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
        for message_key in ms.i18n_keys():
            self.assertTrue(message_key.startswith(ms.I18N_PREFIX))
            block = ms._MESSAGES[message_key]
            expected = set(pattern.findall(block["zh"]))
            for lang in ms.LANGS:
                text = block[lang]
                self.assertTrue(str(text).strip(), (message_key, lang))
                self.assertEqual(set(pattern.findall(text)), expected,
                                 (message_key, lang))

    def test_no_time_import_no_os_branch_no_round(self):
        # 只看可执行代码的 import：文档里提到 ``time.time()`` 只是解释为什么
        # 不自己读时钟，不是在调用它。
        source = inspect.getsource(ms)
        tree = ast.parse(source)
        allowed = {"__future__", "math", "threading", "dataclasses", "typing"}
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    imported.add(top)
                    self.assertIn(top, allowed)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    self.assertEqual(node.module, "i18n")
                else:
                    top = (node.module or "").split(".")[0]
                    imported.add(top)
                    self.assertIn(top, allowed)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "round")
            if isinstance(node, ast.Attribute) and isinstance(node.value,
                                                              ast.Name):
                self.assertNotIn((node.value.id, node.attr),
                                 (("os", "name"), ("platform", "system")))
        self.assertNotIn("time", imported)
        self.assertNotIn("os", imported)
        self.assertNotIn("platform", imported)

    def test_line_and_function_budget(self):
        path = Path(ms.__file__)
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 1200)
        tree = ast.parse("\n".join(lines))
        worst = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                worst.append((node.end_lineno - node.lineno, node.name))
        self.assertTrue(worst)
        worst.sort(reverse=True)
        self.assertLessEqual(worst[0][0], 120,
                             "函数 %s 函数体 %d 行超过 120"
                             % (worst[0][1], worst[0][0]))


class TestScopeLayering(unittest.TestCase):
    """三层可见性：不许静默取第一个。"""

    def setUp(self):
        self.store = ms.MemoryStore()

    def test_same_key_visible_in_all_three_layers(self):
        _put(self.store, ms.SCOPE_USER, "theme", "user-dark",
             source="user-writer")
        _put(self.store, ms.SCOPE_PROJECT, "theme", "project-blue",
             source="project-writer")
        _put(self.store, ms.SCOPE_SESSION, "theme", "session-green",
             source="session-writer")
        result = self.store.get("theme", now=NOW)
        self.assertEqual(tuple(layer.scope for layer in result.layers),
                         ms.READ_ORDER)
        self.assertEqual(result.present_scopes(),
                         (ms.SCOPE_SESSION, ms.SCOPE_PROJECT, ms.SCOPE_USER))
        self.assertTrue(result.has_any())
        self.assertEqual(result.at(ms.SCOPE_SESSION).value, "session-green")
        self.assertEqual(result.at(ms.SCOPE_PROJECT).value, "project-blue")
        self.assertEqual(result.at(ms.SCOPE_USER).value, "user-dark")
        self.assertEqual(result.at(ms.SCOPE_SESSION).source, "session-writer")
        self.assertEqual(result.at(ms.SCOPE_PROJECT).source, "project-writer")
        self.assertEqual(result.at(ms.SCOPE_USER).source, "user-writer")

    def test_session_and_project_both_present(self):
        _put(self.store, ms.SCOPE_SESSION, "goal", "ship")
        _put(self.store, ms.SCOPE_PROJECT, "goal", "harden")
        result = self.store.get("goal", now=NOW)
        self.assertTrue(result.at(ms.SCOPE_SESSION).present)
        self.assertTrue(result.at(ms.SCOPE_PROJECT).present)
        self.assertFalse(result.at(ms.SCOPE_USER).present)
        self.assertEqual(result.present_scopes(),
                         (ms.SCOPE_SESSION, ms.SCOPE_PROJECT))

    def test_lookup_has_no_silent_single_value(self):
        _put(self.store, ms.SCOPE_SESSION, "k", "s")
        _put(self.store, ms.SCOPE_PROJECT, "k", "p")
        result = self.store.get("k", now=NOW)
        self.assertFalse(hasattr(result, "value"))

    def test_missing_layers_are_all_missing(self):
        result = self.store.get("never-recorded", now=NOW)
        self.assertFalse(result.has_any())
        self.assertEqual(result.present_scopes(), ())
        for layer in result.layers:
            self.assertEqual(layer.status, ms.STATUS_MISSING)
            self.assertFalse(layer.present)
            self.assertTrue(ms.is_missing(layer.value))
            self.assertTrue(ms.is_missing(layer.written_at))

    def test_scope_subset_keeps_visibility_order(self):
        _put(self.store, ms.SCOPE_SESSION, "k", "s")
        _put(self.store, ms.SCOPE_USER, "k", "u")
        result = self.store.get("k", now=NOW, scopes=(ms.SCOPE_USER,
                                                     ms.SCOPE_SESSION))
        self.assertEqual(tuple(layer.scope for layer in result.layers),
                         (ms.SCOPE_SESSION, ms.SCOPE_USER))
        with self.assertRaises(ms.MemoryStoreError) as raised:
            result.at(ms.SCOPE_PROJECT)
        self.assertEqual(raised.exception.code, ms.ERR_SCOPE_NOT_INCLUDED)

    def test_invalid_scope_is_reported_everywhere(self):
        with self.assertRaises(ms.MemoryStoreError) as raised:
            _put(self.store, "team", "k", 1)
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_SCOPE)
        with self.assertRaises(ms.MemoryStoreError) as raised:
            self.store.get("k", now=NOW, scopes="team")
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_SCOPE)
        with self.assertRaises(ms.MemoryStoreError) as raised:
            self.store.search("", now=NOW, scopes=("team",))
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_SCOPE)
        with self.assertRaises(ms.MemoryStoreError) as raised:
            self.store.remove("team", "k")
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_SCOPE)

    def test_invalid_key_and_invalid_now(self):
        with self.assertRaises(ms.MemoryStoreError) as raised:
            _put(self.store, ms.SCOPE_USER, "", 1)
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_KEY)
        with self.assertRaises(ms.MemoryStoreError) as raised:
            _put(self.store, ms.SCOPE_USER, "   ", 1)
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_KEY)
        for bad_now in (None, True, "1", float("nan"), float("inf")):
            with self.assertRaises(ms.MemoryStoreError) as raised:
                _put(self.store, ms.SCOPE_USER, "k", 1, now=bad_now)
            self.assertEqual(raised.exception.code, ms.ERR_INVALID_NOW)


class TestTriState(unittest.TestCase):
    """None / 空串 / 缺失三态。"""

    def setUp(self):
        self.store = ms.MemoryStore()

    def test_explicit_none_is_found(self):
        _put(self.store, ms.SCOPE_USER, "k", None)
        layer = self.store.get("k", now=NOW).at(ms.SCOPE_USER)
        self.assertEqual(layer.status, ms.STATUS_FOUND)
        self.assertTrue(layer.present)
        self.assertIsNone(layer.value)
        self.assertFalse(ms.is_missing(layer.value))

    def test_explicit_empty_string_is_found(self):
        _put(self.store, ms.SCOPE_USER, "k", "")
        layer = self.store.get("k", now=NOW).at(ms.SCOPE_USER)
        self.assertEqual(layer.status, ms.STATUS_FOUND)
        self.assertTrue(layer.present)
        self.assertEqual(layer.value, "")
        self.assertFalse(ms.is_missing(layer.value))

    def test_never_recorded_is_missing(self):
        layer = self.store.get("k", now=NOW).at(ms.SCOPE_USER)
        self.assertEqual(layer.status, ms.STATUS_MISSING)
        self.assertFalse(layer.present)
        self.assertTrue(ms.is_missing(layer.value))

    def test_falsy_values_are_not_mistaken_for_missing(self):
        for index, value in enumerate((0, False, (), [], {})):
            _put(self.store, ms.SCOPE_USER, "k%d" % index, value)
            layer = self.store.get("k%d" % index,
                                   now=NOW).at(ms.SCOPE_USER)
            self.assertEqual(layer.status, ms.STATUS_FOUND)
            self.assertEqual(layer.value, value)

    def test_cannot_store_missing_sentinel(self):
        with self.assertRaises(ms.MemoryStoreError) as raised:
            _put(self.store, ms.SCOPE_USER, "k", ms.MISSING)
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_VALUE)


class TestExpiry(unittest.TestCase):
    """有效期：永不过期 / 立即过期 / 到期边界 / 过期可追溯。"""

    def setUp(self):
        self.store = ms.MemoryStore()

    def test_none_never_expires(self):
        _put(self.store, ms.SCOPE_USER, "k", "v", expires_at=None,
             now=0)
        layer = self.store.get("k", now=10 ** 12).at(ms.SCOPE_USER)
        self.assertEqual(layer.status, ms.STATUS_FOUND)
        self.assertIsNone(layer.expires_at)

    def test_zero_expires_immediately(self):
        _put(self.store, ms.SCOPE_USER, "k", "v", expires_at=0, now=0)
        layer = self.store.get("k", now=0).at(ms.SCOPE_USER)
        self.assertEqual(layer.status, ms.STATUS_EXPIRED)
        self.assertNotEqual(layer.status, ms.STATUS_MISSING)
        self.assertFalse(layer.present)
        self.assertEqual(layer.expires_at, 0)

    def test_boundary_now_equals_expires_is_expired(self):
        _put(self.store, ms.SCOPE_USER, "k", "v", expires_at=5, now=1)
        before = self.store.get("k", now=4).at(ms.SCOPE_USER)
        boundary = self.store.get("k", now=5).at(ms.SCOPE_USER)
        self.assertEqual(before.status, ms.STATUS_FOUND)
        self.assertEqual(before.value, "v")
        self.assertEqual(boundary.status, ms.STATUS_EXPIRED)

    def test_expired_keeps_source_but_withholds_value(self):
        _put(self.store, ms.SCOPE_PROJECT, "k", "secret", source="writer-x",
             expires_at=5, now=3)
        layer = self.store.get("k", now=5).at(ms.SCOPE_PROJECT)
        self.assertEqual(layer.status, ms.STATUS_EXPIRED)
        self.assertTrue(layer.expired)
        self.assertFalse(layer.present)
        self.assertTrue(ms.is_missing(layer.value))
        self.assertEqual(layer.source, "writer-x")
        self.assertEqual(layer.written_at, 3)
        self.assertEqual(layer.expires_at, 5)

    def test_expired_differs_from_missing_in_lookup(self):
        _put(self.store, ms.SCOPE_USER, "k", "v", expires_at=5, now=1)
        result = self.store.get("k", now=6)
        self.assertEqual(result.at(ms.SCOPE_USER).status, ms.STATUS_EXPIRED)
        self.assertEqual(result.at(ms.SCOPE_PROJECT).status, ms.STATUS_MISSING)
        self.assertFalse(result.has_any())

    def test_invalid_expires(self):
        for bad in (True, "5", float("nan"), float("inf")):
            with self.assertRaises(ms.MemoryStoreError) as raised:
                _put(self.store, ms.SCOPE_USER, "k", 1, expires_at=bad)
            self.assertEqual(raised.exception.code, ms.ERR_INVALID_EXPIRES)


class TestWriteModes(unittest.TestCase):
    """三种写入模式的显式三态。"""

    def setUp(self):
        self.store = ms.MemoryStore()
        _put(self.store, ms.SCOPE_USER, "k", "old", source="first")

    def test_mode_none_is_invalid_mode(self):
        with self.assertRaises(ms.MemoryStoreError) as raised:
            self.store.put(ms.SCOPE_USER, "k", "new", mode=None,
                           source="s", now=NOW)
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_MODE)

    def test_unknown_mode_is_invalid_mode(self):
        with self.assertRaises(ms.MemoryStoreError) as raised:
            self.store.put(ms.SCOPE_USER, "k", "new", mode="overwrite",
                           source="s", now=NOW)
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_MODE)
        self.assertEqual(raised.exception.params["mode"], "overwrite")

    def test_replace_overwrites(self):
        result = _put(self.store, ms.SCOPE_USER, "k", "new",
                      mode=ms.MODE_REPLACE, source="second")
        self.assertTrue(result.written)
        self.assertEqual(result.previous, ms.STATUS_FOUND)
        layer = self.store.get("k", now=NOW).at(ms.SCOPE_USER)
        self.assertEqual(layer.value, "new")
        self.assertEqual(layer.source, "second")

    def test_keep_existing_keeps_old_value(self):
        result = _put(self.store, ms.SCOPE_USER, "k", "new",
                      mode=ms.MODE_KEEP_EXISTING, source="second")
        self.assertFalse(result.written)
        self.assertEqual(result.previous, ms.STATUS_FOUND)
        self.assertEqual(result.entry.value, "old")
        layer = self.store.get("k", now=NOW).at(ms.SCOPE_USER)
        self.assertEqual(layer.value, "old")
        self.assertEqual(layer.source, "first")

    def test_keep_existing_writes_when_absent(self):
        result = _put(self.store, ms.SCOPE_USER, "fresh", "v",
                      mode=ms.MODE_KEEP_EXISTING, source="second")
        self.assertTrue(result.written)
        self.assertEqual(result.previous, ms.STATUS_MISSING)

    def test_fail_if_exists_raises(self):
        with self.assertRaises(ms.KeyExistsError) as raised:
            _put(self.store, ms.SCOPE_USER, "k", "new",
                 mode=ms.MODE_FAIL_IF_EXISTS, source="second")
        error = raised.exception
        self.assertEqual(error.code, ms.ERR_KEY_EXISTS)
        self.assertEqual(error.existing.value, "old")
        self.assertEqual(self.store.get("k", now=NOW).at(
            ms.SCOPE_USER).value, "old")

    def test_fail_if_exists_allows_expired_replacement(self):
        _put(self.store, ms.SCOPE_USER, "old-key", "stale", expires_at=5,
             now=1)
        result = _put(self.store, ms.SCOPE_USER, "old-key", "new",
                      mode=ms.MODE_FAIL_IF_EXISTS, source="second", now=6)
        self.assertTrue(result.written)
        self.assertEqual(result.previous, ms.STATUS_EXPIRED)

    def test_keep_existing_allows_expired_replacement(self):
        _put(self.store, ms.SCOPE_USER, "old-key", "stale", expires_at=5,
             now=1)
        result = _put(self.store, ms.SCOPE_USER, "old-key", "new",
                      mode=ms.MODE_KEEP_EXISTING, source="second", now=6)
        self.assertTrue(result.written)
        self.assertEqual(result.entry.value, "new")


class TestSourceTraceability(unittest.TestCase):
    """来源必须可溯，空来源一律拒绝。"""

    def setUp(self):
        self.store = ms.MemoryStore()

    def test_invalid_sources(self):
        for bad in ("", "   ", None, 123):
            with self.assertRaises(ms.MemoryStoreError) as raised:
                _put(self.store, ms.SCOPE_USER, "k", 1, source=bad)
            self.assertEqual(raised.exception.code, ms.ERR_INVALID_SOURCE)

    def test_source_is_normalized(self):
        _put(self.store, ms.SCOPE_USER, "k", 1, source="  writer-a  ")
        layer = self.store.get("k", now=NOW).at(ms.SCOPE_USER)
        self.assertEqual(layer.source, "writer-a")

    def test_every_search_hit_has_source(self):
        _put(self.store, ms.SCOPE_SESSION, "s1", "v", source="session-writer")
        _put(self.store, ms.SCOPE_PROJECT, "p1", "v", source="project-writer")
        _put(self.store, ms.SCOPE_USER, "u1", "v", source="user-writer")
        hits = self.store.search("", now=NOW)
        self.assertEqual(len(hits), 3)
        for hit in hits:
            self.assertTrue(hit.source)
            self.assertIn(hit.source,
                          ("session-writer", "project-writer", "user-writer"))


class TestCapacity(unittest.TestCase):
    """容量与淘汰：只报错，不静默。"""

    def test_none_is_unlimited(self):
        store = ms.MemoryStore(max_entries=None)
        for index in range(20):
            _put(store, ms.SCOPE_USER, "k%d" % index, index)
        self.assertEqual(len(store), 20)
        self.assertIsNone(store.max_entries)

    def test_full_raises_with_count_and_cap_and_keeps_old(self):
        store = ms.MemoryStore(max_entries=2)
        _put(store, ms.SCOPE_USER, "a", 1)
        _put(store, ms.SCOPE_USER, "b", 2)
        with self.assertRaises(ms.StoreFull) as raised:
            _put(store, ms.SCOPE_USER, "c", 3)
        error = raised.exception
        self.assertEqual(error.code, ms.ERR_STORE_FULL)
        self.assertEqual(error.count, 2)
        self.assertEqual(error.count, len(store))
        self.assertEqual(error.backend_count, 2)
        self.assertEqual(error.max_entries, 2)
        self.assertEqual(len(store), 2)
        self.assertEqual(store.get("a", now=NOW).at(ms.SCOPE_USER).value, 1)
        self.assertEqual(store.get("b", now=NOW).at(ms.SCOPE_USER).value, 2)
        self.assertEqual(store.get("c", now=NOW).at(
            ms.SCOPE_USER).status, ms.STATUS_MISSING)

    def test_zero_forbids_every_write(self):
        store = ms.MemoryStore(max_entries=0)
        with self.assertRaises(ms.StoreFull) as raised:
            _put(store, ms.SCOPE_USER, "k", 1)
        self.assertEqual(raised.exception.count, 0)
        self.assertEqual(raised.exception.backend_count, 0)
        self.assertEqual(raised.exception.max_entries, 0)
        self.assertEqual(len(store), 0)

    def test_count_is_view_scoped_while_backend_count_is_physical(self):
        backend = ms.MemoryStore(max_entries=2)
        a = backend.view(session_id="s-a")
        b = backend.view(session_id="s-b")
        _put(a, ms.SCOPE_SESSION, "a1", 1)
        _put(b, ms.SCOPE_SESSION, "b1", 2)
        with self.assertRaises(ms.StoreFull) as raised:
            _put(a, ms.SCOPE_SESSION, "a2", 3)
        error = raised.exception
        self.assertEqual(error.max_entries, 2)
        self.assertEqual(error.count, 1)
        self.assertEqual(error.count, len(a))
        self.assertEqual(error.backend_count, 2)
        self.assertNotEqual(error.count, error.backend_count)
        # 无 global 写入时各视图桶互不相交：后端存量 = 三个视图可见条数之和。
        self.assertEqual(error.backend_count,
                         len(a) + len(b) + len(backend))
        self.assertEqual(len(b), 1)

    def test_sole_occupant_count_equals_backend_count(self):
        # 单租户没有差额：相等是定义使然，不是 count 退化成后端总量。
        store = ms.MemoryStore(max_entries=2)
        _put(store, ms.SCOPE_USER, "a", 1)
        _put(store, ms.SCOPE_USER, "b", 2)
        with self.assertRaises(ms.StoreFull) as raised:
            _put(store, ms.SCOPE_USER, "c", 3)
        error = raised.exception
        self.assertEqual(error.count, 2)
        self.assertEqual(error.count, len(store))
        self.assertEqual(error.backend_count, 2)
        self.assertEqual(error.count, error.backend_count)

    def test_overwrite_at_capacity_is_allowed(self):
        store = ms.MemoryStore(max_entries=2)
        _put(store, ms.SCOPE_USER, "a", 1)
        _put(store, ms.SCOPE_USER, "b", 2)
        result = _put(store, ms.SCOPE_USER, "a", 9)
        self.assertTrue(result.written)
        self.assertEqual(len(store), 2)

    def test_keep_existing_at_capacity_is_allowed(self):
        store = ms.MemoryStore(max_entries=1)
        _put(store, ms.SCOPE_USER, "a", 1)
        result = _put(store, ms.SCOPE_USER, "a", 2,
                      mode=ms.MODE_KEEP_EXISTING)
        self.assertFalse(result.written)
        self.assertEqual(result.entry.value, 1)

    def test_expired_records_occupy_capacity_until_purged(self):
        store = ms.MemoryStore(max_entries=2)
        _put(store, ms.SCOPE_USER, "a", 1, expires_at=5, now=0)
        _put(store, ms.SCOPE_USER, "b", 2, now=0)
        with self.assertRaises(ms.StoreFull):
            _put(store, ms.SCOPE_USER, "c", 3, now=6)
        self.assertEqual(store.stats(now=6),
                         {"total": 2, "live": 1, "expired": 1,
                          "max_entries": 2})
        purged = store.purge_expired(now=6)
        self.assertEqual(purged, ((ms.SCOPE_USER, "a"),))
        self.assertEqual(len(store), 1)
        result = _put(store, ms.SCOPE_USER, "c", 3, now=6)
        self.assertTrue(result.written)
        self.assertEqual(len(store), 2)

    def test_invalid_capacity(self):
        for bad in (-1, True, "3", 2.0):
            with self.assertRaises(ms.MemoryStoreError) as raised:
                ms.MemoryStore(max_entries=bad)
            self.assertEqual(raised.exception.code, ms.ERR_INVALID_CAPACITY)


class TestSearch(unittest.TestCase):
    """检索：命中字段完整、排序稳定、过期不混入。"""

    def setUp(self):
        self.store = ms.MemoryStore()
        _put(self.store, ms.SCOPE_USER, "Theme", "Dark Mode", now=1)
        _put(self.store, ms.SCOPE_PROJECT, "theme", "blue", now=1)
        _put(self.store, ms.SCOPE_SESSION, "alpha", "green", now=1)
        _put(self.store, ms.SCOPE_USER, "stale", "gone", expires_at=2, now=1)

    def test_empty_query_returns_all_live_ordered(self):
        hits = self.store.search("", now=1)
        scopes = [hit.scope for hit in hits]
        self.assertEqual(scopes, [ms.SCOPE_SESSION, ms.SCOPE_PROJECT,
                                  ms.SCOPE_USER, ms.SCOPE_USER])
        keys = [(hit.scope, hit.key) for hit in hits]
        self.assertEqual(keys, [(ms.SCOPE_SESSION, "alpha"),
                                (ms.SCOPE_PROJECT, "theme"),
                                (ms.SCOPE_USER, "Theme"),
                                (ms.SCOPE_USER, "stale")])

    def test_key_match_is_case_insensitive(self):
        hits = self.store.search("THEME", now=1)
        self.assertEqual([(hit.scope, hit.key) for hit in hits],
                         [(ms.SCOPE_PROJECT, "theme"),
                          (ms.SCOPE_USER, "Theme")])

    def test_value_match_is_case_insensitive(self):
        hits = self.store.search("dark", now=1)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].value, "Dark Mode")

    def test_expired_is_excluded(self):
        self.assertEqual(self.store.search("stale", now=1)[0].key, "stale")
        self.assertEqual(self.store.search("stale", now=3), ())

    def test_hit_fields_complete(self):
        hit = self.store.search("alpha", now=1)[0]
        self.assertEqual(hit.scope, ms.SCOPE_SESSION)
        self.assertEqual(hit.key, "alpha")
        self.assertEqual(hit.value, "green")
        self.assertEqual(hit.source, "writer")
        self.assertEqual(hit.written_at, 1)
        self.assertIsNone(hit.expires_at)

    def test_scopes_filter(self):
        hits = self.store.search("", now=1, scopes=ms.SCOPE_USER)
        self.assertEqual({hit.scope for hit in hits}, {ms.SCOPE_USER})

    def test_search_rejects_bad_now(self):
        with self.assertRaises(ms.MemoryStoreError) as raised:
            self.store.search("", now=None)
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_NOW)


class TestRemove(unittest.TestCase):
    def setUp(self):
        self.store = ms.MemoryStore()

    def test_remove_existing_then_missing(self):
        _put(self.store, ms.SCOPE_USER, "k", 1)
        self.assertTrue(self.store.remove(ms.SCOPE_USER, "k"))
        self.assertFalse(self.store.remove(ms.SCOPE_USER, "k"))
        self.assertEqual(self.store.get("k", now=NOW).at(
            ms.SCOPE_USER).status, ms.STATUS_MISSING)

    def test_remove_invalid_key(self):
        with self.assertRaises(ms.MemoryStoreError) as raised:
            self.store.remove(ms.SCOPE_USER, "")
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_KEY)


class TestLookupArity(unittest.TestCase):
    """0 / 1 / 3 个候选：数量永远可知，绝不静默取第一个。"""

    def setUp(self):
        self.store = ms.MemoryStore()

    def test_zero_candidates(self):
        result = self.store.get("nope", now=NOW)
        self.assertEqual(result.count, 0)
        self.assertEqual(result.present_scopes(), ())
        self.assertFalse(result.has_any())
        with self.assertRaises(ms.NoCandidateError) as raised:
            result.exactly_one()
        error = raised.exception
        self.assertEqual(error.code, ms.ERR_NO_CANDIDATE)
        self.assertEqual(error.count, 0)
        self.assertEqual(error.key, "nope")

    def test_one_candidate(self):
        _put(self.store, ms.SCOPE_USER, "k", "v", source="one-writer")
        result = self.store.get("k", now=NOW)
        self.assertEqual(result.count, 1)
        layer = result.exactly_one()
        self.assertEqual(layer.scope, ms.SCOPE_USER)
        self.assertEqual(layer.value, "v")
        self.assertEqual(layer.source, "one-writer")

    def test_three_candidates_require_explicit_choice(self):
        _put(self.store, ms.SCOPE_SESSION, "k", "s")
        _put(self.store, ms.SCOPE_PROJECT, "k", "p")
        _put(self.store, ms.SCOPE_USER, "k", "u")
        result = self.store.get("k", now=NOW)
        self.assertEqual(result.count, 3)
        self.assertEqual(result.present_scopes(),
                         (ms.SCOPE_SESSION, ms.SCOPE_PROJECT, ms.SCOPE_USER))
        with self.assertRaises(ms.AmbiguousLookupError) as raised:
            result.exactly_one()
        error = raised.exception
        self.assertEqual(error.code, ms.ERR_AMBIGUOUS)
        self.assertEqual(error.count, 3)
        self.assertEqual(error.scopes,
                         (ms.SCOPE_SESSION, ms.SCOPE_PROJECT, ms.SCOPE_USER))
        self.assertEqual(result.at(ms.SCOPE_PROJECT).value, "p")

    def test_lookup_has_no_value_and_no_first(self):
        _put(self.store, ms.SCOPE_SESSION, "k", "s")
        _put(self.store, ms.SCOPE_PROJECT, "k", "p")
        result = self.store.get("k", now=NOW)
        # 「静默取第一个」在类型层面不可达：既没有 value，也没有 first()。
        self.assertFalse(hasattr(result, "value"))
        self.assertFalse(hasattr(result, "first"))
        self.assertTrue(hasattr(result, "count"))


class TestScopeIsolation(unittest.TestCase):
    """跨 session / project / global 的真实分区读数。"""

    def setUp(self):
        self.root = ms.MemoryStore()
        self.alice = self.root.view(session_id="s-alice", project_id="p-one")
        self.bob = self.root.view(session_id="s-bob", project_id="p-one")
        self.carol = self.root.view(session_id="s-carol", project_id="p-two")

    def test_session_write_is_visible_only_to_same_session(self):
        _put(self.alice, ms.SCOPE_SESSION, "k", "alice-private")
        alice_twin = self.root.view(session_id="s-alice", project_id="p-one")
        self.assertEqual(self.alice.get("k", now=NOW).at(
            ms.SCOPE_SESSION).value, "alice-private")
        self.assertEqual(alice_twin.get("k", now=NOW).at(
            ms.SCOPE_SESSION).value, "alice-private")
        self.assertEqual(self.bob.get("k", now=NOW).at(
            ms.SCOPE_SESSION).status, ms.STATUS_MISSING)
        self.assertEqual(self.carol.get("k", now=NOW).at(
            ms.SCOPE_SESSION).status, ms.STATUS_MISSING)
        self.assertEqual(self.root.get("k", now=NOW).at(
            ms.SCOPE_SESSION).status, ms.STATUS_MISSING)

    def test_project_write_is_visible_to_same_project_other_session(self):
        _put(self.alice, ms.SCOPE_PROJECT, "k", "project-shared")
        self.assertEqual(self.bob.get("k", now=NOW).at(
            ms.SCOPE_PROJECT).value, "project-shared")
        self.assertEqual(self.carol.get("k", now=NOW).at(
            ms.SCOPE_PROJECT).status, ms.STATUS_MISSING)
        self.assertEqual(self.root.get("k", now=NOW).at(
            ms.SCOPE_PROJECT).status, ms.STATUS_MISSING)

    def test_global_write_is_visible_everywhere(self):
        _put(self.alice, ms.SCOPE_USER, "k", "global")
        for reader in (self.alice, self.bob, self.carol, self.root):
            self.assertEqual(reader.get("k", now=NOW).at(
                ms.SCOPE_USER).value, "global")

    def test_remove_is_scoped_to_own_session(self):
        _put(self.alice, ms.SCOPE_SESSION, "k", "alice")
        self.assertFalse(self.bob.remove(ms.SCOPE_SESSION, "k"))
        self.assertTrue(self.alice.remove(ms.SCOPE_SESSION, "k"))
        self.assertEqual(self.alice.get("k", now=NOW).at(
            ms.SCOPE_SESSION).status, ms.STATUS_MISSING)

    def test_views_share_one_backend(self):
        _put(self.alice, ms.SCOPE_USER, "k", "v")
        self.assertEqual(len(self.root), 1)
        self.assertEqual(len(self.bob), 1)

    def test_invalid_identity(self):
        for bad in ("", "   ", 123):
            with self.assertRaises(ms.MemoryStoreError) as raised:
                self.root.view(session_id=bad)
            self.assertEqual(raised.exception.code, ms.ERR_INVALID_IDENTITY)
        with self.assertRaises(ms.MemoryStoreError) as raised:
            self.root.view(project_id="  ")
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_IDENTITY)


class TestSentinelSerialization(unittest.TestCase):
    """哨兵不能因为 copy / pickle 而换身份；用户值不能被误判成缺失。"""

    def test_copy_and_pickle_preserve_identity(self):
        self.assertIs(copy.copy(ms.MISSING), ms.MISSING)
        self.assertIs(copy.deepcopy(ms.MISSING), ms.MISSING)
        self.assertIs(pickle.loads(pickle.dumps(ms.MISSING)), ms.MISSING)
        self.assertIs(type(ms.MISSING)(), ms.MISSING)

    def test_serialized_sentinel_is_still_rejected(self):
        clone = pickle.loads(pickle.dumps(ms.MISSING))
        self.assertTrue(ms.is_missing(clone))
        with self.assertRaises(ms.MemoryStoreError) as raised:
            _put(ms.MemoryStore(), ms.SCOPE_USER, "k", clone)
        self.assertEqual(raised.exception.code, ms.ERR_INVALID_VALUE)

    def test_json_roundtrip_of_user_values_never_becomes_missing(self):
        store = ms.MemoryStore()
        for name, value in (("none", None), ("empty", "")):
            wire = json.loads(json.dumps(value))
            _put(store, ms.SCOPE_USER, name, wire)
            layer = store.get(name, now=NOW).at(ms.SCOPE_USER)
            self.assertEqual(layer.status, ms.STATUS_FOUND)
            self.assertFalse(ms.is_missing(layer.value))
            self.assertEqual(layer.value, value)


class TestWriteHistory(unittest.TestCase):
    """同 key 二次 put：覆盖有计数，被保留/被拒绝都不加计数。"""

    def setUp(self):
        self.store = ms.MemoryStore()

    def test_second_put_overwrites_and_counts(self):
        first = _put(self.store, ms.SCOPE_USER, "k", "v1", source="s1")
        second = _put(self.store, ms.SCOPE_USER, "k", "v2", source="s2")
        self.assertEqual(first.entry.write_count, 1)
        self.assertEqual(second.entry.write_count, 2)
        self.assertEqual(second.previous, ms.STATUS_FOUND)
        layer = self.store.get("k", now=NOW).at(ms.SCOPE_USER)
        self.assertEqual(layer.value, "v2")
        self.assertEqual(layer.source, "s2")
        self.assertEqual(layer.write_count, 2)

    def test_keep_existing_does_not_increment(self):
        _put(self.store, ms.SCOPE_USER, "k", "v1")
        kept = _put(self.store, ms.SCOPE_USER, "k", "v2",
                    mode=ms.MODE_KEEP_EXISTING)
        self.assertFalse(kept.written)
        self.assertEqual(kept.entry.write_count, 1)
        self.assertEqual(self.store.get("k", now=NOW).at(
            ms.SCOPE_USER).write_count, 1)

    def test_fail_if_exists_does_not_increment(self):
        _put(self.store, ms.SCOPE_USER, "k", "v1")
        with self.assertRaises(ms.KeyExistsError):
            _put(self.store, ms.SCOPE_USER, "k", "v2",
                 mode=ms.MODE_FAIL_IF_EXISTS)
        self.assertEqual(self.store.get("k", now=NOW).at(
            ms.SCOPE_USER).write_count, 1)

    def test_expired_replacement_continues_count(self):
        _put(self.store, ms.SCOPE_USER, "k", "old", expires_at=5, now=1)
        replaced = _put(self.store, ms.SCOPE_USER, "k", "new", now=6)
        self.assertEqual(replaced.previous, ms.STATUS_EXPIRED)
        self.assertEqual(replaced.entry.write_count, 2)

    def test_search_hit_exposes_write_count(self):
        _put(self.store, ms.SCOPE_USER, "k", "v1")
        _put(self.store, ms.SCOPE_USER, "k", "v2")
        hit = self.store.search("k", now=NOW)[0]
        self.assertEqual(hit.write_count, 2)


class TestWriteCountDimension(unittest.TestCase):
    """``LayerResult.write_count`` 与 ``Hit.write_count`` 是同一个维度。

    两者都表示 ``(scope, owner, key)`` 这条记录被写过几次；同一 key 出现在
    两层时，两个计数各自独立，不能相加成一个「总数」。
    """

    def test_two_layers_count_independently(self):
        store = ms.MemoryStore()
        _put(store, ms.SCOPE_SESSION, "k", "s1")
        _put(store, ms.SCOPE_SESSION, "k", "s2")
        _put(store, ms.SCOPE_PROJECT, "k", "p1")
        lookup = store.get("k", now=NOW)
        self.assertEqual(lookup.at(ms.SCOPE_SESSION).write_count, 2)
        self.assertEqual(lookup.at(ms.SCOPE_PROJECT).write_count, 1)
        # 相加得到的 3 既不是会话层的次数，也不是全局累计次数。
        self.assertEqual(
            lookup.at(ms.SCOPE_SESSION).write_count
            + lookup.at(ms.SCOPE_PROJECT).write_count, 3)
        hits = {hit.scope: hit.write_count
                for hit in store.search("k", now=NOW)}
        self.assertEqual(hits[ms.SCOPE_SESSION], 2)
        self.assertEqual(hits[ms.SCOPE_PROJECT], 1)

    def test_same_key_in_two_owners_counts_separately(self):
        backend = ms.MemoryStore()
        a = backend.view(session_id="s-a")
        b = backend.view(session_id="s-b")
        _put(a, ms.SCOPE_SESSION, "k", "a1")
        _put(a, ms.SCOPE_SESSION, "k", "a2")
        _put(b, ms.SCOPE_SESSION, "k", "b1")
        self.assertEqual(a.get("k", now=NOW).at(
            ms.SCOPE_SESSION).write_count, 2)
        self.assertEqual(b.get("k", now=NOW).at(
            ms.SCOPE_SESSION).write_count, 1)


class TestViewScopedDiagnostics(unittest.TestCase):
    """计数与回收只覆盖本视图可见的 ``(scope, owner)`` 桶。

    键级隔离只挡住了值；若 ``len()`` / ``stats()`` 报共享后端总量，一个
    session 就能推断另一个 session 存了多少条。这里锁死视图级口径。
    """

    def setUp(self):
        self.backend = ms.MemoryStore()
        self.a = self.backend.view(session_id="s-a")
        self.b = self.backend.view(session_id="s-b")

    def test_len_and_stats_only_count_visible_entries(self):
        for key in ("a1", "a2", "a3"):
            _put(self.a, ms.SCOPE_SESSION, key, key)
        _put(self.b, ms.SCOPE_SESSION, "b1", "b1")

        self.assertEqual(len(self.a), 3)
        self.assertEqual(len(self.b), 1)
        self.assertEqual(len(self.backend), 0)
        self.assertEqual(self.a.stats(now=NOW)["total"], 3)
        self.assertEqual(self.b.stats(now=NOW)["total"], 1)
        self.assertEqual(self.backend.stats(now=NOW)["total"], 0)

        # global 层对一切视图可见：写一条后两个视图各 +1，后端自己 +1。
        _put(self.backend, ms.SCOPE_USER, "g", "global")
        self.assertEqual(len(self.a), 4)
        self.assertEqual(len(self.b), 2)
        self.assertEqual(len(self.backend), 1)
        self.assertEqual(self.a.stats(now=NOW)["live"], 4)

    def test_purge_expired_only_removes_visible_entries(self):
        _put(self.a, ms.SCOPE_SESSION, "only-a", "va", expires_at=0)
        _put(self.b, ms.SCOPE_SESSION, "only-b", "vb", expires_at=0)
        self.assertEqual(self.a.get("only-a", now=NOW).at(
            ms.SCOPE_SESSION).status, ms.STATUS_EXPIRED)

        removed = self.a.purge_expired(now=NOW)
        self.assertIn((ms.SCOPE_SESSION, "only-a"), removed)
        self.assertNotIn((ms.SCOPE_SESSION, "only-b"), removed)
        self.assertEqual(len(self.a), 0)
        self.assertEqual(len(self.b), 1)
        self.assertEqual(self.b.get("only-b", now=NOW).at(
            ms.SCOPE_SESSION).status, ms.STATUS_EXPIRED)

    def test_shared_global_expiry_is_reclaimed_by_any_view(self):
        _put(self.backend, ms.SCOPE_USER, "g", "v", expires_at=0)
        self.assertFalse(self.a.get("g", now=NOW).has_any())

        removed = self.b.purge_expired(now=NOW)
        self.assertEqual(removed, ((ms.SCOPE_USER, "g"),))
        # 回收后另一个视图从 expired 变成 missing；可用值从未被删除。
        self.assertEqual(self.a.get("g", now=NOW).at(
            ms.SCOPE_USER).status, ms.STATUS_MISSING)


if __name__ == "__main__":
    unittest.main(verbosity=2)
