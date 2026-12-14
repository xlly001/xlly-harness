"""验证子 agent 运行态显示：运行中 + 实时秒数（原地刷新）。"""
import os
import sys
import time

# [2026-10-04 fix] 原先写死 os.path.expanduser("~/xlly-harness")。
# 那是 POSIX 假设：Windows 上 ~ 是 C:\Users\<你>，该目录不存在 ->
# ModuleNotFoundError，本套件在 Windows 上恒红。
# 更隐蔽的是：便携运行时是官方 embed 包，带 ._pth 时会忽略 PYTHONPATH，
# 所以靠环境变量兜不住，必须在测试自己身上按 __file__ 定位仓库根。
# 与 smoke_test.py:24 / behavior_test.py:27 的写法保持一致。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.agents import orchestrator as O  # noqa: E402

print("TTY =", O._LIVE_ENABLED)


def fake_run_one(spec, progress=False):
    """用 sleep 冒充子 agent，避免真调模型。"""
    for _ in range(int(spec.get("delay", 2))):
        time.sleep(1)
    return spec["id"], f"[假装完成] {spec['id']}"


O.run_one = fake_run_one

tasks = [
    {"id": "a", "task": "任务A", "role": "general", "delay": 3},
    {"id": "b", "task": "任务B", "role": "general", "delay": 6},
    {"id": "c", "task": "任务C", "role": "general", "delay": 4},
]
res = O.run_parallel(tasks)
print("RESULT:", res)

# [D5.2 补断言·2026-10-23] 本套件原本只跑不验（人工看输出）；现在把冒烟
# 契约钉成断言：并行执行必须收齐全部任务、每条结果符合 fake 契约。
assert isinstance(res, dict), "run_parallel 应返回 id->结果 字典"
assert set(res.keys()) == {t["id"] for t in tasks}, "结果必须覆盖全部任务 id"
for _tid, _res in res.items():
    assert str(_res).startswith("[假装完成]"), "结果须符合 fake 契约"
print("[ok] live_progress 冒烟断言通过（%d 任务全部收齐）" % len(res))
