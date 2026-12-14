#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四端启动器与版本一致性校验（R136.85 / T619）。

为什么需要它
------------
用户反复问「快捷启动是新版本不」「根目录下的四个启动器」，说明真正的痛点是
**启动器指到的代码 / 版本号是否与当前工作树一致**。一次版本不同步或一个启动器
指到旧脚本，用户启动的就是旧代码，所有开发都白做。本脚本把这件事变成一条命令。

只读，不改任何启动器：
  1. 四个根启动器各自实际调用哪个入口（链式解析，含 if 兜底分支）；
  2. 入口是否落在当前工作树 <root>/xlly-harness，且模块文件真实存在；
  3. 版本位（pyproject / __version__ / README / QUALITY.json）是否全部一致；
  4. 启动器链里若出现写死的版本号，与唯一源比对。

不判红的项（只列出来）：
  * `if exist` / `[ -f ]` 这类可选运行时、网关探测；
  * README 标注「未接线，勿用」的 launchers/start-macos.sh、start-termux.sh。

退出码：0 = 全绿；1 = 有漂移；2 = 用法/参数错误。
零第三方依赖，纯标准库，四端可跑。

用法：
  python scripts/check_launchers.py [--root <便携根>]
  python scripts/check_launchers.py --json
  python scripts/check_launchers.py --json-out <文件>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

# 四个根启动器（README「快速开始」表里的「根目录别名」列）
ROOT_LAUNCHERS = [
    ("windows", "启动-Windows.bat"),
    ("linux", "启动-Linux.sh"),
    ("macos", "启动-macOS.command"),
    ("termux", "启动-Termux.sh"),
]

# README 明说「未接线，勿用」的专用入口：只体检，不参与判红
EXTRA_LAUNCHERS = [
    ("macos-extra", "launchers/start-macos.sh"),
    ("termux-extra", "launchers/start-termux.sh"),
]

# README 第 29 行：启动器最终统一调 `python -m xlly_harness.cli.repl`
MAIN_ENTRY = "xlly_harness.cli.repl"

LAUNCHER_SUFFIXES = (".sh", ".bat", ".command")
DIR_ANCHORS = ("xlly-harness", "xlly_harness")

