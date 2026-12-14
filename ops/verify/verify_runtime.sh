#!/data/data/com.termux/files/usr/bin/sh
# [2026-09-30] 输出设备上 agent 位置 + 运行时实际加载路径证据
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin

echo "== 1) agent 源码目录（设备） =="
ls -ld $HOME/xlly-harness

echo "== 2) 源码树里的版本 =="
grep "^version" $HOME/xlly-harness/pyproject.toml
grep "__version__" $HOME/xlly-harness/xlly_harness/__init__.py

echo "== 3) 默认 python 环境 import 到的包（daemon 实际用哪份的关键证据） =="
python -c "import xlly_harness as x; print('加载路径:', x.__file__); print('版本:', x.__version__)"

echo "== 4) xlly-daemon 入口脚本（看它怎么找代码） =="
head -30 $PREFIX/bin/xlly-daemon

echo "== 5) 运行中进程的工作目录 =="
for p in $(pgrep -f 'xlly-daemon|server.app'); do
  echo "PID $p cwd: $(readlink /proc/$p/cwd)"
  echo "PID $p cmd: $(cat /proc/$p/cmdline | tr '\0' ' ')"
done
