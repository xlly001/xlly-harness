# -*- coding: utf-8 -*-
r"""xlly 架构：XLLY Agent 的**专属融合架构** —— 把其它架构拧成一个"会挑、会省、会认错"的编排器。

[2026-10-11 新增] 架构层第十一个（priority 75，最高）。它**不是"第十一种想法"**：
  其余形态各自回答"怎么想"的**一种**答案，彼此并列（react/plan_execute/reflexion/
  debate/union/probe/port/frugal/cascade/tournament/fleet，v2 M4 起加 fleet）；
  xlly 回答的是另一层问题 —— **"这次该用哪几种、按什么顺序、什么时候停、停下来凭什么"**。

融合轴（与其它形态的真实差异，不是换皮）：
  · 唯一一个**按目标特征动态编排其它架构**的架构（其余架构的流程是写死的）；
  · 唯一一个把**代码裁判（verifiers）**与**预算记账（frugal 的硬逻辑）**提为**全局机制**的
    架构 —— 在其它架构里它们要么没有（react/debate/union/plan_execute），要么是自己私有的
    一段（cascade/tournament）；
  · 唯一一个交付里附**形态收据**的架构：这次用了哪几种形态、每种凭什么被选中、判定是什么。

三个硬逻辑（纯代码，不调模型）：
  signals(goal)              文本 -> 语义信号（跨平台 / 不确定 / 取舍 / 多步 / 小活）
  profile_of(goal, ctx)      信号 + 宿主能力面 + 代码校验器 + 预算账 -> 一次运行的特征面
  route(profile)             特征面 -> 形态清单（确定性、有界、只从目录里挑，**绝不挑自己**）

四个阶段：PROFILE -> ROUTE -> RUN（逐段跑 + 代码闸，命中即停）-> DELIVER（附收据与账单）。

诚实不变量（测试钉死）：
  1. 没有代码校验器时**不许**说"选优/裁定"，只能说"只有模型自评或没有裁定"；
  2. 形态清单里**不许出现 xlly 自己**（不自我递归，段数有上限 ARCH_XLLY_MAX_STAGES）；
  3. 量不到上下文账时**不假装省**：沿用上限并在收据里写明"账量不到"；
  4. 每一段都单独记账（token/判定/原因），失败如实列出，不编造成果。

已知边界（照实写，不装）：
  · loop 型段的真实用量在架构层拿不到 sink，靠顶层 run_arch 的 STATE 差值结算，
    所以收据里 loop 段的"用量"可能显示 0 —— 这是口径，不是漏记；顶层总计仍是真的。
"""

import json
import os

from . import port as _port
from .base import (  # noqa: F401
    REGISTRY,
    ArchBase,
    ArchContext,
    make_result,
    register_defaults,
)
from .frugal import bill_lines, context_state, plan_budget
from .verifiers import pick_verifiers, run_verifiers, summarize_verdict

#: 十一个可被编排的形态（xlly 自己**不在**其中，这就是"不自我递归"的闸）
#: [2026-10-17 v2 M4] 加了 fleet（编队协作）；它没有对应的路由规则，
#: 这一层的行为（挑形态的逻辑）不因它改变 —— 目录多一个可选形态而已。
FORMS = ("react", "plan_execute", "reflexion", "debate", "union", "probe", "port",
         "frugal", "cascade", "tournament", "fleet")

DEFAULT_MAX_STAGES = 4

# ── 语义信号词表（保守：宁可漏判，不要瞎猜）─────────────────
PORT_WORDS = ("跨平台", "多平台", "平台适配", "适配层", "windows", "win32", "termux",
              "android", "安卓", "macos", "linux", "便携", "u盘", "exfat", "移植")
UNKNOWN_WORDS = ("不确定", "未知", "搞不清", "说不清", "查一下", "查清楚", "实测",
                 "复现", "到底", "是不是真的", "摸清", "探查", "验证一下")
DECIDE_WORDS = ("取舍", "选型", "选哪个", "对比", "利弊", "该不该", "哪个更好",
                "权衡", "路线", "要不要")
MULTI_WORDS = ("重构", "迁移", "实现", "改造", "多个", "批量", "分步", "分几步",
               "全流程", "系列", "统一", "梳理")
EASY_WORDS = ("改个", "改一下", "改成", "重命名", "删掉", "删了", "格式化", "跑一下",
              "看一眼", "打印", "小改", "加个日志")


def _cfg(name, default=None):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def _hits(text: str, words) -> list:
    t = str(text or "").lower()
    return [w for w in words if w.lower() in t]


