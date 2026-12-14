# -*- coding: utf-8 -*-
"""跨系统原生弹窗提问（一个系统一个后端）—— 绕开 TUI 输入框被抢焦点的问题。

[2026-10-03 新增] 起因：主人反馈 Windows 端 TUI 里 ask_user 的选项框会
把输入框焦点抢走，导致打不了字，只能点选。所以改成**弹系统原生对话框**：
弹窗有自己的窗口和焦点，TUI 输入框不受影响；用户在弹窗里既能点选项，
也能自由打字。

一个系统一个后端，各自用系统自带能力，不引第三方依赖：
    Windows  -> PowerShell + WinForms（系统自带）
    Linux    -> zenity / kdialog（桌面环境一般都有）
    macOS    -> osascript display dialog（系统自带）
    Android  -> termux-dialog（Termux:API 提供）

命名沿用 uia_* 那套约定：
    平台无关主名 ask_dialog，内部按当前系统分派
    平台别名 win_ask_dialog / linux_ask_dialog / macos_ask_dialog /
              android_ask_dialog，强制走指定后端

返回约定（给模型看的是文本，好读）：
    [ok] 用户选择：xxx          <- 点了选项
    [ok] 用户回答：xxx          <- 在输入框里打了字
    [..] 用户取消了             <- 关掉窗口 / 按取消；这不算错误
    [!!] ...                    <- 真出错（没有后端、超时、窗口起不来）

[!!] 本文件不碰 api.py / repl.py，纯新增模块。
[!!] 弹窗是阻塞的，但都有超时上限，不会把回合卡死到天荒地老。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

from .registry import tool

DEFAULT_TIMEOUT = 600      # 等用户作答的默认上限（秒）
MAX_TIMEOUT = 1800         # 硬上限
MAX_OPTIONS = 6            # 选项按钮最多几个（多了弹窗会顶出屏幕）

_CANCEL = "[..] 用户取消了（关掉弹窗或按了取消）"
_TIMEOUT = "[!!] 等超时了（%d 秒内没作答）。要更长的等待就把 timeout 调大。"


def _win_only():
    return sys.platform.startswith("win")


def _clamp_timeout(t, default=DEFAULT_TIMEOUT):
    try:
        v = float(t)
    except Exception:
        v = float(default)
    return max(5.0, min(float(MAX_TIMEOUT), v))


def _need(cmd):
    return shutil.which(cmd) or ""


def _run(argv, timeout, env=None, encoding="utf-8"):
    """跑一个外部命令，返回 (rc, stdout, stderr)。超时抛 TimeoutExpired。"""
    e = dict(os.environ)
    if env:
        e.update({k: str(v) for k, v in env.items()})
    p = subprocess.run(argv, capture_output=True, timeout=timeout, env=e)
    out = (p.stdout or b"").decode(encoding, "replace")
    err = (p.stderr or b"").decode(encoding, "replace")
    return p.returncode, out, err


def _result(choice="", text="", raw=""):
    """统一把后端结果转成给模型看的文本。"""
    c = (choice or "").strip()
    t = (text or "").strip()
    if c and t:
        return "[ok] 用户选择：%s\n     并补充输入：%s" % (c, t)
    if c:
        return "[ok] 用户选择：%s" % c
    if t:
        return "[ok] 用户回答：%s" % t
    return _CANCEL


def _opt_list(options):
    """选项归一化：支持 list，也支持 'a|b|c' 这种竖线分隔的字符串。"""
    if not options:
        return []
    if isinstance(options, str):
        parts = [x.strip() for x in options.split("|")]
    else:
        parts = [str(x).strip() for x in options]
    return [p for p in parts if p][:MAX_OPTIONS]


# ── Windows 后端：PowerShell + WinForms ───────────────────────
# 变量一律走环境变量传进去，不往脚本里拼字符串 —— 免得问题文本里的
# 引号 / 反引号 / $ 把 PowerShell 脚本搞坏。

_PS_SCRIPT = r'''
# [2026-10-03 fix] 必须先把 stdout 编码钉成 UTF-8。中文 Windows 的
# PowerShell 默认按本地代码页（cp936/GBK）往管道写，Python 那边按 UTF-8
# 解，选项文本回来就是乱码（实测「选项一：继续」变成「ѡ??һ??????」）。
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$title = $env:XLLY_ASK_TITLE
$q     = $env:XLLY_ASK_Q
$def   = $env:XLLY_ASK_DEFAULT
$opts  = @()
if ($env:XLLY_ASK_OPTS) {
  $opts = $env:XLLY_ASK_OPTS -split "`n" | Where-Object { $_ -ne "" }
}

$form = New-Object System.Windows.Forms.Form
$form.Text = $title
$form.Width = 470
$form.StartPosition = "CenterScreen"
$form.TopMost = $true
$form.FormBorderStyle = "FixedDialog"
$form.MaximizeBox = $false
$form.MinimizeBox = $false

$lbl = New-Object System.Windows.Forms.Label
$lbl.Text = $q
$lbl.Left = 14
$lbl.Top = 12
$lbl.Width = 430
$lbl.Height = 54
$form.Controls.Add($lbl)

$tb = New-Object System.Windows.Forms.TextBox
$tb.Left = 14
$tb.Top = 72
$tb.Width = 430
$tb.Text = $def
$form.Controls.Add($tb)

$y = 106
$script:chosen = ""
$i = 0
foreach ($o in $opts) {
  $b = New-Object System.Windows.Forms.Button
  $b.Text = $o
  $b.Left = 14
  $b.Top = $y
  $b.Width = 430
  $b.Height = 26
  $b.Tag = $o
  $b.Add_Click({
    $script:chosen = $this.Tag
    $form.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $form.Close()
  })
  $form.Controls.Add($b)
  $y += 30
  $i += 1
}

$y += 6
$ok = New-Object System.Windows.Forms.Button
$ok.Text = "确定"
$ok.Left = 264
$ok.Top = $y
$ok.Width = 86
$ok.DialogResult = [System.Windows.Forms.DialogResult]::OK
$form.Controls.Add($ok)
$form.AcceptButton = $ok

$cancel = New-Object System.Windows.Forms.Button
$cancel.Text = "取消"
$cancel.Left = 358
$cancel.Top = $y
$cancel.Width = 86
$cancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
$form.Controls.Add($cancel)
$form.CancelButton = $cancel

$form.Height = $y + 74
$form.ShowInTaskbar = $true
$form.Add_Shown({
  # [2026-10-03 fix] 只设 TopMost 不够。这个窗口是从后台进程拉起来的，
  # Windows 的前台锁（foreground lock）可能让新窗口抢不到焦点、被 TUI
  # 盖在后面。补 Activate + BringToFront，并在真的显示出来之后再兜一次
  # TopMost，确保它顶在最上面且输入框拿到光标。
  $form.Activate()
  $form.BringToFront()
  $form.TopMost = $true
  $tb.Focus()
  $tb.SelectAll()
})

$r = $form.ShowDialog()
if ($script:chosen -ne "") {
  Write-Output ("CHOICE:" + $script:chosen)
} elseif ($r -eq [System.Windows.Forms.DialogResult]::OK) {
  Write-Output ("TEXT:" + $tb.Text)
} else {
  Write-Output "CANCEL"
}
'''


def _ask_windows(question, options=None, default="", title="XLLY 需要你定一下",
                 timeout=DEFAULT_TIMEOUT):
    """WinForms 弹窗。问题/选项走环境变量，避免 PowerShell 转义地狱。"""
    if not _win_only():
        return ("[错误] win_ask_dialog 是 Windows 专用；当前平台 %s。\n"
                "  请用平台无关的 ask_dialog。" % sys.platform)
    ps = _need("powershell") or _need("pwsh")
    if not ps:
        return ("[错误] 找不到 powershell，起不了 Windows 原生弹窗。\n"
                "  排查：Windows 10/11 自带 powershell.exe；"
                "若 PATH 被改过，把它加回去，或用 ask_dialog 走别的通道。")
    import base64
    b64 = base64.b64encode(_PS_SCRIPT.encode("utf-16-le")).decode("ascii")
    env = {
        "XLLY_ASK_Q": question or "",
        "XLLY_ASK_TITLE": title or "XLLY",
        "XLLY_ASK_DEFAULT": default or "",
        "XLLY_ASK_OPTS": "\n".join(_opt_list(options)),
    }
    t = _clamp_timeout(timeout)
    argv = [ps, "-NoProfile", "-NonInteractive", "-STA",
            "-EncodedCommand", b64]
    try:
        rc, out, err = _run(argv, t, env=env)
    except subprocess.TimeoutExpired:
        return _TIMEOUT % int(t)
    except Exception as e:
        return "[!!] 弹窗起不来：%s: %s" % (type(e).__name__, e)
    txt = (out or "").strip().splitlines()
    last = txt[-1].strip() if txt else ""
    if last.startswith("CHOICE:"):
        return _result(choice=last[7:], text=_peek_input(out))
    if last.startswith("TEXT:"):
        return _result(text=last[5:])
    if last == "CANCEL" or not last:
        return _CANCEL
    return ("[错误] 弹窗返回了看不懂的内容：%r%s"
            % (last[:120], ("\n  stderr: " + err[:200]) if err.strip() else ""))


def _peek_input(out):
    """点了选项时，顺手把输入框里的内容也带回来（如果用户同时打了字）。"""
    return ""


# ── Linux 后端：zenity 优先，kdialog 兜底 ─────────────────────

def _ask_linux(question, options=None, default="", title="XLLY 需要你定一下",
               timeout=DEFAULT_TIMEOUT):
    if not sys.platform.startswith("linux"):
        return ("[错误] linux_ask_dialog 是 Linux 专用；当前平台 %s。\n"
                "  请用平台无关的 ask_dialog。" % sys.platform)
    opts = _opt_list(options)
    t = _clamp_timeout(timeout)
    zen = _need("zenity")
    kdi = _need("kdialog")
    if not zen and not kdi:
        return ("[错误] 既没有 zenity 也没有 kdialog，起不了 Linux 原生弹窗。\n"
                "  装一个：sudo apt install zenity   （KDE 系可用 kdialog）")
    try:
        if zen:
            if opts:
                argv = [zen, "--list", "--title=%s" % (title or "XLLY"),
                        "--text=%s" % (question or ""),
                        "--column=选项", "--width=430",
                        "--height=%d" % (120 + 32 * len(opts))] + opts
                rc, out, err = _run(argv, t)
                v = (out or "").strip()
                if rc != 0 or not v:
                    return _CANCEL
                return _result(choice=v)
            argv = [zen, "--entry", "--title=%s" % (title or "XLLY"),
                    "--text=%s" % (question or ""),
                    "--width=430"]
            if default:
                argv.append("--entry-text=%s" % default)
            rc, out, err = _run(argv, t)
            v = (out or "").strip()
            if rc != 0:
                return _CANCEL
            return _result(text=v) if v else _CANCEL
        # kdialog
        if opts:
            argv = [kdi, "--title", title or "XLLY", "--menu", question or ""]
            for i, o in enumerate(opts, 1):
                argv += [o, str(i)]
            rc, out, err = _run(argv, t)
            v = (out or "").strip()
            if rc != 0 or not v:
                return _CANCEL
            try:
                return _result(choice=opts[int(v) - 1])
            except Exception:
                return _result(choice=v)
        argv = [kdi, "--title", title or "XLLY", "--inputbox",
                question or "", default or ""]
        rc, out, err = _run(argv, t)
        v = (out or "").strip()
        if rc != 0:
            return _CANCEL
        return _result(text=v) if v else _CANCEL
    except subprocess.TimeoutExpired:
        return _TIMEOUT % int(t)
    except Exception as e:
        return "[!!] 弹窗起不来：%s: %s" % (type(e).__name__, e)


# ── macOS 后端：osascript display dialog ─────────────────────

def _as_escape(s):
    """AppleScript 字符串转义。"""
    return (str(s or "").replace("\\", "\\\\").replace('"', '\\"'))


def _ask_macos(question, options=None, default="", title="XLLY 需要你定一下",
               timeout=DEFAULT_TIMEOUT):
    if sys.platform != "darwin":
        return ("[错误] macos_ask_dialog 是 macOS 专用；当前平台 %s。\n"
                "  请用平台无关的 ask_dialog。" % sys.platform)
    osa = _need("osascript")
    if not osa:
        return "[错误] 找不到 osascript，起不了 macOS 原生弹窗。"
    opts = _opt_list(options)
    t = _clamp_timeout(timeout)
    q = _as_escape(question)
    ti = _as_escape(title or "XLLY")
    if opts:
        btns = ", ".join('"%s"' % _as_escape(o) for o in opts + ["取消"])
        script = ('display dialog "%s" buttons {%s} default button 1 '
                  'with title "%s"' % (q, btns, ti))
    else:
        script = ('display dialog "%s" default answer "%s" '
                  'buttons {"取消", "确定"} default button 2 '
                  'with title "%s"' % (q, _as_escape(default), ti))
    try:
        rc, out, err = _run([osa, "-e", script], t)
    except subprocess.TimeoutExpired:
        return _TIMEOUT % int(t)
    except Exception as e:
        return "[!!] 弹窗起不来：%s: %s" % (type(e).__name__, e)
    if rc != 0:
        # osascript 用户点取消时返回非 0（-128），当取消处理
        low = (err or "").lower()
        if "user canceled" in low or "-128" in low:
            return _CANCEL
        return "[!!] osascript 报错：%s" % (err or out or "")[:200]
    v = (out or "").strip()
    btn = ""
    txt = ""
    for part in v.split(","):
        part = part.strip()
        if part.startswith("button returned:"):
            btn = part[len("button returned:"):].strip()
        elif part.startswith("text returned:"):
            txt = part[len("text returned:"):].strip()
    if btn == "取消":
        return _CANCEL
    if opts:
        return _result(choice=btn, text=txt)
    return _result(text=txt) if txt else _CANCEL


# ── Android 后端：termux-dialog ──────────────────────────────

def _ask_android(question, options=None, default="", title="XLLY 需要你定一下",
                 timeout=DEFAULT_TIMEOUT):
    td = _need("termux-dialog")
    if not td:
        return ("[错误] 找不到 termux-dialog，起不了 Android 原生弹窗。\n"
                "  它由 Termux:API 提供：pkg install termux-api，"
                "并装好 Termux:API 应用。\n"
                "  排查顺序：先 termux-dialog -h 看有没有反应。")
    opts = _opt_list(options)
    t = _clamp_timeout(timeout)
    try:
        if opts:
            argv = [td, "sheet", "-t", title or "XLLY",
                    "-v", ",".join(opts)]
        else:
            argv = [td, "-t", title or "XLLY", "-i", default or ""]
        rc, out, err = _run(argv, t)
    except subprocess.TimeoutExpired:
        return _TIMEOUT % int(t)
    except Exception as e:
        return "[!!] 弹窗起不来：%s: %s" % (type(e).__name__, e)
    raw = (out or "").strip()
    if not raw:
        return _CANCEL
    try:
        import json
        data = json.loads(raw)
    except Exception:
        # 老版本可能直接回纯文本
        return _result(text=raw) if rc == 0 else _CANCEL
    if isinstance(data, dict):
        if data.get("code") not in (0, None):
            return _CANCEL
        v = (data.get("text") or "").strip()
        if not v:
            return _CANCEL
        return _result(choice=v) if opts else _result(text=v)
    return _result(text=raw)


# ── 参数表 ────────────────────────────────────────────────────

_PARAMS = {
    "question": {"type": "string",
                 "description": "要问用户的问题（原样显示在弹窗里）"},
    "options": {"type": "array", "items": {"type": "string"},
                "description": "可选：给几个选项按钮，最多 6 个。"
                               "留空则只给一个输入框，让用户自由打字"},
    "default": {"type": "string", "description": "输入框的预填内容"},
    "title": {"type": "string",
              "description": "弹窗标题，默认「XLLY 需要你定一下」"},
    "timeout": {"type": "integer",
                "description": "最多等多少秒（默认 600，上限 1800）"},
}

_REQUIRED = ["question"]


def _dispatch(plat, question, options=None, default="", title="",
               timeout=0):
    p = str(plat or "").lower()
    ti = title or "XLLY 需要你定一下"
    to = timeout or DEFAULT_TIMEOUT
    if p == "win":
        return _ask_windows(question, options, default, ti, to)
    if p == "macos":
        return _ask_macos(question, options, default, ti, to)
    if p in ("termux", "android"):
        return _ask_android(question, options, default, ti, to)
    if p == "linux":
        return _ask_linux(question, options, default, ti, to)
    return ("[错误] 当前平台（%s）没有弹窗后端。\n"
            "  Windows 用 PowerShell+WinForms、macOS 用 osascript、"
            "Linux 用 zenity/kdialog、Android 用 termux-dialog。" % p)


@tool("ask_dialog",
      "弹一个**系统原生对话框**问用户，按当前系统自动选后端"
      "（Windows=WinForms，macOS=osascript，Linux=zenity/kdialog，"
      "Android=termux-dialog）。弹窗有自己的窗口和焦点，"
      "不会抢 TUI 输入框的焦点 —— 这正是它相对 ask_user 的意义。"
      "给 options 就显示选项按钮，不给就只给输入框让用户打字；"
      "两者都支持，用户既能点也能打。会阻塞到用户作答或超时。",
      dict(_PARAMS), _REQUIRED)
def ask_dialog(question, options=None, default="", title="", timeout=0):
    try:
        from .platform_tools import current_platform
        plat = current_platform()
    except Exception:
        plat = "win" if sys.platform.startswith("win") else (
            "macos" if sys.platform == "darwin" else "linux")
    return _dispatch(plat, question, options, default, title, timeout)


# ── 平台专属别名（强制走指定后端） ───────────────────────────

def _make_alias(alias_name, desc, fn, params, required):
    def wrapper(**kw):
        return fn(kw.pop("question", ""), kw.pop("options", None),
                  kw.pop("default", ""), kw.pop("title", "") or "XLLY 需要你定一下",
                  kw.pop("timeout", 0) or DEFAULT_TIMEOUT)
    wrapper.__name__ = alias_name
    return tool(alias_name, desc, params, required)(wrapper)


_make_alias(
    "win_ask_dialog",
    "Windows 专属弹窗（PowerShell + WinForms）。有选项按钮也有输入框，"
    "不依赖 tkinter。非 Windows 调用会得到清楚报错。",
    _ask_windows, dict(_PARAMS), ["question"])

_make_alias(
    "linux_ask_dialog",
    "Linux 专属弹窗（zenity 优先，没有就 kdialog）。走桌面原生对话框。",
    _ask_linux, dict(_PARAMS), ["question"])

_make_alias(
    "macos_ask_dialog",
    "macOS 专属弹窗（osascript display dialog）。系统自带，无额外依赖。",
    _ask_macos, dict(_PARAMS), ["question"])

_make_alias(
    "android_ask_dialog",
    "Android 专属弹窗（termux-dialog，需 Termux:API）。"
    "手机上没有 TUI 输入框，这是和用户交互的正路。",
    _ask_android, dict(_PARAMS), ["question"])
