# -*- coding: utf-8 -*-
"""断网降级队列：协同失败就**如实降级**，离线任务落本地 jsonl 后按序重放。

定位
----
纯标准库、单文件、四端可跑的**库层**。它不建连、不探测网络、不执行 Agent：
协同通道由调用方以 ``delegate`` 注入，本机执行由 ``local_run`` 注入，
重放由 ``executor`` 注入。因此 Windows / Linux / macOS / Termux 的差异
全部留在调用方，本模块不含任何 ``os.name`` / ``platform.system`` 分支。

三条不可让渡的语义
------------------
1. **绝不假装分布式**：``run_with_fallback`` 的可选结果字段 ``collaborated``
   只有在协同端真的返回结果时才是 ``True``；连不上、超时、对端拒收
   一律 ``collaborated=False`` 并把原因写进 ``reason``，同时本机单跑。
2. **重放幂等**：同一条目重放成功后状态记为 ``replayed``，再次重放只回
   ``already_replayed``，不会再调执行器；跨条目按 ``idem_key`` 去重
   （同键的第二条报 ``duplicate_idem`` 而不是再跑一遍）。
3. **不重放必须点名**：过期、目标能力变化、用户取消三种情形各自有稳定
   的 ``reason`` 常量，逐条出现在 ``ReplayReport.items`` 里；"没重放"
   永远是一条显式记录，不是静默消失。

持久化
------
只追加的 JSONL（``<数据根>/offline_queue/queue.jsonl``），一行一条事件：

``enqueue`` / ``cancel`` / ``replay_start`` / ``replay_done`` / ``replay_skip``

状态由事件折叠得出（``_fold``），因此「哪一条重放过、哪一条还没有」
可以直接从文件回答；坏行（截断、非法 JSON）跳过并计数，不拖垮整队列。
追加走 ``utils.io.append_text``（flush + fsync），写失败抛
``QueueWriteError``，绝不把没落盘当成功。

用户可见文本一律走 i18n key（``core.offline_queue.*``）；本模块只带
zh/en 最小回退，保证 i18n 尚未合并时界面不会出现裸 key。
"""
from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Iterable, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "QUEUE_SCHEMA",
    "STATUS_QUEUED", "STATUS_REPLAYED", "STATUS_CANCELLED",
    "STATUS_INTERRUPTED", "STATUS_EXPIRED", "STATUS_CAPABILITY_CHANGED",
    "STATUS_DUPLICATE_IDEM",
    "SKIP_EXPIRED", "SKIP_CAPABILITY_CHANGED", "SKIP_CANCELLED",
    "SKIP_DUPLICATE_IDEM", "SKIP_INTERRUPTED_UNKNOWN", "SKIP_ALREADY_REPLAYED",
    "DEFAULT_TTL_SECONDS",
    "QueueWriteError", "QueueEntry", "ReplayItem", "ReplayReport",
    "CollaborationOutcome", "OfflineQueue",
    "run_with_fallback", "drill", "status_text",
]

#: 队列文件 schema；加字段不升版，改字段语义才升版。
QUEUE_SCHEMA = "xlly.offline_queue/1"

#: 条目状态（折叠后），同时用作重放结果里的 ``status``。
STATUS_QUEUED = "queued"
STATUS_REPLAYED = "replayed"
STATUS_CANCELLED = "cancelled"
STATUS_INTERRUPTED = "interrupted"
STATUS_EXPIRED = "expired"
STATUS_CAPABILITY_CHANGED = "capability_changed"
STATUS_DUPLICATE_IDEM = "duplicate_idem"

#: 不重放的稳定原因（写进报告，供上层展示/统计，不随文案改动）。
SKIP_EXPIRED = "expired"
SKIP_CAPABILITY_CHANGED = "capability_changed"
SKIP_CANCELLED = "cancelled_by_user"
SKIP_DUPLICATE_IDEM = "duplicate_idem"
SKIP_INTERRUPTED_UNKNOWN = "interrupted_unknown"
SKIP_ALREADY_REPLAYED = "already_replayed"

#: 默认存活时长：离线排队的任务超过该秒数即视为过期，不再重放。
DEFAULT_TTL_SECONDS = 3600.0

