# -*- coding: utf-8 -*-
"""跨主体的失败计数 + 冷却窗口台账（只记账、只判状态，不发明退避公式）。

定位
----
本模块回答两个问题：

1. **某主体现在能不能重试**——``status(subject, now)`` 返回三态之一；
2. **失败与成功怎么记**——``record_failure`` 累加计数并写冷却窗口，
   ``reset`` 把连续失败清零。

它**不**计算退避：没有指数、没有抖动、没有随机数。冷却秒数 ``cooldown_s``
由调用方显式传入，模块只负责把它记在条目上并按 ``now`` 判断是否到期。这样
同一串输入永远得到同一串状态，事故可以按日志重放。

与 ``core/checkpoint_store.py``、``core/tool_result_cache.py`` **没有任何
依赖**，也不落盘：台账完全在内存里，生命周期由持有它的调用方决定。

三态（互斥，不允许用 ``None`` 兼任）
------------------------------------
``unseen``   从未记录过失败；``consecutive`` / ``total`` 都是 0。
``cooling``  有失败记录且冷却未到期；``remaining_s`` 是剩余秒数（> 0）。
``ready``    有失败记录且冷却已到期；可以重试。

``cooldown_s=0`` 与「从未记录」是**两件事**：前者是「记过一次失败，立刻可
重试」（``ready``），后者是 ``unseen``。用 ``cooldown_s=0`` 记一条，再查同一
主体，必须得到 ``ready`` 而不是 ``unseen``。

判定失败（例如时钟回拨、参数类型不对）时 ``state`` 取 ``invalid``。
``invalid`` **不属于三态**，:data:`STATES` 里没有它，专门用来避免把「无法
判定」伪装成三态中的某一个。

``invalid`` 只出现在 :meth:`FailureLedger.status` 与写操作的**结论字段**里，
不会写进任何条目，也不会出现在 :meth:`FailureLedger.snapshot` 的条目中：
快照只存事实（计数、时间、原因、reset 历史），状态是查询时按 ``now`` 现算
的。渲染方要展示状态，应遍历 ``subjects()`` / 快照键并对每个主体调用
``status(subject, now)``，不能指望条目里存着一个可以直接遍历的 ``state``。

两个计数
--------
``consecutive``  连续失败次数；``reset`` 清零。
``total``        累计失败次数；**永不**因成功而归零。

``reset(subject, reason_code)`` 只清 ``consecutive`` 与冷却窗口，保留
``total``，并把 ``reason_code`` 追加进该条目的 ``resets`` 历史。这样「失败
3 次 → 成功 1 次」之后 ``consecutive == 0`` 而 ``total == 3``。

时间注入
--------
``now`` 是必填参数，模块内部**不 import ``time``**，也不调用任何取时函数
（wall clock 与 monotonic 都不读）。没有 ``now`` 就无法判断冷却是否到期；
替调用方读时钟等于把不可复现伪装成事实。

``now < entry.last_at`` 视为时钟回拨：返回结构化错误码
``clock_backwards``，**不写入任何状态**、不把 ``cooldown_until`` 改成过去。

类型严格
--------
``attempts`` / ``consecutive`` / ``total`` / ``cooldown_s`` /
``empty_before_s`` 必须是 ``int``，并且**拒绝 ``bool``**——``True`` 是
``int`` 的子类，不显式排除就会被当成 1。浮点（``1.0``）、数字字符串
（``"5"``）、``NaN``、``inf`` 一律拒绝，错误码分别落到对应字段上。

国际化边界
----------
模块不产出自然语言，只给机器码 + ``message_key`` + ``message_params``。
文件末尾的 :data:`I18N_ENTRIES` 是待并入 ``xlly_harness/i18n.py`` 与
``i18n_data/*.py`` 的词条块（本批不改任何 i18n 文件），10 个预设语种齐全，
占位符跨语种一致。``format_message`` 的第一个形参故意叫 ``msg_key`` 而不是
``key``，原因见该函数 docstring。

零第三方依赖，纯标准库；本批仅 Windows 实跑。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Tuple

__all__ = [
    "STATE_UNSEEN", "STATE_COOLING", "STATE_READY", "STATE_INVALID", "STATES",
    "REASON_UNSEEN", "REASON_COOLING", "REASON_READY",
    "REASON_RECORDED", "REASON_RESET", "REASON_PRUNED",
    "REASON_CLOCK_BACKWARDS", "REASON_BAD_SUBJECT", "REASON_BAD_REASON_CODE",
    "REASON_BAD_ATTEMPTS", "REASON_BAD_COOLDOWN_S", "REASON_BAD_CONSECUTIVE",
    "REASON_BAD_TOTAL", "REASON_BAD_NOW", "REASON_BAD_EMPTY_BEFORE_S",
    "REASON_EMPTY_BEFORE_S_REQUIRED",
    "LANG_KEYS", "LedgerConfigError", "ResetRecord", "FailureEntry", "Status",
    "LedgerResult", "PruneResult", "FailureLedger", "format_message",
    "I18N_ENTRIES",
]

# ── 三态：只允许这三个进 Status.state；invalid 不属于三态 ─────────
STATE_UNSEEN = "unseen"
STATE_COOLING = "cooling"
STATE_READY = "ready"
STATE_INVALID = "invalid"
STATES = (STATE_UNSEEN, STATE_COOLING, STATE_READY)

# ── 稳定机器码：可断言、可写日志，不是给用户看的文案 ─────────────
REASON_UNSEEN = "unseen"
REASON_COOLING = "cooling"
REASON_READY = "ready"
REASON_RECORDED = "recorded"
REASON_RESET = "reset"
REASON_PRUNED = "pruned"

REASON_CLOCK_BACKWARDS = "clock_backwards"
REASON_BAD_SUBJECT = "bad_subject"
REASON_BAD_REASON_CODE = "bad_reason_code"
REASON_BAD_ATTEMPTS = "bad_attempts"
REASON_BAD_COOLDOWN_S = "bad_cooldown_s"
REASON_BAD_CONSECUTIVE = "bad_consecutive"
REASON_BAD_TOTAL = "bad_total"
REASON_BAD_NOW = "bad_now"
REASON_BAD_EMPTY_BEFORE_S = "bad_empty_before_s"
REASON_EMPTY_BEFORE_S_REQUIRED = "empty_before_s_required"

REASON_CODES = (
    REASON_UNSEEN, REASON_COOLING, REASON_READY, REASON_RECORDED,
    REASON_RESET, REASON_PRUNED, REASON_CLOCK_BACKWARDS, REASON_BAD_SUBJECT,
    REASON_BAD_REASON_CODE, REASON_BAD_ATTEMPTS, REASON_BAD_COOLDOWN_S,
    REASON_BAD_CONSECUTIVE, REASON_BAD_TOTAL, REASON_BAD_NOW,
    REASON_BAD_EMPTY_BEFORE_S, REASON_EMPTY_BEFORE_S_REQUIRED,
)

#: 语种键与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 完全一致（含 ``zh-TW``）。
LANG_KEYS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

_MESSAGE_KEYS = {
    REASON_UNSEEN: "core.failure_ledger.state.unseen",
    REASON_COOLING: "core.failure_ledger.state.cooling",
    REASON_READY: "core.failure_ledger.state.ready",
    REASON_RECORDED: "core.failure_ledger.reason.recorded",
    REASON_RESET: "core.failure_ledger.reason.reset",
    REASON_PRUNED: "core.failure_ledger.reason.pruned",
    REASON_CLOCK_BACKWARDS: "core.failure_ledger.error.clock_backwards",
    REASON_BAD_SUBJECT: "core.failure_ledger.error.bad_subject",
    REASON_BAD_REASON_CODE: "core.failure_ledger.error.bad_reason_code",
    REASON_BAD_ATTEMPTS: "core.failure_ledger.error.bad_attempts",
    REASON_BAD_COOLDOWN_S: "core.failure_ledger.error.bad_cooldown_s",
    REASON_BAD_CONSECUTIVE: "core.failure_ledger.error.bad_consecutive",
    REASON_BAD_TOTAL: "core.failure_ledger.error.bad_total",
    REASON_BAD_NOW: "core.failure_ledger.error.bad_now",
    REASON_BAD_EMPTY_BEFORE_S: "core.failure_ledger.error.bad_empty_before_s",
    REASON_EMPTY_BEFORE_S_REQUIRED:
        "core.failure_ledger.error.empty_before_s_required",
}


class LedgerConfigError(ValueError):
    """类型级配置错误：只带机器码与原始值，不拼自然语言句子。

    只在直接构造 :class:`FailureEntry`（或 ``dataclasses.replace`` 它）时
    抛出；台账的公开方法一律把同类问题折成 ``ok=False`` 的结构化结果，
    不让异常穿过调用边界。
    """

    def __init__(self, reason: str, value: Any = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.value = value

    def __str__(self) -> str:  # pragma: no cover - 仅调试输出
        return "%s: %r" % (self.reason, self.value)


# ── 入参校验：返回空串表示通过，否则返回稳定错误码 ───────────────
def _text_error(field_name: str, value: Any) -> str:
    """非空 ``str`` 校验；只判类型与是否全空白，不做任何改写。"""
    if isinstance(value, str) and value.strip():
        return ""
    return "bad_" + field_name


def _int_error(field_name: str, value: Any, minimum: int = 0) -> str:
    """``int`` 校验：拒绝 ``bool``、浮点、数字字符串，并检查下界。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return "bad_" + field_name
    if value < minimum:
        return "bad_" + field_name
    return ""


