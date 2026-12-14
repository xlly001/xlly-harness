# -*- coding: utf-8 -*-
"""三端代码清单指纹：对指定根下的 agent 代码生成 `hash<TAB>relative_path` 与总指纹。

用法: python scripts/code_manifest.py <root> [--files]\n\n用途（2026-10-18 三端审计）：电脑/手机/云 是否真的跑同一份 agent 代码。\n两侧分别跑一次，比 `files=` 与 `digest=` 即可；不一致时用 --files 输出逐行 diff。
--files 额外打印每条清单（便于 diff）。
"""
import hashlib, io, os, re, sys

root = sys.argv[1] if len(sys.argv) > 1 else "."
show = "--files" in sys.argv
DIRS = ("xlly_harness", "tests", "scripts")
SKIP = re.compile(r"__pycache__|\.pyc$|\.bak-")
rows = []
for d in DIRS:
    base = os.path.join(root, d)
    if not os.path.isdir(base):
        continue
    for dp, dn, fn in os.walk(base):
        if SKIP.search(dp):
            continue
        for f in sorted(fn):
            if SKIP.search(f) or not f.endswith((".py", ".sh", ".toml")):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, root).replace("\\", "/")
            with open(p, "rb") as fh:
                h = hashlib.sha256(fh.read()).hexdigest()
            rows.append((rel, h))
rows.sort()
digest = hashlib.sha256("".join("%s %s\n" % r for r in rows).encode()).hexdigest()[:32]
print("files=%d digest=%s" % (len(rows), digest))
if show:
    for rel, h in rows:
        print("%s\t%s" % (h[:16], rel))