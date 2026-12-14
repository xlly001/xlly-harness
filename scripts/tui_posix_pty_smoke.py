# -*- coding: utf-8 -*-
"""POSIX 真 PTY 冒烟：用标准库 pty 起 TUI，验证启动/输入/退出。

与 `scripts/tui_pty_smoke.py`（Windows ConPTY + node-pty）互补：
本脚本只依赖 stdlib，可在 Linux/macOS CI 跑；Windows 上直接 SKIP。

退出码：0 通过 / 1 失败 / 2 跳过。
"""
from __future__ import annotations

import os
import re
import select
import signal
import struct
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _plain(buf):
    return ANSI.sub("", buf)


def _wait(master, proc, predicate, timeout=12.0):
    buf = ""
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            break
        r, _w, _x = select.select([master], [], [], 0.1)
        if not r:
            continue
        try:
            chunk = os.read(master, 65536)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk.decode("utf-8", "replace")
        if predicate(_plain(buf)):
            return buf
    return buf


def main():
    if os.name != "posix":
        print("[skip] POSIX pty 冒烟只在 POSIX 上运行")
        return 2
    try:
        import pty
        import termios
        import fcntl
    except ImportError as e:
        print("[skip] 缺少 pty 标准库：%s" % e)
        return 2

    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ,
                struct.pack("HHHH", 30, 100, 0, 0))
    env = dict(os.environ)
    env.update({
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": ROOT,
        "TERM": "xterm-256color", "COLORTERM": "truecolor",
        "XLLY_TUI_OFFLINE": "1",
    })
    proc = subprocess.Popen(
        [sys.executable, "-m", "xlly_harness.cli.tui_entry"],
        cwd=ROOT, env=env, stdin=slave, stdout=slave, stderr=slave,
        start_new_session=True)
    os.close(slave)
    try:
        buf = _wait(master, proc,
                    lambda s: ("Build" in s or "输入消息" in s), 15.0)
        ready = "Build" in _plain(buf) or "输入消息" in _plain(buf)
        os.write(master, b"hello")
        time.sleep(0.2)
        os.write(master, b"\x04")             # Ctrl+D 退出
        time.sleep(0.3)
        if proc.poll() is None:
            try:
                os.write(master, b"\x18q")     # leader q 兜底
            except OSError:
                pass
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        tail = ""
        try:
            while True:
                r, _w, _x = select.select([master], [], [], 0.1)
                if not r:
                    break
                chunk = os.read(master, 65536)
                if not chunk:
                    break
                tail += chunk.decode("utf-8", "replace")
        except OSError:
            pass
        text = _plain(buf + tail)
        ok = ready and proc.returncode == 0
        print("[%s] POSIX PTY ready=%s typed=%s exit=%s"
              % ("ok" if ok else "!!", ready, "hello" in text,
                 proc.returncode))
        return 0 if ok else 1
    finally:
        try:
            os.close(master)
        except OSError:
            pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
