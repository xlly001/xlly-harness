# -*- coding: utf-8 -*-
"""退避节奏与熔断（纯计算）：只算「下一次等多久」与「现在该不该停手」。

定位
----
纯函数、纯标准库。本模块不 ``sleep``、不 ``import time``、不 ``import asyncio``、
不读时钟、不写状态、不产生任何 I/O。调用方把 ``attempt``（第几次尝试）、
``seed`` / ``key``（抖动种子来源）与 ``now_ms``（调用方自己的毫秒时钟）交进来，
本模块只返回整数毫秒与布尔判定。等待、重发、把熔断状态写回，全部由调用方执行。
因此同一输入永远得到同一输出，单测可以把每条分支逐位钉死，也不会出现
「策略库偷偷改了全局状态」的事故。

与既有 ``core/retry_policy.py`` 的分工（可核对的事实）
------------------------------------------------------
``core/retry_policy.py``（L20 线，2026-11-10 时点尚未入库）做的是**节点级调度**：

* 时间单位是**浮点秒**（``base_delay_s`` / ``max_delay_s`` / ``cooldown_s``）；
* 退避结果用 ``round(delay, 6)`` 收尾；
* 抖动用 ``random.Random(seed).random()``，种子由 ``hashlib.sha256`` 截取。

本模块是**纯计算 + 可回放状态序列**的另一套口径：

* 时间单位是**整数毫秒**，退避只用整数幂与 ``//``，全链不出现浮点，不用 ``round()``；
* ``factor`` 用有理数（``factor_num`` / ``factor_den`` 两个整数）表示，避免 ``1.5``
  这类浮点在长链上漂移；
* 抖动由 ``(seed, attempt, key)`` 经 ``hashlib.sha256`` 直接取整，**不使用内置
  ``hash()``**——``PYTHONHASHSEED`` 会让同一参数在不同进程得到不同抖动；
* 状态机是「输入成功/失败序列 → 逐步 ``(step, state, delay_ms, allowed)``」的
  可回放纯函数。

**两条并存期间，本模块不得被接线到 L20 的调用点，接线决策留中央。**

与 ``core/idempotency_ledger.py`` 的边界
----------------------------------------
ledger 回答「**这次能不能重试**」——它只管幂等准入的策略三态（未声明 / 允许 /
拒绝）与在飞判定；本模块回答「**等多久 / 是否熔断**」。本模块**不判断业务上的
可重试性**，只接收调用方给的「可重试」标记。两者互不 import，也不互为前置。

退避公式（可逐位复算）
----------------------
设 ``n = attempt >= 1``，``B = base_ms``，``F = factor_num / factor_den``，
``C = cap_ms``：

    raw_ms = min(B * factor_num ** (n - 1) // factor_den ** (n - 1), C)

``//`` 是整数地板除，先乘后除只做一次，所以结果是「精确有理数的下取整」，
不是逐步舍入的近似。``factor_num == factor_den``（因子 1）时恒为 ``min(B, C)``。

``cap_ms = 0`` 表示**无退避**（每次失败立刻重试）：在重试/熔断场景下等价于忙等。
仅在明确知道重试代价极低（纯本地内存操作）时使用；对网络或磁盘操作，
``cap_ms = 0`` 会退化为忙等重试。

中间量上界（实测）
------------------
``factor_num ** (attempt - 1)`` 是精确大整数：Python 不溢出，只吃位数与时间。
Windows / CPython 3.12.10 实测（``base = 100``、``factor = 3/2``、无抖动）：

* ``attempt = 30``：因子幂 46 bit，单次 ``raw_delay_ms`` 约 0.8 µs；
* ``attempt = 1000``：1584 bit（约 477 位十进制），约 2.6 µs；
* ``attempt = 10000``：15849 bit，约 244 µs；
* ``attempt = 100000``：158495 bit，约 1601 µs。

到这个量级才进入毫秒区间，且耗时随位数超线性增长。本模块设
:data:`MAX_ATTEMPT = 10000`：**它是防呆上界，用于拒绝明显错误的调用参数，
不是性能上界**——``cap_ms`` 生效后真实调用在 ``attempt`` 个位数就被截住，
不会接近此值。超出上限抛 :class:`BackoffAttemptError`（调用参数写错，
不是配置写错，诊断路径与 ``base_ms`` 这类配置错误分开）。

环境注记：模块内部不把 delay 转成字符串，因此不受 ``sys.set_int_max_str_digits``
（Python 3.11+ 默认 4300 位）限制；若调用方要把 delay 写进日志，需注意位数膨胀。

抖动（确定性、可跨进程复现）
----------------------------
宽度 ``W = raw_ms * jitter_num // jitter_den``（``0 <= jitter_num <= jitter_den``），
偏移量：

    digest = sha256(f"{seed}|{attempt}|{key}|{W}").digest()
    offset = int.from_bytes(digest[:8], "big") % (2 * W + 1) - W
    delay  = clamp(raw_ms + offset, 0, C)

即抖动带**在夹紧前**对称落在 ``[raw - W, raw + W]``，最后被 ``[0, C]`` 硬夹一次。
夹紧会带来**单边截断**：当 ``raw + W > C`` 时，上半边（``> C`` 的部分）全部堆到
``C`` 上，实际分布整体偏小，``C`` 处出现一个概率原子。这是设计而非缺陷——抖动
是为了打散重试同步，不是为了保持对称；读代码时不要把 ``[raw - W, raw + W]``
误读成夹紧后的分布。``W == 0`` 时直接返回 ``raw_ms``（不做哈希，省一次摘要）。

熔断三态
--------
``CLOSED``     放行；连续失败达到 ``threshold`` 即转 ``OPEN``。
``OPEN``       冷却窗口 ``cooldown_ms`` 内一律拒绝；冷却结束的下一步转 ``HALF_OPEN``
               并放行**一次**探测。
``HALF_OPEN``  探测成功 → ``CLOSED``（失败计数清零）；探测失败 → 重新 ``OPEN``，
               打开时刻取该步的 ``now_ms``。

``threshold`` 与 ``cooldown_ms`` 都**必须显式传入，没有默认值**：默认值会把
「调用方没想清楚」伪装成「已配置」。``threshold=None`` 抛 :class:`BackoffConfigError`；
``threshold=0`` 是**明确语义**——「第一次失败即熔断」（不是「未设置」）。

状态序列的可回放语义
--------------------
``replay`` 的每一行是 ``(step, state, delay_ms, allowed)``，四个字段的口径固定：

* ``step``      从 1 开始的行号；
* ``state``     **本步判定时所处**的状态（``closed`` / ``open`` / ``half_open``）；
                 冷却到点的 ``OPEN`` 先升为 ``half_open`` 再判定，所以探测步读作
                 ``half_open``；
* ``allowed``   本步是否放行；
* ``delay_ms``  本步**已执行且失败、熔断仍未打开**时，为下一次尝试算出的退避；
                 其余情况（成功 / 已熔断 / 被拒绝 / 半开失败）一律 0。

被拒绝的步（``allowed=False``）**不消费**该步的 ``ok``：调用方本就不该执行，
把它的成功/失败算进计数会让账目失真。

时钟：``now_ms`` 由调用方给，缺省沿用上一步的值（初值 0）。纯 ``bool`` 输入不带
时钟，**只在 ``cooldown_ms == 0`` 时被接受**；``cooldown_ms > 0`` 时传 ``bool`` 直接
抛 :class:`BackoffConfigError`——没有时钟就无从判断冷却是否到点，静默按 0 处理会
得到「永不复位」的假运行结果，比报错危险得多。

多语言
------
本模块不硬编码语种文本：错误与状态提示只带 i18n key 与参数，由 :func:`_t` 取词；
词条未注册时回落到本文件的英文兜底串。词条块见 :data:`I18N_ENTRIES`（10 语种，
占位符跨语种一致）。辅助函数第一个形参叫 ``msg_key`` 而不是 ``key``——本项目踩过
「形参叫 ``key`` + 词条里有 ``{key}`` 占位符」导致 ``got multiple values`` 的坑。

零第三方依赖，四端同一份代码（本批仅 Windows 实跑）。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Iterable, Mapping, NamedTuple, Tuple

__all__ = [
    "SCHEMA",
    "MAX_ATTEMPT",
    "MESSAGE_KEYS",
    "I18N_ENTRIES",
    "CircuitState",
    "BreakerState",
    "ScheduleConfig",
    "Step",
    "BackoffError",
    "BackoffConfigError",
    "BackoffAttemptError",
    "raw_delay_ms",
    "jitter_offset_ms",
    "delay_ms",
    "advance",
    "replay",
    "state_message",
]

#: 口径标识（进日志/快照自证，不参与计算）。
SCHEMA = "xlly.backoff_schedule/1"

#: ``attempt`` 硬上限：防止长任务撞上大整数幂的超线性耗时（见模块 docstring）。
MAX_ATTEMPT = 10000

#: 面向用户文本的 i18n key（代码只交 key，不在此处写语种文本）。
MESSAGE_KEYS = {
    "config": "core.backoff_schedule.error.config",
    "base_zero": "core.backoff_schedule.error.base_zero",
    "attempt": "core.backoff_schedule.error.attempt",
    "clock": "core.backoff_schedule.error.clock",
    "closed": "core.backoff_schedule.circuit.closed",
    "open": "core.backoff_schedule.circuit.open",
    "half_open": "core.backoff_schedule.circuit.half_open",
}


def _t(msg_key: str, fallback: str, **kw: Any) -> str:
    """i18n 取词；key 未注册时回落本文件英文兜底串。

    第一个形参刻意叫 ``msg_key``，不叫 ``key``（见模块 docstring「多语言」）。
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

