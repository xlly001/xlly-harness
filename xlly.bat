@echo off
rem ============================================================
rem  XLLY 总入口（Windows）
rem  无参数 -> 菜单；带参数 -> 直接执行
rem      xlly.bat base|tui|web|deps|restart|test|list
rem  本文件以 GBK 保存：CMD 按系统代码页解析批处理，
rem  存 UTF-8 会把中文当乱码甚至当命令执行。
rem ============================================================
title XLLY
setlocal EnableExtensions
cd /d "%~dp0"

rem [2026-10-02 fix] 便携版的数据在上一级（xlly-portable\data）。
rem 不指过去的话，bootstrap 只认同级 data\，会回落 C:\Users\<你>\.xlly_harness
rem —— 表现就是「key 读不到、模型变回默认 gpt-4o-mini」。
if not defined XLLY_DATA if exist "%~dp0..\data\config.toml" set "XLLY_DATA=%~dp0..\data"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
rem [2026-10-15 修·实跑发现] 原来指向 %~dp0runtime\py-libs（xlly-harness 内的
rem 历史误装目录）。盘上真正的依赖目录是盘根 runtime\py-libs ——
rem xlly_deps.bat / xlly.sh / xlly_deps.sh 都是这个口径，只有这里没跟上，
rem 而「系统 Python 兜底」时它才会生效（便携运行时会忽略 PYTHONPATH）。
set "LIBS=%~dp0..\runtime\py-libs"
if not defined PYTHONPATH (set "PYTHONPATH=%~dp0;%LIBS%") else (set "PYTHONPATH=%~dp0;%LIBS%;%PYTHONPATH%")

set "PYEXE="
rem [2026-11-14 fix F3] 解释器由上一层（启动-Windows.bat）决定，本层不再重探 PATH。
rem 契约：上层把已验过的绝对路径放进 XLLY_PY 传下来；本层只做一次 -c 复核，
rem 复核不过才退回本地兜底（盘上运行时 -> PATH），且每个候选都必须过 3.10 闸门。
rem 旧行为「进菜单重探」的后果：上层探到的绝对路径在这里丢掉，字面量 python
rem 重新按 PATH 顺序解析，多版本机器上会落到第一个命中（可能是 3.9）。
if defined XLLY_PY (
  "%XLLY_PY%" -c "import sys;sys.exit(sys.version_info[0]*100+sys.version_info[1]<310)" >nul 2>nul && set "PYEXE=%XLLY_PY%"
)
rem [2026-10-04 fix] 便携运行时在上一层：xlly-portable\runtime\winpython。
rem 路径改绝对（%~dp0 结尾自带反斜杠）：菜单/检查里显示的才是真正被采用的那个。
if not defined PYEXE if exist "%~dp0runtime\winpython\python.exe" call :try_py "%~dp0runtime\winpython\python.exe"
if not defined PYEXE if exist "%~dp0..\runtime\winpython\python.exe" call :try_py "%~dp0..\runtime\winpython\python.exe"
if not defined PYEXE for /f "delims=" %%P in ('where python 2^>nul') do if not defined PYEXE call :try_py "%%~P"
goto :py_done

:try_py
set "CAND=%~1"
rem WindowsApps 命中 = 微软商店别名桩：where 看得见，真跑返回 9009。
if not "%CAND%"=="%CAND:WindowsApps=%" goto :eof
"%CAND%" -c "import sys;sys.exit(sys.version_info[0]*100+sys.version_info[1]<310)" >nul 2>nul || goto :eof
set "PYEXE=%CAND%"
goto :eof
:py_done

