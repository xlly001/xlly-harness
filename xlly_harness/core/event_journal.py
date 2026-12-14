# -*- coding: utf-8 -*-
"""可校验的事件日志：只追加 JSONL + 逐条哈希链。

定位
----
纯标准库、单文件的**库层**。它不订阅事件总线、不执行 Agent、不决定业务语义，
只负责把调用方给的事件按顺序落到一行 JSON 上，并让「这一行有没有被改过 /
中间有没有被删过」可以被**指到具体行号**地回答。Windows / Linux / macOS /
Termux 走同一份代码，模块内没有任何 ``os.name`` / ``platform.system`` 分支。

一行一条记录，字段固定：

``schema / seq / ts / session_id / task_id / type / payload / prev_hash / hash``

链式校验
--------
- ``seq`` 从 1 开始严格连续；
- ``prev_hash`` 等于**前一条记录的 ``hash``**，第一条为 ``GENESIS_HASH``
  （64 个 ``0``）；
- ``hash = sha256(canonical(记录去掉 hash 字段))``，canonical 采用
  ``json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False,
  allow_nan=False)``，因此键序、空白、非有限数值都只有一种写法。

``verify_chain()`` 返回 ``ChainReport`` 而不是布尔值：断链时带着
``line_no``（物理行号，1 起）、``seq``、``reason``、``detail``、``checked``。
这样调用方既能判真假，也能直接告诉用户「第几行、因为什么」：

- 中间某行被**改**：该行自身的 ``hash`` 对不上 -> ``hash_mismatch``；
- 中间某行被**删**：后一行 ``seq`` 跳号 -> ``seq_gap``（同时 ``prev_hash``
  也会断，但先报更直观的 seq 缺口）；
- 非 JSON / 非对象 / 缺字段 / seq 类型不对：分别有稳定 reason；
- 只报**第一处**断链，后面的不再继续猜——链一旦断，后续位置的解释都不可信。

为什么改/删能分开
------------------
``hash`` 覆盖了本条除自身 ``hash`` 外的全部字段（含 ``prev_hash``），所以改
payload 只会让**本行**自校验失败；删行不会改动任何现存行的字节，本行自校验
仍通过，但 ``seq`` 连续性与 ``prev_hash`` 指向都会在**下一行**暴露。两条判据
各管一种事故，不靠启发式猜测。

``replay`` 的容错
-----------------
文件里出现非 JSON 的损坏行（截断写、手工粘贴、磁盘坏块）时，``replay``
**不整体失败**：坏行进 ``ReplayReport.bad_lines``（带物理行号与原因），其余
行照常解析、按 ``seq`` 升序返回。是否信任这些事件由调用方决定——``replay``
不做链校验，链校验是 ``verify_chain()`` 的职责，两件事不混。

``truncate_tail``
-----------------
只裁掉尾部 n 条记录，返回 ``TruncateReport``（``requested`` / ``dropped`` /
``kept``）。重写走 ``utils.io.save_text``（同目录 tmp -> flush -> fsync ->
os.replace），因此「裁到一半断电」不会留下半截文件。健康链裁尾之后
``verify_chain()`` 仍然通过；若保留段里本来就有坏行，verify 会如实继续报红，
不会因为「刚截断过」而被掩盖。

写盘与并发
----------
追加走 ``utils.io.append_text``（flush + fsync），失败抛
``JournalWriteError``，绝不把没落盘当成功。同一进程内用 ``RLock`` 串行化
「读尾 -> 算 hash -> 追加」；**跨进程不保证**这条读改写序列的原子性——
需要多进程写同一文件时，应由上层加锁或分文件，本模块不引入平台专属的
文件锁实现。

用户可见文本一律走 i18n key（``core.event_journal.*``）；本模块只带
zh/en 最小回退，保证 i18n 尚未合并时界面不会出现裸 key。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "JOURNAL_SCHEMA",
    "GENESIS_HASH",
    "RECORD_FIELDS",
    "REASON_BAD_JSON", "REASON_NOT_OBJECT", "REASON_MISSING_FIELD",
    "REASON_BAD_FIELD", "REASON_SEQ_GAP", "REASON_SEQ_DUPLICATE",
    "REASON_PREV_HASH", "REASON_HASH", "REASON_HASH_UNCOMPUTABLE",
    "JournalError", "JournalWriteError",
    "JournalEvent", "BadLine", "ReplayReport", "ChainReport", "TruncateReport",
    "EventJournal", "default_journal_path", "reason_text",
]

#: 文件 schema；加字段不升版，改字段语义才升版。
JOURNAL_SCHEMA = "xlly.event_journal/1"

#: 首条记录的 prev_hash（64 个 0），同时用作「期望的前值」。
GENESIS_HASH = "0" * 64

#: 每条记录必须携带的字段（``schema`` 另算，但同样参与哈希）。
RECORD_FIELDS = (
    "seq", "ts", "session_id", "task_id", "type", "payload", "prev_hash", "hash",
)

#: 断链原因（稳定机器值，写进报告，不随文案改动）。
REASON_BAD_JSON = "bad_json"
REASON_NOT_OBJECT = "not_object"
REASON_MISSING_FIELD = "missing_field"
REASON_BAD_FIELD = "bad_field"
REASON_SEQ_GAP = "seq_gap"
REASON_SEQ_DUPLICATE = "seq_duplicate"
REASON_PREV_HASH = "prev_hash_mismatch"
REASON_HASH = "hash_mismatch"
REASON_HASH_UNCOMPUTABLE = "hash_uncomputable"

_REASONS = (
    REASON_BAD_JSON, REASON_NOT_OBJECT, REASON_MISSING_FIELD, REASON_BAD_FIELD,
    REASON_SEQ_GAP, REASON_SEQ_DUPLICATE, REASON_PREV_HASH, REASON_HASH,
    REASON_HASH_UNCOMPUTABLE,
)

#: i18n 缺 key 时的最小回退（zh/en）。十语种正式词条随交付回报给出，不写入
#: 语种文件；本表只保证离线/未合并时界面不出现裸 key。
_FALLBACK = {
    "core.event_journal.err.write_failed": {
        "zh": "事件日志写入失败：{why}",
        "en": "Failed to write the event journal: {why}",
    },
    "core.event_journal.err.type_required": {
        "zh": "事件类型不能为空",
        "en": "The event type is required",
    },
    "core.event_journal.err.negative_n": {
        "zh": "截断条数不能为负：{n}",
        "en": "The truncation count cannot be negative: {n}",
    },
    "core.event_journal.err.payload_not_json": {
        "zh": "payload 不是可序列化的 JSON：{why}",
        "en": "payload is not JSON-serializable: {why}",
    },
    "core.event_journal.reason.bad_json": {
        "zh": "不是合法 JSON",
        "en": "not valid JSON",
    },
    "core.event_journal.reason.not_object": {
        "zh": "不是 JSON 对象",
        "en": "not a JSON object",
    },
    "core.event_journal.reason.missing_field": {
        "zh": "缺少必需字段",
        "en": "required field missing",
    },
    "core.event_journal.reason.bad_field": {
        "zh": "字段类型不正确",
        "en": "field has a wrong type",
    },
    "core.event_journal.reason.seq_gap": {
        "zh": "序号不连续（疑似删行）",
        "en": "sequence gap (a line was likely deleted)",
    },
    "core.event_journal.reason.seq_duplicate": {
        "zh": "序号重复或倒序",
        "en": "duplicate or out-of-order sequence",
    },
    "core.event_journal.reason.prev_hash_mismatch": {
        "zh": "前向哈希对不上（链在此断开）",
        "en": "previous hash mismatch (the chain is broken here)",
    },
    "core.event_journal.reason.hash_mismatch": {
        "zh": "本行内容被改过（哈希对不上）",
        "en": "this line was modified (hash mismatch)",
    },
    "core.event_journal.reason.hash_uncomputable": {
        "zh": "本行无法重算哈希",
        "en": "cannot recompute this line's hash",
    },
    "core.event_journal.verify.ok": {
        "zh": "链完整：已校验 {checked} 条事件",
        "en": "Chain intact: {checked} event(s) verified",
    },
    "core.event_journal.verify.broken": {
        "zh": "链在第 {line} 行断开（seq={seq}）：{reason}；{detail}",
        "en": "Chain broken at line {line} (seq={seq}): {reason}; {detail}",
    },
    "core.event_journal.replay.done": {
        "zh": "重放完成：扫描 {scanned} 条，返回 {events} 条，坏行 {bad} 条",
        "en": "Replay done: scanned {scanned}, returned {events}, bad lines {bad}",
    },
    "core.event_journal.truncate.done": {
        "zh": "已截断尾部 {dropped} 条，保留 {kept} 条",
        "en": "Truncated {dropped} tail record(s); {kept} kept",
    },
}


def _msg(key: str, **kw: Any) -> str:
    """取 i18n 文案；未合并该 key 时退回本模块 zh/en 最小表。"""
    text = None
    try:
        from ..i18n import t                      # 延迟导入，避免与 config 成环
        got = t(key, **kw)
        if got and got != key:
            text = got
    except Exception:                             # noqa: BLE001 - i18n 故障不能拖垮日志
        text = None
    if text is None:
        item = _FALLBACK.get(key) or {}
        text = item.get("zh") or item.get("en") or key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def reason_text(reason: str) -> str:
    """断链原因 -> 当前界面语言文案；未知原因原样返回（不吞信息）。"""
    text = _as_str(reason).strip()
    if not text:
        return ""
    if text not in _REASONS:
        return text
    return _msg("core.event_journal.reason." + text)


# ── 安全取值（请求/文件内容都可能脏，禁止裸 int()/strip() 炸链路）──────

def _as_str(value: Any, default: str = "") -> str:
    if value is None:
        return str(default)
    try:
        return str(value)
    except Exception:                             # noqa: BLE001
        return str(default)


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _canonical(value: Any) -> str:
    """唯一 canonical 写法：排序键、紧凑分隔、不允许 NaN/Infinity。

    ``allow_nan=False`` 是刻意的：``NaN`` 不是标准 JSON，且不同实现写出来的
    字面量不一致，放进来会让「同一内容算出不同 hash」。写侧直接拒绝，
    读侧无法重算时如实报 ``hash_uncomputable``。
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _record_hash(record: Dict[str, Any]) -> str:
    """计算一条记录的链哈希：覆盖除自身 ``hash`` 外的全部字段。"""
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


