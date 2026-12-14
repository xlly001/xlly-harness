# -*- coding: utf-8 -*-
"""/dsh 子命令：在 CLI/TUI 里看 DSH 官方会话 / 预览 / 触发同步（2026-11-04）。

三界面对齐
----------
WebUI 的「DSH 官方会话」能力（`/api/dsh/sessions`、`/api/dsh/session`、
`/api/dsh/sync`）现在同一套数据在 CLI/TUI 里也能用：

    /dsh status                 DSH_HOME / 后端 / host / 会话数
    /dsh sessions               列出官方会话（标题/轮次/更新时间）
    /dsh preview <编号或 id>     预览某会话每轮 prompt/response
    /dsh sync [--limit N] [--all]  跑 XLLY→DSH 单向导入（需要 node + 仓库工具）

数据源与 WebUI 完全一致：`DSH_HOME/storages/workspace.json` +
`storages/session_projcache/sessions/*.json`（压缩会话也能读）。
"""
import glob
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

from ..ui import C


def _home():
    env = os.environ.get("DSH_HOME")
    if env:
        return env
    return os.path.join(os.path.expanduser("~"), ".dsh")


def _repo_root():
    """xlly-harness 仓库根（本文件在 xlly_harness/cli/ 下）。"""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _saas_dir():
    env = os.environ.get("XLLY_SAAS_DIR")
    if env and os.path.isdir(env):
        return env
    root = _repo_root()
    cand = os.path.join(os.path.dirname(root), "xlly-saas")
    return cand if os.path.isdir(cand) else ""


def _importer():
    saas = _saas_dir()
    if not saas:
        return ""
    p = os.path.join(saas, "tools", "dsh-session-import.js")
    return p if os.path.isfile(p) else ""


def _dsh_web():
    """读 dsh-web.json（WebUI 启动器写的），拿 host 端口/home。"""
    saas = _saas_dir()
    if saas:
        p = os.path.join(saas, "gateway", "public", "dsh-web.json")
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _load_workspace(home):
    p = os.path.join(home, "storages", "workspace.json")
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return {}


def _load_cache(home, sid):
    p = os.path.join(home, "storages", "session_projcache", "sessions", sid + ".json")
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return {}


def _row_val(cache, name):
    rows = ((cache.get("record") or {}).get("rows") or {})
    return (rows.get(name) or {}).get("val")


def _sessions(home):
    """[(sid, title, turns, updated_at, workspace)]，按更新时间倒序。"""
    doc = _load_workspace(home)
    out = []
    tables = ((doc.get("tables") or {}).get("workspaces") or {})
    for ws in tables.values():
        if not isinstance(ws, dict):
            continue
        ws_title = str(ws.get("title") or ws.get("path") or "")
        for sid in ws.get("sessionIds") or []:
            cache = _load_cache(home, sid)
            title = _row_val(cache, "title") or ""
            stats = _row_val(cache, "sessionStats") or {}
            turns = int(stats.get("turns") or 0) if isinstance(stats, dict) else 0
            tc = _row_val(cache, "timeContext") or {}
            updated = 0
            if isinstance(tc, dict) and tc.get("lastMessageTime"):
                updated = int(tc["lastMessageTime"])
            out.append((sid, str(title), turns, updated, ws_title))
    out.sort(key=lambda x: x[3], reverse=True)
    return out


