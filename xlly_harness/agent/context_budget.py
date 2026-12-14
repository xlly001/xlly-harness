# -*- coding: utf-8 -*-
"""上下文预算与工具输出压缩的接入层（R136.77）。

为什么单独一层
--------------
`agent/turn_budget.py` 管的是「单轮输出别把会话撑爆」（4 MiB 上限、超限截断 +
全量落盘），那是**防火墙**。本模块管的是「省着用」：在防火墙之后，按工具类型
与内容形态做分级裁剪，把 `git log` / 大文件读 / 长测试输出里对下一步判断无用
的中段折叠掉。

接入方式（不改 `agent/loop.py`，只留显式函数入口）
-------------------------------------------------
在 `loop.py` 调用完 `turn_budget.enforce_bytes(...)` 之后，对每条工具结果调用::

    from .context_budget import compress_tool_result
    result = compress_tool_result(tool_name, result)

批量形态用 `compress_results(results)`，返回结构与入参一致的四元组列表。

硬边界
------
* **不修改** `turn_budget.py` 的预算口径（上限仍是上限，本模块只做压缩）。
* 失败 fail-soft：压缩抛错时返回原文，不影响主链路；但 `read_handle`
  的句柄失效是显式异常，不在此吞掉。
* 纯标准库，无线程以外依赖；统计用进程内计数，测试可 `reset_stats()`。
"""
from __future__ import annotations

import threading

from ..quiet import note as _qnote
from ..tools import output_trim as trim_mod

__all__ = [
    "ENV_TRIM_BYTES", "DEFAULT_TRIM_BYTES",
    "resolve_trim_bytes", "default_policy",
    "compress_tool_result", "compress_results", "read_handle",
    "reset_stats", "snapshot", "measure", "render_markdown",
]

ENV_TRIM_BYTES = trim_mod.ENV_TRIM_BYTES
DEFAULT_TRIM_BYTES = trim_mod.DEFAULT_TRIM_BYTES

_LOCK = threading.Lock()
_STATS = {
    "calls": 0,
    "trimmed": 0,
    "failed": 0,
    "original_bytes": 0,
    "kept_bytes": 0,
    "original_tokens": 0,
    "kept_tokens": 0,
    "by_kind": {},
}


def resolve_trim_bytes():
    """当前生效阈值（环境变量 > config > 默认 8 KiB）。"""
    return trim_mod.resolve_threshold()


def default_policy():
    """默认策略：阈值跟随后台配置，其余保留量用模块默认值。"""
    return trim_mod.TrimPolicy(threshold_bytes=resolve_trim_bytes())


def _as_text(result):
    if isinstance(result, str):
        return result
    if isinstance(result, (bytes, bytearray)):
        return bytes(result).decode("utf-8", "replace")
    return str(result)


def _record(res):
    with _LOCK:
        _STATS["calls"] += 1
        if res.trimmed:
            _STATS["trimmed"] += 1
        _STATS["original_bytes"] += res.original_bytes
        _STATS["kept_bytes"] += res.kept_bytes
        _STATS["original_tokens"] += res.original_tokens
        _STATS["kept_tokens"] += res.kept_tokens
        bucket = _STATS["by_kind"].setdefault(
            res.kind, {"calls": 0, "trimmed": 0, "original_bytes": 0,
                       "kept_bytes": 0})
        bucket["calls"] += 1
        if res.trimmed:
            bucket["trimmed"] += 1
        bucket["original_bytes"] += res.original_bytes
        bucket["kept_bytes"] += res.kept_bytes


def compress_tool_result(tool_name, result, *, policy=None):
    """显式入口：压缩一条工具输出，返回**可直接回填上下文**的字符串。

    位置约定：必须在 `turn_budget.enforce_bytes` **之后**调用。
    失败时原样返回输入文本（并计入 failed 统计），不阻断主链路。
    """
    try:
        text = _as_text(result)
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "context_budget:text")
        with _LOCK:
            _STATS["calls"] += 1
            _STATS["failed"] += 1
        return ""
    try:
        res = trim_mod.trim(text, tool_name=str(tool_name or ""),
                            policy=policy or default_policy())
        _record(res)
        return res.text
    except Exception as e:                                       # noqa: BLE001
        with _LOCK:
            _STATS["calls"] += 1
            _STATS["failed"] += 1
        _qnote(e, "context_budget:compress")
        return text


