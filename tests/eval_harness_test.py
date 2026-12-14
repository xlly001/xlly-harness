# -*- coding: utf-8 -*-
"""P0 评估闭环回归：用例校验 / 规则判分 / runner 桩件 / 汇总 diff / CLI。

全部离线、不建后端、不调模型、不花钱：
runner 用一个假的 agent_runner（读沙箱 fixture、发 hook 事件、返回正文），
只验证「记录口径」与「判分口径」，不验证模型答得好不好（那要靠真实基线）。
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import tmpdir  # noqa: E402

from xlly_harness.eval import caselib, judge, runner, score  # noqa: E402
from xlly_harness.eval.caselib import CaseError  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _write_json(path, payload):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)


def _case(cid, task="做一件事", expect=None, **kw):
    data = {"id": cid, "task": task, "expect": expect or ["完成"],
            "forbid": kw.pop("forbid", []), "max_steps": kw.pop("max_steps", 8)}
    data.update(kw)
    return data


# ══════════════════════════════════════════════════════
def t1_caselib():
    print("\n[T1] 用例库：35 条、六类覆盖、字段校验挡得住写错")
    cases = caselib.load_cases()
    check("默认用例 >= 30 条", len(cases) >= 30, len(cases))
    check("id 唯一", len({c["id"] for c in cases}) == len(cases))
    cats = {c["category"] for c in cases}
    want = {"single_file", "multi_file", "research", "debug", "chat", "memory"}
    check("六类都覆盖", want <= cats, sorted(cats))
    check("每条都有 expect 与 max_steps",
          all(c["expect"] and c["max_steps"] > 0 for c in cases))
    check("按 (category, id) 稳定排序",
          cases == sorted(cases, key=lambda c: (c["category"], c["id"])))

    d = tmpdir("eval-caselib")
    _write_json(os.path.join(d, "bad.json"),
                {"id": "bad", "task": "x", "expcet": ["a"]})
    try:
        caselib.load_cases(os.path.join(d, "bad.json"))
        check("拼错字段名会报错", False, "竟然加载成功")
    except CaseError:
        check("拼错字段名会报错", True)
    _write_json(os.path.join(d, "dup.json"),
                {"cases": [_case("same"), _case("same")]})
    try:
        caselib.load_cases(os.path.join(d, "dup.json"))
        check("重复 id 会报错", False, "竟然加载成功")
    except CaseError:
        check("重复 id 会报错", True)
    _write_json(os.path.join(d, "traverse.json"),
                {"id": "traverse", "task": "x", "expect": ["a"],
                 "fixture": {"../evil.py": "x"}})
    try:
        caselib.load_cases(os.path.join(d, "traverse.json"))
        check("fixture 路径越界会报错", False, "竟然加载成功")
    except CaseError:
        check("fixture 路径越界会报错", True)
    _write_json(os.path.join(d, "badhist.json"),
                {"id": "badhist", "task": "x", "expect": ["a"],
                 "history": [{"role": "tool", "content": "x"}]})
    try:
        caselib.load_cases(os.path.join(d, "badhist.json"))
        check("history 非 user/assistant 会报错", False, "竟然加载成功")
    except CaseError:
        check("history 非 user/assistant 会报错", True)
    try:
        caselib.select_cases(cases, "not-exist")
        check("选不存在的 id 会报错", False, "竟然选中了")
    except CaseError:
        check("选不存在的 id 会报错", True)
    picked = caselib.select_cases(cases, "sf-avg-empty,ch-math")
    check("按 id 过滤保持给定顺序",
          [c["id"] for c in picked] == ["sf-avg-empty", "ch-math"], picked)


# ══════════════════════════════════════════════════════
def t2_judge():
    print("\n[T2] 规则判分：要点 / 任选 / 禁项 / 未完成封顶")
    case = {"expect": ["calc.py", "空列表|ZeroDivisionError"], "forbid": ["TODO"]}
    ok = judge.judge_case(case, {"output": "calc.py 修好了空列表问题", "status": "ok"})
    check("要点全中 -> passed + 100 分", ok["passed"] and ok["quality"] == 100.0, ok)
    part = judge.judge_case(case, {"output": "calc.py 已改", "status": "ok"})
    check("要点缺一 -> 不通过、质量 50", not part["passed"] and part["quality"] == 50.0, part)
    bad = judge.judge_case(case, {"output": "calc.py 修了 空列表 TODO 待补",
                                  "status": "ok"})
    check("命中禁项 -> 不通过且扣 20", not bad["passed"] and bad["quality"] == 80.0, bad)
    failed = judge.judge_case(case, {"output": "calc.py 空列表", "status": "max_steps"})
    check("未完成 -> 质量封顶 50（要点全中仍算通过）",
          failed["quality"] == 50.0 and failed["passed"], failed)
    partial_failed = judge.judge_case(case, {"output": "calc.py", "status": "max_steps"})
    check("未完成且要点缺失 -> 不通过", not partial_failed["passed"], partial_failed)
    check("正则要点", judge.match_point("返回值为 42", "re:值\\s*为\\s*42"))
    check("任选其一", judge.match_point("抛出了 ZeroDivisionError",
                                        "空列表|ZeroDivisionError"))
    llm_ok = judge.judge_case(case, {"output": "calc.py 空列表", "status": "ok"},
                              llm_judge=lambda c, r: {"score": 100, "reason": "好"})
    check("LLM 判官可注入且不改变规则通过", llm_ok["passed"] and llm_ok["llm"]["score"] == 100)
    llm_bad = judge.judge_case(case, {"output": "calc.py 空列表", "status": "ok"},
                               llm_judge=lambda c, r: (_ for _ in ()).throw(
                                   RuntimeError("no network")))
    check("LLM 判官失败不拖垮判分", llm_bad["passed"] and llm_bad["llm"]["error"], llm_bad)


# ══════════════════════════════════════════════════════
def _fake_agent(task, history, hook=None, max_steps=None, model=None,
                orchestrate=False):
    """桩件：证明 runner 把 cwd / hook / 返回值都接对了。"""
    with open("calc.py", "r", encoding="utf-8") as f:
        content = f.read()
    hook("step", {"n": 1})
    hook("tool_call", {"name": "read_file", "args": {"path": "calc.py"}})
    hook("usage", {"total_tokens": 12})
    hook("content", {"text": "calc.py 修复了"})
    hook("content", {"text": "空列表问题；历史 %d 条" % len(history)})
    hook("usage", {"prompt": 5, "completion": 3})
    hook("end", {"status": "ok"})
    return "calc.py 修复了空列表问题；读到 %d 字符" % len(content)


def t3_runner():
    print("\n[T3] runner：沙箱 fixture / cwd 恢复 / token·步数·工具计数")
    from xlly_harness.state import STATE
    before = os.getcwd()
    old_session = STATE.get("session")
    case = caselib.validate_case({
        "id": "runner-stub", "task": "读 calc.py",
        "fixture": {"calc.py": "def average(nums):\n    return sum(nums) / len(nums)\n"},
        "history": [{"role": "user", "content": "上一轮说端口是 8780"},
                    {"role": "assistant", "content": "记住了 8780"}],
        "expect": ["calc.py", "空列表"], "max_steps": 5})
    d = tmpdir("eval-runner")
    wd = os.path.join(d, "sandbox")
    os.makedirs(wd, exist_ok=True)
    res = runner.run_case(case, agent_runner=_fake_agent, workdir=wd,
                          session="eval-stub", keep_workdir=True)
    check("fixture 已写进沙箱", os.path.isfile(os.path.join(wd, "calc.py")))
    check("输出取流式正文（与 run_agent 一致）", "空列表" in res["output"], res["output"])
    check("跨轮历史被带进 runner", "历史 3 条" in res["output"], res["output"])
    check("返回值单独留档", "空列表" in res["return_text"], res["return_text"])
    check("token 按 usage 累加", res["tokens"] == 20, res["tokens"])
    check("步数取 step 事件", res["steps"] == 1, res["steps"])
    check("工具数取 tool_call 事件", res["tools"] == 1, res["tools"])
    check("结束状态取 end 事件", res["status"] == "ok", res["status"])
    check("cwd 已恢复", os.getcwd() == before, os.getcwd())
    check("session 已恢复", STATE.get("session") == old_session, STATE.get("session"))

    res2 = runner.run_case(case, agent_runner=_fake_agent, session="eval-stub")
    check("默认沙箱跑完自动清理", not os.path.exists(res2["workdir"]), res2["workdir"])

    def boom(task, history, hook=None, max_steps=None, model=None,
             orchestrate=False):
        raise RuntimeError("模型炸了")
    res3 = runner.run_case(case, agent_runner=boom)
    check("异常被记录成 exception，不抛出", res3["status"] in ("exception", "setup_error"),
          res3["status"])
    check("异常写进 errors", any("RuntimeError" in e for e in res3["errors"]),
          res3["errors"])


# ══════════════════════════════════════════════════════
def _record(cid, quality, passed, tokens, steps=1, category="chat"):
    return {"id": cid, "category": category, "passed": passed,
            "quality": quality, "tokens": tokens, "steps": steps,
            "elapsed_ms": 100, "expect_hits": [], "forbidden_hits": [],
            "status": "ok", "errors": []}


def t4_score():
    print("\n[T4] 汇总 / 落盘 / diff：质量 Δ 与 token Δ 同时给出")
    base = score.build_report([_record("a", 100.0, True, 10),
                               _record("b", 50.0, False, 20)],
                              {"fingerprint": "fp1", "version": "0"})
    check("汇总通过率 50%", base["summary"]["pass_rate"] == 50.0)
    check("汇总平均质量 75", base["summary"]["avg_quality"] == 75.0)
    check("汇总平均 token 15", base["summary"]["avg_tokens"] == 15.0)
    new = score.build_report([_record("a", 100.0, True, 5),
                              _record("b", 100.0, True, 10)],
                             {"fingerprint": "fp1", "version": "0"})
    diff = score.diff_reports(base, new)
    check("质量 Δ +25", diff["delta"]["quality"] == 25.0, diff["delta"])
    check("通过率 Δ +50pp", diff["delta"]["pass_rate"] == 50.0)
    check("token Δ -7.5（减半再减 2.5）", diff["delta"]["avg_tokens"] == -7.5,
          diff["delta"])
    check("回退清单为空", diff["regressions"] == [], diff["regressions"])
    check("改善清单含 b", diff["improvements"] == ["b"], diff["improvements"])
    lines = score.format_diff(diff)
    check("diff 文本同时出现质量 Δ 与 token Δ",
          any("质量 Δ" in x for x in lines) and any("token Δ" in x for x in lines), lines)

    d = tmpdir("eval-report")
    p1 = os.path.join(d, "base.json")
    p2 = os.path.join(d, "new.json")
    score.save_report(base, p1)
    score.save_report(new, p2)
    check("报告可落盘并读回", score.load_report(p1)["summary"]["cases"] == 2)


# ══════════════════════════════════════════════════════
def t5_cli():
    print("\n[T5] CLI：dry-run 零成本、diff 可读、入口/帮助已接线")
    from xlly_harness.cli import entry, eval_cmd, help_text
    out, err = io.StringIO(), io.StringIO()
    rc = eval_cmd.cmd_eval(["run", "--dry-run"], out=out, err=err)
    check("dry-run 退出码 0", rc == 0, rc)
    check("dry-run 列出 35 条", "用例 35 条" in out.getvalue(), out.getvalue()[:80])
    check("dry-run 明确说不花钱", "未产生费用" in out.getvalue())
    check("无子命令 -> 用法退出码 2", eval_cmd.cmd_eval([], out=out, err=err) == 2)

    d = tmpdir("eval-cli")
    base = score.build_report([_record("a", 100.0, True, 10)])
    new = score.build_report([_record("a", 60.0, False, 20)])
    p1, p2 = os.path.join(d, "b.json"), os.path.join(d, "n.json")
    score.save_report(base, p1)
    score.save_report(new, p2)
    out2 = io.StringIO()
    check("diff 退出码 0", eval_cmd.cmd_eval(["diff", p1, p2], out=out2,
                                             err=err) == 0)
    txt = out2.getvalue()
    check("diff 打出回退清单", "回退 1 条" in txt and "a" in txt, txt)

    rc_help = entry.dispatch(["eval", "--help"])
    check("xlly eval --help 退出码 0", rc_help == 0, rc_help)
    check("入口帮助含 run/diff",
          "run" in entry._help_text() and "eval" in entry._help_text())
    check("交互 /help 段含 xlly eval", "xlly eval" in help_text.visible())


if __name__ == "__main__":
    t1_caselib()
    t2_judge()
    t3_runner()
    t4_score()
    t5_cli()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("P0 评估闭环测试全部通过（离线、未调模型、未花钱）")
    sys.exit(0)
