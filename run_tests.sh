#!/data/data/com.termux/files/usr/bin/bash
# 测试入口：改完代码跑一遍，防回归。
#
# 用法：
#   bash run_tests.sh          快组（结构 + 渲染 + 行为 + 界面，约 4 分钟）
#   bash run_tests.sh --full   追加「真实模型自检」「队列验证」与两个慢套件
#                              （会真的调模型、跑完整任务，慢且可能产生费用）
#
# [2026-10-18 §87 修·单一清单] 套件清单只有一份：`tests/run_quick.py`
# （Windows 的 run_tests.bat 也是转给它）。本文件只做三件事：定位仓库根、
# 建沙箱数据根、把参数原样转过去。
# 以前这里也维护一份 110 行清单，靠人肉与 run_quick.py 同步 —— 两份一旦漂移，
# 表现就是「Windows 测了、手机没测」（或反之），而且没人会发现。
cd "$(dirname "$0")" || exit 1

# [2026-10-18 §84] 回归不再写真实 data/：一次性沙箱根（放 TMPDIR，绝不在代码树里），
# 只播种 配置/解锁表/历史/用量/会话/人格 —— cost_digest 要靠真实历史才生成得出决策页。
# 想跑真实数据根：XLLY_TEST_REAL_DATA=1 bash run_tests.sh
if [ "${XLLY_TEST_REAL_DATA:-0}" != "1" ]; then
  XLLY_SANDBOX="${XLLY_TEST_SANDBOX:-${TMPDIR:-/tmp}/xlly-testroot}"
  rm -rf "$XLLY_SANDBOX"
  mkdir -p "$XLLY_SANDBOX"
  for f in config.toml secrets.toml unlocked_tools.json history.db token_stats.json; do
    [ -f "../data/$f" ] && cp "../data/$f" "$XLLY_SANDBOX/$f" 2>/dev/null
  done
  [ -d "../data/sessions" ] && cp -R "../data/sessions" "$XLLY_SANDBOX/sessions" 2>/dev/null
  [ -d "../data/personas" ] && cp -R "../data/personas" "$XLLY_SANDBOX/personas" 2>/dev/null
  export XLLY_DATA="$XLLY_SANDBOX"
  echo "[*] 测试数据根（沙箱）：$XLLY_DATA"
fi

# [2026-10 修·解释器解析] 原来硬写 python3：Windows 上 python3 常被指到
# Microsoft Store 的 App Execution Alias 存根，一跑就报 "Python was not found"，
# 回归测试等于没有。这里实测挑一个真能跑的（-c "" 能真执行才算数）。
if command -v python3 >/dev/null 2>&1 && python3 -c "" >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1 && python -c "" >/dev/null 2>&1; then
  PY=python
else
  echo "[!!] 找不到可用的 python3/python，无法跑测试" >&2
  exit 127
fi
exec "$PY" tests/run_quick.py "$@"
