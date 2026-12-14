# -*- coding: utf-8 -*-
"""简易 grep：python scripts/grep.py <正则> <路径...>"""
import os
import re
import sys

pat = re.compile(sys.argv[1])
roots = sys.argv[2:] or ["."]
SKIP = {"__pycache__", ".git", "runtime", "_bak", "node_modules"}

for root in roots:
    files = [root] if os.path.isfile(root) else []
    if not files:
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in SKIP]
            files += [os.path.join(dp, f) for f in fn if f.endswith(".py")]
    for fp in files:
        try:
            with open(fp, encoding="utf-8", errors="replace") as fh:
                for n, line in enumerate(fh, 1):
                    if pat.search(line):
                        print("%s:%d: %s" % (fp.replace("\\", "/"), n, line.rstrip()[:150]))
        except Exception:
            continue