def _read_lines(path: str) -> List[str]:
    """按物理行读文件（保留行尾）；文件不存在返回空列表。

    读失败不抛给调用方：文件读不到时 replay/verify 应得到「空 + 可解释」的
    结果，而不是把异常甩到界面。写侧仍然严格（失败必须抛）。
    """
    if not path or not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return list(fh)
    except OSError:
        return []


def default_journal_path() -> str:
    """``<数据根>/event_journal/journal.jsonl``；数据根只经 ``config.ROOT_DIR``。"""
    try:
        from .. import config as _cfg
        root = _as_str(getattr(_cfg, "ROOT_DIR", "")).strip()
    except Exception:                             # noqa: BLE001
        root = ""
    if not root:
        root = os.path.join(os.path.expanduser("~"), ".xlly_harness")
    return os.path.join(root, "event_journal", "journal.jsonl")


# ── 数据模型 ──────────────────────────────────────────────────

class JournalError(RuntimeError):
    """事件日志的参数/结构错误（写失败用子类，调用方需区分）。"""


class JournalWriteError(JournalError):
    """追加/重写落盘失败。调用方必须如实上报，禁止当成功继续。"""


@dataclass(frozen=True)
class JournalEvent:
    """一条已解析的事件记录；``line_no`` 是运行时元数据，不落盘。"""

    seq: int
    ts: float
    session_id: str
    task_id: str
    type: str
    payload: Any
    prev_hash: str
    hash: str
    line_no: int = 0

    def to_dict(self) -> dict:
        """返回落盘口径的字段（不含运行时 ``line_no``）。"""
        return {
            "schema": JOURNAL_SCHEMA,
            "seq": int(self.seq),
            "ts": float(self.ts),
            "session_id": self.session_id,
            "task_id": self.task_id,
            "type": self.type,
            "payload": self.payload,
            "prev_hash": self.prev_hash,
            "hash": self.hash,
        }


