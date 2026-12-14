# -*- coding: utf-8 -*-
"""按符号读取（2026-11-03 能力开发）：定位到函数/类，只读它那块代码。

在 `code_symbols`（outline）之上补「读块」：
  · Python 按缩进取块（含类体内方法；带前置装饰器）；
  · JS/TS/Vue/Go/Rust/Java/Kotlin 按花括号配平取块；
  · 同名多个 → 列出候选（行号/kind），传 line 精确读；
  · 找不到 → 给文件内相近符号建议（子串匹配，不做语义搜索）；
  · 行数/输出长度有上限，超限如实标注。
只读、无依赖；不做类型解析。
"""
from __future__ import annotations

import os

from .registry import tool
from .code_symbols import PATTERNS, scan_file

MAX_OUTPUT = 6000
DEFAULT_MAX_LINES = 200


def _ext(path):
    return os.path.splitext(path)[1].lower()


def _read_lines(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return None


def _indent(line):
    return len(line) - len(line.lstrip(" \t"))


def _py_block(lines, start, max_lines):
    """缩进块：从 start-1 行开始，遇到缩进 <= 起始缩进的非空行结束。"""
    i = start - 1
    if i < 0 or i >= len(lines):
        return None, None
    # 前置装饰器（同一缩进的 @ 连续行）
    begin = i
    ind = _indent(lines[i])
    j = i - 1
    while j >= 0 and lines[j].strip().startswith("@") \
            and _indent(lines[j]) == ind:
        begin = j
        j -= 1
    end = i
    for k in range(i + 1, len(lines)):
        ln = lines[k]
        if not ln.strip():
            end = k
            continue
        if _indent(ln) <= ind:
            break
        end = k
        if end - begin + 1 > max_lines:
            return begin, end
    return begin, min(end, begin + max_lines - 1)


def _brace_block(lines, start, max_lines):
    """花括号配平块（从 start 行起找第一个 {，数到配平）。"""
    i = start - 1
    if i < 0 or i >= len(lines):
        return None, None
    seen = False
    depth = 0
    end = i
    for k in range(i, len(lines)):
        s = lines[k]
        # 粗略跳过字符串里的括号（不追求完美；只影响提前/延后结束）
        clean = s.replace('\\"', "").replace("'{'", "").replace("'}'", "")
        depth += clean.count("{")
        if clean.count("{"):
            seen = True
        depth -= clean.count("}")
        end = k
        if seen and depth <= 0:
            break
        if k - i + 1 > max_lines:
            break
    return i, end


def _block(path, sym, max_lines):
    lines = _read_lines(path)
    if lines is None:
        return None
    ext = _ext(path)
    if ext == ".py":
        a, b = _py_block(lines, sym["line"], max_lines)
    else:
        a, b = _brace_block(lines, sym["line"], max_lines)
    if a is None:
        return None
    return {"start": a + 1, "end": b + 1,
            "code": lines[a:b + 1]}


def _suggestion(syms, name):
    near = [s for s in syms if str(name).lower() in str(s["name"]).lower()
            or str(s["name"]).lower() in str(name).lower()][:8]
    return near


def read(path="", name="", line=0, max_lines=DEFAULT_MAX_LINES):
    """读取一个符号的代码块；返回人读文本。"""
    base = os.path.abspath(str(path or ""))
    nm = str(name or "").strip()
    if not nm:
        return "[错误] 需要 name（符号名）"
    if not os.path.isfile(base):
        if os.path.isdir(base):
            return ("[错误] 这是目录：%s —— 先 code_symbols 看清单，再传具体文件"
                    % base)
        return "[错误] 文件不存在：%s" % base
    try:
        max_lines = max(5, min(int(max_lines or DEFAULT_MAX_LINES), 1000))
        want_line = int(line or 0)
    except (TypeError, ValueError):
        max_lines, want_line = DEFAULT_MAX_LINES, 0
    syms = scan_file(base)
    if not syms:
        return "[错误] 该文件没有可识别符号（扩展名 %s）" % _ext(base)
    same = [s for s in syms if s["name"] == nm]
    if want_line:
        same = [s for s in same if int(s["line"]) == want_line]
    if not same:
        near = _suggestion(syms, nm)
        if near:
            return ("[错误] 没找到符号 %r；相近的：\n%s"
                    % (nm, "\n".join("  %d %s %s" % (s["line"], s["kind"],
                                                     s["name"])
                                     for s in near)))
        return "[错误] 没找到符号：%r（用 code_symbols 看可用符号）" % nm
    if len(same) > 1:
        return ("[需要确认] 同名符号 %d 个，请传 line 指定：\n%s"
                % (len(same), "\n".join(
                    "  %d %s %s" % (s["line"], s["kind"], s["name"])
                    for s in same)))
    sym = same[0]
    blk = _block(base, sym, max_lines)
    if blk is None:
        return "[错误] 无法确定 %r 的代码块边界" % nm
    out = ["[符号] %s:%d %s %s（行 %d-%d%s）"
           % (os.path.basename(base), sym["line"], sym["kind"], nm,
              blk["start"], blk["end"],
              "，已截断" if blk["end"] - blk["start"] + 1 >= max_lines else "")]
    for off, text in enumerate(blk["code"], start=blk["start"]):
        out.append("%5d| %s" % (off, text))
    text = "\n".join(out)
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT - 20] + "\n…（输出已截断）"
    return text


@tool("read_symbol",
      "按符号名读取代码块（函数/类/方法），返回带行号的源码，避免整文件读入。"
      "path 必须是具体文件（目录先用 code_symbols）；同名多个会要求传 line；"
      "找不到会给相近符号建议。只做缩进/花括号边界，不做类型解析；"
      "max_lines 默认 200，超限如实标注。",
      {"path": {"type": "string"},
       "name": {"type": "string"},
       "line": {"type": "integer"},
       "max_lines": {"type": "integer"}},
      ["path", "name"])
def _read_symbol_tool(path="", name="", line=0, max_lines=DEFAULT_MAX_LINES):
    try:
        return read(path, name, line=line, max_lines=max_lines)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 读取符号失败：%s: %s" % (type(e).__name__, e)
