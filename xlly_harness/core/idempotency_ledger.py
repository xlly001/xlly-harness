# -*- coding: utf-8 -*-
"""幂等台账：为「有副作用的动作」做一次且仅一次的准入控制。

定位
----
纯内存、纯标准库的**库**。调用方在真正执行动作（发消息、写文件、下单、
调外部接口）之前先 ``begin(key, now)``，按返回的 :class:`Outcome` 决定
「执行 / 等它 / 跳过 / 重试」。本模块不落盘、不联网、不读时钟、不判断
操作系统（四端同一份代码）。

三条必须承认的语义
------------------
1. **键带类型标签**。``1``、``True``、``"1"`` 在 Python 里前两者相等
   （``1 == True`` 为真），所以键编码显式带类型：

   * ``int:1`` / ``bool:1`` / ``str:1:1`` / ``float:1.0`` / ``nil``

   浮点用 ``repr``：``1.0`` 与 ``1.00`` 同键，但 ``float:1.0`` 与
   ``int:1`` 不同键。字符串带长度前缀（``str:<len>:<text>``），避免分隔
   符拼接歧义；非有限浮点、环引用、非字符串映射键**显式报错**，不做
   ``str()`` 静默降级（否则不同对象会撞同一键）。
2. **三态分开**：:class:`State` 的 ``NEVER_SEEN`` / ``IN_FLIGHT`` /
   ``COMPLETED``（外加第 5 条引入的 ``FAILED``）都是显式枚举值，
   **没有任何一种用 ``None`` 表示**。进行中的重复请求返回
   ``Outcome.IN_FLIGHT``（等它），不会「再做一次」。
3. **过期与容量分账**：``expired`` 只记 TTL 到期清理，``evicted`` 只记
   容量淘汰，``stats()`` 分别给出，不合并成一个「清理数」。

对账
----
``attempts`` 与 ``entries`` **不是一回事**，不能混用：

* ``attempts``：**累计尝试次数**——每次被准入执行（``NEW`` 或 ``RETRY``）
  计 1；重试是第二次尝试，所以会再加 1；
* ``entries``：**当前条目数**（存量，按幂等键去重）。重试不新增条目，
  所以重试后 ``entries`` 不变而 ``attempts`` 变大；
* ``completed`` / ``failed``：累计收尾次数，**只增不减**；
* ``in_flight``：当前尚未收尾的尝试数。

对账式 ``attempts == completed + in_flight + failed`` 恒成立，因为每一次
尝试恰好归属唯一的桶，且失败条目重试时 ``failed`` **不回退**——失败发生
过一次这件事必须查得出来。``ttl_s=0``、显式允许重试时的实测读数：

::

    begin   -> attempts=1 completed=0 in_flight=1 failed=0
    fail    -> attempts=1 completed=0 in_flight=0 failed=1
    begin   -> attempts=2 completed=0 in_flight=1 failed=1   # 2 == 0+1+1
    complete-> attempts=2 completed=1 in_flight=0 failed=1   # 2 == 1+0+1

反例说明：若在重试时把 ``failed`` 减 1，第三行会变成 ``2 != 0+1+0``——
等式被抹平、失败次数查不出来，本模块明确禁止这种口径。

不该成立的是「条目数对账」：``entries == completed + in_flight + failed``
在重试后为 ``1 != 2``。要看存量请用 ``entries``，要看尝试请用 ``attempts``。

同一进行中条目的重复请求**不**计入 ``attempts``（它没有被准入执行）。
条目过期 / 容量淘汰只影响 ``entries``，不影响四个累计/存量计数。

失败与重试
----------
失败**不**写成 ``COMPLETED``：状态钉成 ``FAILED``，``completed`` 不计，
``failed`` 照常记账。是否允许重试是**调用方的语义决定**，所以策略是三态
（:class:`RetryPolicy`），不是二选一：

* ``RETRY_POLICY_UNSPECIFIED``（默认，未声明）：不替调用方拍板。``begin``
  返回 ``Outcome.RETRY_UNSPECIFIED``，状态保持 ``FAILED``、计数不变，
  ``Decision.policy_reason`` 给出「策略未声明，需调用方决定」的说明；
* ``RETRY_ALLOWED``（调用方显式允许）：``begin`` 返回 ``Outcome.RETRY``，
  条目重新进入 ``IN_FLIGHT``；
* ``RETRY_DENIED``（调用方显式禁止）：``begin`` 返回
  ``Outcome.RETRY_DENIED``，状态保持 ``FAILED``、计数不变。

同一个 ``FAILED`` 条目在三种策略下得到三个**互不相同**的结论
（``RETRY_UNSPECIFIED`` / ``RETRY`` / ``RETRY_DENIED``），所以「把默认值
翻成 deny」是错的：那会把调用方的沉默当成「明确禁止」。

为什么默认是「未声明」而不是二选一
----------------------------------
默认值本身就是「调用方不需要做决定」。同构先例：``core/metrics_aggregate.py``
的 Gauge 合并在 ``policy is None`` 时抛 ``GaugeMergePolicyRequired``，理由
是「模块不读时钟，就不替调用方猜哪片是后写的」。这里更硬——一个幂等动作
失败后能否重来是语义决定，台账没有任何依据替人拍板，因此只报「未声明」，
把决定权交回去。

宽容边界：``fail()`` 在未声明策略时**仍要记账**（``failed`` 计数照常、
``attempts == completed + in_flight + failed`` 照常成立），只是不下发
「可重试 / 不可重试」的结论。

时间
----
**不读时钟**：本模块不 import ``time``。所有 ``now`` 由调用方传入且必填，
缺失或非法（``bool`` / 非数值 / NaN / Inf）抛 :class:`LedgerClockError`
——结构化错误，不是 Python 的 ``TypeError``。

不持久化
--------
内存台账。将来要落盘，由调用方接 ``core/checkpoint_store.py``；本模块
不 import 它、不写文件（测试直接扫源码断言这两点）。

与相邻模块的关系
----------------
本模块与 ``core/retry_policy.py`` **无依赖关系**：那个模块是另一条线的通用
重试策略实现，本模块的重试三态只服务于幂等裁决，不 import、不继承，也不
要求调用方先引入它——避免把同级模块变成隐式前置。

多语言
------
本模块不硬编码语种文本：异常与统计摘要只带 i18n key 与参数，由
:func:`_t` 取词；词条未注册时回落到本文件的英文兜底串。key 见
:data:`MESSAGE_KEYS`，词条块由集成方补录（10 语种，占位符跨语种一致）。

线程安全：所有状态读写都在同一把 ``threading.Lock`` 内完成。
"""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Union

