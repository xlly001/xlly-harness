# -*- coding: utf-8 -*-
"""Windows GUI 自动化：鼠标 / 键盘 / 滚动 / 拖拽 / 屏幕信息。

[2026-10-03 新增] 补齐 agent 在 Windows 上「动手操作界面」的能力。
此前 57 个 win_* 工具全是查询和管理，没有一个能真正点一下鼠标、敲一行字
—— agent 只能读，不能操作界面。

实现走 PowerShell 调 user32.dll（SetCursorPos / mouse_event / keybd_event）。
输入文本走「写剪贴板 + Ctrl+V」而不是 SendKeys：SendKeys 对中文和特殊字符
（+ ^ % ~ ( ) { }）会当成控制符解析，剪贴板路径对任何字符都安全。

[!!] 这几个工具会真的动用户的鼠标键盘，属于「会打断操作」的一类。
建议先用 win_window 确认目标窗口在前台，再点击。
"""
from .registry import tool
from .win_common import ps, run

_WIN = "[错误] 这是 Windows 专用工具"

_MOUSE_DLL = (
    "$sig=@'\n"
    "using System;\n"
    "using System.Runtime.InteropServices;\n"
    "public class XMouse {\n"
    "  [DllImport(\"user32.dll\")] public static extern bool SetCursorPos(int x, int y);\n"
    "  [DllImport(\"user32.dll\")] public static extern void mouse_event(\n"
    "      uint f, uint dx, uint dy, uint d, int e);\n"
    "  [DllImport(\"user32.dll\")] public static extern void keybd_event(\n"
    "      byte vk, byte scan, uint flags, int extra);\n"
    "}\n"
    "'@\n"
    "Add-Type -TypeDefinition $sig -ErrorAction SilentlyContinue;\n"
)

_MOVE = 0x0001
_LDOWN = 0x0002
_LUP = 0x0004
_RDOWN = 0x0008
_RUP = 0x0010
_MDOWN = 0x0020
_MUP = 0x0040
_WHEEL = 0x0800
_HWHEEL = 0x1000

_BTN = {"left": (_LDOWN, _LUP), "right": (_RDOWN, _RUP),
        "middle": (_MDOWN, _MUP)}


def _screen():
    rc, out = ps("Add-Type -AssemblyName System.Windows.Forms;"
                 "$s=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
                 "\"{0} {1}\" -f $s.Width,$s.Height", timeout=30)
    if rc != 0:
        return None
    try:
        w, h = str(out).strip().split()[:2]
        return int(w), int(h)
    except Exception:
        return None


@tool("win_pos",
      "取鼠标当前位置和主屏分辨率。做 GUI 自动化前先用它定位",
      {}, [])
def win_pos():
    rc, out = ps(_MOUSE_DLL +
                 "Add-Type -AssemblyName System.Windows.Forms;"
                 "$p=[System.Windows.Forms.Cursor]::Position;"
                 "$s=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
                 "\"{0} {1} {2} {3}\" -f $p.X,$p.Y,$s.Width,$s.Height",
                 timeout=30)
    if rc != 0:
        return out
    try:
        x, y, w, h = str(out).strip().split()[:4]
        return "[ok] 鼠标 (%s, %s)，主屏 %sx%s" % (x, y, w, h)
    except Exception:
        return "[ok] " + str(out).strip()


@tool("win_move", "把鼠标移到屏幕坐标 (x, y)",
      {"x": {"type": "integer"}, "y": {"type": "integer"}}, ["x", "y"])
def win_move(x, y):
    rc, out = ps(_MOUSE_DLL +
                 "[XMouse]::SetCursorPos(%d, %d) | Out-Null; 'ok'" % (int(x), int(y)),
                 timeout=30)
    if rc != 0:
        return out
    return "[ok] 鼠标已移到 (%d, %d)" % (int(x), int(y))


@tool("win_click",
      "在指定坐标点击（不给坐标就点当前鼠标位置）。button 可 left/right/middle，"
      "double=True 双击。点击前会先把鼠标移过去",
      {"x": {"type": "integer"}, "y": {"type": "integer"},
       "button": {"type": "string"}, "double": {"type": "boolean"}},
      [])
def win_click(x=None, y=None, button="left", double=False):
    down, up = _BTN.get(str(button or "left").lower(), (_LDOWN, _LUP))
    pre = ""
    if x is not None and y is not None:
        pre = "[XMouse]::SetCursorPos(%d, %d) | Out-Null;" % (int(x), int(y))
    times = 2 if double else 1
    clicks = ("[XMouse]::mouse_event(0x%04X,0,0,0,0);"
              "[XMouse]::mouse_event(0x%04X,0,0,0,0);" % (down, up)) * times
    rc, out = ps(_MOUSE_DLL + pre + clicks + "Start-Sleep -Milliseconds 60; 'ok'",
                 timeout=30)
    if rc != 0:
        return out
    where = "(%s, %s)" % (x, y) if x is not None else "当前位置"
    return "[ok] 已%s %s" % ("双击" if double else "单击", where)


