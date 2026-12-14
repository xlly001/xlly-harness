"""reflexion 架构：执行 -> **强制自评** -> 不过关就带批评重来（有轮次与 token 闸）。

[2026-10-11 新增] 与 react 的真实差异：
  react 靠模型自己在循环里"想通就收尾"；reflexion **每轮执行后一定**多花一次
  critic 调用做自评，拿到 NOT OK 就把批评当成下一轮的输入重来。代价是每轮
  多一次调用（证据里 reflect_calls 可查），换来的是"没有验收就结束"更难发生。

复用现有件：
  · kernel/reflect 的沉淀语义 -> worth_reflect()（判断这一轮值不值得留下经验）
                                 + remember()（同一套 episode_remember 契约）
  · 熔断口径 -> 轮次（ctx.max_rounds）+ token（ctx.max_tokens），与 goal 模式同源

硬闸先于"不停"：轮次或 token 触顶就停下并如实说明（不无限烧）。
"""

import re

from .base import ArchBase, ArchContext, make_result

CRITIQUE_TASK = """有人刚做完下面这件事的那一轮尝试，请做**严格自评**。

总目标：{goal}
本轮尝试的产出：
{result}

只回答两行：
第一行：PASS 或 NOT OK
第二行（NOT OK 时必填）：一句话说清"缺什么 / 哪里站不住"，要具体、可执行。
"""

RETRY_PREFIX = """【上一轮自评没过，带批评重来】
上一轮产出被自评打回，原因：{why}
请针对这个原因重做；不要重复上一轮的说法，要真正补上缺的东西。

原始目标：{goal}
"""


def _verdict(text: str):
    """解析自评结论。返回 (passed: bool, reason: str)。"""
    t = str(text or "").strip()
    if not t:
        return False, "自评为空（critic 无有效产出）"
    up = t.upper()
    # [2026-10-11] 最小容错：模型常写成 `VERDICT: PASS` / `结论：PASS`。
    # 只剥掉**一层标签**再做判定；仍不明确的照旧按"没过"处理（保守口径不变）。
    up_stripped = re.sub(r"^\s*(VERDICT|结论|判定|RESULT)\s*[:：]\s*", "", up, count=1)
    if up_stripped != up:
        up = up_stripped
        t = re.sub(r"^\s*(VERDICT|结论|判定|RESULT)\s*[:：]\s*", "", t, count=1,
                   flags=re.I).strip()
    m = re.search(r"NOT\s*OK\s*[:：]?\s*(.*)", up)
    if m:
        tail = t[m.start():]
        tail = re.sub(r"^NOT\s*OK\s*[:：]?\s*", "", tail, flags=re.I).strip()
        return False, (tail.splitlines()[0].strip() if tail else "") or "自评未通过"
    if up.startswith("PASS") or up.startswith("OK") or up.startswith("通过"):
        return True, ""
    # 既没说 PASS 也没说 NOT OK：不装作通过，按"没过"处理并如实说明
    return False, "自评没有给出明确结论：" + t[:80]


class ReflexionArch(ArchBase):
    name = "reflexion"
    desc = "每轮执行后强制自评，不过关就带批评重来（有轮次/token 闸）"
    priority = 30
    needs = ("runner", "loop")

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        ctx.emit("arch_start", {"text": "架构 reflexion：执行 -> 强制自评 -> 带批评重来"
                                        "（≤%d 轮）" % ctx.max_rounds})
        why = ""
        output = ""
        # [2026-10-11 改·能力对齐] 用**真实对话历史**（不再发私有副本）：
        # 执行者与主 Agent 看到同一份上下文，重试也不是"从零重来"。
        history = ctx.history
        records = []
        reflect_calls = 0
        loop_calls = 0
        passed = False
        while True:
            if ctx.rounds >= int(ctx.max_rounds or 0) > 0:
                why = why or "达到最大轮次 %d" % ctx.max_rounds
                break
            attempt_task = goal if not why else RETRY_PREFIX.format(why=why, goal=goal)
            ctx.emit("arch_step", {"text": "第 %d 轮执行" % (ctx.rounds + 1)})
            output = ctx.run_loop(attempt_task, history=history)
            loop_calls += 1
            ctx.rounds += 1
            ctx.note("attempt%d" % ctx.rounds, output[:200])
            records.append({"round": ctx.rounds, "why": why, "output": output[:400]})

            # ── 强制自评（每轮都做，不跳过）──
            verdict_raw = ctx.ask("reviewer", CRITIQUE_TASK.format(
                goal=goal, result=re.sub(r"\s+", " ", output)[:1500]))
            reflect_calls += 1
            passed, why = _verdict(verdict_raw)
            ctx.note("critique%d" % ctx.rounds, ("PASS" if passed else why)[:200])
            ctx.emit("arch_critique", {"text": "第 %d 轮自评：%s"
                                              % (ctx.rounds,
                                                 "通过" if passed else "未通过 - " + why[:80])})
            # 复用 kernel/reflect：值得留的一轮，把教训写进情节记忆
            try:
                from ..agent.kernel import reflect as _reflect
                if (not passed) and _reflect.worth_reflect(output):
                    _reflect.remember("第 %d 轮自评未过：%s" % (ctx.rounds, why))
                    ctx.note("remember", why[:120])
            except Exception as e:                               # noqa: BLE001
                ctx.emit("warning", {"text": "反思沉淀失败：%s" % e})

            if passed:
                break
            stop = ctx.over_budget()
            if stop:
                # 闸门原因与最后一轮的自评原因**都**要带出去：只说"达到最大轮次"
                # 用户不知道差在哪，只说自评原因又看不出是闸门停的。
                why = ("%s（最后一轮自评未过：%s）" % (stop, why)) if why else stop
                break

        return make_result(
            self.name, bool(passed), output,
            steps=[{"title": "第 %d 轮" % r["round"], "status": "done",
                    "result": r["output"]} for r in records],
            rounds=ctx.rounds,
            tokens=ctx.tokens(), usage_source=ctx.usage_source(),
            reason="" if passed else (why or "自评始终未通过"),
            elapsed=ctx.elapsed(),
            evidence={"loop_calls": loop_calls, "reflect_calls": reflect_calls,
                      "rounds": ctx.rounds, "passed": bool(passed),
                      "extra_prompts": loop_calls - 1},
        )