# ── 硬逻辑 1：信号 ───────────────────────────────────────────
def signals(goal: str) -> dict:
    """目标文本 -> 语义信号。**只看确定的线索词**，并把命中的词一并带上（可审）。"""
    g = str(goal or "")
    port_hits = _hits(g, PORT_WORDS)
    unknown_hits = _hits(g, UNKNOWN_WORDS)
    decide_hits = _hits(g, DECIDE_WORDS)
    multi_hits = _hits(g, MULTI_WORDS)
    easy_hits = _hits(g, EASY_WORDS)
    return {
        "port": bool(port_hits), "unknown": bool(unknown_hits),
        "decide": bool(decide_hits), "multi": bool(multi_hits),
        "easy": bool(easy_hits),
        "port_hits": port_hits, "unknown_hits": unknown_hits,
        "decide_hits": decide_hits, "multi_hits": multi_hits,
        "easy_hits": easy_hits,
        "chars": len(g),
    }


# ── 硬逻辑 2：一次运行的特征面 ────────────────────────────────
def profile_of(goal: str, ctx=None, cwd: str = "") -> dict:
    """量清这次运行的特征面：语义信号 / 宿主能力面 / 代码校验器 / 预算账。

    每一块都来自**已有的代码**（port 的 platform 探测、verifiers 的推断、frugal 的余量公式），
    xlly 不重造平台探测、不重造校验推断、不重造预算公式 —— 只做汇总与决策。
    """
    d = (getattr(ctx, "data", None) or {}) if ctx is not None else {}
    cwd = str(cwd or d.get("cwd") or os.getcwd())
    sig = signals(goal)

    try:
        host = d.get("profile") or _port.host_profile()
    except Exception:                                            # noqa: BLE001
        host = {}

    try:
        ver = pick_verifiers(goal, ctx, cwd)
    except Exception:                                            # noqa: BLE001
        ver = []
    if not isinstance(ver, list):
        ver = []

    state = context_state(getattr(ctx, "history", None))
    if state.get("measured"):
        plan = plan_budget(state, max_steps=getattr(ctx, "max_steps", None))
        steps = int(plan.get("loop_steps") or 0) or 1
        cap = int(plan.get("cap") or steps)
        if steps >= cap:
            tier = "roomy"
        elif steps <= max(2, cap // 4):
            tier = "tight"
        else:
            tier = "normal"
    else:
        # 量不到账就不假装省：沿用上限，并把这件事写进收据
        steps = int(getattr(ctx, "max_steps", 0) or 0) or int(_cfg("MAX_STEPS", 60) or 60)
        cap = steps
        plan = {"cap": cap, "loop_steps": steps, "measured": False,
                "reason": "量不到上下文账（agent.context 不可用）-> 不省，沿用上限 %d" % steps}
        tier = "unknown"

    return {"goal": str(goal or ""), "cwd": cwd, "signals": sig, "host": host,
            "verifiers": ver, "budget": {"state": state, "plan": plan,
                                         "loop_steps": steps, "cap": cap, "tier": tier}}


# ── 硬逻辑 3：特征面 -> 形态清单（确定性、有界）───────────────
def route(prof: dict) -> list:
    """挑形态。**纯函数、确定性、有界**：只从 FORMS 里挑，绝不挑 xlly 自己。

    规则（先到先得，一条一条都有理由，理由进收据）：

      前置取证  有"不确定/查一下/实测"信号      -> probe（先弄清事实再动手）
      主执行段  涉及平台                       -> port（宿主能力面必须代码勘察）
                取舍 + 有代码校验器            -> tournament（多角度 + 代码裁定）
                取舍 + 没有代码裁判            -> debate（多角色独立作答 + 收敛）
                预算紧（余量账装不下几步）      -> frugal（按余量定步数、每步记账，不硬撑）
                多步 + 预算宽裕 + 有校验器      -> union（切 lane 并行 + 接缝硬闸）
                多步                           -> plan_execute（先规划再执行）
                有代码校验器                   -> cascade（省档先试，不过才升档）
                其它                           -> react（老实跑一遍，不加戏）
      自评段    没有代码裁判、不是小活、**预算不紧**、且非 debate/port/frugal
                                            -> reflexion（明确标注：自评≠裁定）
                预算紧时**不加**自评段：钱要花在干活上，不是花在自我检查上
    """
    prof = prof or {}
    s = prof.get("signals") or {}
    judge = bool(prof.get("verifiers"))
    tier = str((prof.get("budget") or {}).get("tier") or "normal")
    roomy = tier in ("roomy", "unknown")
    easy = bool(s.get("easy"))
    stages = []

    def add(name, why, role):
        if name not in FORMS or name == "xlly":
            return
        if any(x["arch"] == name for x in stages):
            return
        stages.append({"arch": name, "why": str(why), "role": role})

    if s.get("unknown") and not easy:
        add("probe", "目标里有『先弄清事实』的信号（%s）：先取证，再动手"
                     % "、".join(s.get("unknown_hits") or []), "prep")

    if s.get("port"):
        add("port", "目标直接涉及平台（%s）：宿主能力面必须由代码勘察，交付必须带平台矩阵"
                    % "、".join(s.get("port_hits") or []), "primary")
    elif s.get("decide") and judge:
        add("tournament", "目标是取舍/选型且有代码校验器：换不同做法分别试，代码裁定，命中即停",
            "primary")
    elif s.get("decide"):
        add("debate", "目标是取舍/选型但没有代码裁判：多角色独立作答 + critic 收敛"
                      "（不声称选优）", "primary")
    elif tier == "tight" and not easy:
        add("frugal", "预算紧（余量账只装得下 %d 步）：改由 frugal 按余量定步数、每步记账，"
                      "不硬撑" % int((prof.get("budget") or {}).get("loop_steps") or 0), "primary")
    elif s.get("multi") and roomy and judge:
        add("union", "多步任务 + 预算宽裕 + 有代码校验：切 lane 并行推进，接缝硬闸后合成",
            "primary")
    elif s.get("multi") and not easy:
        add("plan_execute", "多步任务：先出完整计划再逐步执行（不边做边漂）", "primary")
    elif judge:
        add("cascade", "简单目标但有代码校验器：先用最省档试，代码判不过才升档", "primary")
    else:
        add("react", "没有命中任何特征、且没有代码校验器：老实跑一遍 ReAct，不给自己加戏",
            "primary")

    if (not judge and not easy and tier != "tight"
            and not any(x["arch"] in ("debate", "port", "frugal") for x in stages)):
        add("reflexion", "没有代码校验器可用：补一次**模型自评**（这是自评，不是代码裁定）",
            "selfcheck")

    limit = max(1, int(_cfg("ARCH_XLLY_MAX_STAGES", DEFAULT_MAX_STAGES) or DEFAULT_MAX_STAGES))
    return stages[:limit]


class XllyArch(ArchBase):
    name = "xlly"
    desc = ("XLLY 专属：代码按目标特征挑形态（取证/分工/多角度/跨平台/自评）-> 逐段跑 -> "
            "代码闸命中即停 -> 交付附『形态收据』与成本账单")
    priority = 75
    needs = ("loop", "runner")

    # ── 子上下文：把注入点原样传下去，形态层的行为不变 ─────────
    def _child(self, ctx: ArchContext, goal: str, max_steps, cwd: str,
               prof: dict) -> ArchContext:
        """给被编排的架构造一个子上下文。

        两个要点：
          · **注入点原样透传**（runner/loop/hook/on_step），否则测试注入的假件会失效，
            真实运行时也会退化成"每次都新建真调用"；
          · `data["verifiers"]` 用**本次统一挑出来的那份**：所有段共用同一个代码裁判，
            不许有的段看校验器、有的段看不见（否则同一份证据会有两种口径）。
        """
        data = dict(ctx.data or {})
        data["cwd"] = cwd
        data["verifiers"] = list(prof.get("verifiers") or [])
        return ArchContext(
            goal=goal, history=list(ctx.history or []), hook=ctx.hook,
            on_step=ctx.on_step, runner=ctx._runner, loop_runner=ctx._loop,
            max_steps=max_steps, max_rounds=ctx.max_rounds, max_tokens=ctx.max_tokens,
            workspace=ctx.workspace, session=ctx.session, data=data)

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        register_defaults()
        cwd = str(ctx.data.get("cwd") or os.getcwd())
        prof = profile_of(goal, ctx, cwd)
        stages = route(prof)
        plan = prof["budget"]["plan"]
        loop_steps = int(prof["budget"]["loop_steps"] or 0) or None
        judge_kinds = sorted({str(v.get("kind")) for v in prof["verifiers"]})

        ctx.emit("arch_start", {"text": (
            "架构 xlly：代码挑出 %d 段（%s）｜ 代码校验器 %d 个 ｜ 单轮步数上限 %s"
            % (len(stages), " -> ".join(s["arch"] for s in stages),
               len(prof["verifiers"]), loop_steps))})
        ctx.note("profile", "命中的信号：" + (
            "/".join(k for k in ("port", "unknown", "decide", "multi", "easy")
                     if prof["signals"].get(k)) or "无"))
        ctx.note("route", json.dumps(
            [{"arch": s["arch"], "role": s["role"], "why": s["why"]} for s in stages],
            ensure_ascii=False)[:300])

        log, ledger, outputs, verdict, failures, stop_reason = self._stage_loop(
            ctx, goal, stages, prof, cwd, loop_steps)

        final, notes = self._final_text(prof, log, outputs, verdict, failures,
                                        stop_reason, ledger, plan, judge_kinds)
        ok = verdict != "fail"
        reason = self._reason(verdict, failures, log)

        return make_result(
            self.name, ok, final,
            steps=[{"title": "第 %d 段 %s" % (r["stage"], r["arch"]),
                    "status": "done" if r["ok"] else "failed",
                    "result": "gate=%s ｜ %s" % (r["gate"], r["reason"] or r["why"])}
                   for r in log],
            rounds=len(log), tokens=ctx.tokens(), usage_source=ctx.usage_source(),
            reason=reason, elapsed=ctx.elapsed(),
            evidence={
                "fusion": True,
                "forms_used": ["frugal"] + [r["arch"] for r in log],
                "forms_catalogue": list(FORMS),
                "governor": "frugal",
                "signals": prof["signals"],
                "route": [{"arch": s["arch"], "role": s["role"], "why": s["why"]}
                          for s in stages],
                "stage_log": log,
                "has_code_judge": bool(prof["verifiers"]),
                "verifiers": prof["verifiers"],
                "verifier_kinds": judge_kinds,
                "final_verdict": verdict,
                "stop_reason": stop_reason,
                "stages_planned": len(stages),
                "stages_used": len(log),
                "budget": {"tier": prof["budget"]["tier"],
                           "loop_steps": loop_steps, "cap": prof["budget"]["cap"],
                           "measured": bool(prof["budget"]["state"].get("measured"))},
                "host": {"platform": (prof["host"] or {}).get("platform"),
                         "has_bash": (prof["host"] or {}).get("has_bash"),
                         "known_limits": len((prof["host"] or {}).get("known_limits") or [])},
                "honest_notes": notes,
                "code_gates": ["signals", "route", "run_verifiers", "budget_governor"],
            },
        )

    def _stage_loop(self, ctx, goal, stages, prof, cwd, loop_steps) -> tuple:
        """逐段跑：成本闸 -> 子 ctx 跑该形态 -> 代码校验 -> 通过即早停。"""
        log, ledger, outputs = [], [], []
        verdict, failures = "unknown", []
        stop_reason = "跑完所有段"

        for i, st in enumerate(stages):
            budget_reason = ctx.over_budget()
            if budget_reason:
                stop_reason = "成本闸：%s（第 %d 段之前停）" % (budget_reason, i + 1)
                ctx.emit("arch_note", {"text": stop_reason})
                break

            arch = REGISTRY.get(st["arch"])
            if arch is None or st["arch"] == self.name:       # 不自我递归（注册表缺失也跳过）
                continue

            ctx.emit("arch_step", {"text": "第 %d/%d 段：%s —— %s"
                                           % (i + 1, len(stages), st["arch"], st["why"])})
            sub = self._child(ctx, goal, loop_steps, cwd, prof)
            before = ctx.tokens()
            res = arch.run(goal, sub, on_step=ctx.on_step)
            if not isinstance(res, dict):
                res = {}
            ctx.absorb_usage(sub.usage)
            used = max(0, ctx.tokens() - before)
            ctx.rounds = int(ctx.rounds or 0) + 1

            u = sub.usage or {}
            ledger.append({"prompt": int(u.get("prompt") or 0),
                           "completion": int(u.get("completion") or 0),
                           "total": int(u.get("total") or 0) or used})
            outputs.append(str(res.get("output") or ""))
            row = {"stage": i + 1, "arch": st["arch"], "role": st["role"], "why": st["why"],
                   "ok": bool(res.get("ok")), "tokens": int(used),
                   "reason": str(res.get("reason") or "")[:160], "gate": "none"}

            hit = False
            if prof["verifiers"]:
                v = summarize_verdict(run_verifiers(prof["verifiers"], cwd))
                verdict, failures = v["verdict"], v["failed"]
                row["gate"] = verdict
                ctx.note("gate/%d" % (i + 1), "%s %d/%d（%s）"
                         % (verdict, v["passed"], v["total"], st["arch"]))
                if verdict == "pass":
                    hit = True
                    stop_reason = ("第 %d 段（%s）后代码校验通过 -> 提前停止，后面的段不跑了"
                                   % (i + 1, st["arch"]))
                    ctx.emit("arch_note", {"text": stop_reason})
            log.append(row)

            if hit:
                break
            if not row["ok"] and i + 1 < len(stages):
                ctx.emit("arch_note", {"text": "第 %d 段（%s）自述没做成：换下一段形态再试"
                                               % (i + 1, st["arch"])})
        return log, ledger, outputs, verdict, failures, stop_reason

    def _final_text(self, prof, log, outputs, verdict, failures, stop_reason,
                    ledger, plan, judge_kinds) -> tuple:
        """交付正文：结论 + 形态收据 + 代码判定 + 账单 + 诚实边界。"""
        best = ""
        for row, out in zip(log, outputs):
            if row.get("gate") == "pass" or row.get("ok"):
                best = out
        if not best and outputs:
            best = outputs[-1]

        final = "【任务结论】\n" + (str(best or "").strip()[:2000] or "（没有产出）")
        final += "\n\n【形态收据（哪几种 / 凭什么 / 判定）】"
        for r in log:
            final += ("\n- 第 %d 段 %s（%s）：%s ｜ 用量 %d token ｜ %s"
                      % (r["stage"], r["arch"], r["role"],
                         "做成" if r["ok"] else "自述没做成", r["tokens"], r["why"]))
        final += ("\n- 预算记账由 frugal 的余量硬逻辑担任（量余量 -> 定单轮步数上限）；"
                  "可选形态目录共 %d 种" % len(FORMS))

        final += "\n\n【代码校验结论（不依赖模型判断）】"
        if prof["verifiers"]:
            final += ("\n- 校验器：%s\n- 最终判定：%s"
                      % ("、".join(judge_kinds), verdict))
            if failures:
                final += "\n- 失败项：" + "；".join(
                    "[%s] %s" % (f.get("kind"), str(f.get("detail"))[:120])
                    for f in failures[:4])
        else:
            final += ("\n- 本目标**没有**可用的代码校验器 -> 没有代码裁定；"
                      "结论强度只到『模型自评或无裁定』（**不算选优**）")
        final += "\n- 停止原因：" + stop_reason

        notes = self._notes(prof, log)
        final += "\n\n【成本账单（frugal 记账）】\n" + bill_lines(
            prof["budget"]["state"], plan, len(log), stop_reason, ledger)
        final += "\n\n【未验证项与诚实边界】\n" + "\n".join("- " + n for n in notes)
        return final, notes

    @staticmethod
    def _notes(prof, log) -> list:
        """诚实边界：只在本机验证、没有代码裁判、量不到账、自述没做成等一律写清。"""
        notes = []
        if any(r["arch"] == "port" for r in log):
            notes.append("跨平台段（port）只在本机验证：其它平台一律标未验证，"
                         "平台矩阵见这一段自己的输出")
        if not prof["verifiers"]:
            notes.append("没有代码裁判：本次没有任何『代码判定』背书，别把它当验收通过")
        if not prof["budget"]["state"].get("measured"):
            notes.append("量不到上下文账（agent.context 不可用）-> 未做省钱决策，沿用步数上限")
        for r in log:
            if not r["ok"]:
                notes.append("第 %d 段（%s）自述没做成：%s"
                             % (r["stage"], r["arch"], r["reason"] or "未给原因"))
        if (prof["signals"].get("multi") and prof["signals"].get("decide")
                and prof["budget"]["tier"] == "tight"):
            notes.append("预算紧 -> 未启用 union 的并行分工（宁可少花钱，不假装都试过）")
        notes.append("loop 型段的用量在架构层拿不到 sink：收据里的 0 是口径，"
                     "不是漏记；顶层 run_arch 会用 STATE 差值补总账")
        return notes

    @staticmethod
    def _reason(verdict, failures, log) -> str:
        """失败原因摘要：代码校验未通过优先，其次是各段自述没做成。"""
        if verdict == "fail":
            return ("代码校验未通过：%s"
                    % ("；".join(str(f.get("detail"))[:80] for f in failures[:3])
                       or "校验器判失败"))
        failed = [r for r in log if not r["ok"]]
        if not failed:
            return ""
        return "；".join("第 %d 段（%s）：%s" % (r["stage"], r["arch"],
                                              r["reason"] or "未给原因")
                        for r in failed[:2])
