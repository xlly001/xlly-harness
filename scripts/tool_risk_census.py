# -*- coding: utf-8 -*-
"""工具风险登记普查：枚举全部已注册工具，按「显式 safe / 已登记其他等级 / 未登记」分桶。

来历（2026-11-09，R136.57）
--------------------------
`safety/classifier.py` 已把「未登记工具」从兜底 `safe` 改成 `critical`，并在
`permission.decide` 的自动审批之前加了不可绕过的确认闸。后果是：**任何没进
`TOOL_RISK` / `permission.READONLY_TOOLS` 的工具，从此都要人工确认**。项目里
注册工具数量很多，但登记覆盖率此前没有任何可执行口径 —— 本脚本把这件事量出来。

判定口径（与 classifier 完全一致，不做第二套解释）
------------------------------------------------
- `classifier.is_registered(name)` = 在 `TOOL_RISK` **或** 在 `READONLY_TOOLS`；
- 有效等级直接用 `classifier.classify(name, {})` 的返回值，不在脚本里重写规则；
- 命名前缀（read_/get_/list_…）**不参与**判定 —— classifier 已改为「只认名单」。

用法
----
    python scripts/tool_risk_census.py
    python scripts/tool_risk_census.py --json runtime/tmp/tool-risk-census/census.json

数据根
------
未显式设置 `XLLY_DATA` / `XLLY_ROOT` 时，自动建一个
`runtime/tmp/tool-risk-census/census-<时间戳>/` 作为隔离数据根，绝不碰真实 `data/`。
"""
import argparse
import ast
import builtins
import inspect
import json
import os
import sys
import tempfile
import textwrap
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

TMP_BASE = os.path.join(ROOT, "runtime", "tmp", "tool-risk-census")

BUCKETS = ("safe", "other", "unregistered")


def _isolate_data_root():
    """把数据根钉到 workspace 的 runtime/tmp 下；已显式设置则尊重调用方。"""
    cur = os.environ.get("XLLY_DATA") or os.environ.get("XLLY_ROOT")
    if cur:
        return cur
    os.makedirs(TMP_BASE, exist_ok=True)
    d = tempfile.mkdtemp(prefix="census-%s-" % time.strftime("%Y%m%d-%H%M%S"),
                         dir=TMP_BASE)
    os.environ["XLLY_DATA"] = d
    return d


def _t(key, **kw):
    """脚本输出也走统一 i18n（新增文案不写死在代码里）。"""
    try:
        from xlly_harness.i18n import t as _tr
        return _tr(key, **kw)
    except Exception:                                            # noqa: BLE001
        return key


def _schema_descriptions():
    from xlly_harness.tools import registry
    out = {}
    for item in registry.TOOLS:
        fn = item.get("function") or {}
        out[str(fn.get("name") or "")] = str(fn.get("description") or "")
    return out


def _source_loc(name):
    """工具的源码位置（文件, 起始行）；取不到就留空，不因此中断普查。"""
    from xlly_harness.tools import registry
    fn = registry.TOOL_MAP.get(name)
    if fn is None:
        return "", 0
    try:
        path = inspect.getsourcefile(fn) or ""
        _, line = inspect.getsourcelines(fn)
        return path, int(line)
    except Exception:                                            # noqa: BLE001
        return "", 0


