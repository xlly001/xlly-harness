# -*- coding: utf-8 -*-
"""平台覆盖审计：统计每个平台的工具数量与缺口。

做法：加载全部工具模块，用 registry 的模块归属表反查
「哪个工具来自哪个模块」，再按模块的平台特征归类。
比肉眼看模块名可靠。

用法：python scripts/audit_platforms.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.tools import load_builtin, registry  # noqa: E402

TOOLS_DIR = os.path.join(ROOT, "xlly_harness", "tools")

# 平台特征词：出现在源码里就认为该模块服务这个平台
SIGNS = {
    "windows": [r"IS_WIN", r"os\.name\s*==\s*[\"']nt[\"']", r"win32", r"powershell",
                r"winreg", r"tasklist", r"schtasks", r"netsh"],
    "android": [r"termux", r"android", r"am\s+start", r"getprop", r"dumpsys"],
    "macos": [r"darwin", r"osascript", r"launchctl", r"pbcopy", r"\.app/"],
    "linux": [r"systemctl", r"xdg-open", r"/proc/", r"apt\b", r"pacman", r"dnf\b"],
    "posix": [r"os_compat", r"posix", r"shutil\.which"],
}

result = load_builtin()
print("=== 加载结果 ===")
print("  模块 %d 个，注册工具 %d 个" % (len(result.get("loaded", [])), result.get("tools", 0)))
failed = result.get("failed") or {}
if failed:
    print("  加载失败的模块 %d 个：" % len(failed))
    for k, v in sorted(failed.items()):
        print("    [!!] %s -> %s" % (k, str(v)[:110]))
else:
    print("  没有加载失败的模块")

owners = getattr(registry, "_TOOL_OWNER", {})
# owner 形如 xlly_harness.tools.win_sys
by_mod = {}
for tool_name, mod in owners.items():
    short = (mod or "?").split(".")[-1]
    by_mod.setdefault(short, []).append(tool_name)

print()
print("=== 按平台归类 ===")
buckets = {k: {"mods": [], "tools": 0} for k in SIGNS}
buckets["other"] = {"mods": [], "tools": 0}

for mod, names in sorted(by_mod.items()):
    path = os.path.join(TOOLS_DIR, mod + ".py")
    if not os.path.isfile(path):
        buckets["other"]["mods"].append((mod, "未找到源码", len(names)))
        buckets["other"]["tools"] += len(names)
        continue
    try:
        src = open(path, encoding="utf-8", errors="replace").read()
    except Exception:
        src = ""
    hits = []
    for plat, pats in SIGNS.items():
        if any(re.search(p, src) for p in pats):
            hits.append(plat)
    # 归类规则：命中多个平台（含 posix）= 跨平台；只命中一个 = 该平台专用
    real = [h for h in hits if h != "posix"]
    if len(real) >= 2:
        key = "other" if "posix" not in hits else "posix"
        label = "跨平台"
    elif len(real) == 1:
        key = real[0]
        label = real[0]
    elif "posix" in hits:
        key = "posix"
        label = "跨平台(底层)"
    else:
        key = "other"
        label = "未标注"
    buckets[key]["mods"].append((mod, label, len(names)))
    buckets[key]["tools"] += len(names)

NAME = {"windows": "Windows", "android": "Android/Termux", "macos": "macOS",
        "linux": "Linux", "posix": "跨平台通用", "other": "未明确平台"}
for key in ("windows", "android", "linux", "macos", "posix", "other"):
    b = buckets[key]
    print()
    print("--- %s：%d 个模块 / %d 个工具 ---" % (NAME[key], len(b["mods"]), b["tools"]))
    for mod, label, n in sorted(b["mods"]):
        print("    %-22s %3d 个工具  (%s)" % (mod, n, label))

print()
print("=== 结论 ===")
for key in ("windows", "android", "linux", "macos"):
    print("  %-14s 工具 %d 个" % (NAME[key], buckets[key]["tools"]))
print("  跨平台通用    工具 %d 个" % (buckets["posix"]["tools"] + buckets["other"]["tools"]))
