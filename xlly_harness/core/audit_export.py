# -*- coding: utf-8 -*-
"""审计日志导出：把散落的运行期事件/工具调用记录导出成可复核文件。

口径（写死；改动这些口径需要升 :data:`SCHEMA_VERSION`）
--------------------------------------------------------
* **时间**：统一 ISO 8601 带时区偏移，**固定微秒精度**
  （``2026-11-10T11:30:00.000000+08:00``）。输入接受 ``int`` 秒、``float`` 秒、
  ISO 字符串三种；带 ``Z`` 的按 UTC 处理，无时区的按本机时区解释并补偏移；
  **无法识别一律抛 :class:`AuditExportError`，绝不填当前时间**——填当前时间
  会把「这件事何时发生」永久写错，比缺字段更危险。
* **字段顺序**：:data:`RECORD_FIELDS` 的**声明顺序**优先，未声明的键按名字
  排序追加。顺序与输入 ``dict`` 的插入顺序无关，因此同一批输入导出两次
  **逐字节相同**（配合可注入时钟固定 ``exported_at``）。
* **行尾（两种格式刻意不同）**：ndjson 固定 LF（NDJSON「一行一条」的约定）；
  csv 固定 CRLF（RFC 4180，也是 ``csv`` 模块默认）。写侧 csv 以 ``newline=""``
  打开、ndjson 以 ``newline="\\n"`` 打开，最终组装再走二进制复制，所以不会被
  平台文本模式二次翻译成 ``\\r\\r\\n``。这是有意为之的口径，不是待统一项。
* **脱敏**：默认脱敏器只对**顶层键名**做整键比较（大小写不敏感）：
  ``token`` / ``secret`` / ``password`` / ``api_key`` / ``authorization``。
  不做子串匹配——``token_count`` 这类统计字段必须原样保留。注入的
  ``redactor(record) -> record`` 抛异常时，**保留原记录**并写
  ``redact_failed: true``，绝不因脱敏失败丢掉整条审计记录。
* **流式**：逐条 ``write`` + 每 ``flush_every`` 条 ``flush``，不把全部记录拼成
  一个大字符串。``max_records`` 超限时继续消费剩余输入只为得到真实的
  ``dropped`` 条数，并返回 ``truncated=True``，不静默截断。
* **信封**：ndjson 首行是信封对象；csv 写同目录 ``<文件名>.meta.json``。两者都含
  ``schema_version / exported_at / record_count / format / redacted_keys / source``。
  导出结束后**回读核对** ``record_count``，不一致时
  :attr:`ExportReport.count_mismatch` 为真。
* **原子写**：数据文件走「同目录 ``mkstemp`` → 逐条写/flush → ``fsync`` →
  ``os.replace``」，失败删除临时文件，目标位置不会出现半截文件。这里没有复用
  :func:`xlly_harness.utils.io.save_text`，是因为它要求先把全文拼成一个字符串，
  与上面的流式要求直接冲突；元数据信封仍走 :func:`xlly_harness.utils.io.save_json`。

用户可见文案一律走 i18n key（``audit.export.*``）；本模块只带 zh/en 最小回退，
保证词条尚未合并时界面不出现裸 key。正式十语种词条见交付说明，不写入语种文件。

零第三方依赖；模块内没有任何平台分支；库代码不 ``print``。
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Iterable, Optional, Tuple

from ..utils.io import save_json

__all__ = [
    "SCHEMA_VERSION",
    "FORMAT_NDJSON",
    "FORMAT_CSV",
    "FORMATS",
    "RECORD_FIELDS",
    "CSV_FIELDS",
    "REDACT_MARK",
    "SENSITIVE_KEYS",
    "AuditExportError",
    "ExportReport",
    "AuditExporter",
    "default_redactor",
    "normalize_timestamp",
]

#: 导出信封的 schema；字段语义变化才升版。
SCHEMA_VERSION = "xlly.audit_export/1"

FORMAT_NDJSON = "ndjson"
FORMAT_CSV = "csv"
FORMATS = (FORMAT_NDJSON, FORMAT_CSV)

#: 记录字段的**声明顺序**：ndjson 的键序与 csv 的列序都按它来。
RECORD_FIELDS = ("ts", "type", "session_id", "task_id", "tool", "status", "payload")

#: csv 固定表头：声明字段 + 一个兜底列，未声明字段以 canonical JSON 放在 ``extra``。
CSV_FIELDS = RECORD_FIELDS + ("extra",)

#: 默认脱敏器的替换值。
REDACT_MARK = "[redacted]"

#: 默认脱敏器命中的键名（小写、整键比较，不做子串匹配）。
SENSITIVE_KEYS = frozenset(("token", "secret", "password", "api_key", "authorization"))

_FIELD_SET = frozenset(RECORD_FIELDS)

#: i18n 缺 key 时的最小回退（zh/en）。十语种正式词条随交付回报给出。
_FALLBACK = {
    "audit.export.err.bad_format": {
        "zh": "不支持的导出格式：{fmt}（可选：{formats}）",
        "en": "Unsupported export format: {fmt} (available: {formats})",
    },
    "audit.export.err.bad_record": {
        "zh": "记录无法导出：{why}",
        "en": "The record cannot be exported: {why}",
    },
    "audit.export.err.bad_timestamp": {
        "zh": "无法识别时间戳（{value}）：{why}；不会用当前时间替代",
        "en": "Unrecognized timestamp ({value}): {why}; the current time is not used",
    },
    "audit.export.err.bad_limit": {
        "zh": "max_records 必须是 >= 0 的整数或 None，收到 {value}",
        "en": "max_records must be an integer >= 0 or None, got {value}",
    },
    "audit.export.err.bad_flush": {
        "zh": "flush_every 必须是 >= 1 的整数，收到 {value}",
        "en": "flush_every must be an integer >= 1, got {value}",
    },
    "audit.export.err.bad_redactor": {
        "zh": "redactor 必须可调用，收到 {value}",
        "en": "redactor must be callable, got {value}",
    },
    "audit.export.err.bad_clock": {
        "zh": "导出时钟不可用：{why}",
        "en": "The export clock is unavailable: {why}",
    },
    "audit.export.err.bad_path": {
        "zh": "导出路径必须是字符串路径，收到 {value}",
        "en": "The export path must be a string path, got {value}",
    },
    "audit.export.err.write_failed": {
        "zh": "审计导出写入失败：{why}",
        "en": "Failed to write the audit export: {why}",
    },
    "audit.export.report.done": {
        "zh": "审计导出完成：{n} 条，格式 {fmt}，来源 {source}",
        "en": "Audit export done: {n} record(s), format {fmt}, source {source}",
    },
    "audit.export.report.truncated": {
        "zh": "审计导出完成（已截断）：写出 {n} 条，丢弃 {dropped} 条，格式 {fmt}，来源 {source}",
        "en": "Audit export done (truncated): {n} written, {dropped} dropped, "
              "format {fmt}, source {source}",
    },
    "audit.export.report.count_mismatch": {
        "zh": "审计导出自检失败：{path} 的实际记录数与信封声明的 {expected} 不一致",
        "en": "Audit export self-check failed: the actual record count in {path} "
              "does not match the envelope's {expected}",
    },
}


def _msg(key: str, **kw: Any) -> str:
    """取 i18n 文案；该 key 尚未合并时退回本模块 zh/en 最小表。"""
    text = None
    try:
        from ..i18n import t                       # 延迟导入，避免与 config 成环
        got = t(key, **kw)
        if got and got != key:
            text = got
    except Exception:                              # noqa: BLE001 - i18n 故障不能拖垮导出
        text = None
    if text is None:
        item = _FALLBACK.get(key) or {}
        text = item.get("zh") or item.get("en") or key
    try:
        return text.format(**kw)
    except (KeyError, IndexError, ValueError):
        return text


def _as_text(value: Any, limit: int = 120) -> str:
    """把任意值转成可放进报错文案的短文本（不抛异常、不泄漏整段长内容）。"""
    try:
        text = str(value)
    except Exception:                              # noqa: BLE001 - 仅报错文案兜底
        return "<unprintable>"
    return text if len(text) <= limit else text[:limit] + "..."


def _local_tz():
    """本机时区偏移；不判断平台，交给 ``datetime`` 自己解析。"""
    return datetime.now().astimezone().tzinfo


def _bad_ts(value: Any, exc: Optional[BaseException] = None) -> "AuditExportError":
    """构造统一的时间戳错误（含原因），避免各处手拼文案。"""
    why = "%s: %s" % (type(exc).__name__, exc) if exc is not None else "unrecognized"
    return AuditExportError(_msg("audit.export.err.bad_timestamp",
                                 value=_as_text(value), why=why))


class AuditExportError(RuntimeError):
    """参数/记录/写盘错误。调用方必须如实上报，禁止当成功继续。"""


def normalize_timestamp(value: Any) -> str:
    """把 ``int`` 秒 / ``float`` 秒 / ISO 字符串归一为**微秒精度**的 ISO 8601。

    无法识别的输入**抛错**而不是回退到当前时间：审计文件里一条时间错位，
    会让「谁在什么时候做了什么」永久失真。
    """
    if isinstance(value, bool):
        raise _bad_ts(value)
    if isinstance(value, (int, float)):
        try:
            moment = datetime.fromtimestamp(float(value)).astimezone()
        except (OverflowError, OSError, ValueError) as exc:
            raise _bad_ts(value, exc) from exc
        return moment.isoformat(timespec="microseconds")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise _bad_ts(value)
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            moment = datetime.fromisoformat(text)
        except ValueError as exc:
            raise _bad_ts(value, exc) from exc
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=_local_tz())
        return moment.isoformat(timespec="microseconds")
    raise _bad_ts(value)


def _is_sensitive(key: Any) -> bool:
    """整键匹配：``token_count`` 不是 ``token``，不脱敏。"""
    return isinstance(key, str) and key.strip().lower() in SENSITIVE_KEYS


def default_redactor(record: Mapping) -> dict:
    """默认脱敏器：只替换**顶层**敏感键名的值，其余键原样保留。

    只做整键比较（大小写不敏感），不做子串匹配；嵌套结构不在默认脱敏范围内，
    需要更细粒度时由调用方注入 ``redactor``。
    """
    out = dict(record)
    for key in out:
        if _is_sensitive(key):
            out[key] = REDACT_MARK
    return out


def _canonical(value: Any) -> str:
    """唯一 canonical JSON 写法：键排序、紧凑分隔、拒绝 NaN/Infinity。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _cell(value: Any) -> str:
    """csv 单元格：``None`` 为空串，字符串原样，其余走 canonical JSON。"""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return _canonical(value)


