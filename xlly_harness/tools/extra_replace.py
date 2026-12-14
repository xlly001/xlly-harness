# -*- coding: utf-8 -*-
"""跨文件正则替换的**预演**（2026-11-07 工具扩展）。

与既有工具的边界
----------------
`regex_tool` 只对一段文本做替换；`search_files` 只找命中、不带替换方案，也不写盘。
本工具补的是「一次看整个目录会改哪些文件的哪些位置、共多少处」，默认 dry-run；
只有 `apply=true` 才落盘，且在计划被截断、或目标属于 agent 自身代码树时拒绝写入。

纯标准库；写入走 `utils.io.save_text` 的原子落地。
"""
from __future__ import annotations

import fnmatch
import os
import re
import tempfile

from ..utils import io as _io
from .registry import tool

MAX_FILES_DEFAULT = 200
MAX_MATCHES_DEFAULT = 500
MAX_FILE_BYTES = 2 * 1024 * 1024
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", "dist",
             "build", ".mypy_cache", ".pytest_cache", "runtime", ".idea"}
SAMPLE_PER_FILE = 5
SAMPLE_TOTAL = 40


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


def _clip(text, limit=120):
    clean = str(text).replace("\r", "").replace("\n", " ")
    return clean if len(clean) <= limit else clean[:limit - 1] + "…"


def _walk(root, pattern, max_files):
    found, overflow = [], 0
    for folder, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames
                             if name not in SKIP_DIRS and
                             not os.path.islink(os.path.join(folder, name)))
        for name in sorted(filenames):
            path = os.path.join(folder, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            rel = os.path.relpath(path, root).replace("\\", "/")
            if pattern and not (fnmatch.fnmatch(rel, pattern) or
                                fnmatch.fnmatch(name, pattern)):
                continue
            if len(found) >= max_files:
                overflow += 1
                continue
            found.append(path)
    return found, overflow


def _looks_binary(path):
    with open(path, "rb") as handle:
        head = handle.read(4096)
    return b"\x00" in head


def _scan_file(path, regex, replacement, encoding):
    """返回 (count, samples, error)。"""
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            return 0, [], "文件超过 %d MB 未扫描" % (MAX_FILE_BYTES // (1024 * 1024))
        if _looks_binary(path):
            return 0, [], "看起来是二进制，跳过"
        with open(path, "r", encoding=encoding, newline="") as handle:
            text = handle.read()
    except UnicodeDecodeError as exc:
        return 0, [], "按 %s 解码失败：%s" % (encoding, exc)
    except OSError as exc:
        return 0, [], "读取失败：%s" % exc
    count, samples = 0, []
    try:
        for match in regex.finditer(text):
            count += 1
            if len(samples) >= SAMPLE_PER_FILE:
                continue
            line_no = text.count("\n", 0, match.start()) + 1
            last_break = text.rfind("\n", 0, match.start())
            column = match.start() - last_break
            expanded = match.expand(replacement)
            samples.append({"line": line_no, "col": column,
                            "old": match.group(0), "new": expanded})
    except re.error as exc:
        return 0, [], "替换模板不合法（检查反斜杠与分组引用）：%s" % exc
    return count, samples, ""


def _atomic_bytes(path, data):
    folder = os.path.dirname(path) or "."
    handle, temp_path = tempfile.mkstemp(prefix=".xlly-bak-", dir=folder)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp_path, path)
        temp_path = ""
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)


def _refuse_self(paths):
    """返回属于 agent 自身代码树的文件（这些文件不允许由本工具落盘）。"""
    try:
        from ..safety import permission as _perm
    except ImportError:
        return []
    blocked = []
    for path in paths:
        try:
            if _perm.is_dev_action("write_file", {"path": path}):
                blocked.append(path)
        except Exception:                                      # noqa: BLE001
            continue
    return blocked


def _apply_changes(changed, regex, replacement, encoding, backup):
    written, failed = 0, []
    for item in changed:
        path = item["path"]
        try:
            with open(path, "r", encoding=encoding, newline="") as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError) as exc:
            failed.append("%s：重新读取失败 %s" % (path, exc))
            continue
        new_text = regex.sub(replacement, text)
        if backup:
            try:
                with open(path, "rb") as handle:
                    _atomic_bytes(path + ".bak", handle.read())
            except OSError as exc:
                failed.append("%s：备份失败 %s（已跳过，不冒险写）" % (path, exc))
                continue
        ok, why = _io.save_text(path, new_text)
        if ok:
            written += 1
        else:
            failed.append("%s：写入失败 %s" % (path, why))
    return written, failed


@tool("bulk_replace",
      "跨文件正则替换预演：在 root 下按 glob 找文件，统计每处命中的文件:行:列与替换前后文本。"
      "默认 dry-run，不写任何文件；apply=true 才落盘（仅 UTF-8，建议先 dry-run）。"
      "max_matches 截断时拒绝执行，目标属于 agent 自身代码树时也拒绝写入。",
      {"root": {"type": "string"},
       "pattern": {"type": "string"},
       "replacement": {"type": "string"},
       "glob": {"type": "string"},
       "apply": {"type": "boolean"},
       "ignore_case": {"type": "boolean"},
       "literal": {"type": "boolean"},
       "encoding": {"type": "string"},
       "backup": {"type": "boolean"},
       "max_files": {"type": "integer"},
       "max_matches": {"type": "integer"}},
      ["root", "pattern"])
