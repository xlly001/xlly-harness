#!/data/data/com.termux/files/usr/bin/sh
# [2026-09-30] 查设备上 xlly-harness 当前版本与新函数状态
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
cd $HOME/xlly-harness || exit 1
echo "== 设备 pyproject 版本 =="
grep -n "^version" pyproject.toml 2>/dev/null || echo no-pyproject
echo "== 设备 __init__ 版本 =="
grep -n "__version__" xlly_harness/__init__.py 2>/dev/null || echo no-init
echo "== 本轮新函数是否在设备上 =="
echo -n "optimize_prompt: "; grep -c "def optimize_prompt" xlly_harness/llm/client.py
echo -n "_split_opt_marker: "; grep -c "_split_opt_marker" xlly_harness/cli/repl.py
echo "== 运行时版本 =="
$PREFIX/bin/python -c "import sys; sys.path.insert(0,'.'); import xlly_harness; print(xlly_harness.__version__)"
