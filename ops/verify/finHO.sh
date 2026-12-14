#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
export LD_LIBRARY_PATH=$PREFIX/lib
export PYTHONPATH=$HOME/xlly-harness
cd /data/data/com.termux/files/home/xlly-harness || exit 1
echo '=== compileall ==='; $PREFIX/bin/python3 -m compileall -q xlly_harness; echo "rc=$?"
echo
echo '=== 测试 ==='
bash run_tests.sh 2>&1 | grep -E '^结果|####|reasoning'
echo
echo '=== upgrade_scan ==='
$PREFIX/bin/python3 -c "import sys; sys.path.insert(0,'.'); from xlly_harness.tools import load_builtin,registry; load_builtin(); o=registry.execute('upgrade_scan',{}); print(o.split(chr(10))[0]); print([l for l in o.split(chr(10)) if 'lint' in l][0])"