def compress_results(results, *, policy=None):
    """批量压缩：入参为 ``[(call_id, name, args, result), ...]``。

    不是四元组结构的条目原样保留；单条压缩失败也不影响其他条目。
    """
    out = []
    for item in results or []:
        try:
            call_id, name, args, result = item[0], item[1], item[2], item[3]
        except (TypeError, IndexError, KeyError):
            out.append(item)
            continue
        out.append((call_id, name, args,
                    compress_tool_result(name, result, policy=policy)))
    return out


def read_handle(handle, base_dir=None):
    """按句柄回读原文；文件缺失/被改写会显式抛错（不返回空串）。"""
    return trim_mod.read_handle(handle, base_dir=base_dir)


def reset_stats():
    with _LOCK:
        _STATS.update({
            "calls": 0, "trimmed": 0, "failed": 0,
            "original_bytes": 0, "kept_bytes": 0,
            "original_tokens": 0, "kept_tokens": 0, "by_kind": {},
        })


def snapshot():
    """当前进程累计统计的副本（含总节省比例）。"""
    with _LOCK:
        data = {
            "calls": _STATS["calls"],
            "trimmed": _STATS["trimmed"],
            "failed": _STATS["failed"],
            "original_bytes": _STATS["original_bytes"],
            "kept_bytes": _STATS["kept_bytes"],
            "original_tokens": _STATS["original_tokens"],
            "kept_tokens": _STATS["kept_tokens"],
            "by_kind": {k: dict(v) for k, v in _STATS["by_kind"].items()},
        }
    ob = data["original_bytes"]
    data["saved_bytes"] = max(0, ob - data["kept_bytes"])
    data["saved_ratio"] = round(data["saved_bytes"] / float(ob), 4) if ob else 0.0
    return data


def _sample_fields(sample):
    if isinstance(sample, dict):
        return (str(sample.get("name") or "sample"),
                str(sample.get("tool") or ""),
                sample.get("text") or "")
    name, tool, text = sample[0], sample[1], sample[2]
    return str(name), str(tool or ""), text


def measure(samples, *, policy=None):
    """对一组样本做前后量化，返回逐行数据与合计。

    样本形态：``[{"name": ..., "tool": ..., "text": ...}, ...]``（也接受元组）。
    这是报告与测试共用的唯一量化口径，避免两处各算一套。
    """
    pol = policy or default_policy()
    rows = []
    total_original = total_kept = total_tok0 = total_tok1 = 0
    for sample in samples:
        name, tool, text = _sample_fields(sample)
        res = trim_mod.trim(_as_text(text), tool_name=tool, policy=pol)
        row = {
            "name": name, "tool": tool, "kind": res.kind,
            "trimmed": res.trimmed,
            "original_bytes": res.original_bytes,
            "kept_bytes": res.kept_bytes,
            "original_tokens": res.original_tokens,
            "kept_tokens": res.kept_tokens,
            "saved_ratio": round(res.saved_ratio, 4),
            "handle": res.handle,
            "omitted_lines": res.omitted_lines,
        }
        rows.append(row)
        total_original += res.original_bytes
        total_kept += res.kept_bytes
        total_tok0 += res.original_tokens
        total_tok1 += res.kept_tokens
    saved = max(0, total_original - total_kept)
    return {
        "rows": rows,
        "totals": {
            "original_bytes": total_original,
            "kept_bytes": total_kept,
            "saved_bytes": saved,
            "saved_ratio": round(saved / float(total_original), 4)
            if total_original else 0.0,
            "original_tokens": total_tok0,
            "kept_tokens": total_tok1,
            "token_saved_ratio": round(
                (total_tok0 - total_tok1) / float(total_tok0), 4)
            if total_tok0 else 0.0,
        },
    }


def render_markdown(report):
    """把 `measure()` 的结果渲染成 Markdown 对照表（不含 I/O，方便落报告）。"""
    lines = [
        "| 形态 | 工具 | 类型 | 原始字节 | 压缩后字节 | 原始 token | "
        "压缩后 token | 节省 |",
        "|---|---|---|---:|---:|---:|---:|---:|",
    ]
    for r in report.get("rows", []):
        lines.append("| %s | %s | %s | %d | %d | %d | %d | %.1f%% |" % (
            r["name"], r["tool"] or "-", r["kind"],
            r["original_bytes"], r["kept_bytes"],
            r["original_tokens"], r["kept_tokens"],
            r["saved_ratio"] * 100))
    t = report.get("totals", {})
    lines.append("| **合计** | - | - | **%d** | **%d** | **%d** | **%d** | "
                 "**%.1f%%** |" % (
                     t.get("original_bytes", 0), t.get("kept_bytes", 0),
                     t.get("original_tokens", 0), t.get("kept_tokens", 0),
                     t.get("saved_ratio", 0.0) * 100))
    return "\n".join(lines)
