# -*- coding: utf-8 -*-
"""任务断点持久化（storage/task_checkpoint.py）回归测试。

覆盖：
  A. save/load 往返、磁盘 JSON 结构（schema=1、UTF-8、不存 reasoning）
  B. listing 最新在前 / delete 删文件删条目
  C. 历史尾巴截断（50 条长消息 -> ≤20 条、每条 ≤2000 字符）
  D. autosave 的开关、步数节流、同会话复用同一 task_id、草稿升级
  E. CLI 模块 cli/task_cmds.py 的 save/load/list/rm
  F. 模拟「被杀后重启」（清缓存 + 重新导入模块）后仍能列出/载入
  G. mark_status 落盘
  H. prune 只留最新 N 个
  I. 脏文件、非法 id、空历史的健壮性

隔离：monkey-patch config.ROOT_DIR 与 config.SESSION_DIR 到 tmpdir，
测试全程不碰 L:\\xlly-portable\\data（那是实盘数据）。
"""
import io
import json
import os
import shutil
import sys
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402

from xlly_harness import config  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.storage import task_checkpoint as T  # noqa: E402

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


# ── 隔离：数据根与会话根都指到临时目录 ───────────────────
DATA = tmpdir("taskckpt")
shutil.rmtree(DATA, ignore_errors=True)
os.makedirs(DATA, exist_ok=True)
config.ROOT_DIR = DATA
config.SESSION_DIR = os.path.join(DATA, "sessions")
config.TASK_ENABLED = True
config.TASK_AUTOSAVE_STEPS = 5
config.TASK_KEEP = 50
STATE["workspace"] = "default"
STATE["session"] = "main"
STATE["cwd"] = DATA
STATE["model"] = None
STATE.pop("_history", None)

# 假时钟：updated 严格递增，「最新在前」与 prune 才有确定答案
_clock = {"n": 0}


def _fake_now():
    _clock["n"] += 1
    m, s = divmod(_clock["n"], 60)
    return "2026-10-08 21:%02d:%02d" % (m, s)


T._now = _fake_now

HIST = [{"role": "system", "content": "系统提示词不进尾巴"},
        {"role": "user", "content": "给导出功能加进度条"},
        {"role": "assistant", "content": "好的", "reasoning_content": "想一下怎么改"}]
SUBS = [{"id": "t1", "title": "改 UI", "status": "done", "note": "已提交"},
        {"id": "t2", "title": "写测试", "status": "pending", "note": ""}]
PINS = ["结论：进度条走 SSE，不轮询"]

print("=== A) 保存 / 载入 往返 ===")
tid = T.save(HIST, title="导出进度条", step=3, subtasks=SUBS, pins=PINS,
             last_tool="edit_file", last_content="改好了", origin="manual")
check_true("task_id 形如 t-YYYYMMDD-HHMMSS-xxxx",
           bool(tid) and tid.startswith("t-") and len(tid) == 22, tid)
check_true("两次 new_task_id 不重复", T.new_task_id() != T.new_task_id())
d = T.load(tid) or {}
check("title 往返", d.get("title"), "导出进度条")
check("step 往返", d.get("step"), 3)
check("session 往返", d.get("session"), "main")
check("cwd 往返", d.get("cwd"), DATA)
check("workspace 往返", d.get("workspace"), "default")
check("subtasks 往返",
      [(x["id"], x["title"], x["status"], x["note"]) for x in d.get("subtasks") or []],
      [("t1", "改 UI", "done", "已提交"), ("t2", "写测试", "pending", "")])
check("pins 往返", d.get("pins"), PINS)
check("origin 往返", d.get("origin"), "manual")
check("last_tool 往返", d.get("last_tool"), "edit_file")
check("last_content 往返", d.get("last_content"), "改好了")
check("get 是 load 的别名", (T.get(tid) or {}).get("task_id"), tid)
check_true("journal_ref 是字典", isinstance(d.get("journal_ref"), dict))
check("history_ref 指向 history.db",
      os.path.basename((d.get("history_ref") or {}).get("db", "")), "history.db")
check("history_ref 条数不含 system",
      (d.get("history_ref") or {}).get("count"), 2)
check("history_tail 跳过 system 且不存 reasoning",
      [(m["role"], m["content"]) for m in d.get("history_tail") or []],
      [("user", "给导出功能加进度条"), ("assistant", "好的")])

print()
print("=== A2) 磁盘上的文件 ===")
p = T.path(tid)
check_true("文件落在 <DATA>/tasks/<id>.json",
           p == os.path.join(DATA, "tasks", tid + ".json"), p)
