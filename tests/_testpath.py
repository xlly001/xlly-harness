# -*- coding: utf-8 -*-
"""测试用的仓库根定位（跨机器/跨平台）。

[2026-10-05 新增] 为什么需要
--------------------------
测试原先各自这么写：

    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, ROOT)

在上游仓库（`<repo>/tests/xxx.py`）里这没问题，但**部署副本**里
`tests/` 的上一级不一定是仓库根。实测手机上是
`~/xlly-agent/tests/xxx.py`，上一级是家目录 —— ROOT 算错，
`cli/footer.py 存在` 这类检查会误报失败。

还有更硬的：两个测试直接写死了仓库的绝对路径
（形如 `<盘符>:<反斜杠>...<反斜杠>xlly-harness`），那在手机上必然 ImportError。

本模块统一按"哪个目录里有 xlly_harness/ 包"逐级上溯，两种布局都对。

用法（测试头部两行）：

    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from _testpath import ROOT, tmpdir          # noqa: E402
"""
import os
import sys


def find_root(start: str = "") -> str:
    """从 start（默认本文件所在目录）逐级上溯，找含 xlly_harness/ 的那一层。"""
    d = os.path.abspath(start or os.path.dirname(os.path.abspath(__file__)))
    while True:
        if os.path.isdir(os.path.join(d, "xlly_harness")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    # 兜底：仍按老办法（至少不会更糟）
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = find_root()

# 让 `import xlly_harness` 可用
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def emit_list(name, ok, items, fmt=str, sample=6) -> bool:
    """清单型判定的统一出口：**总数永远进日志**；判红全量，判绿抽样。

    [2026-11-10] 由来：六件套普遍写 `check(..., items[:5])`，于是判红时第 6 条起
    在日志里根本不存在 —— "账面对、实际不对"的温床。本函数把口径钉死：
      · 红：逐条全量打印，首行标「全量输出」；
      · 绿：抽样时首行标「抽样显示」，并自带「共 N 条，仅显示前 M 条」。
    「抽样」与「全部」必须在屏幕上一眼可分，否则下一个人会把抽样当全量。
    返回 ok，调用方据此记自己的 FAILS 列表。
    """
    total = len(items)
    if not ok:
        print("  [!!] " + name + "（实测 %d 条）" % total)
        print("      ▼ 全量输出（共 %d 条）：" % total)
        for x in items:
            print("      - " + fmt(x))
    elif total == 0:
        print("  [ok] " + name + "（实测 0 条，无内容）")
    elif total <= sample:
        print("  [ok] " + name + "（实测 %d 条，全部显示）" % total)
        for x in items:
            print("      - " + fmt(x))
    else:
        print("  [ok] " + name + "（实测 %d 条，抽样显示）" % total)
        print("      ▼ 共 %d 条，仅显示前 %d 条（判红时全量输出）："
              % (total, sample))
        for x in items[:sample]:
            print("      - " + fmt(x))
    return ok


def pkg(*parts) -> str:
    """仓库内的路径（相对 ROOT）。"""
    return os.path.join(ROOT, *parts)


def tmpdir(name: str) -> str:
    """测试用临时目录：**跨平台、不写死盘符**。

    优先放在仓库内 `.selftest/tmp-<name>`（可写、随项目走）；
    仓库只读时退回系统临时目录。
    """
    for base in (os.path.join(ROOT, ".selftest"), None):
        try:
            if base:
                d = os.path.join(base, "tmp-" + name)
                os.makedirs(d, exist_ok=True)
            else:
                import tempfile
                d = tempfile.mkdtemp(prefix="xlly-test-" + name + "-")
            # 试写确认可用
            probe = os.path.join(d, ".probe")
            with open(probe, "w", encoding="utf-8") as f:
                f.write("x")
            os.remove(probe)
            return d
        except Exception:
            continue
    import tempfile
    return tempfile.gettempdir()
