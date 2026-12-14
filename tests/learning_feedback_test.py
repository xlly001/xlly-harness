# -*- coding: utf-8 -*-
"""学习闭环 · 第二阶段测试：权重反馈 / 近似去重 / 草稿转正 / 淘汰策略。"""

import atexit
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
# 每次运行用全新目录：固定目录会在反复运行之间留下上次的技能/经验，
# 断言（uses==3、条数==上限）就会莫名其妙地挂。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_learn2_test_")
# [2026-10-09] 权重反馈与自动沉淀默认关（评审：基率漂移 + 假失败判据）。
# 本组测的是这两条通路本身，所以显式打开；默认值的安全性由 p0_regression_test 覆盖。
os.environ["XLLY_LEARNING_FEEDBACK"] = "on"
os.environ["XLLY_LEARNING_SINK"] = "on"
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def t1_outcome_weight():
    print("T1 权重反馈：干净回合微升、失败回合下调，且上下限封顶")
    from xlly_harness.growth import reflector, learning_loop as LL

    lid = reflector.add_lesson("failure", "端口占用导致后端起不来", weight=1.5)
    LL.record_outcome([lid], ok=True)
    one = [l for l in reflector.list_lessons(limit=500) if l["id"] == lid][0]
    check("干净回合 weight +0.05", abs(one["weight"] - 1.55) < 1e-6, one["weight"])
    check("helped 计数 +1", one.get("helped") == 1, one)
    LL.record_outcome([lid], ok=False)
    two = [l for l in reflector.list_lessons(limit=500) if l["id"] == lid][0]
    check("失败回合 weight -0.15", abs(two["weight"] - 1.40) < 1e-6, two["weight"])
    check("hurt 计数 +1", two.get("hurt") == 1, two)
    for _ in range(60):
        LL.record_outcome([lid], ok=True)
    hi = [l for l in reflector.list_lessons(limit=500) if l["id"] == lid][0]
    check("权重封顶 3.0", hi["weight"] <= 3.0, hi["weight"])
    for _ in range(60):
        LL.record_outcome([lid], ok=False)
    lo = [l for l in reflector.list_lessons(limit=500) if l["id"] == lid][0]
    check("权重有下限 0.3", lo["weight"] >= 0.3, lo["weight"])


def t2_feedback_needs_evidence():
    print("T2 没有 trace 就没有结论：不许把『读不到 trace』当成干净回合去奖励")
    from xlly_harness.growth import reflector, learning_loop as LL

    lid = reflector.add_lesson("insight", "证据不足时不该动权重", weight=1.0)
    r = LL._feedback({"lesson_ids": [lid], "skill_names": []}, {"learned": False,
                                                               "reason": "no-trace"})
    w = [l for l in reflector.list_lessons(limit=500) if l["id"] == lid][0]["weight"]
    check("权重没被动", abs(w - 1.0) < 1e-6, w)
    check("反馈结果标为无结论", r.get("ok") is None, r)

    r2 = LL._feedback({"lesson_ids": [lid]}, {"signals": 0})
    w2 = [l for l in reflector.list_lessons(limit=500) if l["id"] == lid][0]["weight"]
    check("有 signals=0 才奖励", r2.get("ok") is True and w2 > 1.0, (r2, w2))


