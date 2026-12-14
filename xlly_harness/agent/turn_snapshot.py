# -*- coding: utf-8 -*-
"""每轮文件快照与回滚（针对**用户代码**，不是自升级）。

[2026-10-05 新增 · P1] 为什么要有它
==================================
项目原本只有两条备份路径：

    tools/self_upgrade.py   BACKUP_DIR   自升级前的整包备份
    tools/self_repair_mode.py BACKUP_DIR 自修复前的备份

两者都只服务"agent 改自己"。而 agent 日常改的是**用户的代码** ——
那部分**没有任何回滚点**。于是：

    agent 改坏了用户的 3 个文件 -> 用户只能自己从 git/编辑器历史里找回来，
    没有 git 的项目直接没法恢复。

`health.py` 的体检里也有这条："备份目录下没有任何备份（回滚点缺失）"。

本模块补上：**每轮对话里，凡是可能被写工具改动的文件，执行前先留一份原件。**

设计要点
--------
1. **挂在 execute_tools 之前**（agent/loop.py）。一旦工具跑起来就晚了。
2. **只快照"将要被写"的文件**（从工具参数里抽路径），不整包复制 —— 快且省。
3. **按轮次分目录**，便于"撤销这一轮"而不是"撤销全部"。
4. **存在性也记录**：文件原本不存在（新建）时，回滚 = 删除它。
5. **零第三方依赖**，失败一律静默降级（快照坏了不能拖垮对话）。
6. **有上限**：单文件大小、单轮文件数、保留轮数，超了就跳过/裁剪。

用法
----
    from ..agent import turn_snapshot as TS
    TS.snapshot_turn(tool_calls, turn_id="T-123")      # 执行工具前
    TS.restore_turn("T-123")                            # 回滚该轮
    TS.last_snapshot()                                  # 最近一轮的清单
"""
from __future__ import annotations

import json
import os
import shutil
import time
from ..quiet import note as _qnote

# ── 限制 ────────────────────────────────────────────────────
MAX_FILE_BYTES = 8 * 1024 * 1024      # 单文件上限 8MB（超过不备份，记 skipped）
MAX_FILES_PER_TURN = 400              # 单轮最多备份文件数
KEEP_TURNS = 40                       # 保留最近多少轮
SNAP_ROOT_NAME = "turn_snapshots"

# 这些工具会写文件。新增写工具时要加进来。
WRITE_TOOLS = {
    "write_file", "create_file", "edit_file", "apply_patch", "patch_file",
    "multi_edit", "insert_text", "append_file", "replace_in_file",
    "file_write", "save_file", "write", "edit",
}
# 候选参数字段名（不同工具命名不一，全试一遍）
PATH_KEYS = ("path", "file", "filepath", "filename", "target", "target_file",
             "file_path", "abs_path", "src", "dst")


# ── 路径 ────────────────────────────────────────────────────
def _data_root() -> str:
    try:
        from .. import config
        return getattr(config, "ROOT_DIR", "") or os.path.expanduser(
            "~/.xlly_harness")
    except Exception:
        return os.path.expanduser("~/.xlly_harness")


def snapshot_root() -> str:
    return os.path.join(_data_root(), SNAP_ROOT_NAME)


def _workspace() -> str:
    """当前工作区（快照只允许落在这里面，防越界）。"""
    for getter in ("get_cwd",):
        try:
            # [2026-10-25 回合隔离] 快照边界跟本回合走；未绑定时回落 STATE。
            from .. import turn_context as _tctx
            c = _tctx.get("cwd")
            if c:
                return os.path.abspath(c)
        except Exception as _e:
            _qnote(_e, "agent/turn_snapshot.py:83")
    return os.path.abspath(os.getcwd())


def _safe_target(p: str, ws: str):
    """把参数里的路径规范化，并确认它落在工作区内。

    返回绝对路径；超出工作区/解析失败返回 None（不备份，防越权读盘）。
    """
    if not p or not isinstance(p, str):
        return None
    p = p.strip().strip('"').strip("'")
    if not p or p.startswith("-"):
        return None
    try:
        ap = os.path.abspath(os.path.join(ws, p))
    except Exception:
        return None
    try:
        if os.path.commonpath([ws, ap]) != ws:
            return None
    except Exception:
        # Windows 跨盘会抛 -> 视为越界
        return None
    return ap


