# -*- coding: utf-8 -*-
"""数据根环境变量的静态审计：`tests/` 里不许用 `environ.setdefault` 决定落盘位置。

由来（2026-11-07）：
    `os.environ.setdefault("XLLY_DATA", tempfile.mkdtemp(...))` 有两个独立后果，
    **不许合并成一个"泄漏"来讲**：

    1) **污染**：`run_tests.bat:36` 恒设 `XLLY_DATA` 指向共享沙箱，`setdefault`
       不覆盖已有值 —— 于是测试把 `goal_state.json` 等真实产物写进共享根/真实根。
       （实测：ctrl_c 用例把 `selfdrive.armed=true` + `GOAL_PAUSED` 留在真实根。）
    2) **孤儿**：`setdefault` 的实参**先求值**。键已存在时 `mkdtemp()` 照样执行，
       目录建出来却永远不被使用。改也不是、留也不是的空目录就是这么来的。

    改成强制赋值后：
      · 污染消失（目录一定被用上）；
      · **孤儿消失**（不再"白建"）；
      · **泄漏不减**——目录仍然不清理，只是从"白建的孤儿"变成"用过就扔的垃圾"。
        （所以"改完目录还在"不是修复无效，是这件事本来就不负责回收。）

    另：425 次调用与 285 个未跟踪目录是**两个不同分母**（全仓 `.py` 口径 vs
    `runtime\\tmp` 未跟踪口径），只能作机制推断，**不能相减对账**。

判据（主护栏）：
    违规 = `tests/**/*.py` 中 `Call(attr="setdefault", value=<os.environ|environ>)`
           且第一个实参是字面量且在 `ROOT_KEYS` 内。
    合法 = `os.environ["X"] = ...` 强制赋值（含 `.update({...})`）；
           子进程 `env=` 字典显式传入不在进程全局，天然不被本判据命中。
    另记两桶：`unknown`（键不是字面量，防"换个写法绕过去"）、
              `parse_failed`（读不了/解析不了的文件，防"看起来扫过其实漏了"）。

判据（辅护栏）：
    文件里出现 `run_selfdrive(` / `save_state(` / 字面 `goal_state.json`
    ⇒ 必须在同一文件里出现 `os.environ["XLLY_DATA"] = tempfile.mkdtemp(`。
    不接受 `os.environ.get("XLLY_DATA") or tempfile.mkdtemp(...)` ——
    它语法合法、语义等于 `setdefault`，正是要堵的后门。
"""
import ast
import io
import os
import re

#: 决定落盘位置的环境变量。判据是「值决定写到哪里」，不是「名字长得像 XLLY」。
ROOT_KEYS = frozenset({
    "XLLY_DATA", "XLLY_HOME",
    "TEMP", "TMP", "TMPDIR",
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
})

#: 辅护栏：会写目标状态的调用名（**精确**匹配，`B._save_state` 不算）。
GOAL_WRITE_CALLS = ("run_selfdrive", "save_state")
#: 辅护栏：与 `goal_state.json` 字面量配对才成立的"真实写入原语"。
WRITE_PRIMITIVES = ("open", "unlink", "remove", "dump")

#: 辅护栏唯一接受的形态（一）：强制指向一个新建私有目录（允许跨行）。
FORCED_PRIVATE_RE = re.compile(
    r"os\.environ\s*\[\s*[\"']XLLY_DATA[\"']\s*\]\s*=\s*tempfile\.mkdtemp\s*\(")
#: 辅护栏唯一接受的形态（二）：B 类——父进程自建 mkdtemp 沙箱，
#: 通过子进程 `env=` 字典显式传入（`{"XLLY_DATA": sb}` / `env.update({...})`）。
SUBPROCESS_ENV_RE = re.compile(r"[\"']XLLY_DATA[\"']\s*:")
PRIVATE_MKDTEMP_RE = re.compile(r"tempfile\.mkdtemp\s*\(")


def _has_private_root(src):
    if FORCED_PRIVATE_RE.search(src):
        return True
    return bool(SUBPROCESS_ENV_RE.search(src) and PRIVATE_MKDTEMP_RE.search(src))


def _is_environ(node):
    """`os.environ` 或 `from os import environ` 两种写法都算。"""
    if isinstance(node, ast.Attribute):
        return (isinstance(node.value, ast.Name) and node.value.id == "os"
                and node.attr == "environ")
    return isinstance(node, ast.Name) and node.id == "environ"


def _is_setdefault(node):
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    return (isinstance(f, ast.Attribute) and f.attr == "setdefault"
            and _is_environ(f.value))


