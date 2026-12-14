"""probe 架构：取证式 —— 把「未知项」当一等对象，先测量再决定，停机由代码判定。

[2026-10-11 新增] 架构层第六个成员。与其余五个的**根本差异**在分歧轴：

    react         无轴（模型自己走）
    plan_execute  时间轴：先想全再动手
    reflexion     自我轴：做完自评，不过关重来
    debate        视角轴：同题多人独立答，裁决收敛
    union         分解轴：切互补 lane，按接口拼接
    probe         证据轴：**把"我知不知道"当成一等对象**，交付前把决定性的那个量出来

其余五个都有一个共同默认：模型「已经知道」的东西算数。probe 攻击的就是这个默认。
它治的失败模式是**未验证的自信**（把假设当事实写进交付物）；它自己的失败模式是
**探测过载**（反复测同一件事），由 no-new-info 停机规则 + 次数上限压住。

三处硬逻辑（**不调模型**，这是它区别于其余架构的地方，与 union 的 seamCheck 同一思路，
只是对象从「接口」换成「未知项」）：
  1. rank_unknowns()       下一个测什么 —— 影响面 x 不确定度 / 成本，阻塞项加权
  2. must_stop()           何时停 —— 次数上限 / 预算触顶 / 连续两次没有新增事实
  3. blocking_unverified() 交付闸 —— 还有阻塞项没解决时，产出必须带「未核实」段；
                           模型漏写就由**代码补上**（不靠自觉）

为什么必须用代码而不是提示词：排序与停机是**状态**行为 —— 一次性提示词拦不住模型
「再想想」的惯性，也拦不住它把没核实的东西写成肯定句。这三处做成代码，行为才可测。

零新依赖；不写 print（进度走 ctx.emit，明细走 ctx.note，日志走 logger）。
"""

import json
import re

from .base import ArchBase, ArchContext, make_result

DEFAULT_MAX_PROBES = 3
NO_NEW_INFO_LIMIT = 2          # 连续 N 次探测没有新增事实 -> 停（防 thrash）
SHINGLE_K = 8                  # 「有没有新增事实」的指纹粒度

FRAME_PROMPT = """先别动手。把这件事拆成「要定什么」+「哪些是你不知道、且会影响这个决定的」。

目标：{goal}

要求：
- unknowns 只列**真的不知道**的（别列常识，也别写"需要再想想"这种废话）；
- blocking=true 表示"不核实就不能交付"，只有真正卡住交付的才标；
- impact 0.0~1.0：这件事搞错对结果的影响；confidence 0.0~1.0：你现在对它的把握；
- cost 1~3：核实它的代价（1=读一次/查一下，3=要跑长流程）；
- check 写清「用什么手段能查」，必须是当前环境能执行的（读文件/跑只读命令/查数据）。

只输出 JSON：
{{"decision":"这次真正要定的是什么","unknowns":[{{"id":"U1","question":"...",
"why_matters":"...","check":"...","blocking":true,"impact":0.8,"confidence":0.3,"cost":1}}]}}
"""

PROBE_PROMPT = """去把这件事核实清楚。**只做核实，不要顺手改动任何东西。**

目标：{goal}
要核实的未知项：{id} {question}
为什么它重要：{why}
建议的核实手段：{check}

要求：
- 用工具去看真实情况（读文件 / 跑只读命令 / 查实际数据），不要凭印象回答；
- 最后单独一行给结论：`VERIFIED: <看到的事实>` 或 `REFUTED: <事实>` 或
  `UNKNOWN: <为什么查不到>`；
- 只报你**看到**的事实，别补脑。
"""

COMMIT_PROMPT = """把这件事的结论交付出去。语气必须跟证据强度一致。

目标：{goal}

已核实到的：
{evidence}

仍未核实的（必须如实写进产出，**不许当成已知**）：
{unverified}

要求：
- 给结论 + 依据，依据里标清哪条是核实过的、哪条是推断的；
- 单列一段「未核实」，逐条写清"缺什么、不确定会影响什么"；
- 没核实的部分不要用肯定语气，不确定就说不确定。
"""