if "%~1"=="" goto :menu
if /i "%~1"=="base"    goto :base
if /i "%~1"=="tui"     goto :tui
if /i "%~1"=="web"     goto :web
if /i "%~1"=="deps"    goto :deps
if /i "%~1"=="restart" goto :restart
if /i "%~1"=="test"    goto :test
if /i "%~1"=="list"    goto :list
if /i "%~1"=="cli"     goto :cli
rem [2026-10-20] CLI subcommand pass-through (xlly run/sessions/switch/...).
rem Without this layer, USB users must type: python -m xlly_harness.cli.repl run ...
if /i "%~1"=="run"       goto :cmd
if /i "%~1"=="sessions"  goto :cmd
if /i "%~1"=="switch"    goto :cmd
if /i "%~1"=="init"      goto :cmd
if /i "%~1"=="doctor"    goto :cmd
if /i "%~1"=="model"     goto :cmd
if /i "%~1"=="config"    goto :cmd
if /i "%~1"=="sync"      goto :cmd
if /i "%~1"=="web"       goto :cmd
if /i "%~1"=="update"    goto :cmd
if /i "%~1"=="support"   goto :cmd
if /i "%~1"=="version"   goto :cmd
if /i "%~1"=="help"      goto :cmd
if /i "%~1"=="--version" goto :cmd
if /i "%~1"=="-V"        goto :cmd
if /i "%~1"=="-h"        goto :cmd
if /i "%~1"=="--help"    goto :cmd
if /i "%~1"=="-p"        goto :cmd
if /i "%~1"=="--prompt"  goto :cmd
echo 未知命令：%~1
echo 用法：xlly.bat base^|tui^|web^|deps^|restart^|test^|list^|run^|sessions^|switch^|init^|doctor^|model^|config^|sync^|web^|update^|support^|version^|help
exit /b 1

:menu
cls
echo ============================================
echo   XLLY 控制台
echo ============================================
if defined PYEXE (echo   Python: %PYEXE%) else (echo   Python: 未找到)
echo   目录:   %~dp0
echo --------------------------------------------
rem ── [2026-10-05] 服务状态：菜单里直接能看到谁在跑，不必点进去才知道 ──
set "AGENT_ST=未运行"
set "GW_ST=未运行"
set "PROBE=%~dp0..\xlly-saas\gateway\probe.py"
if not defined PYEXE goto :probe_done
if not exist "%PROBE%" goto :probe_missing
"%PYEXE%" "%PROBE%" "http://127.0.0.1:8765/api/status" >nul 2>nul
if errorlevel 2 (set "AGENT_ST=被其它程序占用") else if errorlevel 1 (set "AGENT_ST=未运行") else set "AGENT_ST=运行中"
"%PYEXE%" "%PROBE%" "http://127.0.0.1:8780/healthz" >nul 2>nul
if errorlevel 2 (set "GW_ST=被其它程序占用") else if errorlevel 1 (set "GW_ST=未运行") else set "GW_ST=运行中"
goto :probe_done
:probe_missing
rem 探测脚本缺失时如实显示「未知」。python 打不开脚本的退出码也是 2，
rem 直接交给下面的 errorlevel 判断会假报「被其它程序占用」（2026-10-28 修）。
set "AGENT_ST=未知"
set "GW_ST=未知"
:probe_done
echo   服务:   agent(8765) %AGENT_ST% ^| 网关(8780) %GW_ST%
echo --------------------------------------------
echo   1) 基础命令行 CLI（零依赖）
echo   2) 全屏 TUI（opencode 式，备用屏幕）
echo   3) Web 工作台（浏览器）        ^<- 网关 %GW_ST%
echo   4) 安装/更新依赖到 U 盘
echo   5) 重启后端服务
echo   6) 跑回归测试
echo   7) 列出所有子脚本
echo   8) 切换模型（云端/本地）
echo   0) 退出
echo --------------------------------------------
choice /c 123456780 /n /m "请选择 [0-8]: "
if errorlevel 9 goto :quit
if errorlevel 8 goto :model_switch
if errorlevel 7 goto :list
if errorlevel 6 goto :test
if errorlevel 5 goto :restart
if errorlevel 4 goto :deps
if errorlevel 3 goto :web
if errorlevel 2 goto :tui
if errorlevel 1 goto :base

:model_switch
rem [2026-11-07] 8) 切换模型：云端（目录/自定义）与本地 janas .jns 同一张清单，
rem 按编号或名字选；--restart 会重启本地推理服务（janas 不支持热换模型）。
if not defined PYEXE (
  echo [ERROR] no Python 3.10+ found.
  pause ^& exit /b 1
)
"%PYEXE%" -m xlly_harness.cli.repl model switch
pause
goto :menu

