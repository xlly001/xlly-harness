#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export TMPDIR=$PREFIX/tmp
echo "== 修改前 =="
cat $HOME/.termux/termux.properties
cp $HOME/.termux/termux.properties $HOME/.termux/termux.properties.bak-20260930
# 追加 scrollback 行数配置（默认 2000 行，xlly 每轮输出几百行，10 轮即冲满）
grep -q 'terminal-transcript-rows' $HOME/.termux/termux.properties || cat >> $HOME/.termux/termux.properties <<'EOF'

# [2026-09-30] scrollback 从默认 2000 行扩到 20000 行（范围 100~50000）
# 根因：xlly 每轮对话输出数百行（思考流逐行全量），2000 行约 10 轮即滚满，
# 早期对话滚出缓冲区导致「看不到以往对话」
terminal-transcript-rows=20000
EOF
echo
echo "== 修改后 =="
cat $HOME/.termux/termux.properties
echo
echo "== termux-reload-settings =="
$PREFIX/bin/termux-reload-settings 2>&1 && echo "reload 完成（仅对新会话生效）" || echo "reload 失败 rc=$?"