def _fmt_time(ms):
    import time
    if not ms:
        return "-"
    diff = max(0, int(time.time() * 1000) - ms)
    if diff < 60_000:
        return "刚刚"
    if diff < 3_600_000:
        return "%d 分钟前" % (diff // 60_000)
    if diff < 86_400_000:
        return "%d 小时前" % (diff // 3_600_000)
    return "%d 天前" % (diff // 86_400_000)


def _port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.25):
            return True
    except Exception:
        return False


def _gateway(method, path, timeout=90):
    """调本机网关（默认 127.0.0.1:8780，key 取 XLLY_API_KEY 或 sk-xly-local）。"""
    base = os.environ.get("XLLY_GATEWAY", "127.0.0.1:8780")
    key = os.environ.get("XLLY_API_KEY", "sk-xly-local")
    url = "http://%s%s" % (base, path)
    req = urllib.request.Request(url, method=method,
                                 headers={"X-API-Key": key,
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


def _wait_dsh(up, timeout=90):
    """等 DSH host 到期望状态（up=True 要起来，False 要停掉）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            st = _gateway("GET", "/api/dsh/status", timeout=8)
        except Exception:
            time.sleep(1.0)
            continue
        if bool(st.get("dsh_up")) == up:
            return st
        time.sleep(1.0)
    return None


def cmd_lifecycle(action):
    """start/stop/restart：调网关启停官方 host（与 WebUI 按钮同一路径）。"""
    if action == "restart":
        try:
            _gateway("POST", "/api/dsh/stop", timeout=30)
        except Exception as e:                               # noqa: BLE001
            print("%s[!!] 停止失败：%s%s" % (C.RED, e, C.RESET))
            return
        _wait_dsh(False, timeout=30)
        action = "start"
    try:
        _gateway("POST", "/api/dsh/%s" % action, timeout=15)
    except Exception as e:                                   # noqa: BLE001
        print("%s[!!] %s 失败：%s（网关在跑吗？WebUI 启动后可用）%s"
              % (C.RED, action, e, C.RESET))
        return
    print("%s[..] %s 已触发，等待 host…%s" % (C.DIM, action, C.RESET))
    st = _wait_dsh(action == "start", timeout=90)
    if st is None:
        print("%s[!!] 等待超时；看 /dsh status 或 WebUI 的启停日志%s" % (C.RED, C.RESET))
        return
    port = st.get("dsh_port")
    print("%s[ok] %s%s（%s）" % (C.GREEN, "host 已停止" if action == "stop" else "host 已就绪",
                                  C.RESET, "端口 %s" % port if port else "无端口"))


def cmd_status():
    home = _home()
    web = _dsh_web()
    port = web.get("port")
    print("%sDSH 官方 UI%s" % (C.BOLD, C.RESET))
    print("  DSH_HOME : %s" % home)
    print("  host     : %s" % (("127.0.0.1:%s（%s）" % (port, "在线" if _port_open(port) else "未监听"))
                              if port else "未启动（/dsh-live 或 tools/dsh-ui-start.ps1）"))
    backend_addr = os.environ.get("XLLY_BACKEND", "127.0.0.1:8765")
    try:
        host, p = backend_addr.split(":")[:2]
    except ValueError:
        host, p = "127.0.0.1", "8765"
    print("  backend  : %s（%s）" % (backend_addr, "在线" if _port_open(p) else "未监听"))
    try:
        n = len(_sessions(home))
    except Exception:
        n = 0
    print("  会话     : %s 条" % n)
    print("%s/dsh sessions 查看列表；/dsh sync 触发同步%s" % (C.DIM, C.RESET))


def cmd_sessions(arg=""):
    parts = str(arg or "").split()
    as_json = "--json" in parts
    ws_filter = ""
    limit = 0
    i = 0
    while i < len(parts):
        if parts[i] == "--workspace" and i + 1 < len(parts):
            ws_filter = parts[i + 1]
            i += 2
            continue
        if parts[i] == "--workspace" and i + 1 < len(parts):
            ws_filter = parts[i + 1]
            i += 2
            continue
        if parts[i] == "--limit" and i + 1 < len(parts):
            try:
                limit = max(1, int(parts[i + 1]))
            except ValueError:
                limit = 0
            i += 2
            continue
        i += 1
    home = _home()
    rows = _sessions(home)
    if ws_filter:
        rows = [r for r in rows if ws_filter in str(r[4] or "")]
    if limit:
        rows = rows[:limit]
    if as_json:
        print(json.dumps([
            {"id": sid, "title": title, "turns": turns,
             "updated_at": updated, "workspace": ws}
            for sid, title, turns, updated, ws in rows
        ], ensure_ascii=False, indent=2))
        return
    if not rows:
        print("%s(DSH 官方还没有会话：/dsh-live 点「同步会话」或用 /dsh sync)%s"
              % (C.DIM, C.RESET))
        return
    print("%sDSH 官方会话（%d）%s" % (C.BOLD, len(rows), C.RESET))
    for i, (sid, title, turns, updated, ws) in enumerate(rows, 1):
        print("  %2d. %s%s%s  %d轮  %s%s%s  %s" % (
            i, C.BOLD, (title or "未命名")[:40], C.RESET,
            turns,
            C.DIM, _fmt_time(updated), C.RESET,
            (ws or "")[:16]))
        if i <= 20:
            print("      %s%s%s" % (C.DIM, sid, C.RESET))
    print("%s/dsh preview <编号> 看该会话内容%s" % (C.DIM, C.RESET))


def _pick(rows, arg):
    s = str(arg or "").strip()
    if not s:
        return None
    if s.isdigit():
        i = int(s)
        return rows[i - 1] if 1 <= i <= len(rows) else None
    for r in rows:
        if r[0] == s or r[0].endswith(s):
            return r
    return None


def _grep_context(item, kw, width=110, regex=False):
    """取命中关键词前后各 width/2 字符，压成一行（给 --grep 显示上下文）。"""
    text = (str(item.get("prompt") or "") + " " + str(item.get("response") or ""))
    flat = " ".join(text.split())
    _kw = str(kw or "").lower()
    if not _kw:
        return ""
    span = len(kw)
    if regex:
        import re as _re_mod
        try:
            m = _re_mod.search(kw, flat, _re_mod.IGNORECASE)
        except Exception:                                     # noqa: BLE001
            m = None
        if not m:
            return ""
        pos, span = m.start(), max(1, m.end() - m.start())
    else:
        pos = flat.lower().find(_kw)
        if pos < 0:
            return ""
    half = max(20, width // 2)
    lo = max(0, pos - half)
    hi = min(len(flat), pos + span + half)
    return ("…" if lo > 0 else "") + flat[lo:hi] + ("…" if hi < len(flat) else "")


def _parse_last_json(text):
    """从输出里找最后一个可解析 JSON（导入器会把摘要 JSON 打在最后）。"""
    raw = str(text or "")
    idx = raw.rfind("{")
    while idx >= 0:
        try:
            return json.loads(raw[idx:])
        except Exception:
            idx = raw.rfind("{", 0, idx)
    return None


def cmd_preview(arg):
    """预览会话；`--json` 结构化；`--from N --to M` 限定轮次范围（1 起，含）。"""
    parts = str(arg or "").split()
    as_json = "--json" in parts
    r_from, r_to = 1, 0
    grep = ""
    use_regex = False
    rest = []
    i = 0
    while i < len(parts):
        if parts[i] == "--grep" and i + 1 < len(parts):
            grep = parts[i + 1]
            i += 2
            continue
        if parts[i] == "--regex":
            use_regex = True
            i += 1
            continue
        if parts[i] == "--from" and i + 1 < len(parts):
            try:
                r_from = max(1, int(parts[i + 1]))
            except ValueError:
                pass
            i += 2
            continue
        if parts[i] == "--to" and i + 1 < len(parts):
            try:
                r_to = max(0, int(parts[i + 1]))
            except ValueError:
                pass
            i += 2
            continue
        if parts[i] == "--json":
            i += 1
            continue
        rest.append(parts[i])
        i += 1
    arg = " ".join(rest).strip()
    home = _home()
    rows = _sessions(home)
    if not rows:
        print("%s(没有可预览的会话)%s" % (C.DIM, C.RESET))
        return
    # h1/h2… 指向「最近预览过」的会话（历史存 XLLY 数据根）
    if arg.startswith("h") and arg[1:].isdigit():
        hist = load_preview_history()
        idx = int(arg[1:]) - 1
        row = None
        if 0 <= idx < len(hist):
            _id = str(hist[idx].get("id") or "")
            row = next((r for r in rows if r[0] == _id), None)
    else:
        row = _pick(rows, arg)
    if row is None:
        print("%s用法：/dsh preview <编号|id 前缀|h1> [--from N] [--to M] "
              "[--grep 词] [--regex] [--json]%s" % (C.YELLOW, C.RESET))
        return
    sid, title, turns, updated, ws = row
    _hist_ok, _hist_why = record_preview(sid, title)
    if not _hist_ok:
        # 预览历史只是便利功能，写失败不挡预览，但要如实提示（别假装存上了）
        print("%s[!] %s%s" % (C.DIM, _hist_why, C.RESET))
    cache = _load_cache(home, sid)
    outline = _row_val(cache, "turnOutline") or {}
    items = list(outline.get("turns") if isinstance(outline, dict) else []) or []
    lo = max(0, r_from - 1)
    hi = r_to if r_to > 0 else len(items)
    items = items[lo:hi]
    matched = 0
    _re = None
    if grep and use_regex:
        try:
            import re as _re_mod
            _re = _re_mod.compile(grep, _re_mod.IGNORECASE)
        except Exception as e:                               # noqa: BLE001
            print("%s[!!] 正则无效：%s%s" % (C.RED, e, C.RESET))
            return
    if grep:
        _kw = grep.lower()
        _all = items
        if _re is not None:
            items = [it for it in _all
                     if _re.search(str(it.get("prompt") or ""))
                     or _re.search(str(it.get("response") or ""))]
        else:
            items = [it for it in _all
                     if _kw in str(it.get("prompt") or "").lower()
                     or _kw in str(it.get("response") or "").lower()]
        matched = len(items)
    as_json_data = {"id": sid, "title": title, "turns": turns,
                    "workspace": ws, "updated_at": updated,
                    "from": r_from, "to": r_to, "grep": grep, "regex": use_regex,
                    "matched": matched, "items": items}
    if as_json:
        print(json.dumps(as_json_data, ensure_ascii=False, indent=2))
        return
    print("%s%s%s  %s轮 · %s · %s%s" % (
        C.BOLD, title or "未命名", C.RESET, turns, ws, _fmt_time(updated),
        "" if not items else
        "（%s-%s%s）" % (r_from, min(hi, r_from + len(items) - 1),
                        "，匹配 %d" % matched if grep else "")))
    if not items:
        print("%s(该%s没有%s)%s" % (
            C.DIM, "关键词匹配的轮次" if grep else "范围没有轮次",
            "" if grep else "轮次", C.RESET))
        return
    for it in items:
        p = str(it.get("prompt") or "").split("\n")[0][:100]
        r = str(it.get("response") or "")
        print("\n%s你%s %s" % (C.DIM, C.RESET, p))
        if r.strip():
            print("%s▍%s %s" % (C.GREEN, C.RESET, r[:280].replace("\n", " ")))
        else:
            print("(%s无文本回复%s)" % (C.DIM, C.RESET))
        if grep:
            ctx = _grep_context(it, grep, regex=use_regex)
            if ctx:
                print("%s…%s%s%s" % (C.DIM, C.RESET, ctx, ""))


def _hist_file():
    """预览历史放 XLLY 数据根（不写 DSH_HOME）。"""
    try:
        from .. import config as _cfg
        root = str(getattr(_cfg, "ROOT_DIR", "") or "")
    except Exception:                                        # noqa: BLE001
        root = ""
    if not root:
        import tempfile
        root = tempfile.gettempdir()
    return os.path.join(root, "dsh-preview-history.json")


def load_preview_history():
    try:
        with open(_hist_file(), "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        return [x for x in raw if isinstance(x, dict) and x.get("id")][:5]
    except Exception:                                        # noqa: BLE001
        return []


def record_preview(sid, title):
    """最近预览的会话（最多 5 条，靠前去重）。

    返回 `(ok, why)`：走 `utils.io.save_json` 原子写（tmp + fsync + replace），
    写失败把原因带出去 —— 原来裸 `json.dump` 截断重写，杀进程会留半截文件，
    且异常被 `pass` 静默吞掉（2026-11-06 原子写守卫）。
    """
    hist = [x for x in load_preview_history() if x.get("id") != sid]
    hist.insert(0, {"id": sid, "title": title or ""})
    hist = hist[:5]
    try:
        from ..utils.io import save_json
        return save_json(_hist_file(), hist, backup=False)
    except Exception as e:                                   # noqa: BLE001
        return False, "预览历史写入失败：%s" % e


def _safe_name(title, fallback="dsh-session"):
    safe = "".join(ch if ch not in '\\/:*?"<>|' else "_" for ch in (title or ""))
    return safe.strip() or fallback


def _session_markdown(row):
    """把一条会话整理成 Markdown；返回 (text, items, sid, title)。"""
    import time as _time
    sid, title, turns, _updated, ws = row
    cache = _load_cache(_home(), sid)
    outline = _row_val(cache, "turnOutline") or {}
    items = list(outline.get("turns") if isinstance(outline, dict) else []) or []
    stats = _row_val(cache, "sessionStats") or {}
    meta = ["- session-id: `%s`" % sid,
            "- 工作区: %s" % (ws or "-"),
            "- 轮数: %s" % turns]
    if isinstance(stats, dict) and stats.get("steps"):
        meta.append("- 步骤: %s" % stats["steps"])
    lines = ["# %s" % (title or "未命名"), ""] + meta + [
        "- 导出时间: %s" % _time.strftime("%Y-%m-%d %H:%M:%S"),
        "",
        "---",
        ""]
    for it in items:
        pr = str(it.get("prompt") or "").strip()
        rs = str(it.get("response") or "").strip()
        lines += ["**你**", "", pr or "（空）", "", rs or "（空）",
                  "", "---", ""]
    return "\n".join(lines), items, sid, title


def cmd_recent(arg=""):
    """`/dsh recent [--clear]`：最近预览过的会话（h1..h5 可在 preview 里直接引用）。"""
    if "--clear" in str(arg or ""):
        try:
            os.remove(_hist_file())
        except Exception:                                    # noqa: BLE001
            pass
        print("%s[ok] 预览历史已清空%s" % (C.GREEN, C.RESET))
        return
    hist = load_preview_history()
    if not hist:
        print("%s(还没有预览记录：/dsh preview <编号> 之后会记住最近 5 个)%s"
              % (C.DIM, C.RESET))
        return
    print("%s最近预览（%d）%s" % (C.BOLD, len(hist), C.RESET))
    for i, it in enumerate(hist, 1):
        print("  h%d. %s（%s）" % (i, (it.get("title") or "未命名")[:40],
                                   str(it.get("id") or "")[:28]))
    print("%s/dsh preview h1 看最近那个%s" % (C.DIM, C.RESET))


def cmd_export(arg):
    """`/dsh export <编号|id> [--out 路径] [--all] [--limit N] [--json]`。"""
    parts = str(arg or "").split()
    as_json = "--json" in parts
    export_all = "--all" in parts
    out_path = ""
    limit = 0
    ws_filter = ""
    rest = []
    i = 0
    while i < len(parts):
        if parts[i] == "--out" and i + 1 < len(parts):
            out_path = parts[i + 1]
            i += 2
            continue
        if parts[i] == "--workspace" and i + 1 < len(parts):
            ws_filter = parts[i + 1]
            i += 2
            continue
        if parts[i] == "--limit" and i + 1 < len(parts):
            try:
                limit = max(1, int(parts[i + 1]))
            except ValueError:
                limit = 0
            i += 2
            continue
        if parts[i] in ("--json", "--all"):
            i += 1
            continue
        rest.append(parts[i])
        i += 1
    arg = " ".join(rest).strip()
    home = _home()
    rows = _sessions(home)
    if not rows:
        print("%s(没有可导出的会话)%s" % (C.DIM, C.RESET))
        return

    if export_all:
        target_dir = os.path.abspath(out_path or "dsh-sessions-export")
        try:
            os.makedirs(target_dir, exist_ok=True)
        except Exception as e:                               # noqa: BLE001
            print("%s[!!] 建目录失败：%s%s" % (C.RED, e, C.RESET))
            return
        picked = rows[:limit] if limit else rows
        if ws_filter:
            picked = [r for r in picked if ws_filter in str(r[4] or "")]
        files = []
        used = set()
        total_bytes = 0
        for row in picked:
            text, items, sid, title = _session_markdown(row)
            if not items:
                continue
            base = _safe_name(title)
            name = base + ".md"
            n = 2
            while name in used:
                name = "%s-%d.md" % (base, n)
                n += 1
            used.add(name)
            full = os.path.join(target_dir, name)
            try:
                with open(full, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            except Exception as e:                           # noqa: BLE001
                print("%s[!!] 写 %s 失败：%s%s" % (C.RED, name, e, C.RESET))
                continue
            size = len(text.encode("utf-8"))
            total_bytes += size
            files.append({"path": full, "turns": len(items),
                          "bytes": size, "id": sid, "title": title})
        if as_json:
            print(json.dumps({"ok": True, "dir": target_dir, "total": len(files),
                              "total_bytes": total_bytes, "files": files},
                             ensure_ascii=False, indent=2))
            return
        if not files:
            print("%s(没有可导出的轮次)%s" % (C.DIM, C.RESET))
            return
        print("%s[ok] 已导出 %d 个会话到 %s（共 %.1f KB）%s"
              % (C.GREEN, len(files), target_dir,
                 total_bytes / 1024.0, C.RESET))
        return

    row = _pick(rows, arg)
    if row is None:
        print("%s用法：/dsh export <编号|id 前缀> [--out 路径] | /dsh export --all "
              "[--out 目录] [--limit N] [--json]%s" % (C.YELLOW, C.RESET))
        return
    text, items, sid, title = _session_markdown(row)
    if not items:
        print("%s(该会话没有可导出的轮次)%s" % (C.DIM, C.RESET))
        return
    target = out_path or (_safe_name(title) + ".md")
    try:
        full = os.path.abspath(target)
        parent = os.path.dirname(full)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except Exception as e:                                   # noqa: BLE001
        print("%s[!!] 写文件失败：%s%s" % (C.RED, e, C.RESET))
        return
    size = len(text.encode("utf-8"))
    if as_json:
        print(json.dumps({"ok": True, "path": full, "bytes": size,
                          "turns": len(items), "id": sid,
                          "title": title}, ensure_ascii=False, indent=2))
        return
    print("%s[ok] 已导出 %s（%s 轮 · %.1f KB）%s"
          % (C.GREEN, full, len(items), size / 1024.0, C.RESET))


def cmd_sync(rest):
    """跑 XLLY→DSH 单向导入；参数：--limit N、--workspace W、--all、--dry-run、--json。"""
    home = _home()
    importer = _importer()
    if not importer:
        print("%s[!!] 找不到导入器 tools/dsh-session-import.js（需要同级 xlly-saas 目录）%s"
              % (C.RED, C.RESET))
        return
    node = None
    from shutil import which
    for cand in ("node", "node.exe"):
        node = which(cand)
        if node:
            break
    if not node:
        print("%s[!!] 找不到 node；可用 WebUI 的「同步会话」按钮代替%s" % (C.RED, C.RESET))
        return

    parts = str(rest or "").split()
    limit = "10"
    all_ws = False
    dry_run = "--dry-run" in parts
    restart = "--restart" in parts
    exclude = ""
    as_json = "--json" in parts
    workspace = ""
    i = 0
    while i < len(parts):
        t = parts[i]
        if t == "--limit" and i + 1 < len(parts):
            limit = parts[i + 1]
            i += 2
            continue
        if t == "--workspace" and i + 1 < len(parts):
            workspace = parts[i + 1]
            i += 2
            continue
        if t == "--all":
            all_ws = True
        if t == "--exclude" and i + 1 < len(parts):
            exclude = parts[i + 1]
            i += 2
            continue
        i += 1

    args = [node, importer, "--home", home, "--limit", limit, "--cwd", "auto"]
    if workspace:
        args += ["--workspace", workspace]
    elif all_ws:
        args.append("--all-workspaces")
    if exclude:
        args += ["--exclude-workspace", exclude]
    if dry_run:
        args.append("--dry-run")
    if not as_json:
        print("%s[..] %s（limit=%s%s%s）%s" % (
            C.DIM, "演练（不写盘）" if dry_run else "正在同步", limit,
            "，工作区 " + workspace if workspace else ("，全部工作区" if all_ws else ""),
            C.RESET, C.RESET))
    try:
        proc = subprocess.run(args, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
    except Exception as e:                                   # noqa: BLE001
        print("%s[!!] 同步失败：%s%s" % (C.RED, e, C.RESET))
        return
    doc = _parse_last_json(proc.stdout)
    if as_json:
        print(json.dumps(doc if doc is not None else {"ok": False,
              "exit": proc.returncode, "stderr": (proc.stderr or "")[:400]},
              ensure_ascii=False, indent=2))
        return
    if proc.returncode != 0 or doc is None:
        print("%s[!!] 导入器退出码 %s%s" % (C.RED, proc.returncode, C.RESET))
        if proc.stderr:
            print("%s%s%s" % (C.DIM, proc.stderr.strip()[:400], C.RESET))
        return
    by = doc.get("by_workspace") or {}
    print("%s[ok] 新增 %s · 更新 %s · 跳过 %s · 耗时 %sms%s" % (
        C.GREEN, doc.get("imported", 0), doc.get("updated", 0),
        len(doc.get("skipped") or []), doc.get("elapsed_ms", "?"), C.RESET))
    if by:
        bits = ["%s: +%s/~%s/-%s" % (k, v.get("imported", 0), v.get("updated", 0),
                                     v.get("skipped", 0)) for k, v in by.items()]
        print("%s  %s%s" % (C.DIM, "；".join(bits), C.RESET))
    if dry_run:
        print("%s（演练：未写盘，不会出现在侧栏）%s" % (C.DIM, C.RESET))
    elif restart:
        print("%s[..] 同步完成，重启官方 host…%s" % (C.DIM, C.RESET))
        cmd_lifecycle("restart")
    else:
        print("%s重启官方 host 后侧栏即出现（WebUI 会自己重启）%s" % (C.DIM, C.RESET))


def run(a1="", a2=""):
    sub = (a1 or "status").strip().lower()
    if sub == "status":
        cmd_status()
    elif sub == "sessions":
        cmd_sessions(a2)
    elif sub in ("start", "stop", "restart"):
        cmd_lifecycle(sub)
    elif sub == "preview":
        cmd_preview(a2)
    elif sub == "sync":
        cmd_sync(a2)
    elif sub == "export":
        cmd_export(a2)
    elif sub == "recent":
        cmd_recent(a2)
    else:
        print("%s用法：/dsh status | sessions [--json] [--workspace W] [--limit N] | "
              "start|stop|restart | "
              "preview <编号> [--from N] [--to M] [--grep 词] [--regex] [--json] | "
              "export <编号>|--all [--out 路径/目录] [--workspace W] [--limit N] [--json] | "
              "recent [--clear] | sync [--limit N] [--workspace W] [--all] "
              "[--exclude W] [--dry-run] [--restart] [--json]%s"
              % (C.YELLOW, C.RESET))
