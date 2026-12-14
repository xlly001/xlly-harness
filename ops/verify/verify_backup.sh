#!/data/data/com.termux/files/usr/bin/sh
# [2026-09-30] 验证备份包 20260930-l6-prompt-opt.tar.gz
export HOME=/data/data/com.termux/files/home
cd $HOME || exit 1
B=.xlly_harness/backups/20260930-l6-prompt-opt.tar.gz
echo "== 条目总数 =="
tar -tzf $B | wc -l
echo "== __pycache__ 数量 =="
tar -tzf $B | grep -c __pycache__ || echo no-pycache
echo "== 包内关键文件 =="
tar -tzf $B | grep -E 'llm/client.py|cli/repl.py|cli/help_text.py|tests/behavior_test.py'
