#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Windows 便携 zip 包成**单文件安装器**：`xlly-<ver>-win64-setup.cmd`。

为什么要重写这一版（0.43 的教训）
--------------------------------
第一版把中文写进 .cmd 并用多行 `^` 续行调用 PowerShell，用户一跑就炸：
cmd.exe 按**控制台代码页（简中=GBK）**读脚本，UTF-8 的中文被打成乱码，
续行符被乱码截断，于是出现 `'t' 不是内部或外部命令` 这类鬼报错。

所以这一版的硬规则：
  1. **脚本正文全 ASCII**（面向所有代码页都安全，中文只出现在控制台输出之外）；
  2. **不用 `^` 续行**（一行一条命令，cmd 的行长上限 8191 足够）；
  3. 载荷用 PowerShell **流式**读（StreamReader），不把 115MB 一次性读进内存；
  4. 生成两个命令：`xlly.cmd`（无参 → 全屏 TUI，带参 → 正常子命令）与
     `xlly-cli.cmd`（强制行式 CLI）。用户原来要的就是「装了以后敲 xlly 起 TUI」。

产物
----
    xlly-<ver>-win64-setup.cmd    双击/命令行运行的单文件安装器

用法
----
    xlly-...-setup.cmd                        装入 %LOCALAPPDATA%\\Programs\\XLLY
    set XLLY_INSTALL_DIR=D:\\apps\\xlly + 运行  指定目录
    set XLLY_FORCE=1 + 运行                    覆盖已有 app\\（data\\ 不动）
    set XLLY_NO_PATH=1 + 运行                  不改用户 PATH

构建：python scripts/build_win_installer.py <zip> --out-dir dist/releases-<ver>
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROJECT = os.path.dirname(ROOT)