def collect():
    from xlly_harness.tools import ensure_loaded, registry
    from xlly_harness.safety import classifier, permission

    data_root = _isolate_data_root()
    ensure_loaded()
    descs = _schema_descriptions()

    rows = []
    for name in sorted(registry.TOOL_MAP):
        risk = classifier.TOOL_RISK.get(name)
        readonly = name in permission.READONLY_TOOLS
        registered = classifier.is_registered(name)
        level, reason = classifier.classify(name, {})
        if level == "safe":
            bucket = "safe"
        elif registered:
            bucket = "other"
        else:
            bucket = "unregistered"
        path, line = _source_loc(name)
        rows.append({
            "name": name,
            "module": registry.owner_of(name) or "",
            "file": path,
            "line": line,
            "description": descs.get(name, ""),
            "bucket": bucket,
            "effective_level": level,
            "reason": reason,
            "registered": bool(registered),
            "in_tool_risk": bool(risk),
            "risk_level": risk[0] if risk else "",
            "risk_note": risk[1] if risk else "",
            "in_readonly": bool(readonly),
        })

    total = len(rows)
    counts = {b: sum(1 for r in rows if r["bucket"] == b) for b in BUCKETS}

    both = sum(1 for r in rows if r["in_tool_risk"] and r["in_readonly"])
    risk_only = sum(1 for r in rows if r["in_tool_risk"] and not r["in_readonly"])
    readonly_only = sum(1 for r in rows if r["in_readonly"] and not r["in_tool_risk"])

    modules = {}
    for r in rows:
        m = r["module"] or "(unknown)"
        g = modules.setdefault(m, {"total": 0, "safe": 0, "other": 0,
                                   "unregistered": 0})
        g["total"] += 1
        g[r["bucket"]] += 1

    registered_names = set(registry.TOOL_MAP)
    stale = {
        "tool_risk": sorted(n for n in classifier.TOOL_RISK if n not in registered_names),
        "readonly": sorted(n for n in permission.READONLY_TOOLS if n not in registered_names),
    }

    load_failed = {}
    try:
        from xlly_harness import tools as _tools
        load_failed = dict((_tools._LAST_RESULT or {}).get("failed") or {})
    except Exception:                                            # noqa: BLE001
        pass

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "data_root": data_root,
        "total": total,
        "counts": counts,
        "coverage_safe_pct": round(100.0 * counts["safe"] / total, 1) if total else 0.0,
        "safe_provenance": {
            "both": both,
            "tool_risk_only": risk_only,
            "readonly_only": readonly_only,
        },
        "modules": dict(sorted(modules.items())),
        "tools": rows,
        "stale": stale,
        "aliases": dict(sorted(getattr(registry, "TOOL_ALIASES", {}).items())),
        "load_failed": load_failed,
    }


# ── 静态副作用取证（--analyze）────────────────────────────────────────────
#
# 口径：五条判据全部满足才可判 safe —— 不写盘(W)、不触网(N)、不启子进程(P)、
# 不改系统状态(S)、不委派执行其它工具/代理(X)。只读文件是允许的（读不是副作用）。
#
# 做法：从每个工具函数出发做调用图遍历（深度上限 6），逐个 Call 节点取证：
#   1. 模块级已知副作用（subprocess / socket / requests / shutil / sqlite3 …）；
#   2. 方法名/函数名语义表（write/save/remove/click/press/…）；
#   3. 项目内函数继续递归展开；诊断日志 quiet.note 默认静默，不计副作用；
#   4. 解析不了的调用按方法名分成「纯读白名单」与「不可解析」两类，
#      后者一律保持 confirm（信息不足，不许猜）。
#
# 该分析只产出候选与证据，**不直接决定是否登记**；登记清单由人工复核后写入。

NET_ROOTS = {
    "requests", "httpx", "aiohttp", "socket", "ssl", "ftplib", "smtplib",
    "telnetlib", "paramiko", "websocket", "websockets", "urllib3", "http",
    "xmlrpc", "dns", "whois", "scapy", "pyshark",
}
SUB_ROOTS = {"subprocess", "pty", "multiprocessing", "runpy"}
WRITE_ROOTS = {"shutil", "sqlite3", "tempfile"}

_PURE_MODULES = {
    "json", "re", "hashlib", "base64", "binascii", "uuid", "csv", "io",
    "datetime", "math", "textwrap", "pathlib", "fnmatch", "glob", "collections",
    "itertools", "functools", "string", "random", "time", "html", "unicodedata",
    "statistics", "decimal", "fractions", "calendar", "copy", "pprint", "shlex",
    "struct", "zlib", "typing", "dataclasses", "enum", "warnings", "traceback",
    "os", "sys", "threading", "contextlib", "abc", "types", "inspect", "codecs",
    "builtins", "operator", "difflib", "secrets", "textwrap", "locale", "heapq",
}