HEREDOC_RE = re.compile(r"<<-?\s*['\"]?([A-Za-z_]\w*)['\"]?")
ASSIGN_RE = re.compile(
    r"^\s*(?:export\s+)?(?:set\s+\"?)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
MODULE_RE = re.compile(r"(?:^|\s)-m\s+(xlly_harness(?:\.[A-Za-z_]\w*)+)")
IMPORT_RE = re.compile(r"\bimport\s+(xlly_harness(?:\.[A-Za-z_]\w*)+)")
SEMVER_RE = re.compile(r"\b(\d+\.\d+\.\d+)\b")
# 前后不能再贴数字/点：排除 127.0.0.1 这类 IP
XLLY_VER_RE = re.compile(r"(?<![\d.])0\.\d+\.\d+(?![\d.])")


# ------------------------------------------------------------------ 基础工具
def _read_lines(path: Path) -> list:
    """按 UTF-8 读，坏字节替换；批处理是 GBK，但路径是 ASCII，不受影响。"""
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _module_file(harness: Path, module: str):
    """`xlly_harness.cli.repl` → 真实文件（模块或包），找不到返回 None。"""
    base = harness
    for part in module.split("."):
        base = base / part
    py = base.with_suffix(".py")
    if py.is_file():
        return py
    pkg = base / "__init__.py"
    if pkg.is_file():
        return pkg
    return None


def _norm_sep(raw: str) -> str:
    """批处理路径在 POSIX 上也能查：把反斜杠统一成当前分隔符。"""
    if os.sep == "/":
        return raw.replace("\\", "/")
    return raw.replace("/", "\\")


def _resolve_path(raw: str, base: Path):
    """把引用解析成绝对路径；无法判定（外盘、变量残留）返回 None。"""
    raw = (raw or "").strip().strip('"').strip("'")
    if not raw:
        return None
    if re.match(r"^[A-Za-z]:[\\/]", raw):
        if os.sep == "/":
            return None          # POSIX 上无法校验 Windows 盘符路径
        p = Path(raw)
    elif raw.startswith("\\\\") or raw.startswith("//"):
        return None              # UNC 共享，超出工作树
    elif raw.startswith("/"):
        p = Path(_norm_sep(raw))
    elif raw.startswith("~"):
        return None
    else:
        p = Path(base) / _norm_sep(raw)
    try:
        return Path(os.path.normpath(str(p)))
    except (OSError, ValueError):
        return None


def _looks_like_path(s: str) -> bool:
    s = (s or "").strip()
    if not s or len(s) > 240:
        return False
    if "://" in s or s.startswith("-"):
        return False
    if any(ch in s for ch in ("*", "?", "|", ">", "<", "=", "(", ")")):
        return False
    if " " in s or "\t" in s:
        # 只接受「带空格但明确是脚本」的少数情况；启动器里目前没有
        return s.endswith(LAUNCHER_SUFFIXES)
    if s.lower().endswith(LAUNCHER_SUFFIXES + (".py",)):
        return True
    return "/" in s or "\\" in s


def _is_anchor(path) -> bool:
    """是不是「启动器/包目录」级别的关键引用（决定链是否能走下去）。"""
    if path is None:
        return False
    if path.suffix.lower() in LAUNCHER_SUFFIXES:
        return True
    return path.name.lower() in DIR_ANCHORS


def _skip_line(line: str) -> bool:
    st = line.strip()
    if not st:
        return True
    low = st.lower()
    if st.startswith("#") or low.startswith("rem"):
        return True
    if low.startswith(("echo ", "printf ", "title ", "@echo", "setlocal",
                       "goto ", "cls", "choice ", "read ")):
        return True
    if st.startswith(":"):
        return True
    return False


def _heredoc_start(line: str):
    m = HEREDOC_RE.search(line)
    return m.group(1) if m else None


# ------------------------------------------------------------------ 变量展开
def _expand_shell(text: str, variables: dict, cwd: Path) -> str:
    here = variables.get("__HERE__", "")
    text = text.replace('$(dirname "$0")', here).replace("$(dirname $0)", here)

    def cd_pwd(m):
        target = m.group(1)
        p = _resolve_path(target, cwd)
        return str(p) if p else m.group(0)

    text = re.sub(
        r"\$\(cd\s+\"([^\"]+)\"\s*(?:2>/dev/null\s*)?&&\s*pwd(?:\s+-P)?\)",
        cd_pwd, text)
    text = re.sub(
        r"\$\(cd\s+(\.\.?)\s*&&\s*pwd(?:\s+-P)?\)",
        lambda m: str(_resolve_path(m.group(1), cwd) or m.group(0)), text)

    def var(m):
        name = m.group(1) or m.group(2)
        return variables.get(name, m.group(0))

    return re.sub(r"\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)", var, text)


def _expand_batch(text: str, variables: dict, cwd: Path) -> str:
    sep = "\\" if os.name == "nt" else "/"
    text = re.sub(r"%~dp0", lambda m: variables["__HERE__"] + sep, text,
                  flags=re.I)
    text = re.sub(r"%CD%", lambda m: str(cwd), text, flags=re.I)

    def var(m):
        return variables.get(m.group(1), m.group(0))

    return re.sub(r"%([A-Za-z_]\w*)%", var, text)


def _assignment(line: str):
    m = ASSIGN_RE.match(line)
    if not m:
        return None, None
    name, rest = m.group(1), m.group(2).strip()
    # 只取值本身：`ROOT="..." || { ...; }` 不能被整行当成值
    if rest.startswith('"'):
        end = rest.find('"', 1)
        val = rest[1:end] if end != -1 else rest[1:]
    elif rest.startswith("'"):
        end = rest.find("'", 1)
        val = rest[1:end] if end != -1 else rest[1:]
    else:
        m2 = re.match(r"([^\s;&|]+)", rest)
        val = m2.group(1) if m2 else ""
    return name, val.strip()


# ------------------------------------------------------------------ 单文件解析
def _parse_launcher(path: Path, root: Path) -> dict:
    """解析一个启动脚本：引用、入口模块、路径风格、可疑版本字面量。"""
    lines = _read_lines(path)
    cwd = path.parent
    variables = {"__HERE__": str(path.parent)}
    popd_stack = []
    refs, modules, imports, literals = [], [], [], []
    cond_pythonpath = []
    heredoc = None
    recent = []

    for no, raw in enumerate(lines, 1):
        if heredoc:
            if raw.strip() == heredoc:
                heredoc = None
            continue
        marker = _heredoc_start(raw)
        if marker and ("<<" in raw):
            heredoc = marker
            continue
        if _skip_line(raw):
            continue

        is_batch = path.suffix.lower() in (".bat", ".cmd")
        text = (_expand_batch(raw, variables, cwd) if is_batch
                else _expand_shell(raw, variables, cwd))

        # 先更新 cwd，同一行后面的相对引用才落在正确目录
        cwd, popd_stack = _update_cwd(text, cwd, is_batch, popd_stack)

        name, rhs = _assignment(text)
        if name and rhs and "$" not in rhs and "%" not in rhs:
            if not any(ch in rhs for ch in (";", " ", "|", "&")):
                val = _resolve_path(rhs, cwd)
                if val is not None:
                    variables[name] = str(val)

        # 入口模块（-m xlly_harness.* / import xlly_harness.*）
        for m in MODULE_RE.finditer(text):
            modules.append({"module": m.group(1), "line": no,
                            "source": _rel(root, path)})
        for m in IMPORT_RE.finditer(text):
            imports.append({"module": m.group(1), "line": no,
                            "source": _rel(root, path)})

        # 路径引用：引号串 + 命令位置的裸 token
        candidates = []
        for m in re.finditer(r"\"([^\"\n]+)\"|'([^'\n]+)'", raw):
            candidates.append(m.group(1) or m.group(2))
        for m in re.finditer(
                r"\b(?:exec\s+bash|exec\s+sh|bash|sh|call)\s+([^\s;&|()]+)",
                raw):
            candidates.append(m.group(1))

        in_optional = _in_optional_block(recent)
        for token in candidates:
            if not _looks_like_path(token):
                continue
            expanded = (_expand_batch(token, variables, cwd) if is_batch
                        else _expand_shell(token, variables, cwd))
            if "$" in expanded or "%" in expanded:
                continue              # 变量没解析出来，不猜
            resolved = _resolve_path(expanded, cwd)
            if resolved is None:
                continue
            style = _path_style(token)
            critical = _is_critical(raw, resolved, in_optional)
            exists = resolved.exists()
            refs.append({
                "line": no,
                "raw": token,
                "source": _rel(root, path),
                "resolved": str(resolved),
                "relative": _rel(root, resolved),
                "style": style,
                "critical": critical,
                # 只有真正执行（exec/call/bash）才算链的下一跳；
                # `if not exist` / `[ ! -f ]` 只判存在，不当作入口。
                "executes": _executes(raw),
                "exists": exists,
            })

        # 写死版本号（只认 0.x.y，避免把 python 3.12 / IP 算进来）
        for m in XLLY_VER_RE.finditer(raw):
            literals.append({"line": no, "value": m.group(0),
                             "source": _rel(root, path)})

        # 只有「未定义才设置」且无 else 兜底时，外部 PYTHONPATH 会抢在
        # 当前工作树前面 —— 这是真实存在的「跑到别的包」风险，只提示不判红。
        if re.match(r"^\s*if\s+not\s+defined\s+PYTHONPATH", text, re.I) \
                and "else" not in text.lower():
            cond_pythonpath.append({"line": no, "source": _rel(root, path)})

        recent.append(raw)
        if len(recent) > 3:
            recent.pop(0)

    return {
        "file": _rel(root, path),
        "refs": refs,
        "modules": modules,
        "imports": imports,
        "version_literals": literals,
        "conditional_pythonpath": cond_pythonpath,
    }


def _update_cwd(text: str, cwd: Path, is_batch: bool, popd_stack: list):
    """跟踪 cd / pushd / popd，让同一行的相对路径按真实 cwd 解析。"""
    if is_batch:
        for m in re.finditer(r"\b(pushd|popd|cd\s+/d)\s+(\"[^\"]*\"|'[^']*'|\S+)?",
                             text, flags=re.I):
            verb = m.group(1).lower()
            arg = (m.group(2) or "").strip().strip('"').strip("'")
            if verb == "popd":
                if popd_stack:
                    cwd = popd_stack.pop()
            elif arg:
                p = _resolve_path(arg, cwd)
                if p is not None:
                    if verb == "pushd":
                        popd_stack.append(cwd)
                    cwd = p
        return cwd, popd_stack

    m = re.search(r"(?:^|[;(]|&&)\s*cd\s+(\"[^\"]*\"|'[^']*'|[^\s;&|)]+)", text)
    if m:
        p = _resolve_path(m.group(1).strip().strip('"').strip("'"), cwd)
        if p is not None:
            cwd = p
    return cwd, popd_stack


def _in_optional_block(recent: list) -> bool:
    """`if exist X (` 块内的 call 是「有就用、没有就降级」，不算致命引用。"""
    for r in recent:
        if re.match(r"^\s*if\s+exist\b.*\(\s*$", r, flags=re.I):
            return True
        if re.match(r"^\s*if\s+\[\s*-[fd]\b.*;\s*then\s*$", r):
            return True
    return False


def _executes(line: str) -> bool:
    """这一行是否真的把脚本跑起来（决定启动链的下一跳）。"""
    low = line.lower()
    if re.search(r"\b(exec|call)\b", low):
        return True
    return bool(re.search(r"(?:^|[;&|(]\s*)(?:bash|sh)\s+", line))


def _is_critical(line: str, resolved: Path, in_optional: bool = False) -> bool:
    low = line.lower()
    # `exec` 是进程替换，永远是真入口，不能被 if 块降级
    if re.search(r"\bexec\b", low):
        return True
    if in_optional and not ("if not exist" in low or
                            re.search(r"\[\s*!\s*-[fd]\b", line)):
        return False
    # [2026-12-08] 单行 `if exist "<候选>" call ...` 与括号块同义：
    # 候选不存在时只是跳过，后面还有上级运行时/PATH 兜底。旧顺序先认 call
    # 导致 xlly.bat 第一候选（本地 winpython，实际不存在）被误报为致命缺失。
    # `if not exist` 不在此列：下面仍按锚点规则处理必需入口。
    if re.search(r"\bif\s+exist\b", low) and "if not exist" not in low:
        return False
    if re.search(r"\bcall\b", low):
        return True
    if "if not exist" in low:
        return _is_anchor(resolved)
    if re.search(r"\[\s*!\s*-[fd]\b", line):
        return _is_anchor(resolved)
    # 主执行路径：`bash ./xlly.sh` / `sh ...`
    if re.search(r"(?:^|[;&|(]\s*)(?:bash|sh)\s+", line):
        return True
    # ENTRY=/HARNESS= 这类委派变量
    m = ASSIGN_RE.match(line)
    if m and _is_anchor(resolved):
        return m.group(1).upper() in ("ENTRY", "CHECK", "HARNESS", "ROOT",
                                      "START", "LAUNCHER")
    return False


def _path_style(token: str) -> str:
    token = token.strip().strip('"').strip("'")
    if token.startswith(("$", "%")):
        return "var-rooted"
    if token.startswith(("/", "./", "../")) or re.match(r"^[A-Za-z]:", token):
        return "absolute" if token.startswith(("/",)) or re.match(
            r"^[A-Za-z]:", token) else "relative"
    return "relative"


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return str(path)


# ------------------------------------------------------------------ 版本位
def _version_positions(root: Path, harness: Path) -> list:
    """收集版本位；每项带 file/line/value/label。"""
    out = []

    def scan(file: Path, pattern: str, label: str, flags=0):
        lines = _read_lines(file)
        for no, line in enumerate(lines, 1):
            m = re.search(pattern, line, flags)
            if m:
                out.append({
                    "file": _rel(root, file),
                    "line": no,
                    "value": (m.group(1) or "").strip(),
                    "label": label,
                })
                return
        out.append({"file": _rel(root, file), "line": 0, "value": None,
                    "label": label + "（缺失）"})

    scan(harness / "pyproject.toml",
         r"^\s*version\s*=\s*[\"']([^\"']+)[\"']", "packaging/pyproject")
    scan(harness / "xlly_harness" / "__init__.py",
         r"^__version__\s*=\s*[\"']([^\"']+)[\"']", "package/__version__")
    scan(root / "README.md", r"当前版本[：:]\s*(\d+\.\d+\.\d+)", "README/当前版本")
    scan(root / "README.md", r"^#\s+.*?（v(\d+\.\d+\.\d+)）", "README/标题")
    scan(root / "docs" / "status" / "QUALITY.json",
         r"\"version\"\s*:\s*\"(\d+\.\d+\.\d+)\"", "QUALITY.json/version")
    return out


# ------------------------------------------------------------------ 主流程
def _analyze(root: Path) -> dict:
    harness = root / "xlly-harness"
    problems, warnings = [], []

    # 1) 版本位
    positions = _version_positions(root, harness)
    expected = next((p["value"] for p in positions
                     if p["label"] == "packaging/pyproject"), None)
    if not expected:
        problems.append({"code": "NO_VERSION_SOURCE",
                         "message": "xlly-harness/pyproject.toml 缺 version 字段",
                         "file": "xlly-harness/pyproject.toml", "line": 0})
    else:
        for pos in positions:
            if pos["value"] is None:
                problems.append({"code": "VERSION_MISSING",
                                 "message": "%s 缺版本位" % pos["label"],
                                 "file": pos["file"], "line": pos["line"]})
            elif pos["value"] != expected:
                problems.append({
                    "code": "VERSION_DRIFT",
                    "message": "%s = %s ≠ 唯一源 %s"
                               % (pos["label"], pos["value"], expected),
                    "file": pos["file"], "line": pos["line"]})
    # 根 pyproject 刻意不写 version（写成第二源要报红）
    root_py = _read_lines(root / "pyproject.toml")
    for no, line in enumerate(root_py, 1):
        if re.match(r"^\s*version\s*=", line):
            problems.append({
                "code": "SECOND_VERSION_SOURCE",
                "message": "根 pyproject.toml 出现 version 字段（第二版本源）",
                "file": "pyproject.toml", "line": no})

    # 2) 四端链路
    launchers = []
    for platform, rel in ROOT_LAUNCHERS:
        item = _analyze_launcher(root, harness, platform, rel)
        launchers.append(item)
        missing = [r for r in item["refs"] if r["critical"] and not r["exists"]]
        for r in missing:
            problems.append({
                "code": "MISSING_REF",
                "message": "%s 引用的 %s 不存在" % (r["source"], r["raw"]),
                "file": r["source"], "line": r["line"]})
        if item["main_entry_missing"]:
            evidence = item["module_records"][-1] if item["module_records"] else None
            problems.append({
                "code": "ENTRY_MISMATCH",
                "message": "%s 的链路没有落到主入口 %s（实际：%s）"
                           % (item["file"], MAIN_ENTRY,
                              ", ".join(item["entry_modules"]) or "无"),
                "file": evidence["source"] if evidence else item["file"],
                "line": evidence["line"] if evidence else 0})
        for mod in item["module_records"]:
            if _module_file(harness, mod["module"]) is None:
                problems.append({
                    "code": "MISSING_ENTRY_MODULE",
                    "message": "%s 引用的模块 %s 在 %s 下不存在"
                               % (mod["source"], mod["module"],
                                  _rel(root, harness)),
                    "file": mod["source"], "line": mod["line"]})
        for lit in item["version_literals"]:
            if expected and lit["value"] != expected:
                problems.append({
                    "code": "LAUNCHER_VERSION_DRIFT",
                    "message": "%s 写死版本 %s ≠ %s"
                               % (lit["source"], lit["value"], expected),
                    "file": lit["source"], "line": lit["line"]})
            elif expected:
                warnings.append({
                    "code": "LAUNCHER_VERSION_LITERAL",
                    "message": "%s 写死版本 %s（与唯一源一致，但建议派生）"
                               % (lit["source"], lit["value"]),
                    "file": lit["source"], "line": lit["line"]})
        for pp in item["conditional_pythonpath"]:
            warnings.append({
                "code": "PYTHONPATH_CONDITIONAL",
                "message": "%s 仅在 PYTHONPATH 未定义时指向工作树；"
                           "外部已定义时可能加载到非当前工作树的 xlly_harness"
                           % pp["source"],
                "file": pp["source"], "line": pp["line"]})

    # 3) 未接线的专用入口：只体检，不判红
    extras = []
    for platform, rel in EXTRA_LAUNCHERS:
        path = root / rel
        if not path.is_file():
            continue
        item = _analyze_launcher(root, harness, platform, rel)
        item["wired"] = False
        extras.append(item)
        for r in item["refs"]:
            if r["critical"] and not r["exists"]:
                warnings.append({
                    "code": "EXTRA_MISSING_REF",
                    "message": "%s（未接线）引用的 %s 不存在"
                               % (r["source"], r["raw"]),
                    "file": r["source"], "line": r["line"]})

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "root": str(root),
        "expected_version": expected,
        "version_positions": positions,
        "launchers": launchers,
        "extra_launchers": extras,
        "problems": _dedupe(problems),
        "warnings": _dedupe(warnings),
        "ok": not _dedupe(problems),
    }


