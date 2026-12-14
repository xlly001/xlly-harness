# -*- coding: utf-8 -*-
"""终端 profile 矩阵：能力/后端/适配器 start→read→stop 不崩（无需真 TTY）。"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xlly_harness.cli.tui.terminal import build_terminal_session  # noqa: E402
from xlly_harness.cli.tui.terminal.base import (  # noqa: E402
    TerminalCapabilities, TerminalServices)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


class FakeTerm:
    def __init__(self):
        import io
        self.out = io.StringIO()
        self.entered = 0
        self.left = 0

    def size(self):
        return (100, 30)

    def enter(self):
        self.entered += 1

    def leave(self):
        self.left += 1

    def read_key(self, timeout=0.06):
        return None

    def draw(self, frame, cursor=None):
        pass


CASES = [
    ("wt", {"WT_SESSION": "x"}, "win", "windows-vt", "wt"),
    ("conhost", {}, "win", "windows-vt", "conhost"),
    ("kitty", {"TERM": "xterm-kitty", "KITTY_WINDOW_ID": "1"}, "linux", "posix", "kitty"),
    ("tmux", {"TERM": "screen-256color", "TMUX": "1"}, "linux", "posix", "tmux"),
    ("termux", {"TERMUX_VERSION": "1", "PREFIX": "/data/data/com.termux/files/usr"}, "termux", "termux", "termux"),
    ("dumb", {"TERM": "dumb"}, "linux", "dumb", "dumb"),
]


def main():
    for name, env, platform, backend, profile in CASES:
        term = FakeTerm()
        try:
            s = build_terminal_session(term=term, env=env,
                                       platform_key=platform, is_tty=True,
                                       services=TerminalServices())
            check("%s backend" % name, s.capabilities.backend == backend,
                  s.capabilities.backend)
            check("%s profile" % name, s.capabilities.profile == profile,
                  s.capabilities.profile)
            s.start()
            ev = s.read_event(0.01)
            s.stop()
            if name == "dumb":
                check("%s 不触碰真终端" % name,
                      term.entered == 0 and term.left == 0,
                      (term.entered, term.left))
            else:
                check("%s 生命周期" % name,
                      term.entered >= 1 and term.left >= 1,
                      (term.entered, term.left))
            check("%s read_event 不崩" % name, ev is None or ev is not None)
        except Exception as e:  # noqa: BLE001
            check("%s 执行" % name, False, repr(e))
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("终端 profile 矩阵通过（%d cases）" % len(CASES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