# 注意：本模板**只允许 ASCII**。中文会因 cmd 代码页被打成乱码（用户实测过）。
CMD_TMPL = r'''@echo off
setlocal EnableExtensions
rem ============================================================
rem  XLLY __VER__ Windows installer  (single file, embedded payload)
rem
rem    xlly-__VER__-win64-setup.cmd                    install to %%LOCALAPPDATA%%\Programs\XLLY
rem    set XLLY_INSTALL_DIR=D:\apps\xlly + run         install elsewhere
rem    set XLLY_FORCE=1 + run                          overwrite existing app\ (data\ kept)
rem    set XLLY_NO_PATH=1 + run                        do not touch user PATH
rem    set XLLY_NO_PAUSE=1 + run                       do not wait for a key at the end
rem
rem  After install: "xlly" (no args) opens the full-screen TUI,
rem  "xlly <cmd>" works as CLI (doctor / config / run / sessions ...),
rem  "xlly-cli" forces the line CLI. Data root: <install dir>\data
rem ============================================================
set "VER=__VER__"
set "TOP=xlly-win-cli-__VER__"
set "TARGET=%XLLY_INSTALL_DIR%"
if not defined TARGET set "TARGET=%LOCALAPPDATA%\Programs\XLLY"
set "SCRIPT=%~f0"
set "PAYLOAD=%TEMP%\xlly-__VER__-payload.zip"

echo.
echo   XLLY %VER%  Windows installer
echo   -----------------------------
echo   Install dir : %TARGET%
echo.

where powershell >nul 2>nul
if errorlevel 1 goto :no_ps

if exist "%TARGET%\app\%TOP%" if not "%XLLY_FORCE%"=="1" goto :exists

if not exist "%TARGET%\app" mkdir "%TARGET%\app"
if errorlevel 1 goto :no_perm
if not exist "%TARGET%\data" mkdir "%TARGET%\data"

:install_body
echo   [..] extracting payload (__SIZE_MB__) ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $sr=New-Object IO.StreamReader([IO.File]::OpenRead($env:SCRIPT)); $on=$false; $sb=New-Object Text.StringBuilder; while (($l=$sr.ReadLine()) -ne $null) { if ($l -eq '__XLLY_PAYLOAD_BEGIN__') { $on=$true; continue }; if ($l -eq '__XLLY_PAYLOAD_END__') { break }; if ($on) { [void]$sb.Append($l) } }; $sr.Close(); [IO.File]::WriteAllBytes($env:PAYLOAD, [Convert]::FromBase64String($sb.ToString()))"
if errorlevel 1 goto :no_payload

echo   [..] unpacking into %TARGET%\app ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; Expand-Archive -LiteralPath $env:PAYLOAD -DestinationPath (Join-Path $env:TARGET 'app') -Force; Remove-Item -LiteralPath $env:PAYLOAD -Force"
if errorlevel 1 goto :no_unzip

echo   [..] writing commands ...
if not exist "%TARGET%\bin" mkdir "%TARGET%\bin"
> "%TARGET%\bin\xlly.cmd" echo @echo off
>> "%TARGET%\bin\xlly.cmd" echo setlocal
>> "%TARGET%\bin\xlly.cmd" echo set "XLLY_HOME=%TARGET%\app\%TOP%"
>> "%TARGET%\bin\xlly.cmd" echo set "XLLY_ROOT=%%XLLY_HOME%%"
>> "%TARGET%\bin\xlly.cmd" echo set "XLLY_DATA=%TARGET%\data"
>> "%TARGET%\bin\xlly.cmd" echo set "PYTHONUTF8=1"
>> "%TARGET%\bin\xlly.cmd" echo set "PYTHONPATH=%%XLLY_HOME%%;%%XLLY_HOME%%\runtime\py-libs;%%PYTHONPATH%%"
>> "%TARGET%\bin\xlly.cmd" echo if not "%%~1"=="" goto :args
>> "%TARGET%\bin\xlly.cmd" echo "%%XLLY_HOME%%\runtime\winpython\python.exe" -m xlly_harness.cli.repl tui
>> "%TARGET%\bin\xlly.cmd" echo if errorlevel 1 "%%XLLY_HOME%%\runtime\winpython\python.exe" -m xlly_harness.cli.repl
>> "%TARGET%\bin\xlly.cmd" echo goto :eof
>> "%TARGET%\bin\xlly.cmd" echo :args
>> "%TARGET%\bin\xlly.cmd" echo "%%XLLY_HOME%%\runtime\winpython\python.exe" -m xlly_harness.cli.repl %%*
> "%TARGET%\bin\xlly-cli.cmd" echo @echo off
>> "%TARGET%\bin\xlly-cli.cmd" echo setlocal
>> "%TARGET%\bin\xlly-cli.cmd" echo set "XLLY_HOME=%TARGET%\app\%TOP%"
>> "%TARGET%\bin\xlly-cli.cmd" echo set "XLLY_ROOT=%%XLLY_HOME%%"
>> "%TARGET%\bin\xlly-cli.cmd" echo set "XLLY_DATA=%TARGET%\data"
>> "%TARGET%\bin\xlly-cli.cmd" echo set "PYTHONUTF8=1"
>> "%TARGET%\bin\xlly-cli.cmd" echo set "PYTHONPATH=%%XLLY_HOME%%;%%XLLY_HOME%%\runtime\py-libs;%%PYTHONPATH%%"
>> "%TARGET%\bin\xlly-cli.cmd" echo "%%XLLY_HOME%%\runtime\winpython\python.exe" -m xlly_harness.cli.repl %%*

if "%XLLY_NO_PATH%"=="1" goto :skip_path
echo   [..] adding bin to user PATH (idempotent) ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$bin=Join-Path $env:TARGET 'bin'; $p=[Environment]::GetEnvironmentVariable('Path','User'); if ($p -eq $null) { $p='' }; if ($p -notlike ('*' + $bin + '*')) { [Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';' + $bin), 'User'); Write-Host '  [ok] PATH updated (open a new terminal)' } else { Write-Host '  [ok] PATH already has it' }"
:skip_path

echo.
echo   [ok] XLLY %VER% installed.
echo.
echo   Try now (this window):
echo       "%TARGET%\bin\xlly.cmd" --version
echo       "%TARGET%\bin\xlly.cmd"            ^<- full-screen TUI
echo       "%TARGET%\bin\xlly.cmd" doctor     ^<- health check
echo.
echo   In a NEW terminal (PATH applied):  xlly   /   xlly doctor   /   xlly-cli
echo   Uninstall: delete "%TARGET%" and remove its bin from PATH.
echo.
goto :end

:exists
rem [2026-10-25] Re-running the installer used to print "Already installed"
rem and exit - looked like a failure. Ask instead: Y overwrites app\ (data\ is
rem kept), N cancels. Automation (XLLY_NO_PAUSE=1) keeps the old exit code 4.
echo   [!!] Already installed: %TARGET%\app\%TOP%
echo.
echo        Overwrite app\ ?  (data\ is kept)      Y = overwrite   N = cancel
if "%XLLY_NO_PAUSE%"=="1" goto :exists_no_ask
rem set /p (not choice): works both for double-click and for piped input in CI.
set "ANS="
set /p "ANS=  Overwrite app\ ? [y/N] "
if /i not "%ANS%"=="y" goto :exists_cancel
echo   [..] XLLY_FORCE=1 (this run only)
set "XLLY_FORCE=1"
goto :install_body
:exists_cancel
echo   [--] Cancelled. Nothing changed.
call :done 0
goto :end
:exists_no_ask
echo        Set XLLY_FORCE=1 (or run interactively) to overwrite app\ (data\ is kept).
call :done 4
goto :end

:no_ps
echo   [!!] powershell not found. This installer needs it to unpack the payload.
call :done 3
goto :end

:no_perm
echo   [!!] Cannot create %TARGET%\app - check permissions or set XLLY_INSTALL_DIR.
call :done 5
goto :end

:no_payload
echo   [!!] Failed to extract the embedded payload.
call :done 6
goto :end

:no_unzip
echo   [!!] Failed to unzip the payload.
call :done 7
goto :end

:end
rem [2026-10-25] fall-through bug: a label is not a jump target. The success
rem path used to run straight into :exists / :no_ps / ... and print every
rem error block one after another. Always goto :end before the error labels.

:done
rem [2026-10-25 user report: installer window flashes and disappears]
rem Double-clicking a .cmd makes cmd open its own window; the window closes
rem the moment the script ends, so every error message flashes away unseen.
rem Wait for a key before exiting (XLLY_NO_PAUSE=1 disables, for automation).
set "XLLY_EXIT_CODE=%~1"
if not "%XLLY_NO_PAUSE%"=="1" (
  echo.
  echo   Press any key to close this window ...
  pause >nul
)
exit /b %XLLY_EXIT_CODE%

__XLLY_PAYLOAD_BEGIN__
__PAYLOAD__
__XLLY_PAYLOAD_END__
'''


