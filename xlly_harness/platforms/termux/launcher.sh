#!/data/data/com.termux/files/usr/bin/bash
# ============================================================
#  XLLY 安全重启脚本（Termux / Android）
#  由 xlly_harness/platforms/termux/launcher.sh 模板物化。
#
#  与桌面 POSIX 版的两处关键差异：
#   1) 先拿唤醒锁，避免 Android 息屏冻结进程；
#   2) 一并重建 keeper / daemon（通知栏）—— 原 restart_server.sh
#      第 73-98 行的既有经验：只重启 server 会出现「重启成功但通知栏
#      是死的（还是旧的那条）」，必须一起处理，否则属 Termux 专属回归。
# ============================================================
AGENT_DIR="@AGENT_DIR@"
DATA_DIR="@DATA_DIR@"
PY="@PYTHON@"
PORT="@PORT@"
LOG_DIR="@LOG_DIR@"
LIBS="@LIBS_DIR@"

mkdir -p "$LOG_DIR" 2>/dev/null
LOG="$LOG_DIR/restart.log"
exec >>"$LOG" 2>&1
echo "=== restart start $(date) ==="

# 唤醒锁（Termux:API 未装时静默跳过）
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock >/dev/null 2>&1
  echo "wake-lock acquired"
else
  echo "[warn] termux-wake-lock 不可用（未装 Termux:API）"
fi

export XLLY_DATA="$DATA_DIR"
export XLLY_PORT="$PORT"
export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
# [2026-10-22] 后端日志是重定向文件，不设无缓冲会块缓冲：崩溃/被杀时整段输出丢失。
export PYTHONUNBUFFERED=1
if [ -n "$LIBS" ]; then
  export PYTHONPATH="$AGENT_DIR:$LIBS:${PYTHONPATH:-}"
else
  export PYTHONPATH="$AGENT_DIR:${PYTHONPATH:-}"
fi

# [2026-10-22 FIX] 不继承旧后端的 owner pid（与 win/launcher.bat 同一修复）：
# 继承会让新后端的父进程看门狗盯着旧 CLI/TUI，5~17 秒后静默 os._exit(0)；
# 重连的客户端通过 POST /v1/server/parent 显式接管看门狗。
unset XLLY_PARENT_PID

# 服务两种 cmdline 都要匹配（漏一个就杀不干净 → 端口被占 → 新进程秒退）
PATTERNS="bin/xlly-server xlly_harness.server.app"

for PAT in $PATTERNS; do
  echo "--- terminate: $PAT ---"
  echo "old pids: $(pgrep -f "$PAT" | tr '\n' ' ')"
  pkill -f "$PAT" 2>/dev/null
done
sleep 2
for PAT in $PATTERNS; do
  ALIVE="$(pgrep -f "$PAT")"
  if [ -n "$ALIVE" ]; then
    echo "escalate kill -9: $PAT -> $ALIVE"
    pkill -9 -f "$PAT" 2>/dev/null
  fi
done
sleep 1

if curl -s -m 1 "http://127.0.0.1:$PORT/v1/status" >/dev/null 2>&1; then
  if command -v fuser >/dev/null 2>&1; then
    echo "[warn] port $PORT still busy, fuser -k"
    fuser -k "$PORT/tcp" 2>/dev/null || true
  fi
  sleep 2
fi

cd "$AGENT_DIR" || exit 1
# 新后端 stdout/stderr 落 logs/server.log（与 Windows 模板一致，重启后可直接看死因）。
nohup "$PY" -m xlly_harness.server.app >> "$LOG_DIR/server.log" 2>&1 &
NEWPID=$!
echo "launched new server pid $NEWPID"
sleep 2
if ! kill -0 "$NEWPID" 2>/dev/null; then
  echo "[错误] 新进程已退出，日志尾部："
  tail -n 15 "$LOG_DIR/server.log"
  echo "=== restart failed $(date) ==="
  exit 1
fi

READY=0
for i in $(seq 1 15); do
  sleep 2
  W="$(curl -s -m 2 "http://127.0.0.1:$PORT/v1/workspaces")"
  if echo "$W" | grep -q "workspaces"; then
    echo "READY after $((i*2))s"
    READY=1
    break
  fi
done

# [2026-10-04 新增] 健康检查失败的出口必须在这里 —— 在重建 keeper/daemon 之前。
# 原因：keeper 会拉起 daemon，而 daemon 是个看门狗，它一看 /v1/status 不通就会
# 自己 _start_server()。健康检查既然已经失败，说明新后端本身有问题，这时候再放
# daemon 出来，只会多一个抢端口的进程，把「起不来」变成「乱着起不来」。
# 失败就干净退出，把日志留给人看。
if [ "$READY" -ne 1 ]; then
  echo "[错误] 健康检查失败：新后端在 30 秒内未就绪（端口 $PORT）"
  echo "       已跳过 keeper/daemon 重建 —— 避免看门狗抢拉一个同样起不来的后端"
  echo "       server.log 尾部："
  tail -n 15 "$LOG_DIR/server.log"
  echo "=== restart failed $(date) ==="
  exit 1
fi

# ── keeper / daemon（通知栏）重建 ─────────────────────────────
# 顺序：停旧 keeper（按 lock 里的 pid，不误伤别的进程）→ 清 daemon 残骸
#       → 拉新 keeper（keeper 会按需把 daemon/通知栏拉起来）
KEEPER_LOCK="$DATA_DIR/keeper.lock"
if [ -f "$KEEPER_LOCK" ]; then
  OLDK="$(cat "$KEEPER_LOCK" 2>/dev/null)"
  if [ -n "$OLDK" ] && kill -0 "$OLDK" 2>/dev/null; then
    echo "stop old keeper pid=$OLDK"
    kill "$OLDK" 2>/dev/null
    sleep 1
  fi
  rm -f "$KEEPER_LOCK"
fi
pkill -f "xlly_harness.boot.daemon" 2>/dev/null || true
sleep 1
KEEPER="$AGENT_DIR/scripts/daemon_keeper.sh"
if [ -f "$KEEPER" ]; then
  setsid nohup bash "$KEEPER" >/dev/null 2>&1 < /dev/null &
  echo "keeper relaunched pid=$! (daemon/notification follows)"
else
  echo "[warn] scripts/daemon_keeper.sh 不存在，跳过通知栏守护重启"
fi

echo "=== restart done $(date) READY=$READY ==="
[ "$READY" -eq 1 ] || exit 1
exit 0