def _remove_quiet(path: str) -> None:
    """清理临时文件；这是有意的 best-effort，失败不影响导出结果。"""
    try:
        os.remove(path)
    except OSError:
        pass                                       # 有意忽略：临时文件清理失败无所谓


@dataclass(frozen=True)
class ExportReport:
    """一次导出的结果。``count_mismatch=True`` 表示回读核对没通过。"""

    path: str
    format: str
    record_count: int
    dropped: int = 0
    truncated: bool = False
    redacted_keys: Tuple[str, ...] = ()
    redact_failed: int = 0
    count_mismatch: bool = False
    meta_path: str = ""
    source: str = ""
    schema_version: str = SCHEMA_VERSION

    @property
    def ok(self) -> bool:
        """本次导出是否通过自检（记录数对得上）。"""
        return not self.count_mismatch

    def message(self) -> str:
        """面向用户的一句话结果（走 i18n key，不是裸 key）。"""
        if self.count_mismatch:
            return _msg("audit.export.report.count_mismatch",
                        path=self.path, expected=int(self.record_count))
        if self.truncated:
            return _msg("audit.export.report.truncated",
                        n=int(self.record_count), dropped=int(self.dropped),
                        fmt=self.format, source=self.source)
        return _msg("audit.export.report.done", n=int(self.record_count),
                    fmt=self.format, source=self.source)

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "format": self.format,
            "record_count": int(self.record_count),
            "dropped": int(self.dropped),
            "truncated": bool(self.truncated),
            "redacted_keys": list(self.redacted_keys),
            "redact_failed": int(self.redact_failed),
            "count_mismatch": bool(self.count_mismatch),
            "meta_path": self.meta_path,
            "source": self.source,
            "schema_version": self.schema_version,
        }


