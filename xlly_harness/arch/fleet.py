"""fleet 架构：编队协作 —— 同一份简报发多台设备各自作答，本机汇判（v2 M4，设计稿 §5.4.2）。

与 debate/tournament 的关系：
  · debate 是**本地**多角色（同一台机器上的多个视角），fleet 是**跨设备多现实**
    （不同模型/平台/数据）——回应的分歧往往来自环境不同，而不是立场不同；
  · 裁判思路（先看后判、列分歧）借 tournament 的经验，但代码独立、不互相 import。

流程（四段，每段都有"如实"的下限）：
  BRIEF（本地出简报，失败就用原目标）-> FANOUT（各设备独立作答，并行发）
  -> JUDGE（本地汇判：合并/挑优/列分歧；有效回应 < ARCH_FLEET_MIN_RESPONSES 时
  **如实降级**为「编队不可用，已本机单跑」，照样交付、报告里写清每台为什么没回）
  -> REPORT（代码拼「编队台账」：各设备署名、耗时、用量拿到没拿到）。

开关：`ARCH_FLEET_PEERS="cloud,phone"`（空=架构不可用）、
`ARCH_FLEET_TIMEOUT=120`（秒，默认 peer_runner 用）、`ARCH_FLEET_MIN_RESPONSES=2`。
默认架构仍是 react —— 这个架构只有显式 `/arch fleet`（或配置）才会跑。
远端花的是**对端自己的 key**：`tokens` 只记本地（简报/汇判），远端用量单独进
`evidence.usage_remote`（拿不到=null），usage_source 在两边都有数时标 `mixed`
（§5.4.3：分清 local 与 remote:<peer>，不混算、不编数）。
"""

import time
from concurrent.futures import ThreadPoolExecutor

from .base import ArchBase, ArchContext, make_result
from .peers import default_peer_runner

BRIEF_PROMPT = """你是编队主控。把下面的目标整理成一份**任务简报**，发给其他设备上的 agent
（它们看不到我们这边的对话历史，简报必须自包含）。

目标：{goal}

要求：
- 背景、要产出什么、验收标准、约束；缺的信息写「未知」，不要编造；
- 300 字以内，直接输出简报正文。
"""

FANOUT_PROMPT = """{brief}

—— 这是来自另一台设备（编队主控）的协作请求：请针对上面的简报独立给出你的方案与依据。
要求：
- 列出你依据的事实/假设（尤其是你所在环境特有的：平台、可用工具、数据）；
- 不确定就写不确定，不要编造；
- 直接输出正文，不要客套。
"""

JUDGE_PROMPT = """你是编队主控。刚才把同一份简报发给了 {n} 台设备，收到了以下独立回应。
请汇判：合并共识 / 挑出更优方案（说明为什么）/ 列出分歧（说明你倾向哪边）。

简报：
{brief}

各设备回应：
{responses}

要求：
- 注明关键结论来自哪台设备（用设备名署名）；
- 分歧处不要和稀泥：说清依据；
- 不确定处如实标注，不要编造。
"""


def _cfg(name, default=None):
    try:
        from .. import config as _c
        v = getattr(_c, name, default)
        return default if v in (None, "") else v
    except Exception:                                            # noqa: BLE001
        return default


# ── [2026-11-03 委派降级可解释] 最近一次编队降级的结构化记录 ─────────
# 用户/状态页最想知道「上次为什么没走远端」。kind：
#   ""              还没有跑过
#   "not_configured" ARCH_FLEET_PEERS 为空（架构不可用）
#   "insufficient"   有效回应 < ARCH_FLEET_MIN_RESPONSES（降级本机单跑）
#   "ok"             最近一次编队正常（有足够回应）
_LAST_DEGRADE = {"kind": "", "reason": "", "ts": 0.0, "peers": 0,
                 "responses": 0, "min_responses": 0}


