#!/usr/bin/env python3
"""着色测试：颜色可以加，字符一个都不能变。"""
import os
import re
import sys
import time

os.environ["TERM"] = "xterm-256color"
os.environ.pop("COLORTERM", None)
# [CLI 输出规范 v1] 高亮测试要验证「允许上色时的调色板」，不能被调用方
# 环境（NO_COLOR / 非 TTY / XLLY_CLI_COLOR）误关；显式声明 256 色档，
# TERM=dumb 用例再单独撤销。
os.environ.pop("NO_COLOR", None)
os.environ.pop("XLLY_NO_COLOR", None)
os.environ.pop("XLLY_FORCE_COLOR", None)
os.environ["XLLY_CLI_COLOR"] = "256"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import highlight as H        # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")
results = []


def rec(name, ok, note=""):
    results.append((name, ok, note))
    print("  [%s] %-36s %s" % ("ok" if ok else "!!", name, note))


def main():
    H.ENABLED = True
    H.reset_config_cache()

    # 1. 原文保真：8 种输入
    samples = [
        "普通中文说明，没有特殊符号",
        "打开 xlly_harness/cli/repl.py 看看",
        "见 https://api.deepseek.com/v1 文档",
        "$ git status",
        "[ok] 完成，用时 3.2s",
        "run_shell 执行了 12 个任务",
        "Traceback (most recent call last):\n  File \"x.py\", line 1",
        '{"a":1,"b":"x"}',
    ]
    bad = [s for s in samples if H.strip_ansi(H.paint(s)) != s]
    rec("1 原文保真(8 种输入)", not bad,
        "不一致 %d 个" % len(bad))

    # 2. Python 片段
    code = 'def f(x):\n    return x + 1'
    out = H.highlight(code, "python")
    rec("2 Python 关键字有颜色",
        H.strip_ansi(out) == code and "\x1b[38;5;200mdef" in out,
        "def 上有色=%s" % ("\x1b[38;5;200mdef" in out))

    # 3. JSON 三色
    js = '{"a":1,"b":"x"}'
    o3 = H.highlight(js, "json")
    ok3 = (H.strip_ansi(o3) == js and "\x1b[38;5;75m\"a\"" in o3
           and "\x1b[38;5;114m\"x\"" in o3 and "\x1b[38;5;221m1" in o3)
    rec("3 JSON key/value/数字三色", ok3, "三色齐=%s" % ok3)

    # 4. shell 整行命令
    sh = "$ ls -la | grep py"
    o4 = H.paint(sh)
    rec("4 shell 整行命令有色",
        H.strip_ansi(o4) == sh and "\x1b[38;5;114m" in o4,
        "整行亮绿=%s" % ("\x1b[38;5;114m" in o4))

    # 5. 文件路径
    t5 = "打开 xlly_harness/cli/repl.py 看看"
    o5 = H.paint(t5)
    rec("5 文件路径被染色",
        H.strip_ansi(o5) == t5 and "\x1b[38;5;81m" in o5,
        "亮青=%s" % ("\x1b[38;5;81m" in o5))

    # 6. URL
    t6 = "见 https://api.deepseek.com/v1 文档"
    o6 = H.paint(t6)
    rec("6 URL 被染色",
        H.strip_ansi(o6) == t6 and "\x1b[38;5;33;4m" in o6,
        "亮蓝下划线=%s" % ("\x1b[38;5;33;4m" in o6))

    # 7. 数字 + 单位
    t7 = "3.2s 45% ¥9.9"
    o7 = H.paint(t7)
    n7 = len(re.findall(r"\x1b\[38;5;221m", o7))
    rec("7 数字+单位染色",
        H.strip_ansi(o7) == t7 and n7 >= 3, "命中 %d 处" % n7)

    # 8. 状态词
    o8a = H.paint("[ok] 完成")
    o8b = H.paint("[!!] 失败")
    rec("8 状态词绿/红",
        H.strip_ansi(o8a) == "[ok] 完成" and H.strip_ansi(o8b) == "[!!] 失败"
        and "\x1b[38;5;46m" in o8a and "\x1b[38;5;196m" in o8b,
        "绿=%s 红=%s" % ("\x1b[38;5;46m" in o8a, "\x1b[38;5;196m" in o8b))

    # 9. TERM=dumb
    import xlly_harness.cli.syntax as _S
    _S._CAP = None
    os.environ.pop("XLLY_CLI_COLOR", None)
    os.environ["TERM"] = "dumb"
    _S._CAP = None
    o9 = H.paint("打开 xlly_harness/cli/repl.py")
    rec("9 TERM=dumb 无 ANSI",
        o9 == "打开 xlly_harness/cli/repl.py" and not ANSI.search(o9),
        "cap=%s" % _S.capability())
    os.environ["TERM"] = "xterm-256color"
    os.environ["XLLY_CLI_COLOR"] = "256"
    _S._CAP = None

    # 10. 超长输入
    big = ("打开 xlly_harness/cli/repl.py 用时 3.2s " * 300)[:10000]
    t0 = time.time()
    o10 = H.paint(big)
    dt = (time.time() - t0) * 1000
    rec("10 超长 10000 字符不卡死",
        H.strip_ansi(o10) == big and dt < 3000, "%.0fms" % dt)

    # 11. 双重嵌套
    t11 = "$ echo $HOME"
    o11 = H.paint(t11)
    starts = len(re.findall(r"\x1b\[[0-9;]*m", o11))
    rec("11 $HOME 只染一次（无叠加）",
        H.strip_ansi(o11) == t11 and starts <= 2,
        "ANSI 序列 %d 个" % starts)

    ok = sum(1 for _, o, _ in results if o)
    print("\n  小计 %d/%d 通过" % (ok, len(results)))
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
