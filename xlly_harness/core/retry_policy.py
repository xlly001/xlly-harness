# -*- coding: utf-8 -*-
"""节点级重试与熔断策略（L20）：一个纯函数回答「这次该不该重试、隔多久、为什么」。

定位
----
本模块只做**判定**，不做等待、不睡眠、不改状态：``decide(node_kind, attempt,
history)`` 读入调用方给的只读快照，返回一个 ``Decision``；把熔断状态写回、
真正 ``sleep``、重发请求都由调用方执行。这样同一份 ``history`` 永远得到同一个
``Decision``，单测可以把每条分支钉死，也不会出现「策略库偷偷改了全局状态」的
事故。

``history`` 是普通映射（允许 ``None``），本模块只读、绝不改写传入对象。字段：

    failures              连续失败次数（成功一次后应清 0），负数按 0 计
    circuit               "closed" / "open" / "half_open"（兼容 "half-open"）
    opened_at             熔断打开时刻（调用方时钟，秒）；缺失 = 不知道
    now                   调用方当前时刻（秒）；本模块**从不**读真实时钟
    half_open_trials      本轮半开已用试探次数
    half_open_successes   本轮半开已成功次数
    half_open_failures    本轮半开已失败次数

``opened_at`` / ``now`` 都缺失时按「冷却已结束」处理（放行一次半开试探），并在
证据里标 ``opened_at_missing``：策略库不应因为调用方少给一个时间戳就把节点永久
锁死。只缺 ``now`` 时按「仍在冷却」处理（无法证明已到点）。``now < opened_at``
视为时钟回拨，同样按仍在冷却处理并标 ``clock_skew``。

退避公式（可逐位复算）
----------------------
设 ``n = failures``（连续失败次数，``n >= 1``），``B = base_delay_s``，
``F = factor``，``R = jitter_ratio``，``M = max_delay_s``：

    raw   = min(B * F ** (n - 1), M)
    seed  = int(sha256(f"{node_kind}|{attempt}|{n}").hexdigest()[:16], 16)
    u     = random.Random(seed).random()          # u ∈ [0, 1)
    delay = min(M, raw * (1 - R + 2 * R * u))

即抖动是 ``raw`` 上的对称比例带 ``[raw*(1-R), raw*(1+R)]``，最后再被 ``M``
硬夹一次。用 ``random.Random(稳定种子)`` 而不是全局 ``random.random()``：全局
实例的状态会让「同一输入、两次运行」得到不同延迟，无法复算；带种子的
``Random`` 仍属标准库 ``random``，且每次调用都新建实例，不污染全局随机流。

``Decision.evidence`` 会把 ``backoff_n`` / ``backoff_raw_s`` / ``backoff_seed`` /
``backoff_unit`` / ``jitter_ratio`` 原样带出，拿到 ``Decision`` 就能按上式复算
``delay_s``（``delay_s`` 保留 6 位小数）。

熔断三态
--------
``closed``     正常放行；连续失败达到 ``failure_threshold`` 时判 ``open_circuit``。
``open``       冷却窗口 ``cooldown_s`` 内一律 ``open_circuit``；冷却结束后放行第
               1 次半开试探（``retry``，``next_circuit="half_open"``）。
``half_open``  试探失败达到 ``half_open_failure_threshold``（默认 1）立即重新
               打开；成功达到 ``half_open_successes`` 则关闭熔断；试探次数用完
               仍未达标同样重新打开。判定顺序固定为「先失败、再恢复、后耗尽」。

阈值、冷却窗口、半开试探次数全部是 ``RetryPolicy`` 字段，均有默认值，可整份
替换（``policy=...``）或按节点类型各持一份（本模块不保存映射，避免成为隐藏
全局状态）。

判定顺序（固定，不允许调用方猜）
----------------------------------
1. 节点类型在 ``non_retryable_kinds`` 里 -> ``fail``；
2. 熔断 ``open``：冷却未结束 -> ``open_circuit``；已结束 -> 半开试探；
3. 熔断 ``half_open``：失败触阈 -> 重开；成功达标 -> 关闭并放行；试探耗尽 ->
   重开；其余 -> 放行下一次试探；
4. 熔断 ``closed``：失败触阈 -> ``open_circuit``；尝试次数超预算 -> ``fail``；
   无历史失败 -> 立即 ``retry``；否则 -> ``sleep``（退避）。

为什么这次没重试
----------------
``Decision.reason`` 是稳定的机器码（``retry.exhausted`` 等），
``Decision.evidence`` 是触发它的历史事实（阈值、已用次数、剩余冷却、种子等），
``Decision.message_key`` + ``message_params`` 是给渲染层的 i18n 词条与参数。
本模块**不渲染文案**，也不在模块级 import ``i18n``，因此 ``decide`` 不依赖
当前语言、不产生日志、不碰磁盘。

国际化边界
----------
``I18N_ENTRIES`` 是本模块要用到的全部词条（10 个预设语种齐全），本批**不直接
改** ``xlly_harness/i18n.py`` 与 ``i18n_data/*.py``，由文档 owner 合并后，
``message_key`` 即可直接用 ``t()`` 取到文案。十个 key 见文件末尾。

零第三方依赖，纯标准库，四端可跑（本批仅 Windows 实跑）。
"""
from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Mapping as _MappingABC
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, Mapping, Optional

