"""Windows 程序管理：列出已装程序 / 启动 / 关闭 / 查当前前台程序。

[2026-10-02 新增 · 补日常配套] 手机侧有 open_app / list_apps / current_app，
Windows 侧此前完全空白——「打开浏览器」「关掉微信」这类日常操作只能靠
run_shell 手敲 start/taskkill，还得自己知道 exe 名。

本模块把这条链补齐：
    list    列出可启动的程序（开始菜单快捷方式 + 常见安装位置）
    search  按名字模糊找（返回可用的启动方式）
    start   启动（支持名字模糊匹配、路径、URL、命令行参数）
    kill    关闭（走 win_proc 的安全闸门，保护名单仍然有效）
    current 当前前台程序是什么

为什么列「开始菜单快捷方式」而不是注册表 App Paths：
    用户心里的「程序」就是开始菜单里能点到的那些，快捷方式名字和
    用户说法最接近（"微信"就是"微信.lnk"）。注册表里的可执行名
    往往是 wechat.exe 这种，反而对不上。
"""
from __future__ import annotations

import os
import re

from .registry import tool
from .win_common import ps, q, run
from ..quiet import note as _qnote

IS_WIN = os.name == "nt"

_START_MENUS = [
    r"%ProgramData%\Microsoft\Windows\Start Menu\Programs",
    r"%APPDATA%\Microsoft\Windows\Start Menu\Programs",
    r"%USERPROFILE%\Desktop",
    r"%PUBLIC%\Desktop",
]


def _menu_roots():
    """把开始菜单/桌面路径拼成 PowerShell 数组字面量。

    [2026-10-02 修] 千万不能写成 r.replace('%','%%')——那是**模板**里的
    转义规则，用在**替换值**上会把路径变成 %%ProgramData%%，
    PowerShell 的 ExpandEnvironmentVariables 认不出，$roots 直接变空，
    表现就是「开始菜单里一个程序都找不到」。这个坑真的踩了。
    """
    return ",".join("'%s'" % r for r in _START_MENUS)


@tool("win_app",
      "Windows 程序管理：list 列出可启动的程序，search 按名字找（必填 name），"
      "start 启动（name 可为名字片段、路径或 URL），kill 关闭（name 必填），"
      "current 看当前前台程序。日常「打开 X」「关掉 X」就用这个。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "args": {"type": "string"}})
def win_app(action="list", name="", args=""):
    a = (action or "list").strip().lower()

    if a == "list":
        roots = _menu_roots()
        script = (
            "$roots = @(%s) | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_) } |"
            " Where-Object { Test-Path $_ };"
            "$items = foreach ($r in $roots) {"
            "  Get-ChildItem -LiteralPath $r -Recurse -Filter *.lnk -ErrorAction SilentlyContinue"
            " };"
            "$items | Sort-Object Name | Select-Object -First 200 |"
            " ForEach-Object { $_.BaseName }" % roots)
        rc, out = ps(script, timeout=120)
        names = [l.strip() for l in (out or "").splitlines() if l.strip()]
        if not names:
            return "[ok] 没在开始菜单里找到快捷方式"
        return "共 %d 个可启动项（前 200）：\n%s" % (len(names), "  ".join(names[:60]))

    if a == "search":
        if not name:
            return "[错误] search 需要 name 参数"
        roots = _menu_roots()
        script = (
            "$roots = @(%s) | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_) } |"
            " Where-Object { Test-Path $_ };"
            "foreach ($r in $roots) {"
            "  Get-ChildItem -LiteralPath $r -Recurse -Filter *.lnk -ErrorAction SilentlyContinue |"
            "  Where-Object { $_.BaseName -like '*%s*' } |"
            "  ForEach-Object { $_.BaseName + '  ->  ' + $_.FullName } }" % (roots, name))
        rc, out = ps(script, timeout=120)
        return out or "[ok] 没找到叫「%s」的程序" % name

    if a == "start":
        if not name:
            return "[错误] start 需要 name 参数（程序名、路径或 URL）"
        n = name.strip().strip('"')
        # URL 直接交给系统
        if re.match(r"^[a-z]+://", n, re.I):
            rc, out = ps("Start-Process %s" % q(n), timeout=30)
            return "[ok] 已用默认浏览器打开：%s" % n if rc == 0 else out
        # 存在的路径直接启动
        if os.path.exists(n):
            script = ("Start-Process -FilePath %s%s"
                      % (q(os.path.abspath(n)),
                         (" -ArgumentList %s" % q(args)) if args else ""))
            rc, out = ps(script, timeout=30)
            return "[ok] 已启动：%s" % os.path.abspath(n) if rc == 0 else out
        # 名字模糊匹配快捷方式，取第一个
        roots = _menu_roots()
        script = (
            "$roots = @(%s) | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_) } |"
            " Where-Object { Test-Path $_ };"
            "$hit = foreach ($r in $roots) {"
            "  Get-ChildItem -LiteralPath $r -Recurse -Filter *.lnk -ErrorAction SilentlyContinue |"
            "  Where-Object { $_.BaseName -like '*%s*' } };"
            "$first = $hit | Select-Object -First 1;"
            "if ($first) {"
            "  Start-Process -FilePath $first.FullName%s;"
            "  'STARTED ' + $first.BaseName"
            "} else { 'NOTFOUND' }" % (roots, n, (" -ArgumentList '%s'" % args) if args else ""))
        rc, out = ps(script, timeout=60)
        if "NOTFOUND" in out:
            # 退一步：试试直接把名字当命令（比如 notepad、calc）
            rc2, out2 = ps("Start-Process %s" % q(n), timeout=30)
            if rc2 == 0:
                return "[ok] 已启动：%s" % n
            return ("[错误] 没找到叫「%s」的程序。\n"
                    "可用 win_app(action='search', name='关键词') 找准确名字。" % n)
        m = re.search(r"STARTED (.+)", out)
        return "[ok] 已启动：%s" % (m.group(1).strip() if m else n)

    if a == "kill":
        if not name:
            return "[错误] kill 需要 name 参数"
        # 复用 win_proc 的安全闸门（保护名单 + 多实例校验都在那里）
        try:
            from .win_proc import win_proc
            return win_proc("kill", name=name, all=True)
        except Exception as e:
            return "[错误] 关闭失败：%s: %s" % (type(e).__name__, e)

    if a == "current":
        if not IS_WIN:
            return "[错误] 这是 Windows 专用工具"
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            k = ctypes.windll.kernel32
            hwnd = u.GetForegroundWindow()
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            buf = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(hwnd, buf, 512)
            title = buf.value
            name_out = ""
            try:
                r = subprocess_run(["tasklist", "/fi", "PID eq %d" % pid.value, "/fo", "csv", "/nh"])
                name_out = r.split(",")[0].strip('"') if r else ""
            except Exception as _e:
                _qnote(_e, "tools/win_app.py:154")
            return "[ok] 当前前台：%s（PID %d）\n窗口标题：%s" % (
                name_out or "?", pid.value, title or "(无标题)")
        except Exception as e:
            return "[错误] 读取前台程序失败：%s: %s" % (type(e).__name__, e)

    return "[错误] 未知 action：%s（可用 list/search/start/kill/current）" % action


def subprocess_run(cmd):
    rc, out = run(cmd, timeout=20)
    lines = [l for l in (out or "").splitlines() if l.strip()]
    return lines[0] if lines else ""
