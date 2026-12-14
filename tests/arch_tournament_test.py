# -*- coding: utf-8 -*-
"""tournament 架构：多角度尝试 × 代码裁定 × 命中即停。

[2026-10-11 新增] 钉死的是**结构性质**，不是产出文案：
  1. 命中即停：第 2 次通过 -> loop **只跑 2 次**（第 3 个角度不跑）—— 这是"省 token"的机制；
  2. 第一次就过 -> 只跑 1 次；
  3. 全不过 -> ok=False + 如实列出每一轮判定（不假装完成）；
  4. **没有代码校验器 -> 只试一次**，并把"没有代码裁判"写进证据与文本（不假装选优）；
  5. 每次尝试的提示**标注第几次 + 用哪种做法**（多样性来自做法，不是同提示重试）；
  6. 证据完整（tries_planned/used、passed_at、stopped_early、code_gates、每轮 token）；
  7. 全程不调模型（连底层 HTTP 都换成"一调就抛"）。

运行：python tests/arch_tournament_test.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

from xlly_harness.arch import ArchContext, list_archs, run_arch  # noqa: E402
from xlly_harness.arch.tournament import (  # noqa: E402
    ANGLES, TournamentArch, pick_angles, try_prompt,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


class Loop:
    """假 loop：把每次调用记下来；可选在第 N 次时"做成"（写文件）让校验器通过。"""

    def __init__(self, succeed_at=None, path=""):
        self.calls = []
        self.succeed_at = succeed_at
        self.path = path

    def __call__(self, task, history=None, hook=None, max_steps=None):
        self.calls.append({"task": str(task), "max_steps": max_steps})
        if self.succeed_at and len(self.calls) >= self.succeed_at and self.path:
            with open(self.path, "w", encoding="utf-8") as f:
                f.write("done\n")
        return "第 %d 次尝试的产出" % len(self.calls)


def ctx_for(cwd, loop, verifiers=None):
    data = {"cwd": cwd}
    if verifiers is not None:
        data["verifiers"] = verifiers
    return ArchContext(goal="把某件事做完", history=[], loop_runner=loop, data=data)


def t1_stop_on_second():
    print("\n[T1] 命中即停：第 2 次通过 -> loop 只跑 2 次（第 3 个角度不跑）")
    d = tempfile.mkdtemp(prefix="tour-")
    target = os.path.join(d, "out.txt")
    loop = Loop(succeed_at=2, path=target)
    vs = [{"kind": "file_exists", "path": "out.txt"}]
    ctx = ctx_for(d, loop, verifiers=vs)
    res = run_arch("tournament", "把某件事做完 out.txt", ctx=ctx)
    ev = res["evidence"]
    check("loop 跑了 2 次（不是 3 次）", len(loop.calls) == 2, len(loop.calls))
    check("第 2 次命中", ev["passed_at"] == 1, ev["passed_at"])
    check("提前停止标记", ev["stopped_early"] is True, ev["stopped_early"])
    check("ok=True", res["ok"] is True)
    check("最终判定 pass", ev["final_verdict"] == "pass", ev["final_verdict"])
    check("两轮都记了判定", len(ev["try_log"]) == 2 and ev["try_log"][0]["verdict"] == "fail"
          and ev["try_log"][1]["verdict"] == "pass",
          [(r["angle"], r["verdict"]) for r in ev["try_log"]])
    check("交付文本说明第几次命中", "TR" in res["output"] or "通过" in res["output"],
          res["output"][:60])
    check("文本里有代码校验结论（不依赖模型）", "代码校验结论" in res["output"])


def t2_first_hit():
    print("\n[T2] 第一次就过 -> 只跑 1 次（省掉后面所有尝试）")
    d = tempfile.mkdtemp(prefix="tour-")
    target = os.path.join(d, "out.txt")
    loop = Loop(succeed_at=1, path=target)
    ctx = ctx_for(d, loop, verifiers=[{"kind": "file_exists", "path": "out.txt"}])
    res = run_arch("tournament", "把某件事做完 out.txt", ctx=ctx)
    ev = res["evidence"]
    check("loop 只跑 1 次", len(loop.calls) == 1, len(loop.calls))
    check("tries_used=1 / tries_planned=3",
          ev["tries_used"] == 1 and ev["tries_planned"] == 3,
          (ev["tries_used"], ev["tries_planned"]))
    check("stopped_early=True", ev["stopped_early"] is True, ev["stopped_early"])


def t3_all_fail():
    print("\n[T3] 全不过：ok=False + 如实列出每轮判定（不假装完成）")
    d = tempfile.mkdtemp(prefix="tour-")
    loop = Loop(succeed_at=None)
    ctx = ctx_for(d, loop, verifiers=[{"kind": "file_exists", "path": "never.txt"}])
    res = run_arch("tournament", "把某件事做完", ctx=ctx)
    ev = res["evidence"]
    check("三个角度都试了", len(loop.calls) == 3 and ev["tries_used"] == 3, len(loop.calls))
    check("ok=False", res["ok"] is False)
    check("reason 说明都没通过", "都没通过" in (res.get("reason") or ""), res.get("reason"))
    check("每一轮判定都在", all(r["verdict"] == "fail" for r in ev["try_log"]),
          [r["verdict"] for r in ev["try_log"]])
    check("失败细节给了（校验器返回的 detail）",
          any(r["failures"] for r in ev["try_log"]),
          [r["failures"] for r in ev["try_log"]][:1])
    check("文本里明确写了没通过",
          ("都没过代码校验" in res["output"] or "不通过" in res["output"]
           or "没通过" in res["output"]), res["output"][-100:])


def t4_no_judge_degrades():
    print("\n[T4] 没有代码校验器 -> 只试一次，并说明'没有代码裁判'")
    d = tempfile.mkdtemp(prefix="tour-")
    loop = Loop()
    ctx = ctx_for(d, loop, verifiers=[])          # 显式给空 = 不要校验
    res = run_arch("tournament", "随便做个事", ctx=ctx)
    ev = res["evidence"]
    check("只跑 1 次（不假装选优）", len(loop.calls) == 1, len(loop.calls))
    check("证据里标明没有代码裁判", ev["has_code_judge"] is False, ev["has_code_judge"])
    check("判定 unknown", ev["final_verdict"] == "unknown", ev["final_verdict"])
    check("文本里如实说明", "只试了一次" in res["output"], res["output"][-90:])


def t5_angles_and_prompts():
    print("\n[T5] 角度与提示：做法不同、顺序确定、提示标注第几次")
    a3 = pick_angles("修复登录偶发报错（先复现）", 3)
    check("返回 3 个不重复角度", len(a3) == 3 and len({a["id"] for a in a3}) == 3,
          [a["id"] for a in a3])
    check("第一个仍是最省做法（确定性）", a3[0]["id"] == "min", [a["id"] for a in a3])
    check("提到复现 -> repro 在前两个里", "repro" in [a["id"] for a in a3[:2]],
          [a["id"] for a in a3])
    a4 = pick_angles("把接口字段统一迁移一遍", 4)
    check("要 4 个就给 4 个（上限=角度总数）", len(a4) == 4, [a["id"] for a in a4])
    check("要 9 个也只给角度总数", len(pick_angles("x", 9)) == len(ANGLES), len(ANGLES))
    p1 = try_prompt(ANGLES[0], "目标X", 1, 3)
    p2 = try_prompt(ANGLES[1], "目标X", 2, 3, [{"kind": "shell", "detail": "rc=1"}])
    check("提示标明第几/共几次", "第 1/3 次" in p1 and "第 2/3 次" in p2, (p1[:24], p2[:24]))
    check("提示里带做法名", ANGLES[0]["title"] in p1 and ANGLES[1]["title"] in p2)
    check("升轮时带上失败摘要", "rc=1" in p2 and "不通过" in p2)


def t6_evidence_and_no_http():
    print("\n[T6] 证据完整 + 全程不调模型")
    from xlly_harness.llm import client
    orig = client._post_json

    def boom(*a, **kw):
        raise AssertionError("tournament 测试不该调模型！")

    client._post_json = boom
    try:
        d = tempfile.mkdtemp(prefix="tour-")
        target = os.path.join(d, "ok.txt")
        loop = Loop(succeed_at=2, path=target)
        ctx = ctx_for(d, loop, verifiers=[{"kind": "file_exists", "path": "ok.txt"}])
        res = run_arch("tournament", "做个事 ok.txt", ctx=ctx)
        ev = res["evidence"]
        for k in ("verifiers", "verifier_kinds", "has_code_judge", "tries_planned",
                  "tries_used", "angles", "passed_at", "stopped_early", "final_verdict",
                  "try_log", "max_steps", "code_gates"):
            check("证据含 %s" % k, k in ev)
        check("code_gates 标出三处纯代码判定",
              set(ev["code_gates"]) == {"pick_verifiers", "run_verifier", "summarize_verdict"},
              ev["code_gates"])
        check("每轮记了 token", all(isinstance(r.get("tokens"), int) for r in ev["try_log"]),
              [r.get("tokens") for r in ev["try_log"]])
        names = [a["name"] if isinstance(a, dict) else getattr(a, "name", a)
                 for a in list_archs()]
        check("注册表里有 tournament（v2 M4 起为十二个架构）",
              "tournament" in names and len(names) == 12, names)
        check("TournamentArch.needs 含 loop", "loop" in TournamentArch.needs,
              TournamentArch.needs)
        check("priority 排在 cascade 之后（70 > 65）", TournamentArch.priority == 70,
              TournamentArch.priority)
    finally:
        client._post_json = orig


if __name__ == "__main__":
    t1_stop_on_second()
    t2_first_hit()
    t3_all_fail()
    t4_no_judge_degrades()
    t5_angles_and_prompts()
    t6_evidence_and_no_http()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("tournament 架构测试全部通过")
    sys.exit(0)