__all__ = [
    "ACTION_RETRY", "ACTION_SLEEP", "ACTION_FAIL", "ACTION_OPEN_CIRCUIT",
    "CIRCUIT_CLOSED", "CIRCUIT_OPEN", "CIRCUIT_HALF_OPEN",
    "REASON_FIRST_ATTEMPT", "REASON_BACKOFF", "REASON_EXHAUSTED",
    "REASON_NOT_RETRYABLE", "REASON_CIRCUIT_THRESHOLD", "REASON_CIRCUIT_COOLDOWN",
    "REASON_HALF_OPEN_PROBE", "REASON_HALF_OPEN_TRIPPED",
    "REASON_HALF_OPEN_EXHAUSTED", "REASON_CIRCUIT_RECOVERED",
    "RetryPolicy", "DEFAULT_POLICY", "Decision", "decide", "I18N_ENTRIES",
]

# ── 动作与状态：字符串常量，便于跨进程 / JSON 传输 ──────────────
ACTION_RETRY = "retry"                  # 立刻重试
ACTION_SLEEP = "sleep"                  # 等待 delay_s 后重试
ACTION_FAIL = "fail"                    # 放弃，不打开熔断
ACTION_OPEN_CIRCUIT = "open_circuit"    # 停止重试，并要求调用方打开/保持熔断

CIRCUIT_CLOSED = "closed"
CIRCUIT_OPEN = "open"
CIRCUIT_HALF_OPEN = "half_open"
CIRCUIT_STATES = (CIRCUIT_CLOSED, CIRCUIT_OPEN, CIRCUIT_HALF_OPEN)

# ── 理由码：稳定、可断言、可写日志（不是给用户看的文案）────────
REASON_FIRST_ATTEMPT = "retry.first_attempt"
REASON_BACKOFF = "retry.backoff"
REASON_EXHAUSTED = "retry.exhausted"
REASON_NOT_RETRYABLE = "retry.not_retryable"
REASON_CIRCUIT_THRESHOLD = "circuit.threshold"
REASON_CIRCUIT_COOLDOWN = "circuit.cooldown"
REASON_HALF_OPEN_PROBE = "circuit.half_open_probe"
REASON_HALF_OPEN_TRIPPED = "circuit.half_open_tripped"
REASON_HALF_OPEN_EXHAUSTED = "circuit.half_open_exhausted"
REASON_CIRCUIT_RECOVERED = "circuit.recovered"

_MESSAGE_KEYS = {
    REASON_FIRST_ATTEMPT: "core.retry_policy.reason.first_attempt",
    REASON_BACKOFF: "core.retry_policy.reason.backoff",
    REASON_EXHAUSTED: "core.retry_policy.reason.exhausted",
    REASON_NOT_RETRYABLE: "core.retry_policy.reason.not_retryable",
    REASON_CIRCUIT_THRESHOLD: "core.retry_policy.reason.circuit_threshold",
    REASON_CIRCUIT_COOLDOWN: "core.retry_policy.reason.circuit_cooldown",
    REASON_HALF_OPEN_PROBE: "core.retry_policy.reason.half_open_probe",
    REASON_HALF_OPEN_TRIPPED: "core.retry_policy.reason.half_open_tripped",
    REASON_HALF_OPEN_EXHAUSTED: "core.retry_policy.reason.half_open_exhausted",
    REASON_CIRCUIT_RECOVERED: "core.retry_policy.reason.circuit_recovered",
}

#: 熔断状态别名（大小写、连字符、空格都归一）。
_CIRCUIT_ALIASES = {
    "closed": CIRCUIT_CLOSED,
    "close": CIRCUIT_CLOSED,
    "open": CIRCUIT_OPEN,
    "opened": CIRCUIT_OPEN,
    "half_open": CIRCUIT_HALF_OPEN,
    "half-open": CIRCUIT_HALF_OPEN,
    "halfopen": CIRCUIT_HALF_OPEN,
}


