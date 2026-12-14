@echo off
setlocal EnableExtensions
rem XLLY portable launcher (Windows): locate Python then hand off to boot\bootstrap.py
cd /d "%~dp0.."
set "PYTHONUTF8=1"
chcp 65001 >nul
set "PYEXE="
rem [2026-10-02] 便携优先：盘上自带运行时排在系统 Python 前面。
rem 否则会抓到宿主机系统 Python（版本/依赖不受控），
rem 表现为 portable=False、行为跟手机端对不上。
if exist "runtime\winpython\python.exe" set "PYEXE=runtime\winpython\python.exe"
if not defined PYEXE if exist "..\runtime\winpython\python.exe" set "PYEXE=..\runtime\winpython\python.exe"
if not defined PYEXE (
  where python >nul 2>nul && set "PYEXE=python"
)
if not defined PYEXE (
  py -3 --version >nul 2>nul && for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)"') do set "PYEXE=%%i"
)
if not defined PYEXE (
  echo [!!] Python 3.10+ not found.
  echo      1. Install from https://www.python.org/downloads/windows/
  echo      2. Or unzip WinPython dot into runtime\winpython\ - about 18 MB portable
  pause
  exit /b 1
)
"%PYEXE%" boot\bootstrap.py %*
