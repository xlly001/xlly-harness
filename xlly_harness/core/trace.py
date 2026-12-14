# -*- coding: utf-8 -*-
"""本地结构化 trace：落盘、轮转、脱敏、只读回放（R136.83）。

为什么要有它
------------
「我回来收结果，中间不用守着任何设备」成立的前提是**事后能查清它做了什么**。
本模块只做旁路记录：每轮每步一行 JSON，不阻断主流程，不重放副作用。

与 ``event_bus`` 的关系
----------------------
两条路都保留：

1. **独立埋点（主路径）**：调用方在工具执行前后直接 ``TraceSink.record(...)``；
   这样 trace 不依赖事件总线是否启用，也不受订阅端背压影响。
2. **事件订阅（可选）**：``TraceEventSubscriber`` 把 ``tool_call`` / ``task_state``
   事件转成记录。订阅端是 ``async def __call__``，**不是**同步 handler ——
   同步 handler 会占死事件循环，这是另一条线实测出的坑。写盘本身是阻塞 I/O，
   因此放进 ``run_in_executor``，避免拖慢总线消费协程。

落盘边界
--------
* 只落摘要与长度：``args_digest / args_len / result_digest / result_len``。
  原始参数、原始结果、完整文件内容、环境变量值**一律不落盘**。
* 敏感键（token / password / secret / api_key / content / env …）在摘要输入里
  替换为 ``<redacted len=N>``，所以摘要本身也不携带原文。
* 单条记录先序列化，再按 ``max_record_bytes`` 截断可选字段；**绝不把一条记录
  切成两半写进两个文件**。轮转只在记录边界发生。

只读回放
--------
``read_trace_records`` / ``replay_trace`` 只打开文件读取，不创建目录、不写文件、
不重放任何工具副作用。进程被杀留下的半行会被识别并跳过（计入 ``skipped``），
不会导致整份 trace 解析失败。
"""
from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import math
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

__all__ = [
    "REPLAY_SCHEMA",
    "MSG_TRACE_WRITE_FAILED",
    "MSG_TRACE_REPLAY_TITLE",
    "MSG_TRACE_REPLAY_SOURCE",
    "MSG_TRACE_REPLAY_TURNS",
    "MSG_TRACE_REPLAY_TOOLS",
    "MSG_TRACE_REPLAY_DURATION",
    "MSG_TRACE_REPLAY_FAILURES",
    "MSG_TRACE_REPLAY_EMPTY",
    "MSG_TRACE_REPLAY_SKIPPED",
    "LABEL_I18N_KEYS",
    "TraceSink",
    "TraceReadResult",
    "TraceEventSubscriber",
    "read_trace_records",
    "replay_trace",
    "render_trace_report",
    "default_trace_dir",
    "make_default_trace_sink",
]

SCHEMA = "xlly.trace/1"
REPLAY_SCHEMA = "xlly.trace.replay/1"

EFFECTS = ("read", "write", "network", "process", "none", "unknown")

#: 面向界面/日志的 i18n key。翻译文本登记在
#: ``2026-11-09/trace/outputs/I18N-KEYS.md``；本模块不写死任何展示文案。
MSG_TRACE_WRITE_FAILED = "core.trace.write_failed"
MSG_TRACE_REPLAY_TITLE = "core.trace.replay.title"
MSG_TRACE_REPLAY_SOURCE = "core.trace.replay.source"
MSG_TRACE_REPLAY_TURNS = "core.trace.replay.turns"
MSG_TRACE_REPLAY_TOOLS = "core.trace.replay.tools"
MSG_TRACE_REPLAY_DURATION = "core.trace.replay.duration"
MSG_TRACE_REPLAY_FAILURES = "core.trace.replay.failures"
MSG_TRACE_REPLAY_EMPTY = "core.trace.replay.empty"
MSG_TRACE_REPLAY_SKIPPED = "core.trace.replay.skipped"

#: 回放文本各栏位 -> i18n key。渲染时由调用方注入译文，模块只给英文兜底。
LABEL_I18N_KEYS = {
    "title": MSG_TRACE_REPLAY_TITLE,
    "source": MSG_TRACE_REPLAY_SOURCE,
    "turns": MSG_TRACE_REPLAY_TURNS,
    "tools": MSG_TRACE_REPLAY_TOOLS,
    "duration": MSG_TRACE_REPLAY_DURATION,
    "failures": MSG_TRACE_REPLAY_FAILURES,
    "empty": MSG_TRACE_REPLAY_EMPTY,
    "skipped": MSG_TRACE_REPLAY_SKIPPED,
}