__all__ = [
    "SCHEMA",
    "DEFAULT_MAX_ENTRIES",
    "DEFAULT_TTL_S",
    "RETRY_POLICY_UNSPECIFIED",
    "RETRY_ALLOWED",
    "RETRY_DENIED",
    "MESSAGE_KEYS",
    "State",
    "Outcome",
    "RetryPolicy",
    "Decision",
    "LedgerStats",
    "IdempotencyLedgerError",
    "LedgerClockError",
    "LedgerKeyError",
    "LedgerStateError",
    "LedgerCapacityError",
    "IdempotencyLedger",
    "encode_key",
]

#: 台账口径标识（进统计快照自证，不参与幂等键）。
SCHEMA = "xlly.idempotency_ledger/1"

#: 默认容量上限（条目数）。
DEFAULT_MAX_ENTRIES = 1024

#: 默认 TTL（秒）；``<= 0`` 表示不按时间过期。TTL 从「动作收尾」时刻起算。
DEFAULT_TTL_S = 3600.0

#: 面向用户文本的 i18n key（代码只交 key，不在此处写语种文本）。
MESSAGE_KEYS = {
    "now": "ledger.error.now",
    "config": "ledger.error.config",
    "unsupported": "ledger.error.unsupported",
    "key_type": "ledger.error.key_type",
    "cycle": "ledger.error.cycle",
    "non_finite": "ledger.error.non_finite",
    "state": "ledger.error.state",
    "capacity": "ledger.error.capacity",
    "retry_unspecified": "ledger.reason.retry_unspecified",
    "retry_denied": "ledger.reason.retry_denied",
    "retry_allowed": "ledger.reason.retry_allowed",
    "summary": "ledger.stats.summary",
}

