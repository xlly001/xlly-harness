"""主机探测：识别当前操作系统与可用能力。

[2026-10-02 新增] Windows / Linux 端能力层的地基。所有跨平台工具先问
它「我能在什么系统上、有什么可用」，再决定走哪条实现或干脆拒绝，
而不是各写各的 os.name 判断散落全项目。
"""
from __future__ import annotations

import os
import platform
import shutil
import sys
from ...quiet import note as _qnote

# 支持被识别的平台标识
WIN = "windows"
LINUX = "linux"
MACOS = "macos"
ANDROID = "android"
UNKNOWN = "unknown"


def osid() -> str:
    """返回平台标识。Android 优先于 Linux（Termux 也报 Linux）。"""
    if os.name == "nt" or sys.platform.startswith("win"):
        return WIN
    if "android" in (platform.platform() or "").lower():
        return ANDROID
    if os.path.exists("/system/bin/sh") and not shutil.which("apt-get"):
        return ANDROID
    if sys.platform == "darwin":
        return MACOS
    if sys.platform.startswith("linux"):
        return LINUX
    return UNKNOWN


def is_windows() -> bool:
    return osid() == WIN


def is_linux() -> bool:
    return osid() == LINUX


def _which(*names) -> str:
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return ""


def has_powershell() -> str:
    return _which("powershell", "pwsh") if is_windows() else ""


def has_xdotool() -> str:
    return _which("xdotool") if osid() in (LINUX, MACOS) else ""


def has_wmctrl() -> str:
    return _which("wmctrl") if is_linux() else ""


def has_tasklist() -> str:
    return _which("tasklist") if is_windows() else ""


def has_ps() -> str:
    return _which("ps") if osid() in (LINUX, MACOS, ANDROID) else ""


def has_netstat() -> str:
    return _which("netstat", "ss")


def has_ffmpeg() -> str:
    return _which("ffmpeg")


# ── 外部命令体检（[2026-10-10] 新增）──────────────────────────────
# 由来：`capabilities()` 只探了 6 个命令（ps / netstat / xdotool / wmctrl /
# xclip / 截图三选一）。但 host 各模块在 POSIX 分支上还依赖
# **notify-send（通知）、pactl|amixer（音量）、loginctl（电源）、lsof（端口）、
# tesseract|whisper（OCR/语音）** —— 这些从没进过任何体检，
# 用户在 Linux 上第一反应是"功能坏了"，其实是缺个命令。
# 这里把它们登记成表：能力 -> (候选命令, 各发行版的包名)。
# 返回的是**描述信息**，不是"能/不能"的判断 —— 判断交给调用方。
_DEPS = {
    "keys":         (("xdotool", "ydotool"), "xdotool: 模拟按键（X11）",
                     {"debian": "xdotool", "arch": "xdotool", "fedora": "xdotool"}),
    "mouse":        (("xdotool", "ydotool"), "xdotool: 移动/点击鼠标（X11）",
                     {"debian": "xdotool", "arch": "xdotool", "fedora": "xdotool"}),
    "clipboard":    (("xclip", "xsel", "wl-copy"), "xclip / wl-copy: 剪贴板读写",
                     {"debian": "xclip", "arch": "xclip", "fedora": "xclip"}),
    "screenshot":   (("import", "grim", "scrot", "gnome-screenshot"),
                     "imagemagick(import) 或 grim(X11/Wayland) / scrot",
                     {"debian": "imagemagick", "arch": "imagemagick", "fedora": "ImageMagick"}),
    "window_list":  (("wmctrl",), "wmctrl: 列窗口 / 切窗口",
                     {"debian": "wmctrl", "arch": "wmctrl", "fedora": "wmctrl"}),
    "notify_send":  (("notify-send", "zenity"), "notify-send: 桌面通知",
                     {"debian": "libnotify-bin", "arch": "libnotify", "fedora": "libnotify"}),
    "volume":       (("pactl", "amixer"), "pactl(PulseAudio) 或 amixer(ALSA): 音量",
                     {"debian": "pulseaudio-utils / alsa-utils", "arch": "libpulse / alsa-utils",
                      "fedora": "pulseaudio-utils / alsa-utils"}),
    "power":        (("systemctl", "loginctl"), "systemctl/loginctl: 关机/重启/注销/锁屏",
                     {"debian": "systemd（多数发行版自带）", "arch": "systemd", "fedora": "systemd"}),
    "port_proc":    (("lsof", "ss"), "lsof / ss: 查端口占用它的进程",
                     {"debian": "lsof / iproute2", "arch": "lsof / iproute2",
                      "fedora": "lsof / iproute"}),
    "ask_dialog":   (("zenity", "kdialog"), "zenity 或 kdialog: 图形提问框",
                     {"debian": "zenity", "arch": "zenity", "fedora": "zenity"}),
    "ocr":          (("tesseract",), "tesseract: 图片文字识别（可选）",
                     {"debian": "tesseract-ocr", "arch": "tesseract", "fedora": "tesseract"}),
    "speech":       (("whisper", "whisper-cli", "ffmpeg"), "whisper / ffmpeg: 语音转写（可选）",
                     {"debian": "ffmpeg（whisper 需 pip 装）", "arch": "ffmpeg", "fedora": "ffmpeg"}),
}


