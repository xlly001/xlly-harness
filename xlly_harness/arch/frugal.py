"""frugal 架构：节用 —— 把「这次调用值不值、还能想多深」变成**代码决定的预算问题**。

[2026-10-11 新增] 架构层第八个成员。分歧轴：**信息经济学**。

现有七个架构都在回答「怎么想」；frugal 回答的是「**这次想值不值、想多深**」：
  · 输入是预算与实测（`agent.context` 的 budget/fixed/headroom/ratio）——
    原来还吃 `context_ledger` 的历史账，那套账本已随治理层移除（见 HANDOFF §69），
    现在每一轮用量由本架构自己按 process 级差分记账，不依赖外部账本；
  · 输出是**单轮步数上限、要不要补一轮、什么时候停**；
  · 它**不改写任何历史内容** —— 尊重本项目的「输出完整性」规则（FULL_TOOL_OUTPUT /
    「不许省略」）。省 token 的方式是「按余量收着走 + 早停 + 把固定开销算清」，
    不是删改用户要看的东西。

为什么需要它（自家账本的三个数）：
    prompt / completion = 20.4 亿 / 813 万（250:1）｜平均每次调用 prompt = 209,497 ｜
    缓存命中 97.8%，但未命中 4500 万按全价计。
    也就是说：**每轮送进去的上下文**才是成本，而 react 会不管余量地跑到 MAX_STEPS。

三处硬逻辑（不调模型）：
  1. `context_state()`   量清楚：预算 / 固定开销 / 历史 / 余量 / 占用率（复用 agent.context）
  2. `plan_budget()`     余量 -> 单轮步数上限 + 是否值得补轮（复现 react 只在"余量充足"时）
  3. `should_step()`     还能不能再走（步数 / 余量 / 上一步是否空转）
  另附 `overhead_advice()`：当**固定开销**（system + 工具 schema）才是大头时，直接指出
  「该按需加载工具 schema，而不是删历史」—— 这是账本里最贵也最容易被忽略的一块。

与 react 的关系（有测试钉死的不变量）：
  **余量充足时行为与 react 对齐**（单轮步数上限 = MAX_STEPS、不额外补轮）；
  余量紧张时**提前如实收敛**，并在账单里说清"因为预算停在 X 步"。
"""

import json
import re

from . import base as _B
from .base import ArchBase, ArchContext, make_result
from ..quiet import note as _qnote

DEFAULT_MIN_OUTPUT_TOKENS = 24      # 产出薄于此值 -> 认为这轮没干货（可补一轮 / 可停）
ADVICE_FIXED_RATIO = 50.0           # 固定开销占比超过它就给出「按需加载 schema」的建议


def _cfg(name, default):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def _ctxmod():
    from ..agent import context as _C
    return _C


# ── 硬逻辑 1：量清楚这一轮的账 ───────────────────────────────
def context_state(history) -> dict:
    """量出预算 / 固定开销 / 历史 / 余量 / 占用率。**全部来自 agent.context，不重造。**"""
    st = {"budget_chars": 0, "fixed_chars": 0, "history_chars": 0,
          "headroom_chars": 0, "free_chars": 0, "ratio": 0.0, "fixed_ratio": 0.0,
          "measured": False}
    try:
        C = _ctxmod()
        st["budget_chars"] = int(C.budget_chars())
        st["fixed_chars"] = int(C.fixed_overhead_chars().get("chars") or 0)
        st["history_chars"] = int(C.total_chars(history or []))
        st["headroom_chars"] = int(C.headroom_chars())
        st["ratio"] = round(float(C.overall_ratio(history or [])), 2)
        st["measured"] = True
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "arch/frugal.py:66")
    st["free_chars"] = max(0, st["budget_chars"] - st["fixed_chars"] - st["history_chars"])
    if st["budget_chars"]:
        st["fixed_ratio"] = round(100.0 * st["fixed_chars"] / st["budget_chars"], 1)
    return st


