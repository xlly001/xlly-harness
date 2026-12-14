# -*- coding: utf-8 -*-
"""终端宽度探测的跨环境测试。

覆盖场景：
    1. 正常 tty
    2. XLLY_COLUMNS 显式覆盖（CI / 截图对齐用）
    3. COLUMNS 环境变量（快照，只在没有 tty 时该被采用）
    4. stdout 重定向到文件（stderr 还是终端）
    5. stdout + stderr 全部重定向（没有任何 tty）
    6. fallback 永不炸

用法：python scripts/test_term_width.py
"""
import os
import sys
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TMP = os.path.join(ROOT, "assets", "_wtest.txt")


def _probe():
    """子进程模式：只打印当前拿到的宽度。"""
    from xlly_harness.utils import os_compat
    print(os_compat.get_terminal_width(80))


if len(sys.argv) > 1 and sys.argv[1] == "probe":
    _probe()
    sys.exit(0)

if not os.path.isdir(os.path.dirname(TMP)):
    os.makedirs(os.path.dirname(TMP), exist_ok=True)

from xlly_harness.utils import os_compat   # noqa: E402
from xlly_harness.cli import widths        # noqa: E402

print("=== 1. 当前环境（直接调用）===")
print("  os_compat.get_terminal_size :", os_compat.get_terminal_size())
print("  widths.term_width           :", widths.term_width(60))

print("=== 2. XLLY_COLUMNS 显式覆盖 ===")
os.environ["XLLY_COLUMNS"] = "137"
print("  设成 137，读到           :", os_compat.get_terminal_width(80), "(应为 137)")
del os.environ["XLLY_COLUMNS"]

print("=== 3. COLUMNS 环境变量（启动快照）===")
os.environ["COLUMNS"] = "99"
w = os_compat.get_terminal_width(80)
print("  设成 99，读到            :", w, "(有 tty 时应忽略，取实况)")
del os.environ["COLUMNS"]

me = os.path.abspath(__file__)


def _run(redir_out, redir_err):
    with open(TMP, "w", encoding="utf-8") as f:
        kw = {"stdout": f, "text": True}
        if redir_err:
            kw["stderr"] = f
        subprocess.run([sys.executable, me, "probe"], **kw)
    with open(TMP, encoding="utf-8") as f:
        return f.read().strip()


print("=== 4. stdout 重定向，stderr 仍是终端 ===")
print("  子进程拿到              :", _run(True, False), "(应能通过 stderr 拿到实况)")

print("=== 5. stdout + stderr 全部重定向 ===")
print("  子进程拿到              :", _run(True, True), "(Windows 应靠 CONOUT$ 拿到实况)")

print("=== 6. 兜底不炸 ===")
old_out = sys.__stdout__
try:
    sys.__stdout__ = None
    print("  stdout 为 None 时       :", os_compat.get_terminal_width(42), "(不应抛异常)")
finally:
    sys.__stdout__ = old_out

try:
    os.remove(TMP)
except Exception:
    pass