check_true("文件存在", os.path.isfile(p), p)
with open(p, encoding="utf-8") as f:
    raw = f.read()
j = json.loads(raw)
check("磁盘 JSON schema", j.get("schema"), 1)
check("磁盘 JSON task_id", j.get("task_id"), tid)
check_true("中文按 UTF-8 原样存", "导出进度条" in raw)
check_true("reasoning_content 没落盘", "reasoning_content" not in raw)
check_true("创建时间 <= 更新时间", j.get("created") <= j.get("updated"),
           (j.get("created"), j.get("updated")))

print()
print("=== B) 列表 / 删除 ===")
items = T.listing()
check_true("listing 含该断点", any(x["task_id"] == tid for x in items), len(items))
check_true("摘要字段齐全",
           all(k in items[0] for k in ("task_id", "title", "status",
                                       "step", "updated", "session")),
           sorted(items[0]))
tid2 = T.save(HIST, title="更晚的断点")
check_true("手动再存一次是新断点（不覆盖上一个）", tid2 != tid, (tid, tid2))
check("最新在前", [x["task_id"] for x in T.listing(limit=2)], [tid2, tid])
check_true("delete 删掉文件与条目",
           T.delete(tid2) and not os.path.exists(T.path(tid2))
           and all(x["task_id"] != tid2 for x in T.listing()),
           T.path(tid2))
check("delete 不存在的 id 返回 False", T.delete(tid2), False)

print()
print("=== C) 历史尾巴截断 ===")
long_hist = [{"role": "user" if i % 2 else "assistant",
              "content": "#%d " % i + "字" * 3000,
              "reasoning_content": "思考" * 500} for i in range(50)]
tid3 = T.save(long_hist, title="超长历史")
d3 = T.load(tid3) or {}
tail = d3.get("history_tail") or []
check_true("尾巴条数 ≤ 20（实际 %d）" % len(tail), 0 < len(tail) <= 20, len(tail))
check_true("每条 ≤ 2000 字符",
           all(len(m.get("content") or "") <= 2000 for m in tail),
           max(len(m.get("content") or "") for m in tail))
check_true("留下的是最后 20 条", str(tail[-1].get("content", "")).startswith("#49"),
           str(tail[-1].get("content", ""))[:8])
check_true("reasoning_content 一律不带", all("reasoning_content" not in m
                                              for m in tail))
check_true("文件大小在上限内（20 条 × 2000 字，UTF-8 汉字 3 字节 ≈ 120KB）",
           os.path.getsize(T.path(tid3)) < 20 * 2000 * 3 + 8192,
           os.path.getsize(T.path(tid3)))

print()
print("=== D) autosave：开关、节流、复用 ===")
STATE["session"] = "auto"
n0 = len(T.listing(limit=0))
config.TASK_ENABLED = False
check("TASK_ENABLED=False 不落盘", T.autosave(HIST, 10), None)
check("TASK_ENABLED=False 文件数不变", len(T.listing(limit=0)), n0)
config.TASK_ENABLED = True
config.TASK_AUTOSAVE_STEPS = 0
check("AUTOSAVE_STEPS=0 不落盘", T.autosave(HIST, 10), None)
check("AUTOSAVE_STEPS=0 文件数不变", len(T.listing(limit=0)), n0)
config.TASK_AUTOSAVE_STEPS = 2
check("不是 N 的倍数不落盘（step=3）", T.autosave(HIST, 3), None)
check("不落盘时文件数也不变", len(T.listing(limit=0)), n0)
a1 = T.autosave(HIST, 2, last_tool="edit_file", last_content="改到一半")
check_true("step=2 落盘", bool(a1), a1)
check("重复调用复用同一个 task_id",
      T.autosave(HIST, 4, last_tool="run_tests"), a1)
da = T.load(a1) or {}
check("autosave 的 origin", da.get("origin"), "autosave")
check("autosave 刷新了 step", da.get("step"), 4)
check("autosave 刷新了 last_tool", da.get("last_tool"), "run_tests")
check("本会话只产生一个断点文件",
      len([x for x in T.listing(limit=0) if x["session"] == "auto"]), 1)
T.reset()
check("清缓存后（模拟重启）自动接手同一份草稿", T.autosave(HIST, 6), a1)
check("草稿升级：手动 save 接管而不是新建",
      T.save(HIST, title="升级后的正式断点"), a1)
check("升级后 origin=manual", (T.load(a1) or {}).get("origin"), "manual")
check("升级后保留第一次的 created",
      (T.load(a1) or {}).get("created"), da.get("created"))
