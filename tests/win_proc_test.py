# -*- coding: utf-8 -*-
"""win_proc 内存解析回归（2026-10-19 用户实测：40 个进程全 0 MB）。

根因：旧实现按 table 输出空格切分，取 parts[-1] 当内存；
内存列其实是 "12,345 K" 两个 token，parts[-1] 恒为 "K" → 全解析成 0。
现在优先 CSV + 正则解析，table 输出兜底。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.tools import win_proc as WP  # noqa: E402

FAILS = []

CSV = '''"chrome.exe","1234","Console","1","812,345 K"
"DeepSeek Harness.exe","4321","Console","1","507,000 K"
"System Idle Process","0","Services","0","8 K"
"weird.exe","999","Console","1","N/A"
'''

TABLE = '''System Idle Process              0 Services                   0          8 K
chrome.exe                    1234 Console                    1    812,345 K
DeepSeek Harness.exe          4321 Console                    1    507,000 K
'''


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def with_run(fake, fn):
    old = WP._run
    WP._run = fake
    try:
        return fn()
    finally:
        WP._run = old


def t1():
    print("T1 CSV 解析：带空格镜像名 + 千分位内存")
    calls = []

    def fake(cmd, timeout=25):
        calls.append(cmd)
        return 0, CSV

    out = with_run(fake, lambda: WP.win_proc("list"))
    print(out)
    check("优先用 CSV 输出", calls and "csv" in calls[0], repr(calls[:1]))
    check("chrome 内存非 0", "chrome.exe" in out and "内存=793 MB" in out, out.splitlines()[1] if len(out.splitlines()) > 1 else "")
    check("带空格镜像名被完整保留", "DeepSeek Harness.exe" in out)
    check("System Idle 8 K 解析成 0 MB", "System Idle Process" in out and "内存=0 MB" in out)
    check("N/A 不崩", "weird.exe" in out)


def t2():
    print("T2 CSV 失败时退回 table 解析")
    calls = []

    def fake(cmd, timeout=25):
        calls.append(cmd)
        if "csv" in cmd:
            return 1, "错误"
        return 0, TABLE

    out = with_run(fake, lambda: WP.win_proc("list"))
    print(out)
    check("退回 table", any("table" in c for c in calls), repr(calls))
    check("chrome 793 MB", "内存=793 MB" in out)
    check("带空格镜像名", "DeepSeek Harness.exe" in out)
    check("Idle 0 MB", "内存=0 MB" in out)


def t3():
    print("T3 _parse_kb 边界")
    for raw, kb in (("1,234 K", 1234), ("8K", 8), ("N/A", 0), ("", 0),
                    ("12,345", 12345), ('"507,000 K"', 507000)):
        check("%r -> %d" % (raw, kb), WP._parse_kb(raw) == kb,
              str(WP._parse_kb(raw)))


def t4():
    print("T4 无进程时如实返回 0")
    out = with_run(lambda cmd, timeout=25: (0, ""), lambda: WP.win_proc("list"))
    check("0 个进程", "共 0 个进程" in out, out)


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4):
        fn()
        print()
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过：win_proc 内存字段解析正确")