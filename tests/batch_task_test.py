# -*- coding: utf-8 -*-
"""批量任务脚本（xlly_harness/batch/）回归测试。

覆盖：
  A. parser：注释 / 头部 / --- 分隔 / 编号行 / 接续行 / 无语头的极简文件
  B. 上限与空正文的拒绝（中文报错）、render_plan（--dry-run 渲染）
  C. runner：注入假 run_step —— 成功 / on_error=continue / on_error=abort /
     on_error=retry 重试一次；以及 confirm=high 的确认闸门被咨询且拒绝即停

全程不 import 模型层、不发任何 API 请求（run_step 是注入的）。
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness import config  # noqa: E402
from xlly_harness.batch import parse, render_plan, run_batch  # noqa: E402
from xlly_harness.safety import double_confirm  # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print("  %-52s %-14r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if cond else "[!!]", extra))
    if not cond:
        fails.append(name)


TMP = tmpdir("batchtask")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)

# [0.28 断点] runner 会把进度写进 <ROOT_DIR>/tasks/：数据根必须指到临时目录，
# 否则①测试往实盘 data/ 写断点文件；②下一轮跑测试时 _ckpt_load 读到上次的
# done，runner 直接跳过步骤（同一 task_id 复用同一个文件）—— 既污染又不稳定。
config.ROOT_DIR = TMP
config.SESSION_DIR = os.path.join(TMP, "sessions")


def wf(name, text):
    p = os.path.join(TMP, name)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


GOOD = """# 这是一条注释，应该被忽略
task: 修好旧链接
on_error: continue
confirm: high
retry: 1
session: docs
---
1. 扫描 docs/ 里的死链
   # 这条注释在正文中间
2. 逐个替换域名
   替换前先备份
- 复验一遍
* 输出改动清单

"""

print("=== A) 解析：注释 / 头部 / --- / 编号 / 接续 ===")
p = parse(wf("good.task", GOOD))
check("errors 为空", p["errors"], [])
check("task", p["task"], "修好旧链接")
check("on_error", p["on_error"], "continue")
check("confirm", p["confirm"], "high")
check("retry", p["retry"], 1)
check("session", p["session"], "docs")
check("子任务数", len(p["steps"]), 4)
check("第 1 条去掉编号", p["steps"][0], "扫描 docs/ 里的死链")
check("接续行拼到上一条", p["steps"][1], "逐个替换域名 替换前先备份")
check("`-` 起新的一条（不缩进就不是接续）", p["steps"][2], "复验一遍")
check("`*` 去掉", p["steps"][3], "输出改动清单")

NOHEAD = """先做这件事
再做那件事
"""
p2 = parse(wf("nohead.task", NOHEAD))
check("没头部也能解析", p2["steps"], ["先做这件事", "再做那件事"])
check("默认 on_error", p2["on_error"], "abort")
check("默认 confirm", p2["confirm"], "normal")
check("默认 retry", p2["retry"], 0)

PLAIN = """task: 极简
1. 甲
2. 乙
"""
p3 = parse(wf("plain.task", PLAIN))
check("头部后直接进正文", p3["steps"], ["甲", "乙"])
check("没有 --- 也认", p3["errors"], [])

NUM = """1: 用冒号结尾的行
---
真实第一条
    缩进四格的接续
