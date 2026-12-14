#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
echo "== xlly.log 17:00-17:02 =="
grep -n '17:0[012]' $HOME/.xlly_harness/logs/xlly.log | tail -n 60 | cut -c1-300
echo
echo "== xlly.log 尾部 30 行 =="
tail -n 30 $HOME/.xlly_harness/logs/xlly.log | cut -c1-300
