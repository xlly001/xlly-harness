# -*- coding: utf-8 -*-
"""结构化数据查询（2026-11-07 工具扩展）：CSV / JSONL / JSON 数组的过滤、投影、
聚合、排序与分页，只返回命中的那一页，不把整份数据塞进上下文。

与既有工具的边界
----------------
  · `data_query` 只做「JSON/TOML 的路径取值」，没有条件过滤 / 排序 / 聚合 / 分页；
  · `csv_tool` 只做 CSV 与 JSON 的**文本互转**，不查询；
  · `data_read` 会把整份文件格式化后返回。
本工具按行扫描（`max_scan` 上限），返回结果页；纯标准库、只读。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import unicodedata

from .registry import tool

MAX_SCAN_DEFAULT = 200000
MAX_OUTPUT = 12000
MAX_CELL = 60
MAX_COLS = 24

_COND_RE = re.compile(
    r"^\s*([A-Za-z0-9_.\-]+)\s*(>=|<=|!=|==|=|>|<|~=|contains|startswith|endswith)"
    r"\s*(.*)$", re.IGNORECASE)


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


def _num(value):
    """转成数字；bool 与空串不算数字。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)
    text = text.replace("\r", " ").replace("\n", " ")
    return text if len(text) <= MAX_CELL else text[:MAX_CELL - 1] + "…"


def _display_width(text):
    width = 0
    for ch in text:
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def _pad(text, width):
    return text + " " * max(0, width - _display_width(text))