@tool("win_drag",
      "从 (x1,y1) 按住拖到 (x2,y2)，用于拖文件、拉滚动条",
      {"x1": {"type": "integer"}, "y1": {"type": "integer"},
       "x2": {"type": "integer"}, "y2": {"type": "integer"},
       "steps": {"type": "integer"}},
      ["x1", "y1", "x2", "y2"])
def win_drag(x1, y1, x2, y2, steps=12):
    n = max(2, min(60, int(steps or 12)))
    body = ("[XMouse]::SetCursorPos(%d,%d)|Out-Null;"
            "[XMouse]::mouse_event(0x%04X,0,0,0,0);"
            "Start-Sleep -Milliseconds 80;" % (int(x1), int(y1), _LDOWN))
    body += ("$x0=%d;$y0=%d;$x1=%d;$y1=%d;" % (int(x1), int(y1), int(x2), int(y2)))
    body += ("for($i=1;$i -le %d;$i++){"
             "$t=$i/%d;"
             "[XMouse]::SetCursorPos([int]($x0+($x1-$x0)*$t),"
             "[int]($y0+($y1-$y0)*$t))|Out-Null;"
             "Start-Sleep -Milliseconds 15};" % (n, n))
    body += ("Start-Sleep -Milliseconds 80;"
             "[XMouse]::mouse_event(0x%04X,0,0,0,0);'ok'" % _LUP)
    rc, out = ps(_MOUSE_DLL + body, timeout=60)
    if rc != 0:
        return out
    return "[ok] 已从 (%d,%d) 拖到 (%d,%d)" % (int(x1), int(y1), int(x2), int(y2))


@tool("win_scroll", "滚轮滚动。amount 正数向上、负数向下，一格=120；"
      "horizontal=True 则左右滚",
      {"amount": {"type": "integer"}, "horizontal": {"type": "boolean"}},
      ["amount"])
def win_scroll(amount, horizontal=False):
    flag = _HWHEEL if horizontal else _WHEEL
    v = int(amount)
    body = ("[XMouse]::mouse_event(0x%04X,0,0,%d,0);'ok'"
            % (flag, v & 0xFFFFFFFF))
    rc, out = ps(_MOUSE_DLL + body, timeout=30)
    if rc != 0:
        return out
    return "[ok] 已%s滚动 %d" % ("横向" if horizontal else "纵向", v)


# SendKeys 里需要转义的控制字符
_ESC = {"+": "{+}", "^": "{^}", "%": "{%}", "~": "{~}",
        "(": "{(}", ")": "{)}", "[": "{[}", "]": "{]}",
        "{": "{{}", "}": "{}}"}


@tool("win_key",
      "发送按键或组合键。keys 用 SendKeys 语法：^c=Ctrl+C、%{F4}=Alt+F4、"
      "{ENTER}、{TAB}、{ESC}、{F5}、{LEFT} 等。多个用 + 连接如 ^+s（Ctrl+Shift+S）",
      {"keys": {"type": "string"}}, ["keys"])
def win_key(keys):
    rc, out = ps("Add-Type -AssemblyName System.Windows.Forms;"
                 "[System.Windows.Forms.SendKeys]::SendWait('%s');'ok'"
                 % str(keys).replace("'", "''"), timeout=30)
    if rc != 0:
        return out
    return "[ok] 已发送按键: %s" % keys


@tool("win_type",
      "往当前焦点输入框打一段文字（支持中文与特殊字符）。"
      "走「写剪贴板 + Ctrl+V」，比 SendKeys 稳，但会覆盖剪贴板内容",
      {"text": {"type": "string"}, "submit": {"type": "boolean"}},
      ["text"])
def win_type(text, submit=False):
    s = str(text)
    low = s.replace("\r\n", "`n").replace("\n", "`n").replace("'", "''")
    tail = ("Add-Type -AssemblyName System.Windows.Forms;"
            "[System.Windows.Forms.SendKeys]::SendWait('{ENTER}');"
            if submit else "")
    rc, out = ps("Set-Clipboard -Value '%s';"
                 "Start-Sleep -Milliseconds 120;"
                 "Add-Type -AssemblyName System.Windows.Forms;"
                 "[System.Windows.Forms.SendKeys]::SendWait('^v');"
                 "Start-Sleep -Milliseconds 80;%s'ok'" % (low, tail), timeout=40)
    if rc != 0:
        return out
    return "[ok] 已输入 %d 字%s（走剪贴板，原内容已被覆盖）" % (
        len(s), "，并回车" if submit else "")
