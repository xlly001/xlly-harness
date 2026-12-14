# -*- coding: utf-8 -*-
"""工具结果缓存：幂等键 + TTL + LRU 容量上限 + 三分类统计。

定位
----
纯内存、纯标准库的**库**。调用方把「工具名 + 参数 + 结果」交给
:class:`ToolResultCache`，下次同幂等键直接拿回结果；本模块不落盘、不联网、
不认识具体工具，也不判断操作系统（四端同一份代码）。

幂等键（需求 1）
----------------
``cache_key = 工具名 + "\\x1f" + sha256(规范化参数)[:64]``

规范化规则（:func:`normalize_args`）：

1. 映射键排序（``sorted``），与插入顺序无关；
2. 浮点一律取 ``repr``（``1.0`` / ``1.00`` / ``float("1.0")`` 同键）；
3. **类型带标签**，``1`` / ``True`` / ``"1"`` 三种写法互不同键：

   * ``int:1`` / ``bool:1`` / ``str:1:1``

4. 字符串带长度前缀（``str:<len>:<text>``），避免分隔符拼接歧义；
5. 元组按 JSON 语义视作列表；``set`` / 对象 / 非字符串键 / NaN/Inf /
   环引用**显式报错**，不做 ``str()`` 静默降级（否则不同对象会撞同一键）。

缓存语义（需求 2–4、6）
-----------------------
* **TTL**：条目在 ``ttl_s`` 秒后过期；``ttl_s <= 0`` 表示不按时间过期；
  ``put(..., ttl_s=...)`` 可单条覆盖默认值。时钟默认 ``time.monotonic``，
  可注入假钟。
* **容量**：``max_entries`` 上限，超出时按 LRU 逐出最久未使用的条目。
* **未命中哨兵**：``get`` 未命中返回模块级单例 :data:`MISS`，**不是 None**；
  ``MISS`` 为假值、``repr`` 为 ``"MISS"``，方便 ``if result is MISS`` 与
  ``if not result`` 两种写法。
* **None 是合法结果**：缓存过、值为 ``None`` 的条目走命中路径返回 ``None``，
  与「从未缓存」严格可分；把 :data:`MISS` 当结果存入会显式报错，防止
  「命中却拿到未命中哨兵」的假象。
* **三类命中统计**：``hits`` / ``misses`` / ``expired_hits`` 是 ``get`` 的
  三个互斥结果，满足 ``gets == hits + misses + expired_hits``。
  ``expired_hits`` 指「键存在但已过期」，既不并在 ``hits`` 也不并在
  ``misses``。
* **逐出与过期清理分账**：``evictions`` 只记容量 LRU 逐出；
  ``expired_removals`` 只记因过期被移除的条目（含 get 时惰性回收、
  ``sweep_expired`` 主动清理、以及 put 需要腾位时恰好淘汰到过期条目）。
  两者不共用一个计数器。

线程安全：所有状态读写都在同一把 ``threading.Lock`` 内完成。

性能读数（需求 5）
------------------
:func:`benchmark` 跑「1 万条插入 + 1 万次查询」（10000 条全新键，查询按
8:2 混合已存在/不存在键，期望命中率 0.8）。

实测记录（Windows 10 AMD64 / CPython 3.12.10 / 计数时刻 2026-11-10 11:29）：

* 插入：``0.0569 s`` 总计，``5.691 µs/op``；
* 查询：``0.0589 s`` 总计，``5.892 µs/op``；
* 命中：``hits=8000``、``misses=2000``、``expired_hits=0``，
  ``hit_rate=0.8000``（与期望 0.8000 一致）；
* 容量：``entries=10000``、``evictions=0``、``expired_removals=0``。

该读数来自 ``python tests/tool_result_cache_test.py -v``（32 项全过，退出码
0）的 ``[benchmark]`` 输出；随机器与解释器版本漂移，只作量级参考。
Linux/macOS/Termux 未实跑，同一份代码无平台分支。

多语言
------
本模块不硬编码任何语种文本：异常与统计摘要只带 i18n key 与参数，由
:func:`_t` 取词；词条未注册时回落到本文件的英文兜底串（i18n 底座既有
约定）。key 见 :data:`MESSAGE_KEYS`，词条块不写入语种文件，由集成方补录。
"""
from __future__ import annotations

