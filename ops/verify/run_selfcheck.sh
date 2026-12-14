#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
export LD_LIBRARY_PATH=$PREFIX/lib
export PYTHONPATH=$HOME/xlly-harness
cd /data/data/com.termux/files/home/xlly-harness || exit 1
$PREFIX/bin/python3 -c "import sys; sys.path.insert(0,'.'); from xlly_harness.tools import load_builtin,registry; load_builtin(); print(registry.execute('self_check',{}))"
