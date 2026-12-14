# -*- coding: utf-8 -*-
"""每轮文件快照与回滚（agent/turn_snapshot.py）回归测试。

覆盖：
  A. 路径抽取（含越界拦截、非写工具忽略、格式兼容）
  B. 快照 -> 改动 -> 回滚 的完整闭环（改文件 / 新建文件 / 删文件）
  C. 限制与健壮性（大文件跳过、目录跳过、重复只留第一次、坏清单不抛）
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness.agent import turn_snapshot as TS  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-46s %-14r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-46s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


# ── 隔离：把快照根与工作区都指到临时目录 ───────────────────
WS = tmpdir("snapws")
SNAP = os.path.join(WS, "_snapshots")
TS.snapshot_root = lambda: SNAP
TS._workspace = lambda: WS


def wf(rel, text):
    p = os.path.join(WS, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def rf(rel):
    p = os.path.join(WS, rel)
    return open(p, encoding="utf-8").read() if os.path.exists(p) else None


def tc_write(rel, name="write_file"):
    return [{"function": {"name": name,
                          "arguments": json.dumps({"path": rel})}}]


print("=== A) 路径抽取 ===")
paths = TS.extract_paths([
    {"function": {"name": "write_file", "arguments": '{"path":"a.txt"}'}},
    {"function": {"name": "edit_file", "arguments": '{"file":"d/b.txt"}'}},
    {"function": {"name": "apply_patch", "arguments": '{"path":"/etc/passwd"}'}},
    {"function": {"name": "run_shell", "arguments": '{"command":"ls"}'}},
    {"name": "write_file", "args": {"path": "c.txt"}},          # 另一种入参形态
])
rel = [os.path.relpath(p, WS).replace("\\", "/") for p in paths]
check_true("抽到 a.txt", "a.txt" in rel, rel)
check_true("抽到 d/b.txt", "d/b.txt" in rel, rel)
check_true("抽到 c.txt", "c.txt" in rel, rel)
check_true("越界 /etc/passwd 被拦", not any("passwd" in r for r in rel), rel)
check_true("非写工具 run_shell 被忽略",
           "ls" not in " ".join(rel) and len(rel) == 3, rel)
check("空入参返回空表", TS.extract_paths([]), [])
check("None 不崩", TS.extract_paths(None), [])
check("坏 JSON 不崩",
      len(TS.extract_paths([{"function": {"name": "write_file",
                                          "arguments": "{不是json"}}])), 0)

print()
print("=== B) 快照 -> 改动 -> 回滚 闭环 ===")
shutil.rmtree(WS, ignore_errors=True)
os.makedirs(WS, exist_ok=True)
wf("mod.txt", "原始内容")
wf("keep.txt", "别动我")
wf("del.txt", "待删内容")

calls = tc_write("mod.txt") + tc_write("newfile.txt") + tc_write("del.txt")
res = TS.snapshot_turn(calls, turn_id="T1", label="测试轮")
check_true("快照成功", res["ok"], res)
check("已存在文件备份数", res["saved"], 2)      # mod.txt + del.txt
check("新建文件记账数", res["created"], 1)      # newfile.txt
check_true("快照目录非空", bool(res["dir"]), res["dir"])

# 模拟 agent 改动
wf("mod.txt", "被 agent 改坏了")
wf("newfile.txt", "agent 新建的")
os.remove(os.path.join(WS, "del.txt"))

check("改动后 mod.txt", rf("mod.txt"), "被 agent 改坏了")
check("改动后 newfile.txt", rf("newfile.txt"), "agent 新建的")
check("改动后 del.txt 已删", rf("del.txt"), None)
check("keep.txt 未被动", rf("keep.txt"), "别动我")

# dry run 不该真的改
d = TS.restore_turn("T1", dry_run=True)
check("dry-run 报告恢复数", d["restored"], 2)
check("dry-run 后 mod.txt 仍是坏的", rf("mod.txt"), "被 agent 改坏了")

# 真回滚
r = TS.restore_turn("T1")
check("恢复文件数", r["restored"], 2)
check("删除新建文件数", r["deleted"], 1)
check("无错误", r["errors"], [])
check("回滚后 mod.txt", rf("mod.txt"), "原始内容")
check("回滚后 del.txt", rf("del.txt"), "待删内容")
check("回滚后 newfile.txt 被删", rf("newfile.txt"), None)
check("keep.txt 一直没动", rf("keep.txt"), "别动我")

print()
print("=== B2) 清单与列举 ===")
snaps = TS.list_snapshots()
check("能列出 1 轮", len(snaps), 1)
check("轮次 id 正确", snaps[0]["turn"], "T1")
check("条目数", snaps[0]["n"], 3)
check_true("last_snapshot 命中", TS.last_snapshot().get("turn") == "T1")
check_true("summarize 非空", "轮" in TS.summarize(), TS.summarize())

print()
print("=== B3) 同一轮重复调用同一文件只留第一次 ===")
wf("dup.txt", "v1")
TS.snapshot_turn(tc_write("dup.txt"), turn_id="T2")
wf("dup.txt", "v2")
res2 = TS.snapshot_turn(tc_write("dup.txt"), turn_id="T2")
check_true("第二次不再重复备份", res2["saved"] == 0, res2)
wf("dup.txt", "v3")
TS.restore_turn("T2")
check("回滚到第一次看到的 v1（不是 v2）", rf("dup.txt"), "v1")

print()
print("=== C) 限制与健壮性 ===")
# 大文件跳过
big = os.path.join(WS, "big.bin")
with open(big, "wb") as f:
    f.write(b"0" * (TS.MAX_FILE_BYTES + 1024))
r3 = TS.snapshot_turn(tc_write("big.bin"), turn_id="T3")
check_true("大文件被跳过", r3["saved"] == 0 and any(
    "MB" in str(x[1]) for x in r3["skipped"]), r3["skipped"])

# 目录跳过
os.makedirs(os.path.join(WS, "adir"), exist_ok=True)
r4 = TS.snapshot_turn(tc_write("adir"), turn_id="T4")
check_true("目录被跳过", any("目录" in str(x[1]) for x in r4["skipped"]),
           r4["skipped"])

# 不存在的轮次
r5 = TS.restore_turn("NO_SUCH")
check_true("回滚不存在的轮次报错而不抛", bool(r5["errors"]), r5["errors"])

# 坏清单
bad_dir = os.path.join(SNAP, "BAD")
os.makedirs(bad_dir, exist_ok=True)
with open(os.path.join(bad_dir, "MANIFEST.json"), "w", encoding="utf-8") as f:
    f.write("{坏掉的 json")
r6 = TS.restore_turn("BAD")
check_true("坏清单不抛、有错误信息", bool(r6["errors"]), r6["errors"])
check_true("list_snapshots 也能容忍坏清单",
           all(s["turn"] != "BAD" for s in TS.list_snapshots()))

# 无写工具 -> 不建目录
before = len(TS.list_snapshots())
r7 = TS.snapshot_turn([{"function": {"name": "run_shell",
                                     "arguments": '{"command":"ls"}'}}],
                      turn_id="T5")
check_true("非写工具不产生快照", r7["files"] == 0, r7)
check("轮次数不变", len(TS.list_snapshots()), before)

# 裁剪
for i in range(TS.KEEP_TURNS + 8):
    wf("many.txt", "x%d" % i)
    TS.snapshot_turn(tc_write("many.txt"), turn_id="P%03d" % i)
check_true("裁剪后不超过 KEEP_TURNS",
           len(TS.list_snapshots()) <= TS.KEEP_TURNS,
           len(TS.list_snapshots()))

shutil.rmtree(WS, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("turn_snapshot 测试全部通过")