@dataclass(frozen=True)
class RetryPolicy:
    """重试与熔断的全部可调参数（不可变；替换整份对象而不是原地改）。"""

    base_delay_s: float = 0.5        # 首次退避基数
    factor: float = 2.0              # 指数增长因子
    max_delay_s: float = 30.0        # 单次退避硬上限
    jitter_ratio: float = 0.25       # 抖动带半径，0 = 无抖动，1 = [0, 2*raw]
    max_attempts: int = 5            # 允许的总尝试次数（含第一次）
    failure_threshold: int = 5       # 连续失败达到该值即打开熔断
    cooldown_s: float = 60.0         # 熔断打开后的冷却窗口
    half_open_trials: int = 2        # 半开阶段允许的试探次数
    half_open_successes: int = 1     # 半开阶段达到该成功数即关闭熔断
    half_open_failure_threshold: int = 1   # 半开阶段失败达到该值即重新打开
    non_retryable_kinds: FrozenSet[str] = frozenset()  # 默认不预设任何类型

    def __post_init__(self) -> None:
        """配置错误在构造时炸掉，不让坏参数跑进生产判定。"""
        _check_range("base_delay_s", self.base_delay_s, low=0.0)
        _check_range("factor", self.factor, low=1.0)
        _check_range("max_delay_s", self.max_delay_s, low=0.0)
        _check_range("jitter_ratio", self.jitter_ratio, low=0.0, high=1.0)
        _check_range("cooldown_s", self.cooldown_s, low=0.0)
        _check_int("max_attempts", self.max_attempts, low=1)
        _check_int("failure_threshold", self.failure_threshold, low=1)
        _check_int("half_open_trials", self.half_open_trials, low=1)
        _check_int("half_open_successes", self.half_open_successes, low=1)
        _check_int("half_open_failure_threshold",
                   self.half_open_failure_threshold, low=1)
        if self.half_open_successes > self.half_open_trials:
            raise ValueError(
                "half_open_successes 不能大于 half_open_trials"
                f"（{self.half_open_successes} > {self.half_open_trials}），"
                "否则熔断永远无法关闭"
            )


@dataclass(frozen=True)
class Decision:
    """一次纯判定结果。

    ``action``   retry / sleep / fail / open_circuit；
    ``reason``   稳定机器码，回答「为什么」；
    ``evidence`` 触发该判定的历史事实（新 dict，不是调用方传入对象的引用）；
    ``message_key`` / ``message_params`` 给渲染层走 i18n，本模块不产出自然语言。
    """

    action: str
    reason: str
    attempt: int
    node_kind: str
    delay_s: float = 0.0
    evidence: Mapping[str, Any] = field(default_factory=dict)
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)

    @property
    def should_wait(self) -> bool:
        """便捷投影：是否真的需要调用方等待 ``delay_s``。"""
        return self.action == ACTION_SLEEP and self.delay_s > 0.0

    def to_dict(self) -> Dict[str, Any]:
        """日志/事件用的扁平表示（新对象，可安全 JSON 序列化）。"""
        return {
            "action": self.action,
            "reason": self.reason,
            "attempt": self.attempt,
            "node_kind": self.node_kind,
            "delay_s": self.delay_s,
            "evidence": dict(self.evidence),
            "message_key": self.message_key,
            "message_params": dict(self.message_params),
        }


# ── 入参归一：只在边界做，内部不再防御 ────────────────────────
def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return float(default)
    return out if math.isfinite(out) else float(default)


def _as_optional_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _as_str(value: Any, default: str = "") -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return default
    try:
        return str(value)
    except Exception:  # noqa: BLE001 - 极端对象的 __str__ 也可能抛错
        return default


def _check_range(name: str, value: Any, low: float, high: Optional[float] = None) -> None:
    if isinstance(value, bool):
        raise ValueError(f"{name} 必须是数值而不是布尔值，得到 {value!r}")
    num = _as_float(value, default=float("nan"))
    if not math.isfinite(num):
        raise ValueError(f"{name} 必须是有限数值，得到 {value!r}")
    if num < low or (high is not None and num > high):
        bound = f"[{low}, {high}]" if high is not None else f">= {low}"
        raise ValueError(f"{name} 必须满足 {bound}，得到 {value!r}")


def _check_int(name: str, value: Any, low: int) -> None:
    """接受整数与整值数值/字符串，拒绝布尔值与非整值（2.5 不静默截断）。"""
    if isinstance(value, bool):
        raise ValueError(f"{name} 必须是整数而不是布尔值，得到 {value!r}")
    num = _as_float(value, default=float("nan"))
    if not math.isfinite(num) or num != int(num) or int(num) < low:
        raise ValueError(f"{name} 必须是 >= {low} 的整数，得到 {value!r}")


#: 默认策略。调用方可以按节点类型各持一份 ``RetryPolicy``，本模块不做映射。
#: 放在校验辅助函数之后定义：``__post_init__`` 依赖它们，先定义会 NameError。
DEFAULT_POLICY = RetryPolicy()