#: i18n 缺 key 时的最小回退（zh/en）。正式词条块随批次交付，十语种齐全。
_FALLBACK = {
    "core.offline_queue.notice.degraded": {
        "zh": "本次未协同成功：{why}；已降级为本机单跑，任务继续执行。",
        "en": "Collaboration did not succeed this time: {why}; degraded to a local-only run, the task continues.",
    },
    "core.offline_queue.notice.degraded_queued": {
        "zh": "本次未协同成功：{why}；已降级为本机单跑，并已入离线队列（第 {seq} 条），恢复后按序重放。",
        "en": "Collaboration did not succeed this time: {why}; degraded to a local-only run and queued offline (entry {seq}) for ordered replay after recovery.",
    },
    "core.offline_queue.notice.collaborated": {
        "zh": "已由协同端 {peer} 完成。",
        "en": "Completed by collaborative peer {peer}.",
    },
    "core.offline_queue.err.peer_unreachable": {
        "zh": "协同端不可达（{err}）",
        "en": "Collaborative peer is unreachable ({err})",
    },
    "core.offline_queue.err.no_channel": {
        "zh": "没有可用的协同通道",
        "en": "No collaborative channel is available",
    },
    "core.offline_queue.err.write_failed": {
        "zh": "离线队列写入失败：{why}",
        "en": "Failed to write the offline queue: {why}",
    },
    "core.offline_queue.status.queued": {"zh": "排队中（未重放）", "en": "queued (not replayed)"},
    "core.offline_queue.status.replayed": {"zh": "已重放", "en": "replayed"},
    "core.offline_queue.status.cancelled": {"zh": "已取消（不重放）", "en": "cancelled (not replayed)"},
    "core.offline_queue.status.interrupted": {"zh": "上次重放中断，状态未知", "en": "last replay interrupted; state unknown"},
    "core.offline_queue.status.expired": {"zh": "已过期（不重放）", "en": "expired (not replayed)"},
    "core.offline_queue.status.capability_changed": {
        "zh": "目标能力已变化（不重放）",
        "en": "target capability changed (not replayed)",
    },
    "core.offline_queue.status.duplicate_idem": {
        "zh": "同幂等键已重放过（不重复执行）",
        "en": "same idempotency key already replayed (not executed again)",
    },
}


def _msg(key: str, **kw) -> str:
    """取 i18n 文案；未合并该 key 时退回本模块 zh/en 最小表。

    显式回退而不是返回裸 key：降级提示必须让用户看懂「这次没协同成功」。
    """
    text = None
    try:
        from ..i18n import t                      # 延迟导入，避免与 config 成环
        got = t(key, **kw)
        if got and got != key:
            text = got
    except Exception:                             # noqa: BLE001 - i18n 故障不能拖垮队列
        text = None
    if text is None:
        item = _FALLBACK.get(key) or {}
        text = item.get("zh") or item.get("en") or key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


#: 有对应 i18n 文案的状态集合；其余状态原样展示，不臆造翻译。
_STATUS_KEYS = frozenset((
    STATUS_QUEUED, STATUS_REPLAYED, STATUS_CANCELLED, STATUS_INTERRUPTED,
    STATUS_EXPIRED, STATUS_CAPABILITY_CHANGED, STATUS_DUPLICATE_IDEM,
))


def status_text(status: str) -> str:
    """状态 -> 当前界面语言文案；未知状态原样返回（不吞信息）。"""
    text = str(status or "")
    if text not in _STATUS_KEYS:
        return text
    return _msg("core.offline_queue.status." + text)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "y"):
        return True
    if text in ("0", "false", "no", "off", "n", ""):
        return False
    return bool(default)


def _now() -> float:
    return time.time()


def _norm_caps(values: Iterable[Any]) -> Tuple[str, ...]:
    """能力令牌归一：小写去空白、去重、排序，保证报告可复现。"""
    if isinstance(values, str):
        values = [values]
    elif not hasattr(values, "__iter__"):
        values = ()
    out = set()
    for item in values or ():
        text = str(item or "").strip().lower()
        if text:
            out.add(text)
    return tuple(sorted(out))


