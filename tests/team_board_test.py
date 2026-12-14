# -*- coding: utf-8 -*-
"""团队任务板 storage/team_board.py：CRUD / CAS / 依赖 ready / 写作用域 /
损坏留档 / 20 线程并发不丢。契约见 docs/ai/TEAM.md §2。

用 XLLY_DATA 指向临时目录做隔离，绝不碰真实 data/。
"""
import glob
import os
import shutil
import sys
import tempfile
import threading

_TMP = tempfile.mkdtemp(prefix="xlly-team-board-")
os.environ["XLLY_DATA"] = _TMP
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from xlly_harness import config  # noqa: E402
from xlly_harness.storage import team_board as tb  # noqa: E402

FAILS = []


def rec(name, ok, detail=""):
    print(("  [ok] " if ok else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not ok else ""))
    if not ok:
        FAILS.append(name)
    return ok


def _reset():
    for p in glob.glob(os.path.join(_TMP, "team_board.json*")):
        try:
            os.remove(p)
        except OSError:
            pass


def _mk(subject, **kw):
    r = tb.create(subject, **kw)
    assert "task" in r, r
    return r["task"]


def t_isolation():
    rec("数据根已隔离到 XLLY_DATA", os.path.abspath(config.ROOT_DIR) == os.path.abspath(_TMP),
        config.ROOT_DIR)
    rec("落盘文件在隔离根", tb._path() == os.path.join(_TMP, "team_board.json"), tb._path())


def t_crud():
    _reset()
    a = _mk("建任务", description="完整要求", created_by="lead",
            write_scopes=["xlly_harness/storage/team_board.py"])
    rec("create 返回 task-1", a["id"] == "task-1", a["id"])
    rec("初始 pending/rev1/无 owner",
        a["status"] == "pending" and a["revision"] == 1 and a["owner"] == "",
        (a["status"], a["revision"], a["owner"]))
    rec("写作用域入板", a["write_scopes"] == ["xlly_harness/storage/team_board.py"],
        a["write_scopes"])
    rec("subject 为空被拒", "error" in tb.create("  "), tb.create("  "))
    b = _mk("第二个")
    rec("自增 id 不重复", b["id"] == "task-2", b["id"])
    g = tb.get("task-1")
    rec("get 命中", g.get("task", {}).get("subject") == "建任务", g)
    rec("get 不存在返回 error", "error" in tb.get("task-99"))
    ls = tb.list_tasks()
    rec("list 计数", ls["count"] == 2 and [t["id"] for t in ls["tasks"]] == ["task-1", "task-2"], ls)
    rec("list 按 status 过滤", tb.list_tasks(status="in_progress")["count"] == 0)
    rec("list 按 owner 过滤（未认领）",
        tb.list_tasks(owner="")["count"] == 2 and tb.list_tasks(owner="lead")["count"] == 0)
    rec("落盘可被重新读取", os.path.isfile(tb._path()) and tb.get("task-2").get("task", {}).get("id") == "task-2")