_WRITE_NAMES = {
    "write", "writelines", "write_text", "write_bytes", "writefile", "write_file",
    "write_json", "write_yaml", "save", "save_json", "save_text", "save_yaml",
    "save_state", "save_session", "save_persona", "save_skill", "save_backup",
    "dump", "mkdir", "makedirs", "remove", "unlink", "rmdir", "removedirs",
    "rmtree", "rename", "copy", "copy2", "copyfile", "copytree", "move", "touch",
    "chmod", "chown", "symlink", "link", "truncate", "utime", "append_jsonl",
    "append_file", "persist", "commit", "execute", "executemany", "executescript",
    "insert", "insert_one", "insert_many", "update", "update_one", "upsert",
    "delete", "delete_one", "drop", "create", "create_table", "add", "add_lesson",
    "add_task", "set", "set_config", "set_current", "put", "post", "patch",
    "bump_use", "reindex", "index_file", "atomic_write", "record", "mark",
    "switch", "rotate", "purge", "clear", "reset", "restore", "apply", "install",
    "uninstall", "upgrade", "rollback", "switch_workspace", "create_workspace",
    "delete_workspace", "set_cwd", "write_state", "persist_state", "store",
}
_NET_NAMES = {
    "urlopen", "urlretrieve", "http_get", "http_post", "get_url", "post_url",
    "fetch_url", "download", "download_file", "web_search", "web_read",
    "web_fetch", "socket", "create_connection", "getaddrinfo", "gethostbyname",
    "whois", "nslookup", "request", "requests",
}
_SUB_NAMES = {
    "run_shell", "run_shell_bg", "run_ps", "run_cmd", "exec_cmd", "invoke_ps",
    "powershell", "pwsh", "popen", "Popen", "check_output", "check_call",
    "spawn", "spawnv", "fork", "execv", "adb", "shell",
}
_STATE_NAMES = {
    "click", "moveTo", "moveRel", "typewrite", "press", "hotkey", "keyDown",
    "keyUp", "scroll", "drag", "mouse_event", "keybd_event", "SendInput",
    "SetCursorPos", "SetForegroundWindow", "ShowWindow", "set_foreground",
    "show_window", "send_keys", "open_app", "launch_app", "startfile", "notify",
    "toast", "messagebox", "showinfo", "showwarning", "showerror", "askyesno",
    "set_volume", "volume_up", "volume_down", "set_brightness", "wifi_toggle",
    "toggle", "enable", "disable", "shutdown", "restart", "lock_screen",
    "sleep_screen", "clipboard_set", "set_clipboard", "set_wallpaper", "play",
    "pause", "stop_media", "send_sms", "send_message", "share_file",
}
_DELEGATE_NAMES = {
    "execute", "execute_tool", "call_tool", "run_tool", "invoke_tool",
    "run_agent", "spawn_agent", "subagent", "parallel",
}
_PURE_NAMES = {
    "get", "list", "find", "search", "query", "read", "read_text", "read_bytes",
    "load", "loads", "count", "status", "info", "keys", "values", "items",
    "format", "render", "describe", "exists", "is_file", "is_dir", "match",
    "scan", "inspect", "summarize", "preview", "diff", "encode", "decode",
    "strip", "split", "join", "lower", "upper", "startswith", "endswith",
    "hexdigest", "digest", "deepcopy", "sort", "sorted", "extend", "len", "str",
    "int", "float", "bool", "dict", "tuple", "range", "enumerate", "zip", "map",
    "filter", "any", "all", "min", "max", "sum", "abs", "round", "repr",
    "isinstance", "hasattr", "getattr", "print", "pprint", "warn", "warning",
    "debug", "log", "note", "truncate_text", "short", "fmt",
    "replace", "isalnum", "isalpha", "isdigit", "isspace", "isupper",
    "islower", "seek", "tell", "readline", "readlines", "splitlines",
    "getvalue", "partition", "rpartition", "rsplit", "lstrip", "rstrip",
    "removesuffix", "removeprefix", "casefold", "title", "capitalize",
    "group", "groups", "groupdict", "span", "normalize_path", "abs_path", "stat",
}

_CAT_LABELS = {
    "W": "写盘", "N": "触网", "P": "子进程", "S": "改系统状态",
    "X": "委派执行其它工具/代理", "UNRESOLVED": "项目内调用不可解析",
    "UNRESOLVED-EXT": "外部调用不可解析",
}

_EFFECT_CACHE = {}


def _dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return (base + "." + node.attr) if base else node.attr
    return ""


def _open_mode(call):
    mode = "r"
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant):
        mode = str(call.args[1].value)
    for kw in call.keywords:
        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
            mode = str(kw.value.value)
    return "W" if any(ch in mode for ch in "wax+") else None


