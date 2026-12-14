"""后台验证：用当前磁盘代码跑一次完整队列任务。"""
import os
import sys
import time

# [2026-10-04 fix] 同 live_progress_test：写死 ~/xlly-harness 是 POSIX 假设，
# Windows 上必 ModuleNotFoundError；便携 runtime 又忽略 PYTHONPATH，
# 所以只能在测试内按 __file__ 定位仓库根。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.growth import queue  # noqa: E402

tid = queue.add("执行 shell 命令 echo bg-queue-ok，完成后回报输出内容")
print("入队:", tid, flush=True)
assert tid, "入队必须返回任务 id"

queue.start_worker()
_found = False
for i in range(36):
    time.sleep(10)
    rows = [x for x in queue.list_tasks() if x["id"] == tid]
    if not rows:
        continue
    _found = True
    row = rows[0]
    print(f"[{i * 10:>3}s] {row['status']} | {str(row.get('result'))[:90]}",
          flush=True)
    if row["status"] == "done":
        break
queue.stop_worker()

# [D5.2 补断言·2026-10-23] 原本只打印等人看；现在把队列验证契约钉成断言。
assert _found, "任务必须出现在 list_tasks 里"
assert row["status"] == "done", "队列任务必须在限期内完成，实际: %s" % row["status"]
print("验证结束", flush=True)
print("[ok] queue 验证断言通过（任务 %s 完成）" % tid)