class BackoffError(ValueError):
    """退避/熔断模块的错误基类。"""


class BackoffConfigError(BackoffError):
    """配置非法（含 ``threshold`` / ``cooldown_ms`` 缺失或越界）。"""


class BackoffAttemptError(BackoffError):
    """``attempt`` 非法（本模块不做静默纠正）。"""


def _config_error(field: str, value: Any, expectation: str) -> BackoffConfigError:
    """构造配置类错误；文本只走 i18n key + 参数。"""
    return BackoffConfigError(_t(
        MESSAGE_KEYS["config"],
        "invalid {field}: {value} (expected {expectation})",
        field=field, value=value, expectation=expectation))


def _require_int(field: str, value: Any, minimum: int,
                 maximum: Any = None) -> int:
    """严格整数校验：``bool`` 与浮点（含 ``2.0``）一律拒绝，不做静默截断。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise _config_error(field, value, "an integer")
    if value < minimum:
        raise _config_error(field, value, ">= %d" % minimum)
    if maximum is not None and value > maximum:
        raise _config_error(field, value, "<= %d" % maximum)
    return int(value)


# ── 状态 ──────────────────────────────────────────────────────────

class CircuitState(str, Enum):
    """熔断三态；值即序列化文本，可直接与字符串比较。"""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(frozen=True)
class BreakerState:
    """某一时刻的熔断器快照（不可变；调用方自己保存与写回）。

    ``opened_at_ms`` 是最近一次转入 ``OPEN`` 的调用方时钟读数。
    """

    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    opened_at_ms: int = 0


# ── 配置 ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ScheduleConfig:
    """退避与熔断的全部参数（不可变；替换整份对象而不是原地改）。

    ``threshold`` 与 ``cooldown_ms`` **没有默认值**，必须显式给出；
    ``threshold=0`` 表示「第一次失败即熔断」。
    """

    base_ms: int              # 首次退避（毫秒）
    factor_num: int           # 有理数因子的分子
    factor_den: int           # 有理数因子的分母
    cap_ms: int               # 单次退避硬上限（0 表示禁止等待）
    threshold: int            # 连续失败达到该值即熔断；0 = 首次失败即熔断
    cooldown_ms: int          # 熔断打开后的冷却窗口
    jitter_num: int = 0       # 抖动带宽的分子（0 = 无抖动）
    jitter_den: int = 1       # 抖动带宽的分母

    def __post_init__(self) -> None:
        """配置错误在构造时炸掉，不让坏参数跑进判定。"""
        if (isinstance(self.base_ms, int) and not isinstance(self.base_ms, bool)
                and self.base_ms == 0):
            raise BackoffConfigError(_t(
                MESSAGE_KEYS["base_zero"],
                "base_ms must not be 0; use cap_ms=0 to mean 'no waiting'"))
        _require_int("base_ms", self.base_ms, 1)
        num = _require_int("factor_num", self.factor_num, 1)
        den = _require_int("factor_den", self.factor_den, 1)
        _require_int("cap_ms", self.cap_ms, 0)
        _require_int("threshold", self.threshold, 0)
        _require_int("cooldown_ms", self.cooldown_ms, 0)
        jnum = _require_int("jitter_num", self.jitter_num, 0)
        jden = _require_int("jitter_den", self.jitter_den, 1)
        if num < den:
            raise _config_error(
                "factor_num/factor_den", "%d/%d" % (num, den), ">= 1")
        if jnum > jden:
            raise _config_error(
                "jitter_num/jitter_den", "%d/%d" % (jnum, jden), "in [0, 1]")


def _require_attempt(attempt: Any) -> int:
    """``attempt`` 必须是 ``1..MAX_ATTEMPT`` 的整数；不静默纠正。"""
    if (isinstance(attempt, bool) or not isinstance(attempt, int)
            or attempt < 1 or attempt > MAX_ATTEMPT):
        raise BackoffAttemptError(_t(
            MESSAGE_KEYS["attempt"],
            "attempt must be an integer in 1..{max_attempt}, got {value}",
            value=attempt, max_attempt=MAX_ATTEMPT))
    return int(attempt)


# ── 退避 ──────────────────────────────────────────────────────────

def raw_delay_ms(attempt: Any, config: ScheduleConfig) -> int:
    """不含抖动的退避：``min(base * F ** (attempt-1), cap)``，整数毫秒。"""
    n = _require_attempt(attempt)
    base = config.base_ms
    if base >= config.cap_ms:
        return config.cap_ms
    if config.factor_num == config.factor_den:
        return base
    exponent = n - 1
    value = (base * pow(config.factor_num, exponent)
             // pow(config.factor_den, exponent))
    return min(value, config.cap_ms)


def jitter_offset_ms(seed: Any, attempt: int, key: str, width_ms: int) -> int:
    """确定性抖动偏移：只由 ``(seed, attempt, key, width_ms)`` 决定。

    **不用内置 ``hash()``**：``PYTHONHASHSEED`` 会让同一参数在不同进程得到不同
    结果；``hashlib.sha256`` 的摘要跨进程稳定。
    """
    width = _require_int("width_ms", width_ms, 0)
    if width == 0:
        return 0
    text = "%r|%d|%s|%d" % (seed, attempt, key, width)
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % (2 * width + 1) - width


def delay_ms(attempt: Any, seed: Any, key: str, config: ScheduleConfig) -> int:
    """一次尝试的最终退避（整数毫秒）：指数退避 + 确定性抖动 + 硬夹。"""
    raw = raw_delay_ms(attempt, config)
    width = raw * config.jitter_num // config.jitter_den
    offset = jitter_offset_ms(seed, int(attempt), key, width)
    return max(0, min(raw + offset, config.cap_ms))


# ── 状态机 ────────────────────────────────────────────────────────

class Step(NamedTuple):
    """可回放序列的一行；与普通元组 ``(step, state, delay_ms, allowed)`` 相等。"""

    step: int
    state: str
    delay_ms: int
    allowed: bool


def _read_step(raw: Any) -> Tuple[bool, Any]:
    """把一步输入归一成 ``(ok, now_ms)``；``now_ms`` 为 ``None`` 表示沿用上一步。"""
    if isinstance(raw, bool):
        return raw, None
    now: Any = None
    if isinstance(raw, Mapping):
        if "ok" not in raw:
            raise _config_error("step", raw, "a mapping with an 'ok' key")
        ok = raw.get("ok")
        now = raw.get("now_ms")
    elif isinstance(raw, (tuple, list)) and len(raw) == 2:
        ok, now = raw[0], raw[1]
    else:
        raise _config_error(
            "step", raw, "a bool, a (ok, now_ms) pair, or a mapping")
    if not isinstance(ok, bool):
        raise _config_error("step.ok", ok, "a bool")
    if now is not None:
        now = _require_int("step.now_ms", now, 0)
    return ok, now


def advance(state: BreakerState, ok: bool, now_ms: Any,
            config: ScheduleConfig, *, seed: Any = 0,
            key: str = "") -> Tuple[BreakerState, int]:
    """处理一步已执行的结果，返回 ``(新状态, 下一次退避毫秒)``。

    调用方必须先自行确认该步被放行；本函数不重复做熔断放行判定。
    """
    if not isinstance(ok, bool):
        raise _config_error("ok", ok, "a bool")
    now = _require_int("now_ms", now_ms, 0)
    current = state.state
    if current is CircuitState.HALF_OPEN:
        if ok:
            return BreakerState(CircuitState.CLOSED), 0
        return BreakerState(CircuitState.OPEN, 0, now), 0
    if ok:
        return BreakerState(CircuitState.CLOSED), 0
    failures = state.consecutive_failures + 1
    if failures >= config.threshold:
        return BreakerState(CircuitState.OPEN, failures, now), 0
    return (BreakerState(CircuitState.CLOSED, failures),
            delay_ms(failures, seed, key, config))


def replay(config: ScheduleConfig, steps: Iterable[Any], *,
           seed: Any = 0, key: str = "") -> Tuple[Step, ...]:
    """回放成功/失败序列，返回逐步 ``(step, state, delay_ms, allowed)``。

    行语义见模块 docstring「状态序列的可回放语义」；被拒绝的步不消费 ``ok``。
    """
    state = BreakerState()
    clock = 0
    rows = []
    for index, raw in enumerate(steps, 1):
        ok, now = _read_step(raw)
        if now is None and config.cooldown_ms > 0:
            raise BackoffConfigError(_t(
                MESSAGE_KEYS["clock"],
                "cooldown_ms={cooldown_ms} requires now_ms; "
                "bool steps carry no clock",
                cooldown_ms=config.cooldown_ms))
        if now is not None:
            clock = now
        if (state.state is CircuitState.OPEN
                and clock - state.opened_at_ms >= config.cooldown_ms):
            state = BreakerState(
                CircuitState.HALF_OPEN, 0, state.opened_at_ms)
        if state.state is CircuitState.OPEN:
            rows.append(Step(index, CircuitState.OPEN.value, 0, False))
            continue
        decision = state.state
        state, wait = advance(state, ok, clock, config, seed=seed, key=key)
        rows.append(Step(index, decision.value, wait, True))
    return tuple(rows)


# ── 状态提示（i18n 消费方）───────────────────────────────────────

_FALLBACK_TEXT = {
    "closed": "circuit is closed; requests are allowed",
    "open": "circuit is open; retry in {remaining_ms} ms",
    "half_open": "circuit is half-open; one probe is allowed "
                 "(cooldown {cooldown_ms} ms)",
}


def state_message(state_value: Any, **params: Any) -> str:
    """把熔断状态转成 i18n 文案；本模块不产出自然语言字面量。"""
    name = state_value.value if isinstance(state_value, CircuitState) \
        else str(state_value)
    msg_key = MESSAGE_KEYS.get(name, MESSAGE_KEYS["closed"])
    fallback = _FALLBACK_TEXT.get(name, _FALLBACK_TEXT["closed"])
    return _t(msg_key, fallback, **params)


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改语种文件；上表 ``MESSAGE_KEYS`` 与本表 key 一一对应，10 语种齐全。
#: 参数名在各语种必须一致（测试按占位符集合校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.backoff_schedule.error.config": {
        "zh": "配置项 {field} 非法：{value}（期望 {expectation}）",
        "en": "invalid {field}: {value} (expected {expectation})",
        "ja": "設定項目 {field} が不正です：{value}（期待値 {expectation}）",
        "ko": "설정 항목 {field}이(가) 잘못되었습니다: {value} (기대값 {expectation})",
        "es": "Campo {field} no válido: {value} (se esperaba {expectation})",
        "fr": "Champ {field} invalide : {value} (attendu {expectation})",
        "de": "Ungültiges Feld {field}: {value} (erwartet {expectation})",
        "ru": "Недопустимое поле {field}: {value} (ожидается {expectation})",
        "pt": "Campo {field} inválido: {value} (esperado {expectation})",
        "zh-TW": "設定項 {field} 非法：{value}（期望 {expectation}）",
    },
    "core.backoff_schedule.error.base_zero": {
        "zh": "base_ms 不能为 0；若要表达「无等待」，请设 cap_ms=0",
        "en": "base_ms must not be 0; use cap_ms=0 to mean 'no waiting'",
        "ja": "base_ms は 0 にできません。「待たない」を表すには cap_ms=0 を設定してください",
        "ko": "base_ms는 0일 수 없습니다. '대기 없음'을 뜻하려면 cap_ms=0을 설정하세요",
        "es": "base_ms no puede ser 0; use cap_ms=0 para indicar 'sin espera'",
        "fr": "base_ms ne peut pas être 0 ; utilisez cap_ms=0 pour signifier "
              "« aucune attente »",
        "de": "base_ms darf nicht 0 sein; setzen Sie cap_ms=0 für "
              "„kein Warten“",
        "ru": "base_ms не может быть 0; чтобы задать «без ожидания», "
              "укажите cap_ms=0",
        "pt": "base_ms não pode ser 0; use cap_ms=0 para indicar 'sem espera'",
        "zh-TW": "base_ms 不能為 0；若要表達「無等待」，請設 cap_ms=0",
    },
    "core.backoff_schedule.error.attempt": {
        "zh": "attempt 必须是 1..{max_attempt} 的整数，得到 {value}",
        "en": "attempt must be an integer in 1..{max_attempt}, got {value}",
        "ja": "attempt は 1..{max_attempt} の整数である必要があります（実際は {value}）",
        "ko": "attempt는 1..{max_attempt} 범위의 정수여야 합니다(입력값 {value})",
        "es": "attempt debe ser un entero en 1..{max_attempt}, se recibió {value}",
        "fr": "attempt doit être un entier dans 1..{max_attempt}, reçu {value}",
        "de": "attempt muss eine Ganzzahl in 1..{max_attempt} sein, erhalten {value}",
        "ru": "attempt должен быть целым числом в диапазоне 1..{max_attempt}, получено {value}",
        "pt": "attempt deve ser um inteiro em 1..{max_attempt}, recebido {value}",
        "zh-TW": "attempt 必須是 1..{max_attempt} 的整數，得到 {value}",
    },
    "core.backoff_schedule.error.clock": {
        "zh": "冷却期 {cooldown_ms} 毫秒需要 now_ms；纯 bool 步骤不带时钟",
        "en": "cooldown_ms={cooldown_ms} requires now_ms; "
              "bool steps carry no clock",
        "ja": "冷却期間 {cooldown_ms} ミリ秒には now_ms が必要です（bool のステップは時計を持ちません）",
        "ko": "냉각 기간 {cooldown_ms}밀리초에는 now_ms가 필요합니다(bool 단계에는 시계가 없음)",
        "es": "cooldown_ms={cooldown_ms} requiere now_ms; "
              "los pasos bool no llevan reloj",
        "fr": "cooldown_ms={cooldown_ms} exige now_ms ; "
              "les étapes bool n'ont pas d'horloge",
        "de": "cooldown_ms={cooldown_ms} erfordert now_ms; "
              "bool-Schritte haben keine Uhr",
        "ru": "cooldown_ms={cooldown_ms} требует now_ms; "
              "шаги bool не несут часов",
        "pt": "cooldown_ms={cooldown_ms} exige now_ms; "
              "etapas bool não trazem relógio",
        "zh-TW": "冷卻期 {cooldown_ms} 毫秒需要 now_ms；純 bool 步驟不帶時鐘",
    },
    "core.backoff_schedule.circuit.closed": {
        "zh": "熔断已关闭，请求放行",
        "en": "circuit is closed; requests are allowed",
        "ja": "サーキットは閉じています。リクエストは許可されます",
        "ko": "회로가 닫혀 있어 요청이 허용됩니다",
        "es": "El circuito está cerrado; las solicitudes se permiten",
        "fr": "Le circuit est fermé ; les requêtes sont autorisées",
        "de": "Schaltkreis geschlossen; Anfragen sind erlaubt",
        "ru": "Цепь замкнута; запросы разрешены",
        "pt": "O circuito está fechado; as solicitações são permitidas",
        "zh-TW": "熔斷已關閉，請求放行",
    },
    "core.backoff_schedule.circuit.open": {
        "zh": "熔断已打开，请等待 {remaining_ms} 毫秒后重试",
        "en": "circuit is open; retry in {remaining_ms} ms",
        "ja": "サーキットが開いています。{remaining_ms} ミリ秒後に再試行してください",
        "ko": "회로가 열려 있습니다. {remaining_ms}밀리초 후에 재시도하세요",
        "es": "El circuito está abierto; reintente en {remaining_ms} ms",
        "fr": "Le circuit est ouvert ; réessayez dans {remaining_ms} ms",
        "de": "Schaltkreis offen; erneut versuchen in {remaining_ms} ms",
        "ru": "Цепь разомкнута; повторите через {remaining_ms} мс",
        "pt": "O circuito está aberto; tente novamente em {remaining_ms} ms",
        "zh-TW": "熔斷已開啟，請等待 {remaining_ms} 毫秒後重試",
    },
    "core.backoff_schedule.circuit.half_open": {
        "zh": "熔断处于半开，放行一次探测（冷却窗口 {cooldown_ms} 毫秒）",
        "en": "circuit is half-open; one probe is allowed "
              "(cooldown {cooldown_ms} ms)",
        "ja": "サーキットは半開です。プローブを 1 回許可します（冷却期間 {cooldown_ms} ミリ秒）",
        "ko": "회로가 반개방 상태입니다. 탐색 1회를 허용합니다(냉각 창 {cooldown_ms}밀리초)",
        "es": "El circuito está semiabierto; se permite una sonda "
              "(ventana {cooldown_ms} ms)",
        "fr": "Le circuit est semi-ouvert ; une sonde est autorisée "
              "(fenêtre {cooldown_ms} ms)",
        "de": "Schaltkreis halboffen; ein Test ist erlaubt "
              "(Abklingzeit {cooldown_ms} ms)",
        "ru": "Цепь полуоткрыта; разрешён один зонд "
              "(окно {cooldown_ms} мс)",
        "pt": "O circuito está semiaberto; uma sonda é permitida "
              "(janela {cooldown_ms} ms)",
        "zh-TW": "熔斷處於半開，放行一次試探（冷卻視窗 {cooldown_ms} 毫秒）",
    },
}
