# -*- coding: utf-8 -*-
"""验证编码修复：跨平台系统工具在 Windows 上能否正确解出中文。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.tools import sysops as S    # noqa: E402
from xlly_harness.tools import netops as N    # noqa: E402
from xlly_harness.utils import os_compat as osc   # noqa: E402

print("=== decode_bytes 单元验证 ===")
cases = [
    ("纯 ASCII", b"hello"),
    ("UTF-8 中文", "进程列表".encode("utf-8")),
    ("GBK 中文", "进程列表".encode("gbk")),
    ("UTF-8 混排", "PID 1234 内存 8MB".encode("utf-8")),
    ("GBK 混排", "PID 1234 内存 8MB".encode("gbk")),
]
for name, raw in cases:
    got = osc.decode_bytes(raw)
    ok = "进程" in got or "hello" in got or "内存" in got
    print("  [%s] %-12s -> %s" % ("ok" if ok else "!!", name, got))

print()
print("=== 通过注册表调 sys_info / sys_procs（真实调用路径）===")
try:
    from xlly_harness.tools import registry, load_builtin
    load_builtin()
    for tool_name in ("sys_info", "sys_procs"):
        try:
            out = str(registry.execute(tool_name, {}))
            print("--- %s ---" % tool_name)
            print(out[:500])
        except Exception as e:
            print("  [!!] %s: %s: %s" % (tool_name, type(e).__name__, e))
except Exception as e:
    print("  [!!] 加载失败：%s: %s" % (type(e).__name__, e))
