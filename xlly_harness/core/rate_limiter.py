# -*- coding: utf-8 -*-
"""单位时间速率限制：令牌桶 + 固定窗口计数（三态判定，时间由调用方注入）。

为什么需要 / 与 ``resource_quota`` 的分工
------------------------------------------
``core/resource_quota.py`` 管的是**批内累计上限**：一个会话在某个时间窗里
总共能发起多少次调用、同时在途多少个、单次能跑多久。它回答的是「这批活
干完之前还能不能再加一个」，额度用光就以会话为单位整体停机。

本模块管的是**单位时间速率**：每秒允许多少个请求、允许多大的突发。
它回答的是「现在这一秒能不能发」「不能发的话最早什么时候能发」。两者
是**正交**关系，不能互相替代：

* quota 的 rate 轴是「窗口内总次数」（如 60 秒内最多 100 次），粒度粗、
  按会话记账、用完即停；本模块是「每秒 N 个」的连续速率，带独立突发容量
  与精确到秒的重试时刻，粒度细、不绑定会话。
* 一次调用可以同时通过本模块（当前速率允许）与 quota（批内额度未满）；
  任一拒绝都必须尊重。**不要**用本模块实现「批内累计不超过 K 次」，也
  **不要**用 quota 实现「每秒 2 个」——后者只能退化成整窗突刺。

三态判定（不是裸 bool）
-----------------------
``acquire(now, n=1)`` 只返回以下三态之一，调用方据此决定「发 / 等 / 换路」：

====================  =====================================================
``granted``           现在放行；``remaining`` 是放行后的剩余额度。
``deferred``          请求合法，但当前额度不够；``until_ts`` 是**绝对时刻**，
                      从该时刻起可以放行（调用方可以挂起等待或稍后重试）。
``rejected``          当前配置/参数下不可能放行，或时间不可信；附
                      ``retry_after_s``（秒，float）说明「还要等多久」。
====================  =====================================================

为什么不用裸 bool：调用方不仅要知道「不行」，还要知道「等多久」「等到
什么时候」「是参数错了还是额度不够」。把这些信息编码进返回值，调用方
不需要 ``try/except``，也不需要自己重算窗口边界。

``rejected`` 的 ``retry_after_s`` 语义（不是所有拒绝都能靠等解决）：

* ``clock_regression``：等待 ``last_ts - now``，时钟追上后即可重试；
* ``n_non_positive`` / ``now_invalid``：``0.0``，修正参数后立即重试；
* ``rate_zero`` / ``rate_negative`` / ``capacity_negative`` /
  ``capacity_zero`` / ``n_exceeds_capacity``：``float("inf")``，等多久都没用。
  注意 ``inf`` 是合法 float，但不是标准 JSON 数值；若直接 ``json.dumps``
  会输出 ``Infinity``（非标准），落盘/跨语言传输前请先换成 ``null`` 或
  字符串 ``"inf"``。

时间注入与可重放
----------------
所有时间都由调用方通过 ``now`` 传入，**模块内不 import ``time``**，也不调用
``time.monotonic()`` / ``time.time()``。这样做有两个直接收益：

1. 判定可重放：同一组 ``(now, n)`` 序列作用在两个全新实例上，逐字段结果
   完全相同（测试有专门断言），线上事故可以按日志重演；
2. 测试不睡觉：不需要 ``sleep`` 等真实时间，也不受 CI 机器负载影响。

``now`` 的单位是秒，起点任意（``monotonic`` 或 wall clock 均可），但同一个
实例必须始终使用同一条时间轴。``now`` 接受 ``int`` / ``float`` /
``Decimal`` / ``Fraction``；``float`` 按其最短十进制表示转成精确有理数，
避免二进制误差进入判定。

速率、容量与突发
----------------
速率 ``rate_per_s`` 支持整数与小数：``2/s`` 与 ``0.5/s`` 都是合法配置，
``Fraction(1, 3)`` 这类精确分数也接受。容量 ``capacity`` 与速率**分离**：
``TokenBucket(rate_per_s=2, capacity=10)`` 表示「每秒补 2 个、最多攒 10 个」，
允许一次性突发 10 个；容量为 1 时则退化为严格串行放行。

为什么计数用 int，而不用 float 累加
-----------------------------------
容量、``n``、``remaining``、``requested`` 全部是 ``int``，比较也在整数轴
上完成。令牌的「小数余额」用 :class:`fractions.Fraction` 精确累计，攒够
一个整数才进桶，**从不拿 float 做计数比较**。原因不是洁癖：

>>> 0.1 + 0.2 != 0.3
True
>>> 0.29 * 100
28.999999999999996

若用 float 累加令牌，``0.29/s`` 跑 100 秒会得到 28.999999999999996，
``floor`` 后只补 28 个令牌，调用方会莫名少一个额度；而这一个额度在
日志里通常表现为「偶发拒绝」，极难复现。``Fraction`` 把 ``0.29`` 读成
``29/100``，结果恰好是 29，判定与配置的十进制语义一致。

固定窗口的已知偏差（必须明说）
------------------------------
:class:`FixedWindowCounter` 把时间切成 ``[k*W, (k+1)*W)`` 的固定窗口，
窗口内计数、到点清零。它**不是滑动窗口**，已知偏差是「窗口边界双倍
突发」：容量为 C 时，在窗口末尾用掉 C 个、紧接着在新窗口开头再用掉 C 个，
极短时间内会放行 2C 个。这不是 bug，而是固定窗口的定义决定的；需要平滑
速率时请用 :class:`TokenBucket`。本模块不会把固定窗口伪装成滑动窗口。

结构化拒绝码（全部走返回值，不抛裸异常）
----------------------------------------
==========================  ============  ==============================
code                        state         retry_after_s
==========================  ============  ==============================
``ok``                      granted       ``None``
``insufficient_tokens``     deferred      等待秒数（见 ``until_ts``）
``window_exhausted``        deferred      到下一窗口的秒数
``rate_zero``               rejected      ``inf``
``rate_negative``           rejected      ``inf``
``capacity_negative``       rejected      ``inf``
``capacity_zero``           rejected      ``inf``
``n_exceeds_capacity``      rejected      ``inf``
``n_non_positive``          rejected      ``0.0``
``clock_regression``        rejected      ``last_ts - now``
``now_invalid``             rejected      ``0.0``
==========================  ============  ==============================

负容量与负速率允许被构造出来，原因不是纵容错误配置，而是为了让
``acquire`` 能返回**可机读的拒绝码**而不是在构造处抛异常；真正的类型
错误（布尔、字符串、NaN、无穷、非整数容量）仍抛
:class:`RateLimitConfigError`，属于调用方编程错误，不进入判定路径。

线程安全
--------
每个实例内部用一把 ``threading.Lock`` 串行化「读时间 → 补令牌/换窗口 →
扣额度」的整个判定，多线程并发 ``acquire`` 不会超发。判定过程无 I/O、
无全局状态，锁内只做算术。

多语言
------
本模块不产出自然语言：``Decision.message_key`` 与 ``message_params`` 交给
渲染层调用 ``t()``。文件末尾的 :data:`I18N_ENTRIES` 是待并入
``xlly_harness/i18n.py`` 与 ``i18n_data/*.py`` 的词条块（本批不改任何
i18n 文件），十语种齐全且占位符跨语种一致。
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Any, Dict, Mapping, Optional

# ── 三态 ────────────────────────────────────────────────────────
STATE_GRANTED = "granted"
STATE_DEFERRED = "deferred"
STATE_REJECTED = "rejected"
STATES = (STATE_GRANTED, STATE_DEFERRED, STATE_REJECTED)

# ── 稳定机器码（直接进 Decision.reason）────────────────────────
REASON_OK = "ok"
REASON_INSUFFICIENT_TOKENS = "insufficient_tokens"
REASON_WINDOW_EXHAUSTED = "window_exhausted"
REASON_RATE_ZERO = "rate_zero"
REASON_RATE_NEGATIVE = "rate_negative"
REASON_CAPACITY_NEGATIVE = "capacity_negative"
REASON_CAPACITY_ZERO = "capacity_zero"
REASON_N_EXCEEDS_CAPACITY = "n_exceeds_capacity"
REASON_N_NON_POSITIVE = "n_non_positive"
REASON_CLOCK_REGRESSION = "clock_regression"
REASON_NOW_INVALID = "now_invalid"

REASON_CODES = (
    REASON_OK,
    REASON_INSUFFICIENT_TOKENS,
    REASON_WINDOW_EXHAUSTED,
    REASON_RATE_ZERO,
    REASON_RATE_NEGATIVE,
    REASON_CAPACITY_NEGATIVE,
    REASON_CAPACITY_ZERO,
    REASON_N_EXCEEDS_CAPACITY,
    REASON_N_NON_POSITIVE,
    REASON_CLOCK_REGRESSION,
    REASON_NOW_INVALID,
)

# ── 限流器种类（进 Decision.kind，便于日志区分）────────────────
KIND_TOKEN_BUCKET = "token_bucket"
KIND_FIXED_WINDOW = "fixed_window"
KINDS = (KIND_TOKEN_BUCKET, KIND_FIXED_WINDOW)

_MESSAGE_KEYS = {
    REASON_OK: "core.rate_limiter.reason.ok",
    REASON_INSUFFICIENT_TOKENS: "core.rate_limiter.reason.insufficient_tokens",
    REASON_WINDOW_EXHAUSTED: "core.rate_limiter.reason.window_exhausted",
    REASON_RATE_ZERO: "core.rate_limiter.reason.rate_zero",
    REASON_RATE_NEGATIVE: "core.rate_limiter.reason.rate_negative",
    REASON_CAPACITY_NEGATIVE: "core.rate_limiter.reason.capacity_negative",
    REASON_CAPACITY_ZERO: "core.rate_limiter.reason.capacity_zero",
    REASON_N_EXCEEDS_CAPACITY: "core.rate_limiter.reason.n_exceeds_capacity",
    REASON_N_NON_POSITIVE: "core.rate_limiter.reason.n_non_positive",
    REASON_CLOCK_REGRESSION: "core.rate_limiter.reason.clock_regression",
    REASON_NOW_INVALID: "core.rate_limiter.reason.now_invalid",
}

__all__ = [
    "STATE_GRANTED",
    "STATE_DEFERRED",
    "STATE_REJECTED",
    "STATES",
    "REASON_OK",
    "REASON_INSUFFICIENT_TOKENS",
    "REASON_WINDOW_EXHAUSTED",
    "REASON_RATE_ZERO",
    "REASON_RATE_NEGATIVE",
    "REASON_CAPACITY_NEGATIVE",
    "REASON_CAPACITY_ZERO",
    "REASON_N_EXCEEDS_CAPACITY",
    "REASON_N_NON_POSITIVE",
    "REASON_CLOCK_REGRESSION",
    "REASON_NOW_INVALID",
    "REASON_CODES",
    "KIND_TOKEN_BUCKET",
    "KIND_FIXED_WINDOW",
    "KINDS",
    "RateLimitConfigError",
    "Decision",
    "TokenBucket",
    "FixedWindowCounter",
    "I18N_ENTRIES",
]


class RateLimitConfigError(ValueError):
    """类型级配置错误（布尔/字符串/NaN/无穷/非整数容量），与额度不足无关。"""


# ── 入参归一：只在边界做，内部一律用精确有理数 ─────────────────
def _as_number(value: Any, name: str) -> Fraction:
    """把数字归一为 :class:`Fraction`；浮点按最短十进制表示解释。

    负值**不在这里拒绝**：负速率/负容量要留给 ``acquire`` 返回结构化
    拒绝码，而不是在构造处抛异常。类型错误（布尔、字符串、NaN、∞）
    一律抛 :class:`RateLimitConfigError`，因为它们无法参与任何判定。
    """
    if isinstance(value, bool):
        raise RateLimitConfigError("%s 不接受布尔值：%r" % (name, value))
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise RateLimitConfigError("%s 必须是有限数，得到 %r" % (name, value))
        return Fraction(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise RateLimitConfigError("%s 必须是有限数，得到 %r" % (name, value))
        # repr 是最短往返表示：0.29 -> "0.29" -> 29/100，避免二进制噪声。
        return Fraction(repr(value))
    raise RateLimitConfigError("%s 必须是数字，得到 %s"
                               % (name, type(value).__name__))


def _as_int_axis(value: Any, name: str) -> int:
    """整数轴归一：接受 int 与整值浮点（``2.0``），拒绝小数与布尔。

    小数容量（如 ``1.5``）属于「写法一个、行为另一个」的边界歧义：按
    floor 会少放一个、按 ceil 会多放一个，因此直接判为配置错误。
    """
    if isinstance(value, bool):
        raise RateLimitConfigError("%s 不接受布尔值：%r" % (name, value))
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise RateLimitConfigError(
                "%s 必须是整数（如 1 或 2.0），得到 %r" % (name, value))
        return int(value)
    if isinstance(value, Decimal):
        if not value.is_finite() or value != value.to_integral_value():
            raise RateLimitConfigError(
                "%s 必须是整数（如 1 或 2.0），得到 %r" % (name, value))
        return int(value)
    raise RateLimitConfigError("%s 必须是整数，得到 %s"
                               % (name, type(value).__name__))


def _as_instant(value: Any) -> Fraction:
    """时间点归一：与数字同规则，但单独命名以便错误信息指向 ``now``。"""
    return _as_number(value, "now")


def _as_window(value: Any) -> Fraction:
    """窗口长度归一：必须是有限正数（零/负窗口无法定义窗口序号）。"""
    number = _as_number(value, "window_s")
    if number <= 0:
        raise RateLimitConfigError("window_s 必须 > 0，得到 %r" % (value,))
    return number


@dataclass(frozen=True)
class Decision:
    """一次判定的结构化结论（三态 + 机器码 + 等待提示）。

    必读字段：

    * ``state``：``granted`` / ``deferred`` / ``rejected``；
    * ``reason``：稳定机器码，回答「为什么」；
    * ``requested`` / ``remaining`` / ``capacity``：整数轴上的请求量、放行后
      剩余额度、容量；
    * ``retry_after_s``：还要等多少秒（``deferred`` 与 ``rejected`` 都有，
      ``granted`` 为 ``None``；不可能放行时为 ``inf``）；
    * ``until_ts``：``deferred`` 的绝对放行时刻（其余为 ``None``）；
    * ``message_key`` / ``message_params``：交给渲染层走 i18n。

    ``now`` 是本次判定使用的时间点（``now_invalid`` 时为 ``None``），
    便于日志重放时对齐。
    """

    state: str
    reason: str
    kind: str
    now: Optional[float]
    requested: int
    remaining: int
    capacity: int
    retry_after_s: Optional[float] = None
    until_ts: Optional[float] = None
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)

    @property
    def granted(self) -> bool:
        return self.state == STATE_GRANTED

    @property
    def deferred(self) -> bool:
        return self.state == STATE_DEFERRED

    @property
    def rejected(self) -> bool:
        return self.state == STATE_REJECTED

    @property
    def message(self) -> str:
        """渲染层取词；词条未并入 i18n 前回落 key（底座既有约定）。"""
        if not self.message_key:
            return ""
        try:
            from ..i18n import t

            return t(self.message_key, **dict(self.message_params))
        except Exception:
            return self.message_key

    def to_dict(self) -> Dict[str, Any]:
        """日志/事件用的扁平表示（新对象，字段可逐项比较）。"""
        return {
            "state": self.state,
            "reason": self.reason,
            "kind": self.kind,
            "now": self.now,
            "requested": self.requested,
            "remaining": self.remaining,
            "capacity": self.capacity,
            "retry_after_s": self.retry_after_s,
            "until_ts": self.until_ts,
            "message_key": self.message_key,
            "message_params": dict(self.message_params),
        }


def _mk(state: str, reason: str, kind: str, now_f: Optional[Fraction],
        requested: int, remaining: int, capacity: int,
        retry_after: Any = None,
        until: Any = None,
        params: Optional[Mapping[str, Any]] = None) -> Decision:
    """统一构造 Decision，避免各分支漏字段。"""
    return Decision(
        state=state,
        reason=reason,
        kind=kind,
        now=None if now_f is None else float(now_f),
        requested=int(requested),
        remaining=int(remaining),
        capacity=int(capacity),
        retry_after_s=None if retry_after is None else float(retry_after),
        until_ts=None if until is None else float(until),
        message_key=_MESSAGE_KEYS[reason],
        message_params=dict(params or {}),
    )


def _guard_request(kind: str, capacity: int, count: int, now_f: Fraction,
                   rate: Optional[Fraction] = None) -> Optional[Decision]:
    """两类限流器共用的配置/参数闸门；返回 None 表示可以继续判定。

    顺序固定为：容量负 -> 容量零 -> 速率负 -> n<=0 -> n>容量。把配置错误
    放在参数错误之前，是因为配置错时无论 ``n`` 怎么改都不可能放行，先报
    根因对排查更有用。所有分支都不修改内部状态。
    """
    if capacity < 0:
        return _mk(STATE_REJECTED, REASON_CAPACITY_NEGATIVE, kind, now_f,
                   count, 0, capacity, retry_after=float("inf"),
                   params={"capacity": capacity})
    if capacity == 0:
        return _mk(STATE_REJECTED, REASON_CAPACITY_ZERO, kind, now_f,
                   count, 0, capacity, retry_after=float("inf"),
                   params={"capacity": capacity})
    if rate is not None and rate < 0:
        return _mk(STATE_REJECTED, REASON_RATE_NEGATIVE, kind, now_f,
                   count, 0, capacity, retry_after=float("inf"),
                   params={"rate": float(rate)})
    if count <= 0:
        return _mk(STATE_REJECTED, REASON_N_NON_POSITIVE, kind, now_f,
                   count, 0, capacity, retry_after=Fraction(0),
                   params={"requested": count})
    if count > capacity:
        return _mk(STATE_REJECTED, REASON_N_EXCEEDS_CAPACITY, kind, now_f,
                   count, 0, capacity, retry_after=float("inf"),
                   params={"requested": count, "capacity": capacity})
    return None


class TokenBucket(object):
    """令牌桶：``capacity`` 个突发额度，按 ``rate_per_s`` 连续补充。

    语义
    ----
    * 桶初始为满（``capacity`` 个），第一次 ``acquire`` 只登记时间，不补令牌；
    * 每秒补 ``rate_per_s`` 个，最多补到 ``capacity``；
    * 小数补充额用 :class:`Fraction` 精确累计，攒够整数才进桶；
    * ``rate_per_s == 0`` 时仍可用初始突发容量，用完后返回
      ``rejected/rate_zero``。

    例：``TokenBucket(2, 5)`` 表示每秒 2 个、最多攒 5 个；``TokenBucket(0.5, 1)``
    表示每 2 秒 1 个、不允许突发。容量与速率完全独立，不存在「容量必须
    等于速率」的隐含约束。

    所有状态变更都在一把锁内完成；``acquire`` 不读系统时钟。
    """

    kind = KIND_TOKEN_BUCKET

    def __init__(self, rate_per_s: Any, capacity: Any) -> None:
        self._rate = _as_number(rate_per_s, "rate_per_s")
        self._capacity = _as_int_axis(capacity, "capacity")
        self._tokens = self._capacity if self._capacity > 0 else 0
        self._last: Optional[Fraction] = None
        self._residual = Fraction(0)
        self._lock = threading.Lock()

    # ── 只读属性 ────────────────────────────────────────────────
    @property
    def rate_per_s(self) -> float:
        return float(self._rate)

    @property
    def capacity(self) -> int:
        return self._capacity

    # ── 判定主路径 ──────────────────────────────────────────────
    def acquire(self, now: Any, n: Any = 1) -> Decision:
        """申请 ``n`` 个令牌；返回 granted / deferred / rejected 三态之一。

        ``deferred.until_ts`` 是「攒够 ``n`` 个」的最早绝对时刻，按
        ``(n - tokens - residual) / rate`` 精确计算，调用方可直接复算。
        ``now`` 早于上次判定时返回 ``rejected/clock_regression``，且不修改
        任何状态（保守拒绝，避免时间倒流凭空放行）。
        """
        try:
            now_f = _as_instant(now)
        except RateLimitConfigError:
            return _mk(STATE_REJECTED, REASON_NOW_INVALID, self.kind, None,
                       0, 0, self._capacity, retry_after=Fraction(0),
                       params={"now": str(now)})
        count = _as_int_axis(n, "n")
        with self._lock:
            guard = _guard_request(self.kind, self._capacity, count, now_f,
                                   rate=self._rate)
            if guard is not None:
                return guard
            if self._last is None:
                self._last = now_f
            if now_f < self._last:
                wait = self._last - now_f
                return _mk(STATE_REJECTED, REASON_CLOCK_REGRESSION, self.kind,
                           now_f, count, self._tokens, self._capacity,
                           retry_after=wait,
                           params={"now": float(now_f),
                                   "retry_after": float(wait)})
            self._refill(now_f)
            if count <= self._tokens:
                self._tokens -= count
                return _mk(STATE_GRANTED, REASON_OK, self.kind, now_f, count,
                           self._tokens, self._capacity,
                           params={"requested": count,
                                   "remaining": self._tokens,
                                   "capacity": self._capacity})
            if self._rate == 0:
                return _mk(STATE_REJECTED, REASON_RATE_ZERO, self.kind, now_f,
                           count, self._tokens, self._capacity,
                           retry_after=float("inf"),
                           params={"capacity": self._capacity})
            deficit = Fraction(count - self._tokens)
            wait = (deficit - self._residual) / self._rate
            until = now_f + wait
            return _mk(STATE_DEFERRED, REASON_INSUFFICIENT_TOKENS, self.kind,
                       now_f, count, self._tokens, self._capacity,
                       retry_after=wait, until=until,
                       params={"wait": float(wait), "until": float(until),
                               "capacity": self._capacity})

    # ── 内部工具 ────────────────────────────────────────────────
    def _refill(self, now_f: Fraction) -> None:
        """把 ``(now - last) * rate`` 的精确增量并入桶。

        整令牌进 ``_tokens``，不足一个的零头留在 ``_residual``；桶满时零头
        清零，避免「满了还偷偷攒利息」。全程 Fraction，无 float 比较。
        """
        elapsed = now_f - self._last
        self._last = now_f
        if elapsed <= 0 or self._rate == 0:
            return
        accrued = self._residual + elapsed * self._rate
        whole = accrued.numerator // accrued.denominator if accrued > 0 else 0
        if whole > 0:
            self._tokens = min(self._capacity, self._tokens + whole)
        if self._tokens >= self._capacity:
            self._residual = Fraction(0)
        else:
            self._residual = accrued - whole


class FixedWindowCounter(object):
    """固定窗口计数：``window_s`` 秒内最多 ``limit_per_window`` 个。

    **不是滑动窗口**，已知偏差见模块文档的「窗口边界双倍突发」：窗口末尾
    用满后，下一秒新窗口又可以再用满一次，短时间内的有效速率可达配置值的
    两倍。需要平滑限速请改用 :class:`TokenBucket`。

    窗口序号为 ``floor(now / window_s)``，恰好落在边界上的时间点属于**新**
    窗口（``now = k*W`` 时序号为 ``k``）。时间回退到更早窗口时返回
    ``rejected/clock_regression``；同一窗口内的小幅回退不改变计数，因为
    固定窗口只看「当前窗口已用多少」，与窗口内时间先后无关。
    """

    kind = KIND_FIXED_WINDOW

    def __init__(self, limit_per_window: Any, window_s: Any) -> None:
        self._capacity = _as_int_axis(limit_per_window, "limit_per_window")
        self._window = _as_window(window_s)
        self._index: Optional[int] = None
        self._count = 0
        self._lock = threading.Lock()

    # ── 只读属性 ────────────────────────────────────────────────
    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def window_s(self) -> float:
        return float(self._window)

    # ── 判定主路径 ──────────────────────────────────────────────
    def acquire(self, now: Any, n: Any = 1) -> Decision:
        """在当前固定窗口内申请 ``n`` 个名额。

        放不下时返回 ``deferred``，``until_ts`` 就是下一窗口的起点
        ``(index + 1) * window_s``，``retry_after_s`` 等于两者之差，可逐位
        复算。跨窗口时自动清零，不做滑动统计。
        """
        try:
            now_f = _as_instant(now)
        except RateLimitConfigError:
            return _mk(STATE_REJECTED, REASON_NOW_INVALID, self.kind, None,
                       0, 0, self._capacity, retry_after=Fraction(0),
                       params={"now": str(now)})
        count = _as_int_axis(n, "n")
        with self._lock:
            guard = _guard_request(self.kind, self._capacity, count, now_f)
            if guard is not None:
                return guard
            index = now_f // self._window
            if self._index is not None and index < self._index:
                wait = Fraction(self._index) * self._window - now_f
                return _mk(STATE_REJECTED, REASON_CLOCK_REGRESSION, self.kind,
                           now_f, count, self._count, self._capacity,
                           retry_after=wait,
                           params={"now": float(now_f),
                                   "retry_after": float(wait)})
            if self._index != index:
                self._index = index
                self._count = 0
            if self._count + count <= self._capacity:
                self._count += count
                return _mk(STATE_GRANTED, REASON_OK, self.kind, now_f, count,
                           self._capacity - self._count, self._capacity,
                           params={"requested": count,
                                   "remaining": self._capacity - self._count,
                                   "capacity": self._capacity})
            boundary = Fraction(index + 1) * self._window
            wait = boundary - now_f
            return _mk(STATE_DEFERRED, REASON_WINDOW_EXHAUSTED, self.kind,
                       now_f, count, self._capacity - self._count,
                       self._capacity, retry_after=wait, until=boundary,
                       params={"wait": float(wait), "until": float(boundary)})


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改任何 i18n 文件；``message_key`` 与下表 key 一一对应，10 语种齐全。
#: 参数名与格式说明在各语种必须一致（测试按占位符集合逐语种校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.rate_limiter.reason.ok": {
        "zh": "放行：本次 {requested} 个，剩余 {remaining}/{capacity}",
        "en": "Granted: {requested} now, {remaining}/{capacity} remaining",
        "ja": "許可：今回 {requested} 件、残り {remaining}/{capacity}",
        "ko": "허용: 이번 {requested}건, 남은 {remaining}/{capacity}",
        "es": "Concedido: {requested} ahora, quedan {remaining}/{capacity}",
        "fr": "Accordé : {requested} maintenant, reste {remaining}/{capacity}",
        "de": "Gewährt: {requested} jetzt, verbleibend {remaining}/{capacity}",
        "ru": "Разрешено: {requested} сейчас, осталось {remaining}/{capacity}",
        "pt": "Concedido: {requested} agora, restam {remaining}/{capacity}",
        "zh-TW": "放行：本次 {requested} 個，剩餘 {remaining}/{capacity}",
    },
    "core.rate_limiter.reason.insufficient_tokens": {
        "zh": "令牌不足：需等待 {wait:.3f}s，最早 {until:.3f} 放行（突发容量 {capacity}）",
        "en": "Insufficient tokens: wait {wait:.3f}s, earliest grant at {until:.3f} (burst capacity {capacity})",
        "ja": "トークン不足：{wait:.3f} 秒待機、最短 {until:.3f} に許可（バースト容量 {capacity}）",
        "ko": "토큰 부족: {wait:.3f}초 대기, 최조 {until:.3f} 허용(버스트 용량 {capacity})",
        "es": "Tokens insuficientes: espere {wait:.3f}s, concesión más temprana {until:.3f} (capacidad de ráfaga {capacity})",
        "fr": "Jetons insuffisants : attendez {wait:.3f}s, octroi au plus tôt à {until:.3f} (capacité de rafale {capacity})",
        "de": "Zu wenige Tokens: {wait:.3f}s warten, frühestens {until:.3f} (Burst-Kapazität {capacity})",
        "ru": "Недостаточно токенов: подождите {wait:.3f}с, ближайшее разрешение в {until:.3f} (ёмкость всплеска {capacity})",
        "pt": "Tokens insuficientes: aguarde {wait:.3f}s, concessão mais cedo em {until:.3f} (capacidade de rajada {capacity})",
        "zh-TW": "令牌不足：需等待 {wait:.3f}s，最早 {until:.3f} 放行（突發容量 {capacity}）",
    },
    "core.rate_limiter.reason.window_exhausted": {
        "zh": "固定窗口已满：等待 {wait:.3f}s，下个窗口 {until:.3f} 重置",
        "en": "Fixed window exhausted: wait {wait:.3f}s; next window starts at {until:.3f}",
        "ja": "固定ウィンドウが満杯：{wait:.3f} 秒待機、次のウィンドウは {until:.3f} にリセット",
        "ko": "고정 창이 가득 참: {wait:.3f}초 대기, 다음 창은 {until:.3f}에 초기화",
        "es": "Ventana fija agotada: espere {wait:.3f}s; la siguiente ventana se reinicia en {until:.3f}",
        "fr": "Fenêtre fixe épuisée : attendez {wait:.3f}s ; la fenêtre suivante repart à {until:.3f}",
        "de": "Festes Fenster ausgeschöpft: {wait:.3f}s warten; das nächste Fenster beginnt bei {until:.3f}",
        "ru": "Фиксированное окно исчерпано: подождите {wait:.3f}с; следующее окно начнётся в {until:.3f}",
        "pt": "Janela fixa esgotada: aguarde {wait:.3f}s; a próxima janela reinicia em {until:.3f}",
        "zh-TW": "固定窗口已滿：等待 {wait:.3f}s，下個窗口 {until:.3f} 重置",
    },
    "core.rate_limiter.reason.rate_zero": {
        "zh": "速率为 0：不会补充新令牌，仅剩突发容量 {capacity} 可用",
        "en": "Rate is zero: no refill; only the initial burst capacity {capacity} is usable",
        "ja": "レートが 0：新規トークンは補充されず、初期バースト容量 {capacity} のみ利用可能",
        "ko": "속도가 0: 새 토큰이 보충되지 않으며 초기 버스트 용량 {capacity}만 사용 가능",
        "es": "Tasa cero: no hay recarga; solo se puede usar la capacidad de ráfaga inicial {capacity}",
        "fr": "Débit nul : aucun rechargement ; seule la capacité de rafale initiale {capacity} est utilisable",
        "de": "Rate ist 0: keine Nachfüllung; nur die anfängliche Burst-Kapazität {capacity} nutzbar",
        "ru": "Скорость равна 0: пополнения нет; доступна только начальная ёмкость всплеска {capacity}",
        "pt": "Taxa zero: sem recarga; apenas a capacidade de rajada inicial {capacity} é utilizável",
        "zh-TW": "速率為 0：不會補充新令牌，僅剩突發容量 {capacity} 可用",
    },
    "core.rate_limiter.reason.rate_negative": {
        "zh": "速率为负（{rate:.3f}/s）：配置非法，任何请求都无法放行",
        "en": "Negative rate ({rate:.3f}/s): invalid configuration; no request can be granted",
        "ja": "レートが負（{rate:.3f}/s）：設定が不正で、どのリクエストも許可できません",
        "ko": "속도가 음수({rate:.3f}/s): 설정이 잘못되어 어떤 요청도 허용할 수 없습니다",
        "es": "Tasa negativa ({rate:.3f}/s): configuración inválida; ninguna solicitud puede concederse",
        "fr": "Débit négatif ({rate:.3f}/s) : configuration invalide ; aucune requête ne peut être accordée",
        "de": "Negativer Rate ({rate:.3f}/s): ungültige Konfiguration; keine Anfrage kann gewährt werden",
        "ru": "Отрицательная скорость ({rate:.3f}/с): неверная конфигурация; ни один запрос не будет разрешён",
        "pt": "Taxa negativa ({rate:.3f}/s): configuração inválida; nenhuma solicitação pode ser concedida",
        "zh-TW": "速率為負（{rate:.3f}/s）：配置非法，任何請求都無法放行",
    },
    "core.rate_limiter.reason.capacity_negative": {
        "zh": "容量为负（{capacity}）：配置非法，任何请求都无法放行",
        "en": "Negative capacity ({capacity}): invalid configuration; no request can be granted",
        "ja": "容量が負（{capacity}）：設定が不正で、どのリクエストも許可できません",
        "ko": "용량이 음수({capacity}): 설정이 잘못되어 어떤 요청도 허용할 수 없습니다",
        "es": "Capacidad negativa ({capacity}): configuración inválida; ninguna solicitud puede concederse",
        "fr": "Capacité négative ({capacity}) : configuration invalide ; aucune requête ne peut être accordée",
        "de": "Negative Kapazität ({capacity}): ungültige Konfiguration; keine Anfrage kann gewährt werden",
        "ru": "Отрицательная ёмкость ({capacity}): неверная конфигурация; ни один запрос не будет разрешён",
        "pt": "Capacidade negativa ({capacity}): configuração inválida; nenhuma solicitação pode ser concedida",
        "zh-TW": "容量為負（{capacity}）：配置非法，任何請求都無法放行",
    },
    "core.rate_limiter.reason.capacity_zero": {
        "zh": "容量为 0（{capacity}）：该限流器已关闭，任何请求都无法放行",
        "en": "Zero capacity ({capacity}): this limiter is closed; no request can be granted",
        "ja": "容量が 0（{capacity}）：このリミッターは停止中で、どのリクエストも許可できません",
        "ko": "용량이 0({capacity}): 이 제한기가 닫혀 있어 어떤 요청도 허용할 수 없습니다",
        "es": "Capacidad cero ({capacity}): este limitador está cerrado; ninguna solicitud puede concederse",
        "fr": "Capacité nulle ({capacity}) : ce limiteur est fermé ; aucune requête ne peut être accordée",
        "de": "Kapazität 0 ({capacity}): dieser Limiter ist geschlossen; keine Anfrage kann gewährt werden",
        "ru": "Ёмкость 0 ({capacity}): ограничитель закрыт; ни один запрос не будет разрешён",
        "pt": "Capacidade zero ({capacity}): este limitador está fechado; nenhuma solicitação pode ser concedida",
        "zh-TW": "容量為 0（{capacity}）：該限流器已關閉，任何請求都無法放行",
    },
    "core.rate_limiter.reason.n_exceeds_capacity": {
        "zh": "请求量 {requested} 超过容量 {capacity}：即使桶为空也无法一次放行",
        "en": "Requested {requested} exceeds capacity {capacity}: it can never be granted at once",
        "ja": "要求数 {requested} が容量 {capacity} を超えています。一度に許可することはできません",
        "ko": "요청량 {requested}이 용량 {capacity}을 초과하여 한 번에 허용할 수 없습니다",
        "es": "La cantidad solicitada {requested} supera la capacidad {capacity}: nunca puede concederse de una vez",
        "fr": "La quantité demandée {requested} dépasse la capacité {capacity} : elle ne peut jamais être accordée d'un coup",
        "de": "Angeforderte Menge {requested} übersteigt die Kapazität {capacity}: sie kann nie auf einmal gewährt werden",
        "ru": "Запрошено {requested}, что больше ёмкости {capacity}: это невозможно разрешить за один раз",
        "pt": "A quantidade solicitada {requested} excede a capacidade {capacity}: nunca pode ser concedida de uma vez",
        "zh-TW": "請求量 {requested} 超過容量 {capacity}：即使桶為空也無法一次放行",
    },
    "core.rate_limiter.reason.n_non_positive": {
        "zh": "请求量 {requested} 非法：n 必须是大于 0 的整数",
        "en": "Invalid request amount {requested}: n must be an integer greater than 0",
        "ja": "要求数 {requested} が不正です。n は 0 より大きい整数である必要があります",
        "ko": "요청량 {requested}이 잘못되었습니다. n은 0보다 큰 정수여야 합니다",
        "es": "Cantidad solicitada {requested} inválida: n debe ser un entero mayor que 0",
        "fr": "Quantité demandée {requested} invalide : n doit être un entier supérieur à 0",
        "de": "Ungültige angeforderte Menge {requested}: n muss eine ganze Zahl größer als 0 sein",
        "ru": "Неверное количество {requested}: n должно быть целым числом больше 0",
        "pt": "Quantidade solicitada {requested} inválida: n deve ser um inteiro maior que 0",
        "zh-TW": "請求量 {requested} 非法：n 必須是大於 0 的整數",
    },
    "core.rate_limiter.reason.clock_regression": {
        "zh": "时间回退：当前 {now:.3f} 早于上次判定，已拒绝；需等 {retry_after:.3f}s 让时钟追上",
        "en": "Clock regression: {now:.3f} is earlier than the previous decision; rejected. Wait {retry_after:.3f}s for the clock to catch up",
        "ja": "時刻の逆行：現在 {now:.3f} が前回判定より前のため拒否しました。{retry_after:.3f} 秒待って時計が追いつく必要があります",
        "ko": "시간 역행: 현재 {now:.3f}이 이전 판정보다 이르므로 거부했습니다. 시계가 따라잡을 때까지 {retry_after:.3f}초 기다리세요",
        "es": "Retroceso del reloj: {now:.3f} es anterior a la decisión previa; rechazado. Espere {retry_after:.3f}s a que el reloj se recupere",
        "fr": "Recul d'horloge : {now:.3f} est antérieur à la décision précédente ; rejeté. Attendez {retry_after:.3f}s que l'horloge rattrape",
        "de": "Uhrenrückschritt: {now:.3f} liegt vor der letzten Entscheidung; abgelehnt. {retry_after:.3f}s warten, bis die Uhr aufholt",
        "ru": "Обратный ход часов: {now:.3f} раньше предыдущего решения; отказ. Подождите {retry_after:.3f}с, пока часы догонят",
        "pt": "Regressão do relógio: {now:.3f} é anterior à decisão anterior; rejeitado. Aguarde {retry_after:.3f}s para o relógio se recuperar",
        "zh-TW": "時間回退：目前 {now:.3f} 早於上次判定，已拒絕；需等 {retry_after:.3f}s 讓時鐘追上",
    },
    "core.rate_limiter.reason.now_invalid": {
        "zh": "时间参数非法（{now}）：now 必须是有限实数",
        "en": "Invalid time argument ({now}): now must be a finite real number",
        "ja": "時刻引数が不正（{now}）：now は有限の実数である必要があります",
        "ko": "시간 인수가 잘못됨({now}): now는 유한한 실수여야 합니다",
        "es": "Argumento de tiempo inválido ({now}): now debe ser un número real finito",
        "fr": "Argument de temps invalide ({now}) : now doit être un réel fini",
        "de": "Ungültiges Zeitargument ({now}): now muss eine endliche reelle Zahl sein",
        "ru": "Неверный аргумент времени ({now}): now должно быть конечным действительным числом",
        "pt": "Argumento de tempo inválido ({now}): now deve ser um número real finito",
        "zh-TW": "時間參數非法（{now}）：now 必須是有限實數",
    },
}
