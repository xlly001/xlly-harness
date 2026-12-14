"""系统音量控制（Windows / Linux / macOS，Android 降级）。

[2026-10-02 新增] 桌面端主音量读取 / 设置 / 静音。

  get_volume()       -> dict  当前音量百分比与是否静音
  set_volume(pct)    -> str   设主音量 0-100
  mute(on=None)      -> str   静音/取消静音（on=None 则切换）

  Windows  ctypes 调 winmm（waveOutGetVolume/SetVolume），零外部依赖
  Linux    pactl 或 amixer
  macOS    osascript（set volume）
  Android  termux-volume（Termux:API）
"""
from __future__ import annotations

import re
import shutil
import subprocess

from . import probe
from ...quiet import note as _qnote

TIMEOUT = 12


def _run(cmd, timeout=TIMEOUT):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, errors="replace")
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()
    except FileNotFoundError:
        return 127, "命令不存在：%s" % cmd[0]
    except Exception as e:
        return 1, "%s: %s" % (type(e).__name__, e)


def _which(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return ""


# ---------------------------------------------------------------- Windows winmm
# 注：下划线函数里 import ctypes 是故意的——非 Windows 平台不会有 WinDLL。

def _win_vol_get():
    """返回 (left, right)，均为 0-0xFFFF；失败抛异常。"""
    import ctypes
    from ctypes import wintypes
    winmm = ctypes.WinDLL("winmm")
    winmm.waveOutGetVolume.argtypes = [wintypes.HANDLE,
                                       ctypes.POINTER(wintypes.DWORD)]
    winmm.waveOutGetVolume.restype = wintypes.UINT
    vol = wintypes.DWORD()
    if winmm.waveOutGetVolume(0, ctypes.byref(vol)) != 0:
        raise OSError("waveOutGetVolume 返回失败")
    return vol.value & 0xFFFF, (vol.value >> 16) & 0xFFFF


def _win_vol_set(left, right):
    import ctypes
    from ctypes import wintypes
    winmm = ctypes.WinDLL("winmm")
    winmm.waveOutSetVolume.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    winmm.waveOutSetVolume.restype = wintypes.UINT
    v = (int(left) & 0xFFFF) | ((int(right) & 0xFFFF) << 16)
    return winmm.waveOutSetVolume(0, v)


# ---------------------------------------------------------------- 对外
def get_volume():
    """返回 {'percent','muted','backend'}；失败返回 {'error': ...}。"""
    oid = probe.osid()

    if oid == probe.WIN:
        try:
            l, r = _win_vol_get()
            pct = int(round(max(l, r) * 100 / 0xFFFF))
            return {"percent": pct, "muted": pct == 0, "backend": "winmm"}
        except Exception as e:
            return {"error": "winmm 读取失败：%s: %s" % (type(e).__name__, e)}

    if oid == probe.ANDROID:
        h = _which("termux-volume")
        if not h:
            return {"error": "Android 需要 Termux:API（pkg install termux-api）"}
        rc, out = _run([h])
        if rc != 0:
            return {"error": "termux-volume 失败：%s" % out}
        try:
            import json
            streams = {s.get("stream"): s for s in json.loads(out)}
            s = streams.get("music") or next(iter(streams.values()))
            c, top = int(s.get("volume", 0)), int(s.get("max_volume", 15)) or 15
            return {"percent": int(round(c * 100 / top)),
                    "muted": c == 0, "backend": "termux-volume", "raw": out}
        except Exception as e:
            return {"error": "无法解析 termux-volume 输出：%s: %s" % (
                type(e).__name__, out)}

    if oid == probe.MACOS:
        rc, out = _run(["osascript", "-e",
                        "output volume of (get volume settings)"])
        if rc == 0 and out.isdigit():
            pct = int(out)
            return {"percent": pct, "muted": pct == 0, "backend": "osascript"}
        return {"error": "osascript 读取音量失败：%s" % out}

    # Linux
    pactl = _which("pactl")
    if pactl:
        rc, out = _run([pactl, "get-sink-volume", "@DEFAULT_SINK@"])
        if rc == 0:
            m = re.search(r"(\d+)%", out)
            _, out2 = _run([pactl, "get-sink-mute", "@DEFAULT_SINK@"])
            return {"percent": int(m.group(1)) if m else 0,
                    "muted": "yes" in out2.lower(), "backend": "pactl"}
    amixer = _which("amixer")
    if amixer:
        rc, out = _run([amixer, "get", "Master"])
        if rc == 0:
            m = re.search(r"\[(\d+)%\]", out)
            return {"percent": int(m.group(1)) if m else 0,
                    "muted": "[off]" in out, "backend": "amixer"}
    return {"error": "需要 pactl（pulseaudio-utils）或 amixer（alsa-utils）"}


def set_volume(percent) -> str:
    """设置主音量，percent 0-100。"""
    try:
        pct = max(0, min(100, int(round(float(percent)))))
    except Exception:
        return "[!!] percent 必须是数字，收到：%r" % (percent,)
    oid = probe.osid()

    if oid == probe.WIN:
        try:
            v = int(pct * 0xFFFF / 100)
            rc = _win_vol_set(v, v)
            return "ok" if rc == 0 else "[!!] winmm 设置失败 rc=%s" % rc
        except Exception as e:
            return "[!!] winmm 设置失败：%s: %s" % (type(e).__name__, e)

    if oid == probe.ANDROID:
        h = _which("termux-volume")
        if not h:
            return "[!!] Android 需要 Termux:API（pkg install termux-api）"
        # 把 0-100 百分比换算成该流的实际档位（music 通常 0-15）
        top = 15
        rc, out = _run([h])
        try:
            import json
            for s in json.loads(out):
                if s.get("stream") == "music":
                    top = int(s.get("max_volume", 15)) or 15
                    break
        except Exception as _e:
            _qnote(_e, "capabilities/host/audio.py:158")
        level = int(round(pct * top / 100))
        rc, out = _run([h, "music", str(level)])
        return "ok" if rc == 0 else "[!!] termux-volume 失败：%s" % out

    if oid == probe.MACOS:
        rc, out = _run(["osascript", "-e",
                        "set volume output volume %d" % pct])
        return "ok" if rc == 0 else "[!!] osascript 失败：%s" % out

    # Linux
    pactl = _which("pactl")
    if pactl:
        rc, out = _run([pactl, "set-sink-volume", "@DEFAULT_SINK@", "%d%%" % pct])
        if rc == 0:
            return "ok"
    amixer = _which("amixer")
    if amixer:
        rc, out = _run([amixer, "set", "Master", "%d%%" % pct])
        return "ok" if rc == 0 else "[!!] amixer 失败：%s" % out
    return "[!!] 需要 pactl 或 amixer"


def mute(on=None) -> str:
    """静音 / 取消静音 / 切换（on=None）。"""
    oid = probe.osid()
    tgt = None if on is None else bool(on)

    if oid == probe.WIN:
        try:
            if tgt is True:
                return set_volume(0)
            if tgt is False:
                return set_volume(50)
            cur = get_volume().get("percent", 0)
            return set_volume(0 if cur else 50)
        except Exception as e:
            return "[!!] winmm 静音失败：%s: %s" % (type(e).__name__, e)

    if oid == probe.ANDROID:
        h = _which("termux-volume")
        if not h:
            return "[!!] Android 需要 Termux:API"
        cur = get_volume()
        if tgt is None:
            tgt = cur.get("percent", 0) > 0
        rc, out = _run([h, "music", "0" if tgt else "15"])
        return "ok" if rc == 0 else "[!!] termux-volume 失败：%s" % out

    if oid == probe.MACOS:
        if tgt is None:
            rc, out = _run(["osascript", "-e",
                            "set volume output muted (not (output muted of "
                            "(get volume settings)))"])
        else:
            rc, out = _run(["osascript", "-e", "set volume output muted %s"
                            % ("true" if tgt else "false")])
        return "ok" if rc == 0 else "[!!] osascript 失败：%s" % out

    # Linux
    pactl = _which("pactl")
    if pactl:
        a = "toggle" if tgt is None else ("1" if tgt else "0")
        rc, out = _run([pactl, "set-sink-mute", "@DEFAULT_SINK@", a])
        if rc == 0:
            return "ok"
    amixer = _which("amixer")
    if amixer:
        a = "toggle" if tgt is None else ("mute" if tgt else "unmute")
        rc, out = _run([amixer, "set", "Master", a])
        return "ok" if rc == 0 else "[!!] amixer 失败：%s" % out
    return "[!!] 需要 pactl 或 amixer"