import hashlib
import math
import threading
import time
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Union

__all__ = [
    "SCHEMA",
    "DEFAULT_MAX_ENTRIES",
    "DEFAULT_TTL_S",
    "MESSAGE_KEYS",
    "MISS",
    "CacheStats",
    "ToolCacheError",
    "ToolResultCache",
    "benchmark",
    "cache_key",
    "normalize_args",
]

#: 缓存口径标识（进统计快照自证，不参与幂等键）。
SCHEMA = "xlly.tool_result_cache/1"

#: 默认容量上限（条目数）。
DEFAULT_MAX_ENTRIES = 1000

#: 默认 TTL（秒）；``<= 0`` 表示不按时间过期。
DEFAULT_TTL_S = 300.0

#: 面向用户文本的 i18n key（代码只交 key，不在此处写语种文本）。
MESSAGE_KEYS = {
    "tool_name": "tool_cache.error.tool_name",
    "args_type": "tool_cache.error.args_type",
    "key_type": "tool_cache.error.key_type",
    "unsupported": "tool_cache.error.unsupported",
    "cycle": "tool_cache.error.cycle",
    "non_finite": "tool_cache.error.non_finite",
    "config": "tool_cache.error.config",
    "store_miss": "tool_cache.error.store_miss",
    "summary": "tool_cache.stats.summary",
}

#: 幂等键里工具名与参数哈希的分隔符（不可打印字符，避免与工具名撞车）。
_KEY_SEP = "\x1f"

#: 统计维度名；顺序即 ``CacheStats`` 的快照顺序。
_STAT_FIELDS = (
    "gets",
    "hits",
    "misses",
    "expired_hits",
    "puts",
    "updates",
    "evictions",
    "expired_removals",
    "invalidations",
)


def _t(key: str, fallback: str, **kw: Any) -> str:
    """i18n 取词；key 未注册时回落本文件的英文兜底串。"""
    try:
        from ..i18n import t as _translate

        text = _translate(key, **kw)
        if text != key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return fallback.format(**kw)
    except (KeyError, IndexError, ValueError):
        return fallback


class ToolCacheError(ValueError):
    """缓存参数/键构造错误（不可缓存的值、非法容量或 TTL）。"""


def _config_error(field: str, value: Any, expectation: str) -> ToolCacheError:
    """构造配置类错误；文本只走 i18n key + 参数。"""
    return ToolCacheError(_t(
        MESSAGE_KEYS["config"],
        "invalid {field}: {value!r} (expected {expectation})",
        field=field, value=value, expectation=expectation))


def _check_tool(tool: Any) -> str:
    """工具名必须是非空字符串；返回原值（不 strip，工具名按字面匹配）。"""
    if not isinstance(tool, str) or not tool.strip():
        raise ToolCacheError(_t(
            MESSAGE_KEYS["tool_name"],
            "tool name must be a non-empty string, got {type}",
            type=type(tool).__name__))
    return tool


