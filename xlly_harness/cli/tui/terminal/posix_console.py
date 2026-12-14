"""POSIX 控制台低层：termios raw mode / select 等待。

只允许本模块出现 termios/select；Terminal/适配器通过这里的函数访问。
"""
from __future__ import annotations


def enter_raw(fd):
    """进入 raw mode，返回保存的 termios 设置；失败返回 None。"""
    try:
        import termios
        import tty
        saved = termios.tcgetattr(fd)
        tty.setraw(fd)
        return saved
    except Exception:  # noqa: BLE001
        return None


def restore_raw(fd, saved):
    if saved is None:
        return
    try:
        import termios
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
    except Exception:  # noqa: BLE001
        pass


def wait_readable(fd, timeout):
    try:
        import select
        r, _w, _x = select.select([fd], [], [], timeout)
        return bool(r)
    except Exception:  # noqa: BLE001
        return False
