# -*- coding: utf-8 -*-
"""日志切片（2026-11-07 工具扩展）：按时间窗 / 级别 / 关键字从大日志里取片段。

与既有工具的边界
----------------
`search_files` 只能按行做正则命中，没有时间窗、没有级别语义、不带前后文；
`read_lines` 只能按行号窗口读。本工具补的是「日志三要素（时间 / 级别 / 关键字）
+ 前后文 + 命中上限」，专治大日志不能整份塞进上下文的问题。

支持普通文本日志与 JSON Lines 日志（自动识别 `level` / `time` 等字段）。
纯标准库、只读。
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime

from .registry import tool

MAX_OUTPUT = 14000
MAX_LINE = 500
MAX_SCAN_DEFAULT = 500000

_TS_FULL_RE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:[.,]\d{1,6})?")
_TS_TIME_RE = re.compile(r"\b(\d{2}):(\d{2}):(\d{2})(?:[.,]\d{1,6})?\b")
_DT_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")
_TIME_FORMATS = ("%H:%M:%S", "%H:%M")
_JSON_TIME_KEYS = ("timestamp", "time", "ts", "@timestamp", "datetime", "date")
_JSON_LEVEL_KEYS = ("level", "lvl", "severity", "log_level")


def _as_int(value, default, lo, hi):
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(num, hi))


def _as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on", "是")


def _clip(text, limit=MAX_LINE):
    clean = str(text).replace("\r", "").replace("\n", " ")
    return clean if len(clean) <= limit else clean[:limit - 1] + "…"


def _parse_dt(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = float(value)
        if stamp > 1e11:
            stamp /= 1000.0
        try:
            return datetime.fromtimestamp(stamp)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1]
    try:
        parsed = datetime.fromisoformat(text)
        return parsed.replace(tzinfo=None)
    except ValueError:
        pass
    for fmt in _DT_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _bound(text):
    """把 since/until 解析成 (kind, value)：kind = datetime | time | bad。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    parsed = _parse_dt(raw)
    if parsed is not None:
        return ("datetime", parsed)
    for fmt in _TIME_FORMATS:
        try:
            moment = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        return ("time", moment.hour * 3600 + moment.minute * 60 + moment.second)
    return ("bad", raw)


def _json_record(text):
    stripped = text.strip()
    if not stripped.startswith("{") or len(stripped) > 200000:
        return None
    try:
        obj = json.loads(stripped)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def _line_ts(text, record):
    """返回 (datetime|None, 当天秒数|None)。"""
    if isinstance(record, dict):
        for key in _JSON_TIME_KEYS:
            if key in record:
                parsed = _parse_dt(record.get(key))
                if parsed is not None:
                    return parsed, (parsed.hour * 3600 + parsed.minute * 60 +
                                    parsed.second)
    match = _TS_FULL_RE.search(text)
    if match:
        try:
            parsed = datetime(int(match.group(1)), int(match.group(2)),
                              int(match.group(3)), int(match.group(4)),
                              int(match.group(5)), int(match.group(6)))
            return parsed, (parsed.hour * 3600 + parsed.minute * 60 +
                            parsed.second)
        except ValueError:
            return None, None
    match = _TS_TIME_RE.search(text)
    if match:
        hour, minute, second = (int(match.group(1)), int(match.group(2)),
                                int(match.group(3)))
        if hour < 24 and minute < 60 and second < 60:
            return None, hour * 3600 + minute * 60 + second
    return None, None


def _within(since, until, ts_dt, ts_sec):
    """返回 (是否在窗口内, 是否因为缺时间戳而无法判断)。"""
    unknown = False
    for bound, is_lower in ((since, True), (until, False)):
        if bound is None:
            continue
        kind, value = bound
        if kind == "datetime":
            if ts_dt is None:
                unknown = True
                continue
            ok = ts_dt >= value if is_lower else ts_dt <= value
        else:
            if ts_sec is None:
                unknown = True
                continue
            ok = ts_sec >= value if is_lower else ts_sec <= value
        if not ok:
            return False, unknown
    return True, unknown


def _level_of(text, record):
    if isinstance(record, dict):
        for key in _JSON_LEVEL_KEYS:
            if key in record and record.get(key) is not None:
                return str(record.get(key)).upper()
    return text.upper()


def _line_hit(text, record, levels, regex):
    if levels and not any(level in _level_of(text, record) for level in levels):
        return False
    if regex is not None and regex.search(text) is None:
        return False
    return True


