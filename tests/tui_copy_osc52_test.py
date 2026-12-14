# -*- coding: utf-8 -*-
"""OSC 52 只能报「已发送」，不许报「已复制」。

[2026-11-08 用户四条修复 ③]
  `_write_clipboard_osc52` 把序列写给终端后直接返回 True，但终端**没有
  任何回读通道**：剪贴板可能是空的，提示却说「已复制」。假成功比失败更坏
  ——用户会以为复制好了，粘贴发现没有，然后怀疑自己。
  现在三态：`ok`（回读确认）/ `sent`（只发出，无法确认）/ `failed`。

运行：python tests/tui_copy_osc52_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from xlly_harness.cli import tui_loop as L       # noqa: E402
from xlly_harness.cli.tui_i18n import _MESSAGES, t  # noqa: E402
from xlly_harness.cli.tui.terminal.services import clipboard as C  # noqa: E402
from tui_app_test import _app                   # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _force_osc52():
    """把"本地命令全失败、只剩 OSC 52"这条真实路径摆出来。"""
    saved = (C.WIN, C._write_clipboard_posix_cmds, C._write_clipboard_osc52)
    C.WIN = False
    C._write_clipboard_posix_cmds = lambda data: False
    C._write_clipboard_osc52 = lambda data: True
    return saved


def _restore(saved):
    C.WIN, C._write_clipboard_posix_cmds, C._write_clipboard_osc52 = saved


def main():
    saved = _force_osc52()
    try:
        print("== ③ 模块层：OSC 52 成功 ≠ 已复制 ==")
        status = C.write_clipboard_ex("abc")
        check("write_clipboard_ex 返回 sent", status == "sent", status)
        check("write_clipboard 仍返回 True（序列确实发出）",
              C.write_clipboard("abc") is True)
        check("bool 版 copy() 不把 sent 当成功",
              C.TuiClipboard().copy("abc") is False)
        check("copy_ex() 返回 sent", C.TuiClipboard().copy_ex("abc") == "sent")

        print("== ③ 全部路径失败 → failed（不许伪装成功） ==")
        C._write_clipboard_osc52 = lambda data: False
        check("write_clipboard_ex 返回 failed",
              C.write_clipboard_ex("abc") == "failed")
        check("write_clipboard 返回 False",
              C.write_clipboard("abc") is False)
    finally:
        _restore(saved)

    print("== [2026-11-08] Windows 系统剪贴板全失败 → 仍尝试 OSC 52 ==")
    saved_win = (C.WIN, C._write_clipboard_win, C._write_clipboard_osc52)
    try:
        C.WIN = True
        C._write_clipboard_win = lambda data: False   # 模拟 Win32/clip/PS 全失败
        C._write_clipboard_osc52 = lambda data: True
        check("Windows 仍尝试 OSC 52 并返回 True",
              C.write_clipboard("abc") is True)
        check("Windows OSC 52 只算 sent",
              C.write_clipboard_ex("abc") == "sent")
        check("Windows OSC 52 置未确认标记",
              C.last_write_unverified() is True)
        C._write_clipboard_osc52 = lambda data: False
        check("Windows 全路径失败 → failed",
              C.write_clipboard_ex("abc") == "failed")

        print("== [2026-11-08] Linux 只装 xsel：写入/读取都要命中 ==")
        C.WIN = False                       # 读路径也会看 WIN，必须先切回 POSIX
        calls = []

        class _P:
            returncode = 0
            stdout = b""

        old_run = C.subprocess.run

        def _run(cmd, **kw):
            calls.append(list(cmd))
            if cmd[0] != "xsel":
                raise FileNotFoundError(cmd[0])
            return _P()

        try:
            C.subprocess.run = _run
            check("xclip 缺失时回退 xsel 写入成功",
                  C._write_clipboard_posix_cmds("abc") is True)
            names = [c[0] for c in calls]
            check("写入顺序 xclip 先于 xsel",
                  names.index("xclip") < names.index("xsel"), names)
        finally:
            C.subprocess.run = old_run

        read_calls = []

        class _P2:
            returncode = 0
            stdout = b"hi"

        def _run_read(cmd, **kw):
            read_calls.append(list(cmd))
            if cmd[0] != "xsel":
                raise FileNotFoundError(cmd[0])
            return _P2()

        old_run = C.subprocess.run
        try:
            C.subprocess.run = _run_read
            check("xclip 缺失时回退 xsel 读取成功",
                  C.read_clipboard() == "hi")
            names = [c[0] for c in read_calls]
            check("读取顺序 xclip 先于 xsel",
                  names.index("xclip") < names.index("xsel"), names)
        finally:
            C.subprocess.run = old_run
    finally:
        C.WIN, C._write_clipboard_win, C._write_clipboard_osc52 = saved_win

    print("== ③ App 层：提示文案必须是「已发送」，不是「已复制」 ==")
    app, _c, _t = _app()
    if app.services is not None and app.services.clipboard is not None:
        app.services.clipboard.copy_ex = lambda text: "sent"
        app._copy_selection("abc", clear=False)
        toast = str(getattr(app.st, "toast", "") or "")
        check("提示等于 i18n「无法确认」文案", toast == t("msg.copy_unverified"),
              toast)
        check("提示里没有「已复制」", "已复制" not in toast, toast)

        app.services.clipboard.copy_ex = lambda text: "failed"
        app._copy_selection("abc", clear=False)
        toast2 = str(getattr(app.st, "toast", "") or "")
        check("失败仍是失败文案", toast2 == t("msg.copy_failed"), toast2)
    else:
        check("测试环境应有 clipboard 服务", False, app.services)

    print("== ③ 多语言：两个新 key 都有 zh/en ==")
    for key in ("msg.copy_unverified", "code.copy_unverified"):
        check("%s 有 zh/en" % key,
              key in _MESSAGES and {"zh", "en"} <= set(_MESSAGES[key]),
              _MESSAGES.get(key))

    print("\n" + ("全部通过" if not FAILS else "失败 %d 项：%s"
                                % (len(FAILS), ", ".join(FAILS))))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
