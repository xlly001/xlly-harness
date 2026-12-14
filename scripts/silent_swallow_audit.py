# -*- coding: utf-8 -*-
"""静默吞异常扫描：持久化路径上"出错了但谁都不知道"的 except。

口径（本项目的铁律是"失败必须说出口"）：
  一个 except 处理块如果**既不报（print）、也不记账（_qnote/note）、也不抛（raise）**，
  那它就是"静默吞掉"。允许的写法只有三种：
    ① 说出来：print / hook / _qnote / note(...)
    ② 抛出去：raise
    ③ 明确留痕：写 `.corrupt` 之类的留档调用
  只 `pass` / `return None` / `return False` / `continue` 就算候选。

用法：python scripts/silent_swallow_audit.py [--json] [路径...]
"""
import ast
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEAK = ("print", "_qnote", "note", "hook", "warn", "log", "raise", "stderr",
         "traceback", "_audit", "audit", "hook_emit")
# 明确"有意吞掉"的记号：注释里写了理由
OK_MARKERS = ("有意", "刻意", "best-effort", "尽力", "可忽略", "无所谓", "退出时",
              "关掉就行", "不值得", "无妨", "允许失败", "静默", "忽略")


def _rel(p):
    """相对路径（跨盘时 relpath 会抛 ValueError —— 自测脚本在 C: 盘就踩到了）。"""
    try:
        return os.path.relpath(p, ROOT).replace(os.sep, "/")
    except ValueError:
        return p.replace(os.sep, "/")


def _speaks_in(nodes):
    """一组语句里有没有"说出口"的迹象（打印/留痕/抛/返回带 why）。"""
    for n in nodes:
        for sub in ast.walk(n):
            if isinstance(sub, ast.Call):
                f = sub.func
                name = getattr(f, "id", None) or getattr(f, "attr", None) or ""
                if any(k in name.lower() for k in ("print", "note", "warn", "log",
                                                   "audit", "hook", "emit", "say")):
                    return True
            if isinstance(sub, ast.Raise):
                return True
            if isinstance(sub, ast.Return) and sub.value is not None:
                seg = ast.dump(sub.value)
                if any(k in seg for k in ("why", "reason", "err", "msg", "detail")):
                    return True
    return False


#: 写盘/落库助手的名字特征（本项目统一收口在 utils/io + 各处 _write_json/_save）
_WRITE_RE = ("save", "write", "atomic", "dump", "persist")


