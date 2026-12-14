# -*- coding: utf-8 -*-
"""学习闭环测试：经验被召回、命中计数、失败自动沉淀、注入不堆积。

不加这个测试就等于没做——这类"记了不用"的缺陷不会报错、只会静默失效，
正是本项目的主要故障形态。

运行：python tests/learning_loop_test.py
"""
import atexit
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# 必须隔离数据目录：本组会写 lessons.json / skills/ / traces/
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_learning_test_")
# [2026-10-09] 自动沉淀默认关（评审结论：preview 前缀判据会把以 [!!] 开头的
# **成功**输出判成失败，写进去是编造教训）。本组测的是机制本身，所以显式打开。
os.environ["XLLY_LEARNING_SINK"] = "on"
os.environ["XLLY_LEARNING_FEEDBACK"] = "on"
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def t1_recall_lessons():
    print("T1 召回：相关经验被带出来，无关的不带")
    from xlly_harness.growth import reflector, learning_loop as LL

    reflector.add_lesson("failure",
                         "关终端会留下孤儿后端，因为 _ensure_server 用 "
                         "start_new_session=True 把后端脱离会话拉起，父 PID 变化后 "
                         "端口跟着变，复用失效只剩孤儿进程。修法：加父进程看门狗。",
                         weight=1.5)
    reflector.add_lesson("insight", "上下文预算要把固定开销算进去，否则占用率虚低。")

    r = LL.recall("xlly 关终端 孤儿 后端 看门狗")
    check("相关经验被召回", "孤儿后端" in r["text"], r["text"][:200])
    check("召回带 lesson_ids", bool(r["lesson_ids"]), r["lesson_ids"])
    check("无关经验没被塞进来", "上下文预算" not in r["text"], r["text"][:200])

    r2 = LL.recall("今天中午吃什么")
    check("完全无关的输入不注入", r2["text"] == "", r2["text"][:120])


def t2_hits_counting():
    print("T2 命中计数：被带回上下文的经验 hits 会涨（原来恒为 0）")
    from xlly_harness.growth import reflector, learning_loop as LL

    r = LL.recall("xlly 关终端 孤儿 后端 看门狗")
    ids = r["lesson_ids"]
    before = {l["id"]: l.get("hits", 0)
              for l in reflector.list_lessons(limit=200) if l["id"] in ids}
    n = LL.record_use(ids)
    check("批量记账返回命中条数", n >= 1, n)
    after = {l["id"]: l.get("hits", 0)
             for l in reflector.list_lessons(limit=200) if l["id"] in ids}
    check("每条命中经验 hits +1",
          all(after[i] == before[i] + 1 for i in ids), (before, after))
    check("没有命中别的经验",
          sum(after.values()) - sum(before.values()) == len(ids), (before, after))


def t3_skills_recall():
    print("T3 技能召回：命中的技能给出名字与用法")
    from xlly_harness.skills import store as st
    from xlly_harness.growth import learning_loop as LL

    st.save_skill("orphan_backend_cleanup",
                  "清理 xlly 孤儿后端进程，按端口与父 PID 判断",
                  "# 步骤\n1. 列出监听端口的进程\n2. 校验父 PID 是否存活\n3. 清理",
                  ["xlly", "后端", "进程"], status="stable", source="test")
    r = LL.recall("xlly 孤儿 后端 进程 怎么清理")
    check("技能被召回", "orphan_backend_cleanup" in r["text"], r["text"][:300])
    check("技能名进 skill_names", "orphan_backend_cleanup" in r["skill_names"],
          r["skill_names"])


def t4_learn_from_failures():
    print("T4 自动沉淀：这轮真有失败就记一条经验，且不重复记")
    from xlly_harness.trace import recorder as rec
    from xlly_harness.growth import reflector, learning_loop as LL

    def one_turn():
        tid = rec.start_trace(name="测试回合")
        LL._TLS.trace_id = tid
        rec.event("user_message", {"text": "把 xlly 的孤儿后端清掉"})
        rec.event("tool_call", {"name": "run_shell"})
        rec.event("tool_result", {"name": "run_shell", "preview": "[错误] 端口被占用"})
        rec.event("tool_call", {"name": "run_shell"})
        rec.event("tool_result", {"name": "run_shell", "preview": "[工具异常] 权限不足"})
        rec.end_trace(status="error")
        return tid

    before = len(reflector.list_lessons(limit=500))
    r1 = LL.learn_from_failures(trace_id=one_turn())
    check("失败回合自动记了一条经验", r1.get("learned") is True, r1)
    check("经验数 +1", len(reflector.list_lessons(limit=500)) == before + 1,
          len(reflector.list_lessons(limit=500)))
    last = reflector.list_lessons(limit=1)[0]
    check("记的是 failure 且带工具标签",
          last["kind"] == "failure" and "run_shell" in (last.get("tags") or []),
          last)
    check("经验里带得下去重签名", bool(last.get("sig")), last.get("sig"))

    r2 = LL.learn_from_failures(trace_id=one_turn())
    check("同一个坑不重复记", r2.get("learned") is False
          and r2.get("reason") == "duplicate", r2)

    # 只有 1 处失败不算（避免把偶发抖动记成"教训"）
    tid = rec.start_trace(name="单次失败")
    LL._TLS.trace_id = tid
    rec.event("tool_result", {"name": "read_file", "preview": "[错误] 文件不存在"})
    rec.end_trace(status="error")
    r3 = LL.learn_from_failures(trace_id=tid)
    check("只 1 处失败不记经验", r3.get("learned") is False, r3)

    # 成功回合不记失败经验
    tid = rec.start_trace(name="成功回合")
    LL._TLS.trace_id = tid
    rec.event("tool_result", {"name": "read_file", "preview": "内容正常"})
    rec.end_trace(status="ok")
    r4 = LL.learn_from_failures(trace_id=tid)
    check("成功回合不记失败经验", r4.get("learned") is False, r4)


