"""cascade 架构：分层升级 —— 先用最省的档做，**用代码验证器**判通过，不通过才升档。

[2026-10-11 新增] 架构层第九个成员。分歧轴：**分层经济性（验证器驱动的投入分配）**。

与 frugal 的区别（不是换皮）：
  · frugal 看**预算余量**决定"想多深"，判定依据是"上一轮产出够不够厚"；
  · cascade 看**代码验证器的结论**决定"要不要加钱" —— 它引入了 frugal 没有的东西：
    **一个不依赖模型判断的"做对了没有"**（文件在不在、JSON 合不合法、正则匹不匹配、
    命令退出码、测试文件跑不跑得通）。
  一句话：frugal 省在"早停"，cascade 省在"先用便宜的档试，且敢用便宜档是因为有代码兜底"。

安全不变量（测试钉死）：**没有代码验证器的目标，不许用便宜档** —— 直接从最高档开始。
否则就成了"省了 token、丢了正确性"，那是本末倒置。

档位（rung）语义（诚实版）：
    rung 0  短循环（ARCH_CASCADE_CHEAP_STEPS）+ 便宜校验
    rung 1  完整循环 + 便宜校验
    rung 2  完整循环 + 全部校验 + 带失败摘要重做一次
  `model` 槽位**预留但当前未接通**：`orchestrator`/`run_agent`/`stream_completion` 都没有
  按调用切模型的入参（`llm/client` 只在部分路径读 `spec["model"]`）。所以本架构
  evidence 里如实标 `model_rungs_supported=False`，并在文档里把"接通按调用切模型"
  列为下一步 —— 不假装它能换便宜模型。
"""

import json
import os
import re
import subprocess
import sys

from .base import ArchBase, ArchContext, make_result

from .verifiers import (  # [2026-10-11] 裁判代码抽成公共模块
    _cfg,
    pick_verifiers,
    run_verifiers,
    summarize_verdict,
)

DEFAULT_CHEAP_STEPS = 6


# ── 验证器：代码判定"做对了没有"（不调模型）─────────────────










# ── 档位（rung）───────────────────────────────────────────────
def rungs(goal: str, ctx=None, has_verifier: bool = True) -> list:
    """档位表：强度递增。**没有校验器时只给最高档**（安全不变量）。"""
    full = int(getattr(ctx, "max_steps", 0) or 0) or int(_cfg("MAX_STEPS", 60) or 60)
    cheap = max(1, int(_cfg("ARCH_CASCADE_CHEAP_STEPS", DEFAULT_CHEAP_STEPS) or 0))
    if not has_verifier:
        return [{"rung": 0, "steps": full, "cheap_only": False, "retry": False,
                 "why": "没有代码校验 -> 不许用便宜档（安全不变量）"}]
    cheap_model = str(_cfg("ARCH_CHEAP_MODEL", "") or "").strip() or None
    out = [{"rung": 0, "steps": min(cheap, full), "cheap_only": True, "retry": False,
            "model": cheap_model,
            "why": ("最省档：短循环 + 便宜校验" + ("，模型 %s" % cheap_model
                                                if cheap_model else "（未配便宜模型）"))},
           {"rung": 1, "steps": full, "cheap_only": False, "retry": False,
            "why": "完整循环 + 全部校验"}]
    if int(_cfg("ARCH_CASCADE_RETRY", 1) or 0):
        out.append({"rung": 2, "steps": full, "cheap_only": False, "retry": True,
                    "why": "带失败摘要重做一轮 + 全部校验"})
    return out


def should_escalate(verdict: str, rung_index: int, rung_list: list) -> tuple:
    """要不要升档。返回 (要不要, 原因)。"""
    if verdict == "pass":
        return False, "校验通过，停在这一档（这就是省下来的那部分）"
    if int(rung_index) + 1 >= len(rung_list or []):
        return False, "已到最高档，仍不通过"
    if verdict == "unknown":
        return True, "没有可用的校验结论 -> 升档"
    return True, "校验未通过 -> 升档"


def prompt_for(rung: dict, goal: str, failures: list = None) -> str:
    """每档的执行任务。升档时带上**结构化的失败摘要**（不是重放全文）。"""
    base = goal
    if failures:
        lines = []
        for f in failures[:4]:
            lines.append("- [%s] %s" % (f.get("kind"), str(f.get("detail"))[:160]))
        base += ("\n\n上一次的代码校验**没通过**，请针对下面这些点修正（不要重写无关部分）：\n"
                 + "\n".join(lines))
    if rung.get("cheap_only"):
        base += ("\n\n【最省档】只做最关键的一步；做完就停，不要展开。")
    return base


