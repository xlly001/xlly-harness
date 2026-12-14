# -*- coding: utf-8 -*-
"""读取文件片段 / 扫描工具注册，绕过 read_file 的截断问题。"""
import sys, os, re

def peek(path, n=4000, off=0):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()[off:off + n]

def scan(paths, pat):
    rx = re.compile(pat)
    hits = []
    for root in paths:
        if os.path.isfile(root):
            files = [root]
        else:
            files = []
            for dp, dn, fn in os.walk(root):
                if "__pycache__" in dp:
                    continue
                for f in fn:
                    if f.endswith(".py"):
                        files.append(os.path.join(dp, f))
        for fp in files:
            try:
                src = open(fp, encoding="utf-8", errors="replace").read()
            except Exception:
                continue
            for i, line in enumerate(src.splitlines(), 1):
                if rx.search(line):
                    hits.append("%s:%d: %s" % (os.path.basename(fp), i, line.strip()[:150]))
    return hits

if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "peek":
        print(peek(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 4000))
    elif mode == "lines":
        p, a, b = sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
        with open(p, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, 1):
                if a <= i <= b:
                    print("%4d| %s" % (i, line.rstrip()))
    elif mode == "scan":
        for h in scan(sys.argv[3:], sys.argv[2]):
            print(h)
