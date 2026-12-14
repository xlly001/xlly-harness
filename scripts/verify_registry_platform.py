# -*- coding: utf-8 -*-
"""端到端验证：registry 实际发出的工具集，是否已按平台过滤。

不依赖档位表，直接看 registry.get_tools() 的产物。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.tools import registry as R          # noqa: E402
from xlly_harness.tools import platform_tools as PT   # noqa: E402

from xlly_harness.tools import load_builtin          # noqa: E402

_r = load_builtin()
print("load_builtin: 模块 %d，工具 %d，失败 %s"
      % (len(_r.get("loaded") or []), _r.get("tools", 0),
         _r.get("failed") or "无"))

plat = PT.current_platform()
all_names = R.list_all_names()
sent = R.list_names()

print("当前平台: %s" % plat)
print("注册总数: %d" % len(all_names))
print("核心集  : %d" % len(R.CORE_TOOLS))
print("实发工具: %d" % len(sent))
print()

# 该发却没发 / 不该发却发了
blocked_but_sent = sorted(n for n in sent if not PT.is_applicable(n, plat))
should_send_missing = []
for n in all_names:
    if PT.is_applicable(n, plat) and n in R.CORE_TOOLS and n not in sent:
        should_send_missing.append(n)

print("不该发却发出去的: %s" % (", ".join(blocked_but_sent) if blocked_but_sent else "(无) [ok]"))
print("该发却没发出去的: %s" % (", ".join(should_send_missing) if should_send_missing else "(无) [ok]"))
print()

# 抽几个代表性的看归属
print("抽样检查:")
for n in ("win_tts", "termux_tts", "take_photo", "run_shell",
          "styled_output", "wake_termux_api", "battery_status"):
    tag = "已发出" if n in sent else "未发出"
    why = "适用本平台" if PT.is_applicable(n, plat) else "属于别的平台"
    print("  %-18s %-6s  (%s)" % (n, tag, why))

print()
# 全开模式：只在内存里模拟，**绝不调 set_unlock_all** ——
# 那个函数内部会 _save_unlocked() 落盘，而恢复时不清空 _UNLOCKED，
# 会把全部工具名写进 unlocked_tools.json（2026-10-03 踩过这个坑）。
simulated = [n for n in all_names if PT.is_applicable(n, plat)]
leak_sim = [n for n in all_names if not PT.is_applicable(n, plat)]
print("全开模式模拟（不落盘）该平台工具数: %d" % len(simulated))
print("全开模式模拟会被过滤掉的: %d 个" % len(leak_sim))
print("其中 win_* : %d，android/termux : %d"
      % (sum(1 for n in leak_sim if n.startswith("win_")),
         sum(1 for n in leak_sim if n in PT.ANDROID_ONLY)))