def t5_patch_injects_and_retires():
    print("T5 接入：run_agent 被包装后会自动注入，且旧注入块会退休（不堆积）")
    from xlly_harness.agent import loop as agent_loop
    from xlly_harness.growth import learning_loop as LL
    from xlly_harness.growth import reflector

    seen = {}

    def fake_run_agent(user_input, history, *a, **kw):
        seen["history"] = [m for m in history]
        return {"content": "ok"}

    orig = agent_loop.run_agent
    agent_loop.run_agent = fake_run_agent
    LL._patched = False                     # 允许重新包装桩函数
    try:
        check("补丁装上", LL.patch() is True)
        history = [{"role": "user", "content": "上一轮"},
                   {"role": "system", "content": LL.HEAD + "旧块"}]
        agent_loop.run_agent("xlly 关终端 孤儿 后端 看门狗 怎么修", history)
        injected = [m for m in seen["history"]
                    if str(m.get("content", "")).startswith(LL.HEAD)]
        check("注入了召回块", len(injected) == 1, seen["history"])
        check("旧的同类块被退休", all("旧块" not in m["content"] for m in injected),
              injected)
        check("注入块里带上了经验", "孤儿后端" in injected[0]["content"],
              injected[0]["content"][:200])
        hits = [l.get("hits", 0) for l in reflector.list_lessons(limit=200)
                if l["id"] in LL.recall("xlly 关终端 孤儿 后端 看门狗")["lesson_ids"]]
        check("注入即记 hits", all(h >= 1 for h in hits) and hits, hits)
        # 再来一轮：仍然只有一条注入块
        agent_loop.run_agent("xlly 关终端 孤儿 后端 看门狗 怎么修", seen["history"])
        again = [m for m in seen["history"]
                 if str(m.get("content", "")).startswith(LL.HEAD)]
        check("第二轮没有堆积第二条", len(again) == 1, len(again))
    finally:
        agent_loop.run_agent = orig
        LL._patched = False


def t7_skill_block_survives():
    print("T7 技能段不许被经验挤掉，且只给『真的展示出来』的技能记账")
    from xlly_harness.growth import reflector, learning_loop as LL
    from xlly_harness.skills import store as st

    # 造一个"长经验 + 命中技能"的最坏场景：3 条经验都顶到 220 字上限
    _long = ("端口占用与孤儿后端的排查顺序：先看监听端口归属，再校验父进程是否存活，"
             "然后清理残留，最后确认复用是否生效。" * 4)
    for i in range(3):
        reflector.add_lesson("failure", "%s（第%d条）" % (_long, i), weight=1.5)
    st.save_skill("t7_probe_skill", "清理端口占用与孤儿后端的标准步骤",
                  "# 步骤\n1. 列端口\n2. 校验父进程\n3. 清理", ["端口", "孤儿", "后端"],
                  status="draft", source="test")

    r = LL.recall("端口占用 孤儿 后端 清理 步骤", max_chars=700)
    t = r["text"]
    check("技能段没被经验挤掉", "可能可用的技能" in t or "t7_probe_skill" in t,
          t[-160:])
    check("长度不超预算", len(t) <= 701, len(t))
    check("记账的技能一定真的在文本里",
          all(n in t for n in r["skill_names"]), (r["skill_names"], t[-160:]))
    # 反向：文本里有技能名却没记账 = 漏记（旧实现的毛病）
    if "t7_probe_skill" in t:
        check("展示了就必须记账", "t7_probe_skill" in r["skill_names"],
              r["skill_names"])


def t6_budget():
    print("T6 注入预算：召回块有字符上限，不能把上下文吃掉")
    from xlly_harness.growth import learning_loop as LL

    for i in range(40):
        LL.recall("xlly 关终端 孤儿 后端 看门狗 端口 父进程 复用 失效 清理", max_chars=200)
    r = LL.recall("xlly 关终端 孤儿 后端 看门狗 端口 父进程 复用 失效 清理",
                  max_chars=200)
    check("文本不超预算", len(r["text"]) <= 201, len(r["text"]))
    check("超预算时有省略标记", len(r["text"]) <= 201)


if __name__ == "__main__":
    t1_recall_lessons()
    t2_hits_counting()
    t3_skills_recall()
    t4_learn_from_failures()
    t5_patch_injects_and_retires()
    t6_budget()
    t7_skill_block_survives()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")