#: 计数维度名；顺序即 ``LedgerStats`` 的快照顺序。
_COUNT_FIELDS = ("attempts", "completed", "failed", "expired", "evicted")

#: 「调用方没有传 now」的哨兵；与 ``None`` 区分（``None`` 也是非法 now）。
_NOW_MISSING = object()


def _t(msg_key: str, fallback: str, **kw: Any) -> str:
    """i18n 取词；key 未注册时回落本文件的英文兜底串。

    第一个形参刻意叫 ``msg_key``：本项目两次踩过「形参叫 ``key`` + 词条里
    有 ``{key}`` 占位符」导致 ``got multiple values for argument 'key'``。
    """
    try:
        from ..i18n import t as _translate

        text = _translate(msg_key, **kw)
        if text != msg_key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return fallback.format(**kw)
    except (KeyError, IndexError, ValueError):
        return fallback


# ── 异常 ──────────────────────────────────────────────────────────

class IdempotencyLedgerError(ValueError):
    """台账错误基类（非法键值 / 非法时间 / 非法状态迁移 / 容量满）。"""


class LedgerClockError(IdempotencyLedgerError):
    """``now`` 缺失或非法；本模块永不自己读时钟。"""


class LedgerKeyError(IdempotencyLedgerError):
    """幂等键无法编码成稳定文本。"""


class LedgerStateError(IdempotencyLedgerError):
    """状态迁移不合法（如对未在飞行的条目调用 ``complete``）。"""


class LedgerCapacityError(IdempotencyLedgerError):
    """容量已满且没有可淘汰的收尾条目（全是在飞行动作，只能等）。"""


def _config_error(field: str, value: Any, expectation: str) -> IdempotencyLedgerError:
    """构造配置类错误；文本只走 i18n key + 参数。"""
    return IdempotencyLedgerError(_t(
        MESSAGE_KEYS["config"],
        "invalid {field}: {value} (expected {expectation})",
        field=field, value=value, expectation=expectation))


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


def _check_now(now: Any) -> float:
    """``now`` 必填校验；不做「取当前时间」兜底（本模块不读时钟）。"""
    if now is _NOW_MISSING:
        raise LedgerClockError(_t(
            MESSAGE_KEYS["now"],
            "now is required: this ledger never reads the clock; "
            "pass the caller timestamp (got {value})",
            value="<missing>"))
    expect = "a finite number"
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        raise _config_error("now", now, expect)
    number = float(now)
    if not math.isfinite(number):
        raise _config_error("now", now, expect)
    return number


# ── 幂等键编码 ────────────────────────────────────────────────────

def _encode_scalar(value: Any) -> Optional[str]:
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
            raise LedgerKeyError(_t(
                MESSAGE_KEYS["non_finite"],
                "key value is a non-finite float ({value}); "
                "it cannot produce a stable key",
                value=number))
        return "float:" + repr(number)
    if isinstance(value, str):
        return "str:%d:%s" % (len(value), value)
    return None


def _encode_map(value: Mapping, path: str, seen: set) -> str:
    """映射编码：键排序 + 键值都带类型标签。"""
    oid = id(value)
    if oid in seen:
        raise LedgerKeyError(_t(
            MESSAGE_KEYS["cycle"],
            "key value at {path} contains a reference cycle", path=path))
    for name in value.keys():
        if not isinstance(name, str):
            raise LedgerKeyError(_t(
                MESSAGE_KEYS["key_type"],
                "key field at {path} must be str, got {type}",
                path=path, type=type(name).__name__))
    seen.add(oid)
    try:
        parts: List[str] = []
        for name in sorted(value.keys()):
            child = "%s.%s" % (path, name)
            parts.append("%s=%s" % (
                _encode(name, child, seen),
                _encode(value[name], child, seen)))
    finally:
        seen.discard(oid)
    return "map{" + ",".join(parts) + "}"