def t3_similar_dedup():
    print("T3 近似去重：同一个坑换个说法不再记一条")
    from xlly_harness.trace import recorder as rec
    from xlly_harness.growth import reflector, learning_loop as LL

    def turn(text, errs):
        tid = rec.start_trace(name="去重测试")
        LL._TLS.trace_id = tid
        rec.event("user_message", {"text": text})
        for e in errs:
            rec.event("tool_call", {"name": "run_shell"})
            rec.event("tool_result", {"name": "run_shell", "preview": e})
        rec.end_trace(status="error")
        return tid

    r1 = LL.learn_from_failures(trace_id=turn(
        "清理孤儿后端端口占用",
        ["[错误] 端口 8946 被占用无法启动", "[错误] 端口 8889 被占用无法启动"]))
    check("第一条记下了", r1.get("learned") is True, r1)
    n_after_first = len(reflector.list_lessons(limit=500))
    # 同一类坑换个说法：工具名/端口号不同，但描述高度相似
    r2 = LL.learn_from_failures(trace_id=turn(
        "清理孤儿后端端口占用问题",
        ["[错误] 端口 9999 被占用无法启动服务", "[错误] 端口 7777 被占用无法启动服务"]))
    check("换个说法被判为重复", r2.get("learned") is False, r2)
    check("理由指出与哪条相似",
          str(r2.get("reason", "")).startswith(("similar-to", "duplicate")), r2)
    check("经验库没有多出一条",
          len(reflector.list_lessons(limit=500)) == n_after_first,
          len(reflector.list_lessons(limit=500)))


def t4_draft_skill_promotion():
    print("T4 草稿技能转正：被召回 + 回合干净，攒够 3 次自动升 stable")
    from xlly_harness.skills import store as st
    from xlly_harness.growth import learning_loop as LL

    name = "learning_promo_probe"
    st.save_skill(name, "清理孤儿后端端口占用的步骤",
                  "# 步骤\n1. 列出端口\n2. 校验父进程", ["端口", "孤儿"],
                  status="draft", source="test")
    for i in range(3):
        LL.bump_skills([name], ok=True, promote_after=3)
    meta = st.get_meta(name) or {}
    check("草稿攒够成功次数后转正", meta.get("status") == "stable", meta)
    check("uses 记了 3 次", int(meta.get("uses") or 0) == 3, meta.get("uses"))

    name2 = "learning_promo_fail_probe"
    st.save_skill(name2, "另一个草稿", "# 步骤\n1. x", ["测试"],
                  status="draft", source="test")
    LL.bump_skills([name2], ok=False, promote_after=3)
    m2 = st.get_meta(name2) or {}
    check("失败回合不转正", m2.get("status") == "draft", m2)
    check("失败记进 fails", int(m2.get("fails") or 0) == 1, m2)


def t5_trim_keeps_useful():
    print("T5 淘汰策略：超上限先丢『从没被用到过』的，保住被召回过的")
    from xlly_harness.growth import reflector

    saved_max = reflector.MAX_LESSONS
    reflector.MAX_LESSONS = 5
    try:
        for i in range(7):
            reflector.add_lesson("insight", "批量条目 %d" % i)
        items = [l for l in reflector.list_lessons(limit=500)
                 if str(l.get("summary", "")).startswith("批量条目")]
        check("条数被裁到上限", len(items) == 5, len(items))
        check("裁掉的是最老的几条",
              [l["summary"] for l in items] == ["批量条目 %d" % i for i in range(2, 7)],
              [l["summary"] for l in items])

        # 让当前最老的一条"被用过"，再超限时应保住它、改丢没用过的那条
        survivors = [l for l in reflector.list_lessons(limit=500)
                     if str(l.get("summary", "")).startswith("批量条目")]
        oldest = survivors[0]
        reflector.bump_hits([oldest["id"]])
        reflector.add_lesson("insight", "又一条没用过的")
        left = [l.get("summary") for l in reflector.list_lessons(limit=500)]
        check("被用过的那条保住了", oldest["summary"] in left, left)
        check("丢的是最老的『没用过』条目（条目 3），不是最新那条",
              "批量条目 3" not in left and "又一条没用过的" in left, left)
        check("条数仍在上限", len(left) == 5, len(left))
    finally:
        reflector.MAX_LESSONS = saved_max


if __name__ == "__main__":
    t1_outcome_weight()
    t2_feedback_needs_evidence()
    t3_similar_dedup()
    t4_draft_skill_promotion()
    t5_trim_keeps_useful()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")