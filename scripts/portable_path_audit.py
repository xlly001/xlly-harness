# -*- coding: utf-8 -*-
"""便携正确性审计：有没有把**持久数据**写到盘外（不在数据根下）。

本项目的原则是"U 盘随身"：数据跟着盘走。于是下面这些写法都可疑：
  · 绝对路径字面量：`/tmp/...`、`/var/...`、`/sdcard/...`、`/data/data/...`、
    `C:\\...`、`/home/...`、`~/...` —— 只要落在**数据根之外**；
  · 把"临时目录"当**持久**目录用（`tempfile.gettempdir()` 存状态）；
  · 不用 `config.ROOT_DIR` / `XLLY_DATA` 就直接拼路径。

口径（第一版就要**准**，不然只会逼人加白名单）：
  · 只看 **AST 里的值**（字符串常量 / 拼接），注释与 docstring 不算；
  · 同一表达式里出现 `ROOT_DIR` / `XLLY_DATA` / `config` 的，算"已经问过数据根"→ 不算问题；
  · `tempfile.*` 明确是临时用途 → 不算问题（但会单列，便于人看）；
  · 目标名或所在函数名带 dir/path/file/root/db/log 等"持久"语义 → 优先报。

用法：python scripts/portable_path_audit.py [--json]
"""
import ast
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 看上去是"盘外绝对路径"的字符串
_OUTSIDE = re.compile(r"^(?:[A-Za-z]:[\\/]|/(?:tmp|var|sdcard|data|home|usr|opt|etc|mnt)"
                      r"|~[/\\])")
#: 持久语义的名字（命中就优先报）
_PERSIST = re.compile(r"(?i)(dir|path|file|root|db|log|store|snap|state|data)")
#: 明显是**只读搜索/黑名单**的名字（不是写数据 → 不报）
_READONLY = re.compile(r"(?i)(paths|candidates|black|block|deny|forbid|search|_exe|exe_"
                       r"|apps|browsers?|editors?|system_dirs|sys_paths|deny_paths|rish)")
#: 已经问过数据根的记号
_ROOTED = ("ROOT_DIR", "XLLY_DATA", "cfg.ROOT", "config.ROOT")


def _rel(p):
    """相对路径（**跨盘时 relpath 会抛 ValueError** —— 自测用的临时文件在 C: 盘就踩到了，
    与 `silent_swallow_audit` 第 28 轮同一个坑）。"""
    try:
        return os.path.relpath(p, ROOT).replace(os.sep, "/")
    except ValueError:
        return p.replace(os.sep, "/")


def _strings(node, src):
    """这个表达式里出现的字符串常量（AST 值，不含注释/docstring）。"""
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
    return out


def _owning_func(tree):
    parents = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parents[c] = n

    def owner(node):
        cur, name = node, ""
        while cur is not None:
            p = parents.get(cur)
            if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = p.name
                break
            cur = p
        return name

    def in_except(node):
        """是不是在 except 兜底里 —— `except: root = expanduser("~/.xlly_harness")`
        是本项目的**标准兜底写法**（优先数据根、取不到才退回），本来就对。"""
        cur = node
        while cur is not None:
            p = parents.get(cur)
            if isinstance(p, ast.ExceptHandler):
                return True
            cur = p
        return False

    return owner, in_except


#: 默认扫描（无参）的进程内缓存：树指纹 -> 结果。
#  守卫测试在同一进程里会连续调用多次 `scan()`（正式扫描 + 静默跳过自测），
#  每次都是 ~700 文件的读盘 + `ast.parse`。这里按「路径 + mtime + 大小」判定
#  是不是同一棵树，树一变就重算 —— 不改变任何判据，只是不重复做同一件事。
#  显式传 `paths`（自测用的坏文件）不走缓存，保证每次真读。
_CACHE = {}


def _default_tree():
    """默认扫描树：(排序后的文件列表, 指纹)。"""
    base = os.path.join(ROOT, "xlly_harness")
    files, marks = [], []
    for dp, dn, fn in os.walk(base):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            if f.endswith(".py"):
                p = os.path.join(dp, f)
                files.append(p)
                try:
                    st = os.stat(p)
                    marks.append((p, st.st_mtime_ns, st.st_size))
                except OSError:
                    marks.append((p, -1, -1))
    marks.sort()
    return sorted(files), tuple(marks)


