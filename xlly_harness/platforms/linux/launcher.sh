#!/usr/bin/env bash
# ============================================================
#  XLLY 安全重启脚本（Linux 桌面）
#  由 xlly_harness/platforms/linux/launcher.sh 模板物化，
#  AGENT_DIR / DATA_DIR / PYTHON / PORT / LOG_DIR / LIBS 六个字段
#  在运行时由 LinuxAdapter.ensure_launcher() 注入。
#  注意：注释里不要再写占位符记号——渲染是纯字符串替换，会一并改掉。
#
#  替代旧 restart_server.sh：旧的把日志/路径写死成
#  /data/data/com.termux/files/home/...（Termux 专属），且不感知 XLLY_DATA，
#  便携场景下连日志目录都会写错。现在全部走注入的环境变量。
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

# 服务可能以两种 cmdline 常驻，必须都匹配（漏一个就会杀不干净、
# 新进程 bind 时端口被占 Errno 98 秒退）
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

# 端口兜底：仍能连上说明还有占用者
if curl -s -m 1 "http://127.0.0.1:$PORT/v1/status" >/dev/null 2>&1; then
  echo "[warn] port $PORT still busy, fuser -k"
  fuser -k "$PORT/tcp" 2>/dev/null || true
  sleep 2
fi

cd "$AGENT_DIR" || exit 1
# 用 `-m xlly_harness.server.app` 而不是 xlly-server：后者是 pip 安装的
# console script，未 pip install 的便携场景不在 PATH 上。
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

# [2026-10-04] 失败时给出诊断，而不是只丢一个退出码。
# 这两个平台没有 keeper/daemon 重建步骤（那是 termux 通知栏专用的），
# 所以不存在看门狗抢拉的问题，只需要把日志摊出来方便定位。
if [ "$READY" -ne 1 ]; then
  echo "[错误] 健康检查失败：新后端在 30 秒内未就绪（端口 $PORT）"
  echo "       server.log 尾部："
  tail -n 15 "$LOG_DIR/server.log"
  echo "=== restart failed $(date) ==="
  exit 1
fi

echo "=== restart done $(date) READY=$READY ==="
# 返回真实退出码：旧脚本无论成功失败都退 0，调用方无法判断
[ "$READY" -eq 1 ] || exit 1
exit 0