:cli
rem [2026-10-11] explicit CLI entry: xlly cli always starts the line-mode CLI
rem (the basic repl), never the browser WUI. xlly with no args -> this too.
if not defined PYEXE (
  echo [ERROR] no Python 3.10+ found.
  pause ^& exit /b 1
)
"%PYEXE%" -m xlly_harness.cli.repl
goto :after

:cmd
rem [2026-10-20] Hand every original argument to the CLI facade.
rem %* keeps argv intact, so subcommand + options pass through unchanged.
if not defined PYEXE (
  echo [ERROR] no Python 3.10+ found.
  pause ^& exit /b 1
)
"%PYEXE%" -m xlly_harness.cli.repl %*
goto :after

:base
if not defined PYEXE (
  echo [错误] 找不到 Python 3.10+，也没有盘上自带的运行时。
  pause & exit /b 1
)
"%PYEXE%" -m xlly_harness.boot.bootstrap
goto :after

:tui
rem [2026-11-14 fix F3] 原来这里直接 "%PYEXE%" -c ...：PYEXE 为空时 cmd 报
rem 「'"' 不是内部或外部命令」，然后一路跌到 :base，用户看到的是莫名失败。
rem 补上与 :base 同一条守卫（同一句文案，不新增用户可见文本）。
if not defined PYEXE (
  echo [错误] 找不到 Python 3.10+，也没有盘上自带的运行时。
  pause & exit /b 1
)
rem [2026-10-20] 全屏 TUI v2（opencode 式布局）。XLLY_TUI=legacy 可强制旧版。
if /i "%XLLY_TUI%"=="legacy" goto :tui_legacy
"%PYEXE%" -c "import xlly_harness.cli.tui_entry" >nul 2>nul
if errorlevel 1 goto :tui_legacy
"%PYEXE%" -m xlly_harness.cli.tui_entry
if not errorlevel 1 goto :after
echo.
echo [!!] TUI v2 启动失败（上方错误即原因），回退旧 TUI。
echo.
:tui_legacy
"%PYEXE%" -c "import xlly_harness.cli.tui_native2" >nul 2>nul
if errorlevel 1 (
  echo [!!] 找不到可用的全屏 TUI，回退基础命令行模式。
  timeout /t 2 >nul
  goto :base
)
"%PYEXE%" -m xlly_harness.cli.tui_native2
if not errorlevel 1 goto :after
echo.
echo [!!] TUI 异常退出（上方错误即原因）。先落回基础命令行，界面保证可用。
echo.
"%PYEXE%" -m xlly_harness.boot.bootstrap
goto :after
"%PYEXE%" -m xlly_harness.boot.bootstrap
goto :after

:web
call xlly_web.bat
goto :after

:deps
call xlly_deps.bat
goto :menu

:restart
if exist restart_server.bat (
  call restart_server.bat
) else (
  echo [..] 没有 restart_server.bat，改用 python 模块触发重连。
  if defined PYEXE "%PYEXE%" -c "from xlly_harness.boot import resume; resume.request_reconnect(); print('[ok] 已请求重连')"
)
pause
goto :menu

:test
if exist run_tests.bat (
  call run_tests.bat
) else (
  if defined PYEXE "%PYEXE%" -m compileall -q xlly_harness && echo [ok] 语法编译通过
)
pause
goto :menu

:list
echo 本目录下的脚本：
dir /b *.bat *.sh 2>nul
pause
goto :menu

:after
rem [2026-10-15 修·实跑发现] 捕获真实退出码：原来无条件 `exit /b 0`，
rem 上层（launchers/xlly.cmd、启动-Windows.bat）永远拿到 0 —— 失败被伪装成成功。
set "RC=%ERRORLEVEL%"
if errorlevel 1 if "%~1"=="" pause
rem [2026-10-28] 必须显式跳到 :end，否则会顺落进 :quit 把 RC 清成 0
goto :end

:quit
rem [2026-10-28] choice 把 "0" 映射成 errorlevel 8；退出要回 0，不是回 8。
set "RC=0"
goto :end

:end
if not defined RC set "RC=%ERRORLEVEL%"
endlocal & exit /b %RC%
