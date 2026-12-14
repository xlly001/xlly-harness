@echo off
rem ============================================================
rem  XLLY 回归测试入口（Windows）
rem  本文件以 GBK 保存：CMD 按系统代码页解析批处理，
rem  存 UTF-8 会把中文当乱码甚至当命令执行。
rem
rem  [2026-10-04 fix] xlly.bat 的「跑回归测试」菜单项一直在 call 本文件，
rem  但本文件从来不存在 —— 于是静默降级成 compileall，等于根本没测。
rem  现在补上：真正的清单在 tests\run_quick.py（Windows/POSIX 共用一份），
rem  本脚本只负责找到解释器再交给它，自己不维护测试列表（避免清单漂移——
rem  这正是 ws.go 终端端点踩过的坑）。
rem
rem  用法：
rem    run_tests.bat            快组（约 20 秒）
rem    run_tests.bat --full     追加真实模型自检（慢、会产生费用）
rem ============================================================
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
rem [2026-11-09 fix] Deps live in <root>\runtime\py-libs, not
rem xlly-harness\runtime\py-libs (absent); same rule as xlly.bat. Only affects
rem the system-Python fallback (the portable runtime ignores PYTHONPATH).
set "LIBS=%~dp0..\runtime\py-libs"
if not defined PYTHONPATH (set "PYTHONPATH=%~dp0;%LIBS%") else (set "PYTHONPATH=%~dp0;%LIBS%;%PYTHONPATH%")

rem [2026-10-18] 测试数据根：默认用沙箱（见下），绝不直接写盘上的 data/。
rem [2026-10-18 修] 回归不再写真实 data\：一次性沙箱根（放 runtime\tmp，绝不在代码树里），
rem 只播种 配置/解锁表/历史/用量 —— cost_digest 要靠真实历史才生成得出决策页。
rem 想跑真实数据根：set XLLY_TEST_REAL_DATA=1
if not "%XLLY_TEST_REAL_DATA%"=="1" (
  if exist "%~dp0..\runtime\tmp\xlly-testroot" rmdir /s /q "%~dp0..\runtime\tmp\xlly-testroot"
  mkdir "%~dp0..\runtime\tmp\xlly-testroot" 2>nul
  for %%F in (config.toml secrets.toml unlocked_tools.json history.db token_stats.json) do (
    if exist "%~dp0..\data\%%F" copy /y "%~dp0..\data\%%F" "%~dp0..\runtime\tmp\xlly-testroot\%%F" >nul 2>nul
  )
  if exist "%~dp0..\data\sessions" xcopy /E /I /Q /Y "%~dp0..\data\sessions" "%~dp0..\runtime\tmp\xlly-testroot\sessions" >nul 2>nul
  if exist "%~dp0..\data\personas" xcopy /E /I /Q /Y "%~dp0..\data\personas" "%~dp0..\runtime\tmp\xlly-testroot\personas" >nul 2>nul
  set "XLLY_DATA=%~dp0..\runtime\tmp\xlly-testroot"
  echo [*] 测试数据根（沙箱）：%~dp0..\runtime\tmp\xlly-testroot
)

set "PYEXE="
if exist "runtime\winpython\python.exe" set "PYEXE=runtime\winpython\python.exe"
if not defined PYEXE if exist "..\runtime\winpython\python.exe" set "PYEXE=..\runtime\winpython\python.exe"
if not defined PYEXE (where python >nul 2>nul && set "PYEXE=python")
if not defined PYEXE (
  echo [!!] 找不到 Python 3.10+，也没有盘上自带的运行时。
  echo      装官方 Python，或把便携运行时放进 runtime\winpython\
  pause
  exit /b 1
)

echo [*] 解释器：%PYEXE%
"%PYEXE%" tests\run_quick.py %*
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" echo [!!] 有测试失败（退出码 %RC%）
if "%RC%"=="0" echo [ok] 全部测试通过

rem 直接双击时窗口会一闪而过；被 xlly.bat 调用时它自己会 pause，这里不重复打扰。
echo %cmdcmdline% | find /i "%~nx0" >nul && pause
exit /b %RC%
