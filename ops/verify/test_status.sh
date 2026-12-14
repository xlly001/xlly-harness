#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
export LD_LIBRARY_PATH=$PREFIX/lib
export PYTHONPATH=$HOME/xlly-harness
cd /data/data/com.termux/files/home/xlly-harness || exit 1

$PREFIX/bin/python3 - <<'PY'
import sys, io, contextlib
sys.path.insert(0, ".")
from xlly_harness import config, config_loader
config.apply(config_loader.load())

from xlly_harness.cli import repl

# 伪造一轮用量，走真实的渲染路径
repl._LAST_USAGE = {
    "prompt": 61100, "completion": 400, "total": 61500,
    "cache_hit": 40000, "cache_miss": 21100,
}
repl._TURN_META = {
    "steps": 3, "tools": 1, "content_chars": 5,
    "tools_time": 0.0, "tokens": 61500, "stale": False,
    "printed": False, "t0": 0.0,
}
from xlly_harness.state import STATE
STATE["ctx_ratio"] = 88.1
STATE["ctx_chars"] = 176200
STATE["ctx_budget"] = 200000

buf = io.StringIO()
try:
    with contextlib.redirect_stdout(buf):
        repl._print_turn_meta()
    out = buf.getvalue()
    print("=== 状态框渲染输出 ===")
    for ln in out.splitlines():
        print(ln)
    print()
    print("[PASS] 状态框渲染没有抛异常")
except Exception as e:
    import traceback
    print("=== 渲染失败 ===")
    traceback.print_exc()
    sys.exit(1)

# 检查要点：余额不再是假的 ¥0.00，上下文用治理口径
import re
plain = re.sub(r"\x1b\[[0-9;]*m", "", out)
print()
checks = [
    ("上下文行给出了治理口径的 88.1%", "88.1%" in plain),
    ("不再输出假的「余¥0.00」", "余¥0.00" not in plain),
    ("余额显示为说明文字", ("无接口" in plain or "无接口" in plain
                          or "查询失败" in plain or "未配 key" in plain
                          or "未知厂商" in plain or "¥" in plain)),
]
for name, ok in checks:
    print(f"  {'OK ' if ok else '!! '} {name}")
print()
print("上下文行原文:", [l for l in plain.splitlines() if "上下文" in l])
print("额度行原文  :", [l for l in plain.splitlines() if "额度" in l])
print("占年行原文  :", [l for l in plain.splitlines() if "占年" in l])
PY