def _encode_seq(value: Union[list, tuple], path: str, seen: set) -> str:
    """序列编码；元组按 JSON 语义与列表同形。"""
    oid = id(value)
    if oid in seen:
        raise LedgerKeyError(_t(
            MESSAGE_KEYS["cycle"],
            "key value at {path} contains a reference cycle", path=path))
    seen.add(oid)
    try:
        items = [_encode(item, "%s[%d]" % (path, index), seen)
                 for index, item in enumerate(value)]
    finally:
        seen.discard(oid)
    return "list[" + ",".join(items) + "]"


def _encode(value: Any, path: str, seen: set) -> str:
    """把 JSON 风格值编码成无歧义的规范化文本。"""
    scalar = _encode_scalar(value)
    if scalar is not None:
        return scalar
    if isinstance(value, Mapping):
        return _encode_map(value, path, seen)
    if isinstance(value, (list, tuple)):
        return _encode_seq(value, path, seen)
    raise LedgerKeyError(_t(
        MESSAGE_KEYS["unsupported"],
        "key value at {path} has unsupported type {type}",
        path=path, type=type(value).__name__))


def encode_key(value: Any) -> str:
    """把幂等键（标量或 JSON 风格结构）编码成带类型标签的文本。"""
    return _encode(value, "$", set())


# ── 枚举 ──────────────────────────────────────────────────────────

class State(str, Enum):
    """条目的四种状态；``NEVER_SEEN`` 是显式值，不用 ``None`` 兼任。"""

    NEVER_SEEN = "never_seen"
    IN_FLIGHT = "in_flight"
    COMPLETED = "completed"
    FAILED = "failed"


class Outcome(str, Enum):
    """``begin`` 的准入结论；调用方按它决定执行 / 等 / 跳过 / 重试。"""

    NEW = "new"
    IN_FLIGHT = "in_flight"
    COMPLETED = "completed"
    RETRY = "retry"
    RETRY_UNSPECIFIED = "retry_unspecified"
    RETRY_DENIED = "retry_denied"


class RetryPolicy(str, Enum):
    """失败条目的重试策略（三态）；必须由调用方显式声明。"""

    UNSPECIFIED = "unspecified"
    ALLOWED = "allowed"
    DENIED = "denied"


#: 三态策略常量：构造参数与断言直接引用，避免手写字符串漂移。
RETRY_POLICY_UNSPECIFIED = RetryPolicy.UNSPECIFIED
RETRY_ALLOWED = RetryPolicy.ALLOWED
RETRY_DENIED = RetryPolicy.DENIED

#: 字符串输入同义词；``unspecified`` 是唯一的「未声明」。
_RETRY_ALIASES = {
    "unspecified": RetryPolicy.UNSPECIFIED,
    "allow": RetryPolicy.ALLOWED,
    "allowed": RetryPolicy.ALLOWED,
    "deny": RetryPolicy.DENIED,
    "denied": RetryPolicy.DENIED,
}


def _check_retry_policy(value: Any) -> RetryPolicy:
    """接受 ``RetryPolicy`` 或大小写不敏感字符串。"""
    if isinstance(value, RetryPolicy):
        return value
    if isinstance(value, str):
        member = _RETRY_ALIASES.get(value.strip().lower())
        if member is not None:
            return member
    raise _config_error(
        "retry_policy", value, "'unspecified', 'allow' or 'deny'")


