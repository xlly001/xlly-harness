#!/data/data/com.termux/files/usr/bin/bash
# xlly server 重启脚本。
#
# [2026-09-28 fix] 原脚本 pkill 模式写的是 "xlly_agent.server.app"，
# 但实际进程命令行是 "xlly-server"（见 /proc/<pid>/cmdline），两者
# 匹配不上 -> 老进程从未被杀 -> 新进程 bind 时端口被占（Errno 98
# Address already in use）秒退 -> 源码改动长期不生效，而脚本却因
# curl 打到老进程而误报 READY=1。
# 现改为：按真实进程名匹配 + 端口兜底释放 + 启动后校验新进程存活。
LOG=/data/data/com.termux/files/home/.xlly_agent/logs/restart.log
exec >"$LOG" 2>&1
echo "=== restart start $(date) ==="

# [2026-09-29 fix] 服务有两种启动方式，cmdline 不同，必须都匹配：
#   a) xlly-server                             （本脚本启动）
#   b) python -m xlly_agent.server.app       （xlly-daemon 启动，实际常驻的就是它）
# 只匹配其一，就会杀不掉真正在服务的进程，导致端口被占、新代码不生效。
PATTERNS="bin/xlly-server xlly_agent.server.app xlly_harness.server.app"
PORT=8765

for PAT in $PATTERNS; do
  echo "--- 处理进程: $PAT ---"
  OLD=$(pgrep -f "$PAT")
  echo "old pids: $OLD"
  pkill -f "$PAT" 2>/dev/null
done
sleep 2
for PAT in $PATTERNS; do
  ALIVE=$(pgrep -f "$PAT")
  if [ -n "$ALIVE" ]; then
    echo "升级为 kill -9：$PAT -> $ALIVE"
    pkill -9 -f "$PAT" 2>/dev/null
  fi
done
sleep 1

# 端口兜底：若仍能连上，说明还有占用者，尝试按端口释放
if curl -s -m 1 "http://127.0.0.1:$PORT/v1/status" >/dev/null 2>&1; then
  echo "[warn] 端口 $PORT 仍被占用，尝试 fuser -k"
  fuser -k "$PORT/tcp" 2>/dev/null || true
  sleep 2
fi

cd /data/data/com.termux/files/home/xlly-agent || exit 1
nohup xlly-server >> /data/data/com.termux/files/home/.xlly_agent/logs/server.log 2>&1 &
NEWPID=$!
echo "launched new server pid $NEWPID"
sleep 2
if ! kill -0 "$NEWPID" 2>/dev/null; then
  echo "[错误] 新进程已退出，server.log 尾部："
  tail -n 15 /data/data/com.termux/files/home/.xlly_agent/logs/server.log
  echo "=== restart failed $(date) ==="
  exit 1
fi

READY=0
for i in $(seq 1 15); do
  sleep 2
  W=$(curl -s -m 2 "http://127.0.0.1:$PORT/v1/workspaces")
  if echo "$W" | grep -q "workspaces"; then
    echo "READY after $((i*2))s"
    READY=1
    break
  fi
  echo "try $i -> ${W:0:80}"
done

echo "--- final ---"
echo -n "status: "; curl -s -m 3 "http://127.0.0.1:$PORT/v1/status"; echo
echo "server pids now: [$(pgrep -f xlly_agent.server.app; pgrep -f xlly_harness.server.app; pgrep -f bin/xlly-server)]"
echo "READY=$READY"

# ── 重启通知栏守护（keeper -> daemon）──────────────────────────────
# [2026-10-02 fix] 原脚本只重启 server；通知栏那条常驻通知由
# xlly_agent.boot.daemon 维护，而它从没被本脚本重启过 —— 表现成
# 「重启后通知栏还是旧的那条/甚至是死的」。这里一并处理：
#   1) 停掉旧 keeper（按 keeper.lock 里的 pid，不误伤别的进程）
#   2) 清掉 daemon 残骸
#   3) 拉一个新 keeper；keeper 会自动把 daemon（含通知栏）拉起来
KEEPER_LOCK="$HOME/.xlly_agent/keeper.lock"
if [ -f "$KEEPER_LOCK" ]; then
  OLDK="$(cat "$KEEPER_LOCK" 2>/dev/null)"
  if [ -n "$OLDK" ] && kill -0 "$OLDK" 2>/dev/null; then
    echo "停掉旧 keeper pid=$OLDK"
    kill "$OLDK" 2>/dev/null
    sleep 1
  fi
  rm -f "$KEEPER_LOCK"
fi
pkill -f "xlly_agent.boot.daemon" 2>/dev/null || true
pkill -f "xlly_harness.boot.daemon" 2>/dev/null || true
sleep 1
if [ -f "$HOME/xlly-agent/scripts/daemon_keeper.sh" ]; then
  setsid nohup bash "$HOME/xlly-agent/scripts/daemon_keeper.sh" \
    >/dev/null 2>&1 < /dev/null &
  echo "已拉起 keeper pid=$!（会按需拉起 daemon/通知栏）"
else
  echo "[warn] 找不到 scripts/daemon_keeper.sh，跳过通知栏守护重启"
fi

echo "=== restart done $(date) ==="
