"""Windows 桌面交互工具：剪贴板 / 朗读 / 通知 / 快捷方式 / 窗口 / 截图 / 音量。

[2026-10-02 新增] 这些能力在 Android 侧由 termux.py、android*.py 提供，
到了 Windows 就是空白。本模块用「系统自带 PowerShell + 标准库 ctypes」补齐，
不引入第三方包。

关键实现选择：PowerShell 一律用 -EncodedCommand（UTF-16LE + base64）传脚本。
原因是 Windows 命令行对引号的处理极其坑，中文路径、嵌套引号经常把脚本切碎；
base64 传过去等于绕开整个解析层，实测最稳。
"""
from __future__ import annotations

import base64
import ctypes
import os
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"


def _ps(script, timeout=30):
    """执行一段 PowerShell，返回 (rc, 输出)。用 -EncodedCommand 避免引号地狱。"""
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    try:
        pre = "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        enc = base64.b64encode((pre + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="ignore", shell=False)
        return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()
    except FileNotFoundError:
        return 127, "[错误] 找不到 powershell.exe"
    except subprocess.TimeoutExpired:
        return 124, "[超时] PowerShell 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _psq(s):
    """把字符串安全地嵌进 PowerShell 单引号字符串。"""
    return "'" + str(s).replace("'", "''") + "'"


@tool("win_clip",
      "Windows 剪贴板：get 读取文本，set 写入文本（action 默认 get）。",
      {"action": {"type": "string"}, "text": {"type": "string"}})
def win_clip(action="get", text=""):
    a = (action or "get").strip().lower()
    if a == "get":
        rc, out = _ps("Get-Clipboard -Raw")
        return out if out else "[ok] 剪贴板为空"
    if a == "set":
        rc, out = _ps("Set-Clipboard -Value %s" % _psq(text))
        return "[ok] 已写入剪贴板（%d 字符）" % len(text or "") if rc == 0 else out
    return "[错误] 未知 action：%s（可用 get/set）" % action


@tool("win_tts",
      "用 Windows 自带 SAPI 朗读一段文本（离线，不联网）。",
      {"text": {"type": "string"}, "rate": {"type": "integer"}},
      ["text"])
def win_tts(text, rate=0):
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.Rate = %d;"
        "$s.Speak(%s);" % (int(rate), _psq(text))
    )
    rc, out = _ps(script, timeout=120)
    return "[ok] 已朗读 %d 字" % len(text) if rc == 0 else out


@tool("win_toast",
      "弹一个 Windows 桌面通知（气泡，几秒后自动消失）。",
      {"title": {"type": "string"}, "text": {"type": "string"}},
      ["text"])
def win_toast(title="", text=""):
    t = title or "XLLY"
    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$n = New-Object System.Windows.Forms.NotifyIcon;"
        "$n.Icon = [System.Drawing.SystemIcons]::Information;"
        "$n.Visible = $true;"
        "$n.ShowBalloonTip(5000, %s, %s, [System.Windows.Forms.ToolTipIcon]::Info);"
        "Start-Sleep -Milliseconds 5200;"
        "$n.Dispose();" % (_psq(t), _psq(text))
    )
    rc, out = _ps(script, timeout=30)
    return "[ok] 已弹通知：%s" % t if rc == 0 else out


@tool("win_link",
      "创建 Windows 快捷方式（.lnk）。path 是 lnk 完整路径，"
      "target 是目标程序，args 可选，workdir 可选。",
      {"path": {"type": "string"}, "target": {"type": "string"},
       "args": {"type": "string"}, "workdir": {"type": "string"}},
      ["path", "target"])
def win_link(path, target, args="", workdir=""):
    if not path.lower().endswith(".lnk"):
        path = path + ".lnk"
    script = (
        "$w = New-Object -ComObject WScript.Shell;"
        "$s = $w.CreateShortcut(%s);"
        "$s.TargetPath = %s;"
        "$s.Arguments = %s;"
        "%s"
        "$s.Save();" % (_psq(path), _psq(target), _psq(args),
                        ("$s.WorkingDirectory = %s;" % _psq(workdir)) if workdir else "")
    )
    rc, out = _ps(script, timeout=25)
    return "[ok] 已创建快捷方式：%s -> %s" % (path, target) if rc == 0 else out


# ---- 窗口操作（ctypes 调 user32，不依赖 pywin32）----

_w32 = ctypes.windll.user32 if IS_WIN else None
EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_int, ctypes.c_int) if IS_WIN else None


def _list_windows():
    """返回 [(hwnd, 标题, 类名)]，只要可见且有标题的顶层窗口。"""
    out = []

    def cb(hwnd, _l):
        if not _w32.IsWindowVisible(hwnd):
            return True
        n = _w32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        _w32.GetWindowTextW(hwnd, buf, n + 1)
        cbuf = ctypes.create_unicode_buffer(256)
        _w32.GetClassNameW(hwnd, cbuf, 256)
        out.append((int(hwnd), buf.value, cbuf.value))
        return True

    _w32.EnumWindows(EnumWindowsProc(cb), 0)
    return out


