"""中文输入桥：绕开 Android `input text` 不支持非 ASCII 的限制。

[2026-10-10 新增] 背景：`input text` 只能送 ASCII，中文直接丢。手机上 agent
想填个中文搜索框、发条中文消息，一直做不到 —— 这是手机端最日常的一个硬伤。

两条绕行路径（都不引新依赖）：
  1. 剪贴板 + KEYCODE_PASTE(279)：零安装，立刻能用（默认走这条）
  2. ADBKeyboard 广播：需自行装 ADBKeyboard.apk，更稳、不依赖粘贴菜单

本模块只做编排，不做系统改造。
"""
import shutil
import subprocess
import time

from .registry import tool

PASTE_KEYCODE = 279          # KEYCODE_PASTE
ADB_IME_PKG = "com.android.adbkeyboard"
CLIP_SET = "termux-clipboard-set"


def _sh(cmd, data=None, timeout=8):
    """跑一条外部命令。补 /system/bin 到 PATH，否则 input 找不到。"""
    try:
        import os
        env = dict(os.environ)
        env["PATH"] = env.get("PATH", "") + ":/system/bin"
        r = subprocess.run(cmd, input=data, capture_output=True, text=True,
                           timeout=timeout, env=env)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return -1, str(e)


def _is_ascii(s):
    """整串都是 ASCII 吗。空串当 ASCII 处理。"""
    try:
        str(s).encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _clipboard_set(text):
    """把文本塞进剪贴板。走 termux-clipboard-set 的 stdin，避免引号炸掉。"""
    exe = shutil.which(CLIP_SET) or shutil.which(CLIP_SET, path="/system/bin")
    if not exe:
        return False, ("找不到 %s —— 需要安装 Termux:API 应用并授予权限"
                       % CLIP_SET)
    rc, out = _sh([exe], data=str(text), timeout=8)
    if rc != 0:
        return False, "剪贴板写入失败：%s" % str(out)[:120]
    return True, ""


def _paste():
    """给焦点输入框发一次粘贴。"""
    rc, out = _sh(["input", "keyevent", str(PASTE_KEYCODE)], timeout=5)
    if rc != 0:
        return False, "粘贴键发送失败：%s（可能需要 Shizuku）" % str(out)[:120]
    return True, ""


def _adb_keyboard(text):
    """走 ADBKeyboard 广播输入（需装 ADBKeyboard.apk）。"""
    rc, out = _sh(["am", "broadcast", "-a", "ADB_INPUT_TEXT",
                   "--es", "msg", str(text)], timeout=8)
    if rc != 0:
        return False, ("广播失败：%s\n提示：需要安装 ADBKeyboard.apk 并在系统里"
                       "切到该输入法" % str(out)[:120])
    return True, ""


def _type_ascii(text):
    """ASCII 走原生 input，最省事、不受输入法影响。"""
    safe = str(text).replace(" ", "%s")
    rc, out = _sh(["input", "text", safe], timeout=8)
    if rc != 0:
        return False, "input text 失败：%s" % str(out)[:120]
    return True, ""


@tool("type_text",
      "往当前焦点输入框输入文字，支持中文。method: auto（默认，自动挑）/ "
      "input（强制原生）/ paste（剪贴板+粘贴）/ adb（ADBKeyboard 广播）。"
      "中文走剪贴板+粘贴，英文数字走原生输入。",
      {"text": {"type": "string"}, "method": {"type": "string"}}, ["text"])
def type_text(text, method="auto"):
    if text is None or str(text) == "":
        return "[错误] text 为空"
    text = str(text)
    method = (method or "auto").strip().lower()

    if method == "auto":
        method = "input" if _is_ascii(text) else "paste"

    if method == "input":
        ok, msg = _type_ascii(text)
        if ok:
            return "[ok] 已输入 %d 字符（原生通道）" % len(text)
        # 原生失败再退回粘贴，别让调用方自己重试
        if not _is_ascii(text):
            return "[失败] %s" % msg
        ok2, msg2 = _clipboard_set(text)
        if not ok2:
            return "[失败] %s；剪贴板回退也不行：%s" % (msg, msg2)
        _paste()
        return "[ok] 原生通道失败，已改用剪贴板粘贴 %d 字符" % len(text)

    if method == "adb":
        ok, msg = _adb_keyboard(text)
        return ("[ok] 已通过 ADBKeyboard 输入 %d 字符" % len(text)) if ok \
            else "[失败] %s" % msg

    if method == "paste":
        ok, msg = _clipboard_set(text)
        if not ok:
            # 剪贴板不行时，ASCII 还能退原生
            if _is_ascii(text):
                ok2, msg2 = _type_ascii(text)
                if ok2:
                    return "[ok] 剪贴板不可用，已改用原生输入 %d 字符" % len(text)
                return "[失败] %s；原生回退也失败：%s" % (msg, msg2)
            return "[失败] %s" % msg
        time.sleep(0.2)          # 等剪贴板服务落盘，太快会粘到旧内容
        ok2, msg2 = _paste()
        if not ok2:
            return ("[!!] 文本已放进剪贴板，但粘贴键没发出去：%s\n"
                    "  主人可以手动长按输入框选粘贴。" % msg2)
        return "[ok] 已输入 %d 字符（剪贴板+粘贴）" % len(text)

    return "[错误] 未知 method：%s（可用 auto/input/paste/adb）" % method


@tool("input_status",
      "检查中文输入桥的两条通道是否就绪：剪贴板命令、input 命令、"
      "ADBKeyboard 输入法。无参数。",
      {}, [])
def input_status():
    out = ["=== 中文输入桥自检 ==="]

    clip = shutil.which(CLIP_SET)
    out.append("%s 剪贴板通道（%s）%s"
               % ("[ok]" if clip else "[!!]", CLIP_SET,
                  clip or "未找到，需装 Termux:API"))

    import os
    inp = shutil.which("input", path=(os.environ.get("PATH") or "")
                       + ":/system/bin:/system/xbin")
    out.append("%s 原生通道（input text）%s" % ("[ok]" if inp else "[!!]",
                                               inp or "未找到"))

    rc, sot = _sh(["getprop", "ro.build.version.sdk"], timeout=5)
    if rc == 0 and sot.strip():
        out.append("  系统 SDK：%s" % sot.strip())

    rc, ime = _sh(["pm", "list", "packages", ADB_IME_PKG], timeout=6)
    has_adb_ime = rc == 0 and ADB_IME_PKG in (ime or "")
    out.append("%s ADBKeyboard（%s）%s"
               % ("[ok]" if has_adb_ime else "[..]", ADB_IME_PKG,
                  "已安装" if has_adb_ime else "未安装（可选，装了中文更稳）"))

    out.append("")
    out.append("建议：中文用 type_text(text)；剪贴板通道就绪即可用，"
               "ADBKeyboard 只是备选。")
    return "\n".join(out)