def dep_status() -> list:
    """逐项报告外部依赖是否就绪。返回 [{cap, ok, found, want, why, install}]。

    [2026-10-10 新增] 给 `host_caps` 工具用：让"缺什么、怎么装"在
    **第一次调用前**就能看见，而不是等某个工具报错才知道。
    """
    out = []
    oid = osid()
    for cap, (cands, why, pkgs) in _DEPS.items():
        found = _which(*cands)
        ok = bool(found)
        # Windows / Termux 上这些 POSIX 命令本来就不适用，不报"缺失"
        if oid == WIN:
            continue
        if oid == ANDROID and not ok:
            continue
        out.append({
            "cap": cap, "ok": ok, "found": found,
            "want": " / ".join(cands), "why": why,
            "install": pkgs.get("debian", ""),
        })
    return out


def missing_deps() -> list:
    """只返回缺失项，按能力名排序。"""
    return [d for d in dep_status() if not d["ok"]]


def has_chrome_debug_port() -> bool:
    """本机是否开着 Chrome/Edge 的远程调试端口（CDP）。"""
    import socket
    for port in (9222, 9223, 9229):
        s = socket.socket()
        s.settimeout(0.25)
        try:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        except Exception as _e:
            _qnote(_e, "capabilities/host/probe.py:158")
        finally:
            s.close()
    return False


def info() -> dict:
    """主机概况。任何一项取不到都用 '-' 兜底，不抛异常。"""
    d = {
        "osid": osid(),
        "os_name": os.name,
        "platform": platform.platform(),
        "release": platform.release(),
        "machine": platform.machine(),
        "arch": platform.architecture()[0],
        "python": platform.python_version(),
        "executable": sys.executable,
        "cwd": os.getcwd(),
        "cpu": platform.processor() or "-",
    }
    try:
        d["cpu_count"] = os.cpu_count()
    except Exception:
        d["cpu_count"] = "-"
    return d


def capabilities() -> dict:
    """能力表：功能 -> 可用的实现路径（'' 表示不可用）。"""
    oid = osid()
    caps = {
        "proc_list": "", "proc_kill": "", "port_list": "",
        "keys": "", "mouse": "", "clipboard": "", "screenshot": "",
        "window_list": "", "browser_cdp": "",
    }
    if oid == WIN:
        caps["proc_list"] = has_tasklist() or "ctypes"
        caps["proc_kill"] = "taskkill" if _which("taskkill") else ""
        caps["port_list"] = has_netstat()
        caps["keys"] = "ctypes"          # SendInput，无需外部工具
        caps["mouse"] = "ctypes"
        caps["clipboard"] = "ctypes"     # win32 剪贴板 API
        caps["screenshot"] = "ctypes"    # GDI BitBlt
        caps["window_list"] = has_powershell() and "powershell" or "ctypes"
        caps["browser_cdp"] = "ok" if has_chrome_debug_port() else "port-closed"
    elif oid in (LINUX, MACOS):
        caps["proc_list"] = has_ps()
        caps["proc_kill"] = "kill" if _which("kill") else ""
        caps["port_list"] = has_netstat()
        caps["keys"] = "xdotool" if has_xdotool() else ""
        caps["mouse"] = "xdotool" if has_xdotool() else ""
        caps["clipboard"] = _which("xclip", "wl-copy", "pbcopy")
        caps["screenshot"] = _which("import", "grim", "screencapture")
        caps["window_list"] = "wmctrl" if has_wmctrl() else ""
        caps["browser_cdp"] = "ok" if has_chrome_debug_port() else "port-closed"
    else:
        # Android / Termux：桌面那套不可用，明确标出来，别让调用方猜
        caps["proc_list"] = has_ps()
        caps["port_list"] = has_netstat()
        caps["clipboard"] = _which("termux-clipboard-get")
        caps["screenshot"] = _which("termux-camera-photo")
    return caps


def summary() -> str:
    """人类可读的一句话概况 + 能力表，供 os_info 工具输出。"""
    d = info()
    caps = capabilities()
    lines = [
        "系统      %s (%s)" % (d["osid"], d["platform"]),
        "架构      %s / %s / %d 核" % (d["machine"], d["arch"], d["cpu_count"] or 0),
        "Python    %s" % d["python"],
        "解释器    %s" % d["executable"],
        "工作目录  %s" % d["cwd"],
        "",
        "能力                     实现",
    ]
    for k in sorted(caps):
        v = caps[k] or "不可用"
        lines.append("  %-22s %s" % (k, v))
    return "\n".join(lines)


def require(cap: str) -> str:
    """要某能力，返回空串表示可用；否则返回拒绝原因（给工具层直接用）。"""
    v = capabilities().get(cap, "")
    if v:
        return ""
    return ("[!!] 当前平台 %s 不支持 %s。%s"
            % (osid(), cap, _hint(cap)))


def _hint(cap: str) -> str:
    oid = osid()
    tips = {
        "keys": "Linux 需要 xdotool：sudo apt install xdotool",
        "mouse": "Linux 需要 xdotool：sudo apt install xdotool",
        "clipboard": "Linux 需要 xclip：sudo apt install xclip",
        "screenshot": "Linux 需要 imagemagick(import) 或 grim",
        "window_list": "Linux 需要 wmctrl：sudo apt install wmctrl",
        "browser_cdp": "请用 --remote-debugging-port=9222 启动 Chrome/Edge",
    }
    if oid in (ANDROID,):
        return "Termux 请用对应的 termux-* 工具"
    return tips.get(cap, "")