# ── 准入结论 ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class Decision:
    """一次 ``begin`` 的冻结结论。

    ``state`` 是**调用前一刻**台账里的状态（``NEW`` 时为 ``NEVER_SEEN``，
    ``RETRY`` / ``RETRY_UNSPECIFIED`` / ``RETRY_DENIED`` 时为 ``FAILED``）。

    ``policy`` 是台账当前的重试策略三态；``policy_reason`` 是结论的说明
    （未声明 / 拒绝 / 允许各有独立文案）。``reason`` 仍只装失败原因。
    """

    key: str
    outcome: Outcome
    state: State
    expires_at: Optional[float] = None
    reason: Optional[str] = None
    policy: RetryPolicy = RetryPolicy.UNSPECIFIED
    policy_reason: Optional[str] = None

    @property
    def should_execute(self) -> bool:
        """``NEW`` / ``RETRY`` 才允许真正执行动作。"""
        return self.outcome in (Outcome.NEW, Outcome.RETRY)

    @property
    def must_wait(self) -> bool:
        """``IN_FLIGHT``：同一动作正在跑，只能等它。"""
        return self.outcome is Outcome.IN_FLIGHT

    @property
    def needs_retry_decision(self) -> bool:
        """``RETRY_UNSPECIFIED``：策略未声明，调用方必须先做决定。"""
        return self.outcome is Outcome.RETRY_UNSPECIFIED


# ── 统计快照 ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class LedgerStats:
    """某一时刻的台账计数快照（构造后不变，可安全跨线程传递）。

    字段口径（**不能混用**）：

    * ``attempts``：累计尝试次数（每次准入执行计 1，重试再加 1）；
    * ``completed`` / ``failed``：累计收尾次数，只增不减；
    * ``in_flight``：当前尚未收尾的尝试数（存量）；
    * ``expired`` / ``evicted``：TTL 清理与容量淘汰，各自独立分账；
    * ``entries``：当前条目数（按幂等键去重，与 ``attempts`` 不同）。

    对账：``attempts == completed + in_flight + failed`` 已验证
    （:attr:`balanced`）；``entries == completed + in_flight + failed``
    在有重试时**不**成立，不要拿它当对账式。
    """

    attempts: int = 0
    completed: int = 0
    failed: int = 0
    in_flight: int = 0
    expired: int = 0
    evicted: int = 0
    entries: int = 0

    @property
    def balanced(self) -> bool:
        """准入对账是否平衡（不平衡即实现缺陷）。"""
        return self.attempts == self.completed + self.in_flight + self.failed

    def as_dict(self) -> Dict[str, Any]:
        """结构化快照（含 ``schema`` 与对账结果），便于日志/诊断。"""
        data: Dict[str, Any] = {"schema": SCHEMA, "entries": self.entries}
        for name in _COUNT_FIELDS:
            data[name] = getattr(self, name)
        data["in_flight"] = self.in_flight
        data["balanced"] = self.balanced
        return data

    def describe(self) -> str:
        """一行人类可读摘要（走 i18n，缺词条时回落英文兜底）。"""
        return _t(
            MESSAGE_KEYS["summary"],
            "ledger: {entries} entries, attempts {attempts} = completed "
            "{completed} + in-flight {in_flight} + failed {failed} "
            "(balanced={balanced}), expired {expired}, evicted {evicted}",
            entries=self.entries,
            attempts=self.attempts,
            completed=self.completed,
            in_flight=self.in_flight,
            failed=self.failed,
            balanced=self.balanced,
            expired=self.expired,
            evicted=self.evicted)


# ── 条目 ──────────────────────────────────────────────────────────

class _Entry:
    """台账条目：状态 + 收尾过期时刻（``None`` 表示不过期）。"""

    __slots__ = ("state", "expires_at", "reason")

    def __init__(self, state: State, expires_at: Optional[float] = None,
                 reason: Optional[str] = None) -> None:
        self.state = state
        self.expires_at = expires_at
        self.reason = reason

    def expired(self, now: float) -> bool:
        return self.expires_at is not None and now >= self.expires_at


# ── 台账 ──────────────────────────────────────────────────────────