def _dedupe(items: list) -> list:
    """同一条缺陷可能被多条链同时看到，按 (code,file,line,message) 去重。"""
    seen, out = set(), []
    for item in items:
        key = (item.get("code"), item.get("file"), item.get("line"),
               item.get("message"))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _analyze_launcher(root: Path, harness: Path, platform: str, rel: str):
    """递归解析一条启动链（深度 ≤ 6，按解析后的绝对路径去重）。"""
    start = root / rel
    visited, module_records, refs, literals = [], [], [], []
    cond_pythonpath = []

    def walk(path: Path, depth: int):
        if depth > 6:
            return
        key = str(path.resolve())
        if key in visited:
            return
        visited.append(key)
        parsed = _parse_launcher(path, root)
        refs.extend(parsed["refs"])
        literals.extend(parsed["version_literals"])
        module_records.extend(parsed["modules"])
        if parsed["modules"]:
            cond_pythonpath.extend(parsed["conditional_pythonpath"])
        for ref in parsed["refs"]:
            if not ref["executes"] or not ref["exists"]:
                continue
            target = Path(ref["resolved"])
            if target.suffix.lower() in LAUNCHER_SUFFIXES:
                walk(target, depth + 1)

    if start.is_file():
        walk(start, 0)

    # 去重保序
    seen = set()
    uniq_mods = []
    uniq_records = []
    for rec in module_records:
        if rec["module"] not in seen:
            seen.add(rec["module"])
            uniq_mods.append(rec["module"])
            uniq_records.append(rec)
    seen, uniq_lits = set(), []
    for lit in literals:
        k = (lit["source"], lit["line"], lit["value"])
        if k not in seen:
            seen.add(k)
            uniq_lits.append(lit)

    # 入口是否落在当前工作树：链里出现过 <root>/xlly-harness 或 harness 的入口脚本
    harness_entry = str((harness / "xlly.sh").resolve())
    harness_entry_bat = str((harness / "xlly.bat").resolve())
    in_tree = any(str(Path(v)) in (harness_entry, harness_entry_bat, str(harness))
                  for v in visited)
    styles = sorted({r["style"] for r in refs})

    return {
        "platform": platform,
        "file": rel,
        "exists": start.is_file(),
        "chain": [_rel(root, Path(v)) for v in visited],
        "entry_modules": uniq_mods,
        "module_records": uniq_records,
        "main_entry_missing": MAIN_ENTRY not in uniq_mods,
        "in_current_tree": in_tree,
        "path_styles": styles,
        "refs": refs,
        "version_literals": uniq_lits,
        "conditional_pythonpath": cond_pythonpath,
    }