def _classify_call(dotted, node, containers=()):
    """直接按调用名/模块判定副作用；返回 (category, dotted) 或 None（未见副作用）。"""
    last = dotted.rsplit(".", 1)[-1]
    root = dotted.split(".", 1)[0]

    if dotted == "open" or dotted.endswith(".open"):
        return ("W", dotted) if _open_mode(node) else None
    # 本地容器（list/dict/set）上的 append/update/pop… 是内存操作，不是写盘
    if "." in dotted and root in containers and last in _CONTAINER_METHODS:
        return None
    if last in _DELEGATE_NAMES and root in ("registry", "tools", "tool", "agent",
                                            "subagent_runner", "batch", "parallel"):
        return ("X", dotted)
    if dotted.startswith("urllib.parse") or dotted.startswith("urllib.error"):
        return None
    if root in NET_ROOTS or dotted.startswith("urllib.request"):
        return ("N", dotted)
    if root in SUB_ROOTS:
        if root == "multiprocessing" and last not in ("Process", "Pool", "fork"):
            return None
        return ("P", dotted)
    if dotted.startswith("os."):
        op = dotted[3:]
        if op.startswith(("system", "popen", "exec", "spawn", "startfile")):
            return ("P", dotted)
        if op.startswith(("remove", "unlink", "rmdir", "removedirs", "rename",
                          "replace", "makedirs", "mkdir", "chmod", "chown",
                          "link", "symlink", "truncate", "utime", "write")):
            return ("W", dotted)
    if dotted.startswith("shutil."):
        if last in ("copy", "copy2", "copyfile", "copytree", "copymode",
                    "copystat", "move", "rmtree", "make_archive",
                    "unpack_archive", "chown"):
            return ("W", dotted)
        return None
    if dotted.startswith("sqlite3."):
        return ("W", dotted)
    if dotted.startswith("tempfile.") and last in (
            "mkstemp", "mkdtemp", "NamedTemporaryFile", "TemporaryFile",
            "TemporaryDirectory", "SpooledTemporaryFile", "mkstemp"):
        return ("W", dotted)
    if root == "ctypes" and ("windll" in dotted or "WinDLL" in dotted):
        return ("S", dotted)
    if root in ("win32gui", "win32api", "win32con", "win32com", "pyautogui",
                "pynput", "keyboard", "mouse", "winsound", "tkinter"):
        return ("S", dotted)
    if dotted.startswith(("json.", "yaml.")):
        return ("W", dotted) if last == "dump" else None
    if last in _STATE_NAMES:
        return ("S", dotted)
    if last in _SUB_NAMES:
        return ("P", dotted)
    if last in _NET_NAMES:
        return ("N", dotted)
    if last in _WRITE_NAMES:
        return ("W", dotted)
    return None


def _resolve_callable(fn, dotted):
    parts = dotted.split(".")
    try:
        obj = fn.__globals__.get(parts[0])
    except Exception:                                            # noqa: BLE001
        return None
    if obj is None:
        obj = getattr(builtins, parts[0], None)
    for part in parts[1:]:
        try:
            obj = getattr(obj, part)
        except Exception:                                        # noqa: BLE001
            return None
    return obj


def _is_project(obj):
    return (getattr(obj, "__module__", "") or "").startswith("xlly_harness")


def _is_builtin_obj(obj):
    """内置函数与内置类型（set/dict/list/len/print…）都按纯计算放行。"""
    if obj is None:
        return False
    if inspect.isbuiltin(obj):
        return True
    return getattr(obj, "__module__", None) == "builtins"


def _is_quiet_note(obj):
    return ((getattr(obj, "__module__", "") or "").endswith(".quiet")
            and getattr(obj, "__name__", "") == "note")


def _classify_target(obj):
    mod = (getattr(obj, "__module__", "") or "").split(".", 1)[0]
    if mod in SUB_ROOTS:
        return "P"
    if mod in NET_ROOTS:
        return "N"
    if mod in ("shutil", "sqlite3"):
        return "W"
    return None


def _is_pure_name(name):
    if name in _PURE_NAMES:
        return True
    # isfile / isdir / isdigit / isalnum … 这类判定式调用按纯读处理
    return len(name) > 2 and name.startswith("is") and name[2:].isalnum()


