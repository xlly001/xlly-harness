#!/usr/bin/env bash
# XLLY SSH 隧道启动器（Termux / Linux 通用）
#
# 用途：本机在内网、无外网。agent 本体跑在 B 机（有外网那台）上，
#       本机只跑界面，SSH 把 B 机的 8765 端口映射过来。
#       API 调用发生在 B 机，所以天然走 B 机的外网。
#
# 前提（B 机需满足）：
#   1. B 机已跑起 agent：python run_server.py（或插 U 盘跑 entry/run_windows.bat）
#   2. B 机开着 SSH 服务
#
# 用法：
#   bash entry/run_ssh_tunnel.sh              # 交互式问 IP / 用户名
#   bash entry/run_ssh_tunnel.sh 10.1.36.42 xlly   # 直接给参数，只问密码
set -e

cd "$(dirname "$0")/.." || exit 1
ROOT="$(pwd)"
CFG="$ROOT/.ssh-last"
PORT=8765
SOCK="/tmp/xlly_tunnel_$$.sock"

LAST_HOST=""
LAST_USER=""
if [ -f "$CFG" ]; then
  # shellcheck disable=SC1090
  . "$CFG" 2>/dev/null || true
  LAST_HOST="${HOST:-}"
  LAST_USER="${USER:-}"
fi

SSH_HOST="${1:-}"
SSH_USER="${2:-}"
if [ -z "$SSH_HOST" ]; then
  printf 'B机 IP [上次 %s，回车沿用]: ' "${LAST_HOST:-无}"
  read -r SSH_HOST
  [ -z "$SSH_HOST" ] && SSH_HOST="$LAST_HOST"
fi
if [ -z "$SSH_USER" ]; then
  printf '登录用户名 [上次 %s，回车沿用]: ' "${LAST_USER:-无}"
  read -r SSH_USER
  [ -z "$SSH_USER" ] && SSH_USER="$LAST_USER"
fi
if [ -z "$SSH_HOST" ] || [ -z "$SSH_USER" ]; then
  echo "[错误] IP 和用户名都不能为空"
  exit 1
fi

# 记住 IP / 用户名（密码从不落盘）
printf 'HOST=%s\nUSER=%s\n' "$SSH_HOST" "$SSH_USER" > "$CFG"

if ! command -v ssh >/dev/null 2>&1; then
  echo "[错误] 未找到 ssh 客户端"
  [ -n "$(command -v pkg)" ] && echo "        Termux: pkg install openssh"
  exit 1
fi

cleanup() {
  if [ -S "$SOCK" ]; then
    ssh -S "$SOCK" -O exit "$SSH_USER@$SSH_HOST" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT INT TERM

echo
echo "[1/3] 建立 SSH 隧道（马上会要求输入 B 机密码）..."
# -f 后台化 / -N 不执行远程命令 / -M+ControlMaster 便于之后关闭
if ! ssh -M -S "$SOCK" -f -N \
      -o ExitOnForwardFailure=yes \
      -o ServerAliveInterval=30 \
      -L "$PORT:127.0.0.1:$PORT" "$SSH_USER@$SSH_HOST"; then
  echo "[!!] 隧道建立失败，检查密码 / B机 IP / B机 SSH 服务"
  exit 1
fi

echo "[2/3] 等隧道就绪（最多 30 秒）..."
OK=0
for _ in $(seq 1 30); do
  if curl -s -m 2 -o /dev/null "http://127.0.0.1:$PORT/v1/status"; then
    OK=1
    break
  fi
  sleep 1
done
if [ "$OK" != "1" ]; then
  echo "[!!] 30 秒内隧道没通，逐项排查："
  echo "     1. B 机的 agent 起来了吗"
  echo "     2. 密码对不对"
  echo "     3. B 机防火墙放行 22 了吗"
  exit 1
fi
echo "      隧道已通：本机 127.0.0.1:$PORT -> $SSH_USER@$SSH_HOST"

echo "[3/3] 启动界面（后端指向隧道）..."
export XLLY_SERVER="http://127.0.0.1:$PORT"
export PYTHONUTF8=1

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "[错误] 未找到 python3"
  exit 1
fi

# 桌面优先 wui；Termux（无 wui 依赖的终端）用行式 tui
if [ -n "$TERMUX_VERSION" ]; then
  MODE=tui
else
  MODE=wui
fi
echo "      模式：$MODE（想换：XLLY_MODE=tui bash entry/run_ssh_tunnel.sh）"
"$PY" boot/bootstrap.py --mode "${XLLY_MODE:-$MODE}"
