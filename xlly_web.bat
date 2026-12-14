@echo off
rem ============================================================
rem  XLLY Web 工作台启动器（Windows）
rem  本文件以 GBK 保存：CMD 按系统代码页解析批处理。
rem
rem  [2026-10-04 改] 本项目决定**只保留 xlly-saas 一套 Web**
rem  （Vue 3 + Go 网关，默认 8780）。原先这里走的是双轨自研界面：
rem    · FastAPI 版 xlly_harness.webapp（8766）
rem    · 零依赖 stdlib 版 xlly_harness.web 的 static 页面（8765）
rem  这两套已删除，能力全部并进 saas（本轮新增了 工作流 / 定时任务 / 日志
rem  三页，其余缺口见 xlly-saas/README.md）。所以这里改为拉起 saas 网关。
rem
rem  顺带说明原双轨为什么本来就跑不起来：便携运行时所在盘上**没有装
rem  fastapi/uvicorn**（runtime/py-libs 里没有），第 23 行那个 import 检查
rem  永远失败 -> 一直走 stdlib 分支。也就是说 FastAPI 那套在这台机器上
rem  从来没有真正启用过。
rem ============================================================
title XLLY Web
setlocal EnableExtensions
cd /d "%~dp0"

set "SAAS_GW=%~dp0..\xlly-saas\gateway"
if not exist "%SAAS_GW%\start-windows.bat" (
  echo [!!] 找不到 saas 网关启动脚本：
  echo      %SAAS_GW%\start-windows.bat
  echo.
  echo      xlly-saas 是现在唯一的 Web 控制台。请确认 U 盘目录完整，
  echo      或改用：xlly-saas\gateway\start-windows.bat
  pause
  exit /b 1
)

echo [..] Web 控制台已统一为 xlly-saas（Vue + Go 网关）
call "%SAAS_GW%\start-windows.bat"
exit /b %ERRORLEVEL%
