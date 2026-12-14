@echo off
rem ============================================================
rem  XLLY safe restart launcher (Windows)
rem  Materialized from xlly_harness/platforms/win/launcher.bat
rem  The AGENT_DIR / DATA_DIR / PYTHON / PORT / LOG_DIR / LIBS fields
rem  below are filled at runtime by WindowsAdapter.ensure_launcher().
rem  Do NOT add a placeholder token inside these comments: the
rem  renderer does plain string substitution and would rewrite it.
rem
rem  ASCII-only on purpose: cmd.exe reads .bat with the OEM code
rem  page, so non-ASCII here would show up as mojibake.
rem
rem  Replaces the old POSIX-only "setsid nohup bash restart_server.sh",
rem  which could never work on Windows, and the earlier
rem  "start "" /min cmd /c xlly.bat" which merely opened the
rem  interactive menu (and blocked on `choice`) instead of restarting.
rem ============================================================
setlocal EnableExtensions
chcp 65001 >nul 2>&1

set "AGENT_DIR=@AGENT_DIR@"
set "DATA_DIR=@DATA_DIR@"
set "PY=@PYTHON@"
set "PORT=@PORT@"
set "LOG_DIR=@LOG_DIR@"
set "LIBS=@LIBS_DIR@"

set "XLLY_DATA=%DATA_DIR%"
set "XLLY_PORT=%PORT%"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
rem [2026-10-22 FIX] Unbuffered stdout: the backend log is a redirect target,
rem so Python would block-buffer it and a crash/kill would lose every line.
set "PYTHONUNBUFFERED=1"
set "PYTHONPATH=%AGENT_DIR%;%LIBS%;%PYTHONPATH%"

rem [2026-10-22 FIX] Do NOT inherit the OLD backend's owner pid.
rem XLLY_PARENT_PID points at the TUI/CLI that started the previous server.
rem A restarted server is a successor, not that client's child: if it inherits
rem this var its parent watchdog sees the stale pid die and silently
rem os._exit(0) 5-17s after restart (the "self-restart does nothing" bug).
rem The reconnecting client takes ownership explicitly via
rem POST /v1/server/parent.
set "XLLY_PARENT_PID="

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%" >nul 2>&1
set "LOG=%LOG_DIR%\restart.log"
set "SERVER_LOG=%LOG_DIR%\server.log"

rem ---- 0) self-detach from the caller's process tree ----------------
rem [2026-10-22 FIX] This launcher is spawned by the server via Popen with
rem DETACHED_PROCESS, which detaches the *console* but NOT the process
rem tree. The kill step below uses "taskkill /T" (whole tree), so the
rem launcher used to kill ITSELF right after printing [kill]: steps 3/4/5
rem never ran and the service stayed down until the watchdog retried it
rem (measured ~2 minutes of "TUI cannot connect").
rem
rem Re-spawn through "start" once: the child's parent is the cmd that is
rem about to exit, so a later tree-kill from the server cannot reach it.
if not defined XLLY_RELAUNCHED (
    set "XLLY_RELAUNCHED=1"
    start "" /min cmd /c "%~f0"
    exit /b 0
)


echo === restart start %DATE% %TIME% ===>>"%LOG%"
echo agent=%AGENT_DIR% data=%DATA_DIR% port=%PORT% py=%PY%>>"%LOG%"

rem ---- 1) kill whatever still listens on the service port -------------
rem netstat line: " TCP  127.0.0.1:8765  0.0.0.0:0  LISTENING  1234"
rem token 5 is the PID; /T kills the child tree too.
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":%PORT%" ^| findstr "LISTENING"') do (
  echo [kill] pid %%p holding port %PORT%>>"%LOG%"
  taskkill /PID %%p /T /F >>"%LOG%" 2>&1
)

rem give the OS a moment to release the socket
ping -n 3 127.0.0.1 >nul 2>&1

rem ---- 2) start a fresh server, detached from this console ------------
rem "start" is a cmd builtin: the server keeps running after this
rem launcher (and the parent agent) exit. Readiness is NOT probed here;
rem the agent-side watchdog (boot.resume.spawn_retry_watchdog) owns the
rem "is it really back" judgement and will retry this launcher if not.
rem
rem [2026-10-22 FIX] stdout/stderr go to %LOG_DIR%\server.log instead of a
rem hidden new console. The old form lost every startup message and every
rem traceback ("start "" /min "%PY%" -m ..." opens a console nobody sees),
rem which is why the silent self-exit left zero evidence. Redirecting through
rem an explicit "cmd /c" keeps the quoting correct for paths with spaces;
rem verified: the log file is created and receives the backend's output.
cd /d "%AGENT_DIR%"
echo [launch] %PY% -m xlly_harness.server.app>>"%LOG%"
start "" /min cmd /c ""%PY%" -m xlly_harness.server.app >>"%SERVER_LOG%" 2>&1"

echo === restart dispatched %DATE% %TIME% ===>>"%LOG%"
endlocal
exit /b 0