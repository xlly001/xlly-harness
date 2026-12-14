# -*- coding: utf-8 -*-
r"""tournament 架构：多角度尝试 × 代码裁定 × 命中即停。

[2026-10-11 新增] 架构层第十个（priority 70）。与既有架构的**结构**差异：

  · reflexion  要不要重来，由**模型自评**说了算（模型容易自我感觉良好）；
  · cascade    由**代码校验**说了算，但每次是**同一做法**，变的是**模型档位**；
  · tournament 由**代码校验**说了算，每次换**不同的做法角度**，**一命中立刻停**。

为什么值得单列：
  · 省 token：早期命中就省掉后面所有尝试（对比「固定跑 N 次再挑」）；
  · 更强：多样性来自**角度**（做法不同），不是「同一提示重试 N 次」——后者收益很低；
  · 不吹牛：没有可用校验器时**只试一次**，并把「没有代码裁判」写进证据与交付文本，
    绝不假装「评估后选中了最好的一个」。

四阶段：ANGLES（纯代码挑角度）-> TRY（按角度执行）-> CHECK（纯代码校验）-> DELIVER。
每轮判定都进 evidence；全不通过时如实列出每一轮的判定与失败细节，不编造成果。
"""

import json
import os

from .base import ArchBase, ArchContext, make_result
from .verifiers import _cfg, pick_verifiers, run_verifiers, summarize_verdict

DEFAULT_TRIES = 3
DEFAULT_MAX_STEPS = 6

# 角度 = 做法不同（不是措辞不同）。顺序 = 先试最省、最可能一次过的做法。
ANGLES = (
    {"id": "min", "title": "最小改动直解",
     "brief": "只用最小改动直接解决：只碰必要的地方，不重构、不扩大范围、不顺手改别的。"},
    {"id": "repro", "title": "先复现再修",
     "brief": "先做出能复现问题的最小检查（命令或断言），再按它的反馈修到通过。"},
    {"id": "contract", "title": "先定契约再实现",
     "brief": "先把输入输出的契约或数据结构钉死，再让实现满足这个契约。"},
    {"id": "prior", "title": "照搬仓库既有做法",
     "brief": "先在仓库里找同类实现，照最稳的既有做法做；不要新造机制。"},
)


def pick_angles(goal: str, tries: int) -> list:
    """纯代码挑角度：按目标里的线索决定**先试哪种做法**（不改写目标）。"""
    g = str(goal or "")
    order = ["min"]
    hints = (("repro", ("复现", "报错", "失败", "崩溃", "复现不了", "flaky", "不稳定")),
             ("contract", ("接口", "字段", "契约", "结构", "schema", "新增", "导出")),
             ("prior", ("迁移", "重构", "统一", "替换", "全面", "所有")))
    for angle_id, words in hints:
        if any(w in g for w in words):
            order.append(angle_id)
    for a in ANGLES:                       # 补齐其余角度，保持确定性
        if a["id"] not in order:
            order.append(a["id"])
    by_id = {a["id"]: a for a in ANGLES}
    n = max(1, min(int(tries or 1), len(ANGLES)))
    return [by_id[i] for i in order[:n]]


def try_prompt(angle: dict, goal: str, attempt: int, total: int, failures=None) -> str:
    """每次尝试的任务：写明**这是第几次、这次用哪种做法**，升轮时带上结构化失败摘要。"""
    head = ("【第 %d/%d 次尝试 ｜ 这次的做法：%s】\n%s\n\n总目标：%s"
            % (attempt, total, angle.get("title"), angle.get("brief"), goal))
    if failures:
        lines = ["- [%s] %s" % (f.get("kind"), str(f.get("detail"))[:160])
                 for f in (failures or [])[:4]]
        head += ("\n\n上一次尝试被**代码校验**判为不通过；这次请换一种思路（别重复上一次的做法）：\n"
                 + "\n".join(lines))
    return head


