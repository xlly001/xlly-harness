#!/usr/bin/env bash
# 把可选依赖装进 U 盘（Linux / macOS）
#
# 装到 runtime/py-libs 后，这个 U 盘插到别的机器（同平台）就不需要再装。
# 用法：bash xlly_deps.sh

set -u
# [2026-10-15 修·实跑发现] 原来 `cd "$(dirname "$0")"` 之后用 `./runtime/...`，
# 那是 `xlly-harness/runtime/...` —— 而盘上真正的依赖隔离目录是**盘根**的
# `runtime/py-libs`（`xlly.sh:29` 用的就是那个）。Windows 侧 `xlly_deps.bat`
# 早已修成 `%~dp0..\runtime\py-libs` 并写明「harness 内的它看不到」，
# Linux/macOS 这里没跟上 → 装完仍然 import 不到。
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
export PYTHONUTF8=1

# 找解释器：盘上自带 > 系统
PY=""
case "$(uname -s 2>/dev/null)" in
  Darwin) RT="$ROOT/runtime/macos/bin/python3" ;;
  *)      RT="$ROOT/runtime/linux/bin/python3" ;;
esac
if [ -x "$RT" ] && "$RT" -c 'pass' >/dev/null 2>&1; then
  PY="$RT"
else
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
  done
fi
[ -n "$PY" ] || { echo "[ERROR] 找不到 Python 3.10+"; exit 1; }

# 依赖清单在代码目录里（盘根可能没有）
REQ="$HERE/requirements.txt"
[ -f "$REQ" ] || REQ="$ROOT/requirements.txt"

echo "[..] 目标目录：$ROOT/runtime/py-libs （盘根，跟着 U 盘走，换机器不用重装）"
echo "[..] 依赖清单：$REQ"
echo

if "$PY" -m pip install --upgrade --target "$ROOT/runtime/py-libs" -r "$REQ"; then
  echo
  echo "[ok] 完成。装进的是**盘根** runtime/py-libs（与 xlly.sh 的 PYTHONPATH 一致）。"
else
  echo
  echo "[!!] 安装失败，检查网络后重跑本脚本。"
  exit 1
fi