def write_shape_gaps(paths=None):
    """查"写失败值没人看"的地方 —— 失败有**两种形态**，只接一种就是漏。

    形态①：抛异常（由 except 兜住 → `silent_swallow_audit.scan()` 管）
    形态②：**返回假值/二元组**（`if not save_text(...)` / `ok, why = ...`）
    本轮就是靠人眼才发现自己只接了形态①（`_write_json` 返回 False 走的是提前 return），
    所以把形态②也做成可执行检查：

      · 形如 `if not <写函数>(...)` / `if <写函数>(...) is False` 的分支体里，
        必须有留痕（`_qnote`/print/raise/返回带 why）；
      · 形如 `ok, why = <写函数>(...)` 的，后面必须有人看 `ok`。
    """
    paths = paths or [os.path.join(ROOT, "xlly_harness", "storage"),
                      os.path.join(ROOT, "xlly_harness", "utils")]
    gaps = []
    parse_failed = []
    for base in paths:
        files = []
        if os.path.isfile(base):
            files = [base]
        else:
            for dp, dn, fn in os.walk(base):
                dn[:] = [d for d in dn if d != "__pycache__"]
                files += [os.path.join(dp, f) for f in fn if f.endswith(".py")]
        for p in sorted(files):
            src = io.open(p, encoding="utf-8-sig", errors="replace").read()
            try:
                tree = ast.parse(src)
            except SyntaxError as _e_parse:
                # [2026-10-16 修·不许静默跳过] 解析不了就记账（见 orphan_audit 的 BOM 事故：
                # 整份文件隐形会让审计给出"看起来扫过、其实漏了"的结论）。
                parse_failed.append({"file": _rel(p), "why": str(_e_parse)[:80]})
                continue
            rel = _rel(p)
            for node in ast.walk(tree):
                if not isinstance(node, ast.If):
                    continue
                # 条件里**所有**写函数调用都要看：`if not w(...)`、`if not a or not w(...)`、
                # `if w(...) is False` 都是同一件事（第一版只取 `not` 的单个操作数，
                # 于是 `if not p or not _write_json(...)` 这种写法全被漏掉 → 假阴性 0 个）。
                calls = [c for c in ast.walk(node.test) if isinstance(c, ast.Call)
                         and any(k in ((getattr(c.func, "id", None)
                                        or getattr(c.func, "attr", None) or "").lower())
                                 for k in _WRITE_RE)]
                if not calls:
                    continue
                if _speaks_in(node.body):
                    continue
                fname = (getattr(calls[0].func, "id", None)
                         or getattr(calls[0].func, "attr", None) or "")
                gaps.append({"file": rel, "line": node.lineno, "call": fname,
                             "code": " ".join((ast.get_source_segment(src, node) or
                                               "").split())[:110]})
            # 形态②之二：`ok, why = writer(...)` 之后没人看 ok（why 被丢掉）
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
                    continue
                tgts = node.targets[0]
                if not (isinstance(tgts, ast.Tuple) and len(tgts.elts) == 2):
                    continue
                cname = (getattr(node.value.func, "id", None)
                         or getattr(node.value.func, "attr", None) or "")
                if not any(k in cname.lower() for k in _WRITE_RE):
                    continue
                first = getattr(tgts.elts[0], "id", "")
                if not first:
                    continue
                fn_src = ast.get_source_segment(src, node) or ""
                # 同一函数里后面有没有 `if not <first>`
                seen_check = False
                for other in ast.walk(tree):
                    if isinstance(other, ast.If) and other.lineno > node.lineno:
                        for c in ast.walk(other.test):
                            if isinstance(c, ast.Name) and c.id == first:
                                seen_check = True
                if not seen_check:
                    gaps.append({"file": rel, "line": node.lineno,
                                 "call": cname + " -> " + first,
                                 "code": ("(ok, why) 解包后没人看 %s：" % first)
                                         + " ".join(fn_src.split())[:80]})
    return {"count": len(gaps), "items": gaps, "parse_failed": parse_failed}


def _handlers(tree):
    """产出 (所属函数名, 处理块)。所属函数名让判据能精确到"哪条路径"。"""
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def owner(h):
        cur, name = h, ""
        while cur is not None:
            p = parents.get(cur)
            if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = p.name
                break
            cur = p
        return name

    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            for h in node.handlers:
                yield owner(h), h


def _speaks(h, src):
    """这个处理块有没有"说出口"的迹象（含它调用的自定义函数名）。"""
    for n in ast.walk(h):
        if isinstance(n, ast.Call):
            f = n.func
            name = getattr(f, "id", None) or getattr(f, "attr", None) or ""
            if any(k in name.lower() for k in ("print", "note", "warn", "log", "audit",
                                               "hook", "emit", "say")):
                return True
        if isinstance(n, ast.Raise):
            return True
        # 返回值里带"为什么"（(ok, why) 契约）
        if isinstance(n, ast.Return) and n.value is not None:
            seg = ast.get_source_segment(src, n.value) or ""
            if any(k in seg for k in ("why", "reason", "err", "e)", "msg", "detail")):
                return True
    return False