class IdempotencyLedger:
    """线程安全的内存幂等台账（三态 + TTL + 容量 + 重试策略）。

    参数
    ----
    max_entries : int
        容量上限（条目数），必须为正整数。
    ttl_s : float
        默认 TTL（秒），从动作收尾（``complete`` / ``fail``）时刻起算；
        ``<= 0`` 表示不按时间过期。在飞行动作永不过期。
    retry_policy : RetryPolicy or str
        ``unspecified``（默认）/ ``allow`` / ``deny``。默认「未声明」——模块
        不替调用方决定失败的动作能否重来；未声明时 ``begin`` 返回
        ``Outcome.RETRY_UNSPECIFIED``，与 ``deny`` 的结论不同。
    """

    def __init__(self, max_entries: int = DEFAULT_MAX_ENTRIES,
                 ttl_s: float = DEFAULT_TTL_S,
                 retry_policy: Any = RETRY_POLICY_UNSPECIFIED) -> None:
        self._max_entries = _check_positive_int("max_entries", max_entries)
        self._ttl_s = _check_ttl(ttl_s)
        self._retry = _check_retry_policy(retry_policy)
        self._lock = threading.Lock()
        self._data: "OrderedDict[str, _Entry]" = OrderedDict()
        self._counts: Dict[str, int] = {name: 0 for name in _COUNT_FIELDS}

    # ── 只读属性 ──
    @property
    def max_entries(self) -> int:
        return self._max_entries

    @property
    def ttl_s(self) -> float:
        return self._ttl_s

    @property
    def retry_policy(self) -> RetryPolicy:
        return self._retry

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    # ── 准入 ──
    def begin(self, key: Any, now: Any = _NOW_MISSING) -> Decision:
        """请求执行一次动作，返回准入结论（不执行动作本身）。"""
        stamp = _check_now(now)
        name = encode_key(key)
        with self._lock:
            self._expire_locked(stamp)
            entry = self._data.get(name)
            if entry is None:
                self._ensure_room_locked()
                self._data[name] = _Entry(State.IN_FLIGHT)
                self._counts["attempts"] += 1
                return Decision(name, Outcome.NEW, State.NEVER_SEEN, None,
                                None, self._retry)
            if entry.state is State.IN_FLIGHT:
                return Decision(name, Outcome.IN_FLIGHT, State.IN_FLIGHT, None,
                                None, self._retry)
            if entry.state is State.COMPLETED:
                return Decision(name, Outcome.COMPLETED, State.COMPLETED,
                                entry.expires_at, entry.reason, self._retry)
            # 到这里只剩 FAILED：三态策略给出三个互不相同的结论。
            if self._retry is RetryPolicy.UNSPECIFIED:
                return Decision(
                    name, Outcome.RETRY_UNSPECIFIED, State.FAILED,
                    entry.expires_at, entry.reason, self._retry,
                    _t(MESSAGE_KEYS["retry_unspecified"],
                       "retry policy unspecified: the caller must decide "
                       "whether a failed action may be retried"))
            if self._retry is RetryPolicy.DENIED:
                return Decision(
                    name, Outcome.RETRY_DENIED, State.FAILED,
                    entry.expires_at, entry.reason, self._retry,
                    _t(MESSAGE_KEYS["retry_denied"],
                       "retry denied by the ledger's explicit deny policy"))
            entry.state = State.IN_FLIGHT
            entry.expires_at = None
            entry.reason = None
            self._counts["attempts"] += 1
            self._data.move_to_end(name)
            return Decision(
                name, Outcome.RETRY, State.FAILED, None, None, self._retry,
                _t(MESSAGE_KEYS["retry_allowed"],
                   "retry allowed by the ledger's explicit allow policy"))

    def complete(self, key: Any, now: Any = _NOW_MISSING,
                 ttl_s: Optional[float] = None) -> Optional[float]:
        """把在飞行动作标记为完成；返回该条目的过期时刻（不过期则 None）。"""
        stamp = _check_now(now)
        name = encode_key(key)
        ttl = self._ttl_s if ttl_s is None else _check_ttl(ttl_s)
        with self._lock:
            entry = self._data.get(name)
            self._require_in_flight(name, entry, "complete")
            entry.state = State.COMPLETED
            entry.reason = None
            entry.expires_at = None if ttl <= 0 else stamp + ttl
            self._counts["completed"] += 1
            self._data.move_to_end(name)
            return entry.expires_at

    def fail(self, key: Any, now: Any = _NOW_MISSING, reason: Any = None,
             ttl_s: Optional[float] = None) -> Optional[float]:
        """把在飞行动作标记为失败（**不是**完成）；返回过期时刻。"""
        stamp = _check_now(now)
        if reason is not None and not isinstance(reason, str):
            raise _config_error("reason", reason, "None or str")
        name = encode_key(key)
        ttl = self._ttl_s if ttl_s is None else _check_ttl(ttl_s)
        with self._lock:
            entry = self._data.get(name)
            self._require_in_flight(name, entry, "fail")
            entry.state = State.FAILED
            entry.reason = reason
            entry.expires_at = None if ttl <= 0 else stamp + ttl
            self._counts["failed"] += 1
            self._data.move_to_end(name)
            return entry.expires_at

    # ── 查询 ──
    def lookup(self, key: Any, now: Any = _NOW_MISSING) -> State:
        """只读查询状态；从未见过返回 :attr:`State.NEVER_SEEN`（不返回 None）。"""
        stamp = _check_now(now)
        name = encode_key(key)
        with self._lock:
            entry = self._data.get(name)
            if entry is None:
                return State.NEVER_SEEN
            if entry.expired(stamp):
                del self._data[name]
                self._counts["expired"] += 1
                return State.NEVER_SEEN
            return entry.state

    def expire(self, now: Any = _NOW_MISSING) -> int:
        """主动清理全部过期条目；返回清理条数（只记 ``expired``）。"""
        stamp = _check_now(now)
        with self._lock:
            return self._expire_locked(stamp)

    def stats(self) -> LedgerStats:
        """取当前计数快照（在锁内读取，保证对账自洽）。"""
        with self._lock:
            counts = dict(self._counts)
            in_flight = sum(1 for entry in self._data.values()
                            if entry.state is State.IN_FLIGHT)
            entries = len(self._data)
        return LedgerStats(
            attempts=counts["attempts"],
            completed=counts["completed"],
            failed=counts["failed"],
            in_flight=in_flight,
            expired=counts["expired"],
            evicted=counts["evicted"],
            entries=entries)

    # ── 内部（调用方须持锁） ──
    def _require_in_flight(self, name: str, entry: Optional[_Entry],
                           action: str) -> None:
        """``complete`` / ``fail`` 的合法前置条件：条目存在且正在飞行。

        条目不存在时按 :attr:`State.NEVER_SEEN` 报，保证 ``{state}`` 占位符
        两个分支都拿得到值（词条只需一套文案）。
        """
        if entry is not None and entry.state is State.IN_FLIGHT:
            return
        state = State.NEVER_SEEN if entry is None else entry.state
        raise LedgerStateError(_t(
            MESSAGE_KEYS["state"],
            "cannot {action} key {key}: current state is {state}, "
            "expected in_flight",
            action=action, key=name, state=state.value))

    def _expire_locked(self, now: float) -> int:
        """清理过期条目；只动已收尾（完成/失败）的条目。"""
        dead = [name for name, entry in self._data.items()
                if entry.state is not State.IN_FLIGHT and entry.expired(now)]
        for name in dead:
            del self._data[name]
        self._counts["expired"] += len(dead)
        return len(dead)

    def _ensure_room_locked(self) -> None:
        """容量满时淘汰最旧的收尾条目；全是在飞行条目则显式报错。"""
        while len(self._data) >= self._max_entries:
            victim = None
            for name, entry in self._data.items():
                if entry.state is not State.IN_FLIGHT:
                    victim = name
                    break
            if victim is None:
                raise LedgerCapacityError(_t(
                    MESSAGE_KEYS["capacity"],
                    "capacity {capacity} is full with {in_flight} in-flight "
                    "actions; wait for them to finish",
                    capacity=self._max_entries, in_flight=len(self._data)))
            del self._data[victim]
            self._counts["evicted"] += 1
