# -*- coding: utf-8 -*-
"""滚轮输入探针：看你的终端到底发了什么字节。

用法：
    python xlly-harness/examples/scroll_probe.py

操作（进备用屏后）：
    · 在终端里滚动鼠标滚轮几次（向上、向下各几次）
    · 按一下 ↑ 上下方向键、PgUp、PgDn
    · 随便打几个字母
    · 按 q 退出（或 Ctrl+C）
退出后会把捕获到的原始字节和解析结果打印出来，并存一份到
    <repo-root>\scroll_probe_out.txt
"""
from __future__ import annotations

import os
import sys
import time

# 可移植定位：本文件在 <repo>/xlly-harness/examples/，上溯两层即仓库根
_HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _HARNESS)

from xlly_harness.cli.footer import (ALT_OFF, ALT_ON, ESC, MOUSE_OFF,  # noqa: E402
                                     MOUSE_ON)

OUT = os.path.join(_HARNESS, "..", "scroll_probe_out.txt")


# ── raw 模式（只关行缓冲/回显，不做任何解析）──────────────
def raw_open():
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetStdHandle.restype = wintypes.HANDLE
        k32.GetStdHandle.argtypes = [wintypes.DWORD]
        k32.GetConsoleMode.argtypes = [wintypes.HANDLE,
                                       ctypes.POINTER(wintypes.DWORD)]
        k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        h = k32.GetStdHandle(-10)
        mode = wintypes.DWORD()
        if not h or not k32.GetConsoleMode(h, ctypes.byref(mode)):
            return None
        saved = (h, mode.value)
        new = mode.value & ~0x0002 & ~0x0004 & ~0x0001 & ~0x0040
        k32.SetConsoleMode(h, new | 0x0080)
        import msvcrt
        return ("nt", saved, msvcrt)
    import termios
    import tty
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    tty.setraw(fd)
    return ("posix", saved, fd)


def raw_close(tok):
    if tok is None:
        return
    if tok[0] == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        h, saved = tok[1]
        k32.SetConsoleMode(h, saved)
    else:
        import termios
        _, saved, fd = tok
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def read_bytes(tok, timeout: float = 0.0):
    """原样取字节，不做任何解释。"""
    if tok[0] == "nt":
        msvcrt = tok[2]
        out = []
        end = time.time() + timeout
        while True:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                out.append(ch.encode("utf-8", "surrogateescape"))
                end = time.time() + 0.05      # 有数据就再多等一会儿
                continue
            if time.time() >= end:
                break
            time.sleep(0.005)
        return b"".join(out)
    import select
    r = select.select([sys.stdin], [], [], timeout)[0]
    if not r:
        return b""
    return os.read(sys.stdin.fileno(), 256)


def main():
    print("终端探针：即将进入备用屏。")
    print("  · 滚动鼠标滚轮（上/下各几次）")
    print("  · 按 ↑ ↓ PgUp PgDn")
    print("  · 打几个字母")
    print("  · 按 q 退出")
    print("按回车开始…")
    try:
        input()
    except Exception:
        pass

    w = sys.stdout.write
    w(ALT_ON + MOUSE_ON + ESC + "[2J" + ESC + "[H")
    w("滚动鼠标滚轮，按 ↑↓ PgUp PgDn，打几个字母，按 q 退出\r\n")
    w("（屏幕上不会显示按键，退出后统一打印）\r\n")
    sys.stdout.flush()

    tok = raw_open()
    if tok is None:
        w(ALT_OFF + MOUSE_OFF)
        print("无法进入 raw 模式（拿不到控制台句柄）")
        return 1

    chunks = []
    t0 = time.time()
    try:
        while time.time() - t0 < 60:          # 最多 60 秒
            data = read_bytes(tok, 0.2)
            if not data:
                continue
            chunks.append((time.time() - t0, data))
            if b"q" in data or b"\x03" in data:
                if data in (b"q", b"\x03"):
                    break
    finally:
        raw_close(tok)
        w(ALT_OFF + MOUSE_OFF + ESC + "[2J" + ESC + "[H")
        sys.stdout.flush()

    # ── 分析 ──
    lines = []
    lines.append("=" * 70)
    lines.append("终端: os.name=%s  TERM=%r  WT_SESSION=%r  MSYSTEM=%r"
                 % (os.name, os.environ.get("TERM"),
                    os.environ.get("WT_SESSION"), os.environ.get("MSYSTEM")))
    lines.append("共捕获 %d 个数据块" % len(chunks))
    lines.append("=" * 70)
    all_bytes = b"".join(c[1] for c in chunks)
    has_mouse = b"[<" in all_bytes
    lines.append("是否出现 SGR 鼠标序列 (ESC[<) : %s" % has_mouse)
    lines.append("是否出现任何 ESC (0x1b)       : %s" % (b"\x1b" in all_bytes))
    lines.append("")
    lines.append("── 逐块明细（时间, 字节, 可打印形式）──")
    for dt, data in chunks:
        printable = data.decode("utf-8", "replace")
        printable = printable.replace("\x1b", "<ESC>").replace("\r", "<CR>")
        printable = printable.replace("\n", "<LF>").replace("\x7f", "<BS>")
        lines.append("  +%.3fs  %-34r  %s" % (dt, data, printable))

    lines.append("")
    lines.append("── 逐字节十六进制（前 400 字节）──")
    hexs = " ".join("%02x" % b for b in all_bytes[:400])
    lines.append("  " + hexs)

    lines.append("")
    lines.append("── 用 footer 的解析器解释一遍 ──")
    try:
        from xlly_harness.cli.footer import RawInput

        class _F:
            def set_input(self, s):
                pass

        ri = RawInput(_F())
        ri._pend = b""
        feed = iter([c[1] for c in chunks] + [b""] * 200)
        ri._read_avail = lambda timeout=0.0: next(feed, b"")
        keys = []
        for _ in range(len(chunks) * 60 + 200):
            k = ri.poll_key()
            if k is not None:
                keys.append(k)
        lines.append("  解析结果: %r" % (keys,))
        lines.append("  其中滚轮事件: %d 个" % sum(
            1 for k in keys if k[0] in ("scroll_up", "scroll_down")))
    except Exception as e:
        lines.append("  解析失败: %s: %s" % (type(e).__name__, e))

    report = "\n".join(lines)
    try:
        with open(OUT, "w", encoding="utf-8") as f:
            f.write(report + "\n")
    except Exception as e:
        print("写文件失败:", e)
    print(report)
    print("\n已保存到:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
