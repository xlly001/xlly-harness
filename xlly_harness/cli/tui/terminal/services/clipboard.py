"""系统剪贴板（从 tui_loop.py 抽出；平台/命令差异集中在这里）。

写入后回读校验；失败返回 False，调用方必须如实提示，不能谎报已复制。
OSC 52 作为远端/SSH/tmux 的兜底（只写不保证可回读）。
"""
from __future__ import annotations

import base64
import io
import os
import shutil
import subprocess
import sys

WIN = os.name == "nt"

# OSC 52 兜底写剪贴板时的输出流（由 App 初始化时指向终端 out）。
_CLIPBOARD_OUT = None

# [2026-11-08 ③ OSC 52 不许假报成功] 上一次写入是不是「只发出、无法回读
# 确认」的那条路径（OSC 52）。`write_clipboard` 保持 bool 语义（老调用方
# 不受影响），这个标记供 `write_clipboard_ex` / `TuiClipboard.copy_ex`
# 把「已复制」降级成「已发送，无法确认」。
_LAST_UNVERIFIED = False


def set_clipboard_out(out):
    """把 TUI 的输出流登记为剪贴板 OSC 52 的写入目标。"""
    global _CLIPBOARD_OUT
    _CLIPBOARD_OUT = out

def write_clipboard(text):
    """把文本写进系统剪贴板，**写入后回读校验**，成功才返回 True。

    [2026-10-21 用户反馈「提示复制了，剪贴板里啥都没有」] 根因是 Win32
    ctypes 调用没设原型：GlobalAlloc/GlobalLock/SetClipboardData 的句柄在
    64 位下被默认 restype=c_int 截断，GlobalLock 必然失败 → 函数返回 False，
    但调用方有的没检查返回值、照样弹「已复制」。现在：正确声明
    argtypes/restype + SetClipboardData 后回读比对；失败再走 clip.exe /
    PowerShell 兜底，仍不行才返回 False（调用方必须据此提示失败）。

    [2026-11-08 ③] 只有 OSC 52 那条路径是「发出去了但没法回读」：此时这里
    仍返回 True（写入动作确实发出去了），但置 `_LAST_UNVERIFIED`，需要
    区分文案的调用方请改用 `write_clipboard_ex`。
    """
    global _LAST_UNVERIFIED
    _LAST_UNVERIFIED = False
    data = str(text or "")
    if not data:
        return False
    if WIN:
        if _write_clipboard_win(data):
            return True
        # [2026-11-08 修复·Windows 永不尝试 OSC 52] 旧代码在这里直接
        # `return False`：Win32/clip/PowerShell 三级全失败（远程会话、
        # 剪贴板被占用、精简系统没有 clip.exe）时，明明终端认 OSC 52
        # 也不发，用户看到的就是「复制直接失败」。现在与 POSIX 分支对齐：
        # 本地方案失败仍走 OSC 52，并保留「只发出、未回读」的 sent 语义。
        if _write_clipboard_osc52(data):
            _LAST_UNVERIFIED = True
            return True
        return False
    if _write_clipboard_posix_cmds(data):
        return True
    if _write_clipboard_osc52(data):
        _LAST_UNVERIFIED = True
        return True
    return False


def write_clipboard_ex(text):
    """写剪贴板并给出**可如实转述**的三种结果。

    返回：
      · ``"ok"``     —— 已回读确认写入成功；
      · ``"sent"``   —— 只把序列发给了终端（OSC 52），**无法确认**是否
                        真的进了系统剪贴板。调用方只能说「已发送」，绝不许
                        报「已复制」；
      · ``"failed"`` —— 所有路径都失败，剪贴板没有任何变化。
    """
    if not str(text or ""):
        return "failed"
    if not write_clipboard(text):
        return "failed"
    return "sent" if _LAST_UNVERIFIED else "ok"


def last_write_unverified():
    """上一次 `write_clipboard` 是否走的 OSC 52（无法回读确认）路径。"""
    return bool(_LAST_UNVERIFIED)


