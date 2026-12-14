# -*- coding: utf-8 -*-
"""跨设备步数台账：记录「哪台设备走到第几步」，并在合并时抓断层与重复。

定位
----
纯内存、纯标准库的**库**。它只回答三件事：

1. 某台设备现在还能不能走（:meth:`StepLedger.status` / :meth:`StepLedger.can_step`）；
2. 各设备的步号序列有没有**内部断层**、有没有**重复**（:meth:`StepLedger.gaps` /
   :meth:`StepLedger.duplicates`）；
3. 远端台账合并进来后账还对不对得上（:meth:`StepLedger.merge`）。

不落盘、不联网、不读时钟（模块不 import ``time``）、不判断操作系统。
所有 ``now`` 语义本模块都不需要；如果将来要记时间，必须由调用方传入。

四态不是布尔
------------
``STEP_OK`` / ``STEP_WARN`` / ``STEP_EXHAUSTED`` / ``STEP_RECLAIMED`` 是四个
**显式**结论。关键一条：``STEP_EXHAUSTED`` 与 ``STEP_RECLAIMED`` 的 ``balance``
都可能是 0，**区分只能靠显式标记**（``reclaimed`` 字段与 ``levels`` 里的
``LEVEL_RECLAIMED``），不能写成 ``balance == 0`` 就判耗尽。反过来，配额被回收
但仍有余额时也必须是 ``STEP_RECLAIMED``——余额不能推翻回收标记。

``STEP_INVALID`` 不属于四态，只用来承载参数错误，:data:`STEP_STATES` 里没有它。

``None`` 与 ``0`` 分开
----------------------
``step_no`` 的口径从 0 起。``last_step(device)`` 在**没有任何记录**时返回
``None``；记录过第 0 步时返回 ``0``。两者不合并：前者是「没走」，后者是
「确实走了第 0 步」。

两级上限
--------
构造时同时给 ``device_limit`` 与 ``global_limit``：

* 设备级：该设备的条目数达到 ``device_limit`` 即耗尽；
* 全局级：所有设备的条目总数达到 ``global_limit`` 即耗尽。

任一级触发都判 ``STEP_EXHAUSTED``，``levels`` 按 ``device``、``global`` 的顺序
列出所有触发的级别，``limit_level`` 取第一个。余额 ``balance`` 取两级余额的
较小值。``warn_remaining`` 是「剩余多少步算接近上限」的阈值（``0`` 表示不告警）。

台账记事实，不替调用方拦记录
----------------------------
``record`` 达到上限后仍会记账（事实就是事实），是否继续走由 ``can_step`` 判定。
唯一的硬拦截是**已回收**：``reclaim`` 之后 ``record`` 明确拒绝，返回
``REASON_RECLAIMED_REFUSED``，台账不增条目。

回收不抹账（全局额度口径）
--------------------------
``reclaim`` 只写「不可再走」的显式标记，**不删除也不回滚**该设备已记录的步号。
因此被回收设备的历史条目仍然计入 ``used_global``，其设备级 ``used_device``
也照旧反映历史条数。本模块选的口径是「**发生过就是事实**」：``global_limit``
约束的是全局已经发生的动作总量；如果回收能把历史从总账里抹掉，设备就可以
「记满—回收—再记」无限续杯，上限形同虚设。回收管的是「从现在起不许再消耗」，
不是「把已经消耗的退回去」。对应断言见
``tests/step_ledger_test.py::ReclaimQuotaTest``。

断层按设备各自判定
------------------
断层只在**同一台设备**的已记录步号之间找内部缺口，用闭区间
:class:`Gap` 表示（如 ``[3,5]``，不是「缺 3 个」）。设备 B 从第 10 步起步、
设备 A 从第 1 步起步，B 缺 1-9 **不是断层**；那是不同设备的起点差异。

合并幂等
--------
``merge(remote)`` 以「远端条目的规范化载荷」做 SHA-256 摘要。同一份远端载荷
第二次应用时直接跳过（``REASON_ALREADY_MERGED``、``applied=False``、
``added=0``），内部条目、``merge_marks`` 与 ``to_dict()`` 完全不变。远端自身的
上限、回收标记与合并摘要**不**向本地传播：合并只搬事实条目，策略仍由本地决定。

摘要覆盖范围
------------
:class:`StepEntry` 只有 ``device_id`` 与 ``step_no`` 两个字段（见 dataclass
定义），所以规范化载荷等价于「全部条目字段」。远端映射里若出现 ``reason``、
写入时刻或来源标记等额外键，会在 :func:`_entry_from_any` 的解析边界被丢弃：
它们不属于本台账的事实模型，不进入条目、也不进入摘要。

重复不丢
--------
同一 ``(device_id, step_no)`` 记录多次时，条目**原样保留**（不自动去重），
``duplicates`` 把参与重复的每一条都列出来（两条重复就返回两条），配合
``merge`` 可以抓出两台设备对账重叠。

国际化
------
模块不硬编码自然语言，只给机器码与 i18n key。文件末尾 :data:`I18N_ENTRIES`
是待并入 ``xlly_harness/i18n.py`` 与 ``i18n_data/*.py`` 的词条块（本批不改任何
i18n 文件），10 个预设语种齐全，占位符跨语种一致。:func:`format_message` 的
第一个形参故意叫 ``msg_key``，原因见该函数 docstring。

零第三方依赖；本批仅 Windows 实跑。
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "SCHEMA",
    "STEP_OK", "STEP_WARN", "STEP_EXHAUSTED", "STEP_RECLAIMED",
    "STEP_INVALID", "STEP_STATES",
    "LEVEL_DEVICE", "LEVEL_GLOBAL", "LEVEL_RECLAIMED", "LIMIT_LEVELS",
    "REASON_RECORDED", "REASON_RECLAIMED_REFUSED", "REASON_RECLAIM_DONE",
    "REASON_RECLAIM_NOOP", "REASON_MERGED", "REASON_ALREADY_MERGED",
    "REASON_EMPTY_MERGE", "REASON_BAD_REMOTE", "REASON_BAD_DEVICE",
    "REASON_BAD_STEP", "REASON_BAD_LIMIT", "REASON_BAD_WARN_REMAINING",
    "REASON_BAD_REASON", "REASON_CODES",
    "REPORT_SUMMARY_KEY", "LANG_KEYS", "MESSAGE_KEYS",
    "StepLedgerConfigError", "StepEntry", "Gap", "StepStatus",
    "RecordResult", "ReclaimResult", "MergeResult", "LedgerReport",
    "StepLedger", "format_message", "I18N_ENTRIES",
]

#: 台账口径标识，进快照自证，不参与合并摘要。
SCHEMA = "xlly.step_ledger/1"

# ── 四态（STEP_INVALID 只承载参数错误，不属于四态）────────────────
STEP_OK = "ok"
STEP_WARN = "warn"
STEP_EXHAUSTED = "exhausted"
STEP_RECLAIMED = "reclaimed"
STEP_INVALID = "invalid"
STEP_STATES = (STEP_OK, STEP_WARN, STEP_EXHAUSTED, STEP_RECLAIMED)

# ── 触发级别：结论里必须写清是哪一级 ─────────────────────────────
LEVEL_DEVICE = "device"
LEVEL_GLOBAL = "global"
LEVEL_RECLAIMED = "reclaimed"
LIMIT_LEVELS = (LEVEL_DEVICE, LEVEL_GLOBAL, LEVEL_RECLAIMED)

# ── 稳定机器码（可断言、可写日志，不是用户文案）──────────────────
REASON_RECORDED = "recorded"
REASON_RECLAIMED_REFUSED = "reclaimed_refused"
REASON_RECLAIM_DONE = "reclaim_done"
REASON_RECLAIM_NOOP = "reclaim_noop"
REASON_MERGED = "merged"
REASON_ALREADY_MERGED = "already_merged"
REASON_EMPTY_MERGE = "empty_merge"
REASON_BAD_REMOTE = "bad_remote"
REASON_BAD_DEVICE = "bad_device"
REASON_BAD_STEP = "bad_step"
REASON_BAD_LIMIT = "bad_limit"
REASON_BAD_WARN_REMAINING = "bad_warn_remaining"
REASON_BAD_REASON = "bad_reason"

REASON_CODES = (
    REASON_RECORDED, REASON_RECLAIMED_REFUSED, REASON_RECLAIM_DONE,
    REASON_RECLAIM_NOOP, REASON_MERGED, REASON_ALREADY_MERGED,
    REASON_EMPTY_MERGE, REASON_BAD_REMOTE, REASON_BAD_DEVICE,
    REASON_BAD_STEP, REASON_BAD_LIMIT, REASON_BAD_WARN_REMAINING,
    REASON_BAD_REASON,
)

#: 语种键与 ``xlly_harness/i18n.py`` 的 ``LANGS`` 一致（含 ``zh-TW``）。
LANG_KEYS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

REPORT_SUMMARY_KEY = "core.step_ledger.report.summary"

_STATE_MESSAGE_KEYS = {
    STEP_OK: "core.step_ledger.state.ok",
    STEP_WARN: "core.step_ledger.state.warn",
    STEP_EXHAUSTED: "core.step_ledger.state.exhausted",
    STEP_RECLAIMED: "core.step_ledger.state.reclaimed",
}

_REASON_MESSAGE_KEYS = {
    REASON_RECORDED: "core.step_ledger.reason.recorded",
    REASON_RECLAIMED_REFUSED: "core.step_ledger.reason.reclaimed_refused",
    REASON_RECLAIM_DONE: "core.step_ledger.reason.reclaim_done",
    REASON_RECLAIM_NOOP: "core.step_ledger.reason.reclaim_noop",
    REASON_MERGED: "core.step_ledger.reason.merged",
    REASON_ALREADY_MERGED: "core.step_ledger.reason.already_merged",
    REASON_EMPTY_MERGE: "core.step_ledger.reason.empty_merge",
    REASON_BAD_REMOTE: "core.step_ledger.error.bad_remote",
    REASON_BAD_DEVICE: "core.step_ledger.error.bad_device",
    REASON_BAD_STEP: "core.step_ledger.error.bad_step",
    REASON_BAD_LIMIT: "core.step_ledger.error.bad_limit",
    REASON_BAD_WARN_REMAINING: "core.step_ledger.error.bad_warn_remaining",
    REASON_BAD_REASON: "core.step_ledger.error.bad_reason",
}

#: 状态与原因的 key 汇总；测试据此检查词条齐全。
MESSAGE_KEYS = dict(_STATE_MESSAGE_KEYS)
MESSAGE_KEYS.update(_REASON_MESSAGE_KEYS)
MESSAGE_KEYS["report"] = REPORT_SUMMARY_KEY


class StepLedgerConfigError(ValueError):
    """构造参数错误：只带机器码与原始值，不拼自然语言句子。"""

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


def _check_limit(value: Any) -> int:
    """两级上限：``int >= 1``，拒绝 ``bool``。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise StepLedgerConfigError(REASON_BAD_LIMIT, value)
    return int(value)