def _silent_empty(h):
    """这个处理块是不是"把失败伪装成空结果"：块体只有 pass/continue/return 空值。

    这是最危险的一类（比"什么都不做"更坏）：坏掉的库看起来只是"没有数据"，
    调用方/模型会据此得出错误结论（例如"这次会话没有历史"）。
    """
    body = [s for s in h.body
            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                    and isinstance(s.value.value, str))]     # 去 docstring
    if not body or len(body) > 2:
        return False
    for s in body:
        if isinstance(s, ast.Pass):
            continue
        if isinstance(s, ast.Continue):
            continue
        if isinstance(s, ast.Return):
            v = s.value
            if v is None:
                continue
            seg = ast.dump(v)
            if ("Constant" in seg and ("[]" not in seg)
                    and ("{}" not in seg)):
                pass
            # 空容器 / False / 0 / None / 空串 都算
            if isinstance(v, (ast.List, ast.Dict, ast.Tuple)):
                # [2026-10-18 修·误报] 元组里带**非空字符串**或具名原因（why/err/reason…）
                # 的属于"带原因返回"，不是"伪装成空结果"。
                # 实测误报：os_compat.parse_port 返回 (None, "端口不是整数…") —— 明明给了
                # 原因和修法，却因为"元组一律算空"被计数，把基线顶破。
                if isinstance(v, ast.Tuple):
                    for el in v.elts:
                        if (isinstance(el, ast.Constant) and isinstance(el.value, str)
                                and el.value.strip()):
                            return False
                        if (isinstance(el, ast.Name) and el.id in
                                ("why", "reason", "err", "error", "msg", "detail")):
                            return False
                continue
            if isinstance(v, ast.Constant) and v.value in (None, False, 0, "", "0"):
                continue
            if isinstance(v, ast.Call) and getattr(v.func, "id", "") in ("list", "dict", "set"):
                continue
            return False
        else:
            return False
    return True


def scan(paths=None):
    paths = paths or [os.path.join(ROOT, "xlly_harness", "storage"),
                      os.path.join(ROOT, "xlly_harness", "utils")]
    out = []
    parse_failed = []
    for base in paths:
        files = []
        if os.path.isfile(base):
            files = [base]
        else:
            for dp, dn, fn in os.walk(base):
                dn[:] = [d for d in dn if d != "__pycache__"]
                files += [os.path.join(dp, f) for f in fn if f.endswith(".py")]
        for p in sorted(files):
            src = io.open(p, encoding="utf-8-sig", errors="replace").read()
            try:
                tree = ast.parse(src)
            except SyntaxError as _e_parse:
                # [2026-10-16 修·不许静默跳过] 解析不了就记账（见 orphan_audit 的 BOM 事故：
                # 整份文件隐形会让审计给出"看起来扫过、其实漏了"的结论）。
                parse_failed.append({"file": _rel(p), "why": str(_e_parse)[:80]})
                continue
            for func, h in _handlers(tree):
                if _speaks(h, src):
                    continue
                lines = src.splitlines()
                seg_lo = h.lineno - 1
                seg_hi = min(len(lines), (h.end_lineno or h.lineno))
                seg = " ".join(lines[seg_lo:seg_hi])
                marked = any(m in seg for m in OK_MARKERS)
                out.append({
                    "file": _rel(p),
                    "line": h.lineno,
                    "func": func,
                    "exc": getattr(h.type, "id", "") if h.type else "bare",
                    "body_lines": (h.end_lineno or h.lineno) - h.lineno,
                    "marked_ok": marked,
                    "silent_empty": _silent_empty(h),
                    "code": " ".join(seg.split())[:110],
                })
    return {"count": len(out), "items": out, "parse_failed": parse_failed}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = [a for a in argv if not a.startswith("--")]
    r = scan(args or None)
    if "--json" in argv:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print("静默吞异常的 except 候选：%d 个（持久化相关目录）" % r["count"])
    unmarked = [x for x in r["items"] if not x["marked_ok"]]
    silent_empty = [x for x in unmarked if x.get("silent_empty")]
    print("其中**把失败伪装成空结果**的（最危险的一类）：%d 个" % len(silent_empty))
    for x in silent_empty:
        print("  %-46s:%-5d %-18s %s" % (x["file"], x["line"], x["exc"], x["code"][:72]))
    print("\n其余没写理由的：%d 个（多为配置默认值/缓存清理，需逐个看才有结论）"
          % (len(unmarked) - len(silent_empty)))

    g = write_shape_gaps(args or None)
    print("\n=== 形态②「写失败值没人看」的 if 分支：%d 个 ===" % g["count"])
    for x in g["items"]:
        print("  %-44s:%-5d %-18s %s"
              % (x["file"], x["line"], x["call"], x["code"][:64]))
    if r["count"] - len(unmarked):
        print("\n（写了「有意吞掉」理由的 %d 个，不计）" % (r["count"] - len(unmarked)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