@dataclass(frozen=True)
class BadLine:
    """一条无法解析为事件的物理行（``raw`` 截断，避免把巨型坏行整段回传）。"""

    line_no: int
    reason: str
    detail: str = ""
    raw: str = ""

    def to_dict(self) -> dict:
        return {
            "line_no": int(self.line_no),
            "reason": self.reason,
            "detail": self.detail,
            "raw": self.raw,
        }


@dataclass(frozen=True)
class ChainReport:
    """``verify_chain()`` 的结果：``ok=False`` 时第一个断点的位置与原因。

    刻意不实现 ``__bool__``：布尔值无法携带「第几行、为什么」，调用方必须
    显式读 ``ok`` 与 ``line_no``，避免 ``if verify_chain():`` 丢失诊断信息。
    """

    ok: bool
    line_no: int = 0
    seq: int = 0
    reason: str = ""
    detail: str = ""
    checked: int = 0
    path: str = ""

    def message(self) -> str:
        if self.ok:
            return _msg("core.event_journal.verify.ok", checked=int(self.checked))
        return _msg("core.event_journal.verify.broken",
                    line=int(self.line_no), seq=int(self.seq),
                    reason=reason_text(self.reason), detail=self.detail)

    def to_dict(self) -> dict:
        return {
            "ok": bool(self.ok),
            "line_no": int(self.line_no),
            "seq": int(self.seq),
            "reason": self.reason,
            "detail": self.detail,
            "checked": int(self.checked),
            "path": self.path,
        }


