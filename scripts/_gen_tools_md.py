# -*- coding: utf-8 -*-
"""生成带完整描述的清单：docs/reference/TOOLS-INVENTORY.md（覆盖旧版）。"""
import io
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from xlly_harness.tools import load_builtin            # noqa: E402
info = load_builtin()
from xlly_harness.tools import registry as R           # noqa: E402
from xlly_harness.tools import platform_tools as PT    # noqa: E402

PLAT = PT.current_platform()
DESC = {}
for entry in R.TOOLS:
    fn = entry.get("function") or {}
    DESC[fn.get("name")] = (fn.get("description") or "").strip()

AREA = {
    "核心基础": ["files", "shell", "jobs_tools", "styled", "render_tool",
                 "dataviz", "plan", "ask_tools", "intent", "error_tools",
                 "classify_tools"],
    "上下文与记忆": ["context_tools", "context_zone", "memory_tools",
                     "rag_tools", "growth_tools", "skills_tools",
                     "isolation_tools", "tool_context"],
    "任务与日程": ["task_tools", "schedule_tools", "autopilot_tools",
                   "teams_tools", "parallel", "subagent"],
    "配置与权限": ["config_tools", "permission_tools",
                   "auto_approve_tools", "balance_tools"],
    "工作区与会话": ["workspaces_tools"],
    "开发辅助": ["devkit"],
    "数据处理": ["datax", "data_tools"],
    "信息安全": ["secops", "infosec", "netops"],
    "联网与抓取": ["web", "web_advanced"],
    "视觉与浏览器": ["vision_agent", "browser_cdp"],
    "控件级操作": ["uia"],
    "沙箱与熔断": ["sandbox"],
    "录制与回放": ["record"],
    "跨系统弹窗": ["dialogs"],
    "媒体与 Office": ["media", "media_picker", "vision", "office"],
    "自我维护": ["self_upgrade", "self_repair_mode", "diagnostics",
                 "repair_tools", "hotload_tools", "plugin_dev",
                 "self_doubt_tool", "recovery_tools", "resume_tools"],
    "设备互联": ["device_link", "pc_link", "pc_smb", "pc_bootstrap"],
    "跨平台系统": ["tools", "sysops"],
    "Android / Termux": ["android", "android_apps", "android_extra",
                         "android_input", "termux", "api_wake",
                         "android_uia"],
}
mod2area = {}
for a, ms in AREA.items():
    for m in ms:
        mod2area[m] = a

buckets = {}
for name in sorted(R.TOOL_MAP.keys()):
    owner = str(R._TOOL_OWNER.get(name) or "?").split(".")[-1]
    area = "Windows 专用" if name.startswith("win_") else mod2area.get(owner, "其他")
    buckets.setdefault(area, {}).setdefault(owner, []).append(name)

order = [a for a in AREA if a in buckets] + \
    [a for a in ["Windows 专用", "其他"] if a in buckets]

L = ["# XLLY 工具清单（带说明）", "",
     "> %s · 全库 %d 个工具 / %d 个模块" % (
         time.strftime("%Y-%m-%d %H:%M"), len(R.TOOL_MAP),
         len(info.get("loaded") or [])),
     "> 核心常驻 %d · 本机（%s）当前实发 %d" % (
         len(R.CORE_TOOLS), PLAT, len(R.list_names())), "",
     "自动生成：`python scripts/_gen_tools_md.py`", "", "---", ""]

for area in order:
    mods = buckets[area]
    n = sum(len(v) for v in mods.values())
    L += ["## %s（%d 个）" % (area, n), ""]
    for mod in sorted(mods, key=lambda m: m):
        names = mods[mod]
        L += ["### %s" % mod, "", "| 工具 | 说明 |", "|---|---|"]
        for nm in names:
            d = DESC.get(nm) or "(无说明)"
            d = d.replace("|", "\\|").replace("\n", " ")
            L.append("| `%s` | %s |" % (nm, d))
        L.append("")
    L.append("")

out = os.path.join(ROOT, "docs", "reference", "TOOLS-INVENTORY.md")
io.open(out, "w", encoding="utf-8", newline="\n").write("\n".join(L))
print("[ok] %s" % out)
print("     %d 行 / %d 字符" % (len(L), len("\n".join(L))))
print("     有说明的工具 %d / %d"
      % (sum(1 for n in R.TOOL_MAP if DESC.get(n)), len(R.TOOL_MAP)))
