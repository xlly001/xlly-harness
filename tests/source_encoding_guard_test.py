# -*- coding: utf-8 -*-
"""源码编码守卫：BOM / 非 UTF-8 / CRLF 这些"低级但致命"的坑。

为什么（2026-10-18 三端审计发现）：
  1. `xlly_harness/agents_lang/service.py` 被保存成 **带 UTF-8 BOM** 的 Python 文件。
     Python 自己 import 能忍（会跳过 BOM），但：
       · 任何用 `utf-8`（非 `utf-8-sig`）读它再做 ast/正则/字符串比对的工具都会多出一个
         `\\ufeff`，首行注释/字符串判定随之漂移；
       · 本项目已经因为"记事本存 BOM"在 config.toml 上栽过一次（配置静默不生效）。
  2. 本项目跨 Windows / Linux / Termux 三端同步，`.sh` 一旦被写成 CRLF，
     Termux 上会报 `bad interpreter: /bin/sh^M` —— 是典型低级事故。
  3. 非 UTF-8（GBK）源码在别人机器上会直接 SyntaxError。

本用例扫描 `xlly_harness/`、`tests/`、`scripts/` 里所有 `.py/.sh/.toml`：
  · 不许有 UTF-8 BOM；
  · 必须能被 UTF-8 严格解码；
  · `.sh` 不许有 CRLF。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []
BOM = b"\xef\xbb\xbf"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _iter(exts, skip=(".bak-",)):
    for d in ("xlly_harness", "tests", "scripts"):
        base = os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for dp, _dn, fn in os.walk(base):
            if "__pycache__" in dp:
                continue
            for f in sorted(fn):
                if not f.endswith(exts) or any(s in f for s in skip):
                    continue
                yield os.path.join(dp, f)


def _iter_launchers(exts, skip=(".bak-", ".bak")):
    """仓库根与 launchers/、entry/、boot/ 下的可执行脚本。

    2026-10-28 补：上面 `_iter` 只覆盖 xlly_harness/tests/scripts，
    仓库根的 `xlly.sh` 从未被扫过 —— 它带着 UTF-8 BOM 提交了很久，
    Linux/Termux 上 `./xlly.sh` 直接 `bad interpreter: ﻿#!/usr/bin/env`，
    启动器一闪就退。根级入口必须进同一道守卫。
    """
    roots = [ROOT] + [os.path.join(ROOT, d) for d in ("launchers", "entry", "boot")]
    for base in roots:
        if not os.path.isdir(base):
            continue
        for f in sorted(os.listdir(base)):
            p = os.path.join(base, f)
            if not os.path.isfile(p) or not f.endswith(exts):
                continue
            if any(s in f for s in skip):
                continue
            yield p


def main():
    print("=" * 62)
    print("源码编码守卫：BOM / 非 UTF-8 / CRLF")
    print("=" * 62)

    print()
    print("1. 不许有 UTF-8 BOM")
    bad = []
    n = 0
    for p in _iter((".py", ".sh", ".toml")):
        n += 1
        try:
            with open(p, "rb") as f:
                if f.read(3) == BOM:
                    bad.append(os.path.relpath(p, ROOT))
        except OSError as e:
            bad.append("%s（读失败 %s）" % (os.path.relpath(p, ROOT), e))
    check("扫描了 %d 个源码文件" % n, n > 500, n)
    for p in _iter_launchers((".sh", ".command", ".py", ".bat", ".cmd")):
        n += 1
        try:
            with open(p, "rb") as f:
                if f.read(3) == BOM:
                    bad.append(os.path.relpath(p, ROOT))
        except OSError as e:
            bad.append("%s（读失败 %s）" % (os.path.relpath(p, ROOT), e))
    check("没有 BOM（含根级/launchers/entry 启动脚本）", not bad, bad[:10])

    print()
    print("2. 必须是合法 UTF-8")
    bad2 = []
    for p in list(_iter((".py", ".sh", ".toml"))) + \
            list(_iter_launchers((".sh", ".command"))):
        try:
            with open(p, "rb") as f:
                f.read().decode("utf-8")
        except (UnicodeDecodeError, OSError) as e:
            bad2.append("%s（%s）" % (os.path.relpath(p, ROOT), e))
    check("全部可 UTF-8 解码", not bad2, bad2[:10])

    print()
    print("3. .sh 不许 CRLF（Termux 上会 bad interpreter ^M）")
    bad3 = []
    for p in list(_iter((".sh",))) + list(_iter_launchers((".sh", ".command"))):
        try:
            with open(p, "rb") as f:
                if b"\r\n" in f.read():
                    bad3.append(os.path.relpath(p, ROOT))
        except OSError:
            pass
    check("没有 CRLF 的 .sh", not bad3, bad3[:10])

    print()
    print("4. 重点文件单独钉（这次真出过问题的那些）")
    p = os.path.join(ROOT, "xlly_harness", "agents_lang", "service.py")
    if os.path.isfile(p):
        with open(p, "rb") as f:
            head = f.read(3)
        check("agents_lang/service.py 无 BOM", head != BOM, head)
    else:
        check("agents_lang/service.py 存在", False, p)

    # 入口脚本：shebang 必须是文件的第一个字节，否则 Linux/Termux 上
    # `./xlly.sh` 报 `bad interpreter: ﻿#!/usr/bin/env` 当场闪退。
    for rel in ("xlly.sh", "xlly_deps.sh", "xlly_tui.sh", "xlly_web.sh"):
        q = os.path.join(ROOT, rel)
        if not os.path.isfile(q):
            continue
        with open(q, "rb") as f:
            raw = f.read(64)
        check("%s 行1 就是 shebang（无 BOM）" % rel,
              raw.startswith(b"#!"), raw[:12])

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("源码编码守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