@tool("win_window",
      "Windows 窗口操作：list 列出可见窗口，find 按标题关键字找，"
      "focus 把窗口切到前台，close 关闭窗口，keys 向窗口发按键（如 ^c、{ENTER}）。",
      {"action": {"type": "string"}, "match": {"type": "string"},
       "keys": {"type": "string"}},
      ["action"])
def win_window(action, match="", keys=""):
    if not IS_WIN:
        return "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    a = (action or "").strip().lower()
    wins = _list_windows()
    if a == "list":
        if not wins:
            return "[ok] 没有可见窗口"
        return "\n".join("0x%08X  %s  [%s]" % (h, t, c) for h, t, c in wins[:80])
    if a == "find":
        hit = [w for w in wins if (match or "").lower() in w[1].lower()]
        if not hit:
            return "[ok] 没找到标题含 %r 的窗口" % match
        return "\n".join("0x%08X  %s  [%s]" % (h, t, c) for h, t, c in hit[:40])
    target = None
    for h, t, c in wins:
        if (match or "").lower() in t.lower():
            target = (h, t)
            break
    if a in ("focus", "close", "keys"):
        if not match:
            return "[错误] %s 需要 match 参数（标题关键字）" % a
        if target is None:
            return "[错误] 没找到标题含 %r 的窗口" % match
        h, t = target
        if a == "focus":
            _w32.ShowWindow(h, 9)
            ok = _w32.SetForegroundWindow(h)
            return "[ok] 已切到前台：%s" % t if ok else "[错误] 切换前台失败（可能被系统策略拦）"
        if a == "close":
            _w32.PostMessageW(h, 0x0010, 0, 0)
            return "[ok] 已发送关闭消息：%s" % t
        if a == "keys":
            if not keys:
                return "[错误] keys 需要按键串，例如 ^c 或 {ENTER}"
            _w32.ShowWindow(h, 9)
            _w32.SetForegroundWindow(h)
            rc, out = _ps(
                "Add-Type -AssemblyName System.Windows.Forms;"
                "Start-Sleep -Milliseconds 250;"
                "[System.Windows.Forms.SendKeys]::SendWait(%s);" % _psq(keys), timeout=25)
            return "[ok] 已向 %s 发送按键 %r" % (t, keys) if rc == 0 else out
    return "[错误] 未知 action：%s（可用 list/find/focus/close/keys）" % action


@tool("win_shot",
      "Windows 截图保存为 PNG。path 是保存路径；"
      "region='full' 全屏，或传 'x,y,w,h' 截指定区域。",
      {"path": {"type": "string"}, "region": {"type": "string"}},
      ["path"])
def win_shot(path, region="full"):
    if not IS_WIN:
        return "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    if region and region != "full":
        try:
            x, y, w, h = [int(v) for v in region.split(",")]
        except Exception:
            return "[错误] region 格式应为 x,y,w,h 或 full"
        box = "%d, %d, %d, %d" % (x, y, w, h)
    else:
        box = ""
    script = (
        "Add-Type -AssemblyName System.Windows.Forms, System.Drawing;"
        "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen;"
        "%s"
        "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height);"
        "$g = [System.Drawing.Graphics]::FromImage($bmp);"
        "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size);"
        "$bmp.Save(%s, [System.Drawing.Imaging.ImageFormat]::Png);"
        "$g.Dispose(); $bmp.Dispose();" % (
            "$b = New-Object System.Drawing.Rectangle(%s);" % box if box else "",
            _psq(os.path.abspath(path)))
    )
    rc, out = _ps(script, timeout=40)
    if rc == 0 and os.path.exists(path):
        return "[ok] 截图已保存：%s（%d 字节）" % (os.path.abspath(path), os.path.getsize(path))
    return out


@tool("win_vol",
      "调节系统音量：action=up/down/mute，step 是步数（默认 2，每步约 2%）。"
      "用系统音量键实现，不是精确设值。",
      {"action": {"type": "string"}, "step": {"type": "integer"}})
def win_vol(action="up", step=2):
    a = (action or "up").strip().lower()
    if a == "mute":
        script = ("$w = New-Object -ComObject WScript.Shell;"
                  "$w.SendKeys([char]173);")
        rc, out = _ps(script, timeout=15)
        return "[ok] 已切换静音" if rc == 0 else out
    if a not in ("up", "down"):
        return "[错误] 未知 action：%s（可用 up/down/mute）" % action
    ch = 175 if a == "up" else 174
    n = max(1, min(int(step or 2), 50))
    script = ("$w = New-Object -ComObject WScript.Shell;"
              "1..%d | ForEach-Object { $w.SendKeys([char]%d); "
              "Start-Sleep -Milliseconds 40 };" % (n, ch))
    rc, out = _ps(script, timeout=25)
    return "[ok] 音量已%s %d 步" % ("调高" if a == "up" else "调低", n) if rc == 0 else out
