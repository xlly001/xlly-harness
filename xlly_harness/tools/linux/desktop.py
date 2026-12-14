# -*- coding: utf-8 -*-
"""Linux 桌面操作（X11 / Wayland 双路，自动选）。

[2026-10-03 新增 · P2] 对标 Windows 的 win_* 那一批。

设计原则（因为 Linux 桌面环境碎片化）：
    1. **先探测再动手**：lin_detect 报告当前是 X11 还是 Wayland、
       哪些外部命令可用。所有工具动手前都先自检，缺什么直接说清楚，
       不硬跑一个必然失败的命令。
    2. **两套实现自动切**：X11 走 xdotool / wmctrl / scrot，
       Wayland 走 ydotool / grim / wl-copy。看 XDG_SESSION_TYPE 决定。
    3. **不抛异常**：外部命令缺失、没有 DISPLAY、DBus 没开，
       一律转成可读的中文提示，附带「怎么装」。

[!!] 本机是 Windows，这一批**只做了静态检查，没有真机验证**。
     第一次在 Linux 上用时，请先跑 lin_detect 看能力表。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

from ..registry import tool
from ...quiet import note as _qnote

# ── 基础设施 ──────────────────────────────────────────────────


def _is_linux():
    return sys.platform.startswith("linux")


def _need(cmd, hint=""):
    """检查外部命令在不在。返回 (路径, 错误文本)。

    [2026-10-03 修] 先看平台：在 Windows 上调 lin_notify，原来会报
    「缺少命令 notify-send」，让人以为装一下就行 —— 其实是平台不对。
    """
    if not _is_linux():
        return None, "[错误] 这是 Linux 专用工具，当前系统是 %s" % sys.platform
    p = shutil.which(cmd)
    if p:
        return p, ""
    tip = hint or ("装它：Debian/Ubuntu 用 apt install %s，"
                   "Arch 用 pacman -S %s，Fedora 用 dnf install %s"
                   % (cmd, cmd, cmd))
    return None, "[错误] 缺少命令 %s。%s" % (cmd, tip)


def _run(args, timeout=20, env=None):
    """跑外部命令，返回 (rc, 文本)。任何异常都转成可读文本。"""
    if not _is_linux():
        return 1, "[错误] 这是 Linux 专用工具，当前系统是 %s" % sys.platform
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout,
                           shell=False, env=env)
        out = (r.stdout or b"") + (r.stderr or b"")
        try:
            text = out.decode("utf-8")
        except UnicodeDecodeError:
            text = out.decode("utf-8", "ignore")
        return r.returncode, text.strip()
    except FileNotFoundError:
        return 127, "[错误] 命令不存在：%s" % args[0]
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _session_type():
    """返回 'x11' / 'wayland' / 'unknown'。"""
    st = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    if st in ("x11", "wayland"):
        return st
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def _desktop_env():
    d = (os.environ.get("XDG_CURRENT_DESKTOP")
         or os.environ.get("DESKTOP_SESSION") or "").strip()
    return d or "(未知)"


# X11 与 Wayland 各自需要的命令
_X11_TOOLS = {
    "xdotool": "鼠标键盘与窗口（X11 主力）",
    "wmctrl": "窗口管理",
    "scrot": "截图",
    "import": "截图（ImageMagick）",
    "xclip": "剪贴板",
    "xsel": "剪贴板（备选）",
    "xdpyinfo": "显示信息",
}
_WAYLAND_TOOLS = {
    "ydotool": "鼠标键盘（Wayland 主力，需要 ydotoold 常驻）",
    "grim": "截图",
    "slurp": "选区（配合 grim）",
    "wl-copy": "剪贴板（写）",
    "wl-paste": "剪贴板（读）",
}
_COMMON_TOOLS = {
    "notify-send": "桌面通知",
    "xdg-open": "用默认程序打开",
    "pactl": "音量（PulseAudio / PipeWire）",
    "amixer": "音量（ALSA 备选）",
    "dbus-send": "D-Bus 调用",
    "gdbus": "D-Bus 调用（备选）",
    "loginctl": "会话与锁屏",
    "gnome-screenshot": "截图（GNOME）",
    "flameshot": "截图（带标注）",
}


@tool("lin_detect",
      "探测 Linux 桌面环境：X11 还是 Wayland、哪个桌面、哪些外部命令可用、"
      "缺什么怎么装。在 Linux 上动桌面之前先跑它",
      {}, [])
def lin_detect():
    if not _is_linux():
        return "[错误] 这是 Linux 专用工具，当前系统是 %s" % sys.platform
    st = _session_type()
    lines = ["[ok] Linux 桌面环境探测",
             "  会话类型 : %s" % st,
             "  桌面环境 : %s" % _desktop_env(),
             "  DISPLAY  : %s" % (os.environ.get("DISPLAY") or "(未设)"),
             "  WAYLAND  : %s" % (os.environ.get("WAYLAND_DISPLAY") or "(未设)"),
             "  发行版   : %s" % _distro()]

    lines.append("")
    lines.append("  主路（%s）能用的：" %
                 ("X11" if st == "x11" else
                  "Wayland" if st == "wayland" else "未知会话"))
    main = _X11_TOOLS if st == "x11" else (
        _WAYLAND_TOOLS if st == "wayland" else {})
    if not main:
        lines.append("    (会话类型认不出来，X11/Wayland 都没法确定)")
    for c, why in main.items():
        p = shutil.which(c)
        lines.append("    %s %-14s %s%s" % ("[ok]" if p else "[--]", c, why,
                                            "" if p else "  <- 没装"))
    lines.append("")
    lines.append("  通用工具：")
    for c, why in _COMMON_TOOLS.items():
        p = shutil.which(c)
        lines.append("    %s %-18s %s" % ("[ok]" if p else "[--]", c, why))
    if st == "wayland":
        lines.append("")
        lines.append("  [*] Wayland 下注意：出于安全设计，普通程序不能直接"
                     "模拟全局键鼠。")
        lines.append("     要么用 ydotool（需 ydotoold 服务），"
                     "要么在 XWayland 会话里用 xdotool。")
    return "\n".join(lines)


def _distro():
    try:
        with open("/etc/os-release", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
    except Exception as _e:
        _qnote(_e, "tools/linux/desktop.py:167")
    return "(读不到 /etc/os-release)"


# ── 鼠标 / 键盘 ───────────────────────────────────────────────


@tool("lin_mouse",
      "Linux 鼠标操作。action=pos 看位置 / move 移动（x,y）/ click 点击"
      "（button 可 left/middle/right）/ double 双击 / scroll 滚轮（amount 正上"
      "负下）/ drag 拖拽（x,y 到 x2,y2）。X11 走 xdotool，Wayland 走 ydotool",
      {"action": {"type": "string"}, "x": {"type": "integer"},
       "y": {"type": "integer"}, "x2": {"type": "integer"},
       "y2": {"type": "integer"}, "button": {"type": "string"},
       "amount": {"type": "integer"}, "double": {"type": "boolean"}},
      ["action"])
def lin_mouse(action, x=None, y=None, x2=None, y2=None, button="left",
              amount=0, double=False):
    a = str(action or "").lower()
    st = _session_type()
    if st == "wayland":
        exe, err = _need("ydotool", "装它：apt install ydotool，"
                                    "并确保 ydotoold 服务在跑（Wayland 需要）")
        if err:
            return err
        if a == "pos":
            return "[!!] ydotool 不提供「查鼠标位置」，Wayland 下受限"
        if a == "move":
            return _run([exe, "mousemove", "--absolute", "-x", str(x), "-y", str(y)])
        if a in ("click", "double"):
            btn = {"left": "0", "middle": "1", "right": "2"}.get(
                str(button).lower(), "0")
            n = 2 if (double or a == "double") else 1
            rc, out = _run([exe, "click", "--repeat", str(n), btn])
            return "[ok] 已%s" % ("双击" if n == 2 else "单击") if rc == 0 else out
        return "[!!] Wayland 下 ydotool 只支持 move/click，滚轮和拖拽暂不支持"

    exe, err = _need("xdotool", "装它：apt install xdotool")
    if err:
        return err
    if a == "pos":
        rc, out = _run([exe, "getmouselocation", "--shell"])
        return "[ok] " + out.replace("\n", " ") if rc == 0 else out
    if a == "move":
        if x is None or y is None:
            return "[错误] move 要传 x 和 y"
        rc, out = _run([exe, "mousemove", str(int(x)), str(int(y))])
        return "[ok] 已移到 (%s, %s)" % (x, y) if rc == 0 else out
    if a in ("click", "double"):
        btn = {"left": "1", "middle": "2", "right": "3"}.get(
            str(button).lower(), "1")
        args = [exe, "click"]
        if double or a == "double":
            args += ["--repeat", "2"]
        args.append(btn)
        rc, out = _run(args)
        return "[ok] 已%s（%s 键）" % (
            "双击" if (double or a == "double") else "单击", button) if rc == 0 else out
    if a == "scroll":
        n = int(amount or 0)
        btn = "4" if n > 0 else "5"
        rc, out = _run([exe, "click", "--repeat", str(max(1, abs(n))), btn])
        return "[ok] 已滚动 %d 格" % n if rc == 0 else out
    if a == "drag":
        steps = [exe, "mousemove", str(int(x)), str(int(y)),
                 "mousedown", "1", "mousemove", str(int(x2)), str(int(y2)),
                 "mouseup", "1"]
        rc, out = _run(steps)
        return "[ok] 已从 (%s,%s) 拖到 (%s,%s)" % (x, y, x2, y2) if rc == 0 else out
    return "[错误] 未知 action：%s" % a


@tool("lin_keyboard",
      "Linux 键盘操作。action=type 打一段字（text）/ key 按键（keys，如 "
      "ctrl+c、Return、alt+F4）/ keydown / keyup。X11 走 xdotool",
      {"action": {"type": "string"}, "text": {"type": "string"},
       "keys": {"type": "string"}},
      ["action"])
def lin_keyboard(action, text="", keys=""):
    a = str(action or "").lower()
    st = _session_type()
    if st == "wayland":
        exe, err = _need("ydotool", "装它：apt install ydotool + ydotoold 服务")
        if err:
            return err
        if a == "type":
            return _run([exe, "type", str(text)])[1] or "[ok] 已输入"
        if a in ("key", "keydown", "keyup"):
            return ("[错误] ydotool 的按键码要查 keymap，Wayland 下建议改用 "
                    "wtype 或直接在 XWayland 应用里操作")
        return "[错误] 未知 action：%s" % a

    exe, err = _need("xdotool", "装它：apt install xdotool")
    if err:
        return err
    if a == "type":
        if not text:
            return "[错误] type 要传 text"
        rc, out = _run([exe, "type", "--clearmodifiers", "--delay", "12",
                        str(text)], timeout=60)
        return "[ok] 已输入 %d 字" % len(str(text)) if rc == 0 else out
    if a in ("key", "keydown", "keyup"):
        if not keys:
            return "[错误] key 要传 keys"
        sub = {"key": "key", "keydown": "keydown", "keyup": "keyup"}[a]
        rc, out = _run([exe, sub, "--clearmodifiers", str(keys)])
        return "[ok] 已发送 %s" % keys if rc == 0 else out
    return "[错误] 未知 action：%s" % a


# ── 截图 / 窗口 ───────────────────────────────────────────────


@tool("lin_screen",
      "Linux 截图存成 PNG。path 是保存路径；region='x,y,w,h' 只截一块。"
      "自动挑引擎：Wayland 用 grim，X11 依次试 scrot / import / gnome-screenshot",
      {"path": {"type": "string"}, "region": {"type": "string"},
       "window": {"type": "string"}},
      ["path"])
def lin_screen(path, region="", window=""):
    p = os.path.abspath(os.path.expanduser(str(path or "shot.png")))
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    st = _session_type()
    box = None
    if region and str(region) not in ("", "full"):
        try:
            x, y, w, h = [int(v) for v in str(region).split(",")]
            box = (x, y, w, h)
        except Exception:
            return "[错误] region 格式应为 x,y,w,h"

    if st == "wayland":
        exe, err = _need("grim", "装它：apt install grim（选区再加 slurp）")
        if err:
            return err
        args = [exe]
        if box:
            args += ["-g", "%d,%d %dx%d" % (box[0], box[1], box[2], box[3])]
        args.append(p)
        rc, out = _run(args, timeout=30)
        if rc != 0:
            return "[错误] grim 失败：%s" % out
        return "[ok] 已截图（grim）：%s（%.1f KB）" % (
            p, os.path.getsize(p) / 1024.0)

    # X11：依次试
    if shutil.which("scrot"):
        args = ["scrot"]
        if box:
            args += ["-a", "%d,%d,%d,%d" % box]
        args.append(p)
        rc, out = _run(args, timeout=30)
        if rc == 0 and os.path.exists(p):
            return "[ok] 已截图（scrot）：%s（%.1f KB）" % (
                p, os.path.getsize(p) / 1024.0)
    if shutil.which("import"):
        src = ("-window", "root", "-crop", "%dx%d+%d+%d" % (
            box[2], box[3], box[0], box[1])) if box else ("-window", "root")
        rc, out = _run(["import"] + list(src) + [p], timeout=30)
        if rc == 0 and os.path.exists(p):
            return "[ok] 已截图（ImageMagick import）：%s（%.1f KB）" % (
                p, os.path.getsize(p) / 1024.0)
    if shutil.which("gnome-screenshot"):
        args = ["gnome-screenshot", "-f", p]
        if box:
            args += ["-a"]
        rc, out = _run(args, timeout=30)
        if rc == 0 and os.path.exists(p):
            return "[ok] 已截图（gnome-screenshot）：%s（%.1f KB）" % (
                p, os.path.getsize(p) / 1024.0)
    return ("[错误] X11 下没有可用的截图工具。\n"
            "  装一个：apt install scrot  （或 imagemagick / gnome-screenshot）")


@tool("lin_window",
      "Linux 窗口管理。action=list 列出 / activate 激活（title 关键词）/ "
      "close 关闭 / move 移动（x,y）/ resize（w,h）/ minimize。"
      "X11 走 wmctrl + xdotool",
      {"action": {"type": "string"}, "title": {"type": "string"},
       "x": {"type": "integer"}, "y": {"type": "integer"},
       "w": {"type": "integer"}, "h": {"type": "integer"}},
      ["action"])
def lin_window(action, title="", x=None, y=None, w=None, h=None):
    a = str(action or "").lower()
    if a == "list":
        exe, err = _need("wmctrl", "装它：apt install wmctrl")
        if err:
            return err
        rc, out = _run([exe, "-l"], timeout=15)
        if rc != 0:
            return "[错误] wmctrl -l 失败：%s" % out
        rows = out.splitlines()
        if not rows:
            return "[ok] 没有可见窗口"
        lines = ["[ok] 共 %d 个窗口：" % len(rows)]
        for r in rows[:40]:
            c = r.split(None, 3)
            if len(c) >= 4:
                lines.append("  %s  %s" % (c[0], c[3]))
            else:
                lines.append("  " + r)
        return "\n".join(lines)

    exe, err = _need("wmctrl", "装它：apt install wmctrl")
    if err:
        return err
    if a in ("activate", "switch", "focus"):
        if not title:
            return "[错误] activate 要传 title（关键词就行）"
        rc, out = _run([exe, "-a", str(title)], timeout=15)
        return "[ok] 已激活含「%s」的窗口" % title if rc == 0 else \
            "[!!] 没找到含「%s」的窗口" % title
    if a == "close":
        if not title:
            return "[错误] close 要传 title"
        rc, out = _run([exe, "-c", str(title)], timeout=15)
        return "[ok] 已关闭含「%s」的窗口" % title if rc == 0 else out
    if a == "move":
        if None in (x, y):
            return "[错误] move 要传 x 和 y"
        rc, out = _run([exe, "-r", str(title), "-e",
                        "0,%d,%d,-1,-1" % (int(x), int(y))], timeout=15)
        return "[ok] 已移动窗口" if rc == 0 else out
    if a == "resize":
        if None in (w, h):
            return "[错误] resize 要传 w 和 h"
        rc, out = _run([exe, "-r", str(title), "-e",
                        "0,-1,-1,%d,%d" % (int(w), int(h))], timeout=15)
        return "[ok] 已调整窗口大小" if rc == 0 else out
    if a == "minimize":
        xd, err2 = _need("xdotool", "装它：apt install xdotool")
        if err2:
            return err2
        rc, out = _run([xd, "search", "--name", str(title), "windowminimize"],
                       timeout=15)
        return "[ok] 已最小化" if rc == 0 else out
    return "[错误] 未知 action：%s（可用 list/activate/close/move/resize/minimize）" % a


# ── 通知 / 应用 / 剪贴板 ──────────────────────────────────────


@tool("lin_notify",
      "发 Linux 桌面通知（右上角气泡）。title 标题、body 正文、"
      "urgency 可 low/normal/critical。底层 notify-send",
      {"title": {"type": "string"}, "body": {"type": "string"},
       "urgency": {"type": "string"}, "timeout_ms": {"type": "integer"}},
      ["title"])
def lin_notify(title, body="", urgency="normal", timeout_ms=6000):
    exe, err = _need("notify-send",
                     "装它：apt install libnotify-bin")
    if err:
        return err
    args = [exe, "-u", str(urgency or "normal")]
    if timeout_ms:
        args += ["-t", str(int(timeout_ms))]
    args += [str(title), str(body or "")]
    rc, out = _run(args, timeout=15)
    return "[ok] 已发通知：%s" % title if rc == 0 else "[错误] 发送失败：%s" % out


@tool("lin_app",
      "Linux 应用操作。action=launch 启动（name 传命令或 .desktop 名）/ "
      "list 列出已安装的图形应用（扫 /usr/share/applications）",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "args": {"type": "string"}, "limit": {"type": "integer"}},
      ["action"])
def lin_app(action, name="", args="", limit=40):
    a = str(action or "").lower()
    if a == "launch":
        if not name:
            return "[错误] launch 要传 name"
        cmd = str(name).split()
        if args:
            cmd += str(args).split()
        if shutil.which(cmd[0]):
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,
                                 start_new_session=True)
                return "[ok] 已启动：%s" % " ".join(cmd)
            except Exception as e:
                return "[错误] 启动失败：%s: %s" % (type(e).__name__, e)
        # 试试 xdg-open（可能是 .desktop 或 URL）
        xo, err = _need("xdg-open", "装它：apt install xdg-utils")
        if err:
            return "[错误] 找不到命令 %s，也没有 xdg-open" % cmd[0]
        rc, out = _run([xo, str(name)], timeout=15)
        return "[ok] 已交给 xdg-open 打开：%s" % name if rc == 0 else out

    if a == "list":
        dirs = [os.path.expanduser("~/.local/share/applications"),
                "/usr/share/applications",
                "/var/lib/flatpak/exports/share/applications"]
        rows = []
        for d in dirs:
            if not os.path.isdir(d):
                continue
            try:
                for f in sorted(os.listdir(d)):
                    if f.endswith(".desktop"):
                        rows.append((f[:-8], d))
            except Exception:
                continue
        if not rows:
            return "[ok] 没扫到 .desktop 条目"
        see = set()
        out = ["[ok] 找到 %d 个桌面条目（前 %d 个）："
               % (len(rows), min(int(limit or 40), len(rows)))]
        for name_, d in rows[:int(limit or 40)]:
            if name_ in see:
                continue
            see.add(name_)
            out.append("  " + name_)
        return "\n".join(out)
    return "[错误] 未知 action：%s（可用 launch/list）" % a


@tool("lin_clip",
      "Linux 剪贴板。action=get 读 / set 写（text）。"
      "X11 用 xclip / xsel，Wayland 用 wl-copy / wl-paste",
      {"action": {"type": "string"}, "text": {"type": "string"}},
      ["action"])
def lin_clip(action, text=""):
    a = str(action or "").lower()
    st = _session_type()
    if st == "wayland":
        if a == "get":
            exe, err = _need("wl-paste", "装它：apt install wl-clipboard")
            if err:
                return err
            rc, out = _run([exe, "-n"], timeout=10)
            return "[ok] 剪贴板内容：\n%s" % out if rc == 0 else out
        if a == "set":
            exe, err = _need("wl-copy", "装它：apt install wl-clipboard")
            if err:
                return err
            try:
                p = subprocess.run([exe], input=str(text).encode("utf-8"),
                                   timeout=10)
                return "[ok] 已写入剪贴板（%d 字）" % len(str(text)) \
                    if p.returncode == 0 else "[错误] wl-copy 失败"
            except Exception as e:
                return "[错误] 写入失败：%s" % e
        return "[错误] 未知 action：%s" % a

    if a == "get":
        for c in ("xclip", "xsel"):
            exe = shutil.which(c)
            if not exe:
                continue
            args = [exe, "-selection", "clipboard", "-o"] if c == "xclip" \
                else [exe, "-b", "-o"]
            rc, out = _run(args, timeout=10)
            return "[ok] 剪贴板内容：\n%s" % out if rc == 0 else out
        return "[错误] 需要 xclip 或 xsel（apt install xclip）"
    if a == "set":
        for c in ("xclip", "xsel"):
            exe = shutil.which(c)
            if not exe:
                continue
            args = [exe, "-selection", "clipboard"] if c == "xclip" \
                else [exe, "-b", "-i"]
            try:
                p = subprocess.run(args, input=str(text).encode("utf-8"),
                                   timeout=10)
                return "[ok] 已写入剪贴板（%d 字）" % len(str(text)) \
                    if p.returncode == 0 else "[错误] 写入失败"
            except Exception as e:
                return "[错误] 写入失败：%s" % e
        return "[错误] 需要 xclip 或 xsel"
    return "[错误] 未知 action：%s" % a


# ── 音量 / D-Bus / 锁屏 ───────────────────────────────────────


@tool("lin_volume",
      "Linux 音量控制。action=get 读当前音量 / set 设成百分比（value 0-100）/ "
      "mute 静音切换 / up / down（step 步长，默认 5）。"
      "优先 pactl（PulseAudio/PipeWire），退回 amixer（ALSA）",
      {"action": {"type": "string"}, "value": {"type": "integer"},
       "step": {"type": "integer"}},
      ["action"])
def lin_volume(action, value=50, step=5):
    a = str(action or "").lower()
    if a == "get":
        if shutil.which("pactl"):
            rc, out = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"],
                           timeout=10)
            if rc == 0:
                import re as _re
                m = _re.search(r"(\d+)%", out)
                mute = _run(["pactl", "get-sink-mute", "@DEFAULT_SINK@"])[1]
                return "[ok] 音量 %s%%%s" % (
                    m.group(1) if m else "?",
                    "（已静音）" if "yes" in mute else "")
        if shutil.which("amixer"):
            rc, out = _run(["amixer", "get", "Master"], timeout=10)
            if rc == 0:
                import re as _re
                m = _re.search(r"\[(\d+)%\]", out)
                return "[ok] 音量 %s%%（amixer）" % (m.group(1) if m else "?")
        return "[错误] 没有 pactl 也没有 amixer，读不了音量"
    if shutil.which("pactl"):
        if a == "set":
            rc, out = _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@",
                            "%d%%" % max(0, min(150, int(value or 0)))])
            return "[ok] 音量已设成 %d%%" % value if rc == 0 else out
        if a == "mute":
            rc, out = _run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"])
            return "[ok] 已切换静音" if rc == 0 else out
        if a in ("up", "down"):
            sgn = "+" if a == "up" else "-"
            rc, out = _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@",
                            "%s%d%%" % (sgn, abs(int(step or 5)))])
            return "[ok] 音量已%s %d%%" % ("提高" if a == "up" else "降低",
                                          abs(int(step or 5))) if rc == 0 else out
    if shutil.which("amixer"):
        if a == "set":
            rc, out = _run(["amixer", "set", "Master", "%d%%" % int(value or 0)])
            return "[ok] 音量已设成 %d%%（amixer）" % value if rc == 0 else out
        if a == "mute":
            rc, out = _run(["amixer", "set", "Master", "toggle"])
            return "[ok] 已切换静音" if rc == 0 else out
    return "[错误] 未知 action 或没有可用的音量后端：%s" % a


@tool("lin_dbus",
      "调一次 D-Bus 方法。service 如 org.freedesktop.Notifications、"
      "path 对象路径、iface 接口、method 方法名、args 参数（逗号分隔字符串）。"
      "桌面集成的高级入口，能用它触发系统的各种功能",
      {"service": {"type": "string"}, "path": {"type": "string"},
       "iface": {"type": "string"}, "method": {"type": "string"},
       "args": {"type": "string"}},
      ["service", "path", "iface", "method"])
def lin_dbus(service, path, iface, method, args=""):
    argv = []
    for a in [x.strip() for x in str(args).split(",") if x.strip()]:
        if a.startswith(("int32:", "uint32:", "string:", "boolean:", "double:")):
            argv.append(a)
        elif a.isdigit():
            argv.append("int32:" + a)
        else:
            argv.append("string:" + a)
    if shutil.which("gdbus"):
        cmd = ["gdbus", "call", "--session", "-d", str(service),
               "-o", str(path), "-m", str(iface) + "." + str(method)]
        if argv:
            cmd += ["--", ",".join(argv)]
        rc, out = _run(cmd, timeout=20)
        return "[ok] D-Bus 返回：\n%s" % out if rc == 0 else \
            "[错误] gdbus 调用失败：%s" % out
    if shutil.which("dbus-send"):
        cmd = ["dbus-send", "--session", "--print-reply",
               "--dest=" + str(service), str(path),
               str(iface) + "." + str(method)]
        cmd += argv
        rc, out = _run(cmd, timeout=20)
        return "[ok] D-Bus 返回：\n%s" % out if rc == 0 else out
    return "[错误] 需要 gdbus 或 dbus-send（apt install dbus）"


@tool("lin_lock",
      "锁屏 / 会话操作。action=lock 锁屏 / list 列出当前会话 / "
      "suspend 休眠 / logout 注销",
      {"action": {"type": "string"}}, [])
def lin_lock(action="lock"):
    a = str(action or "lock").lower()
    if a == "list":
        exe, err = _need("loginctl", "装它：apt install systemd（一般自带）")
        if err:
            return err
        rc, out = _run([exe, "list-sessions"], timeout=10)
        return "[ok]\n" + out if rc == 0 else out
    if a == "lock":
        for c, args in (("loginctl", ["lock-session"]),
                        ("xdg-screensaver", ["lock"]),
                        ("gnome-screensaver-command", ["-l"]),
                        ("dm-tool", ["lock"])):
            exe = shutil.which(c)
            if exe:
                rc, out = _run([exe] + args, timeout=10)
                if rc == 0:
                    return "[ok] 已锁屏（%s）" % c
        return ("[错误] 没找到可用的锁屏命令。\n"
                "  常见做法：loginctl lock-session，或 xdg-screensaver lock")
    if a == "suspend":
        exe, err = _need("systemctl", "systemd 一般自带")
        if err:
            return err
        rc, out = _run([exe, "suspend"], timeout=15)
        return "[ok] 已请求休眠" if rc == 0 else out
    if a == "logout":
        for c, args in (("gnome-session-quit", ["--logout", "--no-prompt"]),
                        ("loginctl", ["terminate-session", "self"])):
            exe = shutil.which(c)
            if exe:
                rc, out = _run([exe] + args, timeout=10)
                return "[ok] 已请求注销" if rc == 0 else out
        return "[错误] 没找到可用的注销命令"
    return "[错误] 未知 action：%s（可用 lock/list/suspend/logout）" % a
