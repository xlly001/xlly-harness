#!/data/data/com.termux/files/usr/bin/sh
# [2026-09-30] 服务重启（照 HANDOFF 4.4，写脚本跑避免 PowerShell 引号坑）
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
export LD_LIBRARY_PATH=$PREFIX/lib

echo "--- 停旧进程 ---"
pkill -f xlly_harness.server.app
sleep 5
pkill -9 -f xlly_harness.server.app
pkill -9 -f xlly-daemon
sleep 3

echo "--- 启动 daemon ---"
nohup $PREFIX/bin/xlly-daemon >> $HOME/.xlly_harness/logs/daemon.log 2>&1 &
sleep 15

echo "--- pgrep 验证 ---"
pgrep -af 'xlly-daemon|server.app'

echo "--- health 检查 ---"
curl -s -m 5 http://127.0.0.1:8765/health
echo ""
echo "--- done ---"