def _bulk_replace(root="", pattern="", replacement="", glob="*", apply=False,
                  ignore_case=False, literal=False, encoding="utf-8",
                  backup=True, max_files=MAX_FILES_DEFAULT,
                  max_matches=MAX_MATCHES_DEFAULT):
    try:
        base = os.path.abspath(os.path.expanduser(str(root or "").strip()))
        if not os.path.isdir(base):
            return "[错误] root 不是目录：%s\n  先确认路径" % base
        if pattern == "":
            return "[错误] pattern 不能为空：空正则会在每个位置命中"
        flags = re.MULTILINE | (re.IGNORECASE
                                if _as_bool(ignore_case, False) else 0)
        source = re.escape(pattern) if _as_bool(literal, False) else pattern
        try:
            regex = re.compile(source, flags)
        except re.error as exc:
            return "[错误] pattern 正则不合法：%s\n  改正则，或改为 literal=true" % exc
        enc = str(encoding or "utf-8").strip() or "utf-8"
        do_apply = _as_bool(apply, False)
        do_backup = _as_bool(backup, True)
        if do_apply and enc.lower().replace("_", "-") not in ("utf-8", "utf8"):
            return ("[错误] apply 目前只支持 UTF-8 写入，收到 encoding=%s。\n"
                    "  先 dry-run 看命中，再用 encoding_tool 转成 UTF-8 后重试。" % enc)
        files, overflow = _walk(base, str(glob or "*").strip() or "*",
                                _as_int(max_files, MAX_FILES_DEFAULT, 1, 5000))
        budget = _as_int(max_matches, MAX_MATCHES_DEFAULT, 1, 100000)
        changed, skipped, total, samples = [], [], 0, []
        truncated = False
        for path in files:
            count, found, error = _scan_file(path, regex, replacement, enc)
            rel = os.path.relpath(path, base).replace("\\", "/")
            if error:
                skipped.append("%s：%s" % (rel, error))
                continue
            if not count:
                continue
            changed.append({"path": path, "rel": rel, "count": count})
            total += count
            for sample in found:
                if len(samples) < SAMPLE_TOTAL:
                    item = dict(sample)
                    item["rel"] = rel
                    samples.append(item)
            if total >= budget:
                truncated = True
                break
        lines = ["[批量替换] %s" % ("执行模式（apply=true）" if do_apply
                                    else "DRY-RUN（未写入任何文件）"),
                 "范围：%s（glob=%s，扫描文件 %d 个）" % (base, glob, len(files)),
                 "命中：%d 处，分布在 %d 个文件" % (total, len(changed))]
        if overflow:
            lines.append("[注意] 超出 max_files，另有 %d 个文件未扫描" % overflow)
        if truncated:
            lines.append("[注意] 已达到 max_matches=%d 预算，为避免只改一部分，"
                         "apply 会被拒绝；请缩小 glob 或调大 max_matches" % budget)
        if skipped:
            lines.append("跳过 %d 个文件：" % len(skipped))
            for line in skipped[:5]:
                lines.append("  - " + line)
        if not changed:
            lines.append("没有命中。先检查 pattern 是否需要 literal=true，"
                         "或 glob 是否把文件排除了。")
            return "\n".join(lines)
        lines.append("")
        for item in changed:
            lines.append("%s（%d 处）" % (item["rel"], item["count"]))
        if samples:
            lines.append("")
            lines.append("预览（文件:行:列 旧 → 新）：")
            for sample in samples:
                lines.append("  %s:%d:%d  %s  →  %s"
                             % (sample["rel"], sample["line"], sample["col"],
                                _clip(sample["old"]), _clip(sample["new"])))
            if total > len(samples):
                lines.append("  …另有 %d 处未在预览中展示" % (total - len(samples)))
        blocked = _refuse_self([item["path"] for item in changed])
        if blocked:
            lines.append("")
            lines.append("[安全] 以下目标属于 agent 自身代码树，本工具不允许改写：")
            for path in blocked[:10]:
                lines.append("  - " + os.path.relpath(path, base))
            if do_apply:
                lines.append("已拒绝执行：请走正常的代码修改与审批路径。")
                return "\n".join(lines)
        if not do_apply:
            lines.append("")
            lines.append("确认无误后带 apply=true 重新调用才会落盘"
                         "（backup=%s）。" % ("true" if do_backup else "false"))
            return "\n".join(lines)
        if truncated:
            return "\n".join(lines) + "\n拒绝执行：替换计划被截断，先缩小范围。"
        written, failed = _apply_changes(changed, regex, replacement, enc,
                                         do_backup)
        lines.append("")
        lines.append("执行完成：写入 %d 个文件，失败 %d 个%s"
                     % (written, len(failed),
                        "，原文件备份为 *.bak" if do_backup else ""))
        for line in failed[:10]:
            lines.append("  - 失败：" + line)
        return "\n".join(lines)
    except Exception as exc:                                   # noqa: BLE001
        return "[错误] 批量替换失败：%s: %s" % (type(exc).__name__, exc)