def _finish(hits, temp_uses, parse_failed):
    hits.sort(key=lambda x: (not x["persistent"], x["file"], x["line"]))
    return {"count": len(hits), "items": hits, "temp_uses": len(temp_uses),
            "parse_failed": parse_failed}


def _scan_into(files, hits, temp_uses, parse_failed):
    for p in sorted(files):
        src = io.open(p, encoding="utf-8-sig", errors="replace").read()
        try:
            tree = ast.parse(src)
        except SyntaxError as _e_parse:
            # [2026-10-16 修·不许静默跳过] 解析不了要记账（BOM 事故的教训：
            # 整份文件隐形 = 审计"看起来扫过、其实漏了"）。
            parse_failed.append({"file": _rel(p),
                                 "why": str(_e_parse)[:80]})
            continue
        owner, in_except = _owning_func(tree)
        rel = _rel(p)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.Return, ast.AnnAssign)):
                continue
            if in_except(node):
                continue                      # 兜底写法（本来就对）
            val = getattr(node, "value", None)
            if val is None:
                continue
            # [2026-11-13 提速·粗筛] `get_source_segment` 会把整份源码 splitlines，
            # 是 O(文件长度) 的：848 个文件上它被调 70,498 次、独占 15.5s，
            # 而 `scan()` 全程 19.0s（探针实测）。这里先**只用 AST 值**判断
            # 「这个表达式有没有可能命中」，命中才去取源码片段。
            # 三处入口与判据保持原样：tempfile 临时用途、已问过数据根、盘外路径。
            strs = _strings(val, src)
            names = {n.id for n in ast.walk(val) if isinstance(n, ast.Name)}
            bad = [s for s in strs if _OUTSIDE.match(s)]
            if not (bad or "tempfile" in names
                    or (names & {"ROOT_DIR", "XLLY_DATA", "cfg", "config"})
                    or any("tempfile." in s for s in strs)):
                continue
            seg = ast.get_source_segment(src, val) or ""
            if "tempfile." in seg:
                temp_uses.append({"file": rel, "line": node.lineno,
                                  "code": " ".join(seg.split())[:90]})
                continue
            if any(k in seg for k in _ROOTED):
                continue                      # 已经问过数据根 → 正常
            if not bad:
                continue
            tgt = ""
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                tgt = node.targets[0].id
            fname = owner(node)
            if _READONLY.search(tgt) or _READONLY.search(fname):
                continue                      # 只读搜索/黑名单，不是写数据
            persistent = bool(_PERSIST.search(tgt) or _PERSIST.search(fname))
            hits.append({"file": rel, "line": node.lineno, "target": tgt,
                         "func": fname, "persistent": persistent,
                         "paths": bad[:2],
                         "code": " ".join(seg.split())[:100]})


def scan(paths=None):
    if paths:
        hits = []
        temp_uses = []
        parse_failed = []
        for base in paths:
            files = [base] if os.path.isfile(base) else []
            if not files:
                for dp, dn, fn in os.walk(base):
                    dn[:] = [d for d in dn if d != "__pycache__"]
                    files += [os.path.join(dp, f) for f in fn if f.endswith(".py")]
            _scan_into(files, hits, temp_uses, parse_failed)
        return _finish(hits, temp_uses, parse_failed)

    files, fingerprint = _default_tree()
    cached = _CACHE.get(fingerprint)
    if cached is None:
        hits = []
        temp_uses = []
        parse_failed = []
        _scan_into(files, hits, temp_uses, parse_failed)
        cached = _finish(hits, temp_uses, parse_failed)
        _CACHE.clear()
        _CACHE[fingerprint] = cached
    return cached


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    r = scan()
    if "--json" in argv:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print("可疑的盘外持久路径：%d 个（另有 %d 处用 tempfile，按临时用途先不报）"
          % (r["count"], r["temp_uses"]))
    print("\n=== 名字带持久语义（优先看）===")
    for x in [y for y in r["items"] if y["persistent"]]:
        print("  %-42s:%-5d %-16s %s" % (x["file"], x["line"], x["target"] or x["func"],
                                         x["code"][:62]))
    print("\n=== 其余（多半是命令里的示例路径，抽检）===")
    for x in [y for y in r["items"] if not y["persistent"]][:20]:
        print("  %-42s:%-5d %s" % (x["file"], x["line"], x["code"][:70]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
