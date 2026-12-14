"""桌面自动化：键盘 / 鼠标 / 剪贴板 / 截屏 / 窗口列表。

[2026-10-02 新增] 用户要的「控制操作系统界面」。

  Windows  SendInput（ctypes，零依赖）+ 剪贴板 API + PowerShell 截屏
  Linux    xdotool（键鼠）+ xclip/wl-copy（剪贴板）+ import/grim（截屏）
  Android  明确拒绝，走 termux-* 那套

设计原则：能力不足时返回可执行的补救提示（装什么），而不是抛异常。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

from . import probe

TIMEOUT = 15

# 特殊键名 -> 平台无关的语义键
SPECIAL = {
    "enter": "enter", "return": "enter", "tab": "tab", "esc": "esc",
    "escape": "esc", "space": "space", "backspace": "backspace",
    "delete": "delete", "del": "delete", "up": "up", "down": "down",
    "left": "left", "right": "right", "home": "home", "end": "end",
    "pageup": "pageup", "pagedown": "pagedown",
    "win": "win", "super": "win", "ctrl": "ctrl", "alt": "alt",
    "shift": "shift", "f1": "f1", "f2": "f2", "f3": "f3", "f4": "f4",
    "f5": "f5", "f6": "f6", "f7": "f7", "f8": "f8", "f9": "f9",
    "f10": "f10", "f11": "f11", "f12": "f12",
}


def _run(cmd, timeout=TIMEOUT):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, "命令不存在：%s" % cmd[0]
    except Exception as e:
        return 1, "%s: %s" % (type(e).__name__, e)


# ── Windows：SendInput ────────────────────────────────────
def _win_input():
    """构造 SendInput 所需的 ctypes 结构。返回 (user32, INPUT, 常量字典)。"""
    import ctypes
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    const = {
        "INPUT_KEYBOARD": 1, "INPUT_MOUSE": 0,
        "KEYEVENTF_KEYUP": 0x0002, "KEYEVENTF_UNICODE": 0x0004,
        "MOUSEEVENTF_MOVE": 0x0001, "MOUSEEVENTF_ABSOLUTE": 0x8000,
        "MOUSEEVENTF_LEFTDOWN": 0x0002, "MOUSEEVENTF_LEFTUP": 0x0004,
        "MOUSEEVENTF_RIGHTDOWN": 0x0008, "MOUSEEVENTF_RIGHTUP": 0x0010,
        "MOUSEEVENTF_MIDDLEDOWN": 0x0020, "MOUSEEVENTF_MIDDLEUP": 0x0040,
        "MOUSEEVENTF_WHEEL": 0x0800,
        "VK": {"enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20,
               "backspace": 0x08, "delete": 0x2E, "up": 0x26, "down": 0x28,
               "left": 0x25, "right": 0x27, "home": 0x24, "end": 0x23,
               "pageup": 0x21, "pagedown": 0x22, "win": 0x5B, "ctrl": 0x11,
               "alt": 0x12, "shift": 0x10,
               **{("f%d" % i): 0x6F + i for i in range(1, 13)}},
    }
    return ctypes.windll.user32, INPUT, const


def _win_send_vk(user32, INPUT, const, vk, up=False):
    inp = INPUT()
    inp.type = const["INPUT_KEYBOARD"]
    inp.u.ki.wVk = vk
    inp.u.ki.dwFlags = const["KEYEVENTF_KEYUP"] if up else 0
    user32.SendInput(1, __import__("ctypes").byref(inp),
                     __import__("ctypes").sizeof(INPUT))


def _win_type_unicode(user32, INPUT, const, text):
    """按 Unicode 逐字发送，绕开键盘布局，中文/emoji 也能打。"""
    import ctypes
    for ch in text:
        for up in (False, True):
            inp = INPUT()
            inp.type = const["INPUT_KEYBOARD"]
            inp.u.ki.wScan = ord(ch)
            inp.u.ki.dwFlags = const["KEYEVENTF_UNICODE"] | (
                const["KEYEVENTF_KEYUP"] if up else 0)
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


# ── 公开 API ─────────────────────────────────────────────
#: 修饰键：组合键里只允许出现在前半段
MODS = ("ctrl", "alt", "shift", "win")


def _vk_of(seg, vkmap):
    """把一个按键段解析成 Windows 虚拟键码；不认识返回 None。

    认识两种：SPECIAL 里的名字（含 return/del/escape 这些别名），
    以及单个字母/数字（VK 码就是 ASCII 大写码，VK_C = 0x43 = 'C'）。
    """
    key = SPECIAL.get(seg, seg)
    if key in vkmap:
        return vkmap[key]
    if len(key) == 1 and key.isascii() and (key.isalpha() or key.isdigit()):
        return ord(key.upper())
    return None


def _parse_combo(low):
    """解析 `ctrl+shift+esc` 这类组合键，返回 `(mods, main, err)`。

    只有**第一段是修饰键**才按组合键处理：`a+b` 是文本，不能报错。
    err 非空表示「这是组合键但写错了」，调用方必须报错——绝不能退化成
    逐字键入，那会往终端里真的敲一个字母 c，而用户以为发了中断。
    """
    parts = [p.strip() for p in low.split("+")]
    if not parts or parts[0] not in MODS:
        return [], None, ""
    if len(parts) == 1:
        return [], None, ""          # "ctrl" 单独一个键，走单键路径
    if "" in parts:
        return [], None, "组合键里有空段：%r（+ 两侧都要有键名）" % low
    mods, main = parts[:-1], parts[-1]
    bad = [p for p in mods if p not in MODS]
    if bad:
        return [], None, ("%s 不是修饰键；组合键前几段只能是 ctrl/alt/shift/win"
                          % "、".join(bad))
    return mods, main, ""


def send_keys(keys, repeat=1):
    """按键或输入文本。

    keys 可以是：
      "enter" / "ctrl" / "f5"      -> 单个特殊键
      "hello world"                -> 逐字输入文本（中文可用）
      "ctrl+c"                     -> 组合键（+ 分隔）

    [2026-11-07 P0 修] 组合键只在「第一段是修饰键」时才按组合键解析；
    解析到不认识的键位时**报错**，不再退化成逐字键入（旧行为：`ctrl+c` 因为
    `c` 不在 SPECIAL 表里，被当成文本打出一个 c）。
    支持 `ctrl+<字母/数字>`、`alt+<…>`、`ctrl+shift+<…>`、`win+<…>`，
    主键也可以是 enter/tab/esc/方向键/F1-F12。
    """
    why = probe.require("keys")
    if why:
        return why
    oid = probe.osid()
    n = max(1, int(repeat))

    if oid == probe.WIN:
        user32, INPUT, const = _win_input()
        low = str(keys).strip().lower()
        mods, main, err = _parse_combo(low)
        if err:
            return "[!!] %s" % err
        if main is not None:
            vk_mods = [_vk_of(m, const["VK"]) for m in mods]
            vk_main = _vk_of(main, const["VK"])
            bad = [m for m, vk in zip(mods, vk_mods) if vk is None]
            if bad:
                return "[!!] 不认识的修饰键：%s" % "、".join(bad)
            if vk_main is None:
                return ("[!!] 不认识的键位：%r。组合键不会退化成逐字键入。\n"
                        "可用：ctrl/alt/shift/win + 单个字母或数字，"
                        "或 enter/tab/esc/space/backspace/delete/方向键/"
                        "home/end/pageup/pagedown/f1-f12" % main)
            for _ in range(n):
                for m in vk_mods:
                    _win_send_vk(user32, INPUT, const, m)
                _win_send_vk(user32, INPUT, const, vk_main)
                _win_send_vk(user32, INPUT, const, vk_main, up=True)
                for m in reversed(vk_mods):
                    _win_send_vk(user32, INPUT, const, m, up=True)
            return "[ok] 已发送组合键：%s" % "+".join(mods + [main])
        for _ in range(n):
            if low in SPECIAL:
                vk = const["VK"][SPECIAL[low]]
                _win_send_vk(user32, INPUT, const, vk)
                _win_send_vk(user32, INPUT, const, vk, up=True)
            else:
                _win_type_unicode(user32, INPUT, const, str(keys))
        return "[ok] 已发送"

    # Linux / macOS：xdotool
    xdo = probe.has_xdotool()
    for _ in range(n):
        low = str(keys).strip().lower()
        if low in SPECIAL:
            code, out = _run([xdo, "key", SPECIAL[low]])
        elif "+" in low:
            code, out = _run([xdo, "key", low])
        else:
            code, out = _run([xdo, "type", "--clearmodifiers", str(keys)])
        if code != 0:
            return "[!!] xdotool 失败：%s" % out.strip()[:160]
    return "[ok] 已发送"


def mouse(action="click", x=None, y=None, button="left", amount=0, double=False):
    """鼠标操作。action: move / click / rclick / mclick / double / scroll"""
    why = probe.require("mouse")
    if why:
        return why
    oid = probe.osid()
    act = str(action).lower()

    if oid == probe.WIN:
        import ctypes
        user32, INPUT, const = _win_input()

        def _evt(flags, dx=0, dy=0, data=0):
            inp = INPUT()
            inp.type = const["INPUT_MOUSE"]
            inp.u.mi.dx = dx
            inp.u.mi.dy = dy
            inp.u.mi.mouseData = data
            inp.u.mi.dwFlags = flags
            user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

        if x is not None and y is not None:
            sw = user32.GetSystemMetrics(0) or 1
            sh = user32.GetSystemMetrics(1) or 1
            ax = int(int(x) * 65535 / sw)
            ay = int(int(y) * 65535 / sh)
            _evt(const["MOUSEEVENTF_MOVE"] | const["MOUSEEVENTF_ABSOLUTE"], ax, ay)
        if act == "move":
            return "[ok] 已移动"
        if act == "scroll":
            _evt(const["MOUSEEVENTF_WHEEL"], 0, 0, int(amount or 120))
            return "[ok] 已滚动"
        down, up = {
            "click": ("MOUSEEVENTF_LEFTDOWN", "MOUSEEVENTF_LEFTUP"),
            "rclick": ("MOUSEEVENTF_RIGHTDOWN", "MOUSEEVENTF_RIGHTUP"),
            "mclick": ("MOUSEEVENTF_MIDDLEDOWN", "MOUSEEVENTF_MIDDLEUP"),
        }.get(act, ("MOUSEEVENTF_LEFTDOWN", "MOUSEEVENTF_LEFTUP"))
        times = 2 if (act == "double" or double) else 1
        for _ in range(times):
            _evt(const[down])
            _evt(const[up])
            time.sleep(0.03)
        return "[ok] 已点击 x%s" % times

    xdo = probe.has_xdotool()
    if x is not None and y is not None:
        _run([xdo, "mousemove", str(int(x)), str(int(y))])
    cmds = {"click": ["click", "1"], "rclick": ["click", "3"],
            "mclick": ["click", "2"], "scroll": ["click", "4"]}
    if act == "move":
        return "[ok] 已移动"
    btn = cmds.get(act, ["click", "1"])
    reps = 2 if (act == "double" or double) else max(1, int(amount or 1))
    for _ in range(reps):
        code, out = _run([xdo] + btn)
        if code != 0:
            return "[!!] xdotool 失败：%s" % out.strip()[:160]
    return "[ok] 已点击"


def clipboard(action="get", text=""):
    """剪贴板读写。action: get / set"""
    oid = probe.osid()
    # Android：委托给现成的 termux 工具，别报"没有剪贴板工具"
    if oid == probe.ANDROID:
        if str(action).lower() == "set":
            t = probe._which("termux-clipboard-set")
            if not t:
                return "[!!] 需要 Termux:API（termux-clipboard-set）"
            p = subprocess.Popen([t], stdin=subprocess.PIPE)
            # [2026-10-18 修·卡死] communicate 原来没有 timeout：termux-api 服务没响应时
            # 这里会一直等，把整轮工具执行挂住（调度器的超时只放弃等待，杀不掉子进程）。
            try:
                p.communicate(str(text).encode(), timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                return "[!!] 写入剪贴板超时（termux-api 没响应）"
            return "[ok] 已写入剪贴板"
        t = probe._which("termux-clipboard-get")
        if not t:
            return "[!!] 需要 Termux:API（termux-clipboard-get）"
        code, out = _run([t])
        return out if code == 0 else "[!!] 读取失败：%s" % out[:120]

    if str(action).lower() == "set":
        if oid == probe.WIN:
            return _win_clip_set(text)
        tool = probe._which("wl-copy", "xclip")
        if tool.endswith("xclip"):
            p = subprocess.Popen([tool, "-selection", "clipboard"],
                                 stdin=subprocess.PIPE)
            try:
                p.communicate(str(text).encode(), timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                return "[!!] 写入剪贴板超时（%s 没响应）" % tool
            return "[ok] 已写入剪贴板"
        if tool:
            p = subprocess.Popen([tool], stdin=subprocess.PIPE)
            try:
                p.communicate(str(text).encode(), timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                return "[!!] 写入剪贴板超时（%s 没响应）" % tool
            return "[ok] 已写入剪贴板"
        return probe.require("clipboard") or "[!!] 没有可用的剪贴板工具"

    if oid == probe.WIN:
        return _win_clip_get()
    tool = probe._which("wl-paste", "xclip")
    if tool:
        cmd = [tool] if tool.endswith("wl-paste") else [tool, "-selection", "clipboard", "-o"]
        code, out = _run(cmd)
        return out if code == 0 else "[!!] 读取失败：%s" % out[:120]
    return probe.require("clipboard") or "[!!] 没有可用的剪贴板工具"


def _win_clip_get():
    try:
        import ctypes
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        if not u.OpenClipboard(None):
            return "[!!] 打不开剪贴板"
        try:
            h = u.GetClipboardData(13)          # CF_UNICODETEXT
            if not h:
                return "(剪贴板为空或非文本)"
            p = k.GlobalLock(h)
            try:
                return ctypes.wstring_at(p)
            finally:
                k.GlobalUnlock(h)
        finally:
            u.CloseClipboard()
    except Exception as e:
        return "[!!] 读剪贴板失败：%s" % e


def _win_clip_set(text):
    try:
        import ctypes
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        data = str(text)
        GMEM_MOVEABLE = 0x0002
        h = k.GlobalAlloc(GMEM_MOVEABLE, (len(data) + 1) * 2)
        p = k.GlobalLock(h)
        ctypes.memmove(p, ctypes.create_unicode_buffer(data), (len(data) + 1) * 2)
        k.GlobalUnlock(h)
        if not u.OpenClipboard(None):
            return "[!!] 打不开剪贴板"
        try:
            u.EmptyClipboard()
            u.SetClipboardData(13, h)
        finally:
            u.CloseClipboard()
        return "[ok] 已写入剪贴板"
    except Exception as e:
        return "[!!] 写剪贴板失败：%s" % e


def screenshot(path=""):
    """截屏存到 path。返回文件路径或错误。"""
    oid = probe.osid()
    # Android：Termux 没有系统截屏，只能调相机；明确说明，别硬报失败
    if oid == probe.ANDROID:
        t = probe._which("termux-camera-photo")
        if not t:
            return "[!!] Termux 无截屏能力，需要 Termux:API 的 termux-camera-photo"
        path = path or os.path.join(os.path.expanduser("~"),
                                    "xlly-shot-%d.jpg" % int(time.time()))
        code, out = _run([t, "-c", "0", path])
        return path if code == 0 else "[!!] 拍照失败：%s" % out[:160]

    why = probe.require("screenshot")
    if why:
        return why
    path = path or os.path.join(os.path.expanduser("~"), "xlly-shot-%d.png"
                                % int(time.time()))
    oid = probe.osid()

    if oid == probe.WIN:
        ps = probe.has_powershell()
        if not ps:
            return "[!!] 需要 PowerShell 才能截屏"
        script = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
            "$b=New-Object Drawing.Bitmap("
            "[Windows.Forms.SystemInformation]::VirtualScreen.Width,"
            "[Windows.Forms.SystemInformation]::VirtualScreen.Height);"
            "[Drawing.Graphics]::FromImage($b).CopyFromScreen(0,0,0,0,$b.Size);"
            "$b.Save('%s');$b.Dispose()" % path.replace("'", "''"))
        code, out = _run([ps, "-NoProfile", "-Command", script])
        return path if code == 0 and os.path.exists(path) else \
            "[!!] 截屏失败：%s" % out.strip()[:200]

    tool = probe._which("grim", "import", "screencapture")
    if not tool:
        return "[!!] 没有截屏工具（grim / imagemagick import / screencapture）"
    cmd = [tool, path] if tool.endswith("grim") else (
        [tool, "-window", "root", path] if tool.endswith("import")
        else [tool, "-x", path])
    code, out = _run(cmd)
    return path if code == 0 and os.path.exists(path) else \
        "[!!] 截屏失败：%s" % out.strip()[:200]


def windows(limit=20):
    """窗口列表。Windows 走 PowerShell；Linux 走 wmctrl。"""
    oid = probe.osid()
    if oid == probe.WIN:
        ps = probe.has_powershell()
        if not ps:
            return probe.require("window_list") or "[!!] 需要 PowerShell"
        script = ("Get-Process | Where-Object {$_.MainWindowTitle -ne ''} | "
                  "Select-Object -First %d Id,ProcessName,MainWindowTitle | "
                  "Format-Table -AutoSize | Out-String -Width 200" % int(limit))
        code, out = _run([ps, "-NoProfile", "-Command", script])
        return out.strip() if code == 0 else "[!!] 取窗口失败：%s" % out[:160]

    why = probe.require("window_list")
    if why:
        return why
    code, out = _run([probe.has_wmctrl(), "-l"])
    if code != 0:
        return "[!!] wmctrl 失败：%s" % out[:160]
    lines = out.splitlines()[:int(limit)]
    return "@@TABLE\n  %-12s %-24s %s\n%s" % (
        "窗口ID", "主机", "标题",
        "\n".join("  " + l for l in lines)) if lines else "(无窗口)"