# ── 数据模型 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class QueueEntry:
    """一条离线排队任务（不可变快照；状态由队列事件折叠后回填）。"""

    entry_id: str = ""
    task_id: str = ""
    idem_key: str = ""
    prompt: str = ""
    required_caps: Tuple[str, ...] = ()
    target_peer: str = ""
    seq: int = 0
    created_ts: float = 0.0
    expires_ts: float = 0.0
    status: str = STATUS_QUEUED
    cancel_requested: bool = False
    attempts: int = 0
    last_replay_ts: float = 0.0
    last_result: str = ""
    last_error: str = ""
    schema_version: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "entry_id", str(self.entry_id or "").strip())
        object.__setattr__(self, "task_id", str(self.task_id or "").strip())
        object.__setattr__(self, "idem_key", str(self.idem_key or "").strip())
        object.__setattr__(self, "prompt", str(self.prompt or ""))
        object.__setattr__(self, "required_caps", _norm_caps(self.required_caps))
        object.__setattr__(self, "target_peer", str(self.target_peer or "").strip())
        object.__setattr__(self, "seq", max(0, _as_int(self.seq, 0)))
        object.__setattr__(self, "created_ts", _as_float(self.created_ts, 0.0))
        object.__setattr__(self, "expires_ts", _as_float(self.expires_ts, 0.0))
        object.__setattr__(self, "status", str(self.status or STATUS_QUEUED).strip())
        object.__setattr__(self, "cancel_requested", _as_bool(self.cancel_requested))
        object.__setattr__(self, "attempts", max(0, _as_int(self.attempts, 0)))
        object.__setattr__(self, "last_replay_ts", _as_float(self.last_replay_ts, 0.0))
        object.__setattr__(self, "last_result", str(self.last_result or ""))
        object.__setattr__(self, "last_error", str(self.last_error or ""))
        object.__setattr__(self, "schema_version", _as_int(self.schema_version, 1) or 1)

    def expired_at(self, moment: float) -> bool:
        """``expires_ts<=0`` 表示不过期；否则到点即视为过期。"""
        return self.expires_ts > 0 and moment >= self.expires_ts

    def to_dict(self) -> dict:
        return {
            "entry_id": self.entry_id,
            "task_id": self.task_id,
            "idem_key": self.idem_key,
            "prompt": self.prompt,
            "required_caps": list(self.required_caps),
            "target_peer": self.target_peer,
            "seq": int(self.seq),
            "created_ts": float(self.created_ts),
            "expires_ts": float(self.expires_ts),
            "status": self.status,
            "cancel_requested": bool(self.cancel_requested),
            "attempts": int(self.attempts),
            "last_replay_ts": float(self.last_replay_ts),
            "last_result": self.last_result,
            "last_error": self.last_error,
            "schema_version": int(self.schema_version),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "QueueEntry":
        """容忍式反序列化：未知字段忽略，脏类型回默认值，不抛异常。"""
        data = raw if isinstance(raw, Mapping) else {}
        return cls(
            entry_id=data.get("entry_id"),
            task_id=data.get("task_id"),
            idem_key=data.get("idem_key"),
            prompt=data.get("prompt"),
            required_caps=data.get("required_caps") or (),
            target_peer=data.get("target_peer"),
            seq=data.get("seq"),
            created_ts=data.get("created_ts"),
            expires_ts=data.get("expires_ts"),
            status=data.get("status"),
            cancel_requested=data.get("cancel_requested"),
            attempts=data.get("attempts"),
            last_replay_ts=data.get("last_replay_ts"),
            last_result=data.get("last_result"),
            last_error=data.get("last_error"),
            schema_version=data.get("schema_version"),
        )


@dataclass(frozen=True)
class ReplayItem:
    """单条重放结论：``skipped=True`` 时 ``reason`` 必须非空。"""

    entry_id: str
    seq: int
    status: str
    reason: str = ""
    result: str = ""
    error: str = ""
    executed: bool = False

    @property
    def skipped(self) -> bool:
        return not self.executed

    def to_dict(self) -> dict:
        return {
            "entry_id": self.entry_id,
            "seq": int(self.seq),
            "status": self.status,
            "reason": self.reason,
            "result": self.result,
            "error": self.error,
            "executed": bool(self.executed),
        }


@dataclass(frozen=True)
class ReplayReport:
    """一次重放的完整账：逐条结论 + 稳定字段名汇总。"""

    items: Tuple[ReplayItem, ...] = ()
    started_ts: float = 0.0
    finished_ts: float = 0.0
    skipped_lines: int = 0

    def counts(self) -> dict:
        """按状态计数；键固定，便于上层直接展示与断言。"""
        out = {
            STATUS_REPLAYED: 0, STATUS_QUEUED: 0, STATUS_EXPIRED: 0,
            STATUS_CAPABILITY_CHANGED: 0, STATUS_CANCELLED: 0,
            STATUS_DUPLICATE_IDEM: 0, STATUS_INTERRUPTED: 0,
        }
        for item in self.items:
            out[item.status] = out.get(item.status, 0) + 1
        return out

    def replayed(self) -> Tuple[str, ...]:
        return tuple(i.entry_id for i in self.items if i.status == STATUS_REPLAYED)

    def not_replayed(self) -> Tuple[ReplayItem, ...]:
        """没重放的条目（含原因），顺序与入队一致。"""
        return tuple(i for i in self.items if i.status != STATUS_REPLAYED)

    def to_dict(self) -> dict:
        return {
            "items": [i.to_dict() for i in self.items],
            "counts": self.counts(),
            "replayed": list(self.replayed()),
            "not_replayed": [i.to_dict() for i in self.not_replayed()],
            "started_ts": float(self.started_ts),
            "finished_ts": float(self.finished_ts),
            "skipped_lines": int(self.skipped_lines),
        }


@dataclass(frozen=True)
class CollaborationOutcome:
    """``run_with_fallback`` 的结果：``collaborated`` 是显式字段，不可猜。"""

    collaborated: bool = False
    degraded: bool = False
    where: str = ""
    result: Any = None
    reason: str = ""
    notice: str = ""
    queued: bool = False
    entry_id: str = ""
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "collaborated": bool(self.collaborated),
            "degraded": bool(self.degraded),
            "where": self.where,
            "result": self.result,
            "reason": self.reason,
            "notice": self.notice,
            "queued": bool(self.queued),
            "entry_id": self.entry_id,
            "error": self.error,
        }