class CascadeArch(ArchBase):
    name = "cascade"
    desc = ("分层升级：先用最省档做 -> **代码校验**判通过 -> 不通过才升档"
            "（没有校验器就不许用便宜档）")
    priority = 65
    needs = ("loop",)

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        cwd = str(ctx.data.get("cwd") or os.getcwd())
        verifiers = pick_verifiers(goal, ctx, cwd)
        ladder = rungs(goal, ctx, has_verifier=bool(verifiers))
        max_tokens = int(ctx.max_tokens or 0) or int(_cfg("ARCH_MAX_TOKENS", 150000) or 0)

        ctx.emit("arch_start", {"text": (
            "架构 cascade：%d 个校验器 ｜ %d 档 ｜ 从第 %d 档开始%s"
            % (len(verifiers), len(ladder), ladder[0]["rung"],
               ("（无校验，直接最强档）" if not verifiers else "")))})
        ctx.note("contract", json.dumps({"verifiers": verifiers, "rungs": ladder},
                                       ensure_ascii=False)[:300])

        steps, rung_log, used_tokens = [], [], 0
        verdict, idx, last_failures = "unknown", 0, []
        outputs = []

        while idx < len(ladder):
            rung = ladder[idx]
            task = prompt_for(rung, goal, last_failures)
            ctx.emit("arch_step", {"text": "第 %d 档（%s）：单轮步数上限 %d"
                                           % (rung["rung"], rung["why"], rung["steps"])})
            before = ctx.tokens()
            out = ctx.run_loop(task, max_steps=int(rung["steps"]),
                               model=rung.get("model"))
            outputs.append(str(out or ""))
            used_tokens = max(used_tokens, max(0, ctx.tokens() - before))
            results = run_verifiers(verifiers, cwd, only_cheap=bool(rung.get("cheap_only")))
            v = summarize_verdict(results)
            verdict = v["verdict"]
            rung_log.append({"rung": rung["rung"], "steps": rung["steps"],
                             "verdict": verdict, "passed": v["passed"],
                             "total": v["total"], "why": rung["why"]})
            ctx.note("rung/%d" % rung["rung"],
                     "%s %d/%d" % (verdict, v["passed"], v["total"]))
            steps.append({"title": "RUNG %d 执行+校验" % rung["rung"], "status": "done",
                          "result": "%s（%d/%d 通过，单轮上限 %d 步）"
                                    % (verdict, v["passed"], v["total"], rung["steps"])})
            last_failures = v["failed"]
            go, why = should_escalate(verdict, idx, ladder)
            if not go:
                ctx.note("stop", why)
                break
            idx += 1
            ctx.emit("arch_note", {"text": "升档：%s" % why})

        # 交付：结论 + 校验口径 + 成本对照（估算值单独标注）
        strong_tokens = int(_cfg("ARCH_CASCADE_STRONG_REF_TOKENS", 0) or 0)
        est_saved = 0
        if strong_tokens and idx == 0 and verdict == "pass":
            est_saved = max(0, strong_tokens - used_tokens)
        body = "\n\n".join("第 %d 档产出：%s" % (i + 1, t[:1000])
                           for i, t in enumerate(outputs)) or "（没有产出）"
        final = body
        final += ("\n\n【代码校验结论（不依赖模型判断）】\n- 校验器：%s\n- 最终判定：%s"
                  % (", ".join(sorted({str(v.get("kind")) for v in verifiers})) or "无",
                     verdict))
        for r in rung_log:
            final += "\n- 第 %d 档：%s（通过 %d/%d）" % (r["rung"], r["verdict"],
                                                        r["passed"], r["total"])
        if not verifiers:
            final += "\n- ⚠ 本目标没有可用的代码校验器 -> 未使用便宜档（安全不变量）"
        if est_saved:
            final += "\n- 估算节省：约 %d token（估算值，非实测）" % est_saved

        ok = verdict != "fail"
        reason = ""
        if verdict == "fail":
            reason = ("代码校验未通过（%d/%d）：%s"
                      % (sum(r["passed"] for r in rung_log), sum(r["total"] for r in rung_log),
                         "；".join(str(f.get("detail"))[:80] for f in last_failures[:3])))
        elif verdict == "unknown" and verifiers:
            reason = "校验没给出结论"
        return make_result(
            self.name, ok, final,
            steps=steps, rounds=len(rung_log), tokens=ctx.tokens(),
            usage_source=ctx.usage_source(), reason=reason, elapsed=ctx.elapsed(),
            evidence={
                "verifiers": verifiers,
                "verifier_kinds": sorted({str(v.get("kind")) for v in verifiers}),
                "rungs_available": len(ladder),
                "rungs_used": len(rung_log),
                "started_at_rung": ladder[0]["rung"],
                "final_verdict": verdict,
                "rung_log": rung_log,
                "escalations": max(0, len(rung_log) - 1),
                "failures": [str(f.get("detail"))[:160] for f in last_failures[:5]],
                "cheap_rung_used": any(r["rung"] == 0 and len(ladder) > 1 for r in rung_log),
                # 见模块头：便宜模型是否真生效 = 配了 ARCH_CHEAP_MODEL **且** 运行时接受 model
                "cheap_model": (ladder[0].get("model") if ladder else None),
                "model_rungs_supported": bool(
                    ladder and ladder[0].get("model") and ctx.supports_model()),
                "max_tokens": max_tokens,
                "estimated_saved_tokens": est_saved,
                "code_gates": ["pick_verifiers", "run_verifier", "should_escalate"],
            },
        )