#!/bin/bash
# XLLY portable launcher (macOS). Double-click opens Terminal.app.
# 注意：FAT32 分区可能不带执行位，若双击无效请改用 `bash entry/run_macos.command`
cd "$(dirname "$0")/.." || exit 1
export PYTHONUTF8=1
# [2026-11-09 fix] 盘上 runtime/macos 优先，然后 brew，再系统 python3
# —— 与 start-macos.sh 同一顺序；系统自带 3.9 低于 3.10 下限。
PY=""
for c in runtime/macos/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  command -v "$c" >/dev/null 2>&1 || [ -f "$c" ] || continue
  "$c" -c 'import sys' >/dev/null 2>&1 || continue
  PY="$c"; break
done
if [ -z "$PY" ]; then
  echo "[!!] python3 not found. Install Xcode Command Line Tools: xcode-select --install"
  echo "     or: brew install python@3.12"
  exit 1
fi
exec "$PY" boot/bootstrap.py "$@"
