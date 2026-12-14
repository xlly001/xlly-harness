# -*- coding: utf-8 -*-
"""界面自适应审计器 v2 [2026-10-22]

v1 用「函数里有没有尺寸探测关键词」来判断，误报严重：
`try: cols, rows = self._size() except: cols = 100` 本来就是标准 fallback，
却被判成硬伤。v2 换成结构判据：

  · 赋值语句的父节点是 ExceptHandler  -> [合理] 这是 fallback
  · 在函数签名默认参数里              -> [合理] 调用方可传真实值
  · 两者都不是                        -> [硬伤] 真的写死

这样只看代码结构，不再猜函数名。
"""
import ast
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI_DIR = os.path.join(ROOT, "xlly_harness", "cli")
WIDTH_NAMES = {"cols", "col", "width", "term_w", "term_cols"}
HEIGHT_NAMES = {"rows", "row", "height", "term_rows"}


def _parents(tree):
    par = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            par[child] = node
    return par


def audit_file(path):
    src = io.open(path, encoding="utf-8", errors="replace").read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [("SYNTAX", 0, str(e)[:80])]
    par = _parents(tree)
    lines = src.splitlines()
    out = []

    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        defaults = set()
        if fn.args.defaults:
            for a in fn.args.args[-len(fn.args.defaults):]:
                defaults.add(a.arg)
        for node in ast.walk(fn):
            if not isinstance(node, ast.Assign):
                continue
            for t in node.targets:
                if not isinstance(t, ast.Name):
                    continue
                nm = t.id
                if nm not in WIDTH_NAMES and nm not in HEIGHT_NAMES:
                    continue
                v = node.value
                if not isinstance(v, ast.Constant) or not isinstance(v.value, int):
                    continue
                if v.value < 10:
                    continue
                # 父节点回溯：在 except 分支里就是 fallback
                p = par.get(node)
                in_except = False
                for _ in range(6):
                    if isinstance(p, ast.ExceptHandler):
                        in_except = True
                        break
                    p = par.get(p) if p else None
                    if p is None:
                        break
                ln = node.lineno
                snip = lines[ln - 1].strip()[:64] if ln <= len(lines) else ""
                if nm in defaults:
                    out.append(("合理", ln, "%s() 默认参数 %s=%d" % (fn.name, nm, v.value)))
                elif in_except:
                    out.append(("合理", ln, "%s() except 兜底 %s=%d" % (fn.name, nm, v.value)))
                else:
                    out.append(("硬伤", ln, "%s() 体内写死 %s=%d | %s"
                                % (fn.name, nm, v.value, snip)))
    return out


def main():
    files = sorted(f for f in os.listdir(CLI_DIR)
                   if f.endswith(".py") and ".bak" not in f)
    tally = {"硬伤": 0, "合理": 0, "SYNTAX": 0}
    hard = []
    for f in files:
        rows = audit_file(os.path.join(CLI_DIR, f))
        for k in tally:
            tally[k] += sum(1 for r in rows if r[0] == k)
        h = [r for r in rows if r[0] == "硬伤"]
        if h:
            print("\n### %s  [硬伤 %d]" % (f, len(h)))
            for _, ln, msg in h:
                print("  %-5d %s" % (ln, msg))
                hard.append((f, ln, msg))
    print("\n" + "=" * 50)
    print("扫描 %d 文件：硬伤 %d · 合理 %d" % (len(files), tally["硬伤"], tally["合理"]))
    if hard:
        p = os.path.join(ROOT, "runtime", "tmp", "adaptive_hard.txt")
        with io.open(p, "w", encoding="utf-8") as fh:
            fh.write("界面自适应硬伤清单 [2026-10-22]\n\n")
            for f, ln, msg in hard:
                fh.write("%s:%d\t%s\n" % (f, ln, msg))
        print("清单：%s" % p)
    return 0 if not hard else 1


if __name__ == "__main__":
    sys.exit(main())