def last_degrade():
    """最近一次编队降级记录（副本；没跑过时 kind 为空串）。"""
    return dict(_LAST_DEGRADE)


def reset_last_degrade():
    """测试/换任务用：清空最近降级记录。"""
    _LAST_DEGRADE.update(kind="", reason="", ts=0.0, peers=0,
                         responses=0, min_responses=0)


def _record_last(kind, reason="", peers=0, responses=0, min_responses=0):
    _LAST_DEGRADE.update(kind=str(kind), reason=str(reason)[:200],
                         ts=round(time.time(), 3), peers=int(peers or 0),
                         responses=int(responses or 0),
                         min_responses=int(min_responses or 0))


class FleetArch(ArchBase):
    name = "fleet"
    desc = ("编队协作：本机出简报 -> 多台设备各自独立作答 -> 本机汇判 -> "
            "署名台账（跨设备多现实，与 debate 的本地多角色不同）")
    priority = 44          # 夹在 debate(40) 与 union(45) 之间：先本地裁决，再跨设备
    needs = ("runner",)    # JUDGE/BRIEF 用 ctx.ask；FANOUT 走 peer_runner（默认即 transport）

    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        steps = []
        asks = 0
        # [2026-11-03 委派降级] 新一轮开始先清上次记录：状态页始终反映
        # 「本轮/最近一轮」的降级情况，不把上一轮的陈旧原因当成本轮。
        reset_last_degrade()
        peers = self._peers()

        ctx.emit("arch_start", {"text": (
            "架构 fleet：本机出简报 -> 发 %d 台设备独立作答 -> 本机汇判 -> 署名台账"
            % len(peers)) if peers else "架构 fleet：编队未配置（ARCH_FLEET_PEERS 为空）"})

        if not peers:
            _reason = "编队不可用：ARCH_FLEET_PEERS 未配置（空=架构不可用）"
            _record_last("not_configured", _reason, peers=0)
            return make_result(
                self.name, False, "",
                steps=[{"title": "FLEET 未配置", "status": "failed",
                        "result": "ARCH_FLEET_PEERS 为空（空=架构不可用）"}],
                rounds=1, tokens=ctx.tokens(), usage_source=ctx.usage_source(),
                reason=_reason,
                elapsed=ctx.elapsed(),
                evidence={"peers": [], "configured": False})

        min_req = self._min_responses()

        # ── 阶段 1 BRIEF（本地）──────────────────────────────
        brief, brief_fallback, _asks = self._brief_phase(ctx, goal, steps)
        asks += _asks

        # ── 阶段 2 FANOUT（并行发，各设备独立作答）────────────
        rows, responses, fanout_seconds = self._fanout_phase(ctx, peers, brief, steps)

        # ── 阶段 3 JUDGE（本地；不足则如实降级为本机单跑）──────
        degraded = len(responses) < min_req
        judge_text, judge_fallback, _asks = self._judge_phase(
            ctx, goal, brief, responses, min_req, degraded, steps)
        asks += _asks

        # ── 阶段 4 REPORT（代码拼署名台账，不调模型）──────────
        lines = self._report_lines(rows, responses, min_req, degraded)
        final = str(judge_text) + "\n\n" + "\n".join(lines)
        steps.append({"title": "REPORT 署名台账", "status": "done",
                      "result": "共 %d 行" % len(lines)})

        usage_remote = self._usage_remote(rows)
        usage_source = ctx.usage_source()
        if usage_remote["total"]:
            usage_source = "mixed"     # 本地（简报/汇判）+ 远端（对端 key）分开记

        _degrade_reason = (
            "编队不可用：有效回应 %d < %d，已本机单跑"
            % (len(responses), min_req)) if degraded else ""
        if degraded:
            _record_last("insufficient", _degrade_reason,
                         peers=len(peers), responses=len(responses),
                         min_responses=min_req)
        else:
            _record_last("ok", "", peers=len(peers),
                         responses=len(responses), min_responses=min_req)

        return make_result(
            self.name, True, final,
            steps=steps,
            rounds=1,
            tokens=ctx.tokens(),
            usage_source=usage_source,
            reason=_degrade_reason,
            elapsed=ctx.elapsed(),
            evidence={
                "peers": peers,
                "configured": True,
                "min_responses": min_req,
                "responses": len(responses),
                "degraded": degraded,
                "brief_chars": len(brief),
                "brief_fallback": brief_fallback,
                "judge_fallback": judge_fallback,
                "fanout_seconds": fanout_seconds,
                "asks": asks,
                "per_peer": [{"peer": r["peer"], "ok": r["ok"], "status": r["status"],
                              "seconds": r["seconds"], "usage_total": r["usage_total"],
                              "text_chars": r["text_chars"], "why": r["why"]}
                             for r in rows],
                "usage_remote": usage_remote,
            },
        )

    # ── 分阶段（run 只做编排；每段 ≤120 行）───────────────
    @staticmethod
    def _min_responses() -> int:
        """有效回应下限（配置非法就按默认 2，不抛）。"""
        try:
            return max(1, int(_cfg("ARCH_FLEET_MIN_RESPONSES", 2) or 2))
        except (TypeError, ValueError):
            return 2

    def _brief_phase(self, ctx, goal, steps) -> tuple:
        """BRIEF：本地出简报；失败就用原目标（不卡在这）。"""
        brief = str(ctx.ask("planner", BRIEF_PROMPT.format(goal=goal)) or "").strip()
        brief_fallback = False
        if not brief or brief.startswith("[失败]") or len(brief) < 8:
            brief = "目标：%s" % str(goal or "").strip()
            brief_fallback = True
            ctx.emit("arch_note", {"text": "简报生成失败 -> 直接发原目标（不卡在这）"})
        steps.append({"title": "BRIEF 出简报", "status": "done",
                      "result": str(brief)[:300]})
        return brief, brief_fallback, 1

    @staticmethod
    def _peer_call(runner, peer, prompt) -> dict:
        """一台设备的独立作答（超时/异常都归一成一行台账，不抛）。"""
        t0 = time.time()
        try:
            r = runner(peer, prompt)
        except Exception as e:                                   # noqa: BLE001
            r = {"ok": False, "status": "error",
                 "why": "%s: %s" % (type(e).__name__, e)}
        wall = round(time.time() - t0, 2)
        r = r if isinstance(r, dict) else {}
        try:
            secs = float(r.get("seconds") or 0.0)
        except (TypeError, ValueError):
            secs = 0.0
        use = r.get("usage") if isinstance(r.get("usage"), dict) else None
        total = None
        if use:
            try:
                total = max(0, int(use.get("total") or 0)) or None
            except (TypeError, ValueError):
                total = None
        return {"peer": str(peer), "ok": bool(r.get("ok")) and bool(
                    str(r.get("text") or "").strip()),
                "text": str(r.get("text") or ""), "status": str(r.get("status") or ""),
                "seconds": secs or wall, "usage_total": total,
                "why": str(r.get("why") or ""),
                "text_chars": len(str(r.get("text") or ""))}

    def _fanout_phase(self, ctx, peers, brief, steps) -> tuple:
        """FANOUT：并行发（各设备独立作答）；保序，与 peers 顺序一致。"""
        data = getattr(ctx, "data", None) or {}
        runner = data.get("peer_runner") if isinstance(data, dict) else None
        if not callable(runner):
            runner = default_peer_runner
        fan_prompt = FANOUT_PROMPT.format(brief=brief)
        t0 = time.time()
        with ThreadPoolExecutor(max_workers=max(1, len(peers))) as ex:
            rows = list(ex.map(lambda p: self._peer_call(runner, p, fan_prompt), peers))
        fanout_seconds = round(time.time() - t0, 2)
        responses = [r for r in rows if r["ok"]]
        for r in rows:
            ctx.emit("arch_step", {"text": "设备 %s：%s" % (
                r["peer"],
                "有回应" if r["ok"] else "没拿到（%s）"
                % (r["why"] or r["status"] or "空回"))})
        steps.append({"title": "FANOUT 分发", "status": "done",
                      "result": "有效回应 %d/%d 台（%.1fs）"
                                % (len(responses), len(peers), fanout_seconds)})
        return rows, responses, fanout_seconds

    def _judge_phase(self, ctx, goal, brief, responses, min_req, degraded, steps) -> tuple:
        """JUDGE：本地汇判；有效回应不足则如实降级为本机单跑。"""
        if degraded:
            ctx.emit("arch_note", {"text": "编队不可用（有效回应 %d < 要求 %d）-> "
                                           "已本机单跑（如实标注）"
                                           % (len(responses), min_req)})
            _local = ctx.ask("general", str(goal or brief))
            judge_text = str(_local or "").strip()
            if not judge_text or judge_text.startswith("[失败]"):
                judge_text = "（本机单跑也没出结果：%s）" % (judge_text or "空产出")
            steps.append({"title": "JUDGE 汇判", "status": "done",
                          "result": "降级：编队不可用，已本机单跑"})
            return judge_text, False, 1
        resp_text = "\n\n".join(
            "[%s]（%s，用时 %ss）\n%s" % (r["peer"], r["status"],
                                         r["seconds"], r["text"][:1500])
            for r in responses)
        judge_text = str(ctx.ask("summarizer", JUDGE_PROMPT.format(
            n=len(responses), brief=brief, responses=resp_text)) or "").strip()
        judge_fallback = False
        if not judge_text or judge_text.startswith("[失败]"):
            judge_text = self._judge_fallback(responses)
            judge_fallback = True
        steps.append({"title": "JUDGE 汇判", "status": "done",
                      "result": str(judge_text)[:400]})
        return judge_text, judge_fallback, 1

    @staticmethod
    def _report_lines(rows, responses, min_req, degraded) -> list:
        """REPORT：代码拼署名台账（各设备署名、耗时、用量拿到没拿到）。"""
        lines = ["【编队台账】"]
        if degraded:
            lines.append("- 编队不可用（有效回应 %d < 要求 %d）：已本机单跑"
                         % (len(responses), min_req))
        for r in rows:
            if r["ok"]:
                lines.append("- %s：应答 %ss，用量 %s"
                             % (r["peer"], r["seconds"],
                                ("%d token" % r["usage_total"])
                                if r["usage_total"] else "未取到"))
            else:
                lines.append("- %s：没拿到（%s）"
                             % (r["peer"], r["why"] or r["status"] or "空回"))
        return lines

    @staticmethod
    def _usage_remote(rows) -> dict:
        """远端用量：只记对端自己的 key 消耗；拿不到=null，不编数。"""
        by_peer = {}
        for r in rows:
            if r["ok"]:
                by_peer[r["peer"]] = r["usage_total"]
        known = [v for v in by_peer.values() if isinstance(v, int)]
        return {"by_peer": by_peer, "total": sum(known) if known else None}

    @staticmethod
    def _peers() -> list:
        """编队清单（ARCH_FLEET_PEERS："cloud,phone"；中文逗号也认）。空=架构不可用。"""
        raw = str(_cfg("ARCH_FLEET_PEERS", "") or "").replace("，", ",")
        out = []
        for part in raw.split(","):
            nm = part.strip()
            if nm and nm not in out:
                out.append(nm)
        return out

    @staticmethod
    def _judge_fallback(responses: list) -> str:
        """汇判者不给力：按设备罗列原回应（不编造合并），台面信息一条不丢。"""
        parts = ["【汇判失败，以下为各设备原回应】"]
        for r in responses or []:
            parts.append("【%s】\n%s" % (r.get("peer"), str(r.get("text") or "")[:1500]))
        return "\n\n".join(parts)
