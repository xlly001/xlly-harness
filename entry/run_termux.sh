#!/data/data/com.termux/files/usr/bin/sh
# XLLY portable launcher (Android/Termux)
# Termux 无 /usr/bin，shebang 必须指向 Termux 前缀；习惯上用 `bash entry/run_termux.sh` 调起
cd "$(dirname "$0")/.." || exit 1
export PYTHONUTF8=1
exec python boot/bootstrap.py "$@"