# ── 从工具调用里抽文件路径 ──────────────────────────────────
def extract_paths(tool_calls) -> list:
    """从 OpenAI 风格的 tool_calls 里抽出"可能被写"的文件绝对路径。

    兼容两种入参：
      · [{"function": {"name":..,"arguments": json字符串}}]
      · [{"name":.., "args": {...}}]
    """
    ws = _workspace()
    out = []
    seen = set()
    for tc in tool_calls or []:
        try:
            if isinstance(tc, dict) and "function" in tc:
                name = (tc.get("function") or {}).get("name") or ""
                raw = (tc.get("function") or {}).get("arguments") or "{}"
                try:
                    args = json.loads(raw) if isinstance(raw, str) else (raw or {})
                except Exception:
                    args = {}
            else:
                name = tc.get("name") or ""
                args = tc.get("args") or tc.get("arguments") or {}
        except Exception:
            continue
        if not isinstance(args, dict):
            continue
        low = str(name).lower()
        # 写工具：所有候选字段都试
        if low in WRITE_TOOLS or any(k in low for k in
                                     ("write", "edit", "patch", "create", "save")):
            for k in PATH_KEYS:
                for cand in _as_list(args.get(k)):
                    ap = _safe_target(cand, ws)
                    if ap and ap not in seen:
                        seen.add(ap)
                        out.append(ap)
        # 通用兜底：某些工具的 files 是列表
        for cand in _as_list(args.get("files")):
            if isinstance(cand, dict):
                cand = cand.get("path") or cand.get("file")
            ap = _safe_target(cand, ws) if isinstance(cand, str) else None
            if ap and ap not in seen:
                seen.add(ap)
                out.append(ap)
    return out


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v]


# ── 快照 ────────────────────────────────────────────────────
def _manifest_path(turn_dir: str) -> str:
    return os.path.join(turn_dir, "MANIFEST.json")


