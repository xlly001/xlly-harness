@echo off
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title XLLY SSH 隧道启动

rem ============================================================
rem  XLLY SSH 隧道启动器（本机在内网 / 无外网时使用）
rem
rem  原理：本机只管界面，agent 本体跑在 B 机（有外网那台）上。
rem        SSH 把 B 机的 8765 端口映射到本机，界面照常跑。
rem        API 调用发生在 B 机，所以天然走 B 机的外网。
rem
rem  前提（B 机需满足）：
rem    1. B 机已跑起 agent：插本 U 盘双击 entry\run_windows.bat，
rem       或 python run_server.py
rem    2. B 机开着 SSH 服务（Windows：设置-应用-可选功能-添加 OpenSSH 服务器）
rem ============================================================

set "USB=%~dp0"
if "%USB:~-1%"=="\" set "USB=%USB:~0,-1%"
set "CFG=%USB%\.ssh-last"
set "PORT=8765"

cls
echo ============================================================
echo   XLLY  SSH 隧道启动（本机无外网，经 B 机出网）
echo ============================================================
echo.
echo   本机：只跑界面         B 机：跑 agent + 出网
echo.

rem ---- 读取上次填过的 HOST / USER ----
set "LAST_HOST="
set "LAST_USER="
if exist "%CFG%" for /f "usebackq tokens=1,* delims==" %%a in ("%CFG%") do set "LAST_%%a=%%b"

set "SSH_HOST="
set "SSH_USER="
if defined LAST_HOST (set /p "SSH_HOST=B机 IP [上次 %LAST_HOST%，回车沿用]: ") else set /p "SSH_HOST=B机 IP: "
if not defined SSH_HOST set "SSH_HOST=%LAST_HOST%"
if not defined SSH_HOST (
  echo [错误] 没填 B 机 IP。
  pause & exit /b 1
)

if defined LAST_USER (set /p "SSH_USER=登录用户名 [上次 %LAST_USER%，回车沿用]: ") else set /p "SSH_USER=登录用户名: "
if not defined SSH_USER set "SSH_USER=%LAST_USER%"
if not defined SSH_USER (
  echo [错误] 没填用户名。
  pause & exit /b 1
)

rem ---- 记住，下次免输（用户名与 IP 不敏感，密码从不落盘）----
> "%CFG%" echo HOST=%SSH_HOST%
>> "%CFG%" echo USER=%SSH_USER%

rem ---- 前置检查 ----
where ssh >nul 2>nul
if not !errorlevel!==0 (
  echo [错误] 未找到 ssh.exe
  echo         Win10+：设置 - 应用 - 可选功能 - 添加功能 - OpenSSH 客户端
  pause & exit /b 1
)

netstat -ano | findstr /C:":%PORT% " | findstr LISTENING >nul 2>&1
if !errorlevel!==0 (
  echo [警告] 本机 %PORT% 端口已被占用（可能是本机也在跑 agent）。
  echo         隧道会起不来，建议先关掉本机 agent 再试。
  echo.
  pause
)

echo.
echo [1/3] 建立 SSH 隧道 ...
echo       新开的那个窗口会要求输入 B 机密码；输完后「别关它」，它就是隧道本体。
start "XLLY-SSH-Tunnel (请勿关闭)" cmd /k "ssh -N -L %PORT%:127.0.0.1:%PORT% %SSH_USER%@%SSH_HOST%"

echo [2/3] 等隧道就绪（最多 30 秒）...
set /a N=0
:WAIT
set /a N+=1
timeout /t 1 >nul
curl -s -m 2 -o nul "http://127.0.0.1:%PORT%/v1/status" 2>nul
if !errorlevel!==0 goto READY
if !N! LSS 30 goto WAIT

echo.
echo [!!] 30 秒内隧道没通，逐项排查：
echo      1. B 机的 agent 起来了吗（B 机上 curl 127.0.0.1:8765/v1/status）
echo      2. 密码输对了吗（看那个隧道窗口的报错）
echo      3. B 机防火墙允许 22 端口入站吗
echo      4. B 机 IP 填对了吗（内网 IP，不是 127.0.0.1）
pause
exit /b 1

:READY
echo       隧道已通：本机 127.0.0.1:%PORT%  ->  %SSH_USER%@%SSH_HOST%

echo [3/3] 启动界面（后端指向隧道）...
set "XLLY_SERVER=http://127.0.0.1:%PORT%"
set "PYTHONUTF8=1"

set "PYEXE="
where python >nul 2>nul && set "PYEXE=python"
if not defined PYEXE (
  py -3 --version >nul 2>nul && for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)"') do set "PYEXE=%%i"
)
if not defined PYEXE if exist "%USB%\runtime\winpython\python.exe" set "PYEXE=%USB%\runtime\winpython\python.exe"
if not defined PYEXE (
  echo [错误] 未找到 Python（含 U 盘便携运行时）。
  pause & exit /b 1
)

echo       界面用 wui 全屏工作台；想用行式界面请手动跑：
echo       "%PYEXE%" boot\bootstrap.py --mode tui
echo.
cd /d "%USB%"
"%PYEXE%" boot\bootstrap.py --mode wui

echo.
echo [提示] 界面已退出。隧道窗口还开着，不用了就手动关掉它。
pause