def _normalize_circuit(raw: str) -> tuple:
    """归一熔断状态；返回 (状态, 是否识别成功)。空串视为默认 closed。"""
    key = raw.strip().lower().replace(" ", "_")
    if not key:
        return CIRCUIT_CLOSED, True
    state = _CIRCUIT_ALIASES.get(key)
    if state is None:
        return CIRCUIT_CLOSED, False
    return state, True


def _read_history(history: Any) -> Dict[str, Any]:
    """把任意 history 归一成纯数据；不保留对原对象的任何引用。"""
    data = history if isinstance(history, _MappingABC) else {}
    meta: Dict[str, Any] = {}
    if history is not None and not isinstance(history, _MappingABC):
        meta["history_not_mapping"] = True

    circuit_raw = _as_str(data.get("circuit"), "")
    circuit, known = _normalize_circuit(circuit_raw)
    if not known:
        meta["circuit_unknown"] = circuit_raw

    return {
        "failures": max(0, _as_int(data.get("failures"), 0)),
        "circuit": circuit,
        "circuit_raw": circuit_raw,
        "opened_at": _as_optional_float(data.get("opened_at")),
        "now": _as_optional_float(data.get("now")),
        "half_open_trials": max(0, _as_int(data.get("half_open_trials"), 0)),
        "half_open_successes": max(0, _as_int(data.get("half_open_successes"), 0)),
        "half_open_failures": max(0, _as_int(data.get("half_open_failures"), 0)),
        "meta": meta,
    }


# ── 退避：公式在模块 docstring，evidence 里带齐复算所需的量 ─────
def _backoff(n: int, node_kind: str, attempt: int,
             policy: RetryPolicy) -> tuple:
    """返回 (delay_s, evidence)。``n`` 是连续失败次数（>= 1）。"""
    raw = policy.base_delay_s * (policy.factor ** (n - 1))
    raw = min(max(raw, 0.0), policy.max_delay_s)
    seed_text = f"{node_kind}|{attempt}|{n}"
    seed = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:16], 16)
    unit = random.Random(seed).random()
    ratio = policy.jitter_ratio
    delay = raw * (1.0 - ratio + 2.0 * ratio * unit)
    delay = round(min(max(delay, 0.0), policy.max_delay_s), 6)
    evidence = {
        "backoff_n": n,
        "backoff_raw_s": raw,
        "backoff_seed": seed,
        "backoff_unit": unit,
        "jitter_ratio": ratio,
        "max_delay_s": policy.max_delay_s,
    }
    return delay, evidence


def _mk(action: str, reason: str, node_kind: str, attempt_no: int, wait_s: float,
        facts: Dict[str, Any], **params: Any) -> Decision:
    """组装 Decision；``params`` 是给 i18n 的占位符，允许含 ``attempt`` 等同名键。"""
    return Decision(
        action=action,
        reason=reason,
        attempt=attempt_no,
        node_kind=node_kind,
        delay_s=round(float(wait_s), 6),
        evidence=dict(facts),
        message_key=_MESSAGE_KEYS[reason],
        message_params={k: v for k, v in params.items() if v is not None},
    )


def _decide_open(node_kind: str, attempt: int, facts: Dict[str, Any],
                 policy: RetryPolicy, common: Dict[str, Any]) -> Decision:
    opened_at = facts["opened_at"]
    now = facts["now"]
    probe_index = facts["half_open_trials"] + 1
    if opened_at is None:
        evidence = dict(common, next_circuit=CIRCUIT_HALF_OPEN,
                        opened_at_missing=True, cooldown_s=policy.cooldown_s,
                        probe_index=probe_index)
        return _mk(ACTION_RETRY, REASON_HALF_OPEN_PROBE, node_kind, attempt, 0.0,
                   evidence, node=node_kind, trials=probe_index,
                   max_trials=policy.half_open_trials)

    elapsed = (now - opened_at) if now is not None else 0.0
    remaining = policy.cooldown_s - elapsed
    if remaining > 0:
        evidence = dict(common, next_circuit=CIRCUIT_OPEN,
                        opened_at=opened_at, now=now,
                        remaining_s=round(remaining, 6),
                        cooldown_s=policy.cooldown_s,
                        clock_skew=elapsed < 0.0)
        return _mk(ACTION_OPEN_CIRCUIT, REASON_CIRCUIT_COOLDOWN,
                   node_kind, attempt, 0.0, evidence,
                   remaining=max(remaining, 0.0), cooldown=policy.cooldown_s)

    evidence = dict(common, next_circuit=CIRCUIT_HALF_OPEN,
                    opened_at=opened_at, now=now,
                    cooldown_s=policy.cooldown_s, probe_index=probe_index)
    if facts["half_open_trials"]:
        evidence["stale_half_open_counters"] = facts["half_open_trials"]
    return _mk(ACTION_RETRY, REASON_HALF_OPEN_PROBE, node_kind, attempt, 0.0,
               evidence, node=node_kind, trials=probe_index,
               max_trials=policy.half_open_trials)


