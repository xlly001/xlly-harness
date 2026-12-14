"""工作区 + 会话两级 API。"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import os
import json
import sqlite3
from datetime import datetime
from .. import config
from ..i18n import t as _ti18n
from ..storage import sqlite_conn
from ..state import STATE
from ..storage import sessions


def _str_name(v, strip=True):
    """把请求里的 name 字段规范成字符串。非字符串返回 None，调用方据此回 400。

    背景：/v1/sessions 的会话条目是 {name, msgs} 对象，前端一度把整个对象
    当 name 传回来，payload["name"] 成了 dict，这里的 .strip() 抛
    AttributeError 把请求打成 500（线上日志见 18 次）。
    """
    if v is None:
        return ""
    if not isinstance(v, str):
        return None
    return v.strip() if strip else v


def _ws_path():
    return os.path.join(config.ROOT_DIR, "workspaces.json")


def _load():
    if not os.path.exists(_ws_path()):
        return {"workspaces": {}}
    try:
        with open(_ws_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"workspaces": {}}


def _save(d):
    """原子写 workspaces.json，返回 (ok, why)。

    [2026-10-14 修·审计发现] 原来 `open(...,"w")` 直写且异常只记审计，调用方
    一律 `return {"ok": True}` —— 盘满/只读时"工作区已建/已改"是假的（重启即消失）。
    改用 utils.io.save_json（tmp+flush+fsync+replace），失败如实上报。
    """
    from ..utils.io import save_json
    return save_json(_ws_path(), d)


def _remember(name):
    """把「上次打开的工作区」落盘。

    `STATE` 是内存态，进程重启就没了；`workspaces.json` 的 `last` 才是跨会话
    的真相。切换/新建/删除/重命名之后都要调一次，否则下次启动会回到旧工作区。
    """
    d = _load()
    if d.get("last") == name:
        return
    d["last"] = name
    _save(d)


def _ensure(ws, cwd=None):
    d = _load()
    if ws not in d["workspaces"]:
        d["workspaces"][ws] = {
            "cwd": cwd or config.HOME,
            "created": datetime.now().isoformat(),
        }
        ok, why = _save(d)
        if not ok:
            return (False, why)
    # 也确保磁盘目录在
    sessions._ensure_ws(ws)
    return (True, "")


def _ws_scopes(ws):
    """工作区记忆在存储里的 scope 形态：新格式 `workspace:<名字>` + 历史遗留的裸名字。

    [2026-10-05 fix] 本文件的计数/查看/清空三处原来都只按**裸工作区名**查，
    而 `remember(layer="workspace")` 写进去的是 `workspace:<名字>` —— 于是：
      · 工作区列表的「记忆 N 条」恒为 0（实测真实库里 workspace:default 有 38 条，
        一条都数不到）；
      · 工作区记忆面板恒为空（同一份数据，看得见列表却看不见内容）；
      · 「清空记忆」删 0 行却返回 ok:true —— 一个骗人的按钮。
    原则：**读必须与写同口径**；裸名字保留是为了兼容老数据，与
    `memory/layers.legacy_scopes()` 是同一个思路。
    """
    w = str(ws or "default")
    return ["workspace:" + w, w]


def _mem_count(ws):
    try:
        with sqlite_conn.lock():
            conn = sqlite_conn.get(config.MEM_DB)
            cur = conn.execute(
                "SELECT COUNT(*) FROM memories WHERE scope IN (?,?)", _ws_scopes(ws))
            n = cur.fetchone()[0]
        return n
    except Exception:
        return 0


# ── 工作区 ────────────────────────────────────
def preview_file(payload):
    """只读预览工作区内的文本文件（DSH 右侧文件预览用）。

    边界：只允许 cwd 内的相对路径（拒绝绝对路径 / `..` 越界）；
    分块：默认读 200KB 上限（limit 可调，最大 512KB），offset 从指定字节继续读，
    便于前端「载入更多」看大文件；二进制（前 4KB 含 NUL）拒绝。
    """
    import os as _os
    from .. import config as _cfg
    raw = str((payload or {}).get("path") or "").strip()
    if not raw:
        return {"error": _ti18n("workspace.err.path_required")}
    if raw.startswith(("-", "/", "\\")) or (len(raw) > 1 and raw[1] == ":"):
        return {"error": _ti18n("workspace.err.relative_path_required")}
    base = str(STATE.get("cwd") or _cfg.HOME or _os.getcwd())
    norm = _os.path.normpath(raw)
    if norm == ".." or norm.startswith(".." + _os.sep) or norm.startswith("../"):
        return {"error": _ti18n("api.err.path_outside", path=raw)}
    full = _os.path.abspath(_os.path.join(base, norm))
    try:
        if _os.path.commonpath([_os.path.abspath(base), full]) != _os.path.abspath(base):
            return {"error": _ti18n("api.err.path_outside", path=raw)}
    except ValueError:
        return {"error": _ti18n("api.err.path_outside", path=raw)}
    if not _os.path.isfile(full):
        return {"error": _ti18n("api.err.file_not_found", path=raw)}
    try:
        size = _os.path.getsize(full)
    except OSError as e:
        return {"error": _ti18n("api.err.stat_failed", err=e)}

    try:
        try:
            offset = max(0, int((payload or {}).get("offset") or 0))
        except (TypeError, ValueError):
            offset = 0
        try:
            limit = int((payload or {}).get("limit") or 200 * 1024)
        except (TypeError, ValueError):
            limit = 200 * 1024
        limit = max(1, min(512 * 1024, limit))
        if offset >= size and size > 0:
            return {"error": _ti18n("workspace.err.offset_exceeds", offset=offset, size=size)}
        with open(full, "rb") as f:
            if offset:
                f.seek(offset)
            data = f.read(limit)
    except OSError as e:
        return {"error": _ti18n("api.err.read_failed", err=e)}

    # 二进制识别只看首块：前 4KB 含 NUL 就别当文本预览
    if offset == 0 and b"\x00" in data[:4096]:
        return {"error": _ti18n("workspace.err.binary_preview", size=size)}
    text = data.decode("utf-8", errors="replace")
    truncated = (offset + len(data)) < size
    return {"path": norm.replace(_os.sep, "/"), "size": size,
            "offset": offset, "limit": limit, "read": len(data),
            "text": text, "truncated": truncated,
            "next_offset": offset + len(data) if truncated else None}


_IMG_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
    ".svg": "image/svg+xml", ".ico": "image/x-icon",
}


def read_raw(payload):
    """只读返回工作区内图片字节（WebUI 文件 tab 图片预览用）。"""
    import os as _os
    from .. import config as _cfg
    raw = str((payload or {}).get("path") or "").strip()
    if not raw:
        return {"error": _ti18n("workspace.err.path_required")}, 400
    if raw.startswith(("-", "/", "\\")) or (len(raw) > 1 and raw[1] == ":"):
        return {"error": _ti18n("workspace.err.relative_path_required")}, 400
    base = str(STATE.get("cwd") or _cfg.HOME or _os.getcwd())
    norm = _os.path.normpath(raw)
    if norm == ".." or norm.startswith(".." + _os.sep) or norm.startswith("../"):
        return {"error": _ti18n("api.err.path_outside", path=raw)}, 400
    full = _os.path.abspath(_os.path.join(base, norm))
    try:
        if _os.path.commonpath([_os.path.abspath(base), full]) != _os.path.abspath(base):
            return {"error": _ti18n("api.err.path_outside", path=raw)}, 400
    except ValueError:
        return {"error": _ti18n("api.err.path_outside", path=raw)}, 400
    ext = _os.path.splitext(full)[1].lower()
    ctype = _IMG_TYPES.get(ext)
    if not ctype:
        return {"error": _ti18n("workspace.err.image_type",
                       ext=(ext or _ti18n("workspace.err.no_ext")))}, 415
    if not _os.path.isfile(full):
        return {"error": _ti18n("api.err.file_not_found", path=raw)}, 404
    try:
        size = _os.path.getsize(full)
    except OSError as e:
        return {"error": _ti18n("api.err.stat_failed", err=e)}, 500
    if size > 5 * 1024 * 1024:
        return {"error": _ti18n("workspace.err.image_too_large", size=size)}, 413
    try:
        with open(full, "rb") as f:
            data = f.read()
    except OSError as e:
        return {"error": _ti18n("api.err.read_failed", err=e)}, 500
    return data, ctype


def list_files(payload):
    """只读列出工作区内某个目录（WebUI 右栏「文件」用）。

    边界与 preview_file 一致：只允许 cwd 内相对路径、拒绝 `..`/绝对路径；
    跳过隐藏文件与常见噪音目录；返回 dirs-first 排序、最多 300 条。
    """
    import os as _os
    from .. import config as _cfg
    raw = str((payload or {}).get("path") or "").strip()
    base = str(STATE.get("cwd") or _cfg.HOME or _os.getcwd())
    norm = ""
    if raw and raw not in (".", "./"):
        if raw.startswith(("-", "/", "\\")) or (len(raw) > 1 and raw[1] == ":"):
            return {"error": _ti18n("workspace.err.relative_path_required")}, 400
        norm = _os.path.normpath(raw)
        if norm == ".." or norm.startswith(".." + _os.sep) or norm.startswith("../"):
            return {"error": _ti18n("api.err.path_outside", path=raw)}, 400
    full = _os.path.abspath(_os.path.join(base, norm)) if norm else _os.path.abspath(base)
    try:
        if _os.path.commonpath([_os.path.abspath(base), full]) != _os.path.abspath(base):
            return {"error": _ti18n("api.err.path_outside", path=raw)}, 400
    except ValueError:
        return {"error": _ti18n("api.err.path_outside", path=raw)}, 400
    if not _os.path.isdir(full):
        return {"error": _ti18n("api.err.not_a_dir", path=(norm or "."))}, 400
    skip = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "dist_win"}
    items = []
    try:
        for name in sorted(_os.listdir(full)):
            if name.startswith("."):
                continue
            f = _os.path.join(full, name)
            try:
                st = _os.stat(f)
            except OSError:
                continue
            is_dir = _os.path.isdir(f)
            if is_dir and name in skip:
                continue
            rel = _os.path.normpath(_os.path.join(norm, name)).replace(_os.sep, "/")
            items.append({"name": name, "path": rel, "dir": is_dir,
                          "size": 0 if is_dir else int(st.st_size),
                          "mtime": int(st.st_mtime)})
    except OSError as e:
        return {"error": _ti18n("api.err.read_dir_failed", err=e)}, 500
    items.sort(key=lambda x: (0 if x["dir"] else 1, x["name"].lower()))
    items = items[:300]
    parent = None
    if norm:
        parent = _os.path.dirname(norm).replace(_os.sep, "/") or ""
    return {"path": norm.replace(_os.sep, "/"), "parent": parent,
            "base": _os.path.abspath(base), "items": items,
            "total": len(items)}


def list_all():
    _ensure("default")
    d = _load()
    out = []
    for ws, meta in d["workspaces"].items():
        sessions_list = sessions.list_sessions(ws)
        cur_sn = sessions.get_current_session(ws)
        # 统计当前会话的消息数和 token
        # [2026-10-05 性能修复] 原来这里是"把当前会话历史整份读进来"统计条数与 token ——
        # 与第 21 轮修的会话列表同一模式（当时漏了这处）。改走带 (mtime, size) 失效的
        # history_stats 缓存，语义完全一致。
        _st = sessions.history_stats(ws, cur_sn)
        msgs = _st["msgs"]
        tokens = _st["tokens"]
        out.append({
            "name": ws,
            "cwd": meta.get("cwd", config.HOME),
            "sessions": sessions_list,
            # [2026-10-04] 会话名 + 最后更新时间/大小。侧栏会话行要显示
            # 「5 分钟前」才能一眼看出上次干到哪。
            # `sessions`（纯名字列表）保留不动，避免影响已有调用方。
            "sessions_meta": sessions.list_sessions_meta(ws),
            "session_count": len(sessions_list),
            "current_session": cur_sn,
            "msgs": msgs,
            "tokens": tokens,
            "memories": _mem_count(ws),
            "created": meta.get("created", ""),
        })
    out.sort(key=lambda x: x["name"])
    return {
        "current_workspace": STATE.get("workspace", "default"),
        "current_session": STATE.get("session", "main"),
        "cwd": STATE.get("cwd", config.HOME),
        "workspaces": out,
    }


def create(payload):
    name = _str_name(payload.get("name"))
    if name is None:
        return {"error": _ti18n("api.err.must_be_str", field="name")}, 400
    if not name:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    # [2026-10-14 修·审计发现] cwd 传非字符串时 .strip() 抛 AttributeError -> 断连接。
    cwd = _str_name(payload.get("cwd")) or config.HOME
    cwd = os.path.expanduser(cwd)
    if not os.path.isdir(cwd):
        try:
            os.makedirs(cwd, exist_ok=True)
        except Exception as e:
            return {"error": _ti18n("api.err.dir_create_failed", err=e)}, 400
    ok, why = _ensure(name, cwd)
    if not ok:
        return {"error": _ti18n("workspace.err.not_saved", why=why)}, 500
    # 建一个主会话
    sessions.create_session(name, "main")
    STATE["workspace"] = name
    STATE["session"] = "main"
    STATE["cwd"] = cwd
    _remember(name)
    return {"ok": True, "workspace": name, "session": "main", "cwd": cwd}


def switch_ws(payload):
    name = _str_name(payload.get("name"))
    if name is None:
        return {"error": _ti18n("api.err.must_be_str", field="name")}, 400
    if not name:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    _ensure(name)
    d = _load()
    cwd = (d["workspaces"].get(name) or {}).get("cwd", config.HOME)
    if not os.path.isdir(cwd):
        cwd = config.HOME
    sessions_list = sessions.list_sessions(name)
    cur_sn = sessions.get_current_session(name)
    if cur_sn not in sessions_list:
        if not sessions_list:
            sessions.create_session(name, "main")
            sessions_list = ["main"]
            cur_sn = "main"
        else:
            cur_sn = sessions_list[0]
            sessions.set_current_session(name, cur_sn)
    STATE["workspace"] = name
    STATE["session"] = cur_sn
    STATE["cwd"] = cwd
    _remember(name)
    return {"ok": True, "workspace": name, "session": cur_sn, "cwd": cwd}


def delete_ws(payload):
    name = _str_name(payload.get("name"))
    if name is None:
        return {"error": _ti18n("api.err.must_be_str", field="name")}, 400
    if not name:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    if name == "default":
        return {"error": _ti18n("workspace.err.cannot_delete_default")}, 400
    if name == STATE.get("workspace"):
        return {"error": _ti18n("workspace.err.cannot_delete_current")}, 400
    sessions.delete_workspace(name)
    d = _load()
    d["workspaces"].pop(name, None)
    ok, why = _save(d)
    if not ok:
        return {"error": _ti18n("workspace.err.change_not_saved", why=why)}, 500
    # 删掉的可能正是 last：以当前仍在用的工作区为准重新记一次
    _remember(STATE.get("workspace") or "default")
    return {"ok": True}


def purge_empty(payload):
    """删掉所有「空」工作区，返回删了谁、留了谁。

    空 = 一个真会话都没有，且没有任何记忆（scope 为 `workspace:<name>` 或裸名）。
    `default` 与当前工作区永不删：前者被 list_workspaces() 保活，后者正被这轮
    对话用着，删了 STATE 就会指向不存在的目录。

    payload: ``{"dry_run": True}`` 只报不删，给前端/agent 做预览。
    """
    dry = bool(payload.get("dry_run"))
    cur = STATE.get("workspace")
    removed, kept = [], []
    for it in list_all():
        name = it["name"]
        if name == "default":
            kept.append({"name": name, "why": "default"})
            continue
        if name == cur:
            kept.append({"name": name, "why": _ti18n("workspace.keep.current")})
            continue
        if it["session_count"]:
            kept.append({"name": name,
                         "why": _ti18n("workspace.keep.sessions",
                                       n=it["session_count"])})
            continue
        if it["memories"]:
            kept.append({"name": name,
                         "why": _ti18n("workspace.keep.memories",
                                       n=it["memories"])})
            continue
        if not dry:
            sessions.delete_workspace(name)
            d = _load()
            d.get("workspaces", {}).pop(name, None)
            _save(d)
        removed.append(name)
    if removed and not dry:
        # 当前工作区被排除在外，所以删掉的不会是 last；仍重记一次兜底
        _remember(cur or "default")
    return {"ok": True, "dry_run": dry, "removed": removed, "kept": kept}


def rename_ws(payload):
    old = _str_name(payload.get("old"))
    new = _str_name(payload.get("new"))
    if old is None or new is None:
        return {"error": _ti18n("workspace.err.rename_fields_must_be_str")}, 400
    if not old or not new:
        return {"error": _ti18n("workspace.err.rename_fields_required")}, 400
    if old == new:
        return {"ok": True, "name": new}
    if old == "default":
        return {"error": _ti18n("workspace.err.cannot_rename_default")}, 400
    d = _load()
    if old not in d["workspaces"]:
        return {"error": _ti18n("workspace.err.not_exist", name=old)}, 404
    if new in d["workspaces"]:
        return {"error": _ti18n("workspace.err.already_exists", name=new)}, 400
    # 移动目录
    old_dir = sessions._ws_dir(old)
    new_dir = sessions._ws_dir(new)
    if os.path.isdir(old_dir):
        try:
            os.rename(old_dir, new_dir)
        except Exception as e:
            return {"error": _ti18n("api.err.dir_move_failed", err=e)}, 500
    d["workspaces"][new] = d["workspaces"].pop(old)
    ok, why = _save(d)
    if not ok:
        return {"error": _ti18n("workspace.err.change_not_saved", why=why)}, 500
    if STATE.get("workspace") == old:
        STATE["workspace"] = new
    _remember(STATE.get("workspace") or "default")
    return {"ok": True, "name": new}


def set_cwd(payload):
    cwd = _str_name(payload.get("cwd"))
    if cwd is None:
        return {"error": _ti18n("api.err.must_be_str", field="cwd")}, 400
    if not cwd:
        return {"error": _ti18n("api.err.required", field="cwd")}, 400
    cwd = os.path.expanduser(cwd)
    if not os.path.isdir(cwd):
        try:
            os.makedirs(cwd, exist_ok=True)
        except Exception as e:
            return {"error": _ti18n("api.err.dir_create_failed", err=e)}, 400
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    d = _load()
    if ws not in d["workspaces"]:
        d["workspaces"][ws] = {"created": datetime.now().isoformat()}
    d["workspaces"][ws]["cwd"] = cwd
    ok, why = _save(d)
    if not ok:
        return {"error": _ti18n("workspace.err.change_not_saved", why=why)}, 500
    if ws == STATE.get("workspace"):
        STATE["cwd"] = cwd
    return {"ok": True, "cwd": cwd, "workspace": ws}


# ── 会话 ──────────────────────────────────────
def list_sessions_api(payload):
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    items = []
    metas = {m["name"]: m for m in sessions.list_sessions_meta(ws)}
    for sn in sessions.list_sessions(ws):
        # [2026-10-05 性能修复] 原来是 sessions.load(...) 把**每个会话的整份历史**读进来
        # 只为数条数 —— 真实数据下该接口 P50 180ms（响应体 1.1KB），而侧栏频繁刷新。
        # 改走带 (mtime, size) 失效的进程内计数缓存，语义完全一致。
        items.append({"name": sn, "msgs": sessions.count_messages(ws, sn),
                      "updated": float(metas.get(sn, {}).get("updated") or 0),
                      "title": sessions.get_session_title(ws, sn),
                      # [2026-11-03 会话搜索] 最近一句用户话，供列表按内容筛选；
                      # sessions.session_preview 按 (mtime,size) 缓存，没变不读盘。
                      "preview": sessions.session_preview(ws, sn)})
    # [2026-10-01 C方案·统一会话真相] current 不能只认文件。
    # 问的是「当前工作区」时，运行时 STATE 才是真相：回合一跑起来
    # STATE 就切到回合自己的会话，而文件 _current 是「上次在用」的
    # 持久化快照，可能落后一拍。此前一律读文件，于是有两个活跃回合的
    # 时候前端刷新拿到旧 current，界面自动切回老会话 —— 串会话。
    if ws == STATE.get("workspace", "default"):
        cur = STATE.get("session") or sessions.get_current_session(ws)
    else:
        cur = sessions.get_current_session(ws)
    return {
        "workspace": ws,
        "current": cur,
        "sessions": items,
    }


def create_session_api(payload):
    # [2026-09-29 isolation] 统一走 isolation.new_context：
    # 1) 重名自动加后缀，绝不覆盖同名旧对话的历史（旧实现直接 create，
    #    同名会将已有历史清空）；
    # 2) 空历史起步，保证新对话是全新上下文。
    from .. import isolation
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    sn = _str_name(payload.get("name"))
    if sn is None:
        return {"error": _ti18n("api.err.must_be_str", field="name")}, 400
    r = isolation.new_context(name=sn or None, workspace=ws)
    return {"ok": True, "workspace": r["workspace"], "session": r["session"]}


def switch_session_api(payload):
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    sn = _str_name(payload.get("name"))
    if sn is None:
        return {"error": _ti18n("api.err.must_be_str", field="name")}, 400
    if not sn:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    if sn not in sessions.list_sessions(ws):
        return {"error": _ti18n("workspace.err.session_missing", name=sn)}, 404
    # [2026-10-01 C方案·统一会话真相] 该工作区有回合在跑时不许切走。
    # 回合结束时会按自己的 session 落盘，若此处把「当前会话」改掉，
    # 前端就变成「人在新屋、历史写进旧屋」。前端已拦一道，这里再兜一层：
    # 多端同开、脚本直接打 API 的场景前端管不到。
    # 切到正在跑的那个会话本身是允许的（页面刷新接回活跃回合就要走这条）。
    try:
        from . import turns as _turns
        for _t in _turns.list_active():
            if (_t.get("workspace") == ws and _t.get("session")
                    and _t.get("session") != sn):
                return {"error": _ti18n(
                    "workspace.err.session_busy", name=_t.get('session'))}, 409
    except Exception as _e:
        _qnote(_e, "server/routes_workspaces.py:304")
        # [2026-10-11] 这道闸门失败时保守拒绝，别静默放行：
        # 它的存在意义就是防「人在新屋、历史写进旧屋」，
        # 放行带来的数据错乱代价远大于拒绝带来的不便。
        return {"error": _ti18n("workspace.err.turn_state_unknown"),
                "detail": str(_e)}, 503
    sessions.set_current_session(ws, sn)
    if ws == STATE.get("workspace"):
        STATE["session"] = sn
    return {"ok": True, "workspace": ws, "session": sn}


def delete_session_api(payload):
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    sn = _str_name(payload.get("name"), strip=False)
    if sn is None:
        return {"error": _ti18n("api.err.must_be_str", field="name")}, 400
    if not sn:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    if len(sessions.list_sessions(ws)) <= 1:
        return {"error": _ti18n("workspace.err.keep_one_session")}, 400
    ok = sessions.delete_session(ws, sn)
    if ok and sn == sessions.get_current_session(ws):
        rest = sessions.list_sessions(ws)
        if rest:
            # [2026-10-01 fix] 原实现取 rest[0]，而 list_sessions 是
            # 文件名字典序（= 最早创建的那个）。于是「删掉当前对话」
            # 会把用户扔进几小时前的老对话里，像丢了当前进度。
            # 改为回退到最近修改过的会话，符合「回到上次在用」的直觉。
            def _recent(n):
                try:
                    return os.path.getmtime(sessions._path(ws, n))
                except Exception:
                    return 0.0
            rest.sort(key=_recent, reverse=True)
            sessions.set_current_session(ws, rest[0])
            if ws == STATE.get("workspace"):
                STATE["session"] = rest[0]
    return {"ok": ok}


def rename_session_api(payload):
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    old = _str_name(payload.get("old"))
    new = _str_name(payload.get("new"))
    if old is None or new is None:
        return {"error": _ti18n("workspace.err.rename_fields_must_be_str")}, 400
    if not old or not new:
        return {"error": _ti18n("workspace.err.rename_fields_required")}, 400
    ok = sessions.rename_session(ws, old, new)
    return {"ok": ok}


# ── 记忆 ──────────────────────────────────────
def memory_view(payload):
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    scopes = _ws_scopes(ws)
    try:
        with sqlite_conn.lock():
            conn = sqlite_conn.get(config.MEM_DB)
            cur = conn.execute(
                "SELECT scope, key, value FROM memories WHERE scope IN (?,?) "
                "ORDER BY id DESC LIMIT 200", scopes)
            rows = cur.fetchall()
    except Exception:
        rows = []
    return {"workspace": ws,
            # scope 一并带出去：前端能标出哪条是老格式（裸工作区名）存下的
            "scopes": scopes,
            "memories": [{"key": k, "value": v, "scope": sc} for sc, k, v in rows]}


def memory_clear(payload):
    """清空某工作区的记忆，返回**实际删掉的行数**。

    [2026-10-05 fix] 原来只按裸工作区名删、且无条件 `{"ok": True}` —— 实测
    workspace:default 有 38 条时它删掉 0 条还报成功。现在按 _ws_scopes 同口径删，
    并把行数如实带出去（0 条时前端能说「本来就没有」而不是「已清空」）。
    """
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    try:
        with sqlite_conn.lock():
            conn = sqlite_conn.get(config.MEM_DB)
            cur = conn.execute("DELETE FROM memories WHERE scope IN (?,?)", _ws_scopes(ws))
            n = cur.rowcount
            conn.commit()
        return {"ok": True, "deleted": int(n or 0), "workspace": ws}
    except Exception as e:
        return {"error": str(e)}, 500


def memory_forget(payload):
    """忘掉某工作区里的一条记忆（按 key），返回实际删掉的行数。

    [2026-10-05 新增] 工作区记忆此前只能整体清空，没法删单条。它的存储就是
    memories 表里的工作区层 scope，所以这里直接按 key + _ws_scopes 删；
    与 `forget` 工具（走 memory/layers）保持同一套 scope 口径。
    key 为空返回 400；删不到时返回 deleted:0 而不是假装成功。
    """
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    key = payload.get("key")
    if key is None or str(key).strip() == "":
        return {"error": _ti18n("api.err.required", field="key")}, 400
    key = str(key)
    try:
        with sqlite_conn.lock():
            conn = sqlite_conn.get(config.MEM_DB)
            cur = conn.execute("DELETE FROM memories WHERE key=? AND scope IN (?,?)",
                               [key] + _ws_scopes(ws))
            n = cur.rowcount
            conn.commit()
        return {"ok": True, "deleted": int(n or 0), "key": key, "workspace": ws}
    except Exception as e:
        return {"error": str(e)}, 500


# ── 浏览目录 ──────────────────────────────────
def browse(payload):
    # [2026-10-14 修·审计发现] path 传非字符串时 .strip() 抛 AttributeError -> 断连接。
    p = _str_name(payload.get("path")) or config.HOME
    p = os.path.expanduser(p)
    if not os.path.isdir(p):
        return {"error": _ti18n("api.err.not_a_dir", path=p)}, 400
    try:
        items = []
        for name in sorted(os.listdir(p)):
            if name.startswith("."):
                continue
            full = os.path.join(p, name)
            if os.path.isdir(full):
                items.append({"name": name, "path": full})
        return {
            "path": p,
            "parent": os.path.dirname(p) if p != "/" else None,
            "items": items[:100],
        }
    except Exception as e:
        return {"error": str(e)}, 500


def history_size(payload):
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    sn = payload.get("session") or sessions.get_current_session(ws)
    h = sessions.load(workspace=ws, session=sn) or []
    msgs = len(h)
    chars = 0
    for m in h:
        if not isinstance(m, dict):
            continue
        c = m.get("content", "")
        if isinstance(c, str):
            chars += len(c)
        elif isinstance(c, list):
            for b in c:
                if isinstance(b, dict):
                    chars += len(str(b.get("text", "")))
    return {"workspace": ws, "session": sn,
            "messages": msgs, "chars": chars}