def _now_error(value: Any) -> str:
    """``now`` 校验：接受有限的 ``int`` / ``float``，拒绝 ``bool`` / ``NaN`` / ``inf``。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return REASON_BAD_NOW
    if not math.isfinite(float(value)):
        return REASON_BAD_NOW
    return ""


def _raise_if(reason: str, value: Any) -> None:
    if reason:
        raise LedgerConfigError(reason, value)


@dataclass(frozen=True)
class ResetRecord:
    """一次 ``reset`` 的历史记录：谁按什么原因清零、清掉了多少次连续失败。"""

    reason_code: str
    cleared_consecutive: int

    def __post_init__(self) -> None:
        _raise_if(_text_error("reason_code", self.reason_code), self.reason_code)
        _raise_if(_int_error("cleared_consecutive", self.cleared_consecutive),
                  self.cleared_consecutive)

    def to_dict(self) -> Dict[str, Any]:
        """固定字段顺序的新字典，供 ``snapshot`` 逐字节稳定输出。"""
        return {
            "reason_code": self.reason_code,
            "cleared_consecutive": self.cleared_consecutive,
        }


@dataclass(frozen=True)
class FailureEntry:
    """一个主体的失败台账条目（不可变；更新靠整体替换，不原地改）。"""

    subject: str
    consecutive: int
    total: int
    last_at: float
    cooldown_s: int
    cooldown_until: float
    reason_code: str
    resets: Tuple[ResetRecord, ...] = ()

    def __post_init__(self) -> None:
        _raise_if(_text_error("subject", self.subject), self.subject)
        _raise_if(_text_error("reason_code", self.reason_code), self.reason_code)
        _raise_if(_int_error("consecutive", self.consecutive), self.consecutive)
        _raise_if(_int_error("total", self.total), self.total)
        _raise_if(_int_error("cooldown_s", self.cooldown_s), self.cooldown_s)
        _raise_if(_now_error(self.last_at), self.last_at)
        _raise_if(_now_error(self.cooldown_until), self.cooldown_until)

    def to_dict(self) -> Dict[str, Any]:
        """固定字段顺序的新字典；``resets`` 按追加顺序输出。"""
        return {
            "subject": self.subject,
            "consecutive": self.consecutive,
            "total": self.total,
            "last_at": self.last_at,
            "cooldown_s": self.cooldown_s,
            "cooldown_until": self.cooldown_until,
            "reason_code": self.reason_code,
            "resets": [item.to_dict() for item in self.resets],
        }


@dataclass(frozen=True)
class Status:
    """``status`` 的结构化结果：三态之一，或无法判定时的 ``invalid``。"""

    subject: str
    state: str
    reason: str
    ok: bool = True
    remaining_s: Optional[float] = None
    consecutive: int = 0
    total: int = 0
    last_at: Optional[float] = None
    cooldown_s: Optional[int] = None
    cooldown_until: Optional[float] = None
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LedgerResult:
    """写操作（``record_failure`` / ``reset``）的结构化结果。"""

    ok: bool
    action: str
    state: str
    reason: str
    subject: str = ""
    entry: Optional[FailureEntry] = None
    changed: bool = False
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PruneResult:
    """``prune`` 的结果：``removed`` 是被删条目**本身**，不是计数。"""

    ok: bool
    reason: str
    removed: Tuple[FailureEntry, ...] = ()
    remaining_entries: int = 0
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)


#: ``prune`` 的「没传」哨兵：与显式 ``0`` 必须区分。
_UNSET = object()


def _prunable(entry: FailureEntry, now_f: float, empty_before_s: int) -> bool:
    """条目是否满足清理条件：**冷却期一律不清理**，且空闲时间必须足够。

    两个条件方向相反：``empty_before_s`` 说「旧了就清」，冷却期说「刚失败
    要留着」。所以这里先判冷却：``cooldown_until > now`` 直接返回 ``False``。
    若在冷却期把条目删掉，``status`` 会从 ``cooling`` 退回 ``unseen``，语义
    变成「这个主体从来没失败过」——台账忘记失败比台账报错更难查，因为没
    有任何痕迹可以比对。
    """
    if now_f < float(entry.cooldown_until):
        return False
    return now_f - float(entry.last_at) >= empty_before_s


def _status_error(subject: str, reason: str, value: Any) -> Status:
    """组装 ``invalid`` 状态；``invalid`` 不在 :data:`STATES` 里。"""
    return Status(
        subject=subject,
        state=STATE_INVALID,
        reason=reason,
        ok=False,
        message_key=_MESSAGE_KEYS[reason],
        message_params={"value": repr(value)},
        evidence={"invalid_input": repr(value)},
    )


def _ledger_error(action: str, subject: str, reason: str,
                  value: Any) -> LedgerResult:
    """组装写操作的类型错误结果；不改台账。"""
    return LedgerResult(
        ok=False,
        action=action,
        state=STATE_INVALID,
        reason=reason,
        subject=subject if isinstance(subject, str) else "",
        entry=None,
        changed=False,
        message_key=_MESSAGE_KEYS[reason],
        message_params={"value": repr(value)},
        evidence={"invalid_input": repr(value)},
    )


def _clock_backwards_result(action: str, subject: str, now_f: float,
                            entry: FailureEntry) -> LedgerResult:
    """时钟回拨：返回错误码，保持条目原样。"""
    last_at = float(entry.last_at)
    return LedgerResult(
        ok=False,
        action=action,
        state=STATE_INVALID,
        reason=REASON_CLOCK_BACKWARDS,
        subject=subject,
        entry=entry,
        changed=False,
        message_key=_MESSAGE_KEYS[REASON_CLOCK_BACKWARDS],
        message_params={"now": now_f, "last_at": last_at},
        evidence={"now": now_f, "last_at": last_at},
    )


class FailureLedger:
    """内存台账：``subject -> FailureEntry``。

    线程安全**不做承诺**（本批不加锁）：调用方若跨线程共享，请自己串行化。
    模块无 I/O、无全局状态，实例之间互不影响。
    """

    def __init__(self) -> None:
        self._entries: Dict[str, FailureEntry] = {}

    def __len__(self) -> int:
        return len(self._entries)

    def subjects(self) -> Tuple[str, ...]:
        """按字符串排序的主体列表；不暴露内部字典。"""
        return tuple(sorted(self._entries))

    # ── 查询 ───────────────────────────────────────────────────
    def status(self, subject: str, now: float) -> Status:
        """查询主体的三态；``now`` 必填，模块不读时钟。

        ``cooling`` 带 ``remaining_s > 0``；``ready`` 的 ``remaining_s`` 为
        ``0.0``；``unseen`` 的 ``remaining_s`` 为 ``None``（语义是「没有冷却
        这回事」，不是「剩余 0 秒」）。
        """
        err = _text_error("subject", subject)
        if err:
            return _status_error(subject if isinstance(subject, str) else "",
                                 err, subject)
        err = _now_error(now)
        if err:
            return _status_error(subject, err, now)

        now_f = float(now)
        entry = self._entries.get(subject)
        if entry is None:
            return Status(
                subject=subject,
                state=STATE_UNSEEN,
                reason=REASON_UNSEEN,
                ok=True,
                remaining_s=None,
                message_key=_MESSAGE_KEYS[REASON_UNSEEN],
                message_params={"subject": subject},
                evidence={"recorded": False},
            )

        last_at = float(entry.last_at)
        if now_f < last_at:
            return Status(
                subject=subject,
                state=STATE_INVALID,
                reason=REASON_CLOCK_BACKWARDS,
                ok=False,
                consecutive=entry.consecutive,
                total=entry.total,
                last_at=last_at,
                cooldown_s=entry.cooldown_s,
                cooldown_until=float(entry.cooldown_until),
                message_key=_MESSAGE_KEYS[REASON_CLOCK_BACKWARDS],
                message_params={"now": now_f, "last_at": last_at},
                evidence={"now": now_f, "last_at": last_at},
            )

        remaining = float(entry.cooldown_until) - now_f
        if remaining > 0:
            return Status(
                subject=subject,
                state=STATE_COOLING,
                reason=REASON_COOLING,
                ok=True,
                remaining_s=remaining,
                consecutive=entry.consecutive,
                total=entry.total,
                last_at=last_at,
                cooldown_s=entry.cooldown_s,
                cooldown_until=float(entry.cooldown_until),
                message_key=_MESSAGE_KEYS[REASON_COOLING],
                message_params={
                    "subject": subject,
                    "remaining": remaining,
                    "consecutive": entry.consecutive,
                    "total": entry.total,
                },
                evidence={
                    "now": now_f,
                    "last_at": last_at,
                    "cooldown_s": entry.cooldown_s,
                },
            )
        return Status(
            subject=subject,
            state=STATE_READY,
            reason=REASON_READY,
            ok=True,
            remaining_s=0.0,
            consecutive=entry.consecutive,
            total=entry.total,
            last_at=last_at,
            cooldown_s=entry.cooldown_s,
            cooldown_until=float(entry.cooldown_until),
            message_key=_MESSAGE_KEYS[REASON_READY],
            message_params={
                "subject": subject,
                "consecutive": entry.consecutive,
                "total": entry.total,
            },
            evidence={
                "now": now_f,
                "last_at": last_at,
                "cooldown_s": entry.cooldown_s,
            },
        )

    # ── 记账 ───────────────────────────────────────────────────
    def record_failure(self, subject: str, now: float, *, cooldown_s: int = 0,
                       attempts: int = 1,
                       reason_code: str = "failure") -> LedgerResult:
        """记一次（或 ``attempts`` 次）失败；``cooldown_s`` 由调用方决定。

        ``consecutive`` 与 ``total`` 同时增加 ``attempts``；冷却窗口从
        ``now`` 重新计时。``now < entry.last_at`` 返回 ``clock_backwards``，
        台账保持不变。
        """
        checks = (
            (_text_error("subject", subject), subject),
            (_text_error("reason_code", reason_code), reason_code),
            (_now_error(now), now),
            (_int_error("cooldown_s", cooldown_s), cooldown_s),
            (_int_error("attempts", attempts, minimum=1), attempts),
        )
        for err, value in checks:
            if err:
                return _ledger_error("record_failure",
                                     subject if isinstance(subject, str) else "",
                                     err, value)

        now_f = float(now)
        entry = self._entries.get(subject)
        if entry is not None and now_f < float(entry.last_at):
            return _clock_backwards_result("record_failure", subject, now_f, entry)

        base_consecutive = entry.consecutive if entry is not None else 0
        base_total = entry.total if entry is not None else 0
        new_entry = FailureEntry(
            subject=subject,
            consecutive=base_consecutive + attempts,
            total=base_total + attempts,
            last_at=now_f,
            cooldown_s=cooldown_s,
            cooldown_until=now_f + cooldown_s,
            reason_code=reason_code,
            resets=entry.resets if entry is not None else (),
        )
        self._entries[subject] = new_entry

        state = STATE_READY if cooldown_s == 0 else STATE_COOLING
        return LedgerResult(
            ok=True,
            action="record_failure",
            state=state,
            reason=REASON_RECORDED,
            subject=subject,
            entry=new_entry,
            changed=True,
            message_key=_MESSAGE_KEYS[REASON_RECORDED],
            message_params={
                "subject": subject,
                "consecutive": new_entry.consecutive,
                "total": new_entry.total,
                "cooldown": new_entry.cooldown_s,
            },
            evidence={
                "now": now_f,
                "attempts": attempts,
                "cooldown_s": cooldown_s,
                "reason_code": reason_code,
            },
        )

    def reset(self, subject: str, reason_code: str) -> LedgerResult:
        """成功一次：``consecutive`` 归零、冷却清除，``total`` 保留。

        ``reason_code`` 追加进条目的 ``resets`` 历史。对**未记录过**的主体是
        无害空操作（返回 ``unseen``，不凭空建档）；对已经清零的条目再次
        ``reset`` 不追加重复历史，保证幂等。
        """
        err = _text_error("subject", subject)
        if err:
            return _ledger_error("reset",
                                 subject if isinstance(subject, str) else "",
                                 err, subject)
        err = _text_error("reason_code", reason_code)
        if err:
            return _ledger_error("reset",
                                 subject if isinstance(subject, str) else "",
                                 err, reason_code)

        entry = self._entries.get(subject)
        if entry is None:
            return LedgerResult(
                ok=True,
                action="reset",
                state=STATE_UNSEEN,
                reason=REASON_UNSEEN,
                subject=subject,
                entry=None,
                changed=False,
                message_key=_MESSAGE_KEYS[REASON_UNSEEN],
                message_params={"subject": subject},
                evidence={"recorded": False},
            )

        if entry.consecutive == 0 and entry.cooldown_s == 0:
            return LedgerResult(
                ok=True,
                action="reset",
                state=STATE_READY,
                reason=REASON_RESET,
                subject=subject,
                entry=entry,
                changed=False,
                message_key=_MESSAGE_KEYS[REASON_RESET],
                message_params={
                    "subject": subject,
                    "consecutive": 0,
                    "total": entry.total,
                    "reason": reason_code,
                },
                evidence={"already_reset": True, "total": entry.total},
            )

        record = ResetRecord(reason_code=reason_code,
                             cleared_consecutive=entry.consecutive)
        new_entry = FailureEntry(
            subject=subject,
            consecutive=0,
            total=entry.total,
            last_at=float(entry.last_at),
            cooldown_s=0,
            cooldown_until=float(entry.last_at),
            reason_code=entry.reason_code,
            resets=entry.resets + (record,),
        )
        self._entries[subject] = new_entry
        return LedgerResult(
            ok=True,
            action="reset",
            state=STATE_READY,
            reason=REASON_RESET,
            subject=subject,
            entry=new_entry,
            changed=True,
            message_key=_MESSAGE_KEYS[REASON_RESET],
            message_params={
                "subject": subject,
                "consecutive": record.cleared_consecutive,
                "total": new_entry.total,
                "reason": reason_code,
            },
            evidence={
                "cleared_consecutive": record.cleared_consecutive,
                "total": new_entry.total,
                "reason_code": reason_code,
            },
        )

    # ── 清理 ───────────────────────────────────────────────────
    def prune(self, now: float, empty_before_s: Any = _UNSET) -> PruneResult:
        """删除「冷却已过且至少 ``empty_before_s`` 秒没有新失败」的条目。

        ``empty_before_s`` **必须显式传入**：``0`` 表示冷却一到期就清理；
        不传返回 ``empty_before_s_required``，避免「默认值 0」把本该保留的
        条目悄悄删掉。返回的 ``removed`` 是条目对象本身，按 ``subject``
        排序，便于调用方继续审计。

        **冷却期条目一律保留（硬约束）**：只要 ``cooldown_until > now``，
        无论 ``empty_before_s`` 给多大都不删。删除仍在冷却期的条目会让
        ``status`` 从 ``cooling`` 退回 ``unseen``，语义变成「这个主体从来
        没失败过」——台账忘记失败比台账报错更难查，因为没有任何痕迹可比对。
        所以清理必须**同时**满足两个条件：冷却已结束，且空闲时间达到
        ``empty_before_s``；只满足其中一个都保留。
        """
        err = _now_error(now)
        if err:
            return PruneResult(
                ok=False,
                reason=err,
                message_key=_MESSAGE_KEYS[err],
                message_params={"value": repr(now)},
                evidence={"invalid_input": repr(now)},
            )
        if empty_before_s is _UNSET:
            return PruneResult(
                ok=False,
                reason=REASON_EMPTY_BEFORE_S_REQUIRED,
                message_key=_MESSAGE_KEYS[REASON_EMPTY_BEFORE_S_REQUIRED],
                message_params={},
                evidence={"empty_before_s": "omitted"},
            )
        err = _int_error("empty_before_s", empty_before_s)
        if err:
            return PruneResult(
                ok=False,
                reason=err,
                message_key=_MESSAGE_KEYS[err],
                message_params={"value": repr(empty_before_s)},
                evidence={"invalid_input": repr(empty_before_s)},
            )

        now_f = float(now)
        future = [item for item in self._entries.values()
                  if now_f < float(item.last_at)]
        if future:
            last_at = min(float(item.last_at) for item in future)
            return PruneResult(
                ok=False,
                reason=REASON_CLOCK_BACKWARDS,
                removed=(),
                remaining_entries=len(self._entries),
                message_key=_MESSAGE_KEYS[REASON_CLOCK_BACKWARDS],
                message_params={"now": now_f, "last_at": last_at},
                evidence={
                    "now": now_f,
                    "last_at": last_at,
                    "subjects": tuple(sorted(item.subject for item in future)),
                },
            )

        removed = []
        for subject in sorted(self._entries):
            entry = self._entries[subject]
            if not _prunable(entry, now_f, empty_before_s):
                continue
            removed.append(entry)
        for entry in removed:
            del self._entries[entry.subject]

        return PruneResult(
            ok=True,
            reason=REASON_PRUNED,
            removed=tuple(removed),
            remaining_entries=len(self._entries),
            message_key=_MESSAGE_KEYS[REASON_PRUNED],
            message_params={
                "count": len(removed),
                "remaining_entries": len(self._entries),
            },
            evidence={
                "now": now_f,
                "empty_before_s": empty_before_s,
                "removed_subjects": tuple(item.subject for item in removed),
            },
        )

    # ── 快照 ───────────────────────────────────────────────────
    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        """确定性快照：外层键按 ``subject`` 排序，内部字段顺序固定。

        不依赖 ``dict`` / ``set`` 的迭代顺序；两次不同 ``PYTHONHASHSEED``
        的进程渲染同一份台账，逐字节相同。返回的是全新字典，改它不影响
        台账。

        快照**不含** ``state``：条目只存事实，状态由 ``status(subject, now)``
        现算。因此 ``invalid`` 永远不会出现在快照里；渲染方不能遍历条目找
        状态，必须对每个主体调用 ``status``，否则会漏掉「需要重新判定」的
        那一类。
        """
        return {subject: self._entries[subject].to_dict()
                for subject in sorted(self._entries)}


def format_message(msg_key: str, lang: str = "zh", **params: Any) -> str:
    """从 :data:`I18N_ENTRIES` 渲染一条词条（本模块唯一的「出文案」出口）。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：调用方经常把占位符直接
    展开成关键字参数，若其中一个占位符叫 ``key``，形参同名就会触发
    ``TypeError: got multiple values for argument 'key'``。本项目已两次踩到
    这个坑，故此处固定命名 ``msg_key``，也请调用方继续用 ``msg_key=``。

    找不到词条时返回 ``msg_key`` 本身（一个机器码，不是自然语言）；找不到
    对应语种时回退到 ``zh``。格式化失败时原样返回模板，绝不吞掉异常再拼
    一段英文兜底文案。
    """
    if not isinstance(msg_key, str):
        return ""
    entry = I18N_ENTRIES.get(msg_key)
    if entry is None:
        return msg_key
    template = entry.get(lang) or entry.get("zh") or msg_key
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


# ── 词条块（待并入 xlly_harness/i18n.py 与 i18n_data/*.py）────────
#: 本批不改语种文件；``message_key`` 与下表 key 一一对应。
#: 占位符名称与格式说明跨语种必须一致（测试按占位符集合逐语种校验）。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.failure_ledger.state.unseen": {
        "zh": "{subject} 没有任何失败记录",
        "en": "No failures recorded for {subject}",
        "ja": "{subject} の失敗記録はありません",
        "ko": "{subject}에 대한 실패 기록이 없습니다",
        "es": "No hay fallos registrados para {subject}",
        "fr": "Aucun échec enregistré pour {subject}",
        "de": "Für {subject} sind keine Fehlschläge erfasst",
        "ru": "Для {subject} нет записей о неудачах",
        "pt": "Nenhuma falha registrada para {subject}",
        "zh-TW": "{subject} 沒有任何失敗記錄",
    },
    "core.failure_ledger.state.cooling": {
        "zh": "{subject} 冷却中，剩余 {remaining:.2f}s（连续失败 {consecutive} 次，累计 {total} 次）",
        "en": "{subject} is cooling down; {remaining:.2f}s left ({consecutive} consecutive, {total} total failures)",
        "ja": "{subject} は冷却中です。残り {remaining:.2f} 秒（連続失敗 {consecutive} 回、累計 {total} 回）",
        "ko": "{subject} 냉각 중입니다. 남은 시간 {remaining:.2f}초(연속 실패 {consecutive}회, 누적 {total}회)",
        "es": "{subject} está en enfriamiento; quedan {remaining:.2f}s ({consecutive} consecutivos, {total} en total)",
        "fr": "{subject} est en refroidissement ; {remaining:.2f} s restantes ({consecutive} échecs consécutifs, {total} au total)",
        "de": "{subject} kühlt ab; noch {remaining:.2f}s ({consecutive} in Folge, {total} insgesamt)",
        "ru": "{subject} остывает; осталось {remaining:.2f} с (подряд: {consecutive}, всего: {total})",
        "pt": "{subject} está em resfriamento; restam {remaining:.2f}s ({consecutive} consecutivas, {total} no total)",
        "zh-TW": "{subject} 冷卻中，剩餘 {remaining:.2f}s（連續失敗 {consecutive} 次，累計 {total} 次）",
    },
    "core.failure_ledger.state.ready": {
        "zh": "{subject} 冷却已结束，可以重试（连续失败 {consecutive} 次，累计 {total} 次）",
        "en": "{subject} has finished cooling down and may retry ({consecutive} consecutive, {total} total failures)",
        "ja": "{subject} の冷却が終了し、再試行できます（連続失敗 {consecutive} 回、累計 {total} 回）",
        "ko": "{subject} 냉각이 끝나 재시도할 수 있습니다(연속 실패 {consecutive}회, 누적 {total}회)",
        "es": "{subject} terminó su enfriamiento y puede reintentarse ({consecutive} consecutivos, {total} en total)",
        "fr": "{subject} a terminé son refroidissement ; nouvelle tentative possible ({consecutive} échecs consécutifs, {total} au total)",
        "de": "{subject} ist abgekühlt und kann erneut versucht werden ({consecutive} in Folge, {total} insgesamt)",
        "ru": "{subject} остыл, можно повторить (подряд: {consecutive}, всего: {total})",
        "pt": "{subject} terminou o resfriamento e pode tentar novamente ({consecutive} consecutivas, {total} no total)",
        "zh-TW": "{subject} 冷卻已結束，可以重試（連續失敗 {consecutive} 次，累計 {total} 次）",
    },
    "core.failure_ledger.reason.recorded": {
        "zh": "已记录 {subject} 的失败：连续 {consecutive} 次，累计 {total} 次，冷却 {cooldown} 秒",
        "en": "Recorded failure for {subject}: {consecutive} consecutive, {total} total, cooldown {cooldown}s",
        "ja": "{subject} の失敗を記録しました。連続 {consecutive} 回、累計 {total} 回、冷却 {cooldown} 秒",
        "ko": "{subject} 실패를 기록했습니다. 연속 {consecutive}회, 누적 {total}회, 냉각 {cooldown}초",
        "es": "Fallo registrado para {subject}: {consecutive} consecutivos, {total} en total, enfriamiento {cooldown}s",
        "fr": "Échec enregistré pour {subject} : {consecutive} consécutifs, {total} au total, refroidissement {cooldown} s",
        "de": "Fehlschlag für {subject} erfasst: {consecutive} in Folge, {total} insgesamt, Abkühlung {cooldown}s",
        "ru": "Неудача для {subject} записана: подряд {consecutive}, всего {total}, охлаждение {cooldown} с",
        "pt": "Falha registrada para {subject}: {consecutive} consecutivas, {total} no total, resfriamento {cooldown}s",
        "zh-TW": "已記錄 {subject} 的失敗：連續 {consecutive} 次，累計 {total} 次，冷卻 {cooldown} 秒",
    },
    "core.failure_ledger.reason.reset": {
        "zh": "已重置 {subject}：连续失败清零（原有 {consecutive} 次），累计 {total} 次保留，原因 {reason}",
        "en": "Reset {subject}: consecutive failures cleared (was {consecutive}); {total} total kept, reason {reason}",
        "ja": "{subject} をリセットしました。連続失敗をクリア（元 {consecutive} 回）、累計 {total} 回は保持、理由 {reason}",
        "ko": "{subject}를 초기화했습니다. 연속 실패를 0으로(기존 {consecutive}회), 누적 {total}회 유지, 사유 {reason}",
        "es": "{subject} reiniciado: fallos consecutivos a cero (antes {consecutive}); se conservan {total} en total, motivo {reason}",
        "fr": "Réinitialisation de {subject} : échecs consécutifs remis à zéro (avant {consecutive}) ; {total} au total conservés, motif {reason}",
        "de": "{subject} zurückgesetzt: Folgefehlschläge genullt (vorher {consecutive}); {total} insgesamt bleiben erhalten, Grund {reason}",
        "ru": "{subject} сброшен: серия неудач обнулена (было {consecutive}); всего {total} сохранено, причина {reason}",
        "pt": "{subject} redefinido: falhas consecutivas zeradas (antes {consecutive}); {total} no total mantidas, motivo {reason}",
        "zh-TW": "已重置 {subject}：連續失敗清零（原有 {consecutive} 次），累計 {total} 次保留，原因 {reason}",
    },
    "core.failure_ledger.reason.pruned": {
        "zh": "已清理 {count} 条过期条目，剩余 {remaining_entries} 条",
        "en": "Pruned {count} expired entries; {remaining_entries} remain",
        "ja": "期限切れの {count} 件を削除しました。残り {remaining_entries} 件",
        "ko": "만료된 항목 {count}개를 정리했습니다. 남은 항목 {remaining_entries}개",
        "es": "Se eliminaron {count} entradas vencidas; quedan {remaining_entries}",
        "fr": "{count} entrées expirées supprimées ; {remaining_entries} restantes",
        "de": "{count} abgelaufene Einträge entfernt; {remaining_entries} verbleiben",
        "ru": "Удалено устаревших записей: {count}; осталось {remaining_entries}",
        "pt": "{count} entradas expiradas removidas; restam {remaining_entries}",
        "zh-TW": "已清理 {count} 條過期條目，剩餘 {remaining_entries} 條",
    },
    "core.failure_ledger.error.clock_backwards": {
        "zh": "时钟回拨：现在 {now} 早于上次失败 {last_at}，拒绝写入",
        "en": "Clock moved backwards: now {now} is earlier than last failure {last_at}; write refused",
        "ja": "時計の逆行：現在 {now} が前回失敗 {last_at} より前です。書き込みを拒否しました",
        "ko": "시계 역행: 현재 {now}가 마지막 실패 {last_at}보다 이릅니다. 기록을 거부합니다",
        "es": "Reloj hacia atrás: ahora {now} es anterior al último fallo {last_at}; escritura rechazada",
        "fr": "Horloge inversée : maintenant {now} est antérieur au dernier échec {last_at} ; écriture refusée",
        "de": "Uhr läuft rückwärts: jetzt {now} liegt vor dem letzten Fehlschlag {last_at}; Schreiben abgelehnt",
        "ru": "Часы идут назад: сейчас {now} раньше последней неудачи {last_at}; запись отклонена",
        "pt": "Relógio retrocedeu: agora {now} é anterior à última falha {last_at}; gravação recusada",
        "zh-TW": "時鐘回撥：現在 {now} 早於上次失敗 {last_at}，拒絕寫入",
    },
    "core.failure_ledger.error.bad_subject": {
        "zh": "subject 必须是非空字符串，得到 {value}",
        "en": "subject must be a non-empty string, got {value}",
        "ja": "subject は空でない文字列である必要があります（実際: {value}）",
        "ko": "subject는 비어 있지 않은 문자열이어야 합니다(실제: {value})",
        "es": "subject debe ser una cadena no vacía, se recibió {value}",
        "fr": "subject doit être une chaîne non vide, reçu {value}",
        "de": "subject muss eine nicht leere Zeichenkette sein, erhalten {value}",
        "ru": "subject должен быть непустой строкой, получено {value}",
        "pt": "subject deve ser uma string não vazia, recebido {value}",
        "zh-TW": "subject 必須是非空字串，得到 {value}",
    },
    "core.failure_ledger.error.bad_reason_code": {
        "zh": "reason_code 必须是非空字符串，得到 {value}",
        "en": "reason_code must be a non-empty string, got {value}",
        "ja": "reason_code は空でない文字列である必要があります（実際: {value}）",
        "ko": "reason_code는 비어 있지 않은 문자열이어야 합니다(실제: {value})",
        "es": "reason_code debe ser una cadena no vacía, se recibió {value}",
        "fr": "reason_code doit être une chaîne non vide, reçu {value}",
        "de": "reason_code muss eine nicht leere Zeichenkette sein, erhalten {value}",
        "ru": "reason_code должен быть непустой строкой, получено {value}",
        "pt": "reason_code deve ser uma string não vazia, recebido {value}",
        "zh-TW": "reason_code 必須是非空字串，得到 {value}",
    },
    "core.failure_ledger.error.bad_attempts": {
        "zh": "attempts 必须是 >= 1 的整数且不能是布尔值，得到 {value}",
        "en": "attempts must be an integer >= 1 and not a bool, got {value}",
        "ja": "attempts は 1 以上の整数である必要があり、真偽値は不可です（実際: {value}）",
        "ko": "attempts는 1 이상의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "attempts debe ser un entero >= 1 y no un booleano, se recibió {value}",
        "fr": "attempts doit être un entier >= 1 et non un booléen, reçu {value}",
        "de": "attempts muss eine ganze Zahl >= 1 und kein Boolescher Wert sein, erhalten {value}",
        "ru": "attempts должен быть целым числом >= 1, но не логическим, получено {value}",
        "pt": "attempts deve ser um inteiro >= 1 e não um booleano, recebido {value}",
        "zh-TW": "attempts 必須是 >= 1 的整數且不能是布林值，得到 {value}",
    },
    "core.failure_ledger.error.bad_cooldown_s": {
        "zh": "cooldown_s 必须是 >= 0 的整数且不能是布尔值，得到 {value}",
        "en": "cooldown_s must be an integer >= 0 and not a bool, got {value}",
        "ja": "cooldown_s は 0 以上の整数である必要があり、真偽値は不可です（実際: {value}）",
        "ko": "cooldown_s는 0 이상의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "cooldown_s debe ser un entero >= 0 y no un booleano, se recibió {value}",
        "fr": "cooldown_s doit être un entier >= 0 et non un booléen, reçu {value}",
        "de": "cooldown_s muss eine ganze Zahl >= 0 und kein Boolescher Wert sein, erhalten {value}",
        "ru": "cooldown_s должен быть целым числом >= 0, но не логическим, получено {value}",
        "pt": "cooldown_s deve ser um inteiro >= 0 e não um booleano, recebido {value}",
        "zh-TW": "cooldown_s 必須是 >= 0 的整數且不能是布林值，得到 {value}",
    },
    "core.failure_ledger.error.bad_consecutive": {
        "zh": "consecutive 必须是 >= 0 的整数且不能是布尔值，得到 {value}",
        "en": "consecutive must be an integer >= 0 and not a bool, got {value}",
        "ja": "consecutive は 0 以上の整数である必要があり、真偽値は不可です（実際: {value}）",
        "ko": "consecutive는 0 이상의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "consecutive debe ser un entero >= 0 y no un booleano, se recibió {value}",
        "fr": "consecutive doit être un entier >= 0 et non un booléen, reçu {value}",
        "de": "consecutive muss eine ganze Zahl >= 0 und kein Boolescher Wert sein, erhalten {value}",
        "ru": "consecutive должен быть целым числом >= 0, но не логическим, получено {value}",
        "pt": "consecutive deve ser um inteiro >= 0 e não um booleano, recebido {value}",
        "zh-TW": "consecutive 必須是 >= 0 的整數且不能是布林值，得到 {value}",
    },
    "core.failure_ledger.error.bad_total": {
        "zh": "total 必须是 >= 0 的整数且不能是布尔值，得到 {value}",
        "en": "total must be an integer >= 0 and not a bool, got {value}",
        "ja": "total は 0 以上の整数である必要があり、真偽値は不可です（実際: {value}）",
        "ko": "total은 0 이상의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "total debe ser un entero >= 0 y no un booleano, se recibió {value}",
        "fr": "total doit être un entier >= 0 et non un booléen, reçu {value}",
        "de": "total muss eine ganze Zahl >= 0 und kein Boolescher Wert sein, erhalten {value}",
        "ru": "total должен быть целым числом >= 0, но не логическим, получено {value}",
        "pt": "total deve ser um inteiro >= 0 e não um booleano, recebido {value}",
        "zh-TW": "total 必須是 >= 0 的整數且不能是布林值，得到 {value}",
    },
    "core.failure_ledger.error.bad_now": {
        "zh": "now 必须是有限数值（int 或 float），得到 {value}",
        "en": "now must be a finite number (int or float), got {value}",
        "ja": "now は有限の数値（int または float）である必要があります（実際: {value}）",
        "ko": "now는 유한한 숫자(int 또는 float)여야 합니다(실제: {value})",
        "es": "now debe ser un número finito (int o float), se recibió {value}",
        "fr": "now doit être un nombre fini (int ou float), reçu {value}",
        "de": "now muss eine endliche Zahl (int oder float) sein, erhalten {value}",
        "ru": "now должно быть конечным числом (int или float), получено {value}",
        "pt": "now deve ser um número finito (int ou float), recebido {value}",
        "zh-TW": "now 必須是有限數值（int 或 float），得到 {value}",
    },
    "core.failure_ledger.error.bad_empty_before_s": {
        "zh": "empty_before_s 必须是 >= 0 的整数且不能是布尔值，得到 {value}",
        "en": "empty_before_s must be an integer >= 0 and not a bool, got {value}",
        "ja": "empty_before_s は 0 以上の整数である必要があり、真偽値は不可です（実際: {value}）",
        "ko": "empty_before_s는 0 이상의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "empty_before_s debe ser un entero >= 0 y no un booleano, se recibió {value}",
        "fr": "empty_before_s doit être un entier >= 0 et non un booléen, reçu {value}",
        "de": "empty_before_s muss eine ganze Zahl >= 0 und kein Boolescher Wert sein, erhalten {value}",
        "ru": "empty_before_s должен быть целым числом >= 0, но не логическим, получено {value}",
        "pt": "empty_before_s deve ser um inteiro >= 0 e não um booleano, recebido {value}",
        "zh-TW": "empty_before_s 必須是 >= 0 的整數且不能是布林值，得到 {value}",
    },
    "core.failure_ledger.error.empty_before_s_required": {
        "zh": "prune 必须显式传入 empty_before_s：0 表示冷却一到期即可清理，不传不等于 0",
        "en": "prune requires an explicit empty_before_s: 0 means prune once cooling ends; omitting it is not 0",
        "ja": "prune には empty_before_s を明示する必要があります。0 は冷却終了後すぐ削除、未指定は 0 ではありません",
        "ko": "prune에는 empty_before_s를 명시해야 합니다. 0은 냉각이 끝나면 바로 정리하고, 미지정은 0이 아닙니다",
        "es": "prune requiere empty_before_s explícito: 0 significa eliminar al terminar el enfriamiento; omitirlo no es 0",
        "fr": "prune exige un empty_before_s explicite : 0 signifie supprimer dès la fin du refroidissement ; l'omettre n'équivaut pas à 0",
        "de": "prune benötigt ein explizites empty_before_s: 0 entfernt direkt nach dem Abkühlen; Weglassen ist nicht 0",
        "ru": "prune требует явного empty_before_s: 0 — удалять сразу после охлаждения; отсутствие параметра не равно 0",
        "pt": "prune exige empty_before_s explícito: 0 remove assim que o resfriamento termina; omitir não é 0",
        "zh-TW": "prune 必須顯式傳入 empty_before_s：0 表示冷卻一到期即可清理，不傳不等於 0",
    },
}