def overhead_advice(state: dict) -> str:
    """固定开销才是大头时，直接说该动哪儿（别去删历史）。"""
    s = state or {}
    if not s.get("measured"):
        return ""
    if s.get("fixed_ratio", 0) >= ADVICE_FIXED_RATIO:
        return ("固定开销占预算 %.1f%%（system + 工具 schema %d 字符）—— 先按需加载工具 "
                "schema，而不是删历史" % (s["fixed_ratio"], s["fixed_chars"]))
    if s.get("history_chars", 0) > s.get("headroom_chars", 0):
        return ("历史 %d 字符已超余量 %d —— 该走 agent.context 的 compress，而不是继续硬发"
                % (s["history_chars"], s["headroom_chars"]))
    return ""


# ── 硬逻辑 2：余量 -> 步数上限 ───────────────────────────────
def plan_budget(state: dict, max_steps=None, per_step_chars=None) -> dict:
    """余量 -> 单轮步数上限。**余量充足时对齐 react**（上限 = MAX_STEPS）。

    这里只回答"窗口还装得下多少**新增历史**"：每步大约新增
    `ARCH_FRUGAL_STEP_CHARS`（默认 2000）字符。固定开销不参与这个除法 ——
    它决定的是"每次调用要发多少"，进账单与 `overhead_advice()`。
    """
    s = state or {}
    cap = int(max_steps or 0) or int(_cfg("MAX_STEPS", 60) or 60)
    per_step = int(per_step_chars or 0) or int(_cfg("ARCH_FRUGAL_STEP_CHARS", 2000) or 2000)
    free = max(0, int(s.get("free_chars") or 0))
    # 能装下的步数 = 余量 // 每步新增（取整）；至少留 1 步让任务有进展
    affordable = max(1, int(free / per_step)) if per_step > 0 else cap
    loop_steps = max(1, min(cap, affordable))
    plan = {"cap": cap, "loop_steps": loop_steps, "affordable_steps": affordable,
            "per_step_chars": per_step, "free_chars": free,
            "fixed_per_call_chars": int(s.get("fixed_chars") or 0),
            "max_rounds": int(_cfg("ARCH_FRUGAL_MAX_ROUNDS", 2) or 2)}
    if loop_steps < cap:
        plan["reason"] = ("余量只装得下 %d 步（预算 %d / 固定 %d / 历史 %d）"
                          % (loop_steps, s.get("budget_chars"),
                             s.get("fixed_chars"), s.get("history_chars")))
    else:
        plan["reason"] = "余量充足，沿用上限 %d（与 react 对齐）" % cap
    return plan


def should_step(state: dict, rounds_done: int, plan: dict, last_output: str = "") -> tuple:
    """要不要**再花一轮**。返回 (能不能, 原因)。这是它省钱的核心判定。

      0 轮          -> 走（第一轮）
      已达补轮上限   -> 停
      余量用尽       -> 停
      上一轮产出够   -> **停**（不再花第二轮的钱）
      上一轮产出过薄 -> 补一轮（有实证的"没干完"信号）
    """
    p = plan or {}
    if int(rounds_done) <= 0:
        return True, ""
    if int(rounds_done) >= int(p.get("max_rounds") or 1):
        return False, "达到补轮上限 %d" % int(p.get("max_rounds") or 1)
    if int((state or {}).get("free_chars") or 0) <= 0:
        return False, "上下文余量已用尽（预算 %s 字符）" % (state or {}).get("budget_chars")
    if not str(last_output or "").strip():
        return True, "上一轮没有产出，补一轮"
    try:
        toks = int(_ctxmod().est_tokens(str(last_output)))
    except Exception:                                            # noqa: BLE001
        toks = None
    if toks is not None and toks < int(
            _cfg("ARCH_FRUGAL_MIN_OUTPUT_TOKENS", DEFAULT_MIN_OUTPUT_TOKENS) or 0):
        return True, "上一轮产出过薄（%d token），补一轮" % toks
    return False, "上一轮产出已够，不再补轮"