def _decide_half_open(node_kind: str, attempt: int, facts: Dict[str, Any],
                      policy: RetryPolicy, common: Dict[str, Any]) -> Decision:
    fails = facts["half_open_failures"]
    succ = facts["half_open_successes"]
    trials = facts["half_open_trials"]
    if fails >= policy.half_open_failure_threshold:
        evidence = dict(common, next_circuit=CIRCUIT_OPEN,
                        half_open_failures=fails,
                        half_open_failure_threshold=policy.half_open_failure_threshold)
        return _mk(ACTION_OPEN_CIRCUIT, REASON_HALF_OPEN_TRIPPED,
                   node_kind, attempt, 0.0, evidence,
                   failures=fails,
                   threshold=policy.half_open_failure_threshold)

    if succ >= policy.half_open_successes:
        evidence = dict(common, next_circuit=CIRCUIT_CLOSED,
                        half_open_successes=succ,
                        half_open_trials=trials)
        return _mk(ACTION_RETRY, REASON_CIRCUIT_RECOVERED, node_kind, attempt,
                   0.0, evidence, successes=succ,
                   required=policy.half_open_successes)

    if trials >= policy.half_open_trials:
        evidence = dict(common, next_circuit=CIRCUIT_OPEN,
                        half_open_trials=trials,
                        half_open_successes=succ,
                        half_open_successes_required=policy.half_open_successes)
        return _mk(ACTION_OPEN_CIRCUIT, REASON_HALF_OPEN_EXHAUSTED,
                   node_kind, attempt, 0.0, evidence,
                   trials=trials, max_trials=policy.half_open_trials,
                   successes=succ, required=policy.half_open_successes)

    probe_index = trials + 1
    evidence = dict(common, next_circuit=CIRCUIT_HALF_OPEN,
                    probe_index=probe_index,
                    half_open_successes=succ,
                    half_open_failures=fails)
    return _mk(ACTION_RETRY, REASON_HALF_OPEN_PROBE, node_kind, attempt, 0.0,
               evidence, node=node_kind, trials=probe_index,
               max_trials=policy.half_open_trials)


def _decide_closed(node_kind: str, attempt: int, facts: Dict[str, Any],
                   policy: RetryPolicy, common: Dict[str, Any]) -> Decision:
    failures = facts["failures"]
    if failures >= policy.failure_threshold:
        evidence = dict(common, next_circuit=CIRCUIT_OPEN,
                        failures=failures,
                        failure_threshold=policy.failure_threshold)
        return _mk(ACTION_OPEN_CIRCUIT, REASON_CIRCUIT_THRESHOLD,
                   node_kind, attempt, 0.0, evidence,
                   failures=failures, threshold=policy.failure_threshold)

    if attempt > policy.max_attempts:
        evidence = dict(common, next_circuit=CIRCUIT_CLOSED,
                        failures=failures, max_attempts=policy.max_attempts)
        return _mk(ACTION_FAIL, REASON_EXHAUSTED, node_kind, attempt, 0.0,
                   evidence, attempt=attempt, max_attempts=policy.max_attempts)

    if failures <= 0:
        evidence = dict(common, next_circuit=CIRCUIT_CLOSED, failures=0)
        return _mk(ACTION_RETRY, REASON_FIRST_ATTEMPT, node_kind, attempt, 0.0,
                   evidence, node=node_kind, attempt=attempt)

    delay, backoff = _backoff(failures, node_kind, attempt, policy)
    evidence = dict(common, **backoff)
    evidence.update({
        "next_circuit": CIRCUIT_CLOSED,
        "failures": failures,
        "failure_threshold": policy.failure_threshold,
        "max_attempts": policy.max_attempts,
    })
    if attempt - 1 != failures:
        evidence["attempt_failures_mismatch"] = attempt - 1 - failures
    return _mk(ACTION_SLEEP, REASON_BACKOFF, node_kind, attempt, delay, evidence,
               node=node_kind, attempt=attempt, failures=failures, delay=delay,
               raw=backoff["backoff_raw_s"], unit=backoff["backoff_unit"])


