"""工作区 + 会话两级工具。"""
from .registry import tool
from ..quiet import note as _qnote


def _base():
    """本实例的服务端地址（按可靠性从高到低取值）。

    [2026-10-02 fix] 方案 B 下每个终端一个 server 实例、端口不同。工具自请求
    必须打到「本实例」，否则会把工作区/会话状态改到别的实例上——用户看到的
    就是「切了工作区，但本终端没变」。
    """
    # 1) 最可靠：本进程启动时由 serve() 记进 STATE 的监听端口
    try:
        from ..state import STATE
        p = STATE.get("_server_port")
        if p:
            return "http://127.0.0.1:%s" % p
    except Exception as _e:
        _qnote(_e, "tools/workspaces_tools.py:18")
    # 2) 环境变量
    import os
    env = os.environ.get("XLLY_SERVER")
    if env:
        return env.rstrip("/")
    # 3) 兜底：XLLY_PORT，再退回默认 8765
    port = os.environ.get("XLLY_PORT") or "8765"
    return "http://127.0.0.1:%s" % port


def _get(path):
    import urllib.request, json
    try:
        with urllib.request.urlopen(
                f"{_base()}{path}", timeout=10) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"error": str(e)}


def _post(path, data):
    import urllib.request, json
    try:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{_base()}{path}", data=body,
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
    except Exception as e:
        return {"error": str(e)}


# ═══════════════════════════════════════════
# 工作区
# ═══════════════════════════════════════════
@tool("list_workspaces",
      "列出所有工作区。每个工作区有自己的目录、记忆、和多个会话。"
      "用户问'有几个工作区''有哪些项目'时用。",
      {}, [])
def _list_ws():
    r = _get("/v1/workspaces")
    if r.get("error"):
        return f"[错误] {r['error']}"
    cur_ws = r.get("current_workspace", "?")
    cur_sn = r.get("current_session", "?")
    out = [f"共 {len(r.get('workspaces', []))} 个工作区"
           f"（当前：{cur_ws}/{cur_sn}）"]
    for w in r.get("workspaces", []):
        mark = "*" if w["name"] == cur_ws else " "
        cwd = w.get("cwd", "")
        out.append(f"  [{mark}] {w['name']}  cwd={cwd}")
        out.append(f"        会话 {w.get('session_count', 0)} 个 · "
                   f"记忆 {w.get('memories', 0)} 条")
        for sn in w.get("sessions", []):
            cur = " ← 当前" if (w["name"] == cur_ws and
                                 sn == w.get("current_session")) else ""
            out.append(f"          - {sn}{cur}")
    return "\n".join(out)


@tool("switch_workspace",
      "切换工作区。会同时换目录、记忆、并进入该工作区的当前会话。",
      {"name": {"type": "string"}}, ["name"])
def _switch_ws(name):
    r = _post("/v1/workspaces/switch", {"name": name})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] 工作区 -> {r['workspace']}（会话 {r['session']}，目录 {r['cwd']}）"


@tool("create_workspace",
      "新建工作区。可选指定工作目录。",
      {"name": {"type": "string"},
       "cwd": {"type": "string"}}, ["name"])
def _create_ws(name, cwd=""):
    r = _post("/v1/workspaces/create", {"name": name, "cwd": cwd})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] 已创建 {r['workspace']}（目录 {r['cwd']}）"


@tool("delete_workspace",
      "删除一个工作区（含所有会话和记忆）。不能删 default 或当前的。",
      {"name": {"type": "string"}}, ["name"])
def _delete_ws(name):
    r = _post("/v1/workspaces/delete", {"name": name})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] 已删除 {name}"


@tool("purge_empty_workspaces",
      "删除所有空工作区（没有任何会话和记忆）。default 与当前工作区永远保留。"
      "dry_run=true 只预览不删。",
      {"dry_run": {"type": "boolean"}},
      [])
def _purge_ws(dry_run=False):
    r = _post("/v1/workspaces/purge_empty", {"dry_run": bool(dry_run)})
    if r.get("error"):
        return f"[错误] {r['error']}"
    rm = r.get("removed") or []
    kept = r.get("kept") or []
    tag = "[预览]" if r.get("dry_run") else "[ok]"
    out = [f"{tag} {'可删' if r.get('dry_run') else '已删'} "
           f"{len(rm)} 个：{', '.join(rm) or '（无）'}"]
    if kept:
        out.append("保留：" + "；".join(
            "%s（%s）" % (k.get("name"), k.get("why")) for k in kept))
    return "\n".join(out)