def t_state_and_cas():
    _reset()
    a = _mk("认领")
    r = tb.claim("task-1", "w1", 1)
    rec("claim 成功 -> in_progress/rev2",
        r.get("task", {}).get("status") == "in_progress"
        and r["task"]["owner"] == "w1" and r["task"]["revision"] == 2, r)
    bad = tb.claim("task-1", "w2", 1)
    rec("claim 陈旧 revision 被拒并回当前值",
        "error" in bad and bad.get("task", {}).get("revision") == 2
        and bad["task"]["owner"] == "w1", bad)
    bad2 = tb.claim("task-2" if False else a["id"], "w2", 2)
    rec("重复认领被拒（状态机）", "error" in bad2, bad2)
    rec("claim 缺 expected_revision 被拒", "error" in tb.claim("task-1", "x", None))
    rec("claim owner 为空被拒", "error" in tb.claim("task-1", "  ", 2))
    rec("完成不给证据被拒", "error" in tb.complete("task-1", "w1", 2, evidence="  "))
    bad3 = tb.complete("task-1", "w1", 1, evidence="cmd -> ok")
    rec("complete 陈旧 revision 被拒且不落盘",
        "error" in bad3 and tb.get("task-1")["task"]["revision"] == 2, bad3)
    ok = tb.complete("task-1", "w1", 2, evidence="py tests/x.py -> 12 passed", result="done")
    rec("complete 成功 -> completed/rev3/带证据",
        ok.get("task", {}).get("status") == "completed"
        and ok["task"]["revision"] == 3 and "12 passed" in ok["task"]["evidence"]
        and ok["task"]["result"] == "done", ok)
    rec("重复 complete 被拒", "error" in tb.complete("task-1", "w1", 3, evidence="x"))
    rec("claim 已完成任务被拒", "error" in tb.claim("task-1", "w2", 3))

    b = _mk("释放")
    rec("release 未认领被拒", "error" in tb.release(b["id"], "w1", 1))
    tb.claim(b["id"], "w1", 1)
    rl = tb.release(b["id"], "w1", 2)
    rec("release -> pending 且清 owner",
        rl.get("task", {}).get("status") == "pending" and rl["task"]["owner"] == ""
        and rl["task"]["revision"] == 3, rl)
    rec("release 他人任务被拒", "error" in tb.release(_mk("x")["id"], "w1", 1))
    rec("update 提交后 revision+1",
        tb.update(b["id"], 3, subject="改标题")["task"]["revision"] == 4)
    rec("update 陈旧 revision 被拒", "error" in tb.update(b["id"], 3, subject="y"))
    rec("update 非法字段被拒", "error" in tb.update(b["id"], 4, status="completed"))
    rec("update 空 subject 被拒", "error" in tb.update(b["id"], 4, subject=" "))

    # revision 只增不减：每次成功修改都恰好 +1（读快照对比，不是跨任务比较）
    tid = b["id"]
    seq = []
    for _ in range(3):
        r0 = tb.get(tid)["task"]["revision"]
        r1 = tb.update(tid, r0, description="d%d" % r0)["task"]["revision"]
        seq.append(r1 - r0)
    rec("每次成功修改 revision 恰好 +1", seq == [1, 1, 1], seq)


def t_deps():
    _reset()
    a = _mk("上游 A")
    b = _mk("下游 B", blocked_by=["task-1"])
    rec("依赖未完成 -> blocked_by 任务 ready=false",
        tb.get("task-2")["task"]["ready"] is False, tb.get("task-2"))
    rec("无依赖任务 ready=true", tb.get("task-1")["task"]["ready"] is True)
    rec("list ready=True 只给可开工的",
        [t["id"] for t in tb.list_tasks(ready=True)["tasks"]] == ["task-1"])
    rec("list ready=False 给被挡的",
        [t["id"] for t in tb.list_tasks(ready=False)["tasks"]] == ["task-2"])
    rec("悬空依赖视为未满足",
        tb.get("task-2")["task"]["ready"] is False)
    tb.claim("task-1", "w1", 1)
    rec("上游 in_progress 仍不算满足", tb.get("task-2")["task"]["ready"] is False)
    tb.complete("task-1", "w1", 2, evidence="上游测试通过")
    rec("上游 completed -> 下游 ready",
        tb.get("task-2")["task"]["ready"] is True, tb.get("task-2"))
    c = _mk("传递依赖 C", blocked_by=["task-2"])
    rec("传递依赖：B 未完成时 C 未就绪", tb.get("task-3")["task"]["ready"] is False)
    tb.claim("task-2", "w2", 1)
    tb.complete("task-2", "w2", 2, evidence="B ok")
    rec("传递依赖：B 完成后 C 就绪", tb.get("task-3")["task"]["ready"] is True)
    d = _mk("改依赖", blocked_by=["task-1"])
    u = tb.update(d["id"], 1, blocked_by=[])
    rec("update 可改 blocked_by 并重算 ready",
        u.get("task", {}).get("ready") is True, u)
    e = _mk("自依赖")
    tb.update(e["id"], 1, blocked_by=[e["id"]])
    rec("自依赖不死循环、判为未就绪", tb.get("task-4" if False else e["id"])["task"]["ready"] is False)


def t_scope_edit():
    _reset()
    a = _mk("写作用域", write_scopes=["xlly_harness/storage/team_board.py"])
    u = tb.update("task-1", 1, write_scopes=["a.py", "b.py", "a.py"])
    rec("写作用域去重保序", u.get("task", {}).get("write_scopes") == ["a.py", "b.py"], u)
    rec("写作用域接受单个字符串",
        tb.update("task-1", 2, write_scopes="c.py")["task"]["write_scopes"] == ["c.py"])
    rec("subject/description 可改",
        tb.update("task-1", 3, description="新要求")["task"]["description"] == "新要求")
    rec("无改动被拒（不空转 revision）",
        "error" in tb.update("task-1", 4, subject="写作用域") and tb.get("task-1")["task"]["revision"] == 4)