# ── 持久化与状态折叠 ──────────────────────────────────────────

class QueueWriteError(RuntimeError):
    """离线队列写盘失败。调用方必须如实上报，禁止当成功继续。"""


@dataclass
class _State:
    """把 JSONL 事件折叠出来的内存状态（仅供 OfflineQueue 内部使用）。"""

    order: List[str] = field(default_factory=list)
    entries: dict = field(default_factory=dict)
    done: dict = field(default_factory=dict)
    skip: dict = field(default_factory=dict)
    started: dict = field(default_factory=dict)
    failed: dict = field(default_factory=dict)
    cancelled: set = field(default_factory=set)
    done_idem: dict = field(default_factory=dict)
    next_seq: int = 1
    skipped_lines: int = 0


def _default_queue_path() -> str:
    """``<数据根>/offline_queue/queue.jsonl``；数据根只经 ``config.ROOT_DIR``。"""
    try:
        from .. import config as _cfg
        root = str(getattr(_cfg, "ROOT_DIR", "") or "").strip()
    except Exception:                                 # noqa: BLE001
        root = ""
    if not root:
        root = os.path.join(os.path.expanduser("~"), ".xlly_harness")
    return os.path.join(root, "offline_queue", "queue.jsonl")


def _skip_status(reason: str) -> str:
    """把持久化的跳过原因映射回状态；未知原因按 queued（不臆造状态）。"""
    return {
        SKIP_EXPIRED: STATUS_EXPIRED,
        SKIP_CAPABILITY_CHANGED: STATUS_CAPABILITY_CHANGED,
        SKIP_CANCELLED: STATUS_CANCELLED,
        SKIP_DUPLICATE_IDEM: STATUS_DUPLICATE_IDEM,
    }.get(str(reason or ""), STATUS_QUEUED)


