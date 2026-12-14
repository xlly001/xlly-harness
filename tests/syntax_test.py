#!/usr/bin/env python3
"""语法高亮测试：颜色可以加，但字符一个都不能变。"""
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

from xlly_harness.cli import syntax as S          # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")
results = []


def strip(s):
    return ANSI.sub("", s)


def rec(name, ok, note=""):
    results.append((name, ok, note))
    print("  [%s] %-38s %s" % ("ok" if ok else "!!", name, note))


def colored(text, token):
    return re.search(r"\x1b\[[0-9;]*m" + re.escape(token) + r"\x1b\[0m",
                     text) is not None


def main():
    S._CAP = None
    rec("0 能力探测=256 色", S.capability() == "256", S.capability())

    # 1. Python：strip 一致 + 关键字有颜色
    code = 'def hello(name):\n    # 问候\n    msg = "hi"\n    return 42'
    out = S.highlight(code, "python")
    ok1 = (strip(out) == code and colored(out, "def") and colored(out, "return")
           and colored(out, '"hi"'))
    rec("1 Python strip一致且关键字有色", ok1,
        "strip一致=%s 关键字=%s" % (strip(out) == code, colored(out, "def")))

    # 2. Shell：ls / -la / $HOME / | / grep 各自有色
    sh = "ls -la $HOME | grep py"
    out2 = S.highlight(sh, "shell")
    toks = ["ls", "-la", "$HOME", "|", "grep"]
    hits = [t for t in toks if colored(out2, t)]
    rec("2 Shell 各 token 有颜色", strip(out2) == sh and len(hits) == len(toks),
        "命中 %d/%d：%s" % (len(hits), len(toks), ",".join(hits)))

    # 3. JSON：key / 字符串 / 数字 三种颜色
    js = '{"a":1,"b":"x"}'
    out3 = S.highlight(js, "json")
    ok3 = (strip(out3) == js
           and "\x1b[38;5;75m\"a\"" in out3      # key 亮蓝
           and "\x1b[38;5;114m\"x\"" in out3     # 字符串值 亮绿
           and "\x1b[38;5;221m1" in out3)        # 数字 亮黄
    rec("3 JSON key/字符串/数字三色", ok3,
        "key=%s str=%s num=%s" % ("\x1b[38;5;75m\"a\"" in out3,
                                  "\x1b[38;5;114m\"x\"" in out3,
                                  "\x1b[38;5;221m1" in out3))

    # 4. 未知语言：退化通用高亮，不抛异常
    try:
        out4 = S.highlight("随便写点什么 123 abc 混合 text", None)
        ok4 = strip(out4) == "随便写点什么 123 abc 混合 text"
        rec("4 未知语言退化不抛异常", ok4, "lang=%s" % S.detect_lang("随便写点什么"))
    except Exception as e:
        rec("4 未知语言退化不抛异常", False, str(e))

    # 5. 超长片段 10000 字符不卡死
    big = ('x = "abc" + str(123)  # comment\n' * 400)[:10000]
    t0 = time.time()
    out5 = S.highlight(big, "python")
    dt = time.time() - t0
    rec("5 超长 10000 字符不卡死", strip(out5) == big and dt < 3.0,
        "%.0fms，轻量模式=%s" % (dt * 1000, S._SLOW["hit"] or len(big) > 5000))

    # 6. TERM=dumb：原样返回，不含 ANSI
    S._CAP = None
    os.environ.pop("XLLY_CLI_COLOR", None)
    os.environ["TERM"] = "dumb"
    S._CAP = None
    out6 = S.highlight("def f(): pass", "python")
    rec("6 TERM=dumb 原样不含 ANSI", out6 == "def f(): pass" and not ANSI.search(out6),
        "cap=%s" % S.capability())
    os.environ["TERM"] = "xterm-256color"
    os.environ["XLLY_CLI_COLOR"] = "256"
    S._CAP = None

    ok = sum(1 for _, o, _ in results if o)
    print("\n  小计 %d/%d 通过" % (ok, len(results)))
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
