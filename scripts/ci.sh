#!/data/data/com.termux/files/usr/bin/bash
# CI 门禁：改完代码跑这个，全绿才算过。
#
#   bash scripts/ci.sh          快组（回归测试 + eval 静态层），约 40 秒
#   bash scripts/ci.sh --full   追加真实模型任务（慢、有成本）
#
# 为什么要它：run_tests.sh 写得再好，只要没人自觉跑等于没有。
# 把它固化成一条命令，本地 hook 和远端 CI 都调它。
set -u
cd "$(dirname "$0")/.." || exit 1

FULL=0
[ "${1:-}" = "--full" ] && FULL=1
rc=0

echo "===== [1/3] 回归测试 ====="
if [ "$FULL" -eq 1 ]; then
  bash run_tests.sh --full || rc=1
else
  bash run_tests.sh || rc=1
fi

echo
echo "===== [2/3] eval 基准 ====="
if [ "$FULL" -eq 1 ]; then
  python3 tests/eval/run_eval.py --save --live || rc=1
else
  python3 tests/eval/run_eval.py --save || rc=1
fi

echo
echo "===== [3/3] 运行指标快照 ====="
python3 -m xlly_harness.trace.stats --days 1 --json 2>/dev/null \
  | python3 -c "import sys,json;d=json.load(sys.stdin);print('  轮次 %s | 工具调用 %s | 工具错误率 %s%% | LLM 错误率 %s%%'%(d['turns'],d['tool_calls'],d['tool_error_rate'],d['llm_error_rate']))" \
  || echo "  (指标读取跳过)"

echo
if [ "$rc" -eq 0 ]; then
  echo "[ok] CI 全绿，可以提交"
else
  echo "[!!] CI 有失败项，先修再提交"
fi
exit "$rc"