def _scan_effects(fn, depth=0, seen=None):
    key = "%s:%s" % (getattr(fn, "__module__", ""), getattr(fn, "__qualname__", fn))
    if key in _EFFECT_CACHE:
        return _EFFECT_CACHE[key]
    if depth > 6 or not callable(fn) or _is_quiet_note(fn):
        return []
    seen = seen or set()
    if key in seen:
        return []
    seen.add(key)

    try:
        src = textwrap.dedent(inspect.getsource(fn))
        tree = ast.parse(src)
        fn_node = next(n for n in ast.walk(tree)
                       if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
    except Exception as exc:                                     # noqa: BLE001
        out = [("UNRESOLVED", "<source: %s>" % exc, key)]
        _EFFECT_CACHE[key] = out
        return out

    hits = []
    # 只遍历函数体：decorator_list 里的 @tool(...) 是注册动作，不是工具运行时副作用。
    hits += _scan_body(fn_node, fn, key, depth, seen,
                       _collect_containers(fn_node),
                       getattr(fn, "__name__", ""))

    _EFFECT_CACHE[key] = hits
    return hits


_CONTAINER_FACTORY = {"list", "dict", "set", "deque", "OrderedDict",
                      "defaultdict", "Counter"}
_CONTAINER_ANNOTATIONS = {"list", "dict", "set", "List", "Dict", "Set",
                          "Sequence", "Iterable", "MutableMapping",
                          "MutableSequence"}
_CONTAINER_METHODS = {
    "append", "extend", "pop", "insert", "remove", "add", "update",
    "setdefault", "discard", "clear", "sort", "reverse", "count", "index",
    "copy", "keys", "values", "items", "get", "popitem",
}


def _ann_name(ann):
    if isinstance(ann, ast.Name):
        return ann.id
    if isinstance(ann, ast.Attribute):
        return ann.attr
    if isinstance(ann, ast.Subscript):
        return _ann_name(ann.value)
    return ""


def _collect_containers(node):
    """收集本函数内可确认为本地容器（list/dict/set）的变量名。

    仅用于把 `lines.append(...)`、`meta.update(...)` 这类内存操作判为纯读，
    避免把「改字典」误当成「写盘」。不在名单里的接收者仍按保守规则处理。
    """
    names = set()

    def mark(target):
        if isinstance(target, ast.Name):
            names.add(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                mark(elt)

    for n in ast.walk(node):
        if isinstance(n, ast.Assign):
            if isinstance(n.value, (ast.List, ast.Dict, ast.Set, ast.ListComp,
                                    ast.DictComp, ast.SetComp, ast.GeneratorExp)):
                for target in n.targets:
                    mark(target)
            elif isinstance(n.value, ast.Call):
                callee = _dotted(n.value.func)
                last = callee.rsplit(".", 1)[-1]
                if last in _CONTAINER_FACTORY or last in (
                        "split", "splitlines", "findall", "keys", "values",
                        "items", "copy", "sorted", "list", "dict", "set"):
                    for target in n.targets:
                        mark(target)
        elif isinstance(n, ast.AnnAssign) and \
                _ann_name(n.annotation) in _CONTAINER_ANNOTATIONS:
            mark(n.target)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for arg in list(n.args.args) + list(n.args.kwonlyargs):
                if _ann_name(arg.annotation) in _CONTAINER_ANNOTATIONS:
                    names.add(arg.arg)
    return names


def _scan_body(fn_node, fn, key, depth, seen, containers, self_name=""):
    hits = []
    nested = {}
    for n in ast.walk(fn_node):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not fn_node:
            nested[n.name] = n
    for stmt in fn_node.body:
        for node in ast.walk(stmt):
            if not isinstance(node, ast.Call):
                continue
            dotted = _dotted(node.func)
            if not dotted:
                continue
            # 递归自调用：函数体本身已经在本轮扫描里，跳过避免死循环
            if "." not in dotted and self_name and dotted == self_name:
                continue
            # 内层函数（如 _gen / _iter_*）在当前作用域里，直接展开其函数体
            if "." not in dotted and dotted in nested:
                sub_key = key + ">" + dotted
                if sub_key in seen or depth > 8:
                    continue
                seen.add(sub_key)
                sub = nested[dotted]
                hits += _scan_body(sub, fn, sub_key, depth + 1, seen,
                                   containers | _collect_containers(sub),
                                   dotted)
                continue
            # 裸名调用：先解析；内置函数/内置类型（set/dict/len/print…）直接放行
            if "." not in dotted and dotted != "open":
                t = _resolve_callable(fn, dotted)
                if _is_builtin_obj(t):
                    continue
            # 本地容器（list/dict/set）上的 append/update/pop… 是内存操作，不是写盘
            if "." in dotted:
                recv = dotted.split(".", 1)[0]
                if recv in containers and dotted.rsplit(".", 1)[-1] in _CONTAINER_METHODS:
                    continue
            hit = _classify_call(dotted, node, containers)
            if hit:
                hits.append(hit + (key,))
                continue
            root = dotted.split(".", 1)[0]
            if root in _PURE_MODULES:      # os.path.* / json.loads / re.* …
                continue
            target = _resolve_callable(fn, dotted)
            if target is None:
                if not _is_pure_name(dotted.rsplit(".", 1)[-1]):
                    hits.append(("UNRESOLVED", dotted, key))
                continue
            if _is_builtin_obj(target):
                continue
            if _is_project(target):
                if inspect.isclass(target):
                    init = getattr(target, "__init__", None)
                    if init is not None and getattr(init, "__module__", "") == \
                            getattr(target, "__module__", ""):
                        hits += _scan_effects(init, depth + 1, seen)
                else:
                    hits += _scan_effects(target, depth + 1, seen)
                continue
            cat = _classify_target(target)
            if cat:
                hits.append((cat, dotted, key))
            elif (getattr(target, "__module__", "") or "").split(".", 1)[0] \
                    in _PURE_MODULES:
                continue
            elif not _is_pure_name(dotted.rsplit(".", 1)[-1]):
                hits.append(("UNRESOLVED-EXT", dotted, key))
    return hits


def _effect_summary(hits):
    cats = sorted({h[0] for h in hits},
                  key=lambda c: ("W", "N", "P", "S", "X",
                                 "UNRESOLVED", "UNRESOLVED-EXT").index(c))
    return {"clean": not hits, "categories": cats,
            "evidence": [{"category": c, "call": call, "in": where}
                         for c, call, where in hits[:40]]}


def analyze_rows(rows):
    from xlly_harness.tools import registry
    for r in rows:
        fn = registry.TOOL_MAP.get(r["name"])
        r["effects"] = _effect_summary(_scan_effects(fn)) if fn else {
            "clean": False, "categories": ["UNRESOLVED"],
            "evidence": [{"category": "UNRESOLVED", "call": "",
                          "in": "实现缺失"}]}
    return rows


def render_analysis(data):
    rows = data["tools"]
    clean = [r for r in rows if r["effects"]["clean"]]
    dirty = [r for r in rows if not r["effects"]["clean"]]
    lines = [
        "",
        _t("toolrisk.analyze.title"),
        _t("toolrisk.analyze.summary", clean=len(clean), total=len(rows)),
    ]
    by_cat = {}
    for r in dirty:
        for c in r["effects"]["categories"]:
            by_cat.setdefault(c, []).append(r["name"])
    for cat in sorted(by_cat, key=lambda c: ("W", "N", "P", "S", "X",
                                             "UNRESOLVED", "UNRESOLVED-EXT").index(c)):
        lines.append(_t("toolrisk.analyze.category_row",
                        label=_CAT_LABELS.get(cat, cat), n=len(by_cat[cat])))
    lines.append("")
    lines.append(_t("toolrisk.analyze.section_clean"))
    for r in clean:
        lines.append(_t("toolrisk.census.tool_line", name=r["name"],
                        module=r["module"] or "?",
                        loc="%s:%s" % (r["file"], r["line"]),
                        desc=r["description"]))
    return "\n".join(lines)


# ── 只不可解析队列的三态收敛（--triage）──────────────────────────────────
#
# 目的：把「静态分析只看到 UNRESOLVED、没有已证实副作用」的工具单独拎出来，
# 按“为什么判不了”分组，并给出复核后的新基线。分组口径：
#   - module_load_failed   模块加载失败（拿不到实现）
#   - dynamic_registration 同一 file:line 注册了多个名字（装饰器/循环动态注册）
#   - external_shell       实现落在平台能力层（capabilities/host）、adb / UIA、
#                          系统选择器等外部命令包装上
#   - source_unresolved    源码可读，但调用的本地别名/动态导入目标拼不出名字
#   - other                其余无法归因
# 这些标签只用于 CLI 诊断输出，不是界面文案；公共 i18n 文件本轮冻结，
# 因此不新增 i18n key（见 outputs/I18N-KEYS.md）。
_TRIAGE_GROUPS = ("module_load_failed", "dynamic_registration",
                  "external_shell", "source_unresolved", "other")
_TRIAGE_LABELS = {
    "module_load_failed": "模块加载失败",
    "dynamic_registration": "装饰器参数动态",
    "external_shell": "外部 shell 包装",
    "source_unresolved": "源码可读但名字拼不出",
    "other": "其他",
}
_EXTERNAL_SHELL_MODULES = (
    "xlly_harness.capabilities.host",
    "xlly_harness.tools.android_uia",
    "xlly_harness.tools.media_picker",
)
_ONLY_UNRESOLVED = {"UNRESOLVED", "UNRESOLVED-EXT"}
_PROVEN_EFFECTS = {"W", "N", "P", "S", "X"}


def _only_unresolved(row):
    """该工具是否属于「未登记 + 只有 UNRESOLVED、无已证实副作用」队列。"""
    eff = row.get("effects") or {}
    cats = set(eff.get("categories") or [])
    return (row.get("bucket") == "unregistered"
            and not eff.get("clean", True)
            and bool(cats) and cats <= _ONLY_UNRESOLVED)


def _triage_group(row, rows, load_failed):
    name = row["name"]
    if name in load_failed:
        return "module_load_failed"
    loc = (row.get("file") or "", row.get("line") or 0)
    if loc[0] and loc[1]:
        same = sum(1 for r in rows
                   if (r.get("file") or "", r.get("line") or 0) == loc)
        if same >= 2:
            return "dynamic_registration"
    module = row.get("module") or ""
    if any(module == m or module.startswith(m + ".") for m in _EXTERNAL_SHELL_MODULES):
        return "external_shell"
    if not (row.get("effects") or {}).get("evidence"):
        return "other"
    return "source_unresolved"


def triage(data, source=None):
    """返回复核队列分组 + 新基线。

    source 给定时（--triage-from），用它作为「本轮开工前的队列快照」做分组，
    这样登记收敛之后仍能复现原始 121 个的分组数量；基线始终取当前实测值。
    """
    rows = data["tools"]
    qrows = (source or data)["tools"]
    load_failed = data.get("load_failed") or {}
    queue = [r for r in qrows if _only_unresolved(r)]
    groups = {g: [] for g in _TRIAGE_GROUPS}
    for r in queue:
        groups[_triage_group(r, qrows, load_failed)].append(r)
    current_queue = [r for r in rows if _only_unresolved(r)]
    unregistered = [r for r in rows if r["bucket"] == "unregistered"]
    next_batch = [r for r in unregistered
                  if set((r.get("effects") or {}).get("categories") or [])
                  & _PROVEN_EFFECTS]
    total = data["total"]
    return {
        "queue_total": len(queue),
        "queue_remaining": len(current_queue),
        "groups": {g: [r["name"] for r in v] for g, v in groups.items()},
        "group_counts": {g: len(v) for g, v in groups.items()},
        "baseline": {
            "total": total,
            "safe": data["counts"]["safe"],
            "other": data["counts"]["other"],
            "unregistered": data["counts"]["unregistered"],
            "safe_pct": data["coverage_safe_pct"],
            "queue_remaining": len(current_queue),
            "next_batch": len(next_batch),
            "stale_tool_risk": len(data["stale"]["tool_risk"]),
            "stale_readonly": len(data["stale"]["readonly"]),
        },
    }


def render_triage(data, source=None):
    t = triage(data, source)
    lines = ["", "[tool-risk triage] queue=%d remaining=%d" % (
        t["queue_total"], t["queue_remaining"])]
    for g in _TRIAGE_GROUPS:
        lines.append("  %-22s %3d  %s" % (
            g, t["group_counts"][g], _TRIAGE_LABELS[g]))
    for g in _TRIAGE_GROUPS:
        names = t["groups"][g]
        if not names:
            continue
        lines.append("")
        lines.append("[%s] %d" % (_TRIAGE_LABELS[g], len(names)))
        for n in names:
            r = next(x for x in data["tools"] if x["name"] == n)
            lines.append("  %-34s %-44s %s:%s" % (
                n, r["module"] or "?", r["file"] or "?", r["line"] or "?"))
    b = t["baseline"]
    lines.extend([
        "",
        "[baseline] total=%d safe=%d (%.1f%%) other=%d unregistered=%d" % (
            b["total"], b["safe"], b["safe_pct"], b["other"], b["unregistered"]),
        "[baseline] queue_remaining=%d next_batch(已证实副作用未登记)=%d" % (
            b["queue_remaining"], b["next_batch"]),
        "[baseline] stale tool_risk=%d readonly=%d" % (
            b["stale_tool_risk"], b["stale_readonly"]),
    ])
    return "\n".join(lines)


def render(data):
    counts = data["counts"]
    lines = [
        _t("toolrisk.census.title"),
        "=" * 48,
        _t("toolrisk.census.data_root", path=data["data_root"]),
        _t("toolrisk.census.total", n=data["total"]),
        _t("toolrisk.census.explicit_safe", n=counts["safe"]),
        _t("toolrisk.census.explicit_other", n=counts["other"]),
        _t("toolrisk.census.unregistered", n=counts["unregistered"]),
        _t("toolrisk.census.coverage", pct=data["coverage_safe_pct"]),
        _t("toolrisk.census.provenance",
           both=data["safe_provenance"]["both"],
           risk_only=data["safe_provenance"]["tool_risk_only"],
           readonly_only=data["safe_provenance"]["readonly_only"]),
        _t("toolrisk.census.load_failed", n=len(data["load_failed"])),
        _t("toolrisk.census.stale",
           risk=len(data["stale"]["tool_risk"]),
           readonly=len(data["stale"]["readonly"])),
        "",
        _t("toolrisk.census.section.module"),
    ]
    for mod, g in data["modules"].items():
        lines.append(_t("toolrisk.census.module_row", module=mod, total=g["total"],
                        safe=g["safe"], other=g["other"],
                        unregistered=g["unregistered"]))
    for bucket, key in (("unregistered", "toolrisk.census.section.unregistered"),
                        ("other", "toolrisk.census.section.other"),
                        ("safe", "toolrisk.census.section.safe")):
        lines.append("")
        lines.append(_t(key))
        for r in data["tools"]:
            if r["bucket"] != bucket:
                continue
            loc = "%s:%s" % (r["file"], r["line"]) if r["line"] else (r["file"] or "?")
            lines.append(_t("toolrisk.census.tool_line", name=r["name"],
                            module=r["module"] or "?", loc=loc,
                            desc=r["description"]))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="tool risk registration census")
    ap.add_argument("--json", default="", help="write full census JSON to this path")
    ap.add_argument("--analyze", action="store_true",
                    help="静态遍历每个工具的调用图，输出副作用取证")
    ap.add_argument("--triage", action="store_true",
                    help="输出「仅不可解析」复核队列的分组与新基线（隐含 --analyze）")
    ap.add_argument("--triage-json", default="",
                    help="把 triage 结果写到这个 JSON 路径")
    ap.add_argument("--triage-from", default="",
                    help="用开工前的普查 JSON 快照做队列分组（基线仍取当前实测）")
    args = ap.parse_args(argv)

    data = collect()
    source = None
    if args.triage and args.triage_from:
        p = args.triage_from
        if not os.path.isabs(p):
            p = os.path.join(ROOT, p)
        with open(p, encoding="utf-8") as f:
            source = json.load(f)
    if args.analyze or args.triage:
        analyze_rows(data["tools"])
    print(render(data))
    if args.analyze:
        print(render_analysis(data))
    if args.triage:
        print(render_triage(data, source))
        if args.triage_json:
            out = args.triage_json
            if not os.path.isabs(out):
                out = os.path.join(ROOT, out)
            os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
            with open(out, "w", encoding="utf-8") as f:
                json.dump(triage(data, source), f, ensure_ascii=False, indent=2)
            print("[triage] json -> %s" % out)
    if args.json:
        out = args.json
        if not os.path.isabs(out):
            out = os.path.join(ROOT, out)
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(_t("toolrisk.census.json_written", path=out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