def _check_warn_remaining(value: Any) -> int:
    """告警阈值：``int >= 0``，拒绝 ``bool``。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise StepLedgerConfigError(REASON_BAD_WARN_REMAINING, value)
    return int(value)


def _payload_digest(entries: Tuple["StepEntry", ...]) -> str:
    """远端载荷摘要：只取 ``(device_id, step_no)``，排序后做 SHA-256。

    排序让「同样内容、不同顺序」得到同一摘要；重复条目在排序结果里保留
    多份，因此「有没有重复」也进入摘要——远端数据一变，摘要就变。

    ``StepEntry`` 当前恰好只有这两个字段；**未来若新增字段，必须同步扩展
    本函数**，否则摘要不再等价于「全部字段」，合并幂等会误吞差异。
    """
    rows = [[item.device_id, item.step_no] for item in entries]
    rows.sort(key=lambda row: (row[0], row[1]))
    blob = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ── 事实条目 ──────────────────────────────────────────────────────
@dataclass(frozen=True)
class StepEntry:
    """一条「某设备走到某步」的事实；不可变，重复条目各自成实例。"""

    device_id: str
    step_no: int

    def __post_init__(self) -> None:
        if _text_error("device", self.device_id):
            raise StepLedgerConfigError(REASON_BAD_DEVICE, self.device_id)
        if _int_error("step", self.step_no):
            raise StepLedgerConfigError(REASON_BAD_STEP, self.step_no)

    def to_dict(self) -> Dict[str, Any]:
        """固定字段顺序，供快照逐字节稳定输出。"""
        return {"device_id": self.device_id, "step_no": self.step_no}


@dataclass(frozen=True)
class Gap:
    """同一设备内部的步号缺口，**闭区间** ``[start, end]``。"""

    device_id: str
    start: int
    end: int

    def __post_init__(self) -> None:
        if _text_error("device", self.device_id):
            raise StepLedgerConfigError(REASON_BAD_DEVICE, self.device_id)
        if _int_error("step", self.start):
            raise StepLedgerConfigError(REASON_BAD_STEP, self.start)
        if _int_error("step", self.end):
            raise StepLedgerConfigError(REASON_BAD_STEP, self.end)
        if self.end < self.start:
            raise StepLedgerConfigError(REASON_BAD_STEP, self.end)

    @property
    def count(self) -> int:
        """闭区间内的步数（``[3,5]`` 是 3 步，不是 2 步）。"""
        return self.end - self.start + 1

    def to_dict(self) -> Dict[str, Any]:
        """``start`` / ``end`` 均为闭端点，``count`` 由闭区间现算。"""
        return {
            "device_id": self.device_id,
            "start": self.start,
            "end": self.end,
            "count": self.count,
        }

    def __str__(self) -> str:
        return "[%d,%d]" % (self.start, self.end)


@dataclass(frozen=True)
class StepStatus:
    """``status`` 的冻结结论：四态之一，或参数错误时的 ``invalid``。"""

    device_id: Optional[str]
    state: str
    reason: str
    ok: bool = True
    balance: Optional[int] = None
    device_balance: Optional[int] = None
    global_balance: Optional[int] = None
    used_device: int = 0
    used_global: int = 0
    device_limit: Optional[int] = None
    global_limit: Optional[int] = None
    reclaimed: bool = False
    levels: Tuple[str, ...] = ()
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)

    @property
    def limit_level(self) -> Optional[str]:
        """第一个触发级别；没有触发（OK / WARN）时为 ``None``。"""
        return self.levels[0] if self.levels else None


@dataclass(frozen=True)
class RecordResult:
    """``record`` 的结构化结果；被回收时 ``ok=False`` 且不增条目。"""

    ok: bool
    reason: str
    entry: Optional[StepEntry] = None
    status: Optional[StepStatus] = None
    changed: bool = False
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ReclaimResult:
    """``reclaim`` 的结构化结果；重复回收是幂等空操作。"""

    ok: bool
    reason: str
    changed: bool = False
    device_id: str = ""
    previous_reason: Optional[str] = None
    reclaim_reason: Optional[str] = None
    status: Optional[StepStatus] = None
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MergeResult:
    """``merge`` 的结构化结果；``applied=False`` 表示幂等跳过。"""

    ok: bool
    reason: str
    applied: bool = False
    added: int = 0
    payload_digest: str = ""
    gaps: Tuple[Gap, ...] = ()
    duplicates: Tuple[StepEntry, ...] = ()
    message_key: str = ""
    message_params: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LedgerReport:
    """某一时刻的对账快照：设备、条目、断层、重复。"""

    devices: Tuple[str, ...] = ()
    entries: int = 0
    gaps: Tuple[Gap, ...] = ()
    duplicates: Tuple[StepEntry, ...] = ()
    used_global: int = 0
    device_limit: int = 0
    global_limit: int = 0
    warn_remaining: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """固定字段顺序；``gaps`` / ``duplicates`` 均为全量。"""
        return {
            "devices": list(self.devices),
            "entries": self.entries,
            "gaps": [item.to_dict() for item in self.gaps],
            "duplicates": [item.to_dict() for item in self.duplicates],
            "used_global": self.used_global,
            "device_limit": self.device_limit,
            "global_limit": self.global_limit,
            "warn_remaining": self.warn_remaining,
        }

    def describe(self) -> str:
        """一行人类可读摘要（走 i18n；缺词条时回落英文兜底）。"""
        return format_message(
            REPORT_SUMMARY_KEY,
            devices=len(self.devices),
            entries=self.entries,
            gaps=len(self.gaps),
            duplicates=len(self.duplicates),
        )


# ── 结构化错误工厂 ────────────────────────────────────────────────
def _invalid_status(device_id: str, reason: str, value: Any) -> StepStatus:
    """参数错误：``invalid`` 不属于四态，只是错误承载。"""
    return StepStatus(
        device_id=device_id if isinstance(device_id, str) else "",
        state=STEP_INVALID,
        reason=reason,
        ok=False,
        message_key=_REASON_MESSAGE_KEYS[reason],
        message_params={"value": repr(value)},
        evidence={"invalid_input": repr(value)},
    )


def _record_error(device_id: Any, reason: str, value: Any) -> RecordResult:
    """``record`` 的入参错误结果：不改台账。"""
    return RecordResult(
        ok=False,
        reason=reason,
        entry=None,
        status=None,
        changed=False,
        message_key=_REASON_MESSAGE_KEYS[reason],
        message_params={"value": repr(value)},
        evidence={"invalid_input": repr(value)},
    )


# ── 远端解析 ──────────────────────────────────────────────────────
def _entry_from_any(item: Any, fallback_device: Optional[str],
                    ) -> Optional[StepEntry]:
    """把一条远端记录折成 :class:`StepEntry`；无法识别返回 ``None``。"""
    if isinstance(item, StepEntry):
        if fallback_device is not None and item.device_id != fallback_device:
            return None
        return item
    if isinstance(item, Mapping):
        if fallback_device is not None:
            declared = item.get("device_id", fallback_device)
            if declared != fallback_device:
                return None
            device = fallback_device
        else:
            device = item.get("device_id")
        step = item.get("step_no")
        if _text_error("device", device) or _int_error("step", step):
            return None
        return StepEntry(device, step)
    if isinstance(item, (list, tuple)) and len(item) == 2:
        device, step = item[0], item[1]
        if fallback_device is not None and device != fallback_device:
            return None
        if _text_error("device", device) or _int_error("step", step):
            return None
        return StepEntry(device, step)
    return None


def _entries_from_snapshot(data: Mapping) -> Optional[Tuple[StepEntry, ...]]:
    """从 ``to_dict()`` 形状的映射里只取事实条目，忽略其中的策略字段。"""
    blocks = data.get("devices")
    if not isinstance(blocks, (list, tuple)):
        return None
    out: List[StepEntry] = []
    for block in blocks:
        if not isinstance(block, Mapping):
            return None
        device = block.get("device_id")
        if _text_error("device", device):
            return None
        items = block.get("entries")
        if not isinstance(items, (list, tuple)):
            return None
        for item in items:
            entry = _entry_from_any(item, device)
            if entry is None:
                return None
            out.append(entry)
    return tuple(out)


def _coerce_remote(remote: Any) -> Tuple[Optional[Tuple[StepEntry, ...]], str]:
    """把 ``StepLedger`` / 快照映射 / 条目序列折成条目元组。"""
    if isinstance(remote, StepLedger):
        return tuple(remote.entries()), ""
    if isinstance(remote, Mapping):
        entries = _entries_from_snapshot(remote)
        if entries is None:
            return None, REASON_BAD_REMOTE
        return entries, ""
    if isinstance(remote, (list, tuple)):
        out: List[StepEntry] = []
        for item in remote:
            entry = _entry_from_any(item, None)
            if entry is None:
                return None, REASON_BAD_REMOTE
            out.append(entry)
        return tuple(out), ""
    return None, REASON_BAD_REMOTE


class StepLedger:
    """内存步数台账；无 I/O、无全局状态，实例之间互不影响。

    线程安全**不做承诺**（本批不加锁）：调用方若跨线程共享，请自己串行化。
    """

    def __init__(self, device_limit: int, global_limit: int,
                 warn_remaining: int = 3) -> None:
        self._device_limit = _check_limit(device_limit)
        self._global_limit = _check_limit(global_limit)
        self._warn_remaining = _check_warn_remaining(warn_remaining)
        self._entries: List[StepEntry] = []
        self._reclaimed: Dict[str, Optional[str]] = {}
        self._merge_marks: set = set()

    # ── 只读属性 ─────────────────────────────────────────────────
    @property
    def device_limit(self) -> int:
        return self._device_limit

    @property
    def global_limit(self) -> int:
        return self._global_limit

    @property
    def warn_remaining(self) -> int:
        return self._warn_remaining

    def __len__(self) -> int:
        """条目总数（含重复条目，按事实计数）。"""
        return len(self._entries)

    def devices(self) -> Tuple[str, ...]:
        """有记录或已回收的设备，按字符串排序；不暴露内部字典。"""
        names = {item.device_id for item in self._entries}
        names.update(self._reclaimed)
        return tuple(sorted(names))

    def entries(self, device_id: Optional[str] = None) -> Tuple[StepEntry, ...]:
        """条目元组（保持写入顺序，重复条目原样保留）。"""
        if device_id is None:
            return tuple(self._entries)
        return tuple(item for item in self._entries
                     if item.device_id == device_id)

    def last_step(self, device_id: str) -> Optional[int]:
        """该设备记录过的最大步号；**没有任何记录时返回 ``None``**。

        记录过第 0 步时返回 ``0``——``None`` 与 ``0`` 是两种事实，不合并。
        """
        steps = [item.step_no for item in self._entries
                 if item.device_id == device_id]
        return max(steps) if steps else None

    # ── 状态判定 ─────────────────────────────────────────────────
    def status(self, device_id: str) -> StepStatus:
        """查询单台设备的四态结论；结论里写明触发的级别。"""
        error = _text_error("device", device_id)
        if error:
            return _invalid_status(
                device_id if isinstance(device_id, str) else "",
                REASON_BAD_DEVICE, device_id)
        return self._status_for(device_id)

    def global_status(self) -> StepStatus:
        """只看全局上限的结论；``device_balance`` 为 ``None``。"""
        used_global = len(self._entries)
        global_balance = max(0, self._global_limit - used_global)
        levels: List[str] = []
        if used_global >= self._global_limit:
            levels.append(LEVEL_GLOBAL)
        if levels:
            state = STEP_EXHAUSTED
        elif 0 < global_balance <= self._warn_remaining:
            state = STEP_WARN
        else:
            state = STEP_OK
        return StepStatus(
            device_id=None,
            state=state,
            reason=state,
            ok=True,
            balance=global_balance,
            device_balance=None,
            global_balance=global_balance,
            used_device=0,
            used_global=used_global,
            device_limit=self._device_limit,
            global_limit=self._global_limit,
            reclaimed=False,
            levels=tuple(levels),
            message_key=_STATE_MESSAGE_KEYS[state],
            message_params={
                "device": "",
                "balance": global_balance,
                "level": "+".join(levels),
                "used": used_global,
                "limit": self._global_limit,
                "reason": "",
            },
            evidence={
                "used_global": used_global,
                "global_limit": self._global_limit,
            },
        )

    def can_step(self, device_id: str) -> bool:
        """能否继续走：``STEP_OK`` / ``STEP_WARN`` 才可以。"""
        result = self.status(device_id)
        return bool(result.ok and result.state in (STEP_OK, STEP_WARN))

    def is_reclaimed(self, device_id: str) -> bool:
        """是否已被回收；查的是显式标记，不是余额。"""
        return device_id in self._reclaimed

    def reclaim_reason(self, device_id: str) -> Optional[str]:
        """回收原因；未回收或原因为空时返回 ``None``。"""
        return self._reclaimed.get(device_id)

    # ── 记账 ─────────────────────────────────────────────────────
    def record(self, device_id: str, step_no: int) -> RecordResult:
        """记一步；达到上限仍可记，只有**已回收**才硬拦截。"""
        error = _text_error("device", device_id)
        if error:
            return _record_error(device_id, REASON_BAD_DEVICE, device_id)
        error = _int_error("step", step_no)
        if error:
            return _record_error(device_id, REASON_BAD_STEP, step_no)
        if device_id in self._reclaimed:
            return RecordResult(
                ok=False,
                reason=REASON_RECLAIMED_REFUSED,
                entry=None,
                status=self._status_for(device_id),
                changed=False,
                message_key=_REASON_MESSAGE_KEYS[REASON_RECLAIMED_REFUSED],
                message_params={"device": device_id, "step": step_no},
                evidence={"device_id": device_id, "step_no": step_no},
            )
        entry = StepEntry(device_id, int(step_no))
        self._entries.append(entry)
        status = self._status_for(device_id)
        return RecordResult(
            ok=True,
            reason=REASON_RECORDED,
            entry=entry,
            status=status,
            changed=True,
            message_key=_REASON_MESSAGE_KEYS[REASON_RECORDED],
            message_params={
                "device": device_id,
                "step": entry.step_no,
                "balance": status.balance,
            },
            evidence={
                "device_id": device_id,
                "step_no": entry.step_no,
                "used_global": len(self._entries),
            },
        )

    def reclaim(self, device_id: str, reason: Optional[str] = None,
                ) -> ReclaimResult:
        """回收该设备的配额；之后 ``record`` 一律拒绝。重复回收幂等。"""
        error = _text_error("device", device_id)
        if error:
            return ReclaimResult(
                ok=False, reason=REASON_BAD_DEVICE, changed=False,
                device_id=device_id if isinstance(device_id, str) else "",
                message_key=_REASON_MESSAGE_KEYS[REASON_BAD_DEVICE],
                message_params={"value": repr(device_id)},
                evidence={"invalid_input": repr(device_id)})
        if reason is not None and not isinstance(reason, str):
            return ReclaimResult(
                ok=False, reason=REASON_BAD_REASON, changed=False,
                device_id=device_id,
                message_key=_REASON_MESSAGE_KEYS[REASON_BAD_REASON],
                message_params={"value": repr(reason)},
                evidence={"invalid_input": repr(reason)})
        if device_id in self._reclaimed:
            previous = self._reclaimed[device_id]
            return ReclaimResult(
                ok=True, reason=REASON_RECLAIM_NOOP, changed=False,
                device_id=device_id, previous_reason=previous,
                reclaim_reason=previous, status=self._status_for(device_id),
                message_key=_REASON_MESSAGE_KEYS[REASON_RECLAIM_NOOP],
                message_params={"device": device_id,
                                "reason": previous or ""},
                evidence={"already_reclaimed": True})
        self._reclaimed[device_id] = reason
        return ReclaimResult(
            ok=True, reason=REASON_RECLAIM_DONE, changed=True,
            device_id=device_id, previous_reason=None, reclaim_reason=reason,
            status=self._status_for(device_id),
            message_key=_REASON_MESSAGE_KEYS[REASON_RECLAIM_DONE],
            message_params={"device": device_id, "reason": reason or ""},
            evidence={"reclaimed": True, "reason": reason or ""})

    # ── 断层与重复 ───────────────────────────────────────────────
    def gaps(self, device_id: Optional[str] = None) -> Tuple[Gap, ...]:
        """同设备内部的缺口，闭区间；不含从 0 起算的「前导缺口」。"""
        targets = self.devices() if device_id is None else (device_id,)
        result: List[Gap] = []
        for device in targets:
            steps = sorted({item.step_no for item in self._entries
                            if item.device_id == device})
            for left, right in zip(steps, steps[1:]):
                if right - left > 1:
                    result.append(Gap(device, left + 1, right - 1))
        return tuple(result)

    def duplicates(self, device_id: Optional[str] = None,
                   ) -> Tuple[StepEntry, ...]:
        """参与重复的**每一条**条目（两条重复返回两条），不丢原件。"""
        counts: Dict[Tuple[str, int], int] = {}
        for item in self._entries:
            if device_id is not None and item.device_id != device_id:
                continue
            pair = (item.device_id, item.step_no)
            counts[pair] = counts.get(pair, 0) + 1
        repeated = {pair for pair, count in counts.items() if count > 1}
        found = [item for item in self._entries
                 if (item.device_id, item.step_no) in repeated]
        found.sort(key=lambda item: (item.device_id, item.step_no))
        return tuple(found)

    def report(self) -> LedgerReport:
        """当前对账快照（全量断层与重复）。"""
        return LedgerReport(
            devices=self.devices(),
            entries=len(self._entries),
            gaps=self.gaps(),
            duplicates=self.duplicates(),
            used_global=len(self._entries),
            device_limit=self._device_limit,
            global_limit=self._global_limit,
            warn_remaining=self._warn_remaining,
        )

    # ── 合并 ─────────────────────────────────────────────────────
    def merge(self, remote: Any) -> MergeResult:
        """合并远端台账；同一份载荷重复应用是幂等空操作。"""
        entries, error = _coerce_remote(remote)
        if entries is None:
            return MergeResult(
                ok=False, reason=error, applied=False, added=0,
                gaps=self.gaps(), duplicates=self.duplicates(),
                message_key=_REASON_MESSAGE_KEYS[error],
                message_params={"value": repr(remote)},
                evidence={"invalid_input": repr(remote)})
        if not entries:
            return MergeResult(
                ok=True, reason=REASON_EMPTY_MERGE, applied=False, added=0,
                payload_digest=_payload_digest(()),
                gaps=self.gaps(), duplicates=self.duplicates(),
                message_key=_REASON_MESSAGE_KEYS[REASON_EMPTY_MERGE],
                message_params={}, evidence={"remote_entries": 0})
        digest = _payload_digest(entries)
        if digest in self._merge_marks:
            return MergeResult(
                ok=True, reason=REASON_ALREADY_MERGED, applied=False,
                added=0, payload_digest=digest,
                gaps=self.gaps(), duplicates=self.duplicates(),
                message_key=_REASON_MESSAGE_KEYS[REASON_ALREADY_MERGED],
                message_params={"digest": digest},
                evidence={"digest": digest, "remote_entries": len(entries)})
        self._entries.extend(entries)
        self._merge_marks.add(digest)
        return MergeResult(
            ok=True, reason=REASON_MERGED, applied=True, added=len(entries),
            payload_digest=digest,
            gaps=self.gaps(), duplicates=self.duplicates(),
            message_key=_REASON_MESSAGE_KEYS[REASON_MERGED],
            message_params={"added": len(entries), "digest": digest},
            evidence={"digest": digest, "remote_entries": len(entries)})

    # ── 快照 ─────────────────────────────────────────────────────
    def to_dict(self) -> Dict[str, Any]:
        """确定性快照：设备按名排序，条目按写入顺序，摘要列表排序。"""
        blocks: List[Dict[str, Any]] = []
        for device in self.devices():
            blocks.append({
                "device_id": device,
                "reclaimed": device in self._reclaimed,
                "reclaim_reason": self._reclaimed.get(device),
                "entries": [item.to_dict() for item in self.entries(device)],
                "gaps": [item.to_dict() for item in self.gaps(device)],
                "duplicates": [item.to_dict()
                               for item in self.duplicates(device)],
            })
        return {
            "schema": SCHEMA,
            "device_limit": self._device_limit,
            "global_limit": self._global_limit,
            "warn_remaining": self._warn_remaining,
            "used_global": len(self._entries),
            "devices": blocks,
            "merge_marks": sorted(self._merge_marks),
        }

    # ── 内部（无锁；调用方负责串行化）───────────────────────────
    def _status_for(self, device_id: str) -> StepStatus:
        """单设备状态：回收标记优先于余额，耗尽级别逐条列出。"""
        used_device = sum(1 for item in self._entries
                          if item.device_id == device_id)
        used_global = len(self._entries)
        device_balance = max(0, self._device_limit - used_device)
        global_balance = max(0, self._global_limit - used_global)
        balance = min(device_balance, global_balance)
        levels: List[str] = []
        if used_device >= self._device_limit:
            levels.append(LEVEL_DEVICE)
        if used_global >= self._global_limit:
            levels.append(LEVEL_GLOBAL)
        reclaimed = device_id in self._reclaimed
        if reclaimed:
            state = STEP_RECLAIMED
            levels = [LEVEL_RECLAIMED] + levels
        elif levels:
            state = STEP_EXHAUSTED
        elif 0 < balance <= self._warn_remaining:
            state = STEP_WARN
        else:
            state = STEP_OK
        if LEVEL_DEVICE in levels:
            used, limit = used_device, self._device_limit
        elif LEVEL_GLOBAL in levels:
            used, limit = used_global, self._global_limit
        else:
            used, limit = used_device, self._device_limit
        return StepStatus(
            device_id=device_id,
            state=state,
            reason=state,
            ok=True,
            balance=balance,
            device_balance=device_balance,
            global_balance=global_balance,
            used_device=used_device,
            used_global=used_global,
            device_limit=self._device_limit,
            global_limit=self._global_limit,
            reclaimed=reclaimed,
            levels=tuple(levels),
            message_key=_STATE_MESSAGE_KEYS[state],
            message_params={
                "device": device_id,
                "balance": balance,
                "level": "+".join(levels),
                "used": used,
                "limit": limit,
                "reason": self._reclaimed.get(device_id) or "",
            },
            evidence={
                "used_device": used_device,
                "used_global": used_global,
                "device_limit": self._device_limit,
                "global_limit": self._global_limit,
                "reclaimed": reclaimed,
            },
        )


def format_message(msg_key: str, lang: str = "zh", **params: Any) -> str:
    """从 :data:`I18N_ENTRIES` 渲染一条词条（本模块唯一的「出文案」出口）。

    第一个形参故意叫 ``msg_key`` 而不是 ``key``：调用方常把占位符展开成关键字
    参数，若其中一个占位符叫 ``key``，形参同名会触发
    ``TypeError: got multiple values for argument 'key'``。本项目已两次踩到，
    故固定命名 ``msg_key``。

    找不到词条时原样返回 ``msg_key``（机器码，不是自然语言）；找不到语种时
    回退 ``zh``；格式化失败时返回模板本身，不吞异常再拼英文兜底。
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
#: 本批不改语种文件；key 与 ``MESSAGE_KEYS`` 一一对应，占位符跨语种一致。
I18N_ENTRIES: Dict[str, Dict[str, str]] = {
    "core.step_ledger.state.ok": {
        "zh": "设备 {device} 可以继续：剩余 {balance} 步",
        "en": "Device {device} may continue: {balance} step(s) left",
        "ja": "デバイス {device} は続行可能です。残り {balance} ステップ",
        "ko": "디바이스 {device}는 계속 진행할 수 있습니다. 남은 단계 {balance}개",
        "es": "El dispositivo {device} puede continuar: quedan {balance} paso(s)",
        "fr": "L'appareil {device} peut continuer : {balance} étape(s) restante(s)",
        "de": "Gerät {device} kann fortfahren: {balance} Schritt(e) übrig",
        "ru": "Устройство {device} может продолжить: осталось шагов {balance}",
        "pt": "O dispositivo {device} pode continuar: {balance} passo(s) restante(s)",
        "zh-TW": "裝置 {device} 可以繼續：剩餘 {balance} 步",
    },
    "core.step_ledger.state.warn": {
        "zh": "设备 {device} 接近步数上限：剩余 {balance} 步",
        "en": "Device {device} is near its step limit: {balance} step(s) left",
        "ja": "デバイス {device} はステップ上限に近づいています。残り {balance} ステップ",
        "ko": "디바이스 {device}가 단계 한도에 근접했습니다. 남은 단계 {balance}개",
        "es": "El dispositivo {device} está cerca de su límite: quedan {balance} paso(s)",
        "fr": "L'appareil {device} approche de sa limite : {balance} étape(s) restante(s)",
        "de": "Gerät {device} nähert sich dem Schrittlimit: {balance} Schritt(e) übrig",
        "ru": "Устройство {device} близко к лимиту шагов: осталось {balance}",
        "pt": "O dispositivo {device} está perto do limite: {balance} passo(s) restante(s)",
        "zh-TW": "裝置 {device} 接近步數上限：剩餘 {balance} 步",
    },
    "core.step_ledger.state.exhausted": {
        "zh": "设备 {device} 步数已耗尽：{level} 级上限触发（已用 {used}，上限 {limit}）",
        "en": "Device {device} has exhausted its steps: the {level} limit was hit (used {used}, limit {limit})",
        "ja": "デバイス {device} のステップを使い切りました。{level} 上限に到達（使用 {used}、上限 {limit}）",
        "ko": "디바이스 {device}의 단계가 소진되었습니다. {level} 한도 도달(사용 {used}, 한도 {limit})",
        "es": "El dispositivo {device} agotó sus pasos: se alcanzó el límite {level} (usados {used}, límite {limit})",
        "fr": "L'appareil {device} a épuisé ses étapes : limite {level} atteinte (utilisé {used}, limite {limit})",
        "de": "Gerät {device} hat seine Schritte erschöpft: Limit {level} erreicht (verbraucht {used}, Limit {limit})",
        "ru": "Устройство {device} исчерпало шаги: сработал лимит {level} (использовано {used}, лимит {limit})",
        "pt": "O dispositivo {device} esgotou os passos: o limite {level} foi atingido (usados {used}, limite {limit})",
        "zh-TW": "裝置 {device} 步數已耗盡：{level} 級上限觸發（已用 {used}，上限 {limit}）",
    },
    "core.step_ledger.state.reclaimed": {
        "zh": "设备 {device} 的配额已被回收（原因 {reason}），不可再走",
        "en": "Device {device} has had its quota reclaimed (reason {reason}); it may not step again",
        "ja": "デバイス {device} の割り当ては回収済みです（理由 {reason}）。これ以上進めません",
        "ko": "디바이스 {device}의 할당량이 회수되었습니다(사유 {reason}). 더 이상 진행할 수 없습니다",
        "es": "La cuota del dispositivo {device} fue recuperada (motivo {reason}); no puede avanzar más",
        "fr": "Le quota de l'appareil {device} a été récupéré (motif {reason}) ; il ne peut plus avancer",
        "de": "Das Kontingent von Gerät {device} wurde zurückgeholt (Grund {reason}); es kann nicht weiterlaufen",
        "ru": "Квота устройства {device} отозвана (причина {reason}); дальнейшие шаги невозможны",
        "pt": "A cota do dispositivo {device} foi recuperada (motivo {reason}); ele não pode mais avançar",
        "zh-TW": "裝置 {device} 的配額已被回收（原因 {reason}），不可再走",
    },
    "core.step_ledger.reason.recorded": {
        "zh": "已记录设备 {device} 的第 {step} 步（剩余 {balance}）",
        "en": "Recorded step {step} for device {device} ({balance} step(s) left)",
        "ja": "デバイス {device} のステップ {step} を記録しました（残り {balance}）",
        "ko": "디바이스 {device}의 {step}번째 단계를 기록했습니다(남은 {balance}개)",
        "es": "Registrado el paso {step} del dispositivo {device} (quedan {balance})",
        "fr": "Étape {step} enregistrée pour l'appareil {device} ({balance} restante(s))",
        "de": "Schritt {step} für Gerät {device} erfasst ({balance} übrig)",
        "ru": "Записан шаг {step} устройства {device} (осталось {balance})",
        "pt": "Passo {step} registrado para o dispositivo {device} ({balance} restante(s))",
        "zh-TW": "已記錄裝置 {device} 的第 {step} 步（剩餘 {balance}）",
    },
    "core.step_ledger.reason.reclaimed_refused": {
        "zh": "设备 {device} 已被回收，拒绝记录第 {step} 步",
        "en": "Device {device} has been reclaimed; refusing to record step {step}",
        "ja": "デバイス {device} は回収済みのため、ステップ {step} の記録を拒否しました",
        "ko": "디바이스 {device}는 회수되었으므로 {step}번째 단계 기록을 거부합니다",
        "es": "El dispositivo {device} fue recuperado; se rechaza registrar el paso {step}",
        "fr": "L'appareil {device} a été récupéré ; enregistrement de l'étape {step} refusé",
        "de": "Gerät {device} wurde zurückgeholt; Schritt {step} wird nicht erfasst",
        "ru": "Устройство {device} отозвано; запись шага {step} отклонена",
        "pt": "O dispositivo {device} foi recuperado; registro do passo {step} recusado",
        "zh-TW": "裝置 {device} 已被回收，拒絕記錄第 {step} 步",
    },
    "core.step_ledger.reason.reclaim_done": {
        "zh": "已回收设备 {device} 的配额（原因 {reason}）",
        "en": "Reclaimed the quota of device {device} (reason {reason})",
        "ja": "デバイス {device} の割り当てを回収しました（理由 {reason}）",
        "ko": "디바이스 {device}의 할당량을 회수했습니다(사유 {reason})",
        "es": "Se recuperó la cuota del dispositivo {device} (motivo {reason})",
        "fr": "Quota de l'appareil {device} récupéré (motif {reason})",
        "de": "Kontingent von Gerät {device} zurückgeholt (Grund {reason})",
        "ru": "Квота устройства {device} отозвана (причина {reason})",
        "pt": "Cota do dispositivo {device} recuperada (motivo {reason})",
        "zh-TW": "已回收裝置 {device} 的配額（原因 {reason}）",
    },
    "core.step_ledger.reason.reclaim_noop": {
        "zh": "设备 {device} 此前已被回收（原因 {reason}），本次无变化",
        "en": "Device {device} was already reclaimed (reason {reason}); nothing changed",
        "ja": "デバイス {device} は既に回収済みです（理由 {reason}）。変更はありません",
        "ko": "디바이스 {device}는 이미 회수되었습니다(사유 {reason}). 변경 없음",
        "es": "El dispositivo {device} ya estaba recuperado (motivo {reason}); sin cambios",
        "fr": "L'appareil {device} était déjà récupéré (motif {reason}) ; aucun changement",
        "de": "Gerät {device} war bereits zurückgeholt (Grund {reason}); keine Änderung",
        "ru": "Устройство {device} уже было отозвано (причина {reason}); изменений нет",
        "pt": "O dispositivo {device} já estava recuperado (motivo {reason}); nada mudou",
        "zh-TW": "裝置 {device} 先前已被回收（原因 {reason}），本次無變化",
    },
    "core.step_ledger.reason.merged": {
        "zh": "已合并远端台账：新增 {added} 条记录（摘要 {digest}）",
        "en": "Merged remote ledger: {added} entries added (digest {digest})",
        "ja": "リモート台帳を統合しました。{added} 件を追加（摘要 {digest}）",
        "ko": "원격 원장을 병합했습니다. {added}개 항목 추가(요약 {digest})",
        "es": "Se fusionó el libro remoto: {added} entradas añadidas (resumen {digest})",
        "fr": "Registre distant fusionné : {added} entrées ajoutées (résumé {digest})",
        "de": "Remote-Ledger zusammengeführt: {added} Einträge hinzugefügt (Digest {digest})",
        "ru": "Удалённый журнал объединён: добавлено записей {added} (дайджест {digest})",
        "pt": "Livro remoto mesclado: {added} entradas adicionadas (resumo {digest})",
        "zh-TW": "已合併遠端台賬：新增 {added} 條記錄（摘要 {digest}）",
    },
    "core.step_ledger.reason.already_merged": {
        "zh": "远端台账此前已合并（摘要 {digest}），本次未改动",
        "en": "Remote ledger was already merged (digest {digest}); nothing changed",
        "ja": "リモート台帳は既に統合済みです（摘要 {digest}）。変更はありません",
        "ko": "원격 원장은 이미 병합되었습니다(요약 {digest}). 변경 없음",
        "es": "El libro remoto ya estaba fusionado (resumen {digest}); sin cambios",
        "fr": "Le registre distant était déjà fusionné (résumé {digest}) ; aucun changement",
        "de": "Remote-Ledger war bereits zusammengeführt (Digest {digest}); keine Änderung",
        "ru": "Удалённый журнал уже был объединён (дайджест {digest}); изменений нет",
        "pt": "O livro remoto já estava mesclado (resumo {digest}); nada mudou",
        "zh-TW": "遠端台賬先前已合併（摘要 {digest}），本次未改動",
    },
    "core.step_ledger.reason.empty_merge": {
        "zh": "远端台账没有记录，未做改动",
        "en": "Remote ledger has no entries; nothing changed",
        "ja": "リモート台帳に記録はありません。変更はありません",
        "ko": "원격 원장에 기록이 없어 변경하지 않았습니다",
        "es": "El libro remoto no tiene entradas; sin cambios",
        "fr": "Le registre distant ne contient aucune entrée ; aucun changement",
        "de": "Remote-Ledger enthält keine Einträge; keine Änderung",
        "ru": "В удалённом журнале нет записей; изменений нет",
        "pt": "O livro remoto não tem entradas; nada mudou",
        "zh-TW": "遠端台賬沒有記錄，未做改動",
    },
    "core.step_ledger.error.bad_remote": {
        "zh": "远端台账格式无法识别，得到 {value}",
        "en": "Unrecognized remote ledger format, got {value}",
        "ja": "リモート台帳の形式を認識できません（実際: {value}）",
        "ko": "원격 원장 형식을 인식할 수 없습니다(실제: {value})",
        "es": "Formato de libro remoto no reconocido, se recibió {value}",
        "fr": "Format de registre distant non reconnu, reçu {value}",
        "de": "Remote-Ledger-Format nicht erkannt, erhalten {value}",
        "ru": "Формат удалённого журнала не распознан, получено {value}",
        "pt": "Formato de livro remoto não reconhecido, recebido {value}",
        "zh-TW": "遠端台賬格式無法識別，得到 {value}",
    },
    "core.step_ledger.error.bad_device": {
        "zh": "device_id 必须是非空字符串，得到 {value}",
        "en": "device_id must be a non-empty string, got {value}",
        "ja": "device_id は空でない文字列である必要があります（実際: {value}）",
        "ko": "device_id는 비어 있지 않은 문자열이어야 합니다(실제: {value})",
        "es": "device_id debe ser una cadena no vacía, se recibió {value}",
        "fr": "device_id doit être une chaîne non vide, reçu {value}",
        "de": "device_id muss eine nicht leere Zeichenkette sein, erhalten {value}",
        "ru": "device_id должен быть непустой строкой, получено {value}",
        "pt": "device_id deve ser uma string não vazia, recebido {value}",
        "zh-TW": "device_id 必須是非空字串，得到 {value}",
    },
    "core.step_ledger.error.bad_step": {
        "zh": "step_no 必须是 >= 0 的整数且不能是布尔值，得到 {value}",
        "en": "step_no must be an integer >= 0 and not a bool, got {value}",
        "ja": "step_no は 0 以上の整数で、真偽値は不可です（実際: {value}）",
        "ko": "step_no는 0 이상의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "step_no debe ser un entero >= 0 y no un booleano, se recibió {value}",
        "fr": "step_no doit être un entier >= 0 et non un booléen, reçu {value}",
        "de": "step_no muss eine ganze Zahl >= 0 und kein Boolescher Wert sein, erhalten {value}",
        "ru": "step_no должен быть целым числом >= 0 и не логическим, получено {value}",
        "pt": "step_no deve ser um inteiro >= 0 e não um booleano, recebido {value}",
        "zh-TW": "step_no 必須是 >= 0 的整數且不能是布林值，得到 {value}",
    },
    "core.step_ledger.error.bad_limit": {
        "zh": "步数上限必须是 >= 1 的整数且不能是布尔值，得到 {value}",
        "en": "step limits must be integers >= 1 and not bools, got {value}",
        "ja": "ステップ上限は 1 以上の整数で、真偽値は不可です（実際: {value}）",
        "ko": "단계 한도는 1 이상의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "los límites deben ser enteros >= 1 y no booleanos, se recibió {value}",
        "fr": "les limites doivent être des entiers >= 1 et non des booléens, reçu {value}",
        "de": "Schrittlimits müssen ganze Zahlen >= 1 und keine Booleschen Werte sein, erhalten {value}",
        "ru": "лимиты шагов должны быть целыми числами >= 1 и не логическими, получено {value}",
        "pt": "os limites devem ser inteiros >= 1 e não booleanos, recebido {value}",
        "zh-TW": "步數上限必須是 >= 1 的整數且不能是布林值，得到 {value}",
    },
    "core.step_ledger.error.bad_warn_remaining": {
        "zh": "warn_remaining 必须是 >= 0 的整数且不能是布尔值，得到 {value}",
        "en": "warn_remaining must be an integer >= 0 and not a bool, got {value}",
        "ja": "warn_remaining は 0 以上の整数で、真偽値は不可です（実際: {value}）",
        "ko": "warn_remaining은 0 이상의 정수여야 하며 불리언은 허용되지 않습니다(실제: {value})",
        "es": "warn_remaining debe ser un entero >= 0 y no un booleano, se recibió {value}",
        "fr": "warn_remaining doit être un entier >= 0 et non un booléen, reçu {value}",
        "de": "warn_remaining muss eine ganze Zahl >= 0 und kein Boolescher Wert sein, erhalten {value}",
        "ru": "warn_remaining должен быть целым числом >= 0 и не логическим, получено {value}",
        "pt": "warn_remaining deve ser um inteiro >= 0 e não um booleano, recebido {value}",
        "zh-TW": "warn_remaining 必須是 >= 0 的整數且不能是布林值，得到 {value}",
    },
    "core.step_ledger.error.bad_reason": {
        "zh": "reason 必须是 None 或字符串，得到 {value}",
        "en": "reason must be None or a string, got {value}",
        "ja": "reason は None または文字列である必要があります（実際: {value}）",
        "ko": "reason은 None 또는 문자열이어야 합니다(실제: {value})",
        "es": "reason debe ser None o una cadena, se recibió {value}",
        "fr": "reason doit être None ou une chaîne, reçu {value}",
        "de": "reason muss None oder eine Zeichenkette sein, erhalten {value}",
        "ru": "reason должен быть None или строкой, получено {value}",
        "pt": "reason deve ser None ou uma string, recebido {value}",
        "zh-TW": "reason 必須是 None 或字串，得到 {value}",
    },
    "core.step_ledger.report.summary": {
        "zh": "台账：{devices} 台设备，{entries} 条记录，断层 {gaps} 处，重复 {duplicates} 条",
        "en": "ledger: {devices} device(s), {entries} entries, {gaps} gap(s), {duplicates} duplicate(s)",
        "ja": "台帳：デバイス {devices} 台、記録 {entries} 件、断層 {gaps} 箇所、重複 {duplicates} 件",
        "ko": "원장: 디바이스 {devices}대, 기록 {entries}건, 단층 {gaps}곳, 중복 {duplicates}건",
        "es": "libro: {devices} dispositivo(s), {entries} entradas, {gaps} hueco(s), {duplicates} duplicado(s)",
        "fr": "registre : {devices} appareil(s), {entries} entrées, {gaps} trou(s), {duplicates} doublon(s)",
        "de": "Ledger: {devices} Gerät(e), {entries} Einträge, {gaps} Lücke(n), {duplicates} Duplikat(e)",
        "ru": "журнал: устройств {devices}, записей {entries}, разрывов {gaps}, дубликатов {duplicates}",
        "pt": "livro: {devices} dispositivo(s), {entries} entradas, {gaps} lacuna(s), {duplicates} duplicado(s)",
        "zh-TW": "台賬：{devices} 台裝置，{entries} 條記錄，斷層 {gaps} 處，重複 {duplicates} 條",
    },
}