def bill_lines(state: dict, plan: dict, steps_done: int, stop_reason: str,
               ledger_rows: list, est_saved: int = 0) -> str:
    """代码生成的成本账单段（模型漏写就由它兜住）。"""
    rows = [r for r in (ledger_rows or []) if isinstance(r, dict)]
    pt = sum(int(r.get("prompt") or 0) for r in rows)
    ct = sum(int(r.get("completion") or 0) for r in rows)
    lines = ["【本次成本账单（代码记账，非估算）】",
             "- 上下文档位：预算 %s 字符 ｜ 固定开销 %s（占 %.1f%%）｜ 历史 %s ｜ 余量 %s"
             % (state.get("budget_chars"), state.get("fixed_chars"),
                state.get("fixed_ratio"), state.get("history_chars"),
                state.get("free_chars")),
             "- 每次调用的固定开销：%s 字符（占预算 %.1f%%）"
             % (state.get("fixed_chars"), state.get("fixed_ratio")),
             "- 本次允许单轮 %s 步（上限 %s），实际走了 %d 轮"
             % (plan.get("loop_steps"), plan.get("cap"), steps_done),
             "- 实测用量：prompt %s / completion %s（%d 条调用记录）" % (pt, ct, len(rows)),
             "- 停止原因：%s" % (stop_reason or "正常完成")]
    if est_saved:
        lines.append("- 相对『一上来就跑满上限』的**估算**节省：约 %d token（估算值，不是实测）"
                     % int(est_saved))
    return "\n".join(lines)


def has_bill(text: str) -> bool:
    return bool(re.search(r"成本账单|用量账单|token 账单", str(text or "")))


# ── 提示词 ───────────────────────────────────────────────────
STEP_PROMPT = """继续把这件事做完。**这一轮只有 {left} 步预算**，请把力气花在最关键的地方。

目标：{goal}

已有的进展（上一轮产出摘要）：
{prev}

要求：
- 先判断还差什么，再动手；不要重复已经完成的部分；
- 预算花完就如实停下并说明还差什么，不要假装完成。
"""

FOLLOWUP_PROMPT = """上一轮的产出太薄，补一轮把关键结论补齐（仍然只有 {left} 步预算）。

目标：{goal}

上一轮产出：
{prev}

要求：只补缺口，不要重述；补不上就如实说补不上。
"""

REPORT_PROMPT = """把这次任务的结果交付出去。

目标：{goal}

各轮产出：
{rounds}

要求：
- 结论 + 依据；
- 如实说明还差什么、为什么停在这个程度；
- 不要夸大完成度。
"""