class AuditExporter:
    """把记录 iterable 流式导出为 ndjson / csv，并写可核对信封。"""

    def __init__(self, path: Any, *, source: str = "", fmt: str = FORMAT_NDJSON,
                 redactor: Optional[Callable[[Mapping], Mapping]] = None,
                 max_records: Optional[int] = None, flush_every: int = 64,
                 clock: Optional[Callable[[], float]] = None) -> None:
        raw_path = os.fspath(path)
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise AuditExportError(_msg("audit.export.err.bad_path",
                                        value=_as_text(raw_path)))
        self.path = raw_path
        self.source = str(source)
        chosen = str(fmt or "").strip().lower()
        if chosen not in FORMATS:
            raise AuditExportError(_msg("audit.export.err.bad_format",
                                        fmt=_as_text(fmt),
                                        formats="/".join(FORMATS)))
        self.fmt = chosen
        if redactor is not None and not callable(redactor):
            raise AuditExportError(_msg("audit.export.err.bad_redactor",
                                        value=type(redactor).__name__))
        self.redactor = redactor
        if max_records is not None and (isinstance(max_records, bool)
                                        or not isinstance(max_records, int)
                                        or max_records < 0):
            raise AuditExportError(_msg("audit.export.err.bad_limit",
                                        value=_as_text(max_records)))
        self.max_records = max_records
        if isinstance(flush_every, bool) or not isinstance(flush_every, int) \
                or flush_every < 1:
            raise AuditExportError(_msg("audit.export.err.bad_flush",
                                        value=_as_text(flush_every)))
        self.flush_every = flush_every
        if clock is not None and not callable(clock):
            raise AuditExportError(_msg("audit.export.err.bad_clock",
                                        why=type(clock).__name__))
        self.clock = clock

    # ── 主入口 ────────────────────────────────────────────────

    def export(self, records: Iterable[Mapping]) -> ExportReport:
        """流式导出一批记录，返回 :class:`ExportReport`（含回读自检结果）。"""
        directory = os.path.dirname(self.path) or "."
        stage = ""
        final_tmp = ""
        try:
            os.makedirs(directory, exist_ok=True)
            stage, written, redacted, failed, dropped = self._write_stage(
                records, directory)
            envelope = self._envelope(written, redacted)
            final_tmp = self._assemble(stage, envelope, directory)
            os.replace(final_tmp, self.path)
            final_tmp = ""
            meta_path = ""
            if self.fmt == FORMAT_CSV:
                meta_path = self.path + ".meta.json"
                ok, why = save_json(meta_path, envelope)
                if not ok:
                    raise AuditExportError(_msg(
                        "audit.export.err.write_failed", why=_as_text(why)))
            mismatch = self._verify(written, envelope)
            return ExportReport(
                path=self.path, format=self.fmt, record_count=written,
                dropped=dropped, truncated=dropped > 0,
                redacted_keys=redacted, redact_failed=failed,
                count_mismatch=mismatch, meta_path=meta_path,
                source=self.source)
        except AuditExportError:
            raise
        except OSError as exc:
            raise AuditExportError(_msg(
                "audit.export.err.write_failed",
                why="%s: %s" % (type(exc).__name__, exc))) from exc
        finally:
            if final_tmp:
                _remove_quiet(final_tmp)
            if stage:
                _remove_quiet(stage)

    # ── 逐条流式写 ────────────────────────────────────────────

    def _write_stage(self, records: Iterable[Mapping], directory: str):
        """把记录写进同目录临时文件，返回 ``(path, written, redacted, failed, dropped)``。"""
        fd, stage = tempfile.mkstemp(prefix=".tmp-audit-", dir=directory)
        handle = None
        ok = False
        try:
            newline = "" if self.fmt == FORMAT_CSV else "\n"
            handle = os.fdopen(fd, "w", encoding="utf-8", newline=newline)
            fd = -1
            writer = csv.writer(handle) if self.fmt == FORMAT_CSV else None
            if writer is not None:
                writer.writerow(CSV_FIELDS)
            written = dropped = failed = 0
            redacted = set()
            for raw in records:
                if self.max_records is not None and written >= self.max_records:
                    dropped += 1
                    continue
                record, keys, redact_failed = self._prepare(raw)
                if writer is not None:
                    writer.writerow(self._row(record))
                else:
                    handle.write(self._line(record))
                redacted.update(keys)
                if redact_failed:
                    failed += 1
                written += 1
                if written % self.flush_every == 0:
                    handle.flush()
            handle.flush()
            os.fsync(handle.fileno())
            ok = True
            return (stage, written, tuple(sorted(redacted)), failed, dropped)
        except AuditExportError:
            raise
        except (OSError, ValueError, TypeError) as exc:
            raise AuditExportError(_msg(
                "audit.export.err.write_failed",
                why="%s: %s" % (type(exc).__name__, exc))) from exc
        finally:
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass                           # 有意忽略：关闭失败由上面的异常路径负责
            elif fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass                           # 有意忽略：同上
            if not ok:
                _remove_quiet(stage)

    def _prepare(self, raw: Any):
        """校验 + 归一化 + 脱敏一条记录，返回 ``(record, redacted_keys, failed)``。"""
        if not isinstance(raw, Mapping):
            raise AuditExportError(_msg("audit.export.err.bad_record",
                                        why="type=%s" % type(raw).__name__))
        data = {}
        for key, value in raw.items():
            if not isinstance(key, str):
                raise AuditExportError(_msg("audit.export.err.bad_record",
                                            why="key=%r" % (key,)))
            data[key] = value
        if "ts" in data:
            stamp = data["ts"]
        elif "time" in data:
            stamp = data["time"]
        else:
            raise _bad_ts("<missing>")
        data.pop("time", None)
        data["ts"] = normalize_timestamp(stamp)
        before = {k: v for k, v in data.items() if _is_sensitive(k)}
        failed = False
        try:
            out = self.redactor(dict(data)) if self.redactor else default_redactor(data)
            if not isinstance(out, Mapping):
                raise TypeError("redactor returned %s" % type(out).__name__)
            out = dict(out)
        except Exception:                          # noqa: BLE001 - 脱敏失败必须保留原行
            out = dict(data)
            out["redact_failed"] = True
            failed = True
        out["ts"] = data["ts"]
        keys = tuple(sorted(k for k, v in before.items() if out.get(k) != v))
        return out, keys, failed

    def _line(self, record: Mapping) -> str:
        """ndjson 一行：声明字段在前，未声明字段按名字排序。"""
        try:
            return json.dumps(self._ordered(record), ensure_ascii=False,
                              separators=(",", ":"), allow_nan=False) + "\n"
        except (TypeError, ValueError) as exc:
            raise AuditExportError(_msg(
                "audit.export.err.bad_record",
                why="%s: %s" % (type(exc).__name__, exc))) from exc

    def _row(self, record: Mapping) -> list:
        """csv 一行：固定表头，未声明字段进 ``extra`` 列的 canonical JSON。"""
        try:
            ordered = self._ordered(record)
            row = [_cell(ordered.get(name)) for name in RECORD_FIELDS]
            extra = {k: v for k, v in ordered.items() if k not in _FIELD_SET}
            row.append(_canonical(extra) if extra else "")
            return row
        except (TypeError, ValueError) as exc:
            raise AuditExportError(_msg(
                "audit.export.err.bad_record",
                why="%s: %s" % (type(exc).__name__, exc))) from exc

    @staticmethod
    def _ordered(record: Mapping) -> dict:
        """按键声明顺序输出；不在声明内的键一律按名字排序，保证确定性。"""
        ordered = {}
        for name in RECORD_FIELDS:
            if name in record:
                ordered[name] = record[name]
        for name in sorted(k for k in record if k not in _FIELD_SET):
            ordered[name] = record[name]
        return ordered

    # ── 信封、组装、自检 ──────────────────────────────────────

    def _envelope(self, count: int, redacted: Tuple[str, ...]) -> dict:
        """导出信封：读取方据此判断这份导出完整不完整、按什么口径生成。"""
        return {
            "schema_version": SCHEMA_VERSION,
            "exported_at": self._now_iso(),
            "record_count": int(count),
            "format": self.fmt,
            "redacted_keys": list(redacted),
            "source": self.source,
        }

    def _now_iso(self) -> str:
        """``exported_at``：与记录时间同一口径（ISO 8601、微秒、带偏移）。"""
        try:
            seconds = float(self.clock() if self.clock else datetime.now().timestamp())
            return datetime.fromtimestamp(seconds).astimezone().isoformat(
                timespec="microseconds")
        except Exception as exc:                   # noqa: BLE001 - 时钟故障必须显式报错
            raise AuditExportError(_msg(
                "audit.export.err.bad_clock",
                why="%s: %s" % (type(exc).__name__, exc))) from exc

    def _assemble(self, stage: str, envelope: dict, directory: str) -> str:
        """把信封 + 已写好的记录拼成最终临时文件（二进制复制，内存有界）。"""
        fd, tmp = tempfile.mkstemp(prefix=".tmp-audit-", dir=directory)
        ok = False
        try:
            with os.fdopen(fd, "wb") as out:
                if self.fmt == FORMAT_NDJSON:
                    head = json.dumps(envelope, ensure_ascii=False,
                                      separators=(",", ":"), allow_nan=False)
                    out.write(head.encode("utf-8") + b"\n")
                with open(stage, "rb") as src:
                    shutil.copyfileobj(src, out, 65536)
                out.flush()
                os.fsync(out.fileno())
            ok = True
            return tmp
        except OSError as exc:
            raise AuditExportError(_msg(
                "audit.export.err.write_failed",
                why="%s: %s" % (type(exc).__name__, exc))) from exc
        finally:
            if not ok:
                _remove_quiet(tmp)

    def _verify(self, written: int, envelope: dict) -> bool:
        """回读核对：实际记录数 / 首行信封必须与声明一致，不一致返回 True。"""
        try:
            if self.fmt == FORMAT_CSV:
                return self._count_csv(self.path) != written
            return self._count_ndjson(self.path, written, envelope)
        except (OSError, ValueError, csv.Error):
            return True                            # 读不回来本身就是自检失败

    @staticmethod
    def _count_csv(path: str) -> int:
        """csv 数据行数（用 ``csv.reader``，带引号内换行也不会数错）。"""
        with open(path, encoding="utf-8", newline="") as handle:
            rows = sum(1 for _ in csv.reader(handle))
        return max(rows - 1, 0)

    @staticmethod
    def _count_ndjson(path: str, written: int, envelope: dict) -> bool:
        """ndjson 自检：首行信封可解析、且数据行数与声明一致。"""
        with open(path, encoding="utf-8") as handle:
            first = handle.readline()
            try:
                head = json.loads(first)
            except ValueError:
                return True
            lines = sum(1 for line in handle if line.strip())
        if not isinstance(head, dict):
            return True
        return lines != written or head.get("record_count") != written