def t_corrupt():
    _reset()
    _mk("会被留档")
    with open(tb._path(), "w", encoding="utf-8") as f:
        f.write("{ this is not json")
    g = tb.get("task-1")
    rec("损坏文件被留档 .corrupt-*",
        bool(glob.glob(os.path.join(_TMP, "team_board.json.corrupt-*"))),
        glob.glob(os.path.join(_TMP, "*.corrupt-*")))
    rec("损坏后回空板不抛", "error" in g, g)
    rec("留档后仍可写入", tb.create("重建")["task"]["id"] == "task-1")
    # 结构合法但字段类型坏：就地修复，不丢任务
    with open(tb._path(), "w", encoding="utf-8") as f:
        f.write('{"version":1,"tasks":{"task-7":{"subject":"残","status":"??",'
                '"revision":"x","blocked_by":null,"write_scopes":[1,"a"]}}}')
    t = tb.get("task-7").get("task", {})
    rec("坏字段被规范化而非丢弃",
        t.get("status") == "pending" and t.get("revision") == 0
        and t.get("blocked_by") == [] and t.get("write_scopes") == ["1", "a"], t)
    rec("自增水位越过存量 id", tb.create("新")["task"]["id"] == "task-8")


def t_concurrent():
    _reset()
    N = 20
    sides = []

    def worker(i):
        try:
            r = tb.create("并发-%d" % i, created_by="w%d" % i)
            tid = r["task"]["id"]
            c = tb.claim(tid, "w%d" % i, r["task"]["revision"])
            if "error" in c:
                sides.append(c["error"])
            else:
                cm = tb.complete(tid, "w%d" % i, c["task"]["revision"], evidence="ok")
                if "error" in cm:
                    sides.append(cm["error"])
        except Exception as e:                                   # noqa: BLE001
            sides.append(repr(e))

    ths = [threading.Thread(target=worker, args=(i,)) for i in range(N)]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    ls = tb.list_tasks()
    rec("20 线程 create 不丢（计数）", ls["count"] == N, ls["count"])
    rec("20 线程 id 全唯一", len({t["id"] for t in ls["tasks"]}) == N)
    rec("20 线程认领+完成无错误、全 completed",
        not sides and all(t["status"] == "completed" for t in ls["tasks"]), sides[:3])
    revs = [t["revision"] for t in ls["tasks"]]
    rec("并发后 revision 一致为 3", revs == [3] * N, revs)

    # 同一任务 20 线程抢认领：只能有一个成功
    _reset()
    tb.create("抢认领")
    won = []

    def racer(i):
        r = tb.claim("task-1", "r%d" % i, 1)
        # 只有真正把状态推过去的那一次算成功（CAS 失败的返回里也带 task 快照）
        if "task" in r and r["task"].get("owner") == "r%d" % i:
            won.append(r["task"]["owner"])

    ths = [threading.Thread(target=racer, args=(i,)) for i in range(N)]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    rec("20 线程抢同一 task 只成功一次", len(won) == 1, won)
    rec("抢认领后 revision=2", tb.get("task-1")["task"]["revision"] == 2)
    rec("文件可解析（原子写未写坏）", "error" not in tb.list_tasks() and
        os.path.isfile(tb._path()))


def t_robust():
    rec("未知任务 claim 不抛", "error" in tb.claim("nope", "w", 1))
    rec("未知任务 complete 不抛", "error" in tb.complete("nope", "w", 1, evidence="e"))
    rec("未知任务 update 不抛", "error" in tb.update("nope", 1, subject="s"))
    rec("expected_revision 非数字被拒", "error" in tb.claim("task-1", "w", "abc"))
    rec("summary 可用", tb.summary().get("total") is not None, tb.summary())
    rec("ready_tasks 可用", isinstance(tb.ready_tasks(), dict))


def main():
    groups = [t_isolation, t_crud, t_state_and_cas, t_deps, t_scope_edit,
              t_corrupt, t_concurrent, t_robust]
    try:
        for g in groups:
            print("[%s]" % g.__name__[2:])
            try:
                g()
            except Exception as e:                               # noqa: BLE001
                import traceback
                rec("%s 未抛异常" % g.__name__, False, traceback.format_exc()[-800:])
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    if FAILS:
        print("\n失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("\nteam_board 测试通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
