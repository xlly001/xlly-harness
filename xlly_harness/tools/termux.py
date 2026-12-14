import subprocess
import shutil
from .registry import tool


def _need(cmd):
    return None if shutil.which(cmd) else "[错误] 请 pkg install termux-api"


@tool("termux_notify", "发通知。",
      {"title": {"type": "string"}, "content": {"type": "string"}}, ["title"])
def _notify(title, content=""):
    err = _need("termux-notification")
    if err:
        return err
    subprocess.run(["termux-notification", "--title", title,
                    "--content", content], check=False, timeout=8)
    return "已发送"


@tool("termux_tts", "朗读文本。", {"text": {"type": "string"}}, ["text"])
def _tts(text):
    err = _need("termux-tts-speak")
    if err:
        return err
    subprocess.run(["termux-tts-speak", text], check=False, timeout=8)
    return "已朗读"


@tool("termux_clipboard_get", "读取剪贴板。", {}, [])
def _clip_get():
    err = _need("termux-clipboard-get")
    if err:
        return err
    r = subprocess.run(["termux-clipboard-get"], capture_output=True, text=True, timeout=8)
    return r.stdout.strip() or "(剪贴板为空)"


@tool("termux_clipboard_set", "写入剪贴板。",
      {"text": {"type": "string"}}, ["text"])
def _clip_set(text):
    err = _need("termux-clipboard-set")
    if err:
        return err
    subprocess.run(["termux-clipboard-set", text], check=False, timeout=8)
    return "已写入"


@tool("termux_vibrate", "震动手机。",
      {"duration_ms": {"type": "integer"}}, [])
def _vibrate(duration_ms=500):
    err = _need("termux-vibrate")
    if err:
        return err
    subprocess.run(["termux-vibrate", "-d", str(duration_ms)], check=False, timeout=8)
    return f"震动 {duration_ms}ms"