@tool("rename_workspace",
      "重命名工作区。",
      {"old": {"type": "string"}, "new": {"type": "string"}},
      ["old", "new"])
def _rename_ws(old, new):
    r = _post("/v1/workspaces/rename", {"old": old, "new": new})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] {old} -> {new}"


@tool("workspace_set_cwd",
      "修改当前（或指定）工作区的目录。",
      {"cwd": {"type": "string"}, "workspace": {"type": "string"}},
      ["cwd"])
def _set_cwd(cwd, workspace=""):
    r = _post("/v1/workspaces/set_cwd", {"cwd": cwd, "workspace": workspace})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] {r['workspace']} 目录 -> {r['cwd']}"


@tool("workspace_memory",
      "查看某个工作区的记忆。不传 workspace 就是当前的。",
      {"workspace": {"type": "string"}}, [])
def _ws_memory(workspace=""):
    r = _post("/v1/workspaces/memory", {"workspace": workspace})
    if r.get("error"):
        return f"[错误] {r['error']}"
    ms = r.get("memories", [])
    if not ms:
        return f"({r['workspace']} 无记忆)"
    out = [f"{r['workspace']} 的记忆（{len(ms)} 条）："]
    for m in ms:
        out.append(f"  {m['key']} = {m['value']}")
    return "\n".join(out)


# ═══════════════════════════════════════════
# 会话
# ═══════════════════════════════════════════
@tool("list_sessions",
      "列出某个工作区下的所有会话。不传 workspace 就用当前的。",
      {"workspace": {"type": "string"}}, [])
def _list_sn(workspace=""):
    r = _post("/v1/sessions/list", {"workspace": workspace})
    if r.get("error"):
        return f"[错误] {r['error']}"
    out = [f"{r['workspace']} 的会话（{len(r['sessions'])} 个，"
           f"当前 {r['current']}）："]
    for s in r["sessions"]:
        mark = "*" if s["name"] == r["current"] else " "
        out.append(f"  [{mark}] {s['name']}  ({s['msgs']} 消息)")
    return "\n".join(out)


@tool("switch_session",
      "切换会话。可选指定工作区（默认当前工作区）。",
      {"name": {"type": "string"}, "workspace": {"type": "string"}},
      ["name"])
def _switch_sn(name, workspace=""):
    r = _post("/v1/sessions/switch",
              {"name": name, "workspace": workspace})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] 会话 -> {r['workspace']}/{r['session']}"


@tool("create_session",
      "在工作区里新建会话。",
      {"name": {"type": "string"}, "workspace": {"type": "string"}},
      ["name"])
def _create_sn(name, workspace=""):
    r = _post("/v1/sessions/create",
              {"name": name, "workspace": workspace})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] 已创建 {r['workspace']}/{r['session']}"


@tool("delete_session",
      "删除会话。",
      {"name": {"type": "string"}, "workspace": {"type": "string"}},
      ["name"])
def _delete_sn(name, workspace=""):
    r = _post("/v1/sessions/delete",
              {"name": name, "workspace": workspace})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] 已删除 {name}"


@tool("rename_session",
      "重命名会话。",
      {"old": {"type": "string"}, "new": {"type": "string"},
       "workspace": {"type": "string"}},
      ["old", "new"])
def _rename_sn(old, new, workspace=""):
    r = _post("/v1/sessions/rename",
              {"old": old, "new": new, "workspace": workspace})
    if r.get("error"):
        return f"[错误] {r['error']}"
    return f"[ok] {old} -> {new}"


@tool("browse_dir",
      "列出目录下的子目录。帮用户选工作目录时用。",
      {"path": {"type": "string"}}, [])
def _browse(path=""):
    r = _post("/v1/workspaces/browse", {"path": path})
    if r.get("error"):
        return f"[错误] {r['error']}"
    out = [f"目录：{r['path']}"]
    if r.get("parent"):
        out.append(f"  上级：{r['parent']}")
    for it in r.get("items", []):
        out.append(f"  [dir] {it['name']}")
    if not r.get("items"):
        out.append("  (无子目录)")
    return "\n".join(out)
