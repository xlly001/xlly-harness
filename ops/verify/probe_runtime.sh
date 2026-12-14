#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
export LD_LIBRARY_PATH=$PREFIX/lib
echo "== 设备当前时间 =="
date '+%F %T'
echo
echo "== 进程 =="
pgrep -af 'xlly-daemon|server.app' || echo '(无 xlly 进程)'
echo
echo "== token_stats.json mtime =="
stat -c '%y %n' $HOME/.xlly_harness/token_stats.json 2>/dev/null
echo
echo "== daemon.log 尾部 40 行 =="
tail -n 40 $HOME/.xlly_harness/logs/daemon.log 2>/dev/null | tail -c 4000
echo
echo "== logs 目录列表 =="
ls -lt $HOME/.xlly_harness/logs/ 2>/dev/null | head -n 15
