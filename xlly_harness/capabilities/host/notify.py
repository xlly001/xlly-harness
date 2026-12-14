"""桌面通知与语音朗读（Windows / Linux / macOS，Android 降级）。

[2026-10-02 新增] 桌面端「弹一条通知」「念一段话」这类零依赖能力。

  send(title, text)   弹系统通知
    Windows  PowerShell + Windows.UI.Notifications（Toast）
    Linux    notify-send
    macOS    osascript display notification
    Android  termux-notification（Termux:API）

  speak(text)         系统语音朗读
    Windows  PowerShell + System.Speech
    Linux    espeak-ng / espeak / spd-say
    macOS    say
    Android  termux-tts-speak

任何一步失败都返回可读的错误串，不抛异常。
"""
from __future__ import annotations

import shutil
import subprocess

from . import probe

TIMEOUT = 20


def _run(cmd, timeout=TIMEOUT):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, errors="replace")
        return p.returncode, ((p.stdout or "") + (p.stderr or "")).strip()
    except FileNotFoundError:
        return 127, "命令不存在：%s" % cmd[0]
    except Exception as e:
        return 1, "%s: %s" % (type(e).__name__, e)


def _ps(script, timeout=TIMEOUT):
    ps = probe.has_powershell()
    if not ps:
        return 127, "没有 PowerShell"
    return _run([ps, "-NoProfile", "-NonInteractive", "-Command", script], timeout)


def _which(*names):
    for n in names:
        p = shutil.which(n)
        if p:
            return p
    return ""


# ---------------------------------------------------------------- 通知

def _ps_quote(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def send(title: str, text: str = "") -> str:
    """弹一条桌面通知。返回 ok/错误说明。"""
    title = "" if title is None else str(title)
    text = "" if text is None else str(text)
    oid = probe.osid()

    if oid == probe.WIN:
        _ = (
            "<toast><visual><binding template=\"ToastGeneric\">"
            "<text>%s</text><text>%s</text>"
            "</binding></visual></toast>" % (_esc(title), _esc(text))
        )
        script = (
            "[Windows.UI.Notifications.ToastNotificationManager,"
            " Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
            "$t=[Windows.UI.Notifications.ToastNotificationManager]"
            "::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]"
            "::ToastText02);"
            "$x=$t.GetElementsByTagName('text');"
            "$x.Item(0).AppendChild($t.CreateTextNode(%s)) > $null;"
            "$x.Item(1).AppendChild($t.CreateTextNode(%s)) > $null;"
            "$n=[Windows.UI.Notifications.ToastNotification]::new($t);"
            "[Windows.UI.Notifications.ToastNotificationManager]"
            "::CreateToastNotifier('xlly').Show($n);"
            "Write-Output 'ok'" % (_ps_quote(title), _ps_quote(text))
        )
        rc, out = _ps(script)
        return "ok" if rc == 0 else "[!!] Windows Toast 失败：%s" % out

    if oid == probe.MACOS:
        h = _which("terminal-notifier")
        if h:
            rc, out = _run([h, "-title", title, "-message", text])
        else:
            sc = 'display notification %s with title %s' % (
                _as_quote(text), _as_quote(title))
            rc, out = _run(["osascript", "-e", sc])
        return "ok" if rc == 0 else "[!!] macOS 通知失败：%s" % out

    if oid == probe.ANDROID:
        h = _which("termux-notification")
        if not h:
            return "[!!] Android 需要安装 Termux:API（pkg install termux-api）"
        rc, out = _run([h, "--title", title, "--content", text])
        return "ok" if rc == 0 else "[!!] termux-notification 失败：%s" % out

    # Linux 及兜底
    h = _which("notify-send", "notify-send.py")
    if not h:
        return "[!!] 需要 notify-send（Debian: sudo apt install libnotify-bin）"
    rc, out = _run([h, title, text])
    return "ok" if rc == 0 else "[!!] notify-send 失败：%s" % out


def _esc(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _as_quote(s: str) -> str:
    return '"' + str(s).replace('"', '\\"') + '"'


# ---------------------------------------------------------------- 朗读

def speak(text: str) -> str:
    """用系统语音朗读文本。返回 ok/错误说明。"""
    text = "" if text is None else str(text)
    if not text.strip():
        return "[!!] 朗读内容为空"
    oid = probe.osid()

    if oid == probe.WIN:
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$s.Speak(%s);Write-Output 'ok'" % _ps_quote(text)
        )
        rc, out = _ps(script, timeout=60)
        return "ok" if rc == 0 else "[!!] Windows 朗读失败：%s" % out

    if oid == probe.MACOS:
        rc, out = _run(["say", text], timeout=120)
        return "ok" if rc == 0 else "[!!] say 失败：%s" % out

    if oid == probe.ANDROID:
        h = _which("termux-tts-speak")
        if not h:
            return "[!!] Android 需要安装 Termux:API（pkg install termux-api）"
        rc, out = _run([h, text], timeout=120)
        return "ok" if rc == 0 else "[!!] termux-tts-speak 失败：%s" % out

    # Linux
    h = _which("espeak-ng", "espeak", "spd-say", "pico2wave")
    if not h:
        return "[!!] 需要 espeak-ng（sudo apt install espeak-ng）或 spd-say"
    if h.endswith("pico2wave"):
        return "[!!] 仅找到 pico2wave，它能合成但不能直接播放，请装 espeak-ng"
    rc, out = _run([h, text], timeout=120)
    return "ok" if rc == 0 else "[!!] %s 失败：%s" % (h, out)
