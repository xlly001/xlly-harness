#!/usr/bin/env bash
# XLLY Web 控制台启动器（Linux / macOS / Termux）
#
# [2026-10-04] 本项目**只保留 xlly-saas 一套 Web**（Vue 3 + Go 网关，默认 8780），
# 原双轨自研界面（FastAPI 8766 / stdlib 8765）已删除。
#
# [2026-10-16 收敛·单一真相] 本脚本原来把网关启动逻辑**整套抄了一遍**（约 100 行：
# 找解释器 / 起 agent / 选网关二进制 / 端口复用与回退 / 开浏览器），而且抄的是
# **旧行为**：`[ -x xlly-gateway ] || go build` —— 盘上根本没有不带扩展名的
# `xlly-gateway`（只有 `xlly-gateway.exe` 与 `dist/xlly-gateway-<os>-<arch>`），
# 于是在没装 Go 的 Linux/macOS/手机上，菜单第 3 项「Web 工作台」**必然失败**。
# 现在改为**委托** `xlly-saas/gateway/start.sh`（Windows 侧的 xlly_web.bat 早就
# 委托给 start-windows.bat 了 —— POSIX 侧这次才跟上）。它负责：
#   · 按脚本位置推盘根（不再硬编码 $HOME）
#   · 按 uname 选 dist/ 里的预编译二进制（不需要目标机装 Go）
#   · 盘上 python 优先、临时目录钉在盘内、端口复用/被占自动退到 8790、就绪后开浏览器
#
# 用法：bash xlly_web.sh [--no-browser]
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
GW="$HERE/../xlly-saas/gateway"

if [ ! -f "$GW/start.sh" ]; then
  echo "[!!] 找不到统一启动器：$GW/start.sh"
  echo "     xlly-saas 是现在唯一的 Web 控制台，请确认 U 盘目录完整。"
  exit 1
fi

# --no-browser 原样支持：转成统一启动器认的环境变量
for a in "$@"; do
  [ "$a" = "--no-browser" ] && export XLLY_NO_BROWSER=1
done

exec bash "$GW/start.sh"