def _check_positive_int(field: str, value: Any) -> int:
    """正整数校验（``bool`` 不算整数，避免 ``True`` 被当成 1）。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _config_error(field, value, "a positive integer")
    return int(value)


def _check_ttl(value: Any) -> float:
    """TTL 校验：有限数值；``<= 0`` 表示不按时间过期。"""
    expect = "a finite number (<= 0 means never expire)"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _config_error("ttl_s", value, expect)
    number = float(value)
    if not math.isfinite(number):
        raise _config_error("ttl_s", value, expect)
    return number


# ── 参数规范化（幂等键的基串） ──────────────────────────────────────

def _encode_scalar(value: Any, path: str) -> Optional[str]:
    """标量编码；不是标量时返回 None（交给容器/报错分支）。"""
    if value is None:
        return "nil"
    if value is True:
        return "bool:1"
    if value is False:
        return "bool:0"
    if isinstance(value, int):
        return "int:" + repr(int(value))
    if isinstance(value, float):
        number = float(value)
        if not math.isfinite(number):
            raise ToolCacheError(_t(
                MESSAGE_KEYS["non_finite"],
                "argument {path} is a non-finite float ({value!r}); "
                "it cannot produce a stable key",
                path=path, value=number))
        return "float:" + repr(number)
    if isinstance(value, str):
        return "str:%d:%s" % (len(value), value)
    return None


def _encode_map(value: Mapping, path: str, seen: set) -> str:
    """映射编码：键排序 + 键值都带类型标签。"""
    oid = id(value)
    if oid in seen:
        raise ToolCacheError(_t(
            MESSAGE_KEYS["cycle"],
            "argument {path} contains a reference cycle", path=path))
    for key in value.keys():
        if not isinstance(key, str):
            raise ToolCacheError(_t(
                MESSAGE_KEYS["key_type"],
                "argument key at {path} must be str, got {type}",
                path=path, type=type(key).__name__))
    seen.add(oid)
    try:
        parts: List[str] = []
        for key in sorted(value.keys()):
            child = "%s.%s" % (path, key)
            parts.append("%s=%s" % (
                _encode(key, child, seen),
                _encode(value[key], child, seen)))
    finally:
        seen.discard(oid)
    return "map{" + ",".join(parts) + "}"


def _encode_seq(value: Union[list, tuple], path: str, seen: set,
                tag: str) -> str:
    """序列编码；元组按 JSON 语义与列表同形（见模块 docstring）。"""
    oid = id(value)
    if oid in seen:
        raise ToolCacheError(_t(
            MESSAGE_KEYS["cycle"],
            "argument {path} contains a reference cycle", path=path))
    seen.add(oid)
    try:
        items = [_encode(item, "%s[%d]" % (path, index), seen)
                 for index, item in enumerate(value)]
    finally:
        seen.discard(oid)
    return tag + "[" + ",".join(items) + "]"


def _encode(value: Any, path: str, seen: set) -> str:
    """把 JSON 风格值编码成无歧义的规范化文本。"""
    scalar = _encode_scalar(value, path)
    if scalar is not None:
        return scalar
    if isinstance(value, Mapping):
        return _encode_map(value, path, seen)
    if isinstance(value, (list, tuple)):
        return _encode_seq(value, path, seen, "list")
    raise ToolCacheError(_t(
        MESSAGE_KEYS["unsupported"],
        "argument {path} has unsupported type {type}; "
        "only JSON-like values are cacheable",
        path=path, type=type(value).__name__))


def normalize_args(args: Any = None) -> str:
    """把工具参数归一成幂等键基串；``None`` 视作空映射。"""
    if args is None:
        args = {}
    if not isinstance(args, Mapping):
        raise ToolCacheError(_t(
            MESSAGE_KEYS["args_type"],
            "tool arguments must be a mapping, got {type}",
            type=type(args).__name__))
    return _encode_map(args, "$", set())


def cache_key(tool: Any, args: Any = None) -> str:
    """幂等键 = 工具名 + 规范化参数哈希（见模块 docstring）。"""
    name = _check_tool(tool)
    canonical = normalize_args(args)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return name + _KEY_SEP + digest


# ── 未命中哨兵 ────────────────────────────────────────────────────

class _MissSentinel:
    """``get`` 未命中时的显式返回值；单例，不使用 ``None``。"""

    __slots__ = ()

    def __repr__(self) -> str:
        return "MISS"

    def __bool__(self) -> bool:
        # 假值：允许 ``if not result`` 写法；判定请优先 ``is MISS``。
        return False


#: 未命中哨兵单例。
MISS = _MissSentinel()


# ── 统计快照 ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class CacheStats:
    """某一时刻的缓存计数快照（构造后不变，可安全跨线程传递）。

    ``get`` 三类结果互斥：``gets == hits + misses + expired_hits``。
    ``evictions``（容量逐出）与 ``expired_removals``（过期清理）分账。
    """

    gets: int = 0
    hits: int = 0
    misses: int = 0
    expired_hits: int = 0
    puts: int = 0
    updates: int = 0
    evictions: int = 0
    expired_removals: int = 0
    invalidations: int = 0
    entries: int = 0

    @property
    def hit_rate(self) -> float:
        """命中率 = ``hits / gets``；没有任何查询时返回 0.0。"""
        if self.gets <= 0:
            return 0.0
        return float(self.hits) / float(self.gets)

    def as_dict(self) -> Dict[str, Any]:
        """结构化快照（含 ``schema`` 与命中率），便于日志/诊断。"""
        data: Dict[str, Any] = {"schema": SCHEMA, "entries": self.entries}
        for name in _STAT_FIELDS:
            data[name] = getattr(self, name)
        data["hit_rate"] = self.hit_rate
        return data

    def describe(self) -> str:
        """一行人类可读摘要（走 i18n，缺词条时回落英文兜底）。"""
        return _t(
            MESSAGE_KEYS["summary"],
            "cache: {entries} entries, {gets} gets -> {hits} hits / "
            "{misses} misses / {expired} expired, hit rate {rate}%, "
            "evicted {evictions}, expired-removals {removals}, "
            "invalidated {invalidations}",
            entries=self.entries,
            gets=self.gets,
            hits=self.hits,
            misses=self.misses,
            expired=self.expired_hits,
            rate="%.1f" % (self.hit_rate * 100.0),
            evictions=self.evictions,
            removals=self.expired_removals,
            invalidations=self.invalidations)


# ── 条目 ──────────────────────────────────────────────────────────

class _Entry:
    """缓存条目：值 + 绝对过期时刻（``None`` 表示不按时间过期）。"""

    __slots__ = ("value", "expires_at")

    def __init__(self, value: Any, expires_at: Optional[float]) -> None:
        self.value = value
        self.expires_at = expires_at

    def expired(self, now: float) -> bool:
        return self.expires_at is not None and now >= self.expires_at


class ToolResultCache:
    """线程安全的工具结果缓存（LRU + TTL + 三分类统计）。

    参数
    ----
    max_entries : int
        容量上限（条目数），必须为正整数。
    ttl_s : float
        默认 TTL（秒）；``<= 0`` 表示不按时间过期。
    clock : callable or None
        零参时钟（秒）；默认 ``time.monotonic``，测试可注入假钟。
    """

    def __init__(self, max_entries: int = DEFAULT_MAX_ENTRIES,
                 ttl_s: float = DEFAULT_TTL_S,
                 clock: Optional[Callable[[], float]] = None) -> None:
        self._max_entries = _check_positive_int("max_entries", max_entries)
        self._ttl_s = _check_ttl(ttl_s)
        if clock is not None and not callable(clock):
            raise _config_error("clock", clock, "a zero-argument callable")
        self._clock = clock if clock is not None else time.monotonic
        self._lock = threading.Lock()
        self._data: "OrderedDict[str, _Entry]" = OrderedDict()
        self._counts: Dict[str, int] = {name: 0 for name in _STAT_FIELDS}

    # ── 只读属性 ──
    @property
    def max_entries(self) -> int:
        return self._max_entries

    @property
    def ttl_s(self) -> float:
        return self._ttl_s

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    # ── 写 ──
    def put(self, tool: Any, args: Any, value: Any,
            ttl_s: Optional[float] = None) -> str:
        """写入结果并返回幂等键；同键更新值并刷新 LRU 位置。

        ``value`` 不得为 :data:`MISS`（该哨兵只表示「不在缓存里」）。
        """
        if value is MISS:
            raise ToolCacheError(_t(
                MESSAGE_KEYS["store_miss"],
                "MISS is the miss sentinel and cannot be stored as a value"))
        key = cache_key(tool, args)
        ttl = self._ttl_s if ttl_s is None else _check_ttl(ttl_s)
        now = self._clock()
        expires_at = None if ttl <= 0 else now + ttl
        with self._lock:
            self._counts["puts"] += 1
            entry = self._data.get(key)
            if entry is not None:
                entry.value = value
                entry.expires_at = expires_at
                self._data.move_to_end(key)
                self._counts["updates"] += 1
                return key
            self._data[key] = _Entry(value, expires_at)
            self._make_room(now)
            return key

    def _make_room(self, now: float) -> None:
        """容量超出时从最旧一端移除；按「过期 / 容量」分因计数。"""
        while len(self._data) > self._max_entries:
            _, entry = self._data.popitem(last=False)
            if entry.expired(now):
                self._counts["expired_removals"] += 1
            else:
                self._counts["evictions"] += 1

    def invalidate(self, tool: Any, args: Any) -> bool:
        """显式删除单条；返回是否真的删到。"""
        key = cache_key(tool, args)
        with self._lock:
            if key not in self._data:
                return False
            del self._data[key]
            self._counts["invalidations"] += 1
            return True

    def clear(self) -> int:
        """清空全部条目；返回删除条数（计入 ``invalidations``）。"""
        with self._lock:
            removed = len(self._data)
            self._data.clear()
            self._counts["invalidations"] += removed
            return removed

    # ── 读 ──
    def get(self, tool: Any, args: Any) -> Any:
        """命中返回值（可能是 ``None``）；未命中或已过期返回 :data:`MISS`。"""
        key = cache_key(tool, args)
        now = self._clock()
        with self._lock:
            self._counts["gets"] += 1
            entry = self._data.get(key)
            if entry is None:
                self._counts["misses"] += 1
                return MISS
            if entry.expired(now):
                del self._data[key]
                self._counts["expired_hits"] += 1
                self._counts["expired_removals"] += 1
                return MISS
            self._data.move_to_end(key)
            self._counts["hits"] += 1
            return entry.value

    def contains(self, tool: Any, args: Any) -> bool:
        """只读探测存活条目；不记 ``get`` 统计，也不刷新 LRU 位置。

        已过期条目按「不在缓存」处理，并计入 ``expired_removals``。
        """
        key = cache_key(tool, args)
        now = self._clock()
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return False
            if entry.expired(now):
                del self._data[key]
                self._counts["expired_removals"] += 1
                return False
            return True

    def sweep_expired(self) -> int:
        """主动清理全部过期条目；返回清理条数（只记 ``expired_removals``）。"""
        now = self._clock()
        with self._lock:
            dead = [key for key, entry in self._data.items()
                    if entry.expired(now)]
            for key in dead:
                del self._data[key]
            self._counts["expired_removals"] += len(dead)
            return len(dead)

    # ── 统计 ──
    def stats(self) -> CacheStats:
        """取当前计数快照（在锁内读取，保证三类结果自洽）。"""
        with self._lock:
            data: Dict[str, int] = dict(self._counts)
            data["entries"] = len(self._data)
        return CacheStats(**data)


# ── 1 万条插入 + 1 万次查询的性能读数 ──────────────────────────────

def benchmark(n: int = 10000, max_entries: Optional[int] = None,
              ttl_s: float = 0.0) -> Dict[str, Any]:
    """跑「``n`` 条插入 + ``n`` 次查询」并返回命中率与耗时读数。

    查询按 8:2 混合已存在键与不存在键（``i % 10 < 8`` 命中），
    因此期望命中率 0.8；返回 ``expected_hit_rate`` 供对账。
    ``ttl_s`` 默认 0（不按时间过期），保证读数不受时钟影响。
    """
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise _config_error("n", n, "a positive integer")
    capacity = n * 2 if max_entries is None else _check_positive_int(
        "max_entries", max_entries)
    cache = ToolResultCache(max_entries=capacity, ttl_s=_check_ttl(ttl_s))

    started = time.perf_counter()
    for index in range(n):
        cache.put("bench_tool", {"idx": index, "phase": "insert"},
                  {"result": index})
    inserted_at = time.perf_counter()

    for index in range(n):
        if index % 10 < 8:
            cache.get("bench_tool", {"idx": index % n, "phase": "insert"})
        else:
            cache.get("bench_tool", {"idx": -1 - index, "phase": "insert"})
    queried_at = time.perf_counter()

    snapshot = cache.stats()
    insert_s = inserted_at - started
    query_s = queried_at - inserted_at
    return {
        "schema": SCHEMA,
        "n": n,
        "max_entries": capacity,
        "ttl_s": cache.ttl_s,
        "entries": snapshot.entries,
        "insert_s": insert_s,
        "insert_per_op_us": insert_s * 1e6 / float(n),
        "query_s": query_s,
        "query_per_op_us": query_s * 1e6 / float(n),
        "hits": snapshot.hits,
        "misses": snapshot.misses,
        "expired_hits": snapshot.expired_hits,
        "evictions": snapshot.evictions,
        "expired_removals": snapshot.expired_removals,
        "hit_rate": snapshot.hit_rate,
        "expected_hit_rate": 0.8,
    }
