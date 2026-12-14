@echo off
rem ============================================================
rem  把可选依赖装进 U 盘（Windows）
rem  本文件以 GBK 保存：CMD 按系统代码页解析批处理。
rem
rem  [2026-10-04 fix] 原脚本有三个坑，合起来导致「装完 U 盘还是不完整」：
rem    1) 它优先用 runtime\winpython\python.exe —— 那是官方 embed 版，**不含 pip**，
rem       `-m pip` 必然失败；而且这个相对路径在 xlly-harness\ 下根本不存在。
rem    2) 目标写的是 runtime\py-libs（= xlly-harness\runtime\py-libs），
rem       而便携运行时靠 python312._pth 里的 `..\py-libs` 只认 U 盘根的
rem       runtime\py-libs —— 装在前者里，便携版**看不见**，等于白装。
rem    3) 用系统 Python 装出来的是匹配系统版本的轮子；便携运行时是 3.12，
rem       带 C 扩展的包版本不匹配会 import 失败。这一点现在会明确提示。
rem ============================================================
title XLLY 依赖安装
setlocal EnableExtensions
cd /d "%~dp0"

rem ── 1) 找一个「带 pip」的解释器 ──────────────────────────────
rem embed 版没有 pip，必须排除；也不要因为盘上有它就选中它。
set "PYEXE="
where python >nul 2>nul && set "PYEXE=python"
if not defined PYEXE (py -3 --version >nul 2>nul && set "PYEXE=py")
if not defined PYEXE (
  echo [!!] 找不到可用的 Python。
  echo      注意：U 盘自带的 runtime\winpython 是官方 embed 版，**不含 pip**，
  echo      没法用它装依赖。请先在系统上装一个官方 Python，再重跑本脚本。
  pause
  exit /b 1
)
"%PYEXE%" -m pip --version >nul 2>nul
if errorlevel 1 (
  echo [!!] %PYEXE% 没有可用的 pip，无法安装依赖。
  pause
  exit /b 1
)

rem ── 2) 目标必须是便携运行时真正会读的那一份 ──────────────────
set "TARGET=%~dp0..\runtime\py-libs"
echo [..] 解释器  ：%PYEXE%
echo [..] 目标目录：%TARGET%
echo       ^(便携运行时靠 runtime\winpython\python312._pth 里的 ..\py-libs 读取，
echo        所以必须装在 U 盘根这一份；harness 内的 runtime\py-libs 它看不到^)
echo [..] 将安装  ：fastapi / uvicorn / websockets / textual
echo.
echo [..] 提示：便携运行时是 Python 3.12。要装带 C 扩展的包（pillow / pypdf /
echo     pydantic_core 之类），请显式指定目标版本，否则会装成与便携版不匹配的轮子：
echo       "%PYEXE%" -m pip install --target "%TARGET%" --python-version 3.12 --only-binary=:all: 包名
echo.

"%PYEXE%" -m pip install --upgrade --target "%TARGET%" -r requirements.txt
if errorlevel 1 (
  echo.
  echo [!!] 安装失败，检查网络后重跑本文件。
  pause
  exit /b 1
)

echo.
echo [ok] 完成。现在可以运行：
echo      xlly.bat  然后选 2（高级 TUI）或 3（Web 工作台）
echo.
echo [ok] 依赖已放进 U 盘，换别的电脑无需再装。
pause
exit /b 0
