#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
export LD_LIBRARY_PATH=$PREFIX/lib
export PYTHONPATH=$HOME/xlly-harness
cd /data/data/com.termux/files/home/xlly-harness || exit 1
$PREFIX/bin/python3 tests/behavior_test.py 2>&1 | tail -n 30