def stripFence(text: str) -> str:
    """剥掉模型习惯套的 ```json 围栏。"""
    s = str(text or "").strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
    return (m.group(1) if m else s).strip()


def parseJson(text: str):
    """尽力解析 JSON。失败返回 None（调用方降级，不抛）。

    与 union.py 里那份是同类工具，但**故意不复用**：架构之间不互相依赖，
    任何一个架构都能单独替换/删除，这一层不需要耦合。
    """
    try:
        return json.loads(stripFence(text))
    except Exception:                                            # noqa: BLE001
        return None


def _num(value, default: float, lo: float = 0.0, hi: float = 1.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float(default)
    return max(lo, min(hi, v))


def parse_frame(text: str) -> dict:
    """解析 FRAME 产出：{decision, unknowns[]}。字段规范化，缺的给保守默认。

    `blocking` 缺省按 **True** 处理（保守）：模型没说"这条不要紧"时，宁可多核实一次，
    也不要把没核实的假设当已知交付 —— 这正是本架构要治的病。
    """
    data = parseJson(text)
    if not isinstance(data, dict):
        return {"decision": "", "unknowns": [], "parsed": False}
    raw = data.get("unknowns")
    if not isinstance(raw, list):
        return {"decision": str(data.get("decision") or ""), "unknowns": [], "parsed": False}
    out = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        if not question:
            continue
        out.append({
            "id": str(item.get("id") or ("U%d" % (i + 1))).strip() or ("U%d" % (i + 1)),
            "question": question,
            "why_matters": str(item.get("why_matters") or "").strip(),
            "check": str(item.get("check") or "").strip(),
            "blocking": bool(item.get("blocking", True)),
            "impact": _num(item.get("impact"), 0.5),
            "confidence": _num(item.get("confidence"), 0.5),
            "cost": max(_num(item.get("cost"), 1.0, 1.0, 3.0), 0.5),
            "status": "open",
            "evidence": "",
            "verdict": "",
        })
    return {"decision": str(data.get("decision") or ""), "unknowns": out, "parsed": bool(out)}


def rank_unknowns(unknowns: list) -> list:
    """[硬逻辑 1] 下一个测什么：得分 = 影响面 x (1-把握) x 阻塞加权 / 成本，降序。

    模型只管列未知项和自评 impact/confidence/cost；**排序权在代码** ——
    否则它会挑"好测的"而不是"该测的"。同分按 id 升序，保证可复现。

    status 语义（决定"还测不测"）：
      open           还没测过 -> 可以被选中
      still_unknown  测过但没取到证据 -> **不再重测**（防探测过载），进交付闸
      resolved       取到证据 -> 不再测
    所以本表只返回 open 的；no-new-info 停机因此只在"多条不同未知项连续空手"时触发。
    """
    alive = [u for u in (unknowns or [])
             if isinstance(u, dict) and str(u.get("status") or "open") == "open"]

    def score(u):
        impact = _num(u.get("impact"), 0.5)
        uncertainty = 1.0 - _num(u.get("confidence"), 0.5)
        cost = max(_num(u.get("cost"), 1.0, 1.0, 3.0), 0.5)
        bonus = 1.5 if u.get("blocking") else 1.0
        return impact * uncertainty * bonus / cost

    return sorted(alive, key=lambda u: (-score(u), str(u.get("id") or "")))


def must_stop(probes: int, max_probes: int, budget_reason: str = "",
              no_new_streak: int = 0, no_new_limit: int = NO_NEW_INFO_LIMIT) -> str:
    """[硬逻辑 2] 何时停。返回原因字符串；空串=可以继续探测。"""
    if budget_reason:
        return str(budget_reason)
    if int(probes) >= int(max_probes):
        return "达到探测次数上限 %d" % int(max_probes)
    if int(no_new_streak) >= int(no_new_limit):
        return "连续 %d 次探测没有新增事实（避免探测过载）" % int(no_new_limit)
    return ""


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"[^\w\u4e00-\u9fff]+", "", str(text or "")))


# [2026-10-16 用户决定·砍掉治理] 原来这份指纹实现与 `agent/context_usage.py` 共用一份
# （那边是"引用率账本"，随治理层一起移除了）。现在在本地留一份，**口径不变**：
# 先归一化（去掉标点与空白），再切 k=8 的固定长度指纹。
_SHINGLE_K = 8


