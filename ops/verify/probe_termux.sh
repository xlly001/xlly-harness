#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
echo "== termux.properties =="
cat $HOME/.termux/termux.properties 2>/dev/null || echo "(不存在)"
echo
echo "== tmux / less 是否安装 =="
command -v tmux || echo "(无 tmux)"
command -v less || echo "(无 less)"
echo
echo "== termux 版本 =="
ls $PREFIX/libexec/termux/ 2>/dev/null | head -5
apt show termux-tools 2>/dev/null | grep -i version | head -2
echo
echo "== 会话存储里的历史文件 =="
ls -lt $HOME/.xlly_harness/sessions/ 2>/dev/null | head -10