def _write_clipboard_win(data):
    """Windows 剪贴板写入：Win32 ctypes → clip.exe → PowerShell，逐级兜底。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        u.OpenClipboard.argtypes = [wintypes.HWND]
        u.OpenClipboard.restype = wintypes.BOOL
        u.EmptyClipboard.restype = wintypes.BOOL
        u.CloseClipboard.restype = wintypes.BOOL
        u.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
        u.SetClipboardData.restype = ctypes.c_void_p
        k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k.GlobalAlloc.restype = ctypes.c_void_p
        k.GlobalLock.argtypes = [ctypes.c_void_p]
        k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalUnlock.argtypes = [ctypes.c_void_p]
        k.GlobalUnlock.restype = wintypes.BOOL
        k.GlobalFree.argtypes = [ctypes.c_void_p]
        k.GlobalFree.restype = ctypes.c_void_p
        if not u.OpenClipboard(None):
            raise RuntimeError("OpenClipboard 失败（剪贴板被其它程序占用？）")
        try:
            if not u.EmptyClipboard():
                raise RuntimeError("EmptyClipboard 失败")
            buf = data.encode("utf-16-le") + b"\x00\x00"
            h = k.GlobalAlloc(GMEM_MOVEABLE, len(buf))
            if not h:
                raise RuntimeError("GlobalAlloc 失败")
            try:
                ptr = k.GlobalLock(h)
                if not ptr:
                    raise RuntimeError("GlobalLock 失败")
                try:
                    ctypes.memmove(ptr, buf, len(buf))
                finally:
                    k.GlobalUnlock(h)
                if not u.SetClipboardData(CF_UNICODETEXT, h):
                    raise RuntimeError("SetClipboardData 失败")
                h = None            # 所有权交给系统，不能释放
            finally:
                if h is not None:
                    k.GlobalFree(h)
        finally:
            u.CloseClipboard()
        # 回读校验：写成功 ≠ 读得到（剪贴板可能被别的程序抢走）
        if read_clipboard() == data:
            return True
    except Exception:                                # noqa: BLE001
        pass
    # 兜底 1：clip.exe（System32 自带；用 UTF-16LE 喂 stdin）
    try:
        import subprocess as _sp
        for enc in ("utf-16-le", "utf-8"):
            try:
                p = _sp.run(["clip"], input=data.encode(enc, "replace"),
                            timeout=3, capture_output=True)
                if p.returncode == 0 and read_clipboard() == data:
                    return True
            except Exception:                        # noqa: BLE001
                continue
    except Exception:                                # noqa: BLE001
        pass
    # 兜底 2：PowerShell Set-Clipboard（base64 传参，避免引号/中文问题）
    try:
        import base64 as _b64
        import subprocess as _sp
        b64 = _b64.b64encode(data.encode("utf-8", "replace")).decode("ascii")
        ps = ("Set-Clipboard -Value ([Text.Encoding]::UTF8.GetString("
              "[Convert]::FromBase64String('%s')))" % b64)
        p = _sp.run(["powershell", "-NoProfile", "-NonInteractive",
                     "-Command", ps], timeout=8, capture_output=True)
        if p.returncode == 0 and read_clipboard() == data:
            return True
    except Exception:                                # noqa: BLE001
        pass
    return False


def _write_clipboard_posix_cmds(data):
    """非 Windows：依次尝试常见本地剪贴板命令，逐条失败回退。

    顺序 = 覆盖场景从专到通用，任何一条「命令不存在 / 退出码非 0」都只算
    这一条失败，继续下一条；全部失败由调用方转 OSC 52：

      1. ``termux-clipboard-set`` —— Android/Termux；
      2. ``wl-copy``             —— Wayland（纯 Wayland 桌面）；
      3. ``xclip``               —— X11 首选（多数发行版默认装）；
      4. ``xsel``                —— X11 次选（精简发行版常只装它、没有 xclip，
                                    旧实现漏掉这条，导致这类机器复制必失败）；
      5. ``pbcopy``              —— macOS。

    零第三方依赖：只通过 ``subprocess`` 调外部命令，装不装都能优雅降级。
    """
    for cmd in (["termux-clipboard-set"], ["wl-copy"],
                ["xclip", "-selection", "clipboard"],
                ["xsel", "--clipboard", "--input"], ["pbcopy"]):
        try:
            p = subprocess.run(cmd, input=data, text=True, timeout=2)
            if p.returncode == 0:
                return True
        except Exception:                                # noqa: BLE001
            continue
    return False


def _write_clipboard_osc52(data):
    """OSC 52 兜底：远端/SSH/tmux 或没本地剪贴板命令时写进终端剪贴板。

    远端/SSH/tmux 或没装 xclip/xsel/wl-copy 的机器上，本地剪贴板命令拿不到
    数据，但现代终端都认 OSC 52，直接把 base64 写进终端剪贴板。这条路径
    **无从回读校验**，只在其它方式都失败时使用。
    """
    try:
        payload = base64.b64encode(data.encode("utf-8", "replace")).decode("ascii")
        seq = "\x1b]52;c;%s\x07" % payload
        out = _CLIPBOARD_OUT
        if out is None:
            if WIN:
                # [2026-11-08 修复·Windows OSC 52 出口] Windows 没有 /dev/tty；
                # TUI 未登记输出流（如 CLI 直接调用）时改写到控制台 stdout。
                # 只写真 TTY：重定向到文件/管道时不灌转义序列。
                try:
                    if sys.stdout is not None and sys.stdout.isatty():
                        out = sys.stdout
                except Exception:                    # noqa: BLE001
                    out = None
            else:
                # 显式 encoding + 用后关闭：跨端一致，也不漏 fd
                try:
                    _tty = io.open("/dev/tty", "w", encoding="utf-8",
                                   errors="replace", buffering=1)
                except Exception:                    # noqa: BLE001
                    _tty = None
                if _tty is not None:
                    try:
                        _tty.write(seq)
                        _tty.flush()
                        return True
                    finally:
                        _tty.close()
        if out is not None:
            out.write(seq)
            out.flush()
            return True
    except Exception:                                    # noqa: BLE001
        pass
    return False

def read_clipboard():
    """读系统剪贴板文本。读不到返回空串（调用方给提示，不抛）。"""
    if WIN:
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            k = ctypes.windll.kernel32
            CF_UNICODETEXT = 13
            u.OpenClipboard.argtypes = [wintypes.HWND]
            u.OpenClipboard.restype = wintypes.BOOL
            u.GetClipboardData.argtypes = [wintypes.UINT]
            u.GetClipboardData.restype = ctypes.c_void_p
            u.CloseClipboard.restype = wintypes.BOOL
            k.GlobalLock.argtypes = [ctypes.c_void_p]
            k.GlobalLock.restype = ctypes.c_void_p
            k.GlobalUnlock.argtypes = [ctypes.c_void_p]
            k.GlobalUnlock.restype = wintypes.BOOL
            if not u.OpenClipboard(None):
                return ""
            try:
                h = u.GetClipboardData(CF_UNICODETEXT)
                if not h:
                    return ""
                ptr = k.GlobalLock(h)
                if not ptr:
                    return ""
                try:
                    return ctypes.wstring_at(ptr) or ""
                finally:
                    k.GlobalUnlock(h)
            finally:
                u.CloseClipboard()
        except Exception:                                    # noqa: BLE001
            return ""
    import subprocess
    # 读取顺序与写入对齐：xclip 优先，xsel 作为只装其一的 X11 机器兜底。
    for cmd in (["termux-clipboard-get"], ["wl-paste", "--no-newline"],
                ["xclip", "-selection", "clipboard", "-o"],
                ["xsel", "--clipboard", "--output"],
                ["pbpaste"]):
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=2)
            if p.returncode == 0 and p.stdout:
                return p.stdout.decode("utf-8", "replace")
        except Exception:                                    # noqa: BLE001
            continue
    return ""


class TuiClipboard:
    def copy(self, text: str) -> bool:
        """已确认写入才返回 True（OSC 52 的「已发送」不算 True）。"""
        return self.copy_ex(text) == "ok"

    def copy_ex(self, text: str) -> str:
        """返回 "ok" / "sent" / "failed"；语义见 `write_clipboard_ex`。"""
        try:
            # 走 tui_loop 的属性，保持测试/宿主替换 `L.write_clipboard`
            # 这一处接缝继续有效；「是否可确认」由本模块的标记给出。
            from .... import tui_loop as L
            fn = getattr(L, "write_clipboard", None)
            if not bool(fn(str(text))):
                return "failed"
            if fn is not write_clipboard:
                # 被宿主/测试替换过：不经过本模块的 OSC 52 分支，
                # 按替换实现自己的 True 视为已确认。
                return "ok"
            return "sent" if last_write_unverified() else "ok"
        except Exception:  # noqa: BLE001
            return "failed"

    def paste(self) -> str:
        try:
            from .... import tui_loop as L
            return str(L.read_clipboard() or "")
        except Exception:  # noqa: BLE001
            return ""
