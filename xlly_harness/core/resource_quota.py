# -*- coding: utf-8 -*-
"""每会话资源配额：并发工具数 / 单位时间调用数 / 单次工具最长耗时（三轴）。

为什么需要
----------
一个会话失控时，最先被拖垮的往往不是模型，而是本机资源：几十个工具并发把
线程/句柄吃光、一个循环调用把下游打爆、一个慢工具占着槽位永不释放。预算线
（tokens / 花费）管的是「花多少钱」，管不住「同时开多少个」「一分钟打多少次」
「一个调用挂多久」。本模块只负责后三件事，且只按会话计。

三条轴与判定边界
----------------
==============  ==========================================  ==================
``concurrency`` 当前在途工具数（``acquire`` 未 ``release``）  ``observed >= limit`` 拒绝
``rate``        最近 ``rate_window_s`` 秒内的调用次数         ``observed >= limit`` 拒绝
``duration``    单次调用已运行秒数（``release``/``probe``）   ``observed > limit`` 拒绝
==============  ==========================================  ==================

前两轴在 ``acquire()`` 入口拒绝，天然不会产生副作用；第三轴只能在调用**运行中**
或**结束时**观测，因此 ``probe()`` 负责运行中巡检、``release()`` 负责收尾判定。
``duration`` 严格大于才拒绝：``limit=2.0`` 时恰好 2.0 秒仍算达标，避免边界抖动。

前两轴是**计数**，不是连续量：额度在构造时归一为整数，``1.5`` 这类小数额度按配置
错误拒绝，避免「先 float 比较、实际按 ceil 放行」多放一个调用的边界歧义；
``observed`` 同样输出整数。只有 ``duration`` 与 ``rate_window_s`` 保持浮点秒。
因此 ``limit=1`` 恰好放行 1 个在途/1 次窗口调用，第 2 个才是拒绝。

结构化拒绝，不抛异常
--------------------
任何一轴超限都返回 :class:`QuotaDecision`：``allowed=False`` + ``axis`` +
``limit`` + ``observed``，**不抛异常**。调用方只认字段做动作（拒绝/降级/终止），
不需要 ``try/except``。参数配置错误（负数、NaN、整数轴给小数额度、未知键、
空会话 id）属于调用方编程错误，在构造/调用参数处抛 :class:`QuotaConfigError`，
与「额度超限」严格分开。

token 契约（显式 token 是高级用法，重号即崩）
---------------------------------------------
``acquire`` 默认用内部自增分配 token，这条路径**不会**产生重号；只有调用方自带
账本、显式传 ``token`` 时才可能重复。显式 token 已在途属于**编程错误**（两条调用
的耗时会被记到同一条账上，``release`` 后状态不可信），此时抛 ``QuotaConfigError``。
这里选择「应当崩」而不是降级为 ``allowed=False``：结构化拒绝的契约是「某一轴
超限」，三条轴都表达不了「账本重号」；若返回 ``allowed=False`` 却给不出 ``axis``，
调用方按契约读 ``axis`` 会读到 ``None``；若返回 ``allowed=True``，又会谎称拿到了
槽位。两种降级都比崩更危险。

调用方约定：调度器循环应在**外层**捕获 ``QuotaConfigError``，按代码缺陷上报，
不得原地重试（重试只会重复抛）。推荐始终不传 ``token``，用返回值里的 token。
与之相对，``release`` 收到重复/未知 token 是**无害**的：返回 ``allowed=True`` +
``reason="unknown_token"``，不改变任何计数，避免一次释放笔误把在途数减成负数。

``0`` 与 ``None`` 的语义（与预算模块一致，必须经构造器分流）
-----------------------------------------------------------
``None``  = 不限额（该轴关闭）。
``0``     = 零额度（第一次判定即拒绝）。
``> 0``   = 该轴上限（计数轴必须是整数）。
负数 / NaN / 无穷 / 布尔 / 字符串 = 配置错误，抛 ``QuotaConfigError``。
**禁止**把「配置层的 0 = 不限额」直接塞进这里：配置层 0 必须先翻译成 ``None``
（与预算模块 ``limit_from_config`` 的约定相同），否则会把「不限」变成「全线停机」。

单调时钟
--------
时间窗一律用 ``time.monotonic``（构造器默认值），**绝不用 ``time.time``**：
系统时间跳变会让窗口凭空清空（配额被静默放行），或让旧时间戳永远落在窗口内
（该会话被永久卡死）。注入假时钟只用于测试。

时钟回拨时的行为：``monotonic`` 正常不会回拨，但注入时钟可能。此时
``observed`` 只增不减——窗口里的「未来时间戳」不会被剪掉，判定走**拒绝**而不
是放行；``duration`` 的 ``observed`` 用 ``max(0, now - start)`` 夹到 0，不会出现
负时长。两处都偏保守，不会凭空放行。

与预算线解耦
------------
本模块不 import 任何预算/花费模块，不读也不写任何预算、花费、token 账本字段；
它只持有调用方注入的额度（:class:`QuotaLimits`）与自己的在途/时间窗状态。
额度是**只读**输入：``limits`` 为 frozen dataclass，运行期不可改。

线程安全与内存
--------------
内部用一把 ``threading.Lock`` 串行化状态变更，多线程并发 ``acquire`` 不会超发。
只有配置了 ``max_calls_per_window`` 才记录时间窗时间戳，且**每次 ``acquire`` 在
判定前**物理剪掉过期项（``_prune``，队列左端 ``popleft``）；被拒绝的调用不入账。
因此每个会话的时间戳数量上界就是该轴的额度，跑任意多个窗口都不会增长（见
``benchmark_rate_windows`` 的 10 窗口曲线）。未配置该轴时零记录。

过期条目的清理时机是「下一次 ``acquire``」，而不是后台定时器；``probe`` /
``snapshot`` 只按当前时钟**逻辑过滤**（``t > now - window``），从不修改队列，所以
即使物理条目还躺在 deque 里，``calls_in_window`` 也已经是 0，不会出现「先看到
旧值、下一次又跳小」的统计抖动。长时间空闲的会话由 ``forget()`` 整体回收。

在途表以 ``token -> (start, tool)`` 保存，``release`` 即删除。

实测（2026-11-10，Windows，本机 CPython 3.12.10）
--------------------------------------------------
命令：``python -c "from xlly_harness.core.resource_quota import benchmark;
print(benchmark())"``（在 ``xlly-harness`` 下执行，连跑 3 轮）。50 会话 ×
1000 次 ``probe`` 的第一批读数为：总耗时 3.95 / 4.04 / 4.55 ms，单次中位数
3.5 / 3.6 / 3.6 µs，P95 5.4–5.8 µs；状态内存 ``tracemalloc`` 增量
163.1 / 149.9 / 149.9 KiB（50 会话 × 63 条状态 = 3150 条）。

同日同机并发跑其他开发任务时复测为 7.20 / 7.63 / 7.78 ms、中位数
6.8 / 7.0 / 7.7 µs、P95 7.4–9.1 µs。两批差约 2 倍，但本批改动只动了拒绝路径与
构造期归一，``benchmark`` 的 ``probe`` 主路径逐行未变，故按机器负载解释，
**不据此下代码性能结论**。这类数字随机器与 Python 版本漂移，只作量级参考；
Linux/macOS 未实跑。

速率轴 10 窗口曲线（``benchmark_rate_windows``，50 会话 × 每窗口 20 次）：
每窗口「填满后」条目恒为 1000、``_prune`` 后恒为 0；内存从 57.1 KiB 升到
83.0 KiB 后基本持平（第 10 窗口 84.6 KiB），窗口间 +0.02–0.05 KiB 是 benchmark
自己累积 ``rows`` 的开销，不是配额状态增长。deque 清空后仍保留一个块，
所以「条目 0」不等于「内存立刻归还」，两列必须分开读。

多语言
------
本模块不产出面向用户的硬编码文本：拒绝对象只带 ``message_key``
（``quota.reject.concurrency`` / ``quota.reject.rate`` / ``quota.reject.duration``）
与格式化参数，由渲染层调用 ``t()``。词条需由集成方补进全部预设语种；在补词条
之前，``QuotaDecision.message`` 会回落到 key 本身（i18n 底座的既有约定）。
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, Mapping, Optional, Tuple

#: 三条配额轴的稳定取值（直接进结构化拒绝的 ``axis`` 字段）。
AXIS_CONCURRENCY = "concurrency"
AXIS_RATE = "rate"
AXIS_DURATION = "duration"
AXES = (AXIS_CONCURRENCY, AXIS_RATE, AXIS_DURATION)

#: 速率窗口默认长度（秒）。
DEFAULT_RATE_WINDOW_S = 60.0

#: 拒绝文案的 i18n key（只交 key，不在此处硬编码任何语种文本）。
MESSAGE_KEYS = {
    AXIS_CONCURRENCY: "quota.reject.concurrency",
    AXIS_RATE: "quota.reject.rate",
    AXIS_DURATION: "quota.reject.duration",
}

__all__ = [
    "AXIS_CONCURRENCY",
    "AXIS_RATE",
    "AXIS_DURATION",
    "AXES",
    "DEFAULT_RATE_WINDOW_S",
    "MESSAGE_KEYS",
    "QuotaConfigError",
    "QuotaLimits",
    "QuotaDecision",
    "ResourceQuota",
    "benchmark",
    "benchmark_rate_windows",
]


def _t(key: str, **kw: Any) -> str:
    """i18n 取词；底座不可用时回落 key（与 ``inflight_tool`` 同一策略）。"""
    try:
        from ..i18n import t

        return t(key, **kw)
    except Exception:
        return key


def _fmt(value: Any) -> str:
    """数值的人类可读形式（只用于 i18n 参数，不承载结构化语义）。"""
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return ("%.3f" % number).rstrip("0").rstrip(".")


class QuotaConfigError(ValueError):
    """额度配置错误（负数/NaN/无穷/未知键/空会话 id），与「超限」无关。"""


def _as_id(value: Any) -> str:
    """会话标识归一：``None`` -> 空串；其余转 str 并去首尾空白。"""
    if value is None:
        return ""
    return str(value).strip()


def _as_limit(value: Any, name: str) -> Optional[float]:
    """额度归一：``None`` -> 不限额；非负有限数 -> 上限；其余 -> 配置错误。"""
    if value is None:
        return None
    if isinstance(value, bool):
        raise QuotaConfigError("%s 不接受布尔值：%r" % (name, value))
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise QuotaConfigError("%s 必须是数字或 None，得到 %r" % (name, value))
    if number != number or number in (float("inf"), float("-inf")):
        raise QuotaConfigError("%s 必须是有限数，得到 %r" % (name, value))
    if number < 0:
        raise QuotaConfigError(
            "%s 不能为负数（0 = 零额度，None = 不限额）：%r" % (name, value))
    return number


def _as_window(value: Any) -> float:
    """时间窗长度归一：必须为有限正数。"""
    number = _as_limit(value, "rate_window_s")
    if number is None or number <= 0:
        raise QuotaConfigError("rate_window_s 必须 > 0，得到 %r" % (value,))
    return float(number)


def _as_count(value: Any, name: str) -> Optional[int]:
    """计数轴额度归一：``None`` -> 不限额；非负整数（含 ``2.0``）-> 上限。

    计数语义不允许小数：``1.5`` 若按 float 比较会实际放行 2 个，属于「写法一个、
    行为另一个」的边界歧义，直接按配置错误拒绝。``2.0`` 这类整值浮点仍接受，
    便于配置层直接透传。
    """
    number = _as_limit(value, name)
    if number is None:
        return None
    if not number.is_integer():
        raise QuotaConfigError(
            "%s 是计数轴，必须是整数（如 1 或 2.0），得到 %r" % (name, value))
    return int(number)


@dataclass(frozen=True)
class QuotaLimits:
    """一份只读额度：三条轴，``None`` 表示该轴不限额。

    ``max_concurrent`` 与 ``max_calls_per_window`` 是**计数轴**：只接受 ``None``
    或非负整数（整值浮点如 ``2.0`` 也收），构造后字段就是 ``int``；``1.5`` 这类
    小数额度抛 :class:`QuotaConfigError`，杜绝「按 ceil 多放一个」的边界歧义。

    ``rate_window_s`` 只在 ``max_calls_per_window`` 不为 ``None`` 时参与判定，
    但无论是否启用都必须是有限正数，避免「窗口配错、额度看似生效」的假安全。
    """

    max_concurrent: Optional[int] = None
    max_calls_per_window: Optional[int] = None
    rate_window_s: float = DEFAULT_RATE_WINDOW_S
    max_duration_s: Optional[float] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "max_concurrent",
                           _as_count(self.max_concurrent, "max_concurrent"))
        object.__setattr__(self, "max_calls_per_window",
                           _as_count(self.max_calls_per_window,
                                     "max_calls_per_window"))
        object.__setattr__(self, "rate_window_s", _as_window(self.rate_window_s))
        object.__setattr__(self, "max_duration_s",
                           _as_limit(self.max_duration_s, "max_duration_s"))

    @classmethod
    def from_mapping(cls, data: Any) -> "QuotaLimits":
        """从映射构造；未知键直接报错，避免拼错键名被静默忽略。"""
        if not isinstance(data, Mapping):
            raise QuotaConfigError("配额必须是映射，得到 %s"
                                   % type(data).__name__)
        known = ("max_concurrent", "max_calls_per_window", "rate_window_s",
                 "max_duration_s")
        unknown = sorted(str(k) for k in data if k not in known)
        if unknown:
            raise QuotaConfigError("未知配额键：%s" % ", ".join(unknown))
        return cls(**{k: data[k] for k in known if k in data})

    def to_dict(self) -> Dict[str, Any]:
        return {
            "max_concurrent": self.max_concurrent,
            "max_calls_per_window": self.max_calls_per_window,
            "rate_window_s": self.rate_window_s,
            "max_duration_s": self.max_duration_s,
        }


@dataclass(frozen=True)
class QuotaDecision:
    """一次判定的结构化结论；超限时 ``allowed=False`` 且三要素齐全。

    必须字段（契约）：``allowed`` / ``axis`` / ``limit`` / ``observed``。
    ``axis`` 只在拒绝时非空；``observed`` 在允许的 ``release`` 上是本次耗时，
    在允许的 ``acquire``/``probe`` 上为 ``None``（没有需要报的观测量）。

    ``limit`` / ``observed`` 的数值类型跟着轴走：``concurrency`` 与 ``rate`` 是
    计数，输出 ``int``；``duration`` 是秒，输出 ``float``。两者都兼容 ``float``
    注解，调用方按数值使用即可，不要假定统一是浮点。

    ``message_key`` 是唯一面向用户的文本入口，``message`` 只是渲染层便利属性，
    不在判定路径上取词（避免核心判定依赖 i18n 状态）。
    """

    allowed: bool
    axis: Optional[str] = None
    limit: Optional[float] = None
    observed: Optional[float] = None
    session_id: str = ""
    tool: str = ""
    token: Optional[int] = None
    message_key: str = ""
    params: Mapping[str, Any] = field(default_factory=dict)
    reason: str = ""

    @property
    def message(self) -> str:
        """渲染层取词；词条未补齐时回落 key（i18n 底座既有行为）。"""
        if not self.message_key:
            return ""
        return _t(self.message_key, **dict(self.params))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "allowed": bool(self.allowed),
            "axis": self.axis,
            "limit": self.limit,
            "observed": self.observed,
            "session_id": self.session_id,
            "tool": self.tool,
            "token": self.token,
            "message_key": self.message_key,
            "params": dict(self.params),
            "reason": self.reason,
        }


class _SessionState(object):
    """单会话的配额状态；只有配置了速率轴才持有时间窗。"""

    __slots__ = ("inflight", "calls", "next_token")

    def __init__(self) -> None:
        #: token -> (start_monotonic, tool)
        self.inflight: Dict[int, Tuple[float, str]] = {}
        #: 已发生的调用起点（只在启用速率轴时写入）
        self.calls: Deque[float] = deque()
        self.next_token = 1


class ResourceQuota(object):
    """按会话记账的三轴配额。

    参数
    ----
    limits : :class:`QuotaLimits` 或同名字段映射；``None`` = 三轴全不限额。
    clock : ``() -> float``，默认 ``time.monotonic``；测试注入假时钟。

    公共方法：``acquire`` / ``release`` / ``probe`` / ``snapshot`` /
    ``forget`` / ``stats``。所有超限都走返回值，不抛异常。
    """

    def __init__(self, limits: Any = None, *,
                 clock: Optional[Callable[[], float]] = None) -> None:
        if limits is None:
            limits = QuotaLimits()
        elif isinstance(limits, Mapping):
            limits = QuotaLimits.from_mapping(limits)
        elif not isinstance(limits, QuotaLimits):
            raise QuotaConfigError("limits 必须是 QuotaLimits 或映射，得到 %s"
                                   % type(limits).__name__)
        self._limits = limits
        self._clock = clock or time.monotonic
        if not callable(self._clock):
            raise TypeError("clock 必须可调用")
        self._lock = threading.Lock()
        self._sessions: Dict[str, _SessionState] = {}

    # ── 只读属性 ────────────────────────────────────────────────
    @property
    def limits(self) -> QuotaLimits:
        """额度是 frozen dataclass，调用方拿到的就是只读快照。"""
        return self._limits

    @property
    def clock(self) -> Callable[[], float]:
        """当前时钟；默认应为 ``time.monotonic``（测试据此断言）。"""
        return self._clock

    def session_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    # ── 判定主路径 ──────────────────────────────────────────────
    def acquire(self, session_id: Any, *, tool: Any = "",
                token: Any = None) -> QuotaDecision:
        """申请一次工具调用：先判并发、再判速率，通过才登记在途与时间戳。"""
        sid = _as_id(session_id)
        if not sid:
            raise QuotaConfigError("session_id 必须非空")
        name = str(tool or "")
        now = float(self._clock())
        with self._lock:
            state = self._sessions.get(sid)
            if state is None:
                state = self._sessions[sid] = _SessionState()
            self._prune(state, now)
            limit = self._limits.max_concurrent
            observed = len(state.inflight)
            if limit is not None and observed >= limit:
                return self._deny(AXIS_CONCURRENCY, limit, observed, sid, name,
                                  None)
            limit = self._limits.max_calls_per_window
            observed = len(state.calls)
            if limit is not None and observed >= limit:
                return self._deny(AXIS_RATE, limit, observed, sid, name, None)
            tok = self._claim_token(state, token)
            state.inflight[tok] = (now, name)
            if limit is not None:
                state.calls.append(now)
            return QuotaDecision(allowed=True, session_id=sid, tool=name,
                                 token=tok)

    def release(self, session_id: Any, token: Any) -> QuotaDecision:
        """结束一次调用：释放并发槽位，并判定单次耗时是否超过上限。

        未知 token（重复 release / token 不属于该会话）不报错：返回
        ``allowed=True`` + ``reason="unknown_token"``，且不改变任何计数，避免
        一次记账笔误把在途数减成负数。
        """
        sid = _as_id(session_id)
        now = float(self._clock())
        try:
            tok = int(token)
        except (TypeError, ValueError):
            return QuotaDecision(allowed=True, session_id=sid,
                                 reason="unknown_token")
        with self._lock:
            state = self._sessions.get(sid)
            entry = state.inflight.pop(tok, None) if state is not None else None
        if entry is None:
            return QuotaDecision(allowed=True, session_id=sid, token=tok,
                                 reason="unknown_token")
        start, name = entry
        elapsed = max(0.0, now - start)
        limit = self._limits.max_duration_s
        if limit is not None and elapsed > limit:
            return self._deny(AXIS_DURATION, limit, elapsed, sid, name, tok)
        return QuotaDecision(allowed=True, session_id=sid, tool=name, token=tok,
                             observed=elapsed)

    def probe(self, session_id: Any) -> QuotaDecision:
        """只读巡检：不登记、不移除，按 并发 -> 速率 -> 耗时 顺序报第一处越限。

        运行中的慢工具靠本方法发现（``duration`` 轴无法在 ``acquire`` 预判）。
        """
        sid = _as_id(session_id)
        now = float(self._clock())
        with self._lock:
            state = self._sessions.get(sid)
            if state is None:
                return QuotaDecision(allowed=True, session_id=sid,
                                     reason="no_state")
            limit = self._limits.max_concurrent
            observed = len(state.inflight)
            if limit is not None and observed >= limit:
                return self._deny(AXIS_CONCURRENCY, limit, observed, sid, "", None)
            limit = self._limits.max_calls_per_window
            if limit is not None:
                observed = self._count_window(state, now)
                if observed >= limit:
                    return self._deny(AXIS_RATE, limit, observed, sid, "", None)
            limit = self._limits.max_duration_s
            if limit is not None and state.inflight:
                tok, start, name = self._oldest(state)
                observed = max(0.0, now - start)
                if observed > limit:
                    return self._deny(AXIS_DURATION, limit, observed, sid, name,
                                      tok)
        return QuotaDecision(allowed=True, session_id=sid)

    # ── 诊断与清理 ──────────────────────────────────────────────
    def snapshot(self, session_id: Any) -> Dict[str, Any]:
        """单会话状态快照（诊断用，不参与判定）。

        ``calls_in_window`` 为 ``None`` 表示速率轴未启用、**没有记录**；不是 0
        ——「未记录」与「记录了、但窗口内确实是 0 次」必须能区分，否则监控会把
        「没开这个轴」误读成「开了但没人调用」。

        ``calls_in_window`` 永远按当前时钟逻辑过滤，不依赖物理修剪时机：即使
        过期时间戳还留在 deque 里未 ``popleft``，本字段也已经归零，不会出现
        「先读到旧值、下一次又跳小」的统计抖动。物理清理发生在下一次
        ``acquire``（``_prune``）或 ``forget``。
        """
        sid = _as_id(session_id)
        now = float(self._clock())
        with self._lock:
            state = self._sessions.get(sid)
            inflight = 0 if state is None else len(state.inflight)
            if self._limits.max_calls_per_window is None:
                calls = None
            elif state is None:
                calls = 0
            else:
                calls = self._count_window(state, now)
            oldest = None
            if state is not None and state.inflight:
                oldest = max(0.0, now - self._oldest(state)[1])
        return {
            "session_id": sid,
            "exists": state is not None,
            "inflight": inflight,
            "calls_in_window": calls,
            "oldest_elapsed": oldest,
            "limits": self._limits.to_dict(),
        }

    def forget(self, session_id: Any) -> bool:
        """整体丢弃某会话状态（会话结束时调用，释放内存）；返回是否删到。"""
        sid = _as_id(session_id)
        with self._lock:
            return self._sessions.pop(sid, None) is not None

    def stats(self) -> Dict[str, Any]:
        """全体会话的聚合读数（监控/压测用，不参与判定）。

        ``calls_tracked`` 计量的是**物理留存的队列条目**（含尚未被下一次
        ``acquire`` 剪掉的过期项），用于观察内存；``None`` 表示速率轴未启用、
        没有记录，不是 0。想看「窗口内真实次数」请用 ``snapshot`` 的
        ``calls_in_window``——它按当前时钟过滤，两者口径不同，不可互相替换。
        """
        with self._lock:
            sessions = len(self._sessions)
            inflight = sum(len(s.inflight) for s in self._sessions.values())
            if self._limits.max_calls_per_window is None:
                calls = None
            else:
                calls = sum(len(s.calls) for s in self._sessions.values())
        return {
            "sessions": sessions,
            "inflight_total": inflight,
            "calls_tracked": calls,
            "limits": self._limits.to_dict(),
        }

    # ── 内部工具 ────────────────────────────────────────────────
    @staticmethod
    def _claim_token(state: _SessionState, token: Any) -> int:
        """分配在途 token；显式重复 token 属于调用方错误，直接拒绝。"""
        if token is None:
            tok = state.next_token
        else:
            try:
                tok = int(token)
            except (TypeError, ValueError):
                raise QuotaConfigError("token 必须是整数，得到 %r" % (token,))
            if tok <= 0:
                raise QuotaConfigError("token 必须 > 0，得到 %r" % (token,))
            if tok in state.inflight:
                raise QuotaConfigError("token 已在途：%r" % (token,))
        state.next_token = max(state.next_token, tok + 1)
        return tok

    def _prune(self, state: _SessionState, now: float) -> None:
        """剪掉窗口外的旧时间戳；速率轴未启用时根本不记录，无需处理。"""
        if self._limits.max_calls_per_window is None:
            return
        cutoff = now - float(self._limits.rate_window_s)
        calls = state.calls
        while calls and calls[0] <= cutoff:
            calls.popleft()

    def _count_window(self, state: _SessionState, now: float) -> int:
        """只读计数：不修改队列，供 ``probe``/``snapshot`` 使用。"""
        cutoff = now - float(self._limits.rate_window_s)
        return sum(1 for started in state.calls if started > cutoff)

    @staticmethod
    def _oldest(state: _SessionState) -> Tuple[int, float, str]:
        """取在途最久的一条 ``(token, start, tool)``。"""
        tok, entry = min(state.inflight.items(), key=lambda kv: kv[1][0])
        return tok, entry[0], entry[1]

    def _deny(self, axis: str, limit: float, observed: float, session_id: str,
              tool: str, token: Optional[int]) -> QuotaDecision:
        """构造结构化拒绝；文本只给 key 与参数，不硬编码任何语种。

        ``limit`` / ``observed`` 原样保留调用方传入的类型：计数轴是 ``int``，
        耗时轴是 ``float``。这里**不做** ``float()`` 归一，否则冒烟读数会从
        ``1`` 变成 ``1.0``，让「计数」看起来像连续量。
        """
        params = {
            "session": session_id,
            "tool": tool or "-",
            "limit": _fmt(limit),
            "observed": _fmt(observed),
            "window": _fmt(self._limits.rate_window_s),
        }
        return QuotaDecision(
            allowed=False,
            axis=axis,
            limit=limit,
            observed=observed,
            session_id=session_id,
            tool=tool,
            token=token,
            message_key=MESSAGE_KEYS[axis],
            params=params,
        )


def benchmark(*, sessions: int = 50, decisions: int = 1000,
              limits: Any = None) -> Dict[str, Any]:
    """50 会话 / 1000 次判定的内存与耗时实测（诊断用，不进生产路径）。

    做法：每个会话制造 60 次已完成调用（留下时间窗历史）+ 3 个在途，随后在
    50 个会话间轮转 ``probe()`` 共 ``decisions`` 次。内存用 ``tracemalloc`` 量
    状态增量（**先停掉跟踪再计时**，避免内存跟踪自身拉高耗时）。返回总耗时、
    单次中位数/均值/P95 与内存 KiB；所有读数只作量级参考。
    """
    import statistics
    import tracemalloc

    if isinstance(sessions, bool) or int(sessions) <= 0:
        raise QuotaConfigError("sessions 必须是正整数")
    if isinstance(decisions, bool) or int(decisions) <= 0:
        raise QuotaConfigError("decisions 必须是正整数")
    sessions = int(sessions)
    decisions = int(decisions)
    if limits is None:
        limits = QuotaLimits(max_concurrent=8, max_calls_per_window=100,
                             rate_window_s=60.0, max_duration_s=120.0)
    quota = ResourceQuota(limits)
    ids = ["bench-%03d" % i for i in range(sessions)]
    tracemalloc.start()
    try:
        baseline = tracemalloc.get_traced_memory()[0]
        for sid in ids:
            for _ in range(60):
                decision = quota.acquire(sid, tool="bench")
                if decision.allowed:
                    quota.release(sid, decision.token)
            for _ in range(3):
                quota.acquire(sid, tool="bench")
        current = tracemalloc.get_traced_memory()[0]
        memory_kb = (current - baseline) / 1024.0
    finally:
        tracemalloc.stop()
    samples = []
    started = time.perf_counter()
    for index in range(decisions):
        sid = ids[index % sessions]
        t0 = time.perf_counter()
        quota.probe(sid)
        samples.append(time.perf_counter() - t0)
    total_s = time.perf_counter() - started
    ordered = sorted(samples)
    p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
    return {
        "sessions": sessions,
        "decisions": decisions,
        "total_s": total_s,
        "median_us": statistics.median(samples) * 1e6,
        "mean_us": (sum(samples) / len(samples)) * 1e6,
        "p95_us": p95 * 1e6,
        "memory_kb": memory_kb,
        "state_entries": sessions * 63,
        "limits": quota.limits.to_dict(),
    }


def benchmark_rate_windows(*, sessions: int = 50, windows: int = 10,
                           calls_per_window: int = 20,
                           window_s: float = 10.0) -> Dict[str, Any]:
    """启用速率轴时，50 会话跑满 10 个窗口的内存/条目曲线（诊断用）。

    每个窗口内每会话恰好打满额度（``acquire`` + ``release``，并发轴不参与），
    记录「填满后」的条目与内存；随后把时钟推进一个完整窗口，逐会话触发
    ``_prune``（与生产路径同一个清理函数），记录「清理后」的条目与内存。

    ``entries_*`` 是权威读数（deque 里真实留存的条目）；``memory_*_kb`` 是
    ``tracemalloc`` 当前增量。deque 释放的块未必立刻还给系统，所以两列必须
    分开看，**不能用内存反推条目**。正常结果应满足：填满时恒等于
    ``sessions * calls_per_window``，清理后恒为 0，跨窗口不增长。
    """
    import tracemalloc

    for name, value in (("sessions", sessions), ("windows", windows),
                        ("calls_per_window", calls_per_window)):
        if isinstance(value, bool) or int(value) <= 0:
            raise QuotaConfigError("%s 必须是正整数" % name)
    sessions = int(sessions)
    windows = int(windows)
    calls_per_window = int(calls_per_window)
    now = [0.0]
    quota = ResourceQuota(
        QuotaLimits(max_calls_per_window=calls_per_window,
                    rate_window_s=window_s),
        clock=lambda: now[0])
    ids = ["rate-%03d" % i for i in range(sessions)]
    rows = []
    tracemalloc.start()
    try:
        baseline = tracemalloc.get_traced_memory()[0]
        for index in range(windows):
            for sid in ids:
                for _ in range(calls_per_window):
                    decision = quota.acquire(sid, tool="bench")
                    if decision.allowed:
                        quota.release(sid, decision.token)
            filled = quota.stats()["calls_tracked"]
            filled_kb = (tracemalloc.get_traced_memory()[0] - baseline) / 1024.0
            now[0] += float(window_s) + 1e-6
            with quota._lock:
                for state in quota._sessions.values():
                    quota._prune(state, now[0])
                pruned = sum(len(state.calls) for state in quota._sessions.values())
            pruned_kb = (tracemalloc.get_traced_memory()[0] - baseline) / 1024.0
            rows.append({
                "window": index + 1,
                "entries_after_fill": filled,
                "entries_after_prune": pruned,
                "memory_after_fill_kb": filled_kb,
                "memory_after_prune_kb": pruned_kb,
            })
    finally:
        tracemalloc.stop()
    return {
        "sessions": sessions,
        "windows": windows,
        "calls_per_window": calls_per_window,
        "window_s": float(window_s),
        "entry_bound": sessions * calls_per_window,
        "max_entries": max(row["entries_after_fill"] for row in rows),
        "rows": rows,
    }
