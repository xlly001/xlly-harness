#!/usr/bin/env bash
# XLLY portable launcher (Linux desktop)
cd "$(dirname "$0")/.." || exit 1
export PYTHONUTF8=1
# [2026-11-09 fix] 盘上自带运行时优先，与 launchers/start-linux.sh 同一顺序。
# 此前只认系统 python3：只有商店假壳的机器上必失败，而盘上 runtime/linux 明明可用。
PY=""
for c in runtime/linux/bin/python3.12 runtime/linux/bin/python3; do
  [ -f "$c" ] || continue
  "$c" -c 'import sys' >/dev/null 2>&1 || continue
  PY="$c"; break
done
if [ -z "$PY" ]; then
  for c in python3 python3.13 python3.12 python3.11 python3.10; do
    cand="$(command -v "$c" 2>/dev/null)" || continue
    case "$cand" in */WindowsApps/*) continue ;; esac
    "$cand" -c 'import sys' >/dev/null 2>&1 || continue
    PY="$cand"; break
  done
fi
if [ -z "$PY" ]; then
  echo "[!!] python3 not found (bundled runtime/linux and system python3 both unusable)."
  echo "     Install via your package manager (apt/dnf/pacman)."
  exit 1
fi
exec "$PY" boot/bootstrap.py "$@"
