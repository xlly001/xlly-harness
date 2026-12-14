r"""项目备份的 列出 / 创建 / 回滚 —— CLI 的 `/backups` `/backup` `/rollback`。

实现全部复用 `tools/self_upgrade` 里既有的 `_backup()` / `_rollback()` / `backup_usage()`，
这里只做三件它没做的事：**给接口用的数据结构**、**参数校验**、**护栏**。

## 为什么回滚必须带护栏
`_rollback(name)` 的语义是：删掉项目目录下**除 `.git` 之外的一切**，再把备份目录整个拷回来。
也就是说它会覆盖掉**所有未提交的改动**。CLI 里这是人手敲的一条命令（而且旁边就是 `/backup`），
但在 Web 上是一个按钮 —— 所以这里加了两道：

1. **严格校验备份名**：只接受备份目录下的**裸条目名**（拒绝 `../`、`/`、`\` 等），
   且必须真实存在（不存在回 404）。否则一个拼错的路径就能把项目删空。
2. **回滚前自动做一次安全备份**（`tag=pre-rollback`，可用 `safety_backup: false` 关掉）：
   **安全备份失败就放弃回滚** —— 不能在没有退路的情况下覆盖项目。响应里带回该备份名，
   于是"回滚"本身也是可回滚的。

回滚是异步世界里的危险动作：本接口只负责把结果如实说清楚（`restart_required`、
`safety_backup`、`project_dir`），重启由人来决定。
"""
from __future__ import annotations

import os
import subprocess
import time

from ..i18n import t as _ti18n

#: 列表带 TTL 缓存：备份条目可能上百、每个几十 MB，逐次 walk 全目录会让页面卡住
_CACHE = {"ts": 0.0, "data": None}
_TTL = 60.0


def _su():
    from ..tools import self_upgrade
    return self_upgrade


def _size_mb(path: str) -> float:
    total = 0
    try:
        if os.path.isdir(path):
            for root, _dirs, files in os.walk(path):
                for f in files:
                    try:
                        total += os.path.getsize(os.path.join(root, f))
                    except OSError:
                        pass
        else:
            total = os.path.getsize(path)
    except OSError:
        pass
    return round(total / 1048576.0, 1)


def _kind(name: str) -> str:
    n = name.lower()
    if "pre-rollback" in n:
        return _ti18n("backup.kind.pre_rollback")
    if "auto-edit" in n:
        return _ti18n("backup.kind.auto_edit")
    if "baseline" in n:
        return _ti18n("backup.kind.baseline")
    return _ti18n("backup.kind.manual")


def _git_dirty(project_dir: str):
    """项目里有多少未提交改动 —— 回滚会覆盖它们，必须让人先看见。"""
    try:
        r = subprocess.run(["git", "status", "--short"], cwd=project_dir,
                           capture_output=True, text=True, timeout=5)
        lines = [x for x in (r.stdout or "").splitlines() if x.strip()]
        return len(lines)
    except Exception:
        return None


def list_backups(force: bool = False):
    su = _su()
    now = time.time()
    if not force and _CACHE["data"] is not None and (now - _CACHE["ts"]) < _TTL:
        out = dict(_CACHE["data"])
        out["cached"] = True
        return out
    d = su.BACKUP_DIR
    entries = []
    if os.path.isdir(d):
        for name in os.listdir(d):
            p = os.path.join(d, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            entries.append({
                "name": name,
                "kind": _kind(name),
                "mtime": st.st_mtime,
                "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                "size_mb": _size_mb(p),
                "is_dir": os.path.isdir(p),
            })
    entries.sort(key=lambda e: e["mtime"], reverse=True)
    usage = su.backup_usage()
    data = {
        "dir": d,
        "project_dir": su.PROJECT_DIR,
        "entries": entries,
        "count": len(entries),
        "total_mb": round((usage.get("bytes") or 0) / 1048576.0, 1),
        # 回滚会覆盖这些改动，页面上要显眼提示
        "uncommitted": _git_dirty(su.PROJECT_DIR),
        "restart_required_after_rollback": True,
        "cached": False,
        "ttl": int(_TTL),
    }
    _CACHE["ts"] = now
    _CACHE["data"] = data
    return data


def _safe_tag(tag):
    """备份标签：只允许文件名里安全的字符，最长 40。返回 None 表示不合法。"""
    t = str(tag or "").strip()
    if not t:
        return ""
    if len(t) > 40:
        return None
    for ch in ("/", "\\", ":", "*", "?", '"', "<", ">", "|"):
        if ch in t:
            return None
    if t in (".", "..") or ".." in t:
        return None
    return t


def create_backup(payload):
    tag = _safe_tag(payload.get("tag"))
    if tag is None:
        return {"error": _ti18n("backup.err.invalid_tag")}, 400
    su = _su()
    t0 = time.time()
    name, dest = su._backup(tag)
    if not name:
        return {"error": _ti18n("backup.err.create_failed", err=dest)}, 500
    _CACHE["ts"] = 0.0
    _CACHE["data"] = None
    return {"ok": True, "name": name, "dest": dest,
            "tag": tag, "seconds": round(time.time() - t0, 1)}


def rollback(payload):
    name = str(payload.get("name") or "").strip()
    if not name:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    # 只接受裸条目名：`../foo`、`a/b`、`a\\b` 一律拒绝
    bad = (name != os.path.basename(name)) or (name in (".", "..")) or (".." in name)
    if not bad:
        for ch in ("/", "\\", ":"):
            if ch in name:
                bad = True
                break
    if bad:
        return {"error": _ti18n("backup.err.invalid_name")}, 400

    su = _su()
    listing = list_backups(force=True)
    names = [e["name"] for e in listing["entries"]]
    if name not in names:
        return {"error": _ti18n("backup.err.not_found", name=name)}, 404

    safety = None
    if payload.get("safety_backup", True) is not False:
        sname, sdest = su._backup("pre-rollback")
        if not sname:
            # 关键护栏：没有退路就不覆盖项目
            return {"error": _ti18n("backup.err.prepare_failed", err=sdest),
                    "aborted": True}, 500
        safety = sname

    ok, msg = su._rollback(name)
    _CACHE["ts"] = 0.0
    _CACHE["data"] = None
    if not ok:
        return {"error": str(msg), "safety_backup": safety, "aborted": True}, 500
    return {"ok": True, "name": name, "message": str(msg),
            "safety_backup": safety, "restart_required": True,
            "project_dir": su.PROJECT_DIR}