def _scan(handle, opts):
    out, ring = [], []
    stats = {"scanned": 0, "hits": 0, "no_ts": 0,
             "truncated": False, "limited": False}
    last_emitted, after, hits = 0, 0, 0
    for lineno, raw in enumerate(handle, 1):
        if hits >= opts["limit"] and after <= 0:
            stats["limited"] = True
            break
        if stats["scanned"] >= opts["max_scan"]:
            stats["truncated"] = True
            break
        stats["scanned"] += 1
        text = raw.rstrip("\r\n")
        record = _json_record(text)
        ts_dt, ts_sec = _line_ts(text, record)
        in_window, unknown = _within(opts["since"], opts["until"], ts_dt, ts_sec)
        if unknown and (opts["since"] or opts["until"]):
            stats["no_ts"] += 1
            in_window = False
        matched = in_window and _line_hit(text, record, opts["levels"],
                                          opts["regex"])
        if matched:
            hits += 1
            stats["hits"] = hits
            if out:
                out.append("--")
            start = max(last_emitted + 1, lineno - opts["context"])
            for number, old in ring:
                if number >= start and number > last_emitted:
                    out.append("%6d~ %s" % (number, _clip(old)))
                    last_emitted = number
            out.append("%6d| %s" % (lineno, _clip(text)))
            last_emitted = lineno
            after = opts["context"]
            if hits >= opts["limit"]:
                stats["limited"] = True
        elif after > 0 and out:
            out.append("%6d~ %s" % (lineno, _clip(text)))
            last_emitted = lineno
            after -= 1
        ring.append((lineno, text))
        if len(ring) > opts["context"]:
            ring.pop(0)
    return out, stats


@tool("log_slice",
      "日志切片：按级别（ERROR,WARN…）、关键字正则、since/until 时间窗从大日志里"
      "取命中片段，并带前后 context 行。支持普通文本与 JSON Lines，limit 限制命中数，"
      "max_scan 限制扫描行数，截断会如实标注。",
      {"path": {"type": "string"},
       "level": {"type": "string"},
       "keyword": {"type": "string"},
       "since": {"type": "string"},
       "until": {"type": "string"},
       "context": {"type": "integer"},
       "limit": {"type": "integer"},
       "ignore_case": {"type": "boolean"},
       "max_scan": {"type": "integer"}},
      ["path"])
def _log_slice(path="", level="", keyword="", since="", until="", context=2,
               limit=100, ignore_case=False, max_scan=MAX_SCAN_DEFAULT):
    try:
        full = os.path.abspath(os.path.expanduser(str(path or "").strip()))
        if not os.path.isfile(full):
            return "[错误] 日志文件不存在：%s\n  先确认路径" % full
        since_bound, until_bound = _bound(since), _bound(until)
        for label, bound in (("since", since_bound), ("until", until_bound)):
            if bound is not None and bound[0] == "bad":
                return ("[错误] %s 时间格式认不出：%r\n"
                        "  支持：YYYY-MM-DD / YYYY-MM-DD HH:MM[:SS] / HH:MM[:SS]"
                        % (label, bound[1]))
        levels = [piece.strip().upper() for piece in str(level or "").split(",")
                  if piece.strip()]
        regex = None
        if str(keyword or "").strip():
            try:
                regex = re.compile(str(keyword), re.IGNORECASE
                                   if _as_bool(ignore_case, False) else 0)
            except re.error as exc:
                return "[错误] keyword 正则不合法：%s\n  改成正则或去掉 keyword" % exc
        with open(full, "rb") as probe:
            head = probe.read(4096)
        if b"\x00" in head:
            return ("[错误] 看起来是二进制文件，不是文本日志：%s\n"
                    "  如果是压缩日志，先用 archive_extract_safe 解包" % full)
        opts = {"levels": levels, "regex": regex, "since": since_bound,
                "until": until_bound,
                "context": _as_int(context, 2, 0, 200),
                "limit": _as_int(limit, 100, 1, 10000),
                "max_scan": _as_int(max_scan, MAX_SCAN_DEFAULT, 1, 5000000)}
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as handle:
                lines, stats = _scan(handle, opts)
        except OSError as exc:
            return "[错误] 读取日志失败：%s" % exc
        header = "[日志切片] %s（扫描 %d 行，命中 %d 条，上下文 ±%d）" % (
            os.path.basename(full), stats["scanned"], stats["hits"],
            opts["context"])
        conditions = []
        if levels:
            conditions.append("level=" + ",".join(levels))
        if str(keyword or "").strip():
            conditions.append("keyword=%s" % keyword)
        if str(since or "").strip():
            conditions.append("since=%s" % since)
        if str(until or "").strip():
            conditions.append("until=%s" % until)
        if conditions:
            header += "\n  条件：" + "；".join(conditions)
        if stats["truncated"]:
            header += "\n  [注意] 已达 max_scan=%d 上限，后面的行没有扫描" % opts["max_scan"]
        if stats["no_ts"]:
            header += ("\n  [注意] %d 行没有可用时间戳，已有时间窗时被跳过"
                       % stats["no_ts"])
        if stats["limited"]:
            header += "\n  [注意] 已达到 limit=%d，结果可能不完整" % opts["limit"]
        if not lines:
            header += ("\n没有命中。建议：先只留 keyword 或 level 跑一次，"
                       "确认日志里确实有这些字段。")
            return header
        text = header + "\n" + "\n".join(lines)
        if len(text) > MAX_OUTPUT:
            text = text[:MAX_OUTPUT - 30] + "\n…（输出超过 %d 字符，已截断）" % MAX_OUTPUT
        return text
    except Exception as exc:                                   # noqa: BLE001
        return "[错误] 日志切片失败：%s: %s" % (type(exc).__name__, exc)
