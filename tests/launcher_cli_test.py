# -*- coding: utf-8 -*-
"""启动器命令面透传：U 盘上 `xlly run` 不必再写 `python -m xlly_harness.cli.repl run`。

[2026-10-20 新增] 为什么单独一套
--------------------------------
上一轮把命令面修好（`cli/entry.py`），但用户真正敲的是启动器那一层：

    启动-Windows.bat  ->  xlly-harness/xlly.bat
    launchers/xlly.cmd ->  xlly-harness/xlly.bat
    launchers/xlly.sh  ->  xlly-harness/xlly.sh

它们原本只认 `base|tui|web|deps|restart|test|list`，`xlly run` 会落到
「未知命令」分支 —— 命令面在盘上等于不可用。本套件钉住三件事：

1. 文本层：两个启动器都含子命令映射与 `%*` / `"$cmd" "$@"` 转发；
2. 链路层：launchers/xlly.cmd 仍把 `%ARGS%` 交给 xlly.bat（否则上面白改）；
3. **行为层**（Windows）：真的用 `cmd /c xlly.bat ...` 跑一遍，验证
   `run --help` / `version` 退出码 0、未知命令仍 1、`sessions --no-start`
   在后端不可用时如实返回 3。

全程离线：不会启动后端、不调模型（`XLLY_SERVER` 指向死端口，确保
`sessions --no-start` 的 3 是确定的，不会因本机恰有服务而抖动）。
POSIX 侧只做文本断言 + 明确标注「Termux 真机未验证」。
运行：python tests/launcher_cli_test.py
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

FAILS = []

BAT = os.path.join(ROOT, "xlly.bat")
SH = os.path.join(ROOT, "xlly.sh")
LAUNCHER_CMD = os.path.join(os.path.dirname(ROOT), "launchers", "xlly.cmd")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _read_text(path, enc):
    with open(path, "rb") as f:
        return f.read().decode(enc)


# ══════════════════════════════════════════════════════
# T1 xlly.bat（GBK）
# ══════════════════════════════════════════════════════
def t1_bat_text():
    print("\n[T1] xlly.bat：子命令映射 + %* 透传 + 未知命令兜底")
    txt = _read_text(BAT, "gbk")
    for name in ("run", "sessions", "switch", "version", "help"):
        check('映射 %s' % name, '"%%~1"=="%s"' % name in txt)
    for flag in ("--version", "-h", "--help", "-p", "--prompt"):
        check('映射 %s' % flag, '"%%~1"=="%s"' % flag in txt)
    check("有 :cmd 标签", "\r\n:cmd\r\n" in txt or txt.startswith(":cmd\r\n"))
    check("把原始参数交给 CLI 门面", "-m xlly_harness.cli.repl %*" in txt)
    check("未知命令兜底还在", "未知命令" in txt and "exit /b 1" in txt)
    check("用法行补了 run", "base^|tui" in txt and "^|run^|sessions" in txt)
    check("脚本化调用不暂停",
          'if errorlevel 1 if "%~1"=="" pause' in txt
          and "if errorlevel 1 pause\r\n" not in txt)


# ══════════════════════════════════════════════════════
# T2 xlly.sh（UTF-8）
# ══════════════════════════════════════════════════════
def t2_sh_text():
    print("\n[T2] xlly.sh：run|sessions|... 分支 + do_cli 转发 + 兜底")
    # [2026-10-28 修] 原来用 `utf-8-sig` 读，把 BOM 静默剥掉，于是 xlly.sh 带 BOM
    # 提交了很久也没人发现 —— 直到 Linux/Termux 上 `./xlly.sh` 报
    # `bad interpreter: ﻿#!/usr/bin/env` 瞬间退出。这里改成严格 utf-8：带 BOM 就当场炸。
    with open(SH, "rb") as f:
        raw = f.read()
    check("首字节就是 shebang（无 BOM）", raw.startswith(b"#!/"), raw[:8])
    txt = raw.decode("utf-8")
    check("有子命令分支", "run|sessions|switch|version|help" in txt)
    check("转发给 do_cli（子命令也传）", 'do_cli "$cmd" "$@"' in txt)
    check("未知子命令兜底还在", "未知子命令" in txt and "exit 1" in txt)
    check("可用列表补了 run", "list run sessions switch version help" in txt)
    check("do_cli 仍是 exec repl", '-m xlly_harness.cli.repl "$@"' in txt)


# ══════════════════════════════════════════════════════
# T3 launchers/xlly.cmd 链路
# ══════════════════════════════════════════════════════
def t3_chain():
    print("\n[T3] launchers/xlly.cmd：仍把参数转给 xlly.bat（链路不断）")
    if not os.path.isfile(LAUNCHER_CMD):
        print("  [skip-env] 缺少父级便携根 launchers/xlly.cmd（独立仓库 checkout）")
        return
    txt = _read_text(LAUNCHER_CMD, "utf-8-sig")
    check("把 %ARGS% 交给 xlly.bat", "%ARGS%" in txt and "xlly.bat" in txt)
    check("退出码原样上报", "%ERRORLEVEL%" in txt)


# ══════════════════════════════════════════════════════
# T4 行为层：真的用 cmd 跑
# ══════════════════════════════════════════════════════
def _run_bat(args, timeout=90):
    env = dict(os.environ)
    # 死端口：确保 sessions --no-start 的「后端不可用」是确定性的
    env["XLLY_SERVER"] = "http://127.0.0.1:1"
    env.pop("XLLY_PORT", None)
    p = subprocess.run(["cmd", "/c", BAT] + list(args),
                       cwd=ROOT, env=env, timeout=timeout,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return p.returncode, p.stdout


def t4_windows_behavior():
    print("\n[T4] 行为层：cmd /c xlly.bat <子命令> 真跑")
    if os.name != "nt":
        print("  [..] 非 Windows：跳过 cmd 实测（Termux 真机未验证，如实标注）")
        return
    rc, out = _run_bat(["run", "--help"])
    text = out.decode("utf-8", "replace")
    check("run --help 退出码 0", rc == 0, rc)
    check("打印的是 xlly run 用法", "usage: xlly run" in text, text[:100])
    check("用法含 --output-format", "--output-format" in text)

    # `-p` 少值：必须走 argparse（退出码 2 + run 用法），而不是启动器的
    # 「未知命令」（1）—— 这一条才真正区分「透传到了 run」还是「没透传」。
    rc, out = _run_bat(["-p"])
    check("-p 走 run（缺值 -> argparse 2，不是未知命令 1）", rc == 2, rc)
    check("-p 的输出是 run 用法", "usage: xlly run" in out.decode("utf-8", "replace"))

    rc, out = _run_bat(["version"])
    check("version 退出码 0", rc == 0, rc)
    check("version 打印版本", b"XLLY 0." in out, out[:60])

    rc, out = _run_bat(["sessions", "--no-start"])
    check("后端不可用 -> 退出码 3", rc == 3, rc)

    rc, out = _run_bat(["--help"])
    check("--help 退出码 0", rc == 0, rc)
    check("--help 是命令行帮助", b"XLLY" in out)

    rc, out = _run_bat(["bogus"])
    check("未知命令仍是 1（没被透传吞掉）", rc == 1, rc)


if __name__ == "__main__":
    t1_bat_text()
    t2_sh_text()
    t3_chain()
    t4_windows_behavior()

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("启动器命令面透传测试全部通过")
    sys.exit(0)