@dataclass(frozen=True)
class ReplayReport:
    """``replay()`` 的结果：事件按 ``seq`` 升序，坏行单独成列。"""

    events: Tuple[JournalEvent, ...] = ()
    bad_lines: Tuple[BadLine, ...] = ()
    scanned: int = 0
    session_id: Optional[str] = None

    def message(self) -> str:
        return _msg("core.event_journal.replay.done",
                    scanned=int(self.scanned), events=len(self.events),
                    bad=len(self.bad_lines))

    def to_dict(self) -> dict:
        return {
            "events": [e.to_dict() for e in self.events],
            "bad_lines": [b.to_dict() for b in self.bad_lines],
            "scanned": int(self.scanned),
            "session_id": self.session_id,
        }


@dataclass(frozen=True)
class TruncateReport:
    """``truncate_tail()`` 的结果：``dropped`` 是**实际**丢弃条数。"""

    requested: int = 0
    dropped: int = 0
    kept: int = 0
    path: str = ""

    def message(self) -> str:
        return _msg("core.event_journal.truncate.done",
                    dropped=int(self.dropped), kept=int(self.kept))

    def to_dict(self) -> dict:
        return {
            "requested": int(self.requested),
            "dropped": int(self.dropped),
            "kept": int(self.kept),
            "path": self.path,
        }


# ── 解析与校验（模块级，便于单测直接打） ──────────────────────

def _event_from_record(record: Any, line_no: int) -> Tuple[Optional[JournalEvent], str, str]:
    """JSON 对象 -> 事件；结构不合法时返回 ``(None, reason, detail)``。"""
    if not isinstance(record, dict):
        return None, REASON_NOT_OBJECT, "type=%s" % type(record).__name__
    seq = record.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int):
        return None, REASON_BAD_FIELD, "seq=%r" % (seq,)
    payload = record.get("payload")
    event = JournalEvent(
        seq=int(seq),
        ts=_as_float(record.get("ts"), 0.0),
        session_id=_as_str(record.get("session_id")),
        task_id=_as_str(record.get("task_id")),
        type=_as_str(record.get("type")),
        payload={} if payload is None else payload,
        prev_hash=_as_str(record.get("prev_hash")),
        hash=_as_str(record.get("hash")),
        line_no=int(line_no),
    )
    return event, "", ""