class FrugalArch(ArchBase):
    name = "frugal"
    desc = ("节用：按上下文余量决定单轮步数与是否补轮，每步记账，余量紧就如实早停"
            "（不改写历史、不省略内容）")
    priority = 60          # 最"经济"的一档，排在 port 之后
    needs = ("loop", "runner")

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        # [2026-10-16 用户决定·砍掉治理] 原来这里 import 上下文成本账本与引用率度量 ——
        # 两者随治理层一起移除，frugal 只保留自己的预算/步数记账（见下面 rows 的构造）。

        state, plan, advice, steps = self._audit(ctx)

        rows, outputs, stop_reason, round_no, usage_last, round_reasons, state, plan = (
            self._rounds(ctx, goal, state, plan, steps))


        # 估算节省（**只进 estimated_* 字段**，不混进真值）
        final, est_saved = self._report(ctx, goal, state, plan, outputs, rows,
                                        round_no, stop_reason, usage_last, steps)

        return make_result(
            self.name, True, final,
            steps=steps, rounds=round_no or 1, tokens=ctx.tokens(),
            usage_source=ctx.usage_source(),
            reason=(stop_reason if stop_reason and "达到本次预算允许的步数" in stop_reason else ""),
            elapsed=ctx.elapsed(),
            evidence={
                "budget_chars": state.get("budget_chars"),
                "fixed_chars": state.get("fixed_chars"),
                "fixed_ratio": state.get("fixed_ratio"),
                "history_chars": state.get("history_chars"),
                "free_chars": state.get("free_chars"),
                "ratio": state.get("ratio"),
                "loop_steps": plan.get("loop_steps"),
                "fixed_per_call_chars": plan.get("fixed_per_call_chars"),
                "round_reasons": round_reasons,
                "cap": plan.get("cap"),
                "rounds": round_no,
                "stop_reason": stop_reason,
                "advice": advice,
                "usage": {k: (usage_last or {}).get(k) for k in
                          ("measured", "sent_chars", "useful_chars", "unused_chars",
                           "unused_ratio", "reason")},
                "usage_top_unused": (usage_last or {}).get("top_unused") or [],
                "ledger_rows": len(rows),
                "ledger_prompt_total": sum(int(r.get("prompt") or 0) for r in rows),
                "ledger_completion_total": sum(int(r.get("completion") or 0) for r in rows),
                "ledger_calls": sum(int(r.get("calls") or 0) for r in rows),
                "usage_unknown_rounds": len([r for r in rows
                                             if r.get("usage_source") != "provider"]),
                "prefix_stable_chars": (rows[-1].get("prefix_stable_chars") if rows else 0),
                "estimated_saved_tokens": est_saved,
                "content_untouched": True,      # 本架构不改写历史（不许省略）
                "code_gates": ["context_state", "plan_budget", "should_step"],
            },
        )

    # ── 分阶段（run 只做编排；每段 ≤120 行）───────────────
    def _audit(self, ctx) -> tuple:
        """AUDIT：量上下文账 + 开销建议（只读，不改写历史）。"""
        state = context_state(ctx.history)
        plan = plan_budget(state, max_steps=ctx.data.get("max_steps"))
        advice = overhead_advice(state)
        ctx.emit("arch_start", {"text": (
            "架构 frugal：预算 %s 字符 ｜ 固定开销占 %.1f%% ｜ 本次允许 %d 步%s"
            % (state.get("budget_chars"), state.get("fixed_ratio"), plan["loop_steps"],
               ("（" + advice + "）") if advice else ""))})
        ctx.note("audit", json.dumps({k: state[k] for k in
                                      ("budget_chars", "fixed_chars", "history_chars",
                                       "free_chars", "fixed_ratio")},
                                     ensure_ascii=False))
        steps = [{"title": "AUDIT 量上下文账", "status": "done",
                  "result": "预算 %s ｜ 固定 %s(%.1f%%) ｜ 历史 %s ｜ 余量 %s"
                            % (state.get("budget_chars"), state.get("fixed_chars"),
                               state.get("fixed_ratio"), state.get("history_chars"),
                               state.get("free_chars"))}]
        if advice:
            steps.append({"title": "ADVICE 先动最贵的那块", "status": "done",
                          "result": advice})
        return state, plan, advice, steps

    def _rounds(self, ctx, goal, state, plan, steps) -> tuple:
        """按最新余量逐轮跑（上一轮吃掉多少余量要看得见）；每轮记真实用量。"""
        rows, outputs, stop_reason, round_no = [], [], "", 0
        usage_last = {"measured": False}
        round_reasons = []
        max_rounds = max(1, int(plan.get("max_rounds") or 1))

        while True:
            # 每轮之前按最新余量重新算一次
            state = context_state(ctx.history)
            plan = plan_budget(state, max_steps=ctx.data.get("max_steps"))
            ok, why = should_step(state, round_no, plan, outputs[-1] if outputs else "")
            if not ok:
                stop_reason = why
                break
            if why:
                round_reasons.append(why)
            round_no += 1
            left = max(1, int(plan["loop_steps"]) - 1)
            if round_no == 1:
                task = goal
            else:
                task = FOLLOWUP_PROMPT.format(left=left, goal=goal,
                                              prev=str(outputs[-1] if outputs else "")[:1500])

            ctx.emit("arch_step", {"text": "第 %d 轮（单轮步数上限 %d）：%s"
                                           % (round_no, plan["loop_steps"],
                                              (why or "首轮")[:50])})
            snap = _B.token_snapshot()
            out = ctx.run_loop(task, max_steps=int(plan["loop_steps"]))
            outputs.append(str(out or ""))
            # 每轮真用量：process 级差分（ctx.run_loop 不吸收用量，ctx.tokens() 拿不到）
            delta = _B.token_delta(snap)
            # [2026-10-16 用户决定·砍掉治理] 只留**这一轮自己的用量**（不落盘、不跨会话）。
            _has_usage = bool(int(delta.get("total") or 0))
            usage_last = {"measured": _has_usage,
                          "prompt": int(delta.get("prompt") or 0),
                          "completion": int(delta.get("completion") or 0)}
            rows.append({"prompt": int(delta.get("prompt") or 0),
                         "completion": int(delta.get("completion") or 0),
                         "calls": int(delta.get("calls") or 0),
                         "total": int(delta.get("total") or 0),
                         "usage_source": "provider" if _has_usage else "unknown",
                         "round": round_no, "loop_steps": plan["loop_steps"]})
            ctx.note("round/%d" % round_no, str(out or "")[:160])
            steps.append({"title": "ROUND %d 执行" % round_no, "status": "done",
                          "result": str(out or "")[:200]})
            if round_no >= max_rounds:
                stop_reason = "达到补轮上限 %d" % max_rounds
                break
        return (rows, outputs, stop_reason, round_no, usage_last, round_reasons,
                state, plan)

    def _report(self, ctx, goal, state, plan, outputs, rows, round_no,
                stop_reason, usage_last, steps) -> tuple:
        """REPORT：交付正文 + 账单（模型漏写账单就由代码补）。"""
        baseline = int(plan.get("cap") or 0)
        est_saved = 0
        if rows:
            try:
                avg = int(sum(int(r.get("prompt") or 0) for r in rows) / max(len(rows), 1))
            except Exception:                                    # noqa: BLE001
                avg = 0
            if baseline > int(plan.get("loop_steps") or 0) and avg:
                est_saved = (baseline - int(plan.get("loop_steps"))) * avg

        rounds_text = "\n\n".join("第 %d 轮：%s" % (i + 1, t[:1200])
                                  for i, t in enumerate(outputs)) or "（没有产出）"
        final = ctx.ask("summarizer", REPORT_PROMPT.format(goal=goal, rounds=rounds_text))
        bill = bill_lines(state, plan, round_no, stop_reason, rows, est_saved)
        try:
            # [2026-10-29 修] 原来写 `if U.enabled():`，而 U 从未定义（静默 NameError，
            # 被 except 吞进 _qnote），这段账单追加永远不生效。真值是 usage_last["measured"]。
            # 另外原调用 bill_lines(usage_last or {}) 与 bill_lines 的签名不符，这里改成
            # 直接追加一行本轮实测用量，保持原意（把真用量写进账单）且不引入新 API。
            if (usage_last or {}).get("measured"):
                bill += ("\n- 本轮实测用量：prompt %s / completion %s"
                         % (usage_last.get("prompt"), usage_last.get("completion")))
        except Exception as _e:                                    # noqa: BLE001
            _qnote(_e, "arch/frugal.py:325")
        if not str(final or "").strip() or str(final)[:6].startswith("[失败]"):
            final = "【任务结论】\n%s\n\n%s" % (rounds_text, bill)
        elif not has_bill(final):
            final = str(final).rstrip() + "\n\n" + bill
        steps.append({"title": "REPORT 交付（含账单）", "status": "done",
                      "result": str(final)[:300]})
        return final, est_saved

    @staticmethod
    def _thin(text: str) -> bool:
        try:
            return int(_ctxmod().est_tokens(str(text or ""))) < int(
                _cfg("ARCH_FRUGAL_MIN_OUTPUT_TOKENS", DEFAULT_MIN_OUTPUT_TOKENS) or 0)
        except Exception:                                        # noqa: BLE001
            return False