"""
p4 = parse(wf("num.task", NUM))
# `1: xxx` 长得像 key: value，但 key 不认识的——按约定当正文起点，
# 于是它连同后面的 `---` 都成了子任务（宁可按用户原话执行，也不静默吞掉）。
check("`1:` 这种带冒号的行不被静默丢弃", p4["steps"],
      ["1: 用冒号结尾的行", "---", "真实第一条 缩进四格的接续"])

BAD_TYPE = """task: 坏头部
on_error: 随便写
confirm: maybe
retry: abc
---
干一件事
"""
p5 = parse(wf("badhdr.task", BAD_TYPE))
check_true("非法 on_error 有中文提示",
           any("on_error" in e for e in p5["errors"]), p5["errors"])
check("非法 on_error 回退 abort", p5["on_error"], "abort")
check("非法 confirm 回退 normal", p5["confirm"], "normal")
check("非法 retry 回退 0", p5["retry"], 0)
check_true("仍然能跑（有子任务）", bool(p5["steps"]))

print()
print("=== B) 上限 / 空正文 / 渲染 ===")
pe = parse(wf("empty.task", "task: 空的\n---\n\n# 只有注释\n"))
check_true("0 子任务被拒", bool(pe["errors"]), pe["errors"])
check_true("0 子任务报错是中文", "子任务" in pe["errors"][0], pe["errors"][0])
check("0 子任务 steps 为空", pe["steps"], [])

pm = parse(wf("missing.task", ""))
check_true("文件不存在也能报错", bool(parse(os.path.join(TMP, "没有.task"))["errors"]))

old_max = config.BATCH_MAX_STEPS
config.BATCH_MAX_STEPS = 3
many = "task: 太多\n---\n" + "".join("子任务 %d\n" % i for i in range(5))
pbig = parse(wf("many.task", many))
check_true("超过 BATCH_MAX_STEPS 被拒", bool(pbig["errors"]), pbig["errors"])
check_true("报错里带上限数字", "3" in pbig["errors"][0], pbig["errors"][0])
check("超限时 steps 保留（供界面显示）", len(pbig["steps"]), 5)
config.BATCH_MAX_STEPS = 3
p3ok = parse(wf("three.task", "task: 刚好\n---\n甲\n乙\n丙\n"))
check("刚好等于上限通过", p3ok["errors"], [])
config.BATCH_MAX_STEPS = old_max

plan = render_plan(p)
check_true("render_plan 含任务名", "修好旧链接" in plan)
check_true("render_plan 含子任务数", "4" in plan)
check_true("render_plan 含 confirm 提示", "二次确认" in plan)
check_true("render_plan 列出每条", "输出改动清单" in plan)
check_true("render_plan 多行", len(plan.splitlines()) >= 6)

print()
print("=== C) runner（注入假 run_step）===")


def make_runner(log):
    def fake(text, index):
        log.append((index, text))
        return "完成：" + text
    return fake


# C1 全部成功（confirm 改成 normal：GOOD 带 confirm: high，会先过闸门）
p_ok = dict(p, confirm="normal")
log = []
r = run_batch(p_ok, run_step=make_runner(log), task_id="t-ok")
check("total", r["total"], 4)
check("done", r["done"], 4)
check("failed", r["failed"], 0)
check("stopped", r["stopped"], False)
check("四个子任务都跑了", [x[0] for x in log], [1, 2, 3, 4])
check("顺序正确", [x[1] for x in log], p["steps"])
check_true("results 有输出预览", "完成" in r["results"][0]["output"])
check_true("有耗时字段", r["results"][0]["elapsed"] >= 0)
check("task_id 回传", r["task_id"], "t-ok")

# C2 on_error=continue：第 2 步抛异常，后面继续
p_cont = dict(p, confirm="normal", on_error="continue")
log = []


def fake_cont(text, index):
    log.append(index)
    if index == 2:
        raise RuntimeError("这一步炸了")
    return "ok " + text


r2 = run_batch(p_cont, run_step=fake_cont, task_id="t-cont")
check("continue：4 步全跑", log, [1, 2, 3, 4])
check("continue：done", r2["done"], 3)
check("continue：failed", r2["failed"], 1)
check("continue：没停", r2["stopped"], False)
check("失败步状态", r2["results"][1]["status"], "failed")
check_true("失败原因记下来了", "RuntimeError" in r2["results"][1]["output"],
           r2["results"][1]["output"])

# C3 on_error=abort：第 2 步失败就停
p_abort = dict(p, confirm="normal", on_error="abort")
log = []


def fake_abort(text, index):
    log.append(index)
    if index == 2:
        raise ValueError("停")
    return "ok"


r3 = run_batch(p_abort, run_step=fake_abort, task_id="t-abort")
check("abort：只跑到第 2 步", log, [1, 2])
check("abort：done", r3["done"], 1)
check("abort：failed", r3["failed"], 1)
check("abort：stopped", r3["stopped"], True)
check("abort：停在第 2 步", r3.get("stopped_at"), 2)
check_true("abort：说明里带 on_error", "abort" in (r3.get("message") or ""),
           r3.get("message"))
check("abort：results 只到 2", len(r3["results"]), 2)

# C4 on_error=retry，retry=1：第 1 步第一次失败、第二次成功
p_retry = dict(p, confirm="normal", on_error="retry", retry=1)
calls = []


def fake_retry(text, index):
    calls.append(index)
    if index == 1 and calls.count(1) == 1:
        raise RuntimeError("第一次不行")
    return "ok"


r4 = run_batch(p_retry, run_step=fake_retry, task_id="t-retry")
check("retry：第 1 步被调了两次", calls.count(1), 2)
check("retry：另两步各一次", (calls.count(2), calls.count(3)), (1, 1))
check("retry：attempts 记为 2", r4["results"][0]["attempts"], 2)
check("retry：最终 done", r4["done"], 4)
check("retry：最终 failed", r4["failed"], 0)
check("retry：没停", r4["stopped"], False)

# C5 confirm=high：闸门必须被咨询；拒绝 -> 一个子任务都不跑
p_high = dict(p, confirm="high", on_error="abort")
consulted = []
orig_require = double_confirm.require


def deny(tool, args, reason="", **kw):
    consulted.append((tool, dict(args), reason))
    return False, "测试里故意拒绝"


double_confirm.require = deny
try:
    log = []
    r5 = run_batch(p_high, run_step=make_runner(log), task_id="t-high")
finally:
    double_confirm.require = orig_require

check("闸门被咨询 1 次", len(consulted), 1)
check("闸门工具名", consulted[0][0] if consulted else None, "batch_run")
check("闸门参数带 steps", (consulted[0][1] or {}).get("steps")
      if consulted else None, 4)
check_true("拒绝后一个子任务都没跑", log == [], log)
check("拒绝后 stopped", r5["stopped"], True)
check_true("拒绝后被标记 denied", bool(r5.get("denied")), r5)
check("拒绝后 done=0", r5["done"], 0)
check_true("拒绝原因回传", "拒绝" in (r5.get("message") or ""), r5.get("message"))

# C6 approved=True 时不咨询闸门
consulted2 = []


def deny2(tool, args, reason="", **kw):
    consulted2.append(tool)
    return False, "不该被调用"


double_confirm.require = deny2
try:
    log = []
    r6 = run_batch(p_high, run_step=make_runner(log), task_id="t-yes",
                   approved=True)
finally:
    double_confirm.require = orig_require
check("approved 时闸门不被咨询", consulted2, [])
check("approved 时照常跑完", r6["done"], 4)

# C7 空 steps -> 直接停，不跑不咨询
consulted3 = []


def deny3(tool, args, reason="", **kw):
    consulted3.append(tool)
    return False, "x"


double_confirm.require = deny3
try:
    r7 = run_batch({"steps": [], "task": "空", "confirm": "high"},
                   run_step=make_runner([]), task_id="t-empty")
finally:
    double_confirm.require = orig_require
check("空 steps -> stopped", r7["stopped"], True)
check("空 steps -> 不咨询闸门", consulted3, [])
check_true("空 steps -> 有错误说明", bool(r7["errors"]), r7["errors"])

print()
print("--- 工具层 batch_run/batch_list 不崩 ---")
from xlly_harness.tools import batch_tools  # noqa: E402

out = batch_tools._batch_run(wf("good2.task", GOOD), True)   # dry_run
check_true("dry_run 只预览", "[dry-run]" in out and "输出改动清单" in out,
           out[:120])
out2 = batch_tools._batch_run(os.path.join(TMP, "没有.task"), False)
check_true("缺失文件返回错误前缀", out2.startswith("[错误]"), out2[:60])
out3 = batch_tools._batch_list(TMP)
check_true("batch_list 列到脚本", "good.task" in out3, out3[:160])

shutil.rmtree(TMP, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("batch_task 测试全部通过")
