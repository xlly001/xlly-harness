#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工具结果诚实性回归（2026-11-07）。

钉住三条「判断失真」：
  A. result_ok 结构化优先：job_kill 的 ok、run_fix 的返回码不再被判成功；
     同时 160+ 个纯文本成功结果仍判成功（向后兼容）。
  B. git_diff 拒绝 `-` 开头的 ref（`--output=<路径>` 曾能让只读工具写文件）。
  C. self_edit_file 的全量回归改后台异步：前台恒为「未验证」（None），
     不做通过/失败的假判定；回归结论只能从 job_status / job_tail 取。

独立脚本，不登记进 run_quick.py。数据根指向临时目录。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest.mock as mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

_DATA = tempfile.mkdtemp(prefix="xlly-honesty-")
os.environ["XLLY_DATA"] = _DATA

from xlly_harness.tools.registry import (  # noqa: E402
    ToolResult, _with_repeat_hint, result_ok)
from xlly_harness.tools import jobs_tools, repair_tools  # noqa: E402
from xlly_harness.tools import git_diff as GD  # noqa: E402
from xlly_harness.tools import self_upgrade as SU  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-52s %-10r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


def main():
    print("[A] result_ok 结构化判定")
    check("job_kill 失败（ok=False）", result_ok(ToolResult("任务不存在", ok=False)), False)
    check("job_kill 成功（ok=True）", result_ok(ToolResult("已终止", ok=True)), True)
    _real = jobs_tools._kill("no-such-job-honesty-test")
    check("job_kill 真实调用：不存在的任务", result_ok(_real), False)
    check("job_kill 结果仍可读文本", isinstance(_real, str) and "任务不存在" in _real, True)

    with mock.patch.object(repair_tools, "_sh", lambda *a, **k: (1, "", "boom")):
        bad = repair_tools.run_fix("disk", confirm=True)
    with mock.patch.object(repair_tools, "_sh", lambda *a, **k: (0, "ok", "")):
        good = repair_tools.run_fix("disk", confirm=True)
    check("run_fix exit=1 判失败", result_ok(bad), False)
    check("run_fix exit=0 判成功", result_ok(good), True)
    check("run_fix 文本契约未变", str(bad).splitlines()[0], "exit=1")

    ok_texts = [
        "文件已写入 /tmp/x",
        "[ok] 完成",
        "[git diff] /repo（未暂存；共 3 行）\n--- a\n+++ b",
        "[git 快照] /repo\n工作区：干净",
        "(无后台任务)",
        "",
    ]
    for t in ok_texts:
        check("纯文本成功仍判成功：%r" % (t[:18],), result_ok(t), True)
    check("错误前缀仍判失败", result_ok("[错误] 未知工具"), False)
    check("参数缺失仍判失败", result_ok("[参数缺失] 缺 path"), False)
    check("JSON ok=true", result_ok(json.dumps({"ok": True, "exit": 0})), True)
    check("JSON ok=false", result_ok(json.dumps({"ok": False, "exit": 1})), False)
    check("dict exit=2", result_ok({"exit": 2}), False)
    check("dict exit=0", result_ok({"exit": 0}), True)
    check("重复提示不丢结构化标志",
          result_ok(_with_repeat_hint("job_kill", 3,
                                      ToolResult("任务不存在", ok=False))), False)

    print("[B] git_diff 选项注入")
    repo = os.path.join(_DATA, "repo")
    os.makedirs(repo)
    has_git = shutil.which("git") is not None
    if has_git:
        has_git = subprocess.run(["git", "init", "-q", repo],
                                 capture_output=True).returncode == 0
    if not has_git:
        print("  [skip] 没有 git，跳过注入用例")
    else:
        target = os.path.join(_DATA, "injected.txt")
        out = GD.diff(repo, ref="--output=" + target)
        check_true("ref=--output 被拒绝", out.startswith("[错误]"), out[:40])
        check_true("注入路径未生成文件", not os.path.exists(target))
        out2 = GD.diff(repo, ref="HEAD~1 extra")
        check_true("ref 含空白被拒绝", out2.startswith("[错误]"), out2[:40])

    print("[C] 自我编辑回归 = 后台异步，前台恒未验证")
    # 不能真起后台进程（那是 24 分钟的全量）；用假实现钉住返回契约。
    with mock.patch.object(SU, "_start_regression",
                           lambda backup_name="": ("deadbeef",
                                                   "run_quick.py 已在后台运行")):
        ok, msg, ran = SU._regression_check("bk")
    check("后台已启动 ok=None（未验证）", ok, None)
    check("后台已启动 ran=True", ran, True)
    check_true("信息带 job_id 供取结论", "job_id=deadbeef" in msg, msg[:60])
    with mock.patch.object(SU, "_start_regression",
                           lambda backup_name="": (None,
                                                   "（没有找到测试入口，回归无法执行）")):
        ok2, msg2, ran2 = SU._regression_check()
    check("无入口 ok=None（未验证）", ok2, None)
    check("无入口 ran=False", ran2, False)
    check_true("无入口如实说明原因", "没有找到测试入口" in msg2, msg2[:60])

    print()
    if fails:
        print("[!!] %d 项失败" % len(fails))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        shutil.rmtree(_DATA, ignore_errors=True)
