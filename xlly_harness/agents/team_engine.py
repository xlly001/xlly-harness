"""专家团调度引擎（Expert Team Mode）。

[2026-10-02 新增] /team "复杂目标" 的调度层。

流程（与用户约定一致）：
  项目经理(本引擎) -> 架构师拆解 -> 代码专家实现 x 测试专家验证
  -> 审查员交叉验证 -> 不通过则打回重做 -> 汇总【结论/意见/方案】三段式报告

熔断（防死循环，四道）：
  1. 最大讨论轮次        max_rounds   (默认 5)
  2. 最大 Token 消耗      max_tokens   (默认 500000)
  3. 最大运行时间(秒)     max_seconds  (默认 7200)
  4. 连续失败次数         max_fails    (默认 5)

任一触发 -> 状态置 PAUSED/FAILED，保留已完成产出，给用户汇报卡在哪。

复用：agents/expert_registry.py(专家定义) + agents/shared_context.py(共享区)
      + agents/orchestrator.py(run_one 执行子 agent)。
runner 可注入 —— 测试时传桩函数，无网无模型也能跑通逻辑。
"""
from __future__ import annotations

import json
import os
import re
import time

from . import expert_registry as reg
from .shared_context import SharedContext
from ..quiet import note as _qnote

# 默认熔断阈值
DEFAULTS = {
    "max_rounds": 5,
    "max_tokens": 500_000,
    "max_seconds": 7200,
    "max_fails": 5,
}

# 每位专家跑完后，下一位是谁（用于断点续跑：续跑时按这个顺序接着来）
_NEXT_ROLE = {
    "architect": "coder",
    "coder": "tester",
    "tester": "reviewer",
    "reviewer": "coder",     # 被审查员打回 -> 下一轮从编码开始
    "summarizer": "done",
}

# 专家团进度落盘文件（$XLLY_DATA/team_state.json）
TEAM_STATE_FILE = "team_state.json"


def _state_path() -> str:
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", "")
    except Exception:
        root = ""
    if not root:
        root = os.path.expanduser("~/.xlly_harness")
    return os.path.join(root, TEAM_STATE_FILE)


