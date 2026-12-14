# -*- coding: utf-8 -*-
"""adb 发现守卫：产品代码不许再各自 `shutil.which("adb")`。

为什么（2026-10-18 审计第 9 轮发现）：
  便携版 adb 放在 `<项目根>/runtime/platform-tools/adb(.exe)`，**故意不进 PATH**。
  `tests/run_quick.py` 早就自动发现了它，但**产品代码**（health 的跨设备体检、
  android_priv、device_link）还在各自 `shutil.which("adb")` —— 于是明明有 adb，
  体检却报"本机没装 adb"、跨设备工具直接不可用。同一件事两套实现就是这种 bug 的温床。

修法：`utils/os_compat.find_adb()` / `ensure_adb_on_path()` 收口；health 委托、
两个工具模块导入时把便携目录前插 PATH。本用例锁住：
  1. 产品代码里没有裸 `shutil.which("adb")`（只允许集中在 os_compat）；
  2. health._find_adb 与 os_compat.find_adb 结论一致（不许再分裂）；
  3. 本机若有便携 adb：find_adb 能找到，且 ensure_adb_on_path 后 `which("adb")` 可解析。
"""
import atexit
import io
import os
import re
import sys
import tempfile
import ast

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_adbguard_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _which_adb_sites():
    """扫 xlly_harness 里所有 `shutil.which("adb")` 式调用（注释不算）。"""
    hits = []
    for dp, _dn, fn in os.walk(os.path.join(ROOT, "xlly_harness")):
        if "__pycache__" in dp:
            continue
        for f in fn:
            if not f.endswith(".py") or ".bak-" in f:
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            if rel == "xlly_harness/utils/os_compat.py":
                continue          # 唯一实现就该在这里
            try:
                src = io.open(p, encoding="utf-8-sig").read()
                tree = ast.parse(src)
            except Exception:                                # noqa: BLE001
                continue
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call):
                    continue
                fnode = n.func
                if not (isinstance(fnode, ast.Attribute) and fnode.attr == "which"
                        and isinstance(fnode.value, ast.Name)
                        and fnode.value.id == "shutil"):
                    continue
                if n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == "adb":
                    hits.append((rel, n.lineno))
    return hits


def main():
    print("=" * 62)
    print("adb 发现守卫（产品/测试只许一份实现）")
    print("=" * 62)

    print()
    print("1. 产品代码里不许裸 shutil.which(\"adb\")")
    hits = _which_adb_sites()
    check("没有散落的 which(\"adb\")", not hits, hits[:6])

    print()
    print("2. health._find_adb 与 os_compat.find_adb 同源")
    from xlly_harness.utils.os_compat import find_adb
    from xlly_harness import health as H
    a, b = find_adb(), H._find_adb()
    check("两处结论一致", a == b, (a, b))

    print()
    print("3. 便携 adb：能找到 + 补 PATH 后按名字可解析")
    here = ROOT
    port = os.path.dirname(here)
    cands = []
    for base in (port, here):
        for nm in ("adb.exe", "adb"):
            cands.append(os.path.join(base, "runtime", "platform-tools", nm))
    portable = next((c for c in cands if os.path.isfile(c)), "")
    if portable:
        check("find_adb 找到便携 adb", os.path.abspath(a) == os.path.abspath(portable),
              (a, portable))
        from xlly_harness.utils.os_compat import ensure_adb_on_path
        ensure_adb_on_path()
        import shutil
        check("ensure_adb_on_path 后 which(\"adb\") 可解析",
              bool(shutil.which("adb")), shutil.which("adb"))
    else:
        print("  [..] 本机没有便携 adb（手机/云端常见）——只验上面的一致性")

    print()
    print("4. 两个工具模块导入后 adb 可用性检查走同一函数")
    for rel, frag in (("xlly_harness/tools/android_priv.py", "_osc.find_adb()"),
                      ("xlly_harness/tools/device_link.py", "_osc.find_adb()")):
        p = os.path.join(ROOT, rel)
        src = io.open(p, encoding="utf-8").read()
        check("%s 用 find_adb" % os.path.basename(rel), frag in src)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("adb 发现守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
