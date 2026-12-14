# -*- coding: utf-8 -*-
"""归档安全解包（2026-11-07 工具扩展）：先审计、再按模式提取。

与既有工具的边界
----------------
`archive_tool` 的 extract 走的是 `extractall`，没有路径穿越 / 绝对路径 /
符号链接逃逸检查，也没有 include / exclude 模式与 dry-run。本工具补的正是
这一层：默认只出计划（不落盘），审计不通过时整包拒绝，确认后按模式安全提取。

纯标准库、无平台字面量判断。
"""
from __future__ import annotations

import fnmatch
import os
import re
import shutil
import stat
import tarfile
import tempfile
import zipfile

from .registry import tool

MAX_ENTRIES_DEFAULT = 5000
MAX_TOTAL_MB_DEFAULT = 200

_DRIVE_RE = re.compile(r"^[A-Za-z]:")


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


def _split_patterns(text):
    return [piece.strip() for piece in str(text or "").split(",")
            if piece.strip()]


def _human(size):
    num = float(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return "%.1f %s" % (num, unit) if unit != "B" else "%d B" % num
        num /= 1024.0
    return "%.1f GB" % num


def _member_rel(name):
    """归档成员名统一成 posix 相对路径（去掉 ./ 前缀）。"""
    text = str(name or "").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _unsafe_reason(rel, dest_root):
    if not rel:
        return "空文件名"
    if "\x00" in rel:
        return "文件名含 NUL 字符"
    if rel.startswith("//"):
        return "UNC 绝对路径"
    if rel.startswith("/"):
        return "绝对路径"
    if _DRIVE_RE.match(rel):
        return "带盘符的绝对路径"
    parts = [part for part in rel.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return "路径穿越（含 .. 段）"
    target = os.path.normpath(os.path.join(dest_root, *parts))
    root = os.path.normpath(dest_root)
    if os.path.normcase(target) != os.path.normcase(root) and \
            not os.path.normcase(target).startswith(
                os.path.normcase(root) + os.sep):
        return "解析后落在目标目录之外"
    return ""


def _zip_is_link(info):
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(mode)


def _open_archive(path):
    """返回 (kind, archive, error)。"""
    low = path.lower()
    if low.endswith(".zip"):
        try:
            return "zip", zipfile.ZipFile(path), ""
        except (OSError, zipfile.BadZipFile) as exc:
            return "", None, ("[错误] zip 打不开（可能已损坏）：%s: %s"
                              % (type(exc).__name__, exc))
    try:
        if zipfile.is_zipfile(path):
            return "zip", zipfile.ZipFile(path), ""
        if tarfile.is_tarfile(path):
            return "tar", tarfile.open(path), ""
    except (OSError, zipfile.BadZipFile, tarfile.TarError) as exc:
        return "", None, "[错误] 打不开归档：%s: %s" % (type(exc).__name__, exc)
    return "", None, ("[错误] 认不出归档格式：%s\n"
                      "  支持 .zip / .tar / .tar.gz / .tgz / .tar.bz2 / .tar.xz"
                      % path)


def _read_members(kind, archive):
    items = []
    if kind == "zip":
        for info in archive.infolist():
            items.append({"name": info.filename,
                          "rel": _member_rel(info.filename),
                          "size": int(info.file_size or 0),
                          "is_dir": info.is_dir(),
                          "is_link": _zip_is_link(info),
                          "is_special": False})
        return items, ""
    try:
        members = archive.getmembers()
    except tarfile.TarError as exc:
        return [], "[错误] 读取 tar 成员失败：%s" % exc
    for member in members:
        items.append({"name": member.name,
                      "rel": _member_rel(member.name),
                      "size": int(member.size or 0),
                      "is_dir": member.isdir(),
                      "is_link": member.issym() or member.islnk(),
                      "is_special": not (member.isfile() or member.isdir() or
                                         member.issym() or member.islnk())})
    return items, ""


def _matches(rel, patterns):
    for pattern in patterns:
        if fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch("/" + rel, pattern):
            return True
    return False


def _plan(members, dest, include, exclude, max_entries, max_total_mb):
    plan = {"selected": [], "unsafe": [], "excluded": 0, "too_many": 0,
            "too_big": 0, "collisions": [], "total_bytes": 0}
    total_cap = max_total_mb * 1024 * 1024
    for item in members:
        if item["is_dir"]:
            continue
        rel = item["rel"]
        if include and not _matches(rel, include):
            plan["excluded"] += 1
            continue
        if exclude and _matches(rel, exclude):
            plan["excluded"] += 1
            continue
        reason = _unsafe_reason(rel, dest)
        if not reason and item["is_link"]:
            reason = "符号链接 / 硬链接（可能指向目标目录之外）"
        if not reason and item["is_special"]:
            reason = "设备 / FIFO 等特殊文件"
        if reason:
            plan["unsafe"].append({"rel": rel, "reason": reason,
                                   "size": item["size"]})
            continue
        if len(plan["selected"]) >= max_entries:
            plan["too_many"] += 1
            continue
        if plan["total_bytes"] + item["size"] > total_cap:
            plan["too_big"] += 1
            continue
        parts = [part for part in rel.split("/") if part not in ("", ".")]
        target = os.path.join(dest, *parts)
        if os.path.exists(target):
            plan["collisions"].append(rel)
        plan["selected"].append({"name": item["name"], "rel": rel,
                                 "size": item["size"], "target": target})
        plan["total_bytes"] += item["size"]
    return plan


def _plan_text(path, dest, plan, include, exclude, apply, overwrite):
    lines = ["[归档安全解包] %s" % ("执行模式（apply=true）" if apply
                                    else "DRY-RUN（未写入任何文件）"),
             "归档：%s" % path,
             "目标：%s" % dest]
    if include:
        lines.append("include：%s" % ", ".join(include))
    if exclude:
        lines.append("exclude：%s" % ", ".join(exclude))
    lines.append("计划解包：%d 个文件，%s"
                 % (len(plan["selected"]), _human(plan["total_bytes"])))
    if plan["excluded"]:
        lines.append("被模式排除：%d 个条目" % plan["excluded"])
    if plan["too_many"]:
        lines.append("[注意] 超出 max_entries，%d 个条目未进入计划" % plan["too_many"])
    if plan["too_big"]:
        lines.append("[注意] 超出 max_total_mb，%d 个条目未进入计划" % plan["too_big"])
    if plan["collisions"]:
        lines.append("将覆盖已存在文件：%d 个%s"
                     % (len(plan["collisions"]),
                        "（overwrite=true 才会写）" if not overwrite else ""))
    if plan["unsafe"]:
        lines.append("")
        lines.append("[安全审计] 选中的条目里有 %d 个不安全，整包拒绝解包："
                     % len(plan["unsafe"]))
        for entry in plan["unsafe"][:20]:
            lines.append("  - %s：%s" % (entry["rel"], entry["reason"]))
        if len(plan["unsafe"]) > 20:
            lines.append("  …共 %d 个" % len(plan["unsafe"]))
        lines.append("  处理办法：用 include 只选可信路径，或用 exclude 排除上面这些条目，"
                     "然后重新调用。")
    return "\n".join(lines)


def _atomic_copy(src, target):
    """把流写到目标同目录临时文件，fsync 后 os.replace，避免半截文件。"""
    folder = os.path.dirname(target)
    os.makedirs(folder, exist_ok=True)
    handle, temp_path = tempfile.mkstemp(prefix=".xlly-extract-", dir=folder)
    try:
        with os.fdopen(handle, "wb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp_path, target)
        temp_path = ""
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)


def _self_code_targets(selected):
    """目标落在 agent 自身代码树里时返回它们（本工具不允许写自身源码）。"""
    try:
        from ..safety import permission as _perm
    except ImportError:
        return []
    blocked = []
    for item in selected:
        try:
            if _perm.is_dev_action("write_file", {"path": item["target"]}):
                blocked.append(item["rel"])
        except Exception:                                      # noqa: BLE001
            continue
    return blocked


def _extract(path, selected, overwrite):
    kind, archive, error = _open_archive(path)
    if error:
        return None, error
    written, skipped, failed = 0, 0, []
    try:
        if kind == "zip":
            for item in selected:
                if not overwrite and os.path.exists(item["target"]):
                    skipped += 1
                    continue
                try:
                    with archive.open(item["name"]) as source:
                        _atomic_copy(source, item["target"])
                    written += 1
                except (OSError, KeyError, zipfile.BadZipFile) as exc:
                    failed.append("%s：%s" % (item["rel"], exc))
        else:
            for item in selected:
                if not overwrite and os.path.exists(item["target"]):
                    skipped += 1
                    continue
                try:
                    member = archive.getmember(item["name"])
                    if not member.isfile():
                        skipped += 1
                        continue
                    source = archive.extractfile(member)
                    if source is None:
                        failed.append("%s：无法读取成员流" % item["rel"])
                        continue
                    with source:
                        _atomic_copy(source, item["target"])
                    written += 1
                except (OSError, KeyError, tarfile.TarError) as exc:
                    failed.append("%s：%s" % (item["rel"], exc))
    finally:
        archive.close()
    return {"written": written, "skipped": skipped, "failed": failed}, ""


@tool("archive_extract_safe",
      "归档安全解包：先审计路径穿越 / 绝对路径 / 符号链接逃逸 / 特殊文件，再按 "
      "include / exclude 通配模式解包。默认 dry-run（只出计划不落盘），"
      "必须 apply=true 才写文件；不安全条目被选中时整包拒绝。支持 zip/tar 系列。",
      {"path": {"type": "string"},
       "dest": {"type": "string"},
       "include": {"type": "string"},
       "exclude": {"type": "string"},
       "apply": {"type": "boolean"},
       "overwrite": {"type": "boolean"},
       "max_entries": {"type": "integer"},
       "max_total_mb": {"type": "integer"}},
      ["path", "dest"])
def _archive_extract_safe(path="", dest="", include="", exclude="", apply=False,
                          overwrite=False, max_entries=MAX_ENTRIES_DEFAULT,
                          max_total_mb=MAX_TOTAL_MB_DEFAULT):
    try:
        src = os.path.abspath(os.path.expanduser(str(path or "").strip()))
        if not os.path.isfile(src):
            return "[错误] 归档文件不存在：%s\n  先确认路径" % src
        target_root = os.path.abspath(os.path.expanduser(str(dest or "").strip()))
        if not str(dest or "").strip():
            return "[错误] 缺少 dest：必须显式指定解包目标目录，不会默认写到当前目录"
        if os.path.exists(target_root) and not os.path.isdir(target_root):
            return "[错误] dest 不是目录：%s" % target_root
        include_list = _split_patterns(include)
        exclude_list = _split_patterns(exclude)
        do_apply = _as_bool(apply, False)
        do_overwrite = _as_bool(overwrite, False)
        max_entries = _as_int(max_entries, MAX_ENTRIES_DEFAULT, 0, 1000000)
        max_total_mb = _as_int(max_total_mb, MAX_TOTAL_MB_DEFAULT, 0, 1000000)
        kind, archive, error = _open_archive(src)
        if error:
            return error
        try:
            members, error = _read_members(kind, archive)
        finally:
            archive.close()
        if error:
            return error
        if not members:
            return "[错误] 归档里没有任何条目：%s" % src
        plan = _plan(members, target_root, include_list, exclude_list,
                     max_entries, max_total_mb)
        report = _plan_text(src, target_root, plan, include_list,
                            exclude_list, do_apply, do_overwrite)
        blocked = _self_code_targets(plan["selected"])
        if blocked:
            report += ("\n\n[安全] 以下目标位于 agent 自身代码树，本工具不写入：")
            for rel in blocked[:10]:
                report += "\n  - " + rel
            if do_apply:
                report += "\n已拒绝执行：请走正常的代码修改与审批路径。"
            else:
                report += "\n（dry-run 不会落盘；换一个 dest 再试。）"
            return report
        if plan["unsafe"]:
            return report
        if plan["too_many"] or plan["too_big"]:
            report += ("\n拒绝执行：结果会超出上限（max_entries=%d, max_total_mb=%d）。"
                       "\n调大上限或缩小 include 后重试。"
                       % (max_entries, max_total_mb))
            return report
        if not plan["selected"]:
            report += "\n没有符合模式的普通文件；模式写错时会得到这个结果，建议先不带 include 跑一次。"
            return report
        if not do_apply:
            report += "\n确认无误后带 apply=true 重新调用才会落盘。"
            return report
        result, error = _extract(src, plan["selected"], do_overwrite)
        if error:
            return report + "\n[错误] " + error
        report += ("\n\n执行完成：写入 %d 个，跳过已存在 %d 个，失败 %d 个"
                   % (result["written"], result["skipped"], len(result["failed"])))
        for line in result["failed"][:10]:
            report += "\n  - 失败：" + line
        return report
    except Exception as exc:                                   # noqa: BLE001
        return "[错误] 安全解包失败：%s: %s" % (type(exc).__name__, exc)
