# -*- coding: utf-8 -*-
"""外部命令体检回归（[2026-10-10] 新增）。

背景：`capabilities()` 只探了 6 个命令，而 host 各模块在 POSIX 分支上还依赖
notify-send / pactl / loginctl / lsof / tesseract 等 —— 从没被体检过，
用户只会看到"功能坏了"。现在把它们登记成表并由 host_caps 工具报出。

本套件钉住三件事：
  A. 体检表结构完整（每项都有 cap/ok/found/want/why/install）
  B. **不误报**：Windows 上必须跳过 POSIX 命令体检（返回空）
     —— 否则 Windows 用户会看到一堆"缺 xdotool"，那是平台不对不是缺件
  C. Linux 上要报全，且给出可执行的安装命令
另外确认 host_caps 工具的接线（Windows 不输出体检段，Linux 输出）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

from xlly_harness.capabilities.host import probe  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-52s %-12r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


_real_osid = probe.osid

print("\n[A] 体检表结构")
check_true("_DEPS 非空", len(probe._DEPS) >= 8, "%d 项" % len(probe._DEPS))
_fields = ("cap", "ok", "found", "want", "why", "install")
for cap, v in probe._DEPS.items():
    cands, why, pkgs = v
    check_true("  %-12s 有候选命令" % cap, isinstance(cands, tuple) and len(cands) >= 1)
    check_true("  %-12s 有说明与安装包" % cap,
               bool(why) and isinstance(pkgs, dict) and "debian" in pkgs)

print("\n[B] 不误报：Windows 上必须跳过 POSIX 命令体检")
try:
    probe.osid = lambda: probe.WIN
    d = probe.dep_status()
    check("Windows 下 dep_status 条数", len(d), 0)
    check("Windows 下 missing_deps 条数", len(probe.missing_deps()), 0)
finally:
    probe.osid = _real_osid

print("\n[C] Linux 上要报全 + 给安装命令")
try:
    probe.osid = lambda: probe.LINUX
    d = probe.dep_status()
    check_true("Linux 下有条目", len(d) >= 8, "%d 项" % len(d))
    for item in d:
        missing = [f for f in _fields if f not in item]
        if missing:
            check_true("  字段齐全 %s" % item.get("cap"), False, "缺 %s" % missing)
            break
    else:
        check_true("  每项字段齐全", True, "%d 项" % len(d))
    must = {"keys", "mouse", "clipboard", "screenshot", "window_list",
            "notify_send", "volume", "power", "port_proc"}
    have = {x["cap"] for x in d}
    check_true("  覆盖关键能力", must <= have, "缺 %s" % sorted(must - have))
    check_true("  缺项都带安装命令",
               all(x["install"] for x in d if not x["ok"]),
               [x["cap"] for x in d if not x["ok"] and not x["install"]])
finally:
    probe.osid = _real_osid

print("\n[D] host_caps 工具接线")
t, err = None, ""
try:
    import importlib
    t = importlib.import_module("xlly_harness.capabilities.host.tools")
except Exception as e:
    err = "%s: %s" % (type(e).__name__, e)
check_true("tools 模块可导入", t is not None, err)

if t is not None:
    try:
        probe.osid = lambda: probe.WIN
        out = t.host_caps()
        check_true("Windows 输出不含体检段（不误报）",
                   "外部命令体检" not in out, out[:60])
    finally:
        probe.osid = _real_osid
    try:
        probe.osid = lambda: probe.LINUX
        out = t.host_caps()
        check_true("Linux 输出含体检段", "外部命令体检" in out)
        check_true("  且给了 apt install 指引", "apt install" in out)
    finally:
        probe.osid = _real_osid
    try:
        probe.osid = lambda: probe.ANDROID
        out = t.host_caps()
        check_true("Android 输出不给 Linux 装包指引（避免误导）",
                   "sudo apt install" not in out, out[:60])
    finally:
        probe.osid = _real_osid

print("\n" + "=" * 46)
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails[:8])))
    sys.exit(1)
print("外部命令体检回归全部通过")
sys.exit(0)