def _verify_record(record: dict, line_no: int, expected_seq: int,
                   expected_prev: str) -> Tuple[str, str, int]:
    """校验单条记录；返回 ``(reason, detail, seq)``，reason 为空表示通过。"""
    if not isinstance(record, dict):
        return REASON_NOT_OBJECT, "type=%s" % type(record).__name__, 0
    for field in RECORD_FIELDS:
        if field not in record:
            return REASON_MISSING_FIELD, "field=%s" % field, 0
    seq = record.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int):
        return REASON_BAD_FIELD, "seq=%r" % (seq,), 0
    if seq > expected_seq:
        return REASON_SEQ_GAP, "expected=%d actual=%d" % (expected_seq, seq), seq
    if seq < expected_seq:
        return REASON_SEQ_DUPLICATE, "expected=%d actual=%d" % (expected_seq, seq), seq
    prev = record.get("prev_hash")
    if prev != expected_prev:
        return (REASON_PREV_HASH,
                "expected=%s actual=%s" % (expected_prev, prev), seq)
    try:
        got = _record_hash(record)
    except (TypeError, ValueError) as exc:
        return (REASON_HASH_UNCOMPUTABLE,
                "%s: %s" % (type(exc).__name__, exc), seq)
    if got != record.get("hash"):
        return (REASON_HASH,
                "expected=%s actual=%s" % (got, record.get("hash")), seq)
    return "", "", seq


# ── 主类 ──────────────────────────────────────────────────────

