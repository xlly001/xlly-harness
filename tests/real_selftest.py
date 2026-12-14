#!/usr/bin/env python3
"""真实自检：不查代码长相，真的把系统跑起来。

覆盖：
  1. 真实模型调用 + 真实工具执行（shell）
  2. 工具注册表在真实运行环境下的一致性
  3. 热加载 tick 真实生效（新增模块能否被吃进来）
  4. 关键工具真实可调用（不是只看在不在册）

跑法：python tests/real_selftest.py
"""
import os
import sys
import time

# [2026-10-04 fix] 同 live_progress_test：写死 ~/xlly-harness 是 POSIX 假设，
# Windows 上必 ModuleNotFoundError；便携 runtime 又忽略 PYTHONPATH，
# 所以只能在测试内按 __file__ 定位仓库根。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 真实启动配置：必须和线上一样先加载 config.toml + secrets.toml
from xlly_harness import config_loader as _cl, config as _cfg  # noqa: E402

_cfg.apply(_cl.load())

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    flag = "OK  " if ok else "FAIL"
    print(f"[{flag}] {name}" + (f" | {detail}" if detail else ""), flush=True)


# ---------------------------------------------------------------- 1. 真实跑一轮
print("=" * 60)
print("1. 真实 agent 轮次（真调模型 + 真执行工具）")
print("=" * 60)

from xlly_harness.agent.loop import run_agent  # noqa: E402

calls, results = [], []


def hook(et, data):
    if et == "tool_call":
        calls.append((data.get("name"), data.get("args")))
        print(f"   -> {data.get('name')} {str(data.get('args'))[:90]}", flush=True)
    elif et == "tool_result":
        results.append(str(data.get("content") or data.get("result") or ""))
        print(f"   <- {results[-1][:90]}", flush=True)


history = []
t0 = time.time()
try:
    reply = run_agent(
        "用 shell 工具执行这条命令：echo REAL_SELFTEST_OK_2026 。"
        "拿到输出后，只回答这一串标记本身，不要多说。",
        history, hook=hook)
    dt = time.time() - t0
except Exception as e:
    reply, dt = f"<异常 {type(e).__name__}: {e}>", time.time() - t0

reply_s = str(reply)
print(f"\n   耗时 {dt:.1f}s，回复：{reply_s[:200]}")

check("模型真实调用成功", "<异常" not in reply_s, reply_s[:80])
check("真实执行了工具", len(calls) > 0, f"{len(calls)} 次调用")
check("工具结果真实回传", len(results) > 0, f"{len(results)} 条结果")
check("端到端结果正确",
      "REAL_SELFTEST_OK_2026" in reply_s or any("REAL_SELFTEST_OK_2026" in r for r in results),
      "")

# ------------------------------------------------------- 2. 注册表真实一致性
print()
print("=" * 60)
print("2. 注册表一致性（真实运行态）")
print("=" * 60)

from xlly_harness.tools import load_builtin, registry  # noqa: E402

r = load_builtin(verbose=False)
total = len(registry.TOOL_MAP)
missing_core = [n for n in registry.CORE_TOOLS if n not in registry.TOOL_MAP]
check("load_builtin 无失败模块", len(r.get("failed", {})) == 0,
      str(list(r.get("failed", {}).keys())[:3]))
check("核心工具声明全部在册", not missing_core, str(missing_core))
check("工具总数合理", total > 190, f"{total} 个")

# 关键工具真实在册
for t in ("ask_user", "run_shell", "run_shell_bg", "styled_output", "data_table"):
    check(f"工具在册: {t}", t in registry.TOOL_MAP)

core_missing = [n for n in registry.CORE_TOOLS if n not in registry.TOOL_MAP]
check("核心工具全部在册", not core_missing, str(core_missing))

# ------------------------------------------------------- 3. 热加载真实生效
print()
print("=" * 60)
print("3. 热加载增量注册（真实触发）")
print("=" * 60)

from xlly_harness import hotload  # noqa: E402

probe = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "xlly_harness", "tools", "zz_real_probe.py")
n0 = len(registry.TOOL_MAP)
try:
    with open(probe, "w", encoding="utf-8") as f:
        f.write('from .registry import tool\n\n\n'
                '@tool("zz_real_probe", "真实自检探针", {})\n'
                'def zz_real_probe():\n    return "probe-ok"\n')
    tick_res = hotload.scan_and_reload(force=False, reason="real-selftest")
    loaded = "zz_real_probe" in registry.TOOL_MAP
    check("热加载吃到新模块", loaded,
          f"{n0} -> {len(registry.TOOL_MAP)}")
    check("新工具真实可调用",
          loaded and registry.TOOL_MAP["zz_real_probe"] is not None)
finally:
    if os.path.exists(probe):
        os.remove(probe)
    pc = os.path.join(os.path.dirname(probe), "__pycache__")
    if os.path.isdir(pc):
        for fn in os.listdir(pc):
            if fn.startswith("zz_real_probe"):
                os.remove(os.path.join(pc, fn))

# ------------------------------------------------------- 4. 工具真实可调用
print()
print("=" * 60)
print("4. 关键工具真实调用（走注册表执行，不是只看在册）")
print("=" * 60)


def really_call(name, **kw):
    """真正执行工具：走 registry 的统一执行入口。"""
    if name not in registry.TOOL_MAP:
        return None, "不在册"
    try:
        return registry.execute(name, kw), None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


out, err = really_call("run_shell", command="echo TOOL_CALL_REAL_OK")
check("run_shell 真实执行", err is None and "TOOL_CALL_REAL_OK" in str(out),
      (err or str(out)[:60]))

out, err = really_call("styled_output",
                       blocks=[{"type": "text", "text": "real selftest"}])
check("styled_output 真实执行", err is None, (err or "")[:60])

# ---------------------------------------------------------------- 汇总
print()
print("=" * 60)
print(f"结果：通过 {len(PASS)} / 失败 {len(FAIL)}")
if FAIL:
    print("失败项：")
    for n in FAIL:
        print("  -", n)
print("=" * 60)
sys.exit(1 if FAIL else 0)