a4 = T.autosave(HIST, 8)
check_true("升级后 autosave 另开一份草稿（不写在正式断点上）",
           bool(a4) and a4 != a1, a4)

print()
print("=== E) CLI（cli/task_cmds.py）===")
from xlly_harness.cli import task_cmds as CLI  # noqa: E402

STATE["_history"] = HIST          # 模拟 agent/loop.py 挂上的活句柄
STATE["session"] = "cli"
buf = io.StringIO()
with redirect_stdout(buf):
    tid_cli = CLI.cmd_save("命令行存的断点")
check_true("cmd_save 返回 task_id", bool(tid_cli) and tid_cli.startswith("t-"),
           tid_cli)
check_true("cmd_save 打印了文件路径", T.path(tid_cli) in buf.getvalue(),
           buf.getvalue()[:80])
check("cmd_save 记的是 cli 会话", (T.load(tid_cli) or {}).get("session"), "cli")

buf = io.StringIO()
with redirect_stdout(buf):
    rows = CLI.cmd_list("")
out = buf.getvalue()
check_true("cmd_list 有表头", "task_id" in out and "标题" in out, out[:70])
check_true("cmd_list 含新断点", any(x["task_id"] == tid_cli for x in rows),
           len(rows))
check("cmd_list --all 也返回列表", len(CLI.cmd_list("--all")), len(T.listing(limit=0)))

STATE["session"] = "elsewhere"
STATE["cwd"] = os.path.dirname(DATA)          # 故意指到别处
buf = io.StringIO()
with redirect_stdout(buf):
    d_loaded = CLI.cmd_load(tid_cli)
check("cmd_load 返回断点字典", (d_loaded or {}).get("task_id"), tid_cli)
check("cmd_load 切回断点会话", STATE.get("session"), "cli")
check("cmd_load 恢复工作目录", STATE.get("cwd"), DATA)
check("cmd_load 写了状态栏要读的 STATE", STATE.get("task_title"), "命令行存的断点")
check_true("cmd_load 打印了标题", "命令行存的断点" in buf.getvalue(),
           buf.getvalue()[:60])

buf = io.StringIO()
with redirect_stdout(buf):
    ok_rm = CLI.cmd_rm(tid_cli)
check("cmd_rm 成功", ok_rm, True)
check_true("cmd_rm 打印了删了什么", tid_cli in buf.getvalue(), buf.getvalue()[:60])
check_true("cmd_rm 后文件没了", not os.path.exists(T.path(tid_cli) or "x"),
           T.path(tid_cli))
check("cmd_rm 不存在的 id 返回 False", CLI.cmd_rm("t-19700101-000000-0000"), False)
buf = io.StringIO()
with redirect_stdout(buf):
    check("cmd_load 不存在的 id 返回 None",
          CLI.cmd_load("t-19700101-000000-0000"), None)
buf = io.StringIO()
with redirect_stdout(buf):
    CLI.handle("", "")
check_true("空参数打用法行", "/task" in buf.getvalue(), buf.getvalue()[:40])
check("handle('list') 可用", len(CLI.handle("list", "")), len(T.listing(limit=20)))

print()
print("=== F) 模拟被杀后重启（清缓存 + 重新导入模块）===")
import importlib  # noqa: E402

T.reset()
check_true("reset 清空了会话映射", not T._SESSION_TASK, dict(T._SESSION_TASK))
importlib.reload(T)
T._now = _fake_now          # 重新导入会把假时钟也冲掉，重新装上
check_true("重启后仍列得出断点",
           any(x["task_id"] == tid for x in T.listing()), len(T.listing()))
check_true("重启后仍读得出断点", (T.load(tid) or {}).get("task_id") == tid)
check_true("重启后文件仍在盘上", os.path.isfile(T.path(tid)), T.path(tid))
check("重启后 title 没丢", (T.load(tid) or {}).get("title"), "导出进度条")

print()
print("=== G) mark_status ===")
check_true("mark_status(running -> paused)", T.mark_status(tid, "paused"))
check("状态已持久化", (T.load(tid) or {}).get("status"), "paused")
check_true("listing 里状态同步",
           any(x["task_id"] == tid and x["status"] == "paused"
               for x in T.listing(limit=0)))
check_true("再改回 running", T.mark_status(tid, "running"))
check("running 已持久化", (T.load(tid) or {}).get("status"), "running")
check("未知状态被拒", T.mark_status(tid, "bogus"), False)
check("不存在的 id 返回 False",
      T.mark_status("t-19700101-000000-0000", "done"), False)

print()
print("=== I) 脏文件 / 非法 id / 空历史 ===")
tdir = os.path.join(DATA, "tasks")
with open(os.path.join(tdir, "queue.json"), "w", encoding="utf-8") as f:
    f.write("{}")
