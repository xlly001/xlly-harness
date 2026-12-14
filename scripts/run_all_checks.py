# -*- coding: utf-8 -*-
"""测试总控：依次跑所有检查，只打印各自的关键结果行。

用法：python scripts/run_all_checks.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TESTS = [
    ("全局语法 + 工具注册", ["scripts/audit_project.py"]),
    ("渲染审计（49 块 x 7 档）", ["tests/block_audit.py"]),
    ("渲染回归", ["tests/render_bug_test.py"]),
    ("冒烟测试", ["tests/smoke_test.py"]),
    ("行为测试", ["tests/behavior_test.py"]),
    ("插话泵诊断", ["scripts/diag_steer.py"]),
    ("宽度测量 80/120", ["scripts/measure_blocks.py", "80", "120"]),
    ("便携性守卫", ["scripts/check_portable.py"]),
    ("agent 回复框", ["scripts/test_reply_box.py"]),
]

KEYS = ("通过", "失败", "全部", "结论", "溢出", "达标", "[!!]", "跨轮重启")
summary = []

for name, args in TESTS:
    cmd = [sys.executable] + args
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                           timeout=900, encoding="utf-8", errors="ignore")
        out = (r.stdout or "") + (r.stderr or "")
        lines = [l.strip() for l in out.splitlines()
                 if l.strip() and any(k in l for k in KEYS)]
        print("=" * 60)
        print("### %s" % name)
        if not lines:
            print("    (无关键行，rc=%d，输出 %d 行)" % (r.returncode, len(out.splitlines())))
        for l in lines[:8]:
            print("    " + l[:150])
        bad = [l for l in lines if "[!!]" in l or "失败" in l]
        summary.append((name, len(bad)))
    except subprocess.TimeoutExpired:
        print("### %s -> 超时" % name)
        summary.append((name, -1))
    except Exception as e:
        print("### %s -> 异常 %s: %s" % (name, type(e).__name__, e))
        summary.append((name, -1))

print("=" * 60)
print("### 汇总（失败行数）")
for name, bad in summary:
    mark = "[ok]" if bad == 0 else ("[!!]" if bad > 0 else "[??]")
    print("  %s %-26s %s" % (mark, name, "无失败" if bad == 0 else ("%d 条失败" % bad if bad > 0 else "异常")))