def save_team_state(st: dict) -> dict:
    if not isinstance(st, dict):
        return {}
    st["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    p = _state_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
            # [2026-10-13 修·审计发现] 补 flush + fsync（原来只有 tmp + replace）。
            # 专家团是**花钱最多**的路径：各成员跑完的结论、汇总、用量都记在这份
            # 状态里。掉电留下空文件 = 整轮花费与结论一起消失，且没有任何提示。
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                _qnote(_e_fsync, "agents/team_engine:save_team_state:fsync")
        os.replace(tmp, p)
    except Exception as _e:
        _qnote(_e, "agents/team_engine.py:74")
    return st


def load_team_state() -> dict:
    p = _state_path()
    if not os.path.exists(p):
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def clear_team_state() -> None:
    try:
        os.remove(_state_path())
    except Exception as _e:
        _qnote(_e, "agents/team_engine.py:94")


def team_status_text() -> str:
    """给人看的一行式进度（/team status）。"""
    st = load_team_state()
    if not st:
        return "(还没有专家团记录；用 /team \"目标\" 开一轮)"
    experts = {k: (v.get("text") or "")[:60].replace("\n", " ")
               for k, v in ((st.get("shared") or {}).get("items") or {}).items()}
    lines = ["专家团：%s" % st.get("goal", ""),
             "  状态：%s%s" % (st.get("status", "?"),
                              ("（%s）" % st["reason"]) if st.get("reason") else ""),
             "  轮次：第 %s 轮   下一段：%s" % (st.get("round", 0),
                                          st.get("stage", "?")),
             "  时间：%s（更新 %s）" % (st.get("created", "?"), st.get("updated", "?"))]
    if experts:
        lines.append("  各专家产出：")
        for k, v in experts.items():
            lines.append("    - %s：%s" % (k, v or "(空)"))
    if st.get("status") in ("PAUSED", "FAILED", "RUNNING"):
        lines.append("  /team resume 接着跑")
    return "\n".join(lines)

# 审查员判"打回"的关键词（只在没有显式 VERDICT 行时才当兜底）
REJECT_MARKS = ("打回", "不通过", "未通过", "重做", "fail", "FAIL", "驳回")

# 剥掉代码块 / 行内代码后再找关键词：命令与输出里出现 FAIL/fail 是常态，
# 那不代表"打回"（实测就是这么误判的）。
_FENCE_RE = re.compile(r"```.*?```", re.S)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
# 否定前缀：紧跟其后的关键词不算打回（"无 FAIL"、"没有不通过"…）
_NEG_PREFIX = ("无", "没有", "未发现", "未出现", "不存在", "none", "no", "not")


def _est_tokens(text) -> int:
    """粗估 token：中文约 1 字 1 token，保守按 1.5 字符/token 偏高估。"""
    n = len(str(text or ""))
    return int(n / 1.5)


def _reject_reason(review_text: str) -> str:
    """专家结论是不是"打回"。返回打回原因，空串 = 通过。

    [2026-10-09 重写] 原来是无脑子串匹配 REJECT_MARKS，实测把一次**通过**的
    真实专家团判成了打回：测试专家正文里（代码块/说明里）出现了 FAIL 字样，
    于是目标直接 FAILED、报告为空。现在按可靠性排序：

      1) 先认显式结论行 `VERDICT: PASS|REJECT|OK|FAIL`（提示词要求每位专家
         最后单独输出这一行）—— 这是唯一权威判定；
      2) 没有结论行时，剥掉 ```代码块``` 与 `行内代码` 再找关键词；
      3) 关键词若紧跟否定词（无 / 没有 / 未发现 / not / no），不算打回。
    """
    s = str(review_text or "")
    m = re.search(r"VERDICT\s*[:：]\s*\[?\s*(PASS|REJECT|OK|FAIL)", s, re.I)
    if m:
        v = m.group(1).upper()
        return "" if v in ("PASS", "OK") else "专家判定 %s" % v
    plain = _INLINE_CODE_RE.sub(" ", _FENCE_RE.sub(" ", s))
    for mark in REJECT_MARKS:
        i = plain.find(mark)
        while i != -1:
            head = plain[max(0, i - 12):i].strip().lower()
            negated = any(head.endswith(p) for p in _NEG_PREFIX)
            # "FAIL 数为 0" / "fail: 0" 这类计数为 0 的写法也不是打回
            tail = plain[i + len(mark):i + len(mark) + 8].lstrip(" :：=为项数个").lower()
            zeroed = tail[:1] in ("0", "零")
            if not negated and not zeroed:
                return plain[max(0, i - 20):i + 60]
            i = plain.find(mark, i + 1)
    return ""


class Budget:
    """熔断计数器。"""

    def __init__(self, **kw):
        cfg = dict(DEFAULTS)
        cfg.update({k: v for k, v in kw.items() if v})
        self.max_rounds = int(cfg["max_rounds"])
        self.max_tokens = int(cfg["max_tokens"])
        self.max_seconds = int(cfg["max_seconds"])
        self.max_fails = int(cfg["max_fails"])
        self.tokens = 0
        self.fails = 0
        self.rounds = 0
        self.t0 = time.time()

    def add(self, text):
        self.tokens += _est_tokens(text)

    def elapsed(self) -> float:
        return time.time() - self.t0

    def tripped(self) -> str:
        """返回熔断原因，空串表示还安全。"""
        if self.rounds >= self.max_rounds:
            return "达到最大讨论轮次 %d" % self.max_rounds
        if self.tokens >= self.max_tokens:
            return "达到最大 Token 消耗 %d" % self.max_tokens
        if self.elapsed() >= self.max_seconds:
            return "达到最大运行时间 %ds" % self.max_seconds
        if self.fails >= self.max_fails:
            return "连续失败达到 %d 次" % self.max_fails
        return ""


def _default_runner():
    from .orchestrator import run_one
    return run_one


class ExpertTeam:
    """一次专家团协作的运行时。"""

    def __init__(self, goal: str, runner=None, on_stage=None, resume_state=None,
                 **budget_kw):
        self.goal = str(goal or "")
        self.sc = SharedContext(self.goal)
        self.budget = Budget(**budget_kw)
        self.runner = runner or _default_runner()
        self.transcript = []      # 内部记录，不直接给用户
        # [2026-10-09 新增] 进度回调（可选）：每位专家开口前调一次。
        # 起因：/team 在终端里同样全程无声，架构师+编码+测试+审查至少 4 次
        # 模型往返，用户只能干等，很容易以为卡死而 Ctrl+C。默认 None =
        # 老行为不变（服务端/H5 调用时不会往日志里喷进度行）。
        self.on_stage = on_stage
        # [2026-10-09 新增 · 断点续跑] 状态：已完成轮次 / 下一段该谁 / 架构师方案 /
        # 已汇总报告 / 创建时间。整个对象每跑完一位专家就落一次盘。
        self.round = 0
        self.stage = "coder"      # 下一段该谁（architect/coder/tester/reviewer/done）
        self.plan_text = ""
        self.report_text = ""
        self.created = time.strftime("%Y-%m-%d %H:%M:%S")
        if resume_state:
            self._restore(resume_state)

    # ── 进度落盘 / 恢复 ───────────────────────────────
    def _snapshot(self, status: str = "RUNNING", reason: str = "") -> dict:
        return {
            "goal": self.goal,
            "round": self.round,
            "stage": self.stage,
            "plan": self.plan_text,
            "report": self.report_text,
            "transcript": self.transcript[-40:],
            "shared": self.sc.to_dict(),
            "budget": {
                "tokens": self.budget.tokens,
                "fails": self.budget.fails,
                "rounds": self.budget.rounds,
                "elapsed": round(self.budget.elapsed(), 1),
                "max_rounds": self.budget.max_rounds,
                "max_tokens": self.budget.max_tokens,
                "max_seconds": self.budget.max_seconds,
                "max_fails": self.budget.max_fails,
            },
            "status": status,
            "reason": reason,
            "created": self.created,
        }

    def _persist(self, status: str = "RUNNING", reason: str = "") -> None:
        save_team_state(self._snapshot(status, reason))

    def _restore(self, st: dict) -> None:
        """从落盘状态恢复：目标/轮次/下一段/各家产出/预算计数/已用时间。"""
        self.goal = st.get("goal") or self.goal
        self.sc = SharedContext.from_dict(st.get("shared") or {}) or self.sc
        if not self.sc.goal:
            self.sc.goal = self.goal
        self.round = int(st.get("round") or 0)
        self.stage = st.get("stage") or "coder"
        self.plan_text = st.get("plan") or ""
        self.report_text = st.get("report") or ""
        self.transcript = list(st.get("transcript") or [])
        self.created = st.get("created") or self.created
        b = st.get("budget") or {}
        self.budget.tokens = int(b.get("tokens") or 0)
        self.budget.fails = int(b.get("fails") or 0)
        self.budget.rounds = int(b.get("rounds") or 0)
        self.budget.max_rounds = int(b.get("max_rounds") or self.budget.max_rounds)
        self.budget.max_tokens = int(b.get("max_tokens") or self.budget.max_tokens)
        self.budget.max_seconds = int(b.get("max_seconds") or self.budget.max_seconds)
        self.budget.max_fails = int(b.get("max_fails") or self.budget.max_fails)
        # 时间预算要接着算：把上次已用时间挪到 t0 之前
        try:
            self.budget.t0 = time.time() - float(b.get("elapsed") or 0)
        except Exception as _e:
            _qnote(_e, "agents/team_engine.py:283")

    # ── 单个专家一次发言 ──────────────────────────────
    def _ask(self, role: str, task: str, pin: bool = False) -> str:
        exp = reg.get_expert(role)
        if self.on_stage:
            try:
                self.on_stage(role, task, len(self.transcript) + 1)
            except Exception as _e:
                _qnote(_e, "agents/team_engine.py:292")
        # 落盘"现在正在跑谁"：这次调用中途挂了（Ctrl+C / 进程被杀），
        # 续跑会重跑这一段，而不是把这一段当已完成。
        self.stage = role
        self._persist()
        ctx = self.sc.digest(exclude=role) if self.sc.keys() else ""
        prompt = reg.build_prompt(role, self.goal, ctx)
        # [2026-10-09 新增·计量] 真实用量回流：塞一个 sink 给 orchestrator，
        # 拿厂商返回的 usage 而不是"专家输出文本长度/1.5"的估算。
        # 原来 Budget.tokens 只统计输出文本，500k 的 token 熔断因此严重低估。
        _usage = {}
        spec = {
            "id": "%s-%d" % (role, len(self.transcript) + 1),
            "role": role,
            "task": task,
            "system_prompt": prompt,
            # [2026-10-11 改·能力对齐] 默认**不**按角色锁工具（专家也是子 Agent，
            # 与主 Agent 同工具面）。要旧的最小权限口径：config.TEAM_ROLE_TOOL_LOCK。
            "_usage_sink": _usage,
        }
        try:
            _allow = reg.role_allowed_tools(role)
        except Exception:
            _allow = None
        if _allow is not None:
            spec["allowed_tools"] = _allow
        try:
            out = self.runner(spec)
            # runner 可能返回 (tid, text) 或直接 text
            text = out[1] if isinstance(out, tuple) and len(out) == 2 else out
        except Exception as e:
            text = "[失败] 专家 %s 异常：%s" % (role, e)
        text = str(text or "")
        self.sc.put(role, text, role=role, pinned=pin)
        self.budget.add(text)
        if _usage.get("total"):
            # 用真实值替换刚才那次文本估算，避免"估算 + 真实"双重计数
            self.budget.tokens -= _est_tokens(text)
            self.budget.tokens += int(_usage["total"])
            self.budget.llm_calls = int(getattr(self.budget, "llm_calls", 0) or 0) \
                + int(_usage.get("calls") or 0)
        self.transcript.append({"role": role, "task": task[:120], "out": text[:500]})
        # 这一段完成了 -> 记下一位是谁，并落盘
        self.stage = _NEXT_ROLE.get(role, "coder")
        self._persist()
        return text

    # ── 主流程 ────────────────────────────────────────
    def run(self) -> dict:
        """跑一轮专家团（resume_state 存在时接着上次继续）。

        [2026-10-09 加断点续跑] 原来中断即全丢：架构师方案、已完成的专家产出、
        轮次、预算计数全在内存里，Ctrl+C 就得从架构师重来。现在每跑完一位专家
        就落盘一次（team_state.json），续跑按 stage 接着来：
          stage=coder     -> 架构师已有方案，直接进本轮编码
          stage=tester    -> 复用本轮编码产出，只跑测试+审查
          stage=reviewer  -> 复用编码+测试，只跑审查
        中断发生在某位专家**调用中**时，stage 仍是那一位 -> 续跑重跑这一段
        （宁可贵一点，也不把没跑完的一步当已完成）。
        """
        # 阶段 1：架构师拆解（续跑时已有方案就跳过，不重做已完成的事）
        if self.plan_text:
            plan = self.plan_text
        else:
            plan = self._ask("architect",
                             "针对团队总目标，先分析现状再拆解子任务，给出技术方案与风险。",
                             pin=True)
            self.plan_text = plan
            self._persist()
        report = self.report_text
        while True:
            stop = self.budget.tripped()
            if stop:
                return self._finish("PAUSED", stop, report, rounds=self.round)

            # 阶段 2：代码专家实现（本轮已完成则复用，不重跑）
            if self.stage == "coder":
                code = self._ask("coder",
                                 "按架构师的方案实现。目标：%s\n方案要点：\n%s"
                                 % (self.goal, plan[:800]))
            else:
                code = self.sc.get("coder")

            # 阶段 3：测试专家验证
            if self.stage == "tester":
                test = self._ask("tester",
                                 "针对代码专家本轮产出设计测试并实际运行，给出 PASS/FAIL。\n"
                                 "产出：\n%s\n"
                                 "最后**单独一行**输出结论：VERDICT: PASS 或 VERDICT: FAIL"
                                 % code[:800])
            else:
                test = self.sc.get("tester")

            # 阶段 4：审查员交叉验证
            review = self._ask("reviewer",
                               "交叉审查代码专家与测试专家的产出，判断是否真的完成。\n"
                               "目标：%s\n代码：%s\n测试：%s\n"
                               "最后**单独一行**输出结论：VERDICT: PASS（通过）"
                               "或 VERDICT: REJECT（打回）"
                               % (self.goal, code[:600], test[:400]))

            why = _reject_reason(review) or _reject_reason(test)
            self.round += 1                    # 本轮走完（任何结论都算一轮）
            self.budget.rounds = self.round

            if not why:
                report = self._finish_report()
                return self._finish("COMPLETED", "", report, rounds=self.round)

            # 打回重做：把审查意见作为下一轮的补充
            self.budget.fails += 1
            plan = ("【上一轮被审查员打回】原因：%s\n请调整方案后重新实现。\n%s"
                    % (why, plan[:600]))
            self.plan_text = plan
            self.stage = "coder"               # 下一轮从头（编码）开始
            self._persist()
            if self.budget.tripped():
                return self._finish("FAILED", self.budget.tripped(), report,
                                    rounds=self.round)

    # ── 汇总 ──────────────────────────────────────────
    def _finish_report(self) -> str:
        """汇总者产出三段式报告。汇总失败则由引擎兜底拼装。"""
        try:
            out = self._ask("summarizer",
                            "把团队这一轮的产出整合成报告，用【任务结论】/"
                            "【各专家意见摘要】/【最终实施方案】三段式。"
                            "严禁出现专家争吵、调用栈、渲染调试日志。")
            if out and "失败" not in out[:6]:
                self.report_text = out
                return out
        except Exception as _e:
            _qnote(_e, "agents/team_engine.py:424")
        rep = self._fallback_report()
        self.report_text = rep
        return rep

    def _fallback_report(self) -> str:
        return ("【任务结论】\n目标已由专家团协作完成。\n\n"
                "【各专家意见摘要】\n- 架构师：%s\n- 代码专家：%s\n"
                "- 测试专家：%s\n- 审查员：%s\n\n【最终实施方案】\n见上述产出。"
                % tuple((self.sc.get(k) or "(无)")[:200]
                        for k in ("architect", "coder", "tester", "reviewer")))

    def _finish(self, status: str, reason: str, report: str,
                rounds: int = 0) -> dict:
        self.stage = "done" if status == "COMPLETED" else self.stage
        # 终态也落盘：/team status 能看到；/team resume 见到 COMPLETED 会拒绝重跑
        try:
            self._persist(status, reason)
        except Exception as _e:
            _qnote(_e, "agents/team_engine.py:443")
        return {
            "ok": status == "COMPLETED",
            "status": status,
            "reason": reason,
            "rounds": rounds,
            "tokens": self.budget.tokens,
            "elapsed": round(self.budget.elapsed(), 1),
            "report": report,
            "experts": {k: (self.sc.get(k) or "")[:400] for k in self.sc.keys()},
        }


def _budget_blocked() -> dict:
    """预算闸：超 daily_usd 就拒绝启动专家团（返回结果体，未超返回 {}）。

    [2026-10-09 新增] 与 goal_mode 同一处策略（cost.budget_guard）：专家团一轮
    至少 4 次模型往返，且现在真实用量已能记账，没有理由不设闸。
    """
    try:
        from ..cost import budget_guard
        ok, msg = budget_guard("专家团")
    except Exception:
        return {}
    if ok:
        return {"_notice": msg} if msg else {}
    return {"ok": False, "status": "FAILED", "reason": msg,
            "report": msg, "experts": {}, "rounds": 0, "tokens": 0,
            "elapsed": 0.0, "budget_blocked": True}


def run_team(goal: str, runner=None, on_stage=None, resume: bool = False,
             **kw) -> dict:
    """入口：跑一次专家团。runner 可注入（测试用）。

    resume=True 时接着上次中断的继续（忽略 goal，用落盘里的目标）。
    """
    if resume:
        return resume_team(runner=runner, on_stage=on_stage, **kw)
    _blk = _budget_blocked()
    if _blk.get("budget_blocked"):
        return _blk
    # [2026-10-09 新增·单写者] 与目标模式共用同一把跨进程锁：CLI 与服务端
    # 同时跑引擎会互相覆盖（team_state / goal_state 都是单槽）。
    try:
        from . import engine_lock as _lock
        _ok, _info = _lock.acquire("专家团")
        if not _ok:
            return {"ok": False, "status": "FAILED", "engine_busy": True,
                    "reason": _lock.busy_message("专家团", _info),
                    "report": _lock.busy_message("专家团", _info),
                    "experts": {}, "rounds": 0, "tokens": 0, "elapsed": 0.0}
        _token = _info.get("token", "")
    except Exception:
        _lock, _token = None, ""
    try:
        res = ExpertTeam(goal, runner=runner, on_stage=on_stage, **kw).run()
    finally:
        try:
            if _lock is not None and _token:
                _lock.release(_token)
        except Exception as _e:
            _qnote(_e, "agents/team_engine.py:505")
    if _blk.get("_notice") and isinstance(res, dict):
        res.setdefault("notice", _blk["_notice"])
    return res


def resume_team(runner=None, on_stage=None, **kw) -> dict:
    """接着上次没跑完的专家团继续（/team resume）。

    [2026-10-09 新增] 中断不再等于全丢：架构师方案、已完成的专家产出、轮次与
    预算计数都在 team_state.json 里，这里读回来继续。
    """
    st = load_team_state()
    if not st:
        return {"ok": False, "status": "ERROR", "reason": "没有可续跑的专家团",
                "report": "（没有可续跑的专家团；用 /team \"目标\" 开一轮）",
                "experts": {}, "rounds": 0, "tokens": 0, "elapsed": 0.0}
    if str(st.get("status") or "").upper() == "COMPLETED":
        return {"ok": True, "status": "COMPLETED",
                "reason": "上一次专家团已经完成（要重跑请 /team \"目标\"）",
                "report": st.get("report") or "(无报告)",
                "experts": {}, "rounds": int(st.get("round") or 0),
                "tokens": 0, "elapsed": 0.0}
    return ExpertTeam(st.get("goal", ""), runner=runner, on_stage=on_stage,
                      resume_state=st, **kw).run()


def format_report(result: dict) -> str:
    """把结果渲染成给用户看的文本（结构化、去噪音）。"""
    if not isinstance(result, dict):
        return str(result)
    r = result.get("report") or "(无报告)"
    head = ("【专家团状态】%s（%d 轮，约 %d tokens，耗时 %.1fs）"
            % (result.get("status", "?"), result.get("rounds", 0),
               result.get("tokens", 0), result.get("elapsed", 0)))
    if result.get("reason"):
        head += "\n【中止原因】" + str(result["reason"])
    return head + "\n\n" + r