with open(os.path.join(tdir, "t-broken.json"), "w", encoding="utf-8") as f:
    f.write("{不是 json")
with open(os.path.join(tdir, "0fcfce72e3ba.json"), "w", encoding="utf-8") as f:
    f.write("{}")
check_true("listing 跳过别人的文件与坏文件",
           all(x["task_id"] not in ("queue", "0fcfce72e3ba")
               for x in T.listing(limit=0)))
check("坏文件读出来是 None", T.load("t-broken"), None)
check_true("delete 非法 id 返回 False", T.delete("../../evil") is False)
check("path 非法 id 返回空串", T.path("../x"), "")
check("save 显式非法 id 被拒（不改写别的断点）",
      T.save(HIST, task_id="../../evil"), "")
check("被拒后原断点没被动", (T.load(tid) or {}).get("title"), "导出进度条")
tid_empty = T.save([], title="空历史")
check_true("空历史也能存", bool(tid_empty), tid_empty)
check("空历史的尾巴是空表", (T.load(tid_empty) or {}).get("history_tail"), [])
check_true("listing 不因坏文件报错退出", isinstance(T.listing(limit=0), list))

print()
print("=== J) 批处理进度适配（batch/runner.py 的探测契约）===")
p1 = T.save_progress("t-batch-ok", {"task": "修死链", "total": 3, "done": 2,
                                    "steps": ["a", "b", "c"],
                                    "results": [{"index": i, "output": "x" * 900}
                                                for i in range(60)]})
check_true("save_progress 返回 id", bool(p1) and p1.startswith("t-"), p1)
pr = T.load_progress("t-batch-ok") or {}
check("load_progress 读回 done", pr.get("done"), 2)
check_true("progress.results 被限制条数（≤%d）" % T.MAX_PROGRESS_ROWS,
           len(pr.get("results") or []) == T.MAX_PROGRESS_ROWS,
           len(pr.get("results") or []))
check_true("progress 里长字符串被截断",
           all(len(r.get("output") or "") <= T.MAX_CONTENT_CHARS
               for r in pr.get("results") or []),
           max(len(r.get("output") or "") for r in pr.get("results") or []))
check("同一个 id 复用同一份文件（不每步新建）",
      T.save_progress("t-batch-ok", {"done": 3}), p1)
check("再次读回刷新后的 done", (T.load_progress("t-batch-ok") or {}).get("done"), 3)
check("批处理断点 origin=batch", (T.load(p1) or {}).get("origin"), "batch")
check_true("批处理断点能被 /task list 看见",
           any(x["task_id"] == p1 for x in T.listing(limit=0)), p1)
p2 = T.save_progress(r"L:\some\dir\plan.md", {"task": "路径型 id", "done": 1})
check_true("路径型 task_id 被安全映射（不含分隔符）",
           bool(p2) and ":" not in p2 and "\\" not in p2 and "/" not in p2, p2)
check("路径型 id 稳定（两次同一个文件）",
      T.save_progress(r"L:\some\dir\plan.md", {"done": 2}), p2)
check("没存过进度的 id 读回 None",
      T.load_progress("t-19700101-000000-0000"), None)
check("普通断点（没有 progress）读回 None", T.load_progress(tid), None)
check_true("save_progress 收非法 payload 不崩",
           bool(T.save_progress("t-batch-bad", None)), "")

print()
print("=== H) prune 只留最新 N 个 ===")
before = T.listing(limit=0)
expect_keep = [x["task_id"] for x in before[:2]]
check_true("裁之前至少 3 个（实际 %d）" % len(before), len(before) >= 3)
check("prune(keep=2) 返回删除数", T.prune(keep=2), len(before) - 2)
after = T.listing(limit=0)
check("裁完只剩 2 个", len(after), 2)
check("留下的就是最新两个", [x["task_id"] for x in after], expect_keep)
check_true("留下的文件都在、旧文件真被删了",
           all(os.path.isfile(T.path(i)) for i in expect_keep)
           and all(not os.path.isfile(T.path(x["task_id"])) for x in before[2:]),
           [T.path(i) for i in expect_keep])
check("keep=0 不裁剪（配置读歪了也不能清空存档）", T.prune(keep=0), 0)
check("keep 缺省读 config.TASK_KEEP=50，不必裁", T.prune(), 0)

shutil.rmtree(DATA, ignore_errors=True)

print()
if fails:
    print("失败 %d 项：%s" % (len(fails), "; ".join(fails)))
    sys.exit(1)
print("task_checkpoint 测试全部通过")