_DEFAULT_LABELS = {
    "title": "Trace replay report",
    "source": "source",
    "turns": "turns",
    "tools": "tools",
    "duration": "duration",
    "failures": "failures",
    "empty": "(no trace records)",
    "skipped": "skipped incomplete lines: {count}",
}

_DEFAULT_MAX_FILE_BYTES = 1 << 20
_DEFAULT_MAX_FILES = 8
_DEFAULT_MAX_TOTAL_BYTES = 8 << 20
_DEFAULT_MAX_RECORD_BYTES = 64 << 10
_MAX_TEXT_CHARS = 240
_MAX_DEPTH = 20

#: 明确不落盘的字段。命中后只保留长度，连摘要输入都不含原值。
_SENSITIVE_KEYS = frozenset({
    "token", "access_token", "refresh_token", "id_token", "session_token",
    "password", "passwd", "pwd", "secret", "client_secret", "api_secret",
    "api_key", "apikey", "private_key", "credential", "credentials",
    "authorization", "auth", "cookie", "set_cookie", "session_key",
    "env", "environ", "environment", "env_vars", "environment_variables",
    "content", "file_content", "new_content", "old_content", "body", "text",
})
_SENSITIVE_RE = re.compile(
    r"(?:^|[_-])(token|password|passwd|pwd|secret|api_?key|private_?key|"
    r"credential|authorization|cookie|env|content|body|text)(?:$|[_-])",
    re.IGNORECASE,
)
_SECRET_TEXT_RE = re.compile(
    r"(?i)\b(token|access_token|refresh_token|password|passwd|pwd|secret|"
    r"api[_-]?key|private[_-]?key|authorization|cookie)\b"
    r"(\s*[:=]\s*)([^\s,;'\"]+)"
)
_RECORD_FIELD_LIMITS = (
    ("error_kind", 80),
    ("tool", 120),
    ("session_id", 128),
    ("turn_id", 128),
    ("started_at", 40),
    ("effect", 16),
)


# ---------------------------------------------------------------------------
# 通用小工具（全部以 _ 开头，避免进入公开符号盘点）
# ---------------------------------------------------------------------------

def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")


