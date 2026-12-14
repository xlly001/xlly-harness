"""Android 输入模拟：按键、文字、点击、滑动、截屏、控件树。"""
import subprocess
import shutil
import os
from .registry import tool
from .. import config


KEYMAP = {
    "back": "KEYCODE_BACK", "home": "KEYCODE_HOME",
    "app_switch": "KEYCODE_APP_SWITCH", "recent": "KEYCODE_APP_SWITCH",
    "menu": "KEYCODE_MENU", "enter": "KEYCODE_ENTER",
    "delete": "KEYCODE_DEL", "esc": "KEYCODE_ESCAPE",
    "volume_up": "KEYCODE_VOLUME_UP",
    "volume_down": "KEYCODE_VOLUME_DOWN",
    "mute": "KEYCODE_VOLUME_MUTE",
    "power": "KEYCODE_POWER",
    "camera": "KEYCODE_CAMERA",
    "play": "KEYCODE_MEDIA_PLAY_PAUSE",
    "next": "KEYCODE_MEDIA_NEXT",
    "prev": "KEYCODE_MEDIA_PREVIOUS",
    "up": "KEYCODE_DPAD_UP", "down": "KEYCODE_DPAD_DOWN",
    "left": "KEYCODE_DPAD_LEFT", "right": "KEYCODE_DPAD_RIGHT",
    "ok": "KEYCODE_DPAD_CENTER",
}


def _sh(cmd, timeout=8):
    try:
        env = dict(os.environ)
        # Termux 的 PATH 不含 /system/bin，screencap/input/uiautomator 会找不到
        env["PATH"] = env.get("PATH", "") + ":/system/bin"
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, env=env)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return -1, str(e)


@tool("key_event",
      "模拟按键。key 可以是名称（back/home/app_switch/enter/"
      "volume_up/volume_down/power/up/down/left/right/ok）"
      "或数字 keycode（如 26=power）。",
      {"key": {"type": "string"}}, ["key"])
def _key_event(key):
    if not key:
        return "[错误] key 为空"
    k = str(key).strip().lower()
    if k in KEYMAP:
        code = KEYMAP[k]
    elif k.isdigit():
        code = k
    else:
        code = "KEYCODE_" + k.upper()
    rc, out = _sh(["input", "keyevent", str(code)], timeout=5)
    if rc == 0:
        return f"[ok] 已发送 {code}"
    return f"[失败] {out[:200]}"


@tool("input_text",
      "往当前焦点输入框打字。注意：中文可能不支持（Android input 命令限制），"
      "英文、数字、常见符号没问题。",
      {"text": {"type": "string"}}, ["text"])
def _input_text(text):
    if text is None:
        return "[错误] text 为空"
    # 空格转 %s，其他特殊字符用双引号
    safe = str(text).replace(" ", "%s")
    rc, out = _sh(["input", "text", safe], timeout=8)
    if rc == 0:
        return "[ok] 已输入"
    return f"[失败] {out[:200]}"


@tool("input_tap",
      "点击屏幕坐标。需要 Shizuku 或 root 权限，普通 Termux 可能失败。",
      {"x": {"type": "integer"}, "y": {"type": "integer"}}, ["x", "y"])
def _input_tap(x, y):
    rc, out = _sh(["input", "tap", str(int(x)), str(int(y))], timeout=5)
    if rc == 0:
        return f"[ok] 已点击 ({x},{y})"
    return f"[失败] {out[:200]}（可能需要 Shizuku）"


@tool("input_swipe",
      "滑动屏幕。x1,y1 起点，x2,y2 终点，duration_ms 时长（默认 300）。",
      {"x1": {"type": "integer"}, "y1": {"type": "integer"},
       "x2": {"type": "integer"}, "y2": {"type": "integer"},
       "duration_ms": {"type": "integer"}},
      ["x1", "y1", "x2", "y2"])
def _input_swipe(x1, y1, x2, y2, duration_ms=300):
    rc, out = _sh(["input", "swipe", str(int(x1)), str(int(y1)),
                   str(int(x2)), str(int(y2)), str(int(duration_ms))],
                  timeout=8)
    if rc == 0:
        return "[ok] 已滑动"
    return f"[失败] {out[:200]}"


@tool("screenshot",
      "截屏保存到指定路径。需要 Shizuku 或 root 权限。",
      {"path": {"type": "string"}}, ["path"])
def _screenshot(path):
    p = os.path.expanduser(path)
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    rc, out = _sh(["screencap", "-p", p], timeout=10)
    if rc == 0 and os.path.exists(p):
        sz = os.path.getsize(p)
        return f"[ok] 截屏到 {p}（{sz // 1024} KB）"
    detail = (out or "").strip()[:200] or "系统未返回任何信息（通常是权限不足）"
    return f"[失败] {detail}（需要 root 或 Shizuku 授权）"


@tool("ui_dump",
      "读取当前界面的控件树（uiautomator dump）。返回 XML 内容。"
      "需要 Shizuku 或 root。用于理解界面上有哪些按钮/输入框。",
      {}, [])
def _ui_dump():
    import uuid
    tmp = os.path.join(config.ROOT_DIR, f"ui_{uuid.uuid4().hex[:6]}.xml")
    rc, out = _sh(["uiautomator", "dump", tmp], timeout=12)
    if rc != 0 or not os.path.exists(tmp):
        return f"[失败] {out[:200]}（可能需要 Shizuku）"
    try:
        with open(tmp, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        os.remove(tmp)
        if len(content) > 6000:
            return content[:6000] + f"\n...（共 {len(content)} 字符）"
        return content
    except Exception as e:
        return f"[错误] {e}"
