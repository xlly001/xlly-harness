"""debate 架构：同一问题交 2~3 个不同角色**独立**作答，再由 critic 收敛。

[2026-10-11 新增] 与其余三个架构的真实差异：
  · 一轮里有**多次并行视角**的调用（每个角色一次），彼此看不到对方的答案
    —— 这是"独立作答"的关键，也是它比 react 贵的地方；
  · 收敛权交给 critic（reviewer 角色）：`team_engine._reject_reason()` 判定
    是否打回；打回则带着批评进入下一轮（轮次/预算由 team_engine.Budget 管）。

复用现有件（team_engine 的三大件，不重造）：
  · agents/team_engine.Budget        -> 轮次 / token / 时间 / 连续失败四道闸
  · agents/team_engine._reject_reason-> 从 critic 产出里认出"打回"及其原因
  · agents/shared_context.SharedContext -> 存放各角色产出并供汇总取用
  · agents/expert_registry.build_prompt -> 每个角色的系统提示（ctx.ask 内部走它）
"""

import re

from .base import ArchBase, ArchContext, make_result


def reject_detail(text: str, fallback: str = "") -> str:
    """从 critic 产出里取**打回的具体原因**（`VERDICT: REJECT: xxx` 的 xxx）。

    判定"是不是打回"复用 team_engine._reject_reason()；这里只补原因正文 ——
    team 模式只需要知道"被打回了"，辩论则必须把原因原样喂给下一轮辩手，
    否则"带批评重来"就退化成"重来一遍"。
    """
    m = re.search(r"VERDICT\s*[:：]\s*\[?\s*(?:REJECT|FAIL)\s*[:：]?\s*(.*)",
                  str(text or ""), re.I)
    if m:
        body = (m.group(1) or "").strip()
        body = body.splitlines()[0].strip() if body else ""
        if body:
            return body
    return str(fallback or "")

QUESTION = """对下面这个目标，给出**你自己的独立判断**（看不到其他人的答案，别猜别人会说什么）。

目标：{goal}
{extra}
要求：给结论 + 关键依据 + 最大的风险/不确定点。不要写客套话。
"""

CONVERGE = """你是收敛者。下面是同一问题上多个角色的**独立**回答，请收敛成一个结论。

目标：{goal}

{answers}

要求：
- 指出哪些结论有分歧、分歧的根因是什么
- 给出你的最终判断与理由
- 如果还有关键问题没被任何一方回答，单独一行输出：VERDICT: REJECT: <缺什么>
- 全部都站得住，单独一行输出：VERDICT: PASS
"""

SUMMARIZE = """把这场讨论收敛成一份结论报告（三段式：结论 / 分歧与依据 / 可执行方案）。
不要出现角色争吵与过程噪音。

目标：{goal}
讨论记录：
{transcript}
"""