def scan_source(src, filename="<sample>"):
    """扫一段源码。返回 items / unknown / parse_failed 三桶，便于自检复用。"""
    items, unknown, parse_failed = [], [], []
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        parse_failed.append({"file": filename,
                             "line": getattr(exc, "lineno", 0) or 0,
                             "error": "%s: %s" % (type(exc).__name__, exc)})
        return {"items": items, "unknown": unknown,
                "parse_failed": parse_failed}

    for node in ast.walk(tree):
        if not _is_setdefault(node) or not node.args:
            continue
        key = node.args[0]
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            if key.value in ROOT_KEYS:
                items.append({"file": filename, "line": node.lineno,
                              "key": key.value})
        else:
            unknown.append({"file": filename, "line": node.lineno,
                            "expr": ast.get_source_segment(src, key) or "?"})
    return {"items": items, "unknown": unknown, "parse_failed": parse_failed}


def _iter_tests(root):
    base = os.path.join(root, "tests")
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames
                             if d not in ("__pycache__", ".pytest_cache"))
        for name in sorted(filenames):
            if name.endswith(".py"):
                yield os.path.join(dirpath, name)


def _read(path):
    return io.open(path, encoding="utf-8-sig", errors="replace").read()


def scan(root):
    """扫 `root/tests/**/*.py`。`scanned` 是护栏"没扫空"的证据。"""
    items, unknown, parse_failed = [], [], []
    scanned = 0
    for path in _iter_tests(root):
        scanned += 1
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        result = scan_source(_read(path), rel)
        items.extend(result["items"])
        unknown.extend(result["unknown"])
        parse_failed.extend(result["parse_failed"])
    items.sort(key=lambda x: (x["file"], x["line"]))
    return {"items": items, "unknown": unknown,
            "parse_failed": parse_failed,
            "scanned": scanned, "count": len(items)}


def _call_name(call):
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _docstring_ids(tree):
    """模块/类/函数的第一条字符串常量是 docstring，不是"写盘证据"。"""
    ids = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.FunctionDef,
                                 ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = getattr(node, "body", [])
        if not body or not isinstance(body[0], ast.Expr):
            continue
        value = body[0].value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            ids.add(id(value))
    return ids


def _opens_for_write(call):
    """`open(p, "w")` / `io.open(p, mode="a")`；只读的 `open(p)` 不算。"""
    mode = None
    if len(call.args) >= 2 and isinstance(call.args[1], ast.Constant):
        mode = call.args[1].value
    for keyword in call.keywords:
        if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
            mode = keyword.value.value
    return isinstance(mode, str) and any(ch in mode for ch in "wax+")


def scan_goal_writers(root):
    """辅护栏：会写目标状态的测试，必须自己把 XLLY_DATA 强制指向私有 mkdtemp。

    判据走 AST 而不是子串：
      · docstring 里提到 `goal_state.json` 不算证据（`danger_false_positive_test`）；
      · `B._save_state` 与 `save_state` 是两回事（`behavior_test`）；
      · `goal_state.json` 必须与**写入原语**（写模式 open / unlink / remove / dump）
        同文件出现才算，纯读取不算（`goal_real_e2e_test`）。
    """
    found = []
    for path in _iter_tests(root):
        src = _read(path)
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue          # 解析失败由主审计的 parse_failed 桶记账
        docs = _docstring_ids(tree)
        reasons, lines = set(), []
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and node.value == "goal_state.json"
                    and id(node) not in docs):
                lines.append((node.lineno, "goal_state.json"))
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name in GOAL_WRITE_CALLS:
                reasons.add(name)
                lines.append((node.lineno, name))
            if name in WRITE_PRIMITIVES:
                if name in ("unlink", "remove", "dump") or _opens_for_write(node):
                    lines.append((node.lineno, "write:" + name))
        has_literal = any(reason == "goal_state.json" for _, reason in lines)
        has_write = any(reason.startswith("write:") for _, reason in lines)
        if has_literal and has_write:
            reasons.add("goal_state.json")
        if not reasons or _has_private_root(src):
            continue
        line = min((n for n, r in lines if r in reasons or r.startswith("write:")),
                   default=0)
        found.append({"file": os.path.relpath(path, root).replace(os.sep, "/"),
                      "line": line, "markers": sorted(reasons)})
    found.sort(key=lambda x: (x["file"], x["line"]))
    return found


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    result = scan(root)
    writers = scan_goal_writers(root)

    print("[ROOT_ENV_SETDEFAULT] HITS=%d SCANNED=%d UNKNOWN=%d PARSE_FAILED=%d"
          % (result["count"], result["scanned"], len(result["unknown"]),
             len(result["parse_failed"])))
    for item in result["items"]:
        print("  %s:%d  %s" % (item["file"], item["line"], item["key"]))
    for item in result["unknown"]:
        print("  [unknown] %s:%d  %s"
              % (item["file"], item["line"], item["expr"]))
    for item in result["parse_failed"]:
        print("  [parse-failed] %s:%d  %s"
              % (item["file"], item["line"], item["error"]))

    print("[GOAL_WRITER_SHARED_ROOT] HITS=%d" % len(writers))
    for item in writers:
        print("  %s:%d  %s"
              % (item["file"], item["line"], ",".join(item["markers"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