def shingles(text, k: int = _SHINGLE_K) -> set:
    """把文本切成固定长度指纹（短于 k 就整体当一个）。"""
    s = _normalize(text)
    if not s:
        return set()
    if len(s) <= k:
        return {s}
    return {s[i:i + k] for i in range(0, len(s) - k + 1)}


def new_facts(text: str, seen: set) -> set:
    """这次探测相对已知内容带来了哪些**新指纹**（空集 = 没有新增事实）。"""
    cur = shingles(text)
    return {x for x in cur if x not in (seen or set())}


def verdict_of(text: str) -> str:
    """从探测产出里读结论标记：verified / refuted / unknown。"""
    m = re.search(r"\b(VERIFIED|REFUTED|UNKNOWN)\s*[:：]", str(text or ""), re.I)
    return m.group(1).lower() if m else ""


def blocking_unverified(unknowns: list) -> list:
    """[硬逻辑 3] 交付闸要拦的清单：阻塞、且没被核实成功的未知项。"""
    out = []
    for u in unknowns or []:
        if not isinstance(u, dict) or not u.get("blocking"):
            continue
        st = str(u.get("status") or "open")
        if st != "resolved" or str(u.get("verdict") or "") == "refuted":
            out.append(u)
    return out


def unverified_block(unverified: list) -> str:
    """代码生成的「未核实」段落（模型漏写时由它兜住，语气不许拔高）。"""
    lines = ["【未核实（未取得证据，不得当成已知）】"]
    for u in unverified or []:
        tag = "查了但没查到" if str(u.get("status") or "") == "still_unknown" else "根本没查"
        lines.append("- %s %s —— %s；影响：%s"
                     % (u.get("id"), u.get("question"), tag,
                        u.get("why_matters") or "未说明"))
    return "\n".join(lines)


def has_unverified_section(text: str) -> bool:
    """产出里是否**显式**写了未核实段。

    交付闸的判据用这个、而不是"有没有提到某个 id"：后者只要模型写一句
    "U1 已核实"就能过关 —— 而"把没核实的写成已知"恰恰是本架构要治的病。
    """
    return bool(re.search(r"未核实|未验证|未能核实|未取得证据|未取证|无法核实",
                          str(text or "")))


def _mentions(text: str, unknown: dict) -> bool:
    """产出里有没有提到这条未知项（用 id 或问题前半段判定，供交付闸用）。"""
    s = str(text or "")
    if not s:
        return False
    uid = str(unknown.get("id") or "")
    if uid and re.search(r"\b%s\b" % re.escape(uid), s):
        return True
    head = _normalize(unknown.get("question"))[:10]
    return bool(head) and head in _normalize(s)