def snapshot_turn(tool_calls, turn_id: str = "", label: str = "") -> dict:
    """把本轮可能被写的文件留一份原件。返回统计（失败也返回，不抛）。

    返回：{"turn": .., "dir": .., "saved": n, "created": n,
           "skipped": [(path, 原因)], "files": n}
    """
    res = {"turn": turn_id, "dir": "", "saved": 0, "created": 0,
           "skipped": [], "files": 0, "ok": False}
    try:
        paths = extract_paths(tool_calls)
        res["files"] = len(paths)
        if not paths:
            res["ok"] = True
            return res
        if not turn_id:
            turn_id = "t-%d" % int(time.time() * 1000)
            res["turn"] = turn_id
        turn_dir = os.path.join(snapshot_root(), turn_id)
        os.makedirs(os.path.join(turn_dir, "files"), exist_ok=True)
        res["dir"] = turn_dir

        entries = []
        # 同一轮里重复调用同一文件时，只留**第一次**看到的原件
        already = set()
        had_manifest = os.path.isfile(_manifest_path(turn_dir))
        if had_manifest:
            try:
                old = json.load(open(_manifest_path(turn_dir), encoding="utf-8"))
                already = {e["orig"] for e in old.get("entries", [])}
            except Exception as _e:
                _qnote(_e, "agent/turn_snapshot.py:201")

        for i, ap in enumerate(paths[:MAX_FILES_PER_TURN]):
            if ap in already:
                continue
            try:
                if os.path.isdir(ap):
                    res["skipped"].append((ap, "是目录"))
                    continue
                if os.path.exists(ap):
                    sz = os.path.getsize(ap)
                    if sz > MAX_FILE_BYTES:
                        res["skipped"].append(
                            (ap, "超过 %dMB" % (MAX_FILE_BYTES // 1048576)))
                        continue
                    bak = os.path.join(turn_dir, "files",
                                       "%03d_%s" % (i, os.path.basename(ap)))
                    shutil.copy2(ap, bak)
                    entries.append({"orig": ap, "backup": bak, "existed": True,
                                    "size": sz})
                    res["saved"] += 1
                else:
                    # 原本不存在：回滚 = 删掉它
                    entries.append({"orig": ap, "backup": "", "existed": False,
                                    "size": 0})
                    res["created"] += 1
            except OSError as e:
                res["skipped"].append((ap, "读不到: %s" % e))

        if entries:
            man = {"turn": turn_id, "label": label,
                   "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "workspace": _workspace(),
                   "entries": entries}
            # 合并已有
            if had_manifest:
                try:
                    old = json.load(open(_manifest_path(turn_dir),
                                         encoding="utf-8"))
                    man["entries"] = old.get("entries", []) + entries
                except Exception as _e:
                    _qnote(_e, "agent/turn_snapshot.py:242")
            # [2026-10-18 修·非原子写] 清单写坏 = 回滚时找不到原件映射。
            from ..utils.io import save_json
            _ok, _why = save_json(_manifest_path(turn_dir), man, backup=False)
            if not _ok:
                _qnote(RuntimeError("写清单失败：%s" % _why), "agent/turn_snapshot:manifest")
        elif not had_manifest:
            # 没留任何东西、而且本轮是**新**目录 -> 清掉空目录。
            # [2026-10-05 修] 原来无条件 rmtree：同一轮第二次调用时
            # entries 为空（去重了），于是把第一次的备份与清单**一起删掉**，
            # 回滚就再也拿不到最初的原件了。
            try:
                shutil.rmtree(turn_dir)
            except OSError:
                pass
            res["dir"] = ""
        res["ok"] = True
    except Exception as e:                       # 绝不拖垮对话
        res["skipped"].append(("", "内部错误: %s" % e))
    _prune()
    return res


# ── 回滚 ────────────────────────────────────────────────────
def list_snapshots() -> list:
    """按时间倒序列出所有快照轮次。"""
    root = snapshot_root()
    out = []
    if not os.path.isdir(root):
        return out
    for name in os.listdir(root):
        d = os.path.join(root, name)
        mp = _manifest_path(d)
        if not os.path.isfile(mp):
            continue
        try:
            man = json.load(open(mp, encoding="utf-8"))
        except Exception:
            continue
        out.append({"turn": name, "dir": d,
                    "time": man.get("time", ""),
                    "label": man.get("label", ""),
                    "n": len(man.get("entries", []))})
    out.sort(key=lambda x: x.get("time", ""), reverse=True)
    return out


def last_snapshot() -> dict:
    s = list_snapshots()
    return s[0] if s else {}


def restore_turn(turn_id: str, dry_run: bool = False) -> dict:
    """把某一轮改动的文件恢复到该轮**开始前**的状态。

    返回 {"restored": n, "deleted": n, "missing": [...], "errors": [...],
          "dry_run": bool}
    """
    out = {"restored": 0, "deleted": 0, "missing": [], "errors": [],
           "dry_run": dry_run, "turn": turn_id}
    d = os.path.join(snapshot_root(), turn_id)
    mp = _manifest_path(d)
    if not os.path.isfile(mp):
        out["errors"].append("找不到快照：%s" % turn_id)
        return out
    try:
        man = json.load(open(mp, encoding="utf-8"))
    except Exception as e:
        out["errors"].append("清单读失败: %s" % e)
        return out

    for e in man.get("entries", []):
        orig = e.get("orig")
        if not orig:
            continue
        try:
            if e.get("existed"):
                bak = e.get("backup")
                if not bak or not os.path.isfile(bak):
                    out["missing"].append(orig)
                    continue
                if dry_run:
                    out["restored"] += 1
                    continue
                os.makedirs(os.path.dirname(orig), exist_ok=True)
                shutil.copy2(bak, orig)
                out["restored"] += 1
            else:
                # 本轮新建的 -> 回滚即删除
                if dry_run:
                    out["deleted"] += 1
                    continue
                if os.path.exists(orig):
                    os.remove(orig)
                    out["deleted"] += 1
        except OSError as ex:
            out["errors"].append("%s: %s" % (orig, ex))
    return out


# ── 单文件回滚（/diff 的「拒绝这个文件」）──────────────────────
def _norm_path(p) -> str:
    try:
        return os.path.normcase(os.path.abspath(str(p)))
    except (TypeError, ValueError, OSError):
        return ""


def latest_with_file(orig: str) -> str:
    """最近一轮**清单里含这个文件**的快照 turn id；没有返回 ""。

    `/diff` 的逐文件拒绝要用它：先找到该文件最后一次被 agent 改动前的原件，
    再只恢复这一个文件（不碰同一轮里的其它文件）。
    """
    want = _norm_path(orig)
    if not want:
        return ""
    for s in list_snapshots():
        mp = _manifest_path(s["dir"])
        try:
            man = json.load(open(mp, encoding="utf-8"))
        except Exception:
            continue
        for e in man.get("entries", []):
            if _norm_path(e.get("orig")) == want:
                return str(s.get("turn") or "")
    return ""


def restore_file(turn_id: str, orig: str, dry_run: bool = False) -> dict:
    """只把某一轮快照里的**单个文件**恢复到该轮开始前的状态。

    返回结构对齐 `restore_turn`：`{"restored", "deleted", "missing",
    "errors", "dry_run", "turn", "path"}`。没找到这个文件的条目时返回 errors，
    **不猜、不写**（调用方据此明确告诉用户「该轮快照里没有这个文件」）。
    """
    out = {"restored": 0, "deleted": 0, "missing": [], "errors": [],
           "dry_run": dry_run, "turn": turn_id, "path": orig}
    want = _norm_path(orig)
    d = os.path.join(snapshot_root(), str(turn_id or ""))
    mp = _manifest_path(d)
    if not os.path.isfile(mp):
        out["errors"].append("找不到快照：%s" % turn_id)
        return out
    try:
        man = json.load(open(mp, encoding="utf-8"))
    except Exception as e:
        out["errors"].append("清单读失败: %s" % e)
        return out
    hit = None
    for e in man.get("entries", []):
        if _norm_path(e.get("orig")) == want and want:
            hit = e
            break
    if hit is None:
        out["errors"].append("该轮快照里没有这个文件：%s" % orig)
        return out
    orig_abs = hit.get("orig") or orig
    try:
        if hit.get("existed"):
            bak = hit.get("backup")
            if not bak or not os.path.isfile(bak):
                out["missing"].append(orig_abs)
                return out
            if dry_run:
                out["restored"] = 1
                return out
            os.makedirs(os.path.dirname(orig_abs), exist_ok=True)
            shutil.copy2(bak, orig_abs)
            out["restored"] = 1
        else:
            # 本轮新建的 -> 拒绝 = 删掉它
            if dry_run:
                out["deleted"] = 1 if os.path.exists(orig_abs) else 0
                return out
            if os.path.exists(orig_abs):
                os.remove(orig_abs)
                out["deleted"] = 1
    except OSError as ex:
        out["errors"].append("%s: %s" % (orig_abs, ex))
    return out


# ── 清理 ────────────────────────────────────────────────────
def _prune():
    """只保留最近 KEEP_TURNS 轮，避免无限增长。"""
    try:
        snaps = list_snapshots()
        if len(snaps) <= KEEP_TURNS:
            return
        for s in snaps[KEEP_TURNS:]:
            shutil.rmtree(s["dir"], ignore_errors=True)
    except Exception as _e:
        _qnote(_e, "agent/turn_snapshot.py:349")


def summarize() -> str:
    """一行摘要，给 /status 之类的地方用。"""
    snaps = list_snapshots()
    if not snaps:
        return "无快照"
    root = snapshot_root()
    n = 0
    for s in snaps:
        mp = _manifest_path(s["dir"])
        try:
            n += len(json.load(open(mp, encoding="utf-8")).get("entries", []))
        except Exception as _e:
            _qnote(_e, "agent/turn_snapshot.py:364")
    return "%d 轮 / %d 文件（%s）" % (len(snaps), n, root)