def build(zip_path: str, out_dir: str, ver: str = "") -> str:
    if not os.path.isfile(zip_path):
        raise SystemExit("找不到 zip：%s" % zip_path)
    if not ver:
        base = os.path.basename(zip_path)
        ver = base.split("-")[1] if "-" in base else "0.0.0"
    os.makedirs(out_dir, exist_ok=True)
    with open(zip_path, "rb") as f:
        raw = f.read()
    payload = base64.b64encode(raw).decode("ascii")
    payload = "\n".join(payload[i:i + 76] for i in range(0, len(payload), 76))
    text = (CMD_TMPL
            .replace("__VER__", ver)
            .replace("__SIZE_MB__", "%.1f MiB" % (len(raw) / 1048576))
            .replace("__PAYLOAD__", payload))
    non_ascii = [ch for ch in text[:text.find("__XLLY_PAYLOAD_BEGIN__")]
                 if ord(ch) > 127]
    if non_ascii:
        raise SystemExit("[!!] .cmd 模板含非 ASCII 字符（会导致 cmd 代码页乱码）：%r"
                         % (non_ascii[:8],))
    out = os.path.join(out_dir, "xlly-%s-win64-setup.cmd" % ver)
    # .cmd 用 CRLF：cmd.exe 对 LF 的行尾处理不稳
    with open(out, "w", encoding="ascii", newline="\r\n") as f:
        f.write(text)
    print("[ok] Windows 安装器：%s（%.1f MiB，载荷 %.1f MiB）"
          % (out, os.path.getsize(out) / 1048576, len(raw) / 1048576))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把 Windows 便携 zip 包成单文件 setup.cmd")
    ap.add_argument("zip", nargs="?", default="", help="便携 zip 路径")
    ap.add_argument("--out-dir", default=os.path.join(PROJECT, "dist"))
    ap.add_argument("--version", default="")
    a = ap.parse_args(argv)
    if not a.zip:
        cands = [f for f in os.listdir(os.path.join(PROJECT, "dist"))
                 if f.startswith("xlly-win-cli-") and f.endswith(".zip")]
        if not cands:
            print("[!!] 没给 zip，且 dist/ 下没有 xlly-win-cli-*.zip")
            return 2
        cands.sort()
        a.zip = os.path.join(PROJECT, "dist", cands[-1])
    out = build(a.zip, a.out_dir, a.version)
    h = hashlib.sha256()
    with open(out, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    print("[ok] SHA256：%s" % h.hexdigest())
    return 0


if __name__ == "__main__":
    sys.exit(main())