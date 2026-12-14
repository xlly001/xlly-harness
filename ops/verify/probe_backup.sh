#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
echo "== backups 目录（按时间倒序，前 20）=="
ls -lt $HOME/.xlly_harness/backups/ 2>/dev/null | head -n 20
echo
echo "== 回滚点是否存在 =="
ls -l $HOME/.xlly_harness/backups/20260930-l5-cache-warmup.tar.gz 2>&1
echo
echo "== 备份总条目/体积 =="
ls $HOME/.xlly_harness/backups/ | wc -l
du -sh $HOME/.xlly_harness/backups/ 2>/dev/null