# ------------------------------------------------------------------ 输出
def _print_human(data: dict) -> None:
    print("=== XLLY 四端启动器一致性校验 ===")
    print("根：%s" % data["root"])
    print("版本唯一源：%s" % (data["expected_version"] or "缺失"))
    print()
    print("平台      根启动器                路径风格        入口模块")
    print("-" * 78)
    for item in data["launchers"]:
        print("%-9s %-22s %-15s %s" % (
            item["platform"], item["file"],
            ",".join(item["path_styles"]) or "-",
            ", ".join(item["entry_modules"]) or "无"))
    print()
    print("版本位：")
    for pos in data["version_positions"]:
        mark = "ok" if pos["value"] == data["expected_version"] else "!!"
        print("  [%s] %-46s %s" % (
            mark, "%s:%s" % (pos["file"], pos["line"]), pos["value"]))
    print()
    if data["warnings"]:
        print("提示（不判红）：")
        for w in data["warnings"]:
            print("  - %s:%s %s" % (w["file"], w["line"], w["message"]))
        print()
    if data["problems"]:
        print("漂移 %d 处：" % len(data["problems"]))
        for p in data["problems"]:
            print("  [!!] %s:%s %s" % (p["file"], p["line"], p["message"]))
        print("[!!] 结论：不一致（红）")
    else:
        print("[ok] 结论：四端启动器与版本位全部一致（绿）")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="四端启动器与版本一致性校验")
    ap.add_argument("--root", default=None, help="便携根（默认脚本上两级）")
    ap.add_argument("--json", action="store_true", help="stdout 输出 JSON")
    ap.add_argument("--json-out", default=None, help="把 JSON 写到该文件")
    args = ap.parse_args(argv)

    if args.root:
        root = Path(args.root).resolve()
    else:
        here = Path(__file__).resolve()
        cand = here.parent.parent
        root = (cand.parent if (cand / "xlly_harness").is_dir() else cand)
        root = root.resolve()

    if not (root / "xlly-harness").is_dir():
        print("[!!] %s 下没有 xlly-harness/，不是便携根" % root)
        return 2

    data = _analyze(root)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        _print_human(data)
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        if not args.json:
            print("\n[*] JSON：%s" % out)
    return 0 if data["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
