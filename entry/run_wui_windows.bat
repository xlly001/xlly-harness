@echo off
setlocal EnableExtensions
chcp 65001 >nul

rem XLLY wui（Windows 全屏工作台）
rem
rem [2026-10-01] 原版直接调 `python`，没装 Python 的机器上必失败。
rem 现改为走 boot\bootstrap.py 统一入口。
rem [2026-11-09 fix] 顺序：盘上 runtime\winpython -> 系统 python -> py -3，
rem 与 run_windows.bat / xlly.bat / start-linux.sh 一致。

set TERM=xterm-256color
set COLORTERM=truecolor
set PYTHONUTF8=1
cd /d "%~dp0.."

set "PYEXE="
rem [2026-11-09 fix] Portable runtime first, same order as run_windows.bat /
rem xlly.bat / start-linux.sh (runtime\winpython -> system python -> py -3).
if exist "runtime\winpython\python.exe" set "PYEXE=runtime\winpython\python.exe"
if not defined PYEXE if exist "..\runtime\winpython\python.exe" set "PYEXE=..\runtime\winpython\python.exe"
if not defined PYEXE (
  where python >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
  py -3 --version >nul 2>nul && for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)"') do set "PYEXE=%%i"
)
if not defined PYEXE (
  echo [!!] 未找到 Python。
  echo      1^) 装官方 Python: https://www.python.org/downloads/windows/
  echo      2^) 或把便携运行时放进 runtime\winpython\（本 U 盘出厂应已带）
  pause
  exit /b 1
)

"%PYEXE%" boot\bootstrap.py --mode wui %*
