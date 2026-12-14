#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Python 3.10 兼容体检：把只在 3.12+ 合法的 f-string 写法揪出来。

为什么要它：XLLY 声称支持 **Python 3.10+**（Ubuntu 22.04 自带的就是 3.10），
但本机开发用的是 3.12/3.14 —— 3.12 的 PEP 701 放宽了 f-string，
下面这些写法在 3.12 上毫发无损、在 3.10 上**直接 SyntaxError**：

  1. f-string 里嵌**同种引号**：  f"{x}{"\033[0m"}"
  2. **单引号 f-string 跨物理行**：f" {'a'} ... \n   {'b'}"（表达式换行）
  3. 表达式里带反斜杠（3.12 前不允许）

实测代价：云主机上整包 `compileall` 卡在 `cli/rich.py`，TUI 直接起不来。
所以本机提交前先跑它；服务器上用 `python3 -m compileall` 做最终裁决。

用法：
    python3 scripts/xlly_py310_scan.py            # 扫 xlly_harness/ scripts/ tests/
    python3 scripts/xlly_py310_scan.py 路径 ...    # 只扫指定路径
    python3 scripts/xlly_py310_scan.py --quiet    # 只给结论（CI 用）
退出码：0 = 干净；1 = 有命中。
"""
from __future__ import annotations

import io
import os
import sys
import tokenize

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DEFAULT_DIRS = ("xlly_harness", "scripts", "tests")


def _quote_of(tok_text: str) -> str:
    """'f"' -> '"'；"f'''" -> "'"（只看引号种类，不看长度）。"""
    s = tok_text.lstrip("fFrRbBuU")
    return s[:1] if s else ""


def _has_fstring_tokens() -> bool:
    """3.12+ 才有 FSTRING_START/END 这两个 token 类型。"""
    return hasattr(tokenize, "FSTRING_START") and hasattr(tokenize, "FSTRING_END")


def scan_file(path: str) -> list:
    """返回 [(问题, 行号, 片段)]。

    [2026-10-11 修] 在 3.10/3.11 上跑本脚本时**没有** FSTRING_START，token 路线走不了；
    但那种情况下"本机解释器"本身就是权威（它就是目标版本），直接 compile 即可。
    原来没这个兜底：在服务器 3.10 上跑会把每个文件都报成"读不了"→ 假红（实测踩过）。
    """
    out = []
    if not _has_fstring_tokens():
        try:
            with open(path, "rb") as f:
                compile(f.read(), path, "exec")
            return []
        except SyntaxError as e:
            return [("本机解释器编译失败", e.lineno or 0, str(e)[:80])]
        except Exception as e:                                   # noqa: BLE001
            return [("读不了", 0, "%s: %s" % (type(e).__name__, e))]
    try:
        with open(path, "rb") as f:
            toks = list(tokenize.tokenize(f.readline))
    except SyntaxError as e:
        return [("自身语法错误", getattr(e, "lineno", 0) or 0, str(e)[:60])]
    except Exception as e:                                       # noqa: BLE001
        return [("读不了", 0, "%s: %s" % (type(e).__name__, e))]
    stack = []            # [引号种类, 起始行]
    for t in toks:
        tt = t.type
        if tt == tokenize.FSTRING_START:            # 3.12+ 才有这个 token
            stack.append([_quote_of(t.string), t.start[0]])
        elif tt == tokenize.FSTRING_END:
            if stack:
                stack.pop()
        elif stack:
            if tt == tokenize.STRING and _quote_of(t.string) == stack[-1][0]:
                out.append(("f-string 里嵌了同种引号（PEP 701）", t.start[0],
                            t.string[:48]))
            elif tt in (tokenize.NEWLINE, tokenize.NL):
                out.append(("单引号 f-string 的表达式跨了物理行（PEP 701）",
                            t.start[0], ""))
    return out


def main(argv=None) -> int:
    args = list(argv if argv is not None else sys.argv[1:])
    quiet = "--quiet" in args
    args = [a for a in args if a != "--quiet"]
    targets = args or [os.path.join(ROOT, d) for d in DEFAULT_DIRS]
    files, bad = [], 0
    for t in targets:
        if os.path.isfile(t) and t.endswith(".py"):
            files.append(t)
        else:
            for root, dirs, fs in os.walk(t):
                dirs[:] = [d for d in dirs
                           if d not in ("__pycache__", ".git", "node_modules")]
                files += [os.path.join(root, f) for f in fs if f.endswith(".py")]
    hits = 0
    for p in sorted(files):
        for what, line, frag in scan_file(p):
            hits += 1
            bad += 1
            if not quiet:
                print("%s:%d  %s  %s" % (os.path.relpath(p, ROOT), line, what, frag))
    if not _has_fstring_tokens():
        print("[i] 本机解释器 < 3.12：没有 FSTRING_START，改用**本机 compile** 判定"
              "（这时本机就是权威）")
    if not quiet:
        print("\n扫了 %d 个文件：%s" % (len(files), "干净（3.10 能编译）" if not hits
                                      else "%d 处 3.12-only 写法" % hits))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
