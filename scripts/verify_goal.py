#!/usr/bin/env python3
"""独立目标验证脚本（Goal Mode 的客观裁判）。

[2026-10-02 新增 · 三模式集成 M3]

目的：目标是否达成，绝不能由 agent 自己"说完成了"就算。本脚本用
命令退出码或客观文件检查来判定，供 GoalMode.verify() 调用。

用法：
  python scripts/verify_goal.py cmd "pytest -q tests/"
  python scripts/verify_goal.py exists <path>
  python scripts/verify_goal.py contains <path> "关键字符串"
  python scripts/verify_goal.py regex <path> "^def foo"

退出码：0 通过 / 1 未通过 / 2 用法错误。
零第三方依赖。
"""
import os
import re
import subprocess
import sys


def _p(ok, msg):
    print(("[PASS] " if ok else "[FAIL] ") + msg)
    return 0 if ok else 1


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    kind = argv[0]

    if kind == "cmd":
        cmd = " ".join(argv[1:])
        if not cmd:
            print(__doc__)
            return 2
        try:
            r = subprocess.run(cmd, shell=True, capture_output=True,
                               text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return _p(False, "超时(600s): " + cmd)
        if r.returncode != 0:
            print("[FAIL] 退出码 %s: %s" % (r.returncode, cmd))
            tail = (r.stdout or "")[-1500:] + (r.stderr or "")[-1500:]
            if tail.strip():
                print(tail)
            return 1
        return _p(True, cmd)

    if kind == "exists":
        if len(argv) < 2:
            print(__doc__)
            return 2
        return _p(os.path.exists(argv[1]), "exists " + argv[1])

    if kind in ("contains", "regex"):
        if len(argv) < 3:
            print(__doc__)
            return 2
        path, pat = argv[1], argv[2]
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                txt = f.read()
        except Exception as e:
            return _p(False, "读不到 %s: %s" % (path, e))
        if kind == "contains":
            return _p(pat in txt, "contains <%s> %s" % (pat, path))
        return _p(re.search(pat, txt) is not None, "regex <%s> %s" % (pat, path))

    print("[!!] 未知检查类型:", kind)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