class TournamentArch(ArchBase):
    name = "tournament"
    desc = ("多角度尝试：换不同做法分别试 -> **代码校验**裁定 -> 一命中立刻停"
            "（没有可用校验器时只试一次，不假装能选优）")
    priority = 70
    needs = ("loop",)

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        cwd = str(ctx.data.get("cwd") or os.getcwd())
        verifiers = pick_verifiers(goal, ctx, cwd)
        wants = int(_cfg("ARCH_TOURNAMENT_TRIES", DEFAULT_TRIES) or DEFAULT_TRIES)
        max_steps = int(_cfg("ARCH_TOURNAMENT_MAX_STEPS", DEFAULT_MAX_STEPS) or DEFAULT_MAX_STEPS)
        has_judge = bool(verifiers)
        angles = pick_angles(goal, wants)
        if not has_judge:
            angles = angles[:1]            # 没有代码裁判 -> 只试一次（不假装能选优）

        ctx.emit("arch_start", {"text": (
            "架构 tournament：%d 个校验器 ｜ 计划 %d 个角度%s"
            % (len(verifiers), len(angles),
               "（无校验器 -> 只试一次，不做选优）" if not has_judge else ""))})
        ctx.note("contract", json.dumps(
            {"verifiers": verifiers, "angles": [a["id"] for a in angles],
             "has_code_judge": has_judge}, ensure_ascii=False)[:300])

        steps, try_log, outputs = [], [], []
        passed_at, verdict, last_failures = None, "unknown", []
        for i, angle in enumerate(angles):
            task = try_prompt(angle, goal, i + 1, len(angles),
                              last_failures if i else None)
            ctx.emit("arch_step", {"text": "第 %d/%d 次（%s）：单轮步数上限 %d"
                                           % (i + 1, len(angles), angle["title"], max_steps)})
            before = ctx.tokens()
            out = ctx.run_loop(task, max_steps=max_steps)
            used = max(0, ctx.tokens() - before)
            outputs.append(str(out or ""))
            results = run_verifiers(verifiers, cwd)
            v = summarize_verdict(results)
            verdict = v["verdict"]
            last_failures = v["failed"]
            try_log.append({"try": i + 1, "angle": angle["id"],
                            "angle_title": angle["title"], "verdict": verdict,
                            "passed": v["passed"], "total": v["total"], "tokens": used,
                            "failures": [str(f.get("detail"))[:160] for f in v["failed"][:3]]})
            ctx.note("try/%d" % (i + 1),
                     "%s %s %d/%d" % (angle["id"], verdict, v["passed"], v["total"]))
            steps.append({"title": "TRY %d %s" % (i + 1, angle["title"]), "status": "done",
                          "result": "%s（%d/%d 通过，单轮上限 %d 步）"
                                    % (verdict, v["passed"], v["total"], max_steps)})
            if verdict == "pass":
                passed_at = i
                ctx.note("hit", "第 %d 次（%s）通过代码校验，提前停止" % (i + 1, angle["id"]))
                ctx.emit("arch_note", {"text": "第 %d 次命中：%s —— 提前停止，后面的角度不跑了"
                                               % (i + 1, angle["title"])})
                break

        best = outputs[passed_at] if passed_at is not None else (outputs[-1] if outputs else "")
        final = "【任务结论】\n" + (str(best or "").strip()[:2000] or "（没有产出）")
        final += ("\n\n【代码校验结论（不依赖模型判断）】\n- 校验器：%s\n- 最终判定：%s"
                  % (", ".join(sorted({str(v.get("kind")) for v in verifiers})) or "无", verdict))
        for r in try_log:
            final += ("\n- 第 %d 次（%s）：%s（通过 %d/%d）"
                      % (r["try"], r["angle"], r["verdict"], r["passed"], r["total"]))
        if passed_at is None and len(try_log) > 1:
            final += "\n- ⚠ %d 个角度都没过代码校验：如实列出，不假装完成" % len(try_log)
            if last_failures:
                final += ("\n- 最后一次的失败细节："
                          + "；".join(str(f.get("detail"))[:120] for f in last_failures[:3]))
        if not has_judge:
            final += "\n- ⚠ 本目标没有可用的代码校验器 -> 只试了一次，**没有**做多角度选优"

        ok = verdict != "fail"
        reason = ""
        if verdict == "fail":
            reason = ("%d 个角度都没通过代码校验（%d/%d）：%s"
                      % (len(try_log), sum(r["passed"] for r in try_log),
                         sum(r["total"] for r in try_log),
                         "；".join(str(f.get("detail"))[:80] for f in last_failures[:3])))
        elif verdict == "unknown" and has_judge:
            reason = "校验没给出结论"
        return make_result(
            self.name, ok, final,
            steps=steps, rounds=len(try_log), tokens=ctx.tokens(),
            usage_source=ctx.usage_source(), reason=reason, elapsed=ctx.elapsed(),
            evidence={
                "verifiers": verifiers,
                "verifier_kinds": sorted({str(v.get("kind")) for v in verifiers}),
                "has_code_judge": has_judge,
                "tries_planned": len(angles),
                "tries_used": len(try_log),
                "angles": [a["id"] for a in angles],
                "passed_at": passed_at,
                "stopped_early": bool(passed_at is not None and passed_at < len(angles) - 1),
                "final_verdict": verdict,
                "try_log": try_log,
                "failures": [str(f.get("detail"))[:160] for f in last_failures[:5]],
                "max_steps": max_steps,
                "code_gates": ["pick_verifiers", "run_verifier", "summarize_verdict"],
            },
        )