class DebateArch(ArchBase):
    name = "debate"
    desc = "2~3 个角色独立作答，critic 收敛；打回则带批评再辩一轮"
    priority = 40
    needs = ("runner",)

    def debaters(self, ctx: ArchContext) -> list:
        if ctx.debaters:
            return [str(x) for x in ctx.debaters][:3]
        raw = ""
        try:
            from .. import config as _c
            raw = str(getattr(_c, "ARCH_DEBATE_ROLES", "") or "")
        except Exception:
            raw = ""
        roles = [r.strip() for r in raw.replace("，", ",").split(",") if r.strip()]
        return roles[:3] or ["architect", "researcher"]

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        from ..agents.team_engine import Budget, _reject_reason
        from ..agents.shared_context import SharedContext

        sc = SharedContext(goal)
        budget = Budget(max_rounds=int(ctx.max_rounds or 0) or 3,
                        max_tokens=int(ctx.max_tokens or 0) or 150000)
        roles = self.debaters(ctx)
        ctx.emit("arch_start", {"text": (
            "架构 debate：%d 位角色各自作答 -> critic 收敛"
            "（辩手之间不互看本轮答案，这是辩论的定义；其余一切与主 Agent 相同："
            "同一份历史、同一套工具）" % len(roles))})
        asks = 0
        rounds_log = []
        why = ""
        critic_text = ""
        while True:
            stop = budget.tripped()
            if stop:
                # 闸门原因 + 最后一轮的打回原因都带出去（只说"达到最大轮次"
                # 用户不知道分歧在哪；只说打回原因又看不出是闸门停的）。
                why = ("%s（最后一轮打回：%s）" % (stop, why)) if why else stop
                break
            extra = ("上一轮被收敛者打回，原因：%s\n请针对这一点重答。" % why) if why else ""
            answers = []
            for role in roles:
                ctx.emit("arch_step", {"text": "第 %d 轮 · %s 独立作答" % (budget.rounds + 1, role)})
                before = ctx.tokens()
                text = ctx.ask(role, QUESTION.format(goal=goal, extra=extra))
                asks += 1
                budget.tokens += max(0, ctx.tokens() - before)   # 真实用量进 Budget
                sc.put(role, text, role=role)
                answers.append((role, text))
                ctx.note("debate-%s%d" % (role, budget.rounds + 1), text[:160])
            block = "\n\n".join("【%s】\n%s" % (r, t[:1200]) for r, t in answers)
            ctx.emit("arch_step", {"text": "第 %d 轮 · critic 收敛" % (budget.rounds + 1)})
            before = ctx.tokens()
            critic_text = ctx.ask("reviewer", CONVERGE.format(goal=goal, answers=block))
            asks += 1
            budget.tokens += max(0, ctx.tokens() - before)
            budget.rounds += 1
            ctx.rounds = budget.rounds
            why = reject_detail(critic_text, _reject_reason(critic_text))
            rounds_log.append({"round": budget.rounds, "reject": why,
                               "roles": [r for r, _ in answers]})
            ctx.note("critic%d" % budget.rounds, (why or "PASS")[:200])
            ctx.emit("arch_critique", {"text": "第 %d 轮收敛：%s"
                                              % (budget.rounds,
                                                 "打回 - " + why[:80] if why else "通过")})
            if not why:
                break
            budget.fails += 1

        ok = not why
        report = ""
        if ok:
            transcript = "\n\n".join(
                "%s：%s" % (r, str(t)[:800])
                for r, t in (sc.get_all() or {}).items()
                if r != "reviewer") or critic_text
            try:
                before = ctx.tokens()
                report = ctx.ask("summarizer", SUMMARIZE.format(
                    goal=goal, transcript=transcript[:4000]))
                asks += 1
                budget.tokens += max(0, ctx.tokens() - before)
            except Exception:                                    # noqa: BLE001
                report = ""
            if not report or "失败" in report[:6]:
                report = self._fallback(goal, sc, critic_text)
        return make_result(
            self.name, ok, report or critic_text,
            steps=[{"title": "第 %d 轮（%s）" % (r["round"],
                                               "打回" if r["reject"] else "通过"),
                    "status": "failed" if r["reject"] else "done",
                    "result": ""} for r in rounds_log],
            rounds=budget.rounds,
            tokens=ctx.tokens(), usage_source=ctx.usage_source(),
            reason="" if ok else (why or "讨论未收敛"),
            elapsed=ctx.elapsed(),
            evidence={"debaters": roles, "asks": asks, "rounds": budget.rounds,
                      "independent": True, "budget_tokens": budget.tokens,
                      "summarized": bool(report)},
        )

    @staticmethod
    def _fallback(goal: str, sc, critic_text: str) -> str:
        """汇总者不给力时的兜底拼装（与 team_engine 的三段式同一口径）。"""
        parts = []
        for role, text in (sc.get_all() or {}).items():
            if role == "reviewer":
                continue
            parts.append("- %s：%s" % (role, str(text or "")[:300]))
        return ("【任务结论】\n多角色独立作答后经 critic 收敛通过。\n\n"
                "【各角色意见摘要】\n%s\n\n【最终实施方案】\n%s"
                % ("\n".join(parts) or "(无)",
                   (critic_text or "").strip()[:800] or "见上"))