def decide(node_kind: str, attempt: int, history: Any = None, *,
           policy: Optional[RetryPolicy] = None) -> Decision:
    """节点级纯判定：``retry`` / ``sleep`` / ``fail`` / ``open_circuit``。

    参数
    ----
    node_kind : 节点类型（``tool`` / ``llm`` / ``network`` ...），只用于不可重试
        名单匹配与抖动种子，不做枚举校验（新类型无需改本模块）。
    attempt   : 本次是第几次尝试，从 1 开始；``< 1`` 属于调用方编码错误，抛
        ``ValueError``，不静默纠正。
    history   : 只读快照，字段见模块 docstring；``None`` 等价空快照。
    policy    : 整份策略；``None`` 用 ``DEFAULT_POLICY``。

    返回 ``Decision``；本函数不睡眠、不写状态、不读时钟、不产生任何 I/O。
    """
    pol = policy if policy is not None else DEFAULT_POLICY
    kind = _as_str(node_kind, "")
    attempt_no = _as_int(attempt, 0)
    if (isinstance(attempt, bool) or attempt_no < 1
            or attempt_no != _as_float(attempt, -1.0)):
        raise ValueError(f"attempt 必须是 >= 1 的整数，得到 {attempt!r}")

    facts = _read_history(history)
    common: Dict[str, Any] = {
        "node_kind": kind,
        "attempt": attempt_no,
        "circuit": facts["circuit"],
        "circuit_input": facts["circuit_raw"],
    }
    common.update(facts["meta"])

    if kind in pol.non_retryable_kinds:
        evidence = dict(common, next_circuit=facts["circuit"],
                        non_retryable_kind=kind,
                        non_retryable_configured=sorted(pol.non_retryable_kinds))
        return _mk(ACTION_FAIL, REASON_NOT_RETRYABLE, kind, attempt_no, 0.0,
                   evidence, node=kind)

    if facts["circuit"] == CIRCUIT_OPEN:
        return _decide_open(kind, attempt_no, facts, pol, common)
    if facts["circuit"] == CIRCUIT_HALF_OPEN:
        return _decide_half_open(kind, attempt_no, facts, pol, common)
    return _decide_closed(kind, attempt_no, facts, pol, common)


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改语种文件；``message_key`` 与下表 key 一一对应，10 语种齐全。
#: 参数名在各语种必须一致（测试会按占位符集合校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.retry_policy.reason.first_attempt": {
        "zh": "首次尝试（{node} 第 {attempt} 次），无需退避",
        "en": "First attempt for {node} (attempt {attempt}); no backoff needed",
        "ja": "{node} の初回試行（{attempt} 回目）。バックオフは不要",
        "ko": "{node} 최초 시도({attempt}회차)입니다. 백오프가 필요 없습니다",
        "es": "Primer intento para {node} (intento {attempt}); no se requiere espera",
        "fr": "Premier essai pour {node} (tentative {attempt}) ; aucun délai nécessaire",
        "de": "Erster Versuch für {node} (Versuch {attempt}); kein Backoff nötig",
        "ru": "Первая попытка для {node} (попытка {attempt}); задержка не нужна",
        "pt": "Primeira tentativa para {node} (tentativa {attempt}); sem espera",
        "zh-TW": "首次嘗試（{node} 第 {attempt} 次），無需退避",
    },
    "core.retry_policy.reason.backoff": {
        "zh": "第 {attempt} 次尝试前退避 {delay:.2f}s（原始 {raw:.2f}s，抖动系数 {unit:.3f}，已连续失败 {failures} 次）",
        "en": "Backing off {delay:.2f}s before attempt {attempt} (raw {raw:.2f}s, jitter unit {unit:.3f}, {failures} consecutive failures)",
        "ja": "{attempt} 回目の前に {delay:.2f} 秒待機（元の値 {raw:.2f} 秒、ジッタ係数 {unit:.3f}、連続失敗 {failures} 回）",
        "ko": "{attempt}회차 전에 {delay:.2f}초 대기합니다(원값 {raw:.2f}초, 지터 계수 {unit:.3f}, 연속 실패 {failures}회)",
        "es": "Esperando {delay:.2f}s antes del intento {attempt} (valor base {raw:.2f}s, jitter {unit:.3f}, {failures} fallos consecutivos)",
        "fr": "Attente de {delay:.2f} s avant la tentative {attempt} (valeur brute {raw:.2f} s, jitter {unit:.3f}, {failures} échecs consécutifs)",
        "de": "{delay:.2f}s Wartezeit vor Versuch {attempt} (Rohwert {raw:.2f}s, Jitter-Faktor {unit:.3f}, {failures} Fehlschläge in Folge)",
        "ru": "Ожидание {delay:.2f} с перед попыткой {attempt} (базовое {raw:.2f} с, джиттер {unit:.3f}, неудач подряд: {failures})",
        "pt": "Aguardando {delay:.2f}s antes da tentativa {attempt} (valor bruto {raw:.2f}s, jitter {unit:.3f}, {failures} falhas consecutivas)",
        "zh-TW": "第 {attempt} 次嘗試前退避 {delay:.2f}s（原始 {raw:.2f}s，抖動係數 {unit:.3f}，已連續失敗 {failures} 次）",
    },
    "core.retry_policy.reason.exhausted": {
        "zh": "已用完 {max_attempts} 次尝试，不再重试（当前第 {attempt} 次）",
        "en": "Retry budget exhausted ({attempt}/{max_attempts}); not retrying",
        "ja": "再試行の上限 {max_attempts} 回に達したため、これ以上は再試行しません（現在 {attempt} 回目）",
        "ko": "재시도 한도 {max_attempts}회를 모두 사용해 더 이상 재시도하지 않습니다(현재 {attempt}회차)",
        "es": "Se agotaron los {max_attempts} intentos; no se reintenta (intento actual {attempt})",
        "fr": "Budget de tentatives épuisé ({attempt}/{max_attempts}) ; pas de nouvelle tentative",
        "de": "Wiederholungsbudget erschöpft ({attempt}/{max_attempts}); kein weiterer Versuch",
        "ru": "Лимит попыток исчерпан ({attempt}/{max_attempts}); повторов больше не будет",
        "pt": "Orçamento de tentativas esgotado ({attempt}/{max_attempts}); sem nova tentativa",
        "zh-TW": "已用完 {max_attempts} 次嘗試，不再重試（目前第 {attempt} 次）",
    },
    "core.retry_policy.reason.not_retryable": {
        "zh": "节点类型 {node} 被配置为不可重试，直接失败",
        "en": "Node kind {node} is configured as non-retryable; failing immediately",
        "ja": "ノード種別 {node} は再試行不可に設定されているため、即座に失敗とします",
        "ko": "노드 종류 {node}는 재시도 불가로 설정되어 즉시 실패 처리합니다",
        "es": "El tipo de nodo {node} está marcado como no reintentable; se falla de inmediato",
        "fr": "Le type de nœud {node} est non rejouable ; échec immédiat",
        "de": "Knotentyp {node} ist als nicht wiederholbar konfiguriert; sofortiger Fehlschlag",
        "ru": "Тип узла {node} помечен как неповторяемый; немедленный отказ",
        "pt": "O tipo de nó {node} está marcado como não repetível; falha imediata",
        "zh-TW": "節點類型 {node} 被設定為不可重試，直接失敗",
    },
    "core.retry_policy.reason.circuit_threshold": {
        "zh": "连续失败 {failures} 次已达到熔断阈值 {threshold}，打开熔断",
        "en": "{failures} consecutive failures reached the threshold {threshold}; opening the circuit",
        "ja": "連続失敗 {failures} 回がしきい値 {threshold} に達したため、サーキットを開きます",
        "ko": "연속 실패 {failures}회가 임계값 {threshold}에 도달해 회로를 엽니다",
        "es": "{failures} fallos consecutivos alcanzaron el umbral {threshold}; se abre el circuito",
        "fr": "{failures} échecs consécutifs ont atteint le seuil {threshold} ; ouverture du circuit",
        "de": "{failures} Fehlschläge in Folge erreichten die Schwelle {threshold}; Schaltkreis wird geöffnet",
        "ru": "{failures} неудач подряд достигли порога {threshold}; цепь размыкается",
        "pt": "{failures} falhas consecutivas atingiram o limite {threshold}; abrindo o circuito",
        "zh-TW": "連續失敗 {failures} 次已達到熔斷閾值 {threshold}，開啟熔斷",
    },
    "core.retry_policy.reason.circuit_cooldown": {
        "zh": "熔断仍在冷却期，剩余 {remaining:.2f}s（冷却窗口 {cooldown:.2f}s）",
        "en": "Circuit is cooling down; {remaining:.2f}s left (cooldown {cooldown:.2f}s)",
        "ja": "サーキットは冷却中です。残り {remaining:.2f} 秒（冷却期間 {cooldown:.2f} 秒）",
        "ko": "회로가 냉각 중입니다. 남은 시간 {remaining:.2f}초(냉각 창 {cooldown:.2f}초)",
        "es": "El circuito está en enfriamiento; quedan {remaining:.2f}s (ventana {cooldown:.2f}s)",
        "fr": "Circuit en refroidissement ; {remaining:.2f} s restantes (fenêtre {cooldown:.2f} s)",
        "de": "Schaltkreis kühlt ab; noch {remaining:.2f}s (Abklingzeit {cooldown:.2f}s)",
        "ru": "Цепь остывает; осталось {remaining:.2f} с (окно {cooldown:.2f} с)",
        "pt": "O circuito está em resfriamento; restam {remaining:.2f}s (janela {cooldown:.2f}s)",
        "zh-TW": "熔斷仍在冷卻期，剩餘 {remaining:.2f}s（冷卻視窗 {cooldown:.2f}s）",
    },
    "core.retry_policy.reason.half_open_probe": {
        "zh": "冷却结束，放行第 {trials} 次半开试探（上限 {max_trials} 次）",
        "en": "Cooldown elapsed; allowing half-open probe {trials}/{max_trials}",
        "ja": "冷却が終了したため、半開プローブ {trials}/{max_trials} 回目を許可します",
        "ko": "냉각이 끝나 반개방 탐색 {trials}/{max_trials}회차를 허용합니다",
        "es": "Enfriamiento terminado; se permite la sonda semiableta {trials}/{max_trials}",
        "fr": "Refroidissement terminé ; sonde semi-ouverte {trials}/{max_trials} autorisée",
        "de": "Abklingzeit vorbei; Halboffen-Test {trials}/{max_trials} wird zugelassen",
        "ru": "Ожидание закончилось; разрешён полуоткрытый зонд {trials}/{max_trials}",
        "pt": "Resfriamento concluído; permitindo sonda semiaberta {trials}/{max_trials}",
        "zh-TW": "冷卻結束，放行第 {trials} 次半開試探（上限 {max_trials} 次）",
    },
    "core.retry_policy.reason.half_open_tripped": {
        "zh": "半开试探失败 {failures} 次（阈值 {threshold}），重新打开熔断",
        "en": "Half-open probes failed {failures} time(s) (threshold {threshold}); reopening the circuit",
        "ja": "半開プローブが {failures} 回失敗しました（しきい値 {threshold}）。サーキットを再度開きます",
        "ko": "반개방 탐색이 {failures}회 실패해(임계값 {threshold}) 회로를 다시 엽니다",
        "es": "Las sondas semiabiertas fallaron {failures} vez/veces (umbral {threshold}); se reabre el circuito",
        "fr": "{failures} échec(s) de sonde semi-ouverte (seuil {threshold}) ; réouverture du circuit",
        "de": "Halboffen-Tests {failures} Mal fehlgeschlagen (Schwelle {threshold}); Schaltkreis öffnet erneut",
        "ru": "Полуоткрытых зондов с ошибкой: {failures} (порог {threshold}); цепь снова размыкается",
        "pt": "Sondas semiabertas falharam {failures} vez(es) (limite {threshold}); reabrindo o circuito",
        "zh-TW": "半開試探失敗 {failures} 次（閾值 {threshold}），重新開啟熔斷",
    },
    "core.retry_policy.reason.half_open_exhausted": {
        "zh": "半开试探 {trials} 次已用完且成功 {successes} 次不足 {required} 次，重新打开熔断",
        "en": "Half-open trial budget used up ({trials}); {successes} < {required} successes, reopening the circuit",
        "ja": "半開プローブ {trials} 回を使い切り、成功 {successes} 回が必要な {required} 回に届かないため、再度開きます",
        "ko": "반개방 탐색 {trials}회를 모두 사용했고 성공 {successes}회가 필요치 {required}회에 못 미쳐 회로를 다시 엽니다",
        "es": "Se agotaron {trials} sondas semiabiertas; {successes} < {required} éxitos, se reabre el circuito",
        "fr": "Budget de sondes semi-ouvertes épuisé ({trials}) ; {successes} < {required} succès, réouverture",
        "de": "Halboffen-Tests erschöpft ({trials}); {successes} < {required} Erfolge, Schaltkreis öffnet erneut",
        "ru": "Зонды исчерпаны ({trials}); успехов {successes} < {required}, цепь снова размыкается",
        "pt": "Sondas semiabertas esgotadas ({trials}); {successes} < {required} sucessos, reabrindo o circuito",
        "zh-TW": "半開試探 {trials} 次已用完且成功 {successes} 次不足 {required} 次，重新開啟熔斷",
    },
    "core.retry_policy.reason.circuit_recovered": {
        "zh": "半开阶段已成功 {successes} 次（需要 {required} 次），熔断关闭，恢复重试",
        "en": "Half-open succeeded {successes} time(s) (need {required}); circuit closes, retries resume",
        "ja": "半開で {successes} 回成功しました（必要 {required} 回）。サーキットを閉じ、再試行を再開します",
        "ko": "반개방에서 {successes}회 성공해(필요 {required}회) 회로를 닫고 재시도를 재개합니다",
        "es": "La fase semiableta logró {successes} éxito(s) (se requieren {required}); el circuito se cierra",
        "fr": "{successes} succès en semi-ouvert (requis : {required}) ; le circuit se ferme",
        "de": "{successes} Erfolg(e) im Halboffen-Zustand (benötigt {required}); Schaltkreis schließt",
        "ru": "Успехов в полуоткрытом состоянии: {successes} (нужно {required}); цепь замыкается",
        "pt": "A fase semiaberta obteve {successes} sucesso(s) (necessário {required}); o circuito fecha",
        "zh-TW": "半開階段已成功 {successes} 次（需要 {required} 次），熔斷關閉，恢復重試",
    },
}