def _normalise_time(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return _now_iso()
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(
                float(value), tz=timezone.utc).isoformat(
                    timespec="milliseconds").replace("+00:00", "Z")
        except (OverflowError, OSError, ValueError):
            return _now_iso()
    return _scrub_text(value, 40)


def _stringify(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str,
                          separators=(",", ":"))
    except (TypeError, ValueError):
        return repr(value)


def _scrub_text(value: Any, limit: int = _MAX_TEXT_CHARS) -> str:
    """把文本里的敏感赋值形态替换掉，再按上限截断（用于落盘字段）。"""
    text = _SECRET_TEXT_RE.sub(
        lambda m: m.group(1) + m.group(2) + "<redacted>", _stringify(value))
    if limit and len(text) > limit:
        text = text[:limit] + "..."
    return text


def _is_sensitive_key(key: str) -> bool:
    name = str(key).strip().lower().replace("-", "_")
    if name in _SENSITIVE_KEYS:
        return True
    return bool(_SENSITIVE_RE.search(name))


def _byte_len(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bytes):
        return len(value)
    if isinstance(value, str):
        return len(value.encode("utf-8", "replace"))
    return len(_canonical(value).encode("utf-8", "replace"))


def _canonical(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        return repr(value)


def _digest_of(value: Any) -> str:
    return hashlib.sha256(
        _canonical(value).encode("utf-8", "replace")).hexdigest()


def _sanitize_for_digest(value: Any, depth: int = 0) -> Tuple[Any, int]:
    """返回 (脱敏后的副本, 命中敏感键的个数)，供摘要使用。"""
    if depth > _MAX_DEPTH:
        return "<max-depth>", 0
    if isinstance(value, dict):
        clean: Dict[str, Any] = {}
        redacted = 0
        for key, item in value.items():
            name = str(key)
            if _is_sensitive_key(name):
                clean[name] = "<redacted len=%d>" % _byte_len(item)
                redacted += 1
            else:
                sub, count = _sanitize_for_digest(item, depth + 1)
                clean[name] = sub
                redacted += count
        return clean, redacted
    if isinstance(value, (list, tuple)):
        items: List[Any] = []
        redacted = 0
        for item in value:
            sub, count = _sanitize_for_digest(item, depth + 1)
            items.append(sub)
            redacted += count
        return items, redacted
    if isinstance(value, (str, bytes)):
        return _SECRET_TEXT_RE.sub(
            lambda m: m.group(1) + m.group(2) + "<redacted>",
            _stringify(value)), 0
    return value, 0


def _digest_value(value: Any) -> Tuple[str, int, int]:
    """返回 (摘要, 原始字节长度, 敏感字段数)。"""
    if isinstance(value, str):
        text = value
        stripped = text.strip()
        if stripped[:1] in ("{", "["):
            try:
                parsed = json.loads(stripped)
            except (TypeError, ValueError):
                parsed = None
            if parsed is not None:
                clean, redacted = _sanitize_for_digest(parsed)
                return _digest_of(clean), _byte_len(text), redacted
        clean, redacted = _sanitize_for_digest(text)
        return _digest_of(clean), _byte_len(text), redacted
    clean, redacted = _sanitize_for_digest(value)
    return _digest_of(clean), _byte_len(value), redacted


def _normalise_effect(value: Any) -> str:
    text = _scrub_text(value or "unknown", 32).strip().lower()
    return text if text in EFFECTS else "unknown"


def _normalise_error_kind(value: Any) -> Optional[str]:
    text = _scrub_text(value or "", 80).strip()
    return text or None


def _normalise_extra(extra: Any) -> Dict[str, Any]:
    if not isinstance(extra, dict):
        return {}
    clean: Dict[str, Any] = {}
    for key, value in list(extra.items())[:20]:
        name = _scrub_text(key, 40)
        if isinstance(value, (str, bytes)):
            clean[name] = _scrub_text(value, 120)
        elif isinstance(value, (int, float, bool)) or value is None:
            clean[name] = value
        else:
            clean[name] = _scrub_text(_stringify(value), 120)
    return clean


def _safe_filename(text: Any) -> str:
    clean = "".join(
        ch if (ch.isalnum() or ch in "._-") else "_" for ch in str(text))
    return clean or "trace"


def _encode_line(record: Dict[str, Any]) -> bytes:
    payload = json.dumps(record, ensure_ascii=False, separators=(",", ":"),
                         default=str)
    return (payload + "\n").encode("utf-8")


# ---------------------------------------------------------------------------
# 落盘
# ---------------------------------------------------------------------------

class TraceSink:
    """按记录边界追加写 + 大小轮转 + 保留上限的结构化 trace 落盘器。

    ``record()`` 永不抛异常：写失败只计数并调用日志钩子，主流程继续。
    """

    def __init__(self, directory: str, *, max_file_bytes: int = _DEFAULT_MAX_FILE_BYTES,
                 max_files: int = _DEFAULT_MAX_FILES,
                 max_total_bytes: int = _DEFAULT_MAX_TOTAL_BYTES,
                 max_record_bytes: int = _DEFAULT_MAX_RECORD_BYTES,
                 prefix: str = "trace", fsync: bool = True,
                 log_hook: Optional[Callable[[str], None]] = None,
                 error_hook: Optional[Callable[[str], None]] = None) -> None:
        self._directory = os.path.abspath(directory) if directory else os.path.abspath(".")
        self._max_file_bytes = max(512, _as_int(max_file_bytes, _DEFAULT_MAX_FILE_BYTES))
        self._max_files = max(1, _as_int(max_files, _DEFAULT_MAX_FILES))
        self._max_total_bytes = max(
            self._max_file_bytes, _as_int(max_total_bytes, _DEFAULT_MAX_TOTAL_BYTES))
        self._max_record_bytes = min(
            self._max_file_bytes,
            max(512, _as_int(max_record_bytes, _DEFAULT_MAX_RECORD_BYTES)))
        self._prefix = _safe_filename(prefix or "trace")
        self._fsync = bool(fsync)
        self._log_hook = log_hook if callable(log_hook) else None
        self._error_hook = error_hook if callable(error_hook) else None
        self._lock = threading.RLock()
        self._seq = 0
        self._file_index: Optional[int] = None
        self._file_size = 0
        self._records_written = 0
        self._bytes_written = 0
        self._rotations = 0
        self._files_pruned = 0
        self._write_failures = 0
        self._prune_failures = 0
        self._truncated_records = 0
        self._redacted_fields = 0
        self._recovered_partial_tails = 0
        self._last_error: Optional[str] = None

    # -- 公开 API ---------------------------------------------------------

    def record(self, *, turn_id: Any = "", session_id: Any = "", step: Any = 0,
               tool: Any = "", args: Any = None, effect: Any = "unknown",
               started_at: Any = None, duration_ms: Any = 0, result: Any = None,
               ok: Any = True, error_kind: Any = "", extra: Any = None) -> bool:
        """写一条 trace。成功返回 True；任何失败返回 False 且计数，不抛异常。"""
        try:
            record = self._build_record(
                turn_id=turn_id, session_id=session_id, step=step, tool=tool,
                args=args, effect=effect, started_at=started_at,
                duration_ms=duration_ms, result=result, ok=ok,
                error_kind=error_kind, extra=extra)
            with self._lock:
                self._seq += 1
                record["seq"] = self._seq
                blob, truncated = self._encode_record(record)
                if truncated:
                    self._truncated_records += 1
                self._write_locked(blob)
                self._records_written += 1
                self._bytes_written += len(blob)
                self._redacted_fields += _as_int(record.get("redacted_fields"), 0)
            return True
        except Exception as exc:  # trace 是旁路，绝不能让主流程挂掉
            self._fail(exc)
            return False

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "directory": self._directory,
                "prefix": self._prefix,
                "files": [path for _, path, _ in self._list_files()],
                "records_written": self._records_written,
                "bytes_written": self._bytes_written,
                "rotations": self._rotations,
                "files_pruned": self._files_pruned,
                "write_failures": self._write_failures,
                "prune_failures": self._prune_failures,
                "truncated_records": self._truncated_records,
                "redacted_fields": self._redacted_fields,
                "recovered_partial_tails": self._recovered_partial_tails,
                "last_error": self._last_error,
            }

    def health(self) -> Dict[str, Any]:
        """给界面/日志用：「trace 写入失败 N 次」的可见入口。"""
        with self._lock:
            failures = self._write_failures
        return {
            "ok": failures == 0,
            "write_failures": failures,
            "message_key": MSG_TRACE_WRITE_FAILED,
            "message_params": {"count": failures},
            "message": "trace write failed %d time(s)" % failures,
        }

    # -- 记录构造 ---------------------------------------------------------

    def _build_record(self, **kwargs: Any) -> Dict[str, Any]:
        args_digest, args_len, args_redacted = _digest_value(kwargs.get("args"))
        result_digest, result_len, result_redacted = _digest_value(kwargs.get("result"))
        record: Dict[str, Any] = {
            "schema": SCHEMA,
            "seq": 0,
            "turn_id": _scrub_text(kwargs.get("turn_id") or "", 128),
            "session_id": _scrub_text(kwargs.get("session_id") or "", 128),
            "step": _as_int(kwargs.get("step"), 0),
            "tool": _scrub_text(kwargs.get("tool") or "", 120),
            "effect": _normalise_effect(kwargs.get("effect")),
            "started_at": _normalise_time(kwargs.get("started_at")),
            "duration_ms": max(0, _as_int(kwargs.get("duration_ms"), 0)),
            "ok": bool(kwargs.get("ok", True)),
            "error_kind": _normalise_error_kind(kwargs.get("error_kind")),
            "args_digest": args_digest,
            "args_len": args_len,
            "result_digest": result_digest,
            "result_len": result_len,
            "redacted_fields": args_redacted + result_redacted,
            "truncated": False,
            "ts": _now_iso(),
        }
        extra = _normalise_extra(kwargs.get("extra"))
        if extra:
            record["extra"] = extra
        return record

    def _encode_record(self, record: Dict[str, Any]) -> Tuple[bytes, bool]:
        blob = _encode_line(record)
        if len(blob) <= self._max_record_bytes:
            return blob, False
        record["truncated"] = True
        record.pop("extra", None)
        for name, limit in _RECORD_FIELD_LIMITS:
            value = record.get(name)
            if isinstance(value, str) and len(value) > limit:
                record[name] = value[:limit]
        blob = _encode_line(record)
        if len(blob) > self._max_record_bytes:
            # 最后兜底：缩短摘要，但仍是一条完整记录，不跨文件切分。
            for name in ("args_digest", "result_digest"):
                record[name] = str(record.get(name) or "")[:16]
            blob = _encode_line(record)
        return blob, True

    # -- 落盘细节 ---------------------------------------------------------

    def _path(self, index: int) -> str:
        return os.path.join(self._directory, "%s-%06d.jsonl" % (self._prefix, index))

    def _list_files(self) -> List[Tuple[int, str, int]]:
        try:
            names = os.listdir(self._directory)
        except OSError:
            return []
        head = self._prefix + "-"
        found: List[Tuple[int, str, int]] = []
        for name in names:
            if not name.startswith(head) or not name.endswith(".jsonl"):
                continue
            middle = name[len(head):-6]
            if not middle.isdigit():
                continue
            path = os.path.join(self._directory, name)
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            found.append((int(middle), path, size))
        found.sort(key=lambda item: item[0])
        return found

    def _discover_tail(self) -> Tuple[int, int]:
        files = self._list_files()
        if not files:
            return 1, 0
        index, path, size = files[-1]
        if size <= 0:
            return index, 0
        try:
            with open(path, "rb") as handle:
                handle.seek(-1, os.SEEK_END)
                tail = handle.read(1)
        except OSError:
            tail = b""
        if tail not in (b"\n", b"\r"):
            # 上次进程被杀留下半行：换新文件，避免新记录粘在半行后面。
            self._recovered_partial_tails += 1
            self._rotations += 1
            return index + 1, 0
        if size >= self._max_file_bytes:
            self._rotations += 1
            return index + 1, 0
        return index, size

    def _write_locked(self, blob: bytes) -> None:
        os.makedirs(self._directory, exist_ok=True)
        if self._file_index is None:
            self._file_index, self._file_size = self._discover_tail()
        rotated = False
        if self._file_size > 0 and self._file_size + len(blob) > self._max_file_bytes:
            self._file_index += 1
            self._file_size = 0
            self._rotations += 1
            rotated = True
        path = self._path(self._file_index)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            view = memoryview(blob)
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError("short write")
                view = view[written:]
            if self._fsync:
                os.fsync(fd)
        finally:
            os.close(fd)
        self._file_size += len(blob)
        if rotated:
            # 轮转后新文件已落盘，再按「份数 / 总字节」清理最旧文件，
            # 保证返回时不会出现 max_files + 1 的瞬时超限。
            self._prune_locked()

    def _prune_locked(self) -> None:
        files = self._list_files()
        total = sum(size for _, _, size in files)
        while files and (len(files) > self._max_files
                         or total > self._max_total_bytes):
            index, path, size = files[0]
            if index == self._file_index:
                break
            try:
                os.remove(path)
                self._files_pruned += 1
                total -= size
            except OSError:
                self._prune_failures += 1
                break
            files.pop(0)

    def _fail(self, exc: Exception) -> None:
        try:
            with self._lock:
                self._write_failures += 1
                self._last_error = _scrub_text(
                    "%s: %s" % (type(exc).__name__, exc), 240)
                message = "trace write failed %d time(s) (%s)" % (
                    self._write_failures, self._last_error)
            self._log_failure(message)
        except Exception as hook_exc:
            self._last_error = _scrub_text("hook-error: %s" % hook_exc, 240)

    def _log_failure(self, message: str) -> None:
        for hook in (self._log_hook, self._error_hook):
            if hook is None:
                continue
            try:
                hook(message)
            except Exception as hook_exc:
                self._last_error = _scrub_text("hook-error: %s" % hook_exc, 200)


# ---------------------------------------------------------------------------
# 只读读取 / 回放
# ---------------------------------------------------------------------------

@dataclass
class TraceReadResult:
    records: List[Dict[str, Any]] = field(default_factory=list)
    files: List[str] = field(default_factory=list)
    lines: int = 0
    skipped: int = 0
    skipped_examples: List[Dict[str, Any]] = field(default_factory=list)
    exists: bool = False


def _trace_files(target: str, prefix: str) -> List[str]:
    if os.path.isdir(target):
        head = _safe_filename(prefix) + "-"
        try:
            names = os.listdir(target)
        except OSError:
            return []
        found: List[Tuple[int, str]] = []
        for name in names:
            if not name.startswith(head) or not name.endswith(".jsonl"):
                continue
            middle = name[len(head):-6]
            if not middle.isdigit():
                continue
            found.append((int(middle), os.path.join(target, name)))
        found.sort(key=lambda item: item[0])
        return [path for _, path in found]
    if os.path.isfile(target):
        return [target]
    return []


def _skip_example(result: TraceReadResult, path: str, line_no: int,
                  reason: str, limit: int) -> None:
    result.skipped += 1
    if len(result.skipped_examples) < limit:
        result.skipped_examples.append(
            {"file": path, "line": line_no, "reason": _scrub_text(reason, 160)})


def read_trace_records(target: str, *, prefix: str = "trace",
                       max_examples: int = 20) -> TraceReadResult:
    """只读读取 trace 文件或目录。坏行/半行跳过并计数，不影响其余记录。"""
    files = _trace_files(target, prefix)
    result = TraceReadResult(files=list(files), exists=bool(files))
    for path in files:
        try:
            handle = open(path, "r", encoding="utf-8", errors="replace")
        except OSError as exc:
            _skip_example(result, path, 0, "open: %s" % exc, max_examples)
            continue
        try:
            for line_no, raw in enumerate(handle, 1):
                result.lines += 1
                text = raw.strip()
                if not text:
                    continue
                try:
                    item = json.loads(text)
                except (TypeError, ValueError) as exc:
                    _skip_example(result, path, line_no, "json: %s" % exc, max_examples)
                    continue
                if not isinstance(item, dict):
                    _skip_example(result, path, line_no, "not_object", max_examples)
                    continue
                result.records.append(item)
        finally:
            handle.close()
    return result


class _ReplayAccumulator:
    def __init__(self) -> None:
        self.turns: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.tools: Dict[str, Dict[str, Any]] = {}
        self.durations: List[int] = []
        self.failures: Dict[str, Any] = {
            "total": 0, "by_error_kind": {}, "by_tool": {}, "by_turn": {}}
        self.sessions = set()
        self.redacted_fields = 0
        self.steps = 0

    def add(self, record: Dict[str, Any]) -> None:
        session_id = str(record.get("session_id") or "")
        turn_id = str(record.get("turn_id") or "")
        tool = str(record.get("tool") or "(unknown)")
        duration = max(0, _as_int(record.get("duration_ms"), 0))
        ok = bool(record.get("ok", True))
        error_kind = str(record.get("error_kind") or "")
        started_at = str(record.get("started_at") or "")
        redacted = _as_int(record.get("redacted_fields"), 0)

        self.steps += 1
        self.sessions.add(session_id)
        self.redacted_fields += redacted
        self.durations.append(duration)

        key = (session_id, turn_id)
        turn = self.turns.get(key)
        if turn is None:
            turn = {
                "turn_id": turn_id, "session_id": session_id, "steps": 0,
                "tools": {}, "total_ms": 0, "ok": True, "failed_steps": 0,
                "redacted_fields": 0, "first_started_at": started_at,
                "last_started_at": started_at,
            }
            self.turns[key] = turn
        self._add_to_turn(turn, tool, duration, ok, redacted)
        self._add_to_tool(tool, duration, ok, error_kind)
        if not started_at:
            started_at = turn["first_started_at"]
        if started_at < turn["first_started_at"]:
            turn["first_started_at"] = started_at
        if started_at > turn["last_started_at"]:
            turn["last_started_at"] = started_at
        if not ok:
            self._add_failure(turn, session_id, turn_id, tool, error_kind)

    def _add_to_turn(self, turn: Dict[str, Any], tool: str, duration: int,
                     ok: bool, redacted: int) -> None:
        turn["steps"] += 1
        turn["total_ms"] += duration
        turn["ok"] = turn["ok"] and ok
        turn["redacted_fields"] += redacted
        if not ok:
            turn["failed_steps"] += 1
        entry = turn["tools"].setdefault(
            tool, {"calls": 0, "total_ms": 0, "max_ms": 0, "errors": 0})
        entry["calls"] += 1
        entry["total_ms"] += duration
        entry["max_ms"] = max(entry["max_ms"], duration)
        if not ok:
            entry["errors"] += 1

    def _add_to_tool(self, tool: str, duration: int, ok: bool,
                     error_kind: str) -> None:
        entry = self.tools.setdefault(
            tool, {"calls": 0, "total_ms": 0, "max_ms": 0, "errors": 0,
                   "error_kinds": {}})
        entry["calls"] += 1
        entry["total_ms"] += duration
        entry["max_ms"] = max(entry["max_ms"], duration)
        if ok:
            return
        entry["errors"] += 1
        kinds = entry["error_kinds"]
        label = error_kind or "(none)"
        kinds[label] = kinds.get(label, 0) + 1

    def _add_failure(self, turn: Dict[str, Any], session_id: str, turn_id: str,
                     tool: str, error_kind: str) -> None:
        self.failures["total"] += 1
        kind = error_kind or "(none)"
        self.failures["by_error_kind"][kind] = (
            self.failures["by_error_kind"].get(kind, 0) + 1)
        self.failures["by_tool"][tool] = (
            self.failures["by_tool"].get(tool, 0) + 1)
        label = "%s/%s" % (session_id, turn_id)
        self.failures["by_turn"][label] = (
            self.failures["by_turn"].get(label, 0) + 1)

    def report(self, read: TraceReadResult) -> Dict[str, Any]:
        ordered = sorted(
            self.durations)
        turns = sorted(
            self.turns.values(),
            key=lambda item: (item["first_started_at"], item["turn_id"]))
        tools: Dict[str, Any] = {}
        for name, entry in self.tools.items():
            calls = max(1, entry["calls"])
            tools[name] = {
                "calls": entry["calls"],
                "total_ms": entry["total_ms"],
                "avg_ms": int(round(entry["total_ms"] / calls)),
                "max_ms": entry["max_ms"],
                "errors": entry["errors"],
                "error_kinds": entry["error_kinds"],
            }
        total_ms = sum(ordered)
        duration = {
            "count": len(ordered),
            "total_ms": total_ms,
            "avg_ms": int(round(total_ms / len(ordered))) if ordered else 0,
            "p50_ms": _percentile(ordered, 0.50),
            "p90_ms": _percentile(ordered, 0.90),
            "p95_ms": _percentile(ordered, 0.95),
            "max_ms": ordered[-1] if ordered else 0,
            "buckets_ms": _duration_buckets(ordered),
        }
        worst = sorted(
            (item for item in turns if item["failed_steps"]),
            key=lambda item: (-item["failed_steps"], -item["total_ms"]))[:5]
        failures = dict(self.failures)
        failures["worst_turns"] = [
            {"session_id": item["session_id"], "turn_id": item["turn_id"],
             "failed_steps": item["failed_steps"], "total_ms": item["total_ms"]}
            for item in worst]
        return {
            "schema": REPLAY_SCHEMA,
            "source": {
                "target_files": list(read.files),
                "exists": read.exists,
                "lines": read.lines,
                "records": len(read.records),
                "skipped_lines": read.skipped,
                "skipped_examples": list(read.skipped_examples),
            },
            "steps": self.steps,
            "sessions": sorted(self.sessions),
            "turns": turns,
            "tools": tools,
            "duration": duration,
            "failures": failures,
            "redacted_fields": self.redacted_fields,
        }


def _percentile(ordered: List[int], ratio: float) -> int:
    if not ordered:
        return 0
    index = int(math.ceil(ratio * len(ordered))) - 1
    index = max(0, min(len(ordered) - 1, index))
    return ordered[index]


def _duration_buckets(values: List[int]) -> Dict[str, int]:
    buckets = {"<10": 0, "10-100": 0, "100-1000": 0, ">=1000": 0}
    for value in values:
        if value < 10:
            buckets["<10"] += 1
        elif value < 100:
            buckets["10-100"] += 1
        elif value < 1000:
            buckets["100-1000"] += 1
        else:
            buckets[">=1000"] += 1
    return buckets


def replay_trace(target: str, *, prefix: str = "trace") -> Dict[str, Any]:
    """只读回放：重建「每轮工具、耗时分布、失败集中在哪里」。"""
    read = read_trace_records(target, prefix=prefix)
    accumulator = _ReplayAccumulator()
    for record in read.records:
        accumulator.add(record)
    return accumulator.report(read)


def render_trace_report(report: Dict[str, Any], *,
                        labels: Optional[Dict[str, str]] = None) -> str:
    """把回放报告渲染成文本。labels 由调用方按 ``LABEL_I18N_KEYS`` 注入译文。"""
    text = dict(_DEFAULT_LABELS)
    if labels:
        text.update(labels)
    lines: List[str] = [text["title"]]
    source = report.get("source") or {}
    lines.append("%s: records=%d skipped=%d files=%d" % (
        text["source"], _as_int(source.get("records"), 0),
        _as_int(source.get("skipped_lines"), 0),
        len(source.get("target_files") or [])))
    if not report.get("steps"):
        lines.append(text["empty"])
        return "\n".join(lines)
    lines.append("")
    lines.append(text["turns"])
    for turn in report.get("turns") or []:
        lines.append("  - %s/%s steps=%d total_ms=%d failed=%d" % (
            turn.get("session_id") or "-", turn.get("turn_id") or "-",
            _as_int(turn.get("steps"), 0), _as_int(turn.get("total_ms"), 0),
            _as_int(turn.get("failed_steps"), 0)))
        for name, entry in sorted((turn.get("tools") or {}).items()):
            lines.append("      * %s calls=%d total_ms=%d errors=%d" % (
                name, _as_int(entry.get("calls"), 0),
                _as_int(entry.get("total_ms"), 0),
                _as_int(entry.get("errors"), 0)))
    lines.append("")
    lines.append(text["tools"])
    for name, entry in sorted((report.get("tools") or {}).items()):
        lines.append("  - %s calls=%d avg_ms=%d max_ms=%d errors=%d" % (
            name, _as_int(entry.get("calls"), 0),
            _as_int(entry.get("avg_ms"), 0),
            _as_int(entry.get("max_ms"), 0),
            _as_int(entry.get("errors"), 0)))
    lines.append("")
    lines.append(text["duration"])
    duration = report.get("duration") or {}
    lines.append("  count=%d total_ms=%d avg_ms=%d p50=%d p90=%d p95=%d max=%d" % (
        _as_int(duration.get("count"), 0), _as_int(duration.get("total_ms"), 0),
        _as_int(duration.get("avg_ms"), 0), _as_int(duration.get("p50_ms"), 0),
        _as_int(duration.get("p90_ms"), 0), _as_int(duration.get("p95_ms"), 0),
        _as_int(duration.get("max_ms"), 0)))
    buckets = duration.get("buckets_ms") or {}
    lines.append("  buckets: " + ", ".join(
        "%s=%d" % (key, _as_int(value, 0)) for key, value in buckets.items()))
    lines.append("")
    lines.append(text["failures"])
    failures = report.get("failures") or {}
    lines.append("  total=%d" % _as_int(failures.get("total"), 0))
    for label in ("by_tool", "by_error_kind"):
        for name, count in sorted((failures.get(label) or {}).items()):
            lines.append("  - %s %s: %d" % (label, name, _as_int(count, 0)))
    if _as_int(source.get("skipped_lines"), 0):
        lines.append(text["skipped"].format(
            count=_as_int(source.get("skipped_lines"), 0)))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 事件总线订阅端（必须是 async）
# ---------------------------------------------------------------------------

class TraceEventSubscriber:
    """把 EventBus 的 ``tool_call`` / ``task_state`` 事件写成 trace。

    注意：``__call__`` 是 ``async def``。同步 handler 会在事件循环里直接阻塞，
    这是另一条线实测过的坑；写盘又进一步放进 ``run_in_executor``，不占住循环。
    """

    def __init__(self, sink: TraceSink, *, default_turn_id: Any = "",
                 default_step: Any = 0) -> None:
        self._sink = sink
        self._default_turn_id = default_turn_id
        self._default_step = default_step
        self.handled_events = 0
        self.skipped_events = 0
        self.failed_events = 0

    def subscribe(self, bus: Any, kind: str = "tool_call") -> Any:
        return bus.subscribe(kind, self)

    async def __call__(self, event: Any) -> bool:
        record = self._event_to_record(event)
        if record is None:
            self.skipped_events += 1
            return False
        loop = asyncio.get_running_loop()
        ok = await loop.run_in_executor(
            None, functools.partial(self._sink.record, **record))
        self.handled_events += 1
        if not ok:
            self.failed_events += 1
        return bool(ok)

    def _event_to_record(self, event: Any) -> Optional[Dict[str, Any]]:
        kind = str(getattr(event, "kind", "") or "")
        payload = getattr(event, "payload", None)
        if not isinstance(payload, dict):
            payload = {}
        session_id = getattr(event, "session_id", "") or payload.get("session_id", "")
        turn_id = (payload.get("turn_id") or getattr(event, "task_id", "")
                   or self._default_turn_id)
        base = {
            "turn_id": turn_id,
            "session_id": session_id,
            "step": payload.get("step", self._default_step),
            "started_at": getattr(event, "ts", None),
            "duration_ms": payload.get("duration_ms", 0),
            "ok": payload.get("ok", True),
            "error_kind": payload.get("error_kind", ""),
        }
        marker = {"event_kind": kind, "event_seq": getattr(event, "seq", 0)}
        if kind == "tool_call":
            return dict(
                base, tool=payload.get("tool") or payload.get("name") or "",
                args=payload.get("args", payload.get("arguments")),
                effect=payload.get("effect", "unknown"),
                result=payload.get("result"), extra=marker)
        if kind == "task_state":
            state = payload.get("state")
            return dict(
                base, tool="task_state", args={"state": state},
                effect="none", result={"state": state}, extra=marker)
        return None


# ---------------------------------------------------------------------------
# 默认位置（不存在时返回路径，不创建目录；测试一律显式传目录）
# ---------------------------------------------------------------------------

def default_trace_dir() -> str:
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", "")
    except Exception:
        root = ""
    if not root:
        root = os.path.join(os.getcwd(), ".xlly_trace")
    return os.path.join(str(root), "traces_structured")


def make_default_trace_sink(**kwargs: Any) -> TraceSink:
    return TraceSink(default_trace_dir(), **kwargs)
