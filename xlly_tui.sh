#!/usr/bin/env bash
# XLLY 高级 TUI（Claude Code 风格命令行）
#
# [2026-10-02 改] 原来这里启动的是 Textual 全屏分栏界面 —— 方向错了。
# 用户要的是 Claude Code 那种「精致的命令行」，不是 htop 式全屏接管。
#
# [2026-10-08 fix] 上一版有两个 bug，导致「高级 TUI」名不副实：
#   1) `export XLLY_STYLE="${XLLY_STYLE:-claude}"` 只在变量为空时才赋 claude ——
#      调用方（或父 shell）已经设过 XLLY_STYLE 时它**永远不会**变成 claude，
#      注释里说的「显式打开 Claude 风格」根本没生效。
#   2) 只固定了风格，没固定入口：bootstrap 在桌面有 TTY 且 wui 可用时会挑 wui
#      （全屏分栏），和本文件头「Claude 风格命令行」的承诺不一致。
# 现在两处都显式固定：
#   XLLY_STYLE=claude  —— 渲染层（cli/toolstyle.py）走 Claude 紧凑风格
#   XLLY_UI=repl       —— repl 是行式/Claude 风格入口；wui / tui_textual 是全屏界面，
#                         不属于本脚本。想要全屏请直接跑 `bash xlly.sh base`（或 XLLY_UI=wui）。
#
# 用法：bash xlly_tui.sh

set -u
cd "$(dirname "$0")" || exit 1
export PYTHONUTF8=1
export PYTHONPATH="$(pwd):${PYTHONPATH:-}"

# ── Claude 风格开关（渲染层读它决定工具调用怎么画）──
# 显式覆盖：默认就是 claude，但调用方设了 classic 时本入口也要纠正过来。
export XLLY_STYLE="claude"
# 入口固定为 repl：本脚本承诺的是「Claude 风格命令行」，不是 Textual 全屏。
export XLLY_UI="repl"
export XLLY_TUI_MODE="advanced"

# 高级模式的一些观感开关
export XLLY_ANIM="${XLLY_ANIM:-on}"

echo "[..] 高级 TUI（Claude 风格命令行）"
echo "     风格开关 XLLY_STYLE=$XLLY_STYLE（classic = 旧版多行参数）"
echo "     入口 XLLY_UI=$XLLY_UI（本脚本固定走 repl 行式界面）"
echo

# 复用主入口的 base 分支，保证数据目录/解释器选择逻辑完全一致
exec bash ./xlly.sh base "$@"
