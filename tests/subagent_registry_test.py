# -*- coding: utf-8 -*-
"""子 Agent 运行表 + 信箱（storage/subagent_registry.py）回归测试。

覆盖（对应 docs/ai/TEAM.md §3）：
  A. 注册：id 形如 sa-<hex8>、字段齐全、落盘到 $XLLY_DATA/subagents/<id>.json、
     每个 Agent 一份文件（同 id 不会被覆盖）、缺省 name
  B. 查询：get / list_agents（state 过滤、非法 state 如实报错、running 优先排序）
  C. 信箱：send 追加落盘、inbox 纯读（不自动置已读）、unread_only、
     mark_read 按 id / 全部、空正文拒绝、超长正文截断不丢
  D. 终态：finish done/failed/cancelled、非法 state 拒绝、重复 finish 被拒绝（不覆盖真相）
  E. 跨进程只读：list_agents(host=False) 走文件、另一进程写进去的也看得见
  F. 原子写 / 坏文件留档 / 异常输入一律 {"error"} 不抛
  G. 并发：20 线程同时发信 + 8 线程同时注册，一条不丢

隔离：**import 之前**就用 `XLLY_DATA` 把进程级数据根钉到临时目录（同
`team_board_test.py` 的做法），`config` 一被导入就是隔离根，不存在
「先按真实 data/ 定型、之后再 monkeypatch」的窗口；另加一道跨盘符安全的
硬隔离闸兜底。**全程不碰真实 data/**。
"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading

# ── 进程级隔离（必须在 import xlly_harness 之前）──────────────────────────
# [2026-10-22 修·verifier2 实跑] 原来靠 `tmpdir()` + `config.ROOT_DIR = DATA`：
#   a) `tmpdir()` 在仓库 .selftest 不可写时会回退到 tempfile（C:），而真实数据根
#      在 E:，`os.path.commonpath()` 跨盘符**直接抛 ValueError** —— 硬隔离闸
#      自己把测试炸了（exit=1，连崩 3 次，不是偶发）；
#   b) `DATA` 在 import 阶段才计算，那时 `config` 已按真实数据根定型，隔离只
#      靠事后改全局变量，任何一处提前读 `_dir()` 都会落到真实 data/。
# 现在先把 XLLY_DATA 指到临时根再 import，配置和模块读到的**一开始就是**隔离根。
# 注意：这里**不保留**调用方传进来的 XLLY_DATA —— 它可能正是真实数据根（实测
# `XLLY_DATA=<便携根>/data` 时旧写法会往里写），隔离必须无条件生效。
_TMP = tempfile.mkdtemp(prefix="xlly-subagent-registry-")
os.environ["XLLY_DATA"] = _TMP

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401   （顺带把仓库根放进 sys.path）

from xlly_harness import config  # noqa: E402
from xlly_harness.storage import subagent_registry as R  # noqa: E402

fails = []


def rec(name, ok, extra=""):
    print("  %-52s %s %s" % (name, "[ok]" if ok else "[!!]", extra))
    if not ok:
        fails.append(name)


def check(name, got, want):
    ok = got == want
    print("  %-52s %-16r %s" % (name, got, "[ok]" if ok else "!! 期望 %r" % want))
    if not ok:
        fails.append(name)


def is_err(r):
    return isinstance(r, dict) and set(r) == {"error"} and isinstance(r["error"], str) and r["error"]


def no_raise(fn, *a, **kw):
    """调一次，返回 (结果, 异常)；用来断言「绝不抛」。"""
    try:
        return fn(*a, **kw), None
    except Exception as e:                                       # noqa: BLE001
        return None, e


def _norm(p):
    """跨平台归一化路径：realpath + normcase（Windows 大小写不敏感、分隔符统一）。"""
    raw = str(p)
    if os.sep == "/":
        raw = raw.replace("\\", "/")
    else:
        raw = raw.replace("/", "\\")
    try:
        p = os.path.realpath(os.path.abspath(raw))
    except Exception:                                            # noqa: BLE001
        p = os.path.abspath(raw)
    return os.path.normcase(os.path.normpath(p))


def _is_inside(child, parent):
    """child 是否落在 parent 之内（含相等）。

    **不用 `os.path.commonpath`**：不同盘符时它直接抛 ValueError（Windows 上
    `C:\\temp` vs `E:\\...\\data` 就是这种情况），隔离闸自己把测试炸掉。
    这里换成「归一化 + 前缀比较」，并补上分隔符，避免 `C:\\data2` 被误判成
    `C:\\data` 的子目录。
    """
    c, p = _norm(child), _norm(parent)
    if c == p:
        return True
    if not p.endswith(os.sep):
        p += os.sep
    return c.startswith(p)


# 隔离闸：**不抛**。真实数据根是「不设 XLLY_DATA 时 config 会推断出的那个」，
# 而这里 XLLY_DATA 已在 import 前钉到临时根，两者正常不会是同一个 —— 万一
# 指向了真实数据根，宁可不跑，也不往用户 data/ 里写测试记录。
_real_root = os.path.join(ROOT, "..", "data")        # <便携根>/data，不做存在性检查
if _is_inside(_TMP, _real_root) or _is_inside(config.ROOT_DIR, _real_root):
    print("拒绝运行：隔离根 %s 落在真实数据根 %s 之内"
          % (config.ROOT_DIR, _real_root))
    sys.exit(2)
DATA = _TMP
config.ROOT_DIR = DATA
SUB = os.path.join(DATA, "subagents")
rec("XLLY_DATA 在 import 前已钉到隔离根（进程级隔离）",
    _norm(config.ROOT_DIR) == _norm(_TMP) and os.environ.get("XLLY_DATA") == _TMP,
    config.ROOT_DIR)
rec("隔离根不在真实数据根之内（跨盘符不崩）", not _is_inside(DATA, _real_root), DATA)
rec("_is_inside 跨盘符返回 False（不抛）",
    not _is_inside(r"C:\nowhere\x", r"D:\elsewhere"), "")
rec("_is_inside 同盘前缀不误判（data2 不在 data 里）",
    not _is_inside(r"E:\p\data2", r"E:\p\data"), "")
rec("_is_inside 真子目录返回 True", _is_inside(r"E:\p\data\subagents", r"E:\p\data"), "")
shutil.rmtree(SUB, ignore_errors=True)
os.makedirs(DATA, exist_ok=True)

print("=== A) 注册 ===")
r = R.register("researcher", role="researcher", task="查资料", task_id="task-3")
rec("register 返回 agent", "agent" in r, sorted(r.keys()))
a1 = r["agent"]
rec("id 形如 sa-<hex8>", bool(re.match(r"^sa-[0-9a-f]{8}$", a1["id"])), a1["id"])
check("state=running", a1["state"], "running")
check("name 保留", a1["name"], "researcher")
check("role 保留", a1["role"], "researcher")
check("task_id 保留", a1["task_id"], "task-3")
check("pid 是本进程", a1["pid"], os.getpid())
rec("thread 非空", bool(a1["thread"]), a1["thread"])
check("inbox 从空开始", a1["inbox"], [])
rec("started_ts 非空", bool(a1["started_ts"]), a1["started_ts"])
p1 = os.path.join(SUB, a1["id"] + ".json")
rec("落盘 $XLLY_DATA/subagents/<id>.json", os.path.isfile(p1), p1)
with open(p1, "r", encoding="utf-8") as f:
    disk = json.load(f)
check("盘上 version=1", disk.get("version"), 1)
with open(p1, "rb") as f:
    rec("UTF-8 落盘（中文不转义）", "查资料" in f.read().decode("utf-8"), "")

r2 = R.register("", role="coder", task="写码")
a2 = r2["agent"]
rec("两个 id 不同", a1["id"] != a2["id"], a2["id"])
check("name 缺省 agent-<后4位>", a2["name"], "agent-" + a2["id"][-4:])
check("name 缺省长度", len(a2["name"]), 10)
check("两个 Agent 两份文件", len([n for n in os.listdir(SUB) if n.endswith(".json")]), 2)

print("=== B) 查询 ===")
g = R.get(a1["id"])
check("get 命中", g["agent"]["id"], a1["id"])
rec("get 不存在的 id 回 error", is_err(R.get("sa-deadbeef")), R.get("sa-deadbeef"))
lst = R.list_agents()
check("list 计数", lst["count"], 2)
rec("list 全都是 running", all(x["state"] == "running" for x in lst["agents"]), "")
check("list_agents(state='done') 为空", R.list_agents(state="done")["count"], 0)
check("list_agents(state='running') 为 2", R.list_agents(state="running")["count"], 2)
bad = R.list_agents(state="zombie")
rec("非法 state 如实报错（不是静默回全表）", is_err(bad), bad)
_mutated = R.list_agents()
_mutated["agents"][0].setdefault("inbox", []).append({"id": "zz"})
_mutated["agents"][0]["state"] = "hacked"
rec("list 返回的是副本（改它不污染盘）",
    R.get(_mutated["agents"][0]["id"])["agent"]["state"] == "running"
    and not any(m.get("id") == "zz"
                for m in R.get(_mutated["agents"][0]["id"])["agent"]["inbox"]), "")

print("=== C) 信箱 ===")
s = R.send(a1["id"], "先看 docs/ai/TEAM.md §3", sender="lead")
rec("send 成功", "message" in s, sorted(s.keys()))
check("第一条 id=m1", s["message"]["id"], "m1")
check("sender 记录", s["message"]["from"], "lead")
check("未读", s["message"]["read"], False)
s2 = R.send(a1["id"], "第二条", sender="alice")
check("第二条 id=m2", s2["message"]["id"], "m2")
inb = R.inbox(a1["id"])
check("unread_only 默认取回 2 条", inb["count"], 2)
check("unread 计数", inb["unread"], 2)
check("inbox 是纯读（再读仍是未读）", R.inbox(a1["id"])["unread"], 2)
check("全部读回 2 条", R.inbox(a1["id"], unread_only=False)["count"], 2)
inbox_disk = json.load(open(p1, "r", encoding="utf-8"))["inbox"]
check("信箱立刻落盘", len(inbox_disk), 2)
check("落盘正文完整", inbox_disk[0]["text"], "先看 docs/ai/TEAM.md §3")
empty = R.send(a1["id"], "   \n  ")
rec("空正文拒绝", is_err(empty), empty)
long_text = "x" * (R.MAX_TEXT + 50)
sl = R.send(a1["id"], long_text)
check("超长正文不丢（落盘有截断标注）", ("已截断" in sl["message"]["text"]), True)
check("超长正文长度被限制", len(sl["message"]["text"]) <= R.MAX_TEXT + 40, True)
R.mark_read(a1["id"], ["m2"])
check("mark_read(m2) 后未读=2（m1 + 截断那条）", R.inbox(a1["id"])["unread"], 2)
miss = R.mark_read(a1["id"], ["m2", "m999"])
check("mark_read 已读条数", miss["read"], 0)
rec("mark_read 不存在的 id 如实报 missing", miss.get("missing") == ["m999"], miss.get("missing"))
R.mark_read(a1["id"])
check("mark_read(None) 全部置已读", R.inbox(a1["id"], unread_only=False)["unread"], 0)
check("全读后 unread_only 为 0", R.inbox(a1["id"])["count"], 0)
rec("mark_read 非法 ids 回 error", is_err(R.mark_read(a1["id"], "m1")), "")

print("=== D) 终态 ===")
f = R.finish(a1["id"], "done", output="已完成调研")
check("finish done", f["agent"]["state"], "done")
check("output 落盘", R.get(a1["id"])["agent"]["output"], "已完成调研")
again = R.finish(a1["id"], "failed", error="后到的失败")
rec("重复 finish 被拒绝（不把成功改成失败）",
    isinstance(again, dict) and "error" in again and again.get("agent", {}).get("state") == "done",
    (again.get("error") or "")[:40])
check("真相仍是 done", R.get(a1["id"])["agent"]["state"], "done")
check("error 没被后来的覆盖", R.get(a1["id"])["agent"]["error"], "")
rec("finish 非法 state 拒绝", is_err(R.finish(a2["id"], "running")), "")
rec("finish 拼错的 state 拒绝", is_err(R.finish(a2["id"], "dnoe")), "")
R.send(a2["id"], "插一句话")
c = R.finish(a2["id"], "cancelled")
check("cancelled 终态", c["agent"]["state"], "cancelled")
check("cancelled 保留信箱", len(R.get(a2["id"])["agent"]["inbox"]), 1)
a3 = R.register("failer", task="必失败")["agent"]
fb = R.finish(a3["id"], "failed", error="模型 500")
check("failed 记 error", fb["agent"]["error"], "模型 500")
a4 = R.register("blind")["agent"]
f4 = R.finish(a4["id"], "failed")
rec("failed 不给原因也有 error（不假成功）", bool(f4["agent"]["error"]), f4["agent"]["error"])
lst2 = R.list_agents()
# 此刻 4 个真人 Agent 都已是终态；并发段之前先造一个 running 的，验证排序契约
live = R.register("live-sort")["agent"]
lst3 = R.list_agents()
check("list 排序：running 在前", lst3["agents"][0]["state"], "running")
check("list 排序：running 就是那个活着的", lst3["agents"][0]["id"], live["id"])
check("list 全表 4 个（终态）+1 running", lst3["count"], 5)
rec("排序不因 state 变而漏记录", set(x["id"] for x in lst3["agents"]) >=
    set(x["id"] for x in lst2["agents"]), "")
check("list 全表 4 个", lst2["count"], 4)

print("=== E) 跨进程只读 ===")
host_view = R.list_agents(host=False)
check("host=False 也能读到 5 个", host_view["count"], 5)
rec("host=False 返回结构一致", host_view["agents"][0].keys() == lst3["agents"][0].keys(), "")
# 模拟「另一进程」写进一份记录：本进程还没 register 过它，必须能从文件看见
ghost = {"version": 1, "id": "sa-0f0f0f0f", "name": "ghost", "role": "r",
         "task": "外部进程写的", "task_id": "", "state": "running", "output": "",
         "error": "", "pid": 1, "thread": "Thread-x", "inbox": [],
         "started_ts": "2026-10-22 20:00:00", "updated_ts": "2026-10-22 20:00:00"}
ghost_path = os.path.join(SUB, "sa-0f0f0f0f.json")
with open(ghost_path, "w", encoding="utf-8") as fh:
    json.dump(ghost, fh, ensure_ascii=False)
check("跨进程记录被看见", R.list_agents(host=False)["count"], 6)
check("get 也能读跨进程记录", R.get("sa-0f0f0f0f")["agent"]["name"], "ghost")
R.send("sa-0f0f0f0f", "本进程插话")
check("本进程仍可往跨进程记录发信", R.inbox("sa-0f0f0f0f")["count"], 1)
check("host=False 是只读视角（不产生写）", R.list_agents(host=False)["count"], 6)

print("=== F) 坏输入 / 坏文件 / 原子写 ===")
for bad_id in (None, 123, "", "   ", "sa-", "sa-zzzzzzzz", "../../tasks",
               "sa-../x", "sa-1a2b3c4d/../../etc", "x" * 200, "task-1"):
    got, exc = no_raise(R.get, bad_id)
    good = exc is None and isinstance(got, dict) and "error" in got
    rec("get(%r) 不抛且回 error" % (bad_id if not isinstance(bad_id, str) else bad_id[:16]), good, (exc or ""))
for bad_id in (None, "sa-zzzz", "../x"):
    got, exc = no_raise(R.send, bad_id, "hi")
    rec("send(%r) 不抛且回 error" % (bad_id,), exc is None and is_err(got), (exc or ""))
for bad_id in (None, 3.5, "sa-zz"):
    got, exc = no_raise(R.finish, bad_id, "done")
    rec("finish(%r) 不抛且回 error" % (bad_id,), exc is None and is_err(got), (exc or ""))
got, exc = no_raise(R.get, [1, 2])
rec("get(list) 不抛且回 error", exc is None and is_err(got), (exc or ""))
got, exc = no_raise(R.inbox, "sa-nothere1")
rec("inbox 不存在的 id 不抛", exc is None and is_err(got), (exc or ""))
got, exc = no_raise(R.list_agents, state=object())
rec("list_agents(state=object()) 不抛", exc is None and is_err(got), (exc or ""))

# 坏文件：必须改名留档，且不崩、不进表
victim = R.register("victim")["agent"]
vpath = os.path.join(SUB, victim["id"] + ".json")
with open(vpath, "w", encoding="utf-8") as fh:
    fh.write("{这不是 JSON")
got, exc = no_raise(R.get, victim["id"])
rec("坏文件 get 不抛且回 error", exc is None and is_err(got), (exc or ""))
corrupt = [n for n in os.listdir(SUB) if ".corrupt-" in n]
rec("坏文件已改名留档", len(corrupt) == 1 and corrupt[0].startswith(victim["id"]), corrupt)
rec("坏文件名带时间戳", bool(corrupt) and bool(re.search(r"\.corrupt-\d{8}-\d{6}$", corrupt[0])), corrupt)
after = R.list_agents()
rec("get 已把坏文件留档，list 不会再数到它", not after.get("skipped"),
    after.get("skipped"))
rec("坏文件不影响好记录", all(a["id"] != victim["id"] for a in after["agents"]) and after["count"] == len(after["agents"]), after["count"])
# list 直接扫到一个坏文件：必须跳过并如实报 skipped，不能崩、不能静默当成没有
with open(os.path.join(SUB, "sa-0badfeed.json"), "w", encoding="utf-8") as fh:
    fh.write("{又坏了")
after2 = R.list_agents()
rec("list 扫到坏文件如实报 skipped", after2.get("skipped") == 1, after2.get("skipped"))
rec("list 扫到坏文件不崩、好记录还在", after2["count"] == after["count"], after2["count"])

# 非对象 JSON（合法但形状不对）：同样留档，不静默
jpath = os.path.join(SUB, "sa-badbad01.json")
with open(jpath, "w", encoding="utf-8") as fh:
    json.dump([1, 2, 3], fh)
rec("JSON 是数组也回 error", is_err(R.get("sa-badbad01")), "")
rec("数组也进了留档",
    len([n for n in os.listdir(SUB) if n.startswith("sa-badbad01.json.corrupt-")]) == 1, "")

# 半截字段：老版本/手改的容错
half = os.path.join(SUB, "sa-0a0a0a0a.json")
with open(half, "w", encoding="utf-8") as fh:
    json.dump({"id": "sa-0a0a0a0a", "state": "weird", "inbox": [1, 2, {"id": "m1"}],
               "pid": "not-a-pid"}, fh)
hrec = R.get("sa-0a0a0a0a")["agent"]
check("坏 state 归一为 running", hrec["state"], "running")
check("坏 inbox 项被丢", len(hrec["inbox"]), 1)
check("坏 pid 归一为 0", hrec["pid"], 0)
check("缺 name 自动补（agent-<id后4位>）", hrec["name"], "agent-0a0a")

# 原子写：不留 .tmp 残骸
rec("不留 .tmp 残骸", not [n for n in os.listdir(SUB) if n.endswith(".tmp")], "")
# 落盘失败不毁原文件（把目录换成不可写做不到跨平台，这里验证临时文件路径可控）
rec("原子写走 tmp+replace（源码检查）",
    "os.replace" in open(os.path.join(os.path.dirname(os.path.abspath(R.__file__)),
                                      "subagent_registry.py"), encoding="utf-8").read(), "")

print("=== G) 并发 ===")
THREADS, PER = 20, 5
target = R.register("busy")["agent"]["id"]
errors = []


def _sender(i):
    try:
        for k in range(PER):
            got = R.send(target, "t%d-%d" % (i, k), sender="t%d" % i)
            if "error" in got:
                errors.append(got["error"])
    except Exception as e:                                       # noqa: BLE001
        errors.append(repr(e))


ts = [threading.Thread(target=_sender, args=(i,)) for i in range(THREADS)]
[t.start() for t in ts]
[t.join() for t in ts]
rec("20 线程发信无异常", not errors, errors[:3])
inb_all = R.inbox(target, unread_only=False)
check("一条不丢（20*5）", inb_all["count"], THREADS * PER)
check("消息 id 不重复", len(set(m["id"] for m in inb_all["messages"])), THREADS * PER)
check("落盘也一条不丢", len(json.load(open(os.path.join(SUB, target + ".json"), encoding="utf-8"))["inbox"]), THREADS * PER)

made = []
reg_errors = []
before_n = len([n for n in os.listdir(SUB) if n.endswith(".json")])


def _reg(i):
    try:
        got = R.register("w%d" % i, task="并发注册")
        if "error" in got:
            reg_errors.append(got["error"])
        else:
            made.append(got["agent"]["id"])
    except Exception as e:                                       # noqa: BLE001
        reg_errors.append(repr(e))


rt = [threading.Thread(target=_reg, args=(i,)) for i in range(8)]
[t.start() for t in rt]
[t.join() for t in rt]
rec("8 线程注册无异常", not reg_errors, reg_errors[:3])
check("8 个 id 互不相同", len(set(made)), 8)
check("8 份文件都在（原有 8 份 + 新注册里之前没有的）",
      len([n for n in os.listdir(SUB) if n.endswith(".json")]), before_n + len(made))
rec("每个注册的都能读回",
    all(R.get(i).get("agent", {}).get("state") == "running" for i in made), made[:2])

_SUMMARY = {"fails": fails}


def main():
    """快组入口：用例在 import 阶段就已执行完，这里只回报结论并清掉临时隔离根。

    [2026-10-22 修] 原来模块底部一句 `sys.exit(...)` 在 `if __name__` 之前，
    `main()` 永远走不到（形同虚设）；现在由 `__main__` 调 `main()`，
    临时目录的清理也收进来，异常退出时同样清。
    """
    try:
        print()
        if fails:
            print("失败 %d 项：%s" % (len(fails), "; ".join(str(f) for f in fails)))
            return 1
        print("subagent_registry 测试全部通过")
        return 0
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