class OfflineQueue:
    """只追加 JSONL 的离线队列。线程安全；每次读写都重读文件，跨进程也一致。

    ``path`` 缺省走 ``config.ROOT_DIR``；测试传临时路径即可完全隔离。
    """

    def __init__(self, path: Optional[str] = None, *, clock: Optional[Callable[[], float]] = None) -> None:
        import threading
        self._lock = threading.RLock()
        self.path = str(path or _default_queue_path())
        self._clock = clock or time.time

    # -- 底层读写 ---------------------------------------------
    def _now(self) -> float:
        try:
            return _as_float(self._clock(), time.time())
        except Exception:                             # noqa: BLE001
            return time.time()

    def _append(self, record: Mapping[str, Any]) -> None:
        """追加一行事件；失败抛 QueueWriteError（绝不静默当成写成功）。"""
        from ..utils.io import append_text        # 项目唯一允许的追加出口
        payload = dict(record or {})
        payload["schema"] = QUEUE_SCHEMA
        payload.setdefault("ts", round(self._now(), 3))
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
        ok, why = append_text(self.path, line)
        if not ok:
            raise QueueWriteError(_msg("core.offline_queue.err.write_failed",
                                       why=str(why or "unknown")))

    def _records(self) -> Tuple[List[dict], int]:
        """读全部事件；坏行跳过并计数（截断行不能污染整队列）。"""
        if not os.path.isfile(self.path):
            return [], 0
        out: List[dict] = []
        bad = 0
        try:
            with open(self.path, encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    text = str(raw or "").strip()
                    if not text:
                        continue
                    try:
                        rec = json.loads(text)
                    except (TypeError, ValueError):
                        bad += 1
                        continue
                    if isinstance(rec, dict):
                        out.append(rec)
                    else:
                        bad += 1
        except OSError:
            return [], 0
        return out, bad

    def _fold(self, records: Sequence[dict], bad: int = 0) -> _State:
        st = _State(skipped_lines=max(0, _as_int(bad, 0)))
        for rec in records or ():
            op = str(rec.get("op") or "")
            if op == "enqueue":
                entry = QueueEntry.from_dict(rec.get("entry"))
                if not entry.entry_id:
                    st.skipped_lines += 1
                    continue
                if entry.entry_id not in st.entries:
                    st.entries[entry.entry_id] = entry
                    st.order.append(entry.entry_id)
                st.next_seq = max(st.next_seq, entry.seq + 1,
                                  _as_int(rec.get("seq"), 0) + 1)
            elif op == "cancel":
                eid = str(rec.get("entry_id") or "")
                if eid:
                    st.cancelled.add(eid)
            elif op == "replay_start":
                eid = str(rec.get("entry_id") or "")
                if eid:
                    st.started[eid] = _as_int(rec.get("attempt"), 1)
            elif op == "replay_done":
                eid = str(rec.get("entry_id") or "")
                if eid:
                    st.done[eid] = dict(rec)
                    st.started.pop(eid, None)
                    entry = st.entries.get(eid)
                    if entry is not None and entry.idem_key:
                        st.done_idem.setdefault(entry.idem_key, eid)
            elif op == "replay_failed":
                # 执行器抛错 = 状态未知（可能已产生副作用），按中断处理，不自动重跑。
                eid = str(rec.get("entry_id") or "")
                if eid:
                    st.failed[eid] = dict(rec)
                    st.started.pop(eid, None)
            elif op == "replay_skip":
                eid = str(rec.get("entry_id") or "")
                if eid:
                    st.skip[eid] = str(rec.get("reason") or "")
            st.next_seq = max(st.next_seq, _as_int(rec.get("seq"), 0) + 1)
        return st

    def _state(self) -> _State:
        records, bad = self._records()
        return self._fold(records, bad)

    # -- 公开读接口 -------------------------------------------
    def status_of(self, entry: QueueEntry, st: _State, moment: float) -> str:
        """单条状态：已重放 > 已取消 > 已记录跳过 > 中断 > 过期 > 排队。"""
        if entry.entry_id in st.done:
            return STATUS_REPLAYED
        if entry.entry_id in st.cancelled:
            return STATUS_CANCELLED
        if entry.entry_id in st.skip:
            return _skip_status(st.skip[entry.entry_id])
        if entry.entry_id in st.started or entry.entry_id in st.failed:
            return STATUS_INTERRUPTED
        if entry.expired_at(moment):
            return STATUS_EXPIRED
        return STATUS_QUEUED

    def snapshot(self, *, now: Optional[float] = None) -> List[QueueEntry]:
        """按入队顺序返回带状态快照；这是「哪条重放过/哪条没有」的直接答案。"""
        moment = self._now() if now is None else _as_float(now, self._now())
        with self._lock:
            st = self._state()
            out = []
            for eid in st.order:
                base = st.entries[eid]
                status = self.status_of(base, st, moment)
                out.append(_with_status(base, status, st))
            return out

    def pending(self, *, now: Optional[float] = None) -> List[QueueEntry]:
        """尚未重放、且没有被明确丢弃的条目（真正要重放的集合）。"""
        return [e for e in self.snapshot(now=now)
                if e.status in (STATUS_QUEUED, STATUS_INTERRUPTED)]

    def summary(self, *, now: Optional[float] = None) -> dict:
        counts = {
            STATUS_QUEUED: 0, STATUS_REPLAYED: 0, STATUS_CANCELLED: 0,
            STATUS_INTERRUPTED: 0, STATUS_EXPIRED: 0,
            STATUS_CAPABILITY_CHANGED: 0, STATUS_DUPLICATE_IDEM: 0,
        }
        for entry in self.snapshot(now=now):
            counts[entry.status] = counts.get(entry.status, 0) + 1
        with self._lock:
            skipped_lines = self._state().skipped_lines
        return {"path": self.path, "total": sum(counts.values()),
                "counts": counts, "skipped_lines": skipped_lines}

    # -- 写入 -------------------------------------------------
    def enqueue(
        self,
        task_id: str,
        prompt: str = "",
        *,
        idem_key: str = "",
        required_caps: Iterable[Any] = (),
        target_peer: str = "",
        ttl: Optional[float] = DEFAULT_TTL_SECONDS,
        expires_ts: Optional[float] = None,
        now: Optional[float] = None,
    ) -> QueueEntry:
        """离线入队一条任务；返回落盘后的快照（``seq`` 为入队序号）。"""
        moment = self._now() if now is None else _as_float(now, self._now())
        with self._lock:
            st = self._state()
            seq = st.next_seq
            entry = QueueEntry(
                entry_id="oq-" + uuid.uuid4().hex[:12],
                task_id=str(task_id or ""),
                idem_key=str(idem_key or task_id or ""),
                prompt=str(prompt or ""),
                required_caps=_norm_caps(required_caps),
                target_peer=str(target_peer or ""),
                seq=seq,
                created_ts=moment,
                expires_ts=(_as_float(expires_ts, 0.0) if expires_ts is not None
                            else moment + max(0.0, _as_float(ttl, DEFAULT_TTL_SECONDS))),
            )
            self._append({"op": "enqueue", "seq": seq, "entry": entry.to_dict()})
            return entry

    def cancel(self, entry_id: str, *, now: Optional[float] = None) -> bool:
        """用户取消：落一条 cancel 事件；重放时会显式报 cancelled_by_user。"""
        eid = str(entry_id or "").strip()
        if not eid:
            return False
        with self._lock:
            st = self._state()
            if eid not in st.entries or eid in st.done:
                return False
            self._append({"op": "cancel", "entry_id": eid,
                          "ts": round(self._now() if now is None else _as_float(now), 3)})
            return True

    # -- 重放 -------------------------------------------------
    def replay(
        self,
        executor: Callable[[QueueEntry], Any],
        *,
        capability: Optional[Iterable[Any]] = None,
        now: Optional[float] = None,
        allow_uncertain_retry: bool = False,
    ) -> ReplayReport:
        """按入队顺序重放；每条都给结论（执行了 / 跳过 + 稳定原因）。

        ``capability`` 为 ``None`` 表示调用方没给能力信息，此时**不判**能力变化
        （没有信息就不臆造）。``allow_uncertain_retry`` 为 ``False`` 时，
        上次中断/执行器抛错的条目不会被自动再跑一遍（可能已有副作用）。
        """
        if not callable(executor):
            raise TypeError("executor 必须可调用")
        moment = self._now() if now is None else _as_float(now, self._now())
        caps = None if capability is None else set(_norm_caps(capability))
        items: List[ReplayItem] = []
        with self._lock:
            st = self._state()
            for eid in st.order:
                items.append(self._replay_one(
                    st.entries[eid], st, executor, caps, moment,
                    allow_uncertain_retry))
            skipped = st.skipped_lines
        return ReplayReport(items=tuple(items), started_ts=moment,
                            finished_ts=self._now(), skipped_lines=skipped)

    def _replay_one(self, entry: QueueEntry, st: _State, executor, caps,
                    moment: float, allow_uncertain_retry: bool) -> ReplayItem:
        eid = entry.entry_id
        done = st.done.get(eid)
        if done:
            return ReplayItem(eid, entry.seq, STATUS_REPLAYED,
                              reason=SKIP_ALREADY_REPLAYED,
                              result=str(done.get("result") or ""))
        if eid in st.cancelled:
            return self._skip(entry, st, STATUS_CANCELLED, SKIP_CANCELLED)
        other = st.done_idem.get(entry.idem_key) if entry.idem_key else ""
        if other and other != eid:
            return self._skip(entry, st, STATUS_DUPLICATE_IDEM, SKIP_DUPLICATE_IDEM)
        if (eid in st.started or eid in st.failed) and not allow_uncertain_retry:
            err = str((st.failed.get(eid) or {}).get("error") or "")
            return ReplayItem(eid, entry.seq, STATUS_INTERRUPTED,
                              reason=SKIP_INTERRUPTED_UNKNOWN, error=err)
        if entry.expired_at(moment):
            return self._skip(entry, st, STATUS_EXPIRED, SKIP_EXPIRED)
        if caps is not None and not set(entry.required_caps).issubset(caps):
            return self._skip(entry, st, STATUS_CAPABILITY_CHANGED,
                              SKIP_CAPABILITY_CHANGED)
        attempt = max(1, _as_int(st.started.get(eid), 0) + 1)
        self._append({"op": "replay_start", "entry_id": eid, "attempt": attempt})
        st.started[eid] = attempt
        try:
            result = executor(entry)
        except Exception as exc:                       # noqa: BLE001
            err = ("%s: %s" % (type(exc).__name__, exc))[:500]
            self._append({"op": "replay_failed", "entry_id": eid,
                          "attempt": attempt, "error": err})
            st.failed[eid] = {"attempt": attempt, "error": err,
                              "ts": self._now()}
            st.started.pop(eid, None)
            return ReplayItem(eid, entry.seq, STATUS_INTERRUPTED,
                              reason=SKIP_INTERRUPTED_UNKNOWN, error=err,
                              executed=True)
        text = str(result if result is not None else "")
        self._append({"op": "replay_done", "entry_id": eid,
                      "attempt": attempt, "result": text[:2000]})
        st.done[eid] = {"attempt": attempt, "result": text[:2000],
                        "ts": self._now()}
        st.started.pop(eid, None)
        st.failed.pop(eid, None)
        if entry.idem_key:
            st.done_idem.setdefault(entry.idem_key, eid)
        return ReplayItem(eid, entry.seq, STATUS_REPLAYED, result=text,
                          executed=True)

    def _skip(self, entry: QueueEntry, st: _State, status: str,
              reason: str) -> ReplayItem:
        """记录一次「不重放」；同原因重复调用不再追加事件（文件不膨胀）。"""
        if st.skip.get(entry.entry_id) != reason:
            self._append({"op": "replay_skip", "entry_id": entry.entry_id,
                          "reason": reason})
        st.skip[entry.entry_id] = reason
        return ReplayItem(entry.entry_id, entry.seq, status, reason=reason)


def _with_status(entry: QueueEntry, status: str, st: _State) -> QueueEntry:
    """把折叠出的状态/尝试次数/结果回填到条目快照（不修改磁盘）。"""
    done = st.done.get(entry.entry_id) or {}
    failed = st.failed.get(entry.entry_id) or {}
    rec = done or failed
    attempts = max(entry.attempts,
                   _as_int(st.started.get(entry.entry_id), 0),
                   _as_int(rec.get("attempt"), 0))
    last_ts = _as_float(rec.get("ts"), entry.last_replay_ts) if rec else entry.last_replay_ts
    return replace(
        entry, status=status, attempts=attempts, last_replay_ts=last_ts,
        last_result=str(done.get("result") or entry.last_result),
        last_error=str(failed.get("error") or entry.last_error))


# ── 协同失败 → 本机降级（显式 collaborated=False）──────────────

def _degrade_outcome(
    task_id: str,
    prompt: str,
    why: str,
    error: str,
    local_run: Callable[[str], Any],
    queue: Optional[OfflineQueue],
    *,
    peer: str,
    required_caps: Iterable[Any],
    ttl: Optional[float],
    now: Optional[float],
    enqueue_on_failure: bool,
) -> CollaborationOutcome:
    """统一的降级路径：先入队（可选），再本机单跑，最后如实组装结果。

    队列写失败**不吞**：降级照做，但 ``queued=False``，失败原因同时进
    ``error`` 与 ``notice``，避免把「没入队」说成「已入队」。
    """
    entry_id = ""
    seq = 0
    queued = False
    write_err = ""
    if queue is not None and enqueue_on_failure:
        try:
            entry = queue.enqueue(
                task_id, prompt, required_caps=required_caps,
                target_peer=peer, ttl=ttl, now=now)
            entry_id, seq, queued = entry.entry_id, entry.seq, True
        except QueueWriteError as exc:
            write_err = str(exc)
    result = local_run(prompt)          # 本机单跑：它自己的异常不在这里吞掉
    if queued:
        notice = _msg("core.offline_queue.notice.degraded_queued", why=why, seq=seq)
    else:
        notice = _msg("core.offline_queue.notice.degraded", why=why)
    if write_err:
        notice = notice + " / " + write_err
    return CollaborationOutcome(
        collaborated=False, degraded=True, where="local", result=result,
        reason=why, notice=notice, queued=queued, entry_id=entry_id,
        error="; ".join(x for x in (error, write_err) if x))


def run_with_fallback(
    task_id: str,
    prompt: str,
    *,
    delegate: Optional[Callable[[str, str], Any]] = None,
    peer: str = "",
    local_run: Callable[[str], Any],
    queue: Optional[OfflineQueue] = None,
    required_caps: Iterable[Any] = (),
    ttl: Optional[float] = DEFAULT_TTL_SECONDS,
    now: Optional[float] = None,
    enqueue_on_failure: bool = True,
) -> CollaborationOutcome:
    """先试协同端，连不上就降级本机单跑，并返回**显式**协同结果。

    ``delegate(peer, prompt)`` 正常返回才 ``collaborated=True``；
    抛任何异常（连接拒绝 / 超时 / 对端拒收）都视为协同失败，
    ``collaborated=False`` + ``reason`` + 入队（若给了 ``queue``）。
    """
    if not callable(local_run):
        raise TypeError("local_run 必须可调用")
    if callable(delegate):
        try:
            result = delegate(peer, prompt)
        except Exception as exc:                       # noqa: BLE001
            detail = "%s: %s" % (type(exc).__name__, exc)
            why = _msg("core.offline_queue.err.peer_unreachable", err=detail)
            return _degrade_outcome(
                task_id, prompt, why, why, local_run, queue, peer=peer,
                required_caps=required_caps, ttl=ttl, now=now,
                enqueue_on_failure=enqueue_on_failure)
        return CollaborationOutcome(
            collaborated=True, where="peer:" + str(peer or ""), result=result,
            notice=_msg("core.offline_queue.notice.collaborated",
                        peer=str(peer or "-")))
    why = _msg("core.offline_queue.err.no_channel")
    return _degrade_outcome(
        task_id, prompt, why, why, local_run, queue, peer=peer,
        required_caps=required_caps, ttl=ttl, now=now,
        enqueue_on_failure=enqueue_on_failure)


# ── 完整演练 ──────────────────────────────────────────────────

def drill(*, path: Optional[str] = None) -> dict:
    """断网入队 3 条 → 恢复 → 重放 → 逐条报状态（第 2 条因过期被丢弃）。

    返回纯数据字典，不打印；调用方可直接展示或断言。``path`` 缺省时在
    临时目录建队列，并在进程退出时清理。
    返回字段：``offline``（三条断网结果）/ ``first_pass`` / ``second_pass``
    （两次重放账本）/ ``executor_calls``（真实执行顺序）/ ``entries``
    （逐条状态与原因）/ ``summary``。
    """
    import atexit
    import shutil
    import tempfile

    if path:
        qpath = str(path)
    else:
        root = tempfile.mkdtemp(prefix="xlly-offline-queue-drill-")
        atexit.register(shutil.rmtree, root, True)
        qpath = os.path.join(root, "queue.jsonl")
    clock = {"t": 1_700_000_000.0}
    queue = OfflineQueue(qpath, clock=lambda: clock["t"])

    def _offline(_peer, _prompt):
        raise OSError("peer unreachable (simulated)")

    def _local(text):
        return "local:" + str(text)

    offline = []
    # (task_id, prompt, 所需能力, TTL)；第 2 条 TTL=10s，恢复时已过期。
    plan = [("task-1", "采集 A", {"shell"}, 3600.0),
            ("task-2", "采集 B", {"shell"}, 10.0),
            ("task-3", "采集 C", {"shell"}, 3600.0)]
    for task_id, prompt, caps, ttl in plan:
        out = run_with_fallback(
            task_id, prompt, delegate=_offline, peer="peer-a",
            local_run=_local, queue=queue, required_caps=caps,
            ttl=ttl, now=clock["t"])
        offline.append({"task_id": task_id,
                        "collaborated": out.collaborated,
                        "queued": out.queued,
                        "reason": out.reason,
                        "notice": out.notice})
    clock["t"] += 60.0                       # 恢复；task-2 的过期时刻是 +10s

    calls = []

    def _executor(entry):
        calls.append(entry.task_id)
        return "replayed:" + entry.task_id

    first = queue.replay(_executor, capability={"shell"}, now=clock["t"])
    second = queue.replay(_executor, capability={"shell"}, now=clock["t"])
    snap = {e.entry_id: e for e in queue.snapshot(now=clock["t"])}
    entries = []
    for item in first.items:
        entry = snap.get(item.entry_id)
        entries.append({
            "seq": item.seq,
            "task_id": entry.task_id if entry is not None else "",
            "status": item.status,
            "label": status_text(item.status),
            "reason": item.reason,
            "executed": item.executed,
        })
    dropped = next((e for e in entries if e["seq"] == 2), {})
    return {
        "queue_path": qpath,
        "offline": offline,
        "first_pass": first.to_dict(),
        "second_pass": second.to_dict(),
        "executor_calls": list(calls),
        "entries": entries,
        "dropped_second_entry": dropped,
        "summary": queue.summary(now=clock["t"]),
        "idempotent": calls == ["task-1", "task-3"],
    }
