@echo off
rem ============================================================
rem  XLLY Advanced TUI (Claude Code style command line)
rem
rem  Was: Textual full-screen split view  -- wrong direction.
rem  Now: same repl as the basic TUI, but with the Claude-style
rem       switch forced on (tools on one line, restrained color).
rem  ASCII-only on purpose (cmd.exe mis-parses non-ASCII in .bat).
rem ============================================================
chcp 65001 >nul
title XLLY Advanced TUI
setlocal EnableExtensions
cd /d "%~dp0"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
rem [2026-11-09 fix] Same rule as xlly.bat: deps live in <root>\runtime\py-libs
rem (xlly-harness\runtime\py-libs does not exist); pin XLLY_DATA to <root>\data.
if not defined XLLY_DATA if exist "%~dp0..\data\config.toml" set "XLLY_DATA=%~dp0..\data"
set "LIBS=%~dp0..\runtime\py-libs"
if not defined PYTHONPATH (set "PYTHONPATH=%~dp0;%LIBS%") else (set "PYTHONPATH=%~dp0;%LIBS%;%PYTHONPATH%")

rem Claude-style switch
if not defined XLLY_STYLE set "XLLY_STYLE=claude"
set "XLLY_TUI_MODE=advanced"

rem [2026-11-09 fix] Portable runtime is one level up (<root>\runtime\winpython).
rem This file used to probe xlly-harness\runtime\winpython (absent), so a
rem double-click always fell back to system Python.
set "PYEXE="
if exist "%~dp0..\runtime\winpython\python.exe" set "PYEXE=%~dp0..\runtime\winpython\python.exe"
if not defined PYEXE (where python >nul 2>nul && set "PYEXE=python")
if not defined PYEXE (
  echo [ERROR] Python 3.10+ not found.
  pause
  exit /b 1
)

echo [..] Advanced TUI (Claude-style command line)
echo      XLLY_STYLE=%XLLY_STYLE%   (classic = old multi-line args)
echo.

rem [2026-11-09 fix] Forward args and stop swallowing the exit code
rem (same contract as xlly.bat).
"%PYEXE%" -m xlly_harness.boot.bootstrap %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" if "%~1"=="" pause
exit /b %RC%