class ProbeArch(ArchBase):
    name = "probe"
    desc = ("取证式：列未知项 -> 按 影响x不确定/成本 排序去实测 -> 代码判停机 -> "
            "交付带证据表（未核实部分如实标注，模型漏写由代码补）")
    priority = 50          # 离默认行为最远的一个
    needs = ("runner", "loop")   # FRAME/COMMIT 走 ctx.ask，PROBE 走 ctx.run_loop（真实工具）

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        from ..agents.team_engine import Budget

        try:
            from .. import config as _c
            cfg_max = int(getattr(_c, "ARCH_PROBE_MAX", DEFAULT_MAX_PROBES) or DEFAULT_MAX_PROBES)
        except Exception:                                        # noqa: BLE001
            cfg_max = DEFAULT_MAX_PROBES
        max_probes = max(1, int(ctx.data.get("max_probes") or cfg_max))

        budget = Budget(max_tokens=int(ctx.max_tokens or 0) or 150000, max_seconds=300)
        steps, asks = [], 0

        ctx.emit("arch_start", {"text": (
            "架构 probe：先列未知项 -> 按影响/成本排序实测 -> 代码判停机 -> 带证据表交付"
            "（探测走真实工具，只读/可逆；未核实的部分不许写成已知）")})

        # ── FRAME ───────────────────────────────────────────
        frame, degraded, _asks = self._frame_phase(ctx, goal, budget, steps)
        asks += _asks

        # ── 内环：RANK -> PROBE -> UPDATE ───────────────────
        probes, stop_reason, ranked = self._probe_loop(
            ctx, goal, frame, max_probes, budget, steps)

        # ── COMMIT（带交付闸）───────────────────────────────
        final, gate_appended, unresolved, mentioned, _asks = self._commit_phase(
            ctx, goal, frame, stop_reason, budget, steps)
        asks += _asks

        verdicts = [str(u.get("verdict") or "") for u in frame["unknowns"]]
        reason = ""
        if unresolved:
            reason = "未核实：" + "；".join(
                "%s %s" % (u["id"], u["question"]) for u in unresolved)
        return make_result(
            self.name, True, final,
            steps=steps,
            rounds=1,
            tokens=ctx.tokens(),
            usage_source=ctx.usage_source(),
            reason=reason,
            elapsed=ctx.elapsed(),
            evidence={
                "unknowns": len(frame["unknowns"]),
                "blocking": len([u for u in frame["unknowns"] if u.get("blocking")]),
                "probes": probes,
                "asks": asks,
                "loop_calls": probes,
                "resolved": len([u for u in frame["unknowns"] if u.get("status") == "resolved"]),
                "verified": len([v for v in verdicts if v == "verified"]),
                "refuted": len([v for v in verdicts if v == "refuted"]),
                "blocking_unresolved": len(unresolved),
                "no_new_info_limit": NO_NEW_INFO_LIMIT,
                "stop_reason": stop_reason,
                "degraded_frame": degraded,
                "gate_appended": gate_appended,
                "model_mentioned_unresolved": mentioned,
                "probe_tokens": budget.tokens,
                "ranked_first": (ranked[0]["id"] if ranked else ""),
                "code_gates": ["rank_unknowns", "must_stop", "blocking_unverified"],
            },
        )

    # ── 分阶段（run 只做编排；每段 ≤120 行）───────────────
    def _frame_phase(self, ctx, goal, budget, steps) -> tuple:
        """FRAME：列未知项；解析不出就退化为单探测（不报错）。"""
        before = ctx.tokens()
        frame_text = ctx.ask("planner", FRAME_PROMPT.format(goal=goal))
        budget.tokens += max(0, ctx.tokens() - before)
        frame = parse_frame(frame_text)
        degraded = False
        if not frame["unknowns"]:
            degraded = True
            frame = {"decision": str(goal or "")[:200], "parsed": False, "unknowns": [{
                "id": "U1",
                "question": "目标里最关键的那个假设是否成立",
                "why_matters": "它是整个结论的地基；错了后面全错",
                "check": "用只读手段核实（读文件 / 跑只读命令 / 查实际数据）",
                "blocking": True, "impact": 0.9, "confidence": 0.2, "cost": 1.0,
                "status": "open", "evidence": "", "verdict": "",
            }]}
            ctx.note("frame", "FRAME 解析不出未知项 -> 退化为单探测（不报错）")
            ctx.emit("arch_note", {"text": "列不出未知项 -> 退化为「核实最关键假设」单探测"})
        steps.append({"title": "FRAME 列未知项", "status": "done",
                      "result": "%d 条（阻塞 %d 条）"
                                % (len(frame["unknowns"]),
                                   len([u for u in frame["unknowns"] if u.get("blocking")]))})
        ctx.note("frame", json.dumps(
            [{"id": u["id"], "q": u["question"][:60], "blocking": u["blocking"],
              "impact": u["impact"], "confidence": u["confidence"], "cost": u["cost"]}
             for u in frame["unknowns"]], ensure_ascii=False))
        return frame, degraded, 1

    def _probe_loop(self, ctx, goal, frame, max_probes, budget, steps) -> tuple:
        """内环 RANK -> PROBE -> UPDATE：只探测阻塞项，代码判停机。"""
        probes, seen, no_new_streak = 0, set(), 0
        stop_reason = ""
        ranked = []
        while True:
            ranked = rank_unknowns(frame["unknowns"])
            target = next((u for u in ranked if u.get("blocking")), None)
            if target is None:
                break                      # 没有阻塞性未知项了：可以交付
            stop = must_stop(probes, max_probes, budget.tripped(), no_new_streak)
            if stop:
                stop_reason = stop
                break
            ctx.emit("arch_step", {"text": "探测 %s（第 %d 次）：%s"
                                           % (target["id"], probes + 1,
                                              target["question"][:60])})
            before = ctx.tokens()
            out = ctx.run_loop(PROBE_PROMPT.format(
                goal=goal, id=target["id"], question=target["question"],
                why=target.get("why_matters") or "未说明",
                check=target.get("check") or "用只读手段核实"))
            probes += 1
            budget.tokens += max(0, ctx.tokens() - before)
            fresh = new_facts(out, seen)
            seen |= fresh
            if fresh:
                no_new_streak = 0
                target["status"] = "resolved"
            else:
                no_new_streak += 1
                target["status"] = "still_unknown"
            target["verdict"] = verdict_of(out)
            target["evidence"] = str(out or "")[:600]
            ctx.note("probe/%s" % target["id"],
                     "%s%s %s" % (target["status"],
                                  ("/" + target["verdict"]) if target["verdict"] else "",
                                  str(out or "")[:140]))
        steps.append({"title": "PROBE 实测", "status": "done",
                      "result": "探测 %d 次%s"
                                % (probes, ("，停机：" + stop_reason) if stop_reason else "")})
        return probes, stop_reason, ranked

    def _commit_phase(self, ctx, goal, frame, stop_reason, budget, steps) -> tuple:
        """COMMIT：交付 + 交付闸（还有阻塞项未核实，产出必须有「未核实」段）。"""
        unresolved = blocking_unverified(frame["unknowns"])
        evidence_text = "\n".join(
            "- %s %s：%s" % (u["id"], u["question"], (u.get("evidence") or "(无产出)")[:220])
            for u in frame["unknowns"] if u.get("evidence")) or "（没有可用的实测记录）"
        unverified_text = "\n".join(
            "- %s %s（影响：%s）" % (u["id"], u["question"], u.get("why_matters") or "未说明")
            for u in unresolved) or "无"

        before = ctx.tokens()
        final = ctx.ask("summarizer", COMMIT_PROMPT.format(
            goal=goal, evidence=evidence_text, unverified=unverified_text))
        budget.tokens += max(0, ctx.tokens() - before)

        gate_appended = False
        mentioned = len([u for u in unresolved if _mentions(final, u)])
        if not str(final or "").strip() or str(final)[:6].startswith("[失败]"):
            final = self._fallback(goal, frame["unknowns"], unresolved, stop_reason)
            gate_appended = bool(unresolved)
        elif unresolved and not has_unverified_section(final):
            # 交付闸：只要还有阻塞项没核实，产出里就**必须**有显式的「未核实」段。
            # 没有就由代码补 —— 判据是"有没有那段"，不是"有没有提到那个 id"，
            # 否则一句"U1 已核实"就能骗过闸（实测踩过）。
            final = str(final).rstrip() + "\n\n" + unverified_block(unresolved)
            gate_appended = True
        steps.append({"title": "COMMIT 交付", "status": "done",
                      "result": str(final)[:400]})
        return final, gate_appended, unresolved, mentioned, 1

    @staticmethod
    def _fallback(goal: str, unknowns: list, unresolved: list, stop_reason: str) -> str:
        """汇总者不给力时的兜底：结论语气跟着证据走，未核实单列。"""
        done = [u for u in unknowns or [] if u.get("status") == "resolved"]
        lines = ["【任务结论】",
                 "原目标：%s" % str(goal or "")[:200],
                 "已核实 %d 条未知项%s。" % (len(done),
                                        ("（停机：%s）" % stop_reason) if stop_reason else "")]
        for u in done:
            lines.append("- [已核实] %s：%s" % (u["id"], str(u.get("evidence") or "")[:200]))
        lines.append("")
        lines.append(unverified_block(unresolved) if unresolved
                     else "【未核实】\n（无 —— 所有阻塞性未知项都取到了证据）")
        return "\n".join(lines)