class EventJournal:
    """只追加 JSONL 的链式事件日志（线程安全；跨进程需上层加锁）。"""

    def __init__(self, path: Optional[str] = None, *,
                 clock: Optional[Any] = None) -> None:
        self._lock = threading.RLock()
        self.path = _as_str(path) or default_journal_path()
        self._clock = clock if callable(clock) else time.time

    def _now(self) -> float:
        try:
            return _as_float(self._clock(), time.time())
        except Exception:                         # noqa: BLE001
            return time.time()

    def _tail_state(self) -> Tuple[int, str]:
        """返回 ``(next_seq, prev_hash)``：取最后一条结构可用的记录。

        坏行/缺字段行不参与定序——它们无法提供可信的 seq/hash；按最后一条
        **可用**记录续写，并让 ``verify_chain()`` 继续如实报出坏行。
        """
        last: Optional[dict] = None
        for raw in _read_lines(self.path):
            text = raw.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except (TypeError, ValueError):
                continue
            if not isinstance(record, dict):
                continue
            seq = record.get("seq")
            if isinstance(seq, bool) or not isinstance(seq, int):
                continue
            if not isinstance(record.get("hash"), str):
                continue
            last = record
        if last is None:
            return 1, GENESIS_HASH
        return int(last["seq"]) + 1, str(last["hash"])

    def append(self, type: str, payload: Any = None, *,
               session_id: str = "", task_id: str = "",
               ts: Optional[float] = None) -> JournalEvent:
        """追加一条事件，返回落盘后的记录（``line_no`` 未知记 0）。"""
        kind = _as_str(type).strip()
        if not kind:
            raise JournalError(_msg("core.event_journal.err.type_required"))
        moment = round(self._now() if ts is None else _as_float(ts, self._now()), 6)
        body: Dict[str, Any] = {
            "schema": JOURNAL_SCHEMA,
            "seq": 0,
            "ts": moment,
            "session_id": _as_str(session_id).strip(),
            "task_id": _as_str(task_id).strip(),
            "type": kind,
            "payload": {} if payload is None else payload,
        }
        with self._lock:
            seq, prev = self._tail_state()
            body["seq"] = seq
            body["prev_hash"] = prev
            try:
                body["hash"] = _record_hash(body)
                line = _canonical(body) + "\n"
            except (TypeError, ValueError) as exc:
                raise JournalWriteError(_msg(
                    "core.event_journal.err.payload_not_json",
                    why="%s: %s" % (exc.__class__.__name__, exc))) from exc
            from ..utils.io import append_text      # 项目唯一允许的追加出口
            ok, why = append_text(self.path, line)
            if not ok:
                raise JournalWriteError(_msg(
                    "core.event_journal.err.write_failed",
                    why=_as_str(why or "unknown")))
        return JournalEvent(
            seq=seq, ts=float(moment), session_id=body["session_id"],
            task_id=body["task_id"], type=kind, payload=body["payload"],
            prev_hash=prev, hash=body["hash"], line_no=0,
        )

    def replay(self, session_id: Optional[str] = None) -> ReplayReport:
        """按 ``seq`` 升序回放；坏行进 ``bad_lines``，其余行继续处理。"""
        sid = None if session_id is None else _as_str(session_id).strip()
        events: List[JournalEvent] = []
        bad: List[BadLine] = []
        scanned = 0
        with self._lock:
            lines = _read_lines(self.path)
        for line_no, raw in enumerate(lines, 1):
            text = raw.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except (TypeError, ValueError) as exc:
                bad.append(BadLine(line_no, REASON_BAD_JSON,
                                   str(exc), text[:200]))
                continue
            event, reason, detail = _event_from_record(record, line_no)
            if event is None:
                bad.append(BadLine(line_no, reason, detail, text[:200]))
                continue
            scanned += 1
            if sid is not None and event.session_id != sid:
                continue
            events.append(event)
        events.sort(key=lambda e: (e.seq, e.line_no))
        return ReplayReport(events=tuple(events), bad_lines=tuple(bad),
                            scanned=scanned, session_id=sid)

    def verify_chain(self) -> ChainReport:
        """校验整条链，返回第一处断链的位置与原因（不是布尔值）。"""
        with self._lock:
            lines = _read_lines(self.path)
        expected_seq = 1
        expected_prev = GENESIS_HASH
        checked = 0
        last_seq = 0
        for line_no, raw in enumerate(lines, 1):
            text = raw.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except (TypeError, ValueError) as exc:
                return ChainReport(
                    ok=False, line_no=line_no, seq=last_seq,
                    reason=REASON_BAD_JSON, detail=str(exc),
                    checked=checked, path=self.path)
            reason, detail, seq = _verify_record(
                record, line_no, expected_seq, expected_prev)
            if reason:
                return ChainReport(
                    ok=False, line_no=line_no, seq=int(seq or last_seq),
                    reason=reason, detail=detail,
                    checked=checked, path=self.path)
            expected_seq = int(seq) + 1
            expected_prev = _as_str(record.get("hash"))
            last_seq = int(seq)
            checked += 1
        return ChainReport(ok=True, line_no=0, seq=0, reason="", detail="",
                           checked=checked, path=self.path)

    def truncate_tail(self, n: int) -> TruncateReport:
        """裁掉尾部 n 条记录；返回实际丢弃条数，重写走原子写。

        ``n`` 大于总条数时按总条数计（``dropped == kept_before``），空文件
        的 ``verify_chain()`` 视为通过（``checked == 0``）。空白行不是记录，
        重写时会被归一化掉。
        """
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise JournalError(_msg("core.event_journal.err.negative_n", n=n))
        with self._lock:
            lines = [ln for ln in _read_lines(self.path) if ln.strip()]
            total = len(lines)
            dropped = min(n, total)
            kept = lines[: total - dropped]
            if dropped:
                from ..utils.io import save_text   # 同目录 tmp + fsync + replace
                ok, why = save_text(self.path, "".join(kept))
                if not ok:
                    raise JournalWriteError(_msg(
                        "core.event_journal.err.write_failed",
                        why=_as_str(why or "unknown")))
        return TruncateReport(requested=int(n), dropped=int(dropped),
                              kept=len(kept), path=self.path)