def _kind_of(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        return "csv"
    if ext in (".tsv", ".tab"):
        return "tsv"
    if ext in (".jsonl", ".ndjson"):
        return "jsonl"
    if ext == ".json":
        return "json"
    return ""


def _collect(obj, rows, columns):
    """把一条记录放进 rows，并补齐列顺序。"""
    if not isinstance(obj, dict):
        return False
    rows.append(obj)
    if not columns:
        columns.extend(str(k) for k in obj.keys())
    else:
        known = set(columns)
        for key in obj.keys():
            if str(key) not in known:
                columns.append(str(key))
                known.add(str(key))
    return True


def _load_rows(path, kind, max_scan):
    """读取数据文件。返回 (rows, columns, stats, error)。"""
    stats = {"scanned": 0, "bad": 0, "truncated": False}
    rows, columns = [], []
    try:
        if kind in ("csv", "tsv"):
            delim = "\t" if kind == "tsv" else ","
            with open(path, "r", encoding="utf-8-sig", errors="replace",
                      newline="") as handle:
                reader = csv.DictReader(handle, delimiter=delim)
                if not reader.fieldnames:
                    return [], [], stats, "[错误] 读不到表头：文件为空或不是合法 CSV"
                columns = [str(name) for name in reader.fieldnames]
                for record in reader:
                    if stats["scanned"] >= max_scan:
                        stats["truncated"] = True
                        break
                    stats["scanned"] += 1
                    rows.append(dict(record))
            return rows, columns, stats, ""
        if kind == "jsonl":
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                for line in handle:
                    text = line.strip()
                    if not text:
                        continue
                    if stats["scanned"] >= max_scan:
                        stats["truncated"] = True
                        break
                    stats["scanned"] += 1
                    try:
                        obj = json.loads(text)
                    except ValueError:
                        stats["bad"] += 1
                        continue
                    if not _collect(obj, rows, columns):
                        stats["bad"] += 1
            return rows, columns, stats, ""
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            data = json.load(handle)
    except OSError as exc:
        return [], [], stats, "[错误] 读取失败：%s" % exc
    except (ValueError, csv.Error) as exc:
        return [], [], stats, "[错误] 解析失败：%s: %s" % (type(exc).__name__, exc)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return [], [], stats, ("[错误] JSON 顶层必须是对象或对象数组，实际是 %s"
                               % type(data).__name__)
    for obj in data:
        if stats["scanned"] >= max_scan:
            stats["truncated"] = True
            break
        stats["scanned"] += 1
        if not _collect(obj, rows, columns):
            stats["bad"] += 1
    return rows, columns, stats, ""


def _literal(text):
    raw = str(text or "").strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    low = raw.lower()
    if low in ("null", "none"):
        return None
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        return raw


def _parse_where(where, ignore_case):
    """解析 where：`字段 运算符 值`，多个条件用分号分隔（AND）。"""
    conds = []
    for piece in str(where or "").split(";"):
        text = piece.strip()
        if not text:
            continue
        match = _COND_RE.match(text)
        if not match:
            return None, ("[错误] where 片段无法解析：%r\n"
                          "  格式：字段 运算符 值（多个条件用 ; 分隔）\n"
                          "  运算符：= == != > >= < <= ~= contains startswith endswith"
                          % text)
        field, op, raw = match.group(1), match.group(2).lower(), match.group(3)
        if op == "~=":
            try:
                re.compile(raw, re.IGNORECASE if ignore_case else 0)
            except re.error as exc:
                return None, "[错误] where 里的正则不合法：%s" % exc
        conds.append((field, op, _literal(raw)))
    return conds, ""


def _cmp(op, cell, want, ignore_case):
    if op in ("=", "=="):
        if isinstance(want, (int, float)) and not isinstance(want, bool):
            num = _num(cell)
            return num is not None and abs(num - float(want)) < 1e-9
        left, right = str(cell), str(want)
        if ignore_case:
            return left.lower() == right.lower()
        return left == right
    if op == "!=":
        return not _cmp("=", cell, want, ignore_case)
    if op in (">", ">=", "<", "<="):
        left, right = _num(cell), _num(want)
        if left is None or right is None:
            return False
        if op == ">":
            return left > right
        if op == ">=":
            return left >= right
        if op == "<":
            return left < right
        return left <= right
    text = str(cell)
    if op == "contains":
        return str(want).lower() in text.lower() if ignore_case \
            else str(want) in text
    if op == "startswith":
        return text.lower().startswith(str(want).lower()) if ignore_case \
            else text.startswith(str(want))
    if op == "endswith":
        return text.lower().endswith(str(want).lower()) if ignore_case \
            else text.endswith(str(want))
    if op == "~=":
        try:
            return re.search(str(want), text,
                             re.IGNORECASE if ignore_case else 0) is not None
        except re.error:
            return False
    return False


def _row_match(row, conds, ignore_case):
    for field, op, want in conds:
        if not _cmp(op, row.get(field), want, ignore_case):
            return False
    return True


def _sort_key(value):
    num = _num(value)
    if num is not None:
        return (0, num, "")
    return (1, 0.0, "" if value is None else str(value))


def _parse_sort(spec):
    keys = []
    for piece in str(spec or "").split(","):
        text = piece.strip()
        if not text:
            continue
        name, _, direction = text.partition(":")
        name = name.strip()
        if not name:
            continue
        keys.append((name, direction.strip().lower() in ("desc", "d", "降序", "-")))
    return keys


def _sort_rows(rows, keys):
    ordered = list(rows)
    for name, reverse in reversed(keys):
        ordered.sort(key=lambda row: _sort_key(row.get(name)), reverse=reverse)
    return ordered


def _parse_agg(spec):
    """解析 agg：count / sum:字段 / avg:字段 / min:字段 / max:字段。"""
    items = []
    for piece in str(spec or "").split(","):
        text = piece.strip()
        if not text:
            continue
        kind, _, field = text.partition(":")
        kind = kind.strip().lower()
        field = field.strip()
        if kind == "count":
            items.append(("count", "", "count"))
            continue
        if kind not in ("sum", "avg", "min", "max") or not field:
            return None, ("[错误] agg 片段无法解析：%r\n"
                          "  格式：count 或 sum:字段 / avg:字段 / min:字段 / max:字段"
                          % text)
        items.append((kind, field, "%s_%s" % (kind, field)))
    return items, ""


def _agg_one(group, items, warnings):
    out = {}
    for kind, field, label in items:
        if kind == "count":
            out[label] = len(group)
            continue
        values, bad = [], 0
        for row in group:
            num = _num(row.get(field))
            if num is None:
                bad += 1
            else:
                values.append(num)
        if bad:
            warnings.append("%s 有 %d 个非数字值被跳过" % (field, bad))
        if not values:
            out[label] = None
        elif kind == "sum":
            out[label] = sum(values)
        elif kind == "avg":
            out[label] = round(sum(values) / len(values), 6)
        elif kind == "min":
            out[label] = min(values)
        else:
            out[label] = max(values)
    return out


def _aggregate(rows, group_by, items):
    warnings = []
    if group_by:
        groups = {}
        for row in rows:
            groups.setdefault(str(row.get(group_by)), []).append(row)
        result = []
        for key, group in groups.items():
            record = {group_by: key}
            record.update(_agg_one(group, items, warnings))
            result.append(record)
        return result, warnings
    return [_agg_one(rows, items, warnings)], warnings


def _project(rows, columns):
    if not columns:
        return [dict(row) for row in rows]
    return [{name: row.get(name) for name in columns} for row in rows]


def _render(rows, columns, fmt):
    if not rows:
        return "(无结果)"
    if fmt == "json":
        return json.dumps(rows, ensure_ascii=False, indent=2)
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([row.get(name, "") for name in columns])
        return buffer.getvalue()
    shown = columns[:MAX_COLS]
    cells = [[_cell(row.get(name)) for name in shown] for row in rows]
    widths = []
    for index, name in enumerate(shown):
        widths.append(max([_display_width(str(name))] +
                          [_display_width(row[index]) for row in cells]))
    lines = ["  ".join(_pad(str(name), width)
                       for name, width in zip(shown, widths)).rstrip(),
             "  ".join("-" * width for width in widths)]
    for row in cells:
        lines.append("  ".join(_pad(value, width)
                               for value, width in zip(row, widths)).rstrip())
    if len(columns) > len(shown):
        lines.append("（只显示前 %d 列，共 %d 列；用 select 指定列）"
                     % (len(shown), len(columns)))
    return "\n".join(lines)


def _check_fields(named, columns, what):
    known = set(columns)
    missing = [name for name in named if name not in known]
    if not missing:
        return ""
    preview = ", ".join(columns[:20]) or "(无列)"
    return ("[错误] %s 引用了不存在的字段：%s\n  可用字段：%s%s"
            % (what, ", ".join(missing), preview,
               " …" if len(columns) > 20 else ""))


@tool("table_query",
      "查询 CSV / TSV / JSONL / JSON 数组：where 过滤（字段 运算符 值，多个用 ; 分隔）、"
      "select 投影、group_by + agg 聚合、sort 排序（字段[:desc]）、limit/offset 分页。"
      "只返回结果页，不把整份数据塞进上下文；max_scan 限制扫描行数并如实标注截断。",
      {"path": {"type": "string"},
       "where": {"type": "string"},
       "select": {"type": "string"},
       "group_by": {"type": "string"},
       "agg": {"type": "string"},
       "sort": {"type": "string"},
       "limit": {"type": "integer"},
       "offset": {"type": "integer"},
       "format": {"type": "string"},
       "ignore_case": {"type": "boolean"},
       "max_scan": {"type": "integer"}},
      ["path"])
def _table_query(path="", where="", select="", group_by="", agg="",
                 sort="", limit=50, offset=0, format="table",
                 ignore_case=False, max_scan=MAX_SCAN_DEFAULT):
    try:
        full = os.path.abspath(os.path.expanduser(str(path or "").strip()))
        if not os.path.isfile(full):
            return "[错误] 文件不存在：%s\n  先确认路径，或用 list_dir 看一眼" % full
        kind = _kind_of(full)
        if not kind:
            return ("[错误] 认不出数据格式：%s\n"
                    "  支持 .csv / .tsv / .jsonl / .ndjson / .json" % full)
        limit = _as_int(limit, 50, 1, 5000)
        offset = _as_int(offset, 0, 0, 10 ** 9)
        max_scan = _as_int(max_scan, MAX_SCAN_DEFAULT, 1, 5000000)
        fmt = str(format or "table").strip().lower()
        if fmt not in ("table", "json", "csv"):
            return "[错误] format 只支持 table / json / csv，收到：%s" % fmt
        ic = _as_bool(ignore_case, False)
        rows, columns, stats, error = _load_rows(full, kind, max_scan)
        if error:
            return error
        conds, error = _parse_where(where, ic)
        if error:
            return error
        select_cols = [name.strip() for name in str(select or "").split(",")
                       if name.strip()]
        sort_keys = _parse_sort(sort)
        agg_items, error = _parse_agg(agg)
        if error:
            return error
        group_by = str(group_by or "").strip()
        named = ([name for name, _op, _v in conds] + select_cols +
                 ([group_by] if group_by else []) +
                 [field for _kind, field, _label in agg_items if field])
        error = _check_fields(named, columns, "条件/投影/聚合")
        if error:
            return error
        sort_known = list(columns)
        if group_by or agg_items:
            items = agg_items or [("count", "", "count")]
            sort_known += ([group_by] if group_by else []) + \
                [label for _k, _f, label in items]
        error = _check_fields([name for name, _r in sort_keys],
                              sort_known, "sort")
        if error:
            return error
        filtered = [row for row in rows
                    if _row_match(row, conds, ic)] if conds else list(rows)
        warnings = []
        if group_by or agg_items:
            result, warnings = _aggregate(filtered, group_by, items)
            if group_by:
                out_cols = [group_by] + [label for _k, _f, label in items]
            else:
                out_cols = [label for _k, _f, label in items]
        else:
            result = filtered
            if sort_keys:
                result = _sort_rows(result, sort_keys)
            out_cols = select_cols or list(columns)
            result = _project(result, select_cols)
        if sort_keys and (group_by or agg_items):
            result = _sort_rows(result, sort_keys)
        total = len(result)
        page = result[offset:offset + limit]
        header = "[数据查询] %s（%s，扫描 %d 行%s）" % (
            os.path.basename(full), kind, stats["scanned"],
            "，已达 max_scan 上限" if stats["truncated"] else "")
        if stats["bad"]:
            header += "\n  跳过 %d 行无法解析的记录（可先用 text_probe 看编码）" % stats["bad"]
        if conds:
            header += "\n  条件：%d 条；命中 %d 行" % (len(conds), len(filtered))
        for warning in dict.fromkeys(warnings):
            header += "\n  [提示] " + warning
        body = _render(page, out_cols, fmt)
        footer = "\n\n显示 %d-%d / 共 %d 行（limit=%d, offset=%d）" % (
            offset + 1 if page else 0, offset + len(page), total, limit, offset)
        if not total:
            footer += "\n  没有命中：先去掉 where / since 之类的限制试一次，或核对字段名"
        text = header + "\n" + body + footer
        if len(text) > MAX_OUTPUT:
            text = text[:MAX_OUTPUT - 30] + "\n…（输出超过 %d 字符，已截断）" % MAX_OUTPUT
        return text
    except Exception as exc:                                   # noqa: BLE001
        return "[错误] 数据查询失败：%s: %s" % (type(exc).__name__, exc)
