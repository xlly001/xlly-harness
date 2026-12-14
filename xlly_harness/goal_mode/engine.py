"""Goal Mode 引擎：不限步数循环，直到目标达成或触发熔断。

[2026-10-02 新增] 在 agents/autopilot.py（拆解->执行->验证->重规划）之上
加：状态机 + 四道熔断 + 断点续跑。

闭环：思考规划 -> 调用工具 -> 观察结果 -> 自我验证；
验证失败不中断，autopilot 会重试/重规划；逼近阈值先预警，触顶即 PAUSED。
"""
from __future__ import annotations

import json
import os
import re
import time

from .state import (
    GOAL_IN_PROGRESS, GOAL_VERIFYING, GOAL_COMPLETED, GOAL_FAILED, GOAL_PAUSED,
    new_state, load_state, save_state, record, note, set_state, note_step_tokens,
    # [2026-10-20 收敛] selfdrive 段的唯一读取口径（见 state.py 末尾）。
    # 注意：`selfdrive_armed` 在本模块里**有自己的公开同名函数**（零参、读盘探针），
    # 所以有参版本必须用别名导入 —— 否则会被下面的 def 覆盖（实测直接 TypeError：
    # "takes 0 positional arguments but 1 was given"，与 prompt.py 那次同名遮蔽同类）。
    selfdrive_of, selfdrive_round, selfdrive_max_rounds, selfdrive_next_step,
    selfdrive_armed as _sd_armed,
)
from .guard import InvalidTransitionError
from . import guard
from ..quiet import note as _qnote
from ..i18n import t as _t


class CircuitBreak(Exception):
    """熔断信号。"""


# ── 阶段一：目标理解 ─────────────────────────────────────
# [2026-10-09 新增] 用户要求「目标模式跟平常对话一样：先理解目标，再继续」。
# 原来 /goal 是冷启动直接拆解 + 立刻开跑：指代靠猜、没有验收标准、不等用户
# 确认。现在先在**同一段上下文**里理解目标（复述/现状/验收标准/不确定点/
# 假设），连同步骤清单交给用户过目，确认后再执行 —— 且执行时复用这份步骤，
# 不再重新拆解（批准过的计划不该被丢掉）。
UNDERSTAND_PROMPT = """先真正理解下面这个目标，再把它拆成可执行步骤。

用户目标：{goal}
{context_block}
要求：
1. 先补齐指代（"它 / 那个 / 上次 / 继续"这类必须落到具体对象），拿不准的写进
   unknowns，绝不许编造事实。
2. 只输出**一个 JSON 对象**，不要 markdown 围栏、不要任何解释文字：
{{
 "understanding": {{
   "goal": "一句话复述（补齐指代后的完整目标）",
   "status_quo": "当前现状 / 已知条件（来自上下文或常识，不编）",
   "acceptance": ["可验收的完成标准", "..."],
   "unknowns": ["还不确定、需要用户补充的点", "..."],
   "assumptions": ["我先按这个假设做", "..."]
 }},
 "steps": [
   {{"title": "短标题", "task": "交给执行者的完整指令",
     "role": "general|researcher|coder|critic|summarizer", "depends_on": [],
      "acceptance_criteria": ["可判定真假的验收标准"],
      "outputs": ["这一步会产出的文件路径"]}}
 ]
}}
3. 每条验收标准都要**可判定真假**（例如「文件 x.txt 已创建」「命令返回码为 0」），
   不要写「做得更好」这种没法判的 —— 严格取证时"目标到底达没达成"靠它核对。
   outputs 只写这一步真的会落盘的文件（相对路径）；写了的会被**逐个到盘上核对**，
   声称建好了但文件不在，这一步不算完成。不落盘就别写这个字段。
4. steps 的**数量由你自己定**：这个目标需要多少步就多少步 —— 一步能干完就一步，
   需要拆细就拆细。判断标准只有两条：每一步都能独立验证、合起来能覆盖目标。
   不要为了凑数硬拆，也不要为了省事把几件事糊进一步。
   depends_on 用序号（从 0 开始）。起步不必求全：推进中不够会自动重新安排。
5. 不要把"检查一下""再确认一遍"这类空泛步骤写进去。
"""


def _fmt_safe(value) -> str:
    """给 `str.format()` 用的**安全插值**：把值里的花括号转义掉。

    [2026-10-13 修·真 bug] `UNDERSTAND_PROMPT` / `SELFDRIVE_NEXT_PROMPT` 都是
    `模板.format(goal=...)` 形态的**大模板**（含大量字面花括号）。用户的目标里只要
    出现一对 `{}`（写代码、写 JSON、写 f-string 时太常见），`.format()` 就会把它当
    占位符解析 → 轻则 `KeyError`，重则 `ValueError: unexpected '{' in field name`，
    整个 `/goal` 第一条命就崩。
    这里只转义**插进去的值**，模板自身的花括号不受影响。
    """
    return str(value if value is not None else "").replace("{", "{{").replace("}", "}}")


def _extract_json_obj(text):
    """从模型输出里抠出第一个 JSON 对象。抠不到返回 None。"""
    if not text:
        return None
    s = re.sub(r"```(?:json)?\s*", "", str(text)).replace("```", "")
    start = s.find("{")
    while start != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(s)):
            ch = s[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(s[start:i + 1])
                        if isinstance(obj, dict) and obj:
                            return obj
                    except Exception:
                        break
        start = s.find("{", start + 1)
    return None


def understand(goal_text: str, context: str = "", runner=None) -> dict:
    """阶段一：理解目标 + 产出步骤清单（不执行、不落盘）。

    返回 {"ok":bool, "understanding":{...}, "steps":[...], "raw":"...",
          "reason":"..."}。任何失败都返回 ok=False，由调用方决定退回哪条路。
    """
    ctx = str(context or "").strip()
    context_block = ("\n背景（来自最近对话，可用来补齐指代）：\n" + ctx[:2000] + "\n"
                     if ctx else "\n")
    task = UNDERSTAND_PROMPT.format(goal=_fmt_safe(str(goal_text or "").strip()),
                                    context_block=_fmt_safe(context_block))
    raw = ""
    try:
        if runner is not None:
            out = runner({"id": "understand", "role": "planner", "task": task})
            raw = out[1] if isinstance(out, tuple) and len(out) == 2 else out
        else:
            from ..agents.orchestrator import run_one
            _tid, raw = run_one({"id": "understand", "role": "planner",
                                 "task": task})
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "reason": "%s: %s" % (type(e).__name__, e),
                "understanding": {}, "steps": [], "raw": ""}

    obj = _extract_json_obj(raw)
    if not isinstance(obj, dict):
        return {"ok": False, "reason": "理解阶段返回不可解析（不是 JSON 对象）",
                "understanding": {}, "steps": [], "raw": str(raw)[:1000]}
    und = obj.get("understanding")
    steps = obj.get("steps")
    if not isinstance(und, dict):
        und = {}
    if not isinstance(steps, list):
        steps = []
    return {"ok": True, "understanding": und, "steps": steps,
            "raw": str(raw)[:2000], "reason": ""}


def render_understanding(u: dict) -> str:
    """把理解结果渲染成人看的样子（给确认用）。纯文本，不带颜色。"""
    if not isinstance(u, dict) or not u.get("ok"):
        return "[目标理解失败] " + str((u or {}).get("reason") or "")
    und = u.get("understanding") or {}
    lines = []

    def _one(key, label):
        v = und.get(key)
        if isinstance(v, str) and v.strip():
            lines.append("【%s】%s" % (label, v.strip()))
        elif isinstance(v, list) and v:
            lines.append("【%s】" % label)
            for i, x in enumerate(v, 1):
                lines.append("  %d. %s" % (i, str(x).strip()))

    _one("goal", "目标（复述）")
    _one("status_quo", "现状")
    _one("acceptance", "验收标准")
    _one("unknowns", "不确定 · 需要你补充")
    _one("assumptions", "先按这些假设做")
    steps = u.get("steps") or []
    if steps:
        lines.append("【执行步骤】共 %d 步" % len(steps))
        for i, s in enumerate(steps, 1):
            if not isinstance(s, dict):
                continue
            dep = s.get("depends_on") or []
            lines.append("  %d. %s%s" % (
                i, str(s.get("title") or "步骤%d" % i)[:60],
                ("（依赖 %s）" % ",".join(str(d + 1) for d in dep
                                         if isinstance(d, int))) if dep else ""))
    else:
        lines.append("【执行步骤】（未产出步骤，批准后将退化为单步执行）")
    return "\n".join(lines)


def _step_tokens(step) -> int:
    """这一步消耗的 token：优先用**真实用量**，拿不到才退回文本估算。

    [2026-10-09 新增·计量] autopilot 会把 orchestrator 从厂商响应里读到的
    真实 usage 累加进 step["tokens"]；原来这里只按"结果文本长度/1.5"估算，
    导致 500k 的 token 熔断在真机上永不触发（实测 4 个步骤事件只累计 316）。
    """
    try:
        t = int((step or {}).get("tokens") or 0)
    except Exception:
        t = 0
    return t or guard.estimate_tokens((step or {}).get("result", ""))


def _evidence_gate(res: dict):
    """强制取证闸（opt-in，默认关）。

    [2026-10-13 新增] 完成只认证据：开启 GOAL_EVIDENCE_STRICT 后，
    自报"达成"但拿不出可核对证据的，一律降级为 PAUSED（可 resume 补证据）。

    返回 None 表示"这次不用闸"：
      · 未开启严格模式；
      · res 里**根本没提供** evidences 字段（无从核查，不误伤）。
    只要提供了 evidences，就按严格模式核查。
    """
    try:
        from . import evidence as _ev
    except Exception:
        return None
    if not _ev.strict_enabled():
        return None
    if "evidences" not in res:
        return None
    try:
        verdict = _ev.verify_steps(res.get("steps") or [], res.get("evidences") or [])
        return verdict.to_dict()
    except Exception:
        return None


def _evidence_strict() -> bool:
    """强制取证是否开启（读 config，查不到一律按"关"）。"""
    try:
        from . import evidence as _ev
        return bool(_ev.strict_enabled())
    except Exception:
        return False


def _collect_evidences(res: dict):
    """按"步骤声明的产出物"到盘上取证，返回证据列表；无从取证返回 None。

    [2026-10-13 融合·底层修复] 原来证据闸只认 `res["evidences"]`，而生产链路
    （agents/autopilot.run）从来不产出这个字段 —— 全仓只有测试构造过它，也就是说
    "完成只认证据"是**永不生效的死代码**。现在由引擎自己取证：

      · 步骤声明了 outputs -> 逐个查盘：在 = file 证据（带 sha256 指纹）；
        不在 = ok=False 的证据（"模型说建好了、盘上根本没有"正是要拦的现场）；
      · 一个 outputs 都没声明 -> 返回 None，闸门保持"无从核查不误伤"。

    取证只看**盘上的事实**，不看模型的自述："我创建了 a.txt"不算证据。
    """
    try:
        from . import evidence as _ev
    except Exception:
        return None
    pairs = []
    for s in (res.get("steps") or []):
        if not isinstance(s, dict):
            continue
        for rel in (s.get("outputs") or []):
            rel = str(rel or "").strip()
            if rel:
                pairs.append(rel)
    if not pairs:
        return None
    # [2026-10-13 修·评审发现 B3] 取证的路径基准必须与沙盒统一：
    #   · 配了 GOAL_SANDBOX_ROOT 就以它为根 —— 否则产出物写在沙盒里、证据却去
    #     进程 cwd 找，两个开关同开时会**必然假 PAUSED**；
    #   · 并且每个声明路径先过沙盒校验：越界的不取证，改记一条 ok=False 的证据
    #     （取证通道不能成为绕过沙盒的任意文件读取口）。
    #   未配沙盒时保持旧行为（进程 cwd）。
    #   解析与"在不在盘上"的判断统一走 _resolve_claimed / _claim_exists ——
    #   与自续的完成核查同源（两处口径不一致就是必然误判）。
    root, sb = _disk_root_and_sandbox()
    evs = []
    for rel in pairs:
        try:
            if sb is not None:
                try:
                    sb.check_path(rel)
                except Exception:                               # noqa: BLE001
                    evs.append(_ev.Evidence(kind=_ev.KIND_FILE, target=rel, payload="",
                                            ok=False, meta={"denied": True}))
                    continue
            p = _resolve_claimed(rel, sb, root)
            if os.path.isfile(p):
                if os.path.getsize(p) <= 1_000_000:
                    with open(p, encoding="utf-8", errors="replace") as f:
                        evs.append(_ev.file_evidence(rel, f.read()))
                else:
                    # 太大就不读进来：文件存在本身仍是客观证据
                    evs.append(_ev.file_evidence(rel, ""))
            else:
                evs.append(_ev.Evidence(kind=_ev.KIND_FILE, target=rel, payload="",
                                        ok=False, meta={"missing": True}))
        except Exception as _e:                                 # noqa: BLE001
            _qnote(_e, "goal_mode/engine.py:_collect_evidences")
    return evs


def _resolve_claimed(rel, sb=None, root=None):
    """把一个"声称的产出物路径"落到**绝对路径**：绝对路径原样，相对路径按沙盒根
    （配了 GOAL_SANDBOX_ROOT）或进程 cwd 解析。

    口径与 `_collect_evidences` 完全一致 —— 两处必须同源，否则会出现
    "证据在沙盒里、核查去 cwd 找"这种必然误判（评审 B3 的同一类问题）。
    """
    p = os.path.expanduser(str(rel or "").strip())
    if not p:
        return ""
    if not os.path.isabs(p):
        p = os.path.join(str(root) if root is not None else os.getcwd(), p)
    return p


def _disk_root_and_sandbox():
    """返回 (root, sandbox)；任何异常都退回 (None, None) = 走进程 cwd 的老口径。"""
    try:
        from . import sandbox as _sb
        return _sb.sandbox_root(), _sb.open_sandbox()
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "goal_mode/engine.py:_disk_root_and_sandbox")
        return None, None


def _claim_exists(rel, sb=None, root=None):
    """一条声称的产出物是否真的在盘上（越界路径一律判"不在"，不给读取口）。"""
    if sb is not None:
        try:
            sb.check_path(rel)
        except Exception:                                       # noqa: BLE001
            return False
    try:
        return os.path.isfile(_resolve_claimed(rel, sb, root))
    except Exception:                                           # noqa: BLE001
        return False


def _verify_selfdrive_claim(st) -> tuple:
    """核查"模型宣告达成"的盘上依据。返回 (verified, missing)。

    [2026-10-13 补·真机实测] 自续这条路原来**零验证**：模型调用 `goal_done`
    就算达成，正文里说什么都算数。现在按它自己列的产出物到盘上逐个核对。

    [2026-10-13 修·审计发现] 但"一个产出物都不声称"原来直接放行 ——
    `GOAL_EVIDENCE_STRICT=True`（完成只认证据）时，模型只要**不填 outputs**
    就能让这个闸门形同不存在，"完成只认证据"可被一句话绕过。
    现在严格模式下：没声称产出物就**第一次驳回并索要证据**（`verify_gap` 提示
    它把落盘路径写进来），第二次仍不提供 -> 记 `evidence_blocked` 并判不通过
    （由调用方落 PAUSED，可 `/goal resume`），不再静默放行。
    默认（严格关）保持原口径：无从核查不误伤。
    """
    sd = _selfdrive_of(st)
    claimed = []
    for x in (sd.get("done_outputs") or []):
        x = str(x or "").strip()
        if x and x not in claimed:
            claimed.append(x)
    if not claimed:
        try:
            _strict = _evidence_strict()
        except Exception:                                       # noqa: BLE001
            _strict = False
        if not _strict:
            return (), ()
        if not sd.get("evidence_asked"):
            sd["evidence_asked"] = True
            st["selfdrive"] = sd
            return (), (("（未提供产出物）严格取证已开启：请把这次达成的产出物路径"
                         "写进 goal_done(outputs=…)，或说明为什么确实没有产出物"),)
        sd["evidence_blocked"] = True
        st["selfdrive"] = sd
        return (), ("（未提供产出物）严格取证下无法核对，判定为证据不足",)
    root, sb = _disk_root_and_sandbox()
    verified, missing = [], []
    for rel in claimed:
        (verified if _claim_exists(rel, sb, root) else missing).append(rel)
    return tuple(verified), tuple(missing)


def _put_state(st: dict, state: str, reason: str = "") -> dict:
    """落运行态：**收尾路径**不许因为状态表把用户跑了半小时的目标炸掉。

    [2026-10-13 新增] `state.set_state` 现在按转移表校验（非法转移抛
    InvalidTransitionError）。层里严格是为了让编程错误尽早暴露；但引擎的收尾 /
    中断 / 事件路径还要对用户负责 —— 真出现坏转移时，这里记一笔（history + note
    日志）再强制落盘，让结果照样能显示、能 resume。
    """
    try:
        return set_state(st, state, reason)
    except InvalidTransitionError as e:
        try:
            note(st, "bad_transition", str(e)[:200])
        except Exception as _e2:                                # noqa: BLE001
            _qnote(_e2, "goal_mode/engine.py:_put_state")
        _qnote(e, "goal_mode/engine.py:_put_state")
        # [2026-10-13 修·评审发现] 坏转移**不许静默**：原来只有 history + 日志文件，
        # 终端与 /goal status 都看不到（状态机被 force 绕过 = 真缺陷被抹平）。
        # 现在原样上屏 + 写进目标日志，让下一次交接和用户都能看见。
        try:
            _push("状态机告警：%s" % str(e)[:160])
        except Exception as _e3:                                # noqa: BLE001
            _qnote(_e3, "goal_mode/engine.py:_put_state:push")
        try:
            _gid = str(st.get("goal_id") or "")
            if _gid:
                from ..agents import autopilot as _ap
                _g = _ap.load(_gid)
                if _g:
                    _g.setdefault("log", []).append("状态机告警：%s" % str(e)[:200])
                    _ap.save(_g)
        except Exception as _e4:                                # noqa: BLE001
            _qnote(_e4, "goal_mode/engine.py:_put_state:log")
        return set_state(st, state, reason, force=True)


def _note_evidence_gap(gid: str, res: dict, verdict: dict) -> None:
    """证据不足时，把"缺什么"写进目标日志（/goal status 与下次 resume 都看得见）。

    [2026-10-13 新增·融合] 用的是 evidence.build_retry_hint —— 它本来就写好了
    "缺什么、下一轮该补什么"，但从来没人调用（又一个"有实现没链路"）。让 PAUSED
    变成可执行的下一步，而不是只留一句"证据不足"。
    """
    try:
        from . import evidence as _ev
        from ..agents import autopilot as _ap
        g = _ap.load(gid)
        if not g:
            return
        criteria = []
        for s in (res.get("steps") or []):
            if isinstance(s, dict):
                criteria.extend(str(x) for x in (s.get("acceptance_criteria") or []))
        hint = _ev.build_retry_hint(criteria, _ev.Verdict(
            passed=False,
            missing=list(verdict.get("missing") or []),
            matched=list(verdict.get("matched") or []),
            reason=str(verdict.get("reason") or "")))
        g.setdefault("log", []).append(hint)
        # [2026-10-13 修·审计发现] `ap.save` 是"尽力而为"：它内部会吞掉写盘失败
        # （见 agents/autopilot.save 的兜底），所以这里**不能假定日志已落盘**。
        # 原来写完就返回，日志真掉不下时现场一点痕迹都没有 —— 而"缺什么证据"
        # 这条提示正是用户 resume 时唯一的抓手。现在失败记一条 quiet 审计。
        try:
            _ap.save(g)
        except Exception as _e_save:                            # noqa: BLE001
            _qnote(_e_save, "goal_mode/engine.py:_note_evidence_gap:save")
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "goal_mode/engine.py:_note_evidence_gap")


def _slim_result(res: dict) -> dict:
    """结果出引擎前瘦身：步骤只留摘要、证据正文不出门。

    [2026-10-13 修·评审发现 B1] res 会被原样带进服务端任务快照
    （`server/routes_mode.py` 存 `_JOBS` → `_persist()` 整份 `json.dump` 落盘 →
    查询接口整份回传、每次轮询都重传），而 steps 每步带 ≤4000 字结果、
    evidences 每条带 ≤1MB 文件正文 —— 步数上限 200 时可到数 MB。
    这两样正文**没有必要出引擎**：

      · steps 只保留定位用字段 + error 前 200 字（长结果仍留在 goals/<gid>.json）；
      · evidences 只保留条数（裁决已由 evidence_verdict 单独给出）。

    计数（done/total/failed/skipped/pending）原样保留：CLI 收尾行要用。
    """
    steps = res.get("steps")
    if isinstance(steps, list):
        slim = []
        for s in steps:
            if not isinstance(s, dict):
                continue
            keep = {}
            for k in ("idx", "title", "status", "attempts", "tokens",
                      "llm_calls", "usage_source", "verified"):
                if k in s:
                    keep[k] = s[k]
            keep["error"] = str(s.get("error") or "")[:200]
            slim.append(keep)
        res["steps"] = slim
    if "evidences" in res:
        try:
            res["evidences_count"] = len(res.get("evidences") or [])
        except Exception:                                       # noqa: BLE001
            res["evidences_count"] = 0
        res.pop("evidences", None)
    return res


def _settle(res: dict, gid: str, prefix: str = "") -> dict:
    """按 autopilot 的结果落终态，并把 state / reason / ok 带回给调用方。

    [2026-10-09 修] 三种收尾要分开，原来只有「达成 / 失败」两种：
      · 达成                     -> GOAL_COMPLETED
      · 还有能跑但没跑完的步骤   -> GOAL_PAUSED（预算用尽/中断，可 /goal resume 续跑）
      · 真没成（有失败步）       -> GOAL_FAILED
    把「还剩 5 步 pending」也记成 GOAL_FAILED，用户既看不到卡在哪，也不知道
    还能续跑，与 guard「触顶即 PAUSED」的语义也对不上。

    reason 必须带出去：调用方拿不到就只能走兜底文案，GOAL_FAILED 会被
    显示成「达成」（2026-10-09 实测到的显示错乱）。
    """
    cur = load_state()
    # [2026-10-11 新增] 换路被拒 / 单步预算闸硬停 -> 直接 PAUSED（不许继续烧）。
    # 这两类结果必须优先于「达成/失败」判断，否则会被记成 GOAL_FAILED，
    # 用户看不到"是预算闸拦下的、还能 resume"。
    _pause = str(res.get("pause_reason") or "")
    _failed = int(res.get("failed") or 0)
    _status = str(res.get("status") or "")
    # [2026-10-13 新增·融合] 证据要么由调用方给出，要么由引擎按"步骤声明的产出物"
    # 自己到盘上取；两样都没有就**不挂 evidences 键**（闸门保持不误伤）。
    # 只在强制取证开着时才去读盘 —— 默认关时零文件 IO，行为与改动前一致。
    if "evidences" not in res and _evidence_strict():
        _evs = _collect_evidences(res)
        if _evs is not None:
            res["evidences"] = _evs
    # [2026-10-09 修·P0] 曾经这里是 `if res.get("ok"):` —— 而 autopilot 对
    # 「done>0 且有 failed」返回 status="partial" 且 ok=True（autopilot.py 的
    # `"ok": status in ("done","partial")`），于是 **3 步里 1 成 2 败也会输出
    # GOAL_COMPLETED「目标达成」**。这与 autopilot 自己"不做假成功"、本函数
    # 文档"三种收尾要分开"直接矛盾，实测复现：done=1 failed=2 →
    # STATE=GOAL_COMPLETED REASON=目标达成。
    # 达成必须同时满足：ok 且没有失败步、且不是 partial、且**真的跑过步骤**。
    _total = int(res.get("total") or 0)
    if _total <= 0:
        # [2026-10-15 修·实跑发现] 调用方没给 `total` 时，用 **steps 兜底**。
        # 原来只看 `res["total"]`：调用方（自续收尾、直接调 _settle 的单测/工具）
        # 只要没填 total，`_no_work` 就为真 —— 明明跑了步骤，却落一句
        # 「这一步可执行的工作都没有」并置 PAUSED，把**真达成降级成暂停**，
        # 顺带跳过证据闸（T10 两项、T14 两项都是这个现场）。
        _total = len(res.get("steps") or [])
    _no_work = bool(_total <= 0 and not res.get("done"))
    if _pause:
        _put_state(cur, GOAL_PAUSED, prefix + _pause)
        res["status"] = "paused"
    elif _no_work and res.get("ok") and not _failed:
        # 没步骤 = 没活可干，不是"干完了"。如实说清，并留痕（/goal status 看得到）。
        _r = prefix + "这一步可执行的工作都没有（目标里没有步骤清单，什么都没跑）"
        note(cur, "empty_goal_run", _r[:200])
        _put_state(cur, GOAL_PAUSED, _r)
        res["status"] = "paused"
        res["ok"] = False
    elif res.get("ok") and not _failed and _status != "partial":
        # [2026-10-13 新增·opt-in] 完成只认证据：开了强制取证时，
        # 拿不出可核对证据的"达成"降级为 PAUSED（可 resume 补证据）。
        _verdict = _evidence_gate(res)
        if _verdict is not None and not _verdict.get("passed"):
            _put_state(cur, GOAL_PAUSED,
                      prefix + "证据不足：" + str(_verdict.get("reason") or ""))
            res["status"] = "paused"
            res["evidence_verdict"] = _verdict
            _note_evidence_gap(gid, res, _verdict)
        else:
            _put_state(cur, GOAL_COMPLETED, prefix + "目标达成")
    elif _status == "running" or int(res.get("pending") or 0) > 0:
        _put_state(cur, GOAL_PAUSED,
                  "%s还有 %s 步没跑完，可用 /goal resume 续跑"
                  % (prefix, res.get("pending") or 0))
        res["status"] = "paused"
    else:
        _put_state(cur, GOAL_FAILED,
                  "%s未达成（失败 %s 步，跳过 %s 步；已用 %s 轮重规划，"
                  "可 /goal resume 再试）"
                  % (prefix, _failed, res.get("skipped") or 0,
                     res.get("replan_rounds") or 0))
    save_state(cur)
    res["state"] = cur["state"]
    res["goal_id"] = gid
    res["reason"] = cur.get("reason", "")
    res["ok"] = bool(res.get("ok"))
    # [2026-10-13 修·评审发现 B1] 出引擎前瘦身：步骤只留摘要、证据正文不出门
    return _slim_result(res)


def _push(text):
    try:
        from .. import activity
        activity.push("subagent", str(text))
    except Exception as _e:
        _qnote(_e, "goal_mode/engine.py:241")


# ── [2026-10-11 新增] run 账本 + 单步闸 + 换路策略的装配 ──────────────
def _start_run(gid: str, goal_text: str, steps, resumed: bool = False) -> str:
    """开一次 run：写 manifest + run_start（幂等）。返回 run_id，失败返回 ""。"""
    try:
        from . import ledger as _led
        from . import policy as _policy
        lim = guard.limits()
        pol = _policy.limits()
        rid = _led.new_run_id()
        _led.start_run(gid, goal_text, steps, limits=lim,
                       policy={"step_token_budget": pol["step_token_budget"],
                               "retry_token_budget": pol["retry_token_budget"],
                               "reroute_min_tokens": pol["reroute_min_tokens"]},
                       run_id=rid, resumed=resumed)
        return rid
    except Exception:
        return ""


def _make_run_handlers(gid: str, run_id: str, on_event=None):
    """返回 (on_event 处理器, attempt 账本回调, 换路策略, run 收口)。

    [2026-10-11] 三条路径（run / resume）共用同一套装配，避免"修了一条漏一条"。
    处理器里**先判单步闸、再判全局熔断** —— 顺序是硬要求：单步闸必须先触发。
    """
    from . import ledger as _led
    from . import policy as _policy

    def _ev(kind, step):
        step = step if isinstance(step, dict) else {}
        cur = load_state()
        tok = _step_tokens(step)
        # 高水位记账：全局只加增量，避免同一累计值被事件重复累加
        note_step_tokens(cur, step, tok, step.get("usage_source") or "",
                         step.get("attempts") or 0)
        if kind == "step_failed":
            cur["consec_fails"] = int(cur.get("consec_fails") or 0) + 1
        elif kind == "step_done":
            cur["consec_fails"] = 0
        _put_state(cur, GOAL_VERIFYING if kind == "step_start" else GOAL_IN_PROGRESS)
        save_state(cur)
        for _w in (guard.warn_step(cur), guard.warn(cur)):
            if _w:
                _push(_w)
        # ① 单步闸（这一步所有模型调用/工具轮次/重试的累计）
        why = guard.check_step(cur, tok)
        _gate = "step" if why else ""
        # autopilot 在"调用前"就拦下的情况：这一步还没花到 125k，但按预估再发一次
        # 就会超 —— 也算单步闸，理由要用它给出的那条（否则会被显示成"还有步骤没跑完"）。
        if not why and kind == "step_gate":
            why = str(step.get("error") or "单步预算闸触发（调用前拦截）")
            _gate = "step"
        # ② 全局熔断（只有单步闸没拦下时才轮到它）
        if not why:
            why = guard.check(cur)
            if why:
                _gate = "global"
        if why:
            if run_id and _gate:
                try:
                    _led.record_decision(run_id, {
                        "kind": "gate", "gate": _gate, "reason": why,
                        "step_id": step.get("idx"), "step_title": step.get("title"),
                        "step_tokens": tok,
                        "usage_source": step.get("usage_source") or "unknown",
                        "goal_tokens": int(cur.get("tokens") or 0)})
                except Exception as _e:
                    _qnote(_e, "goal_mode/engine.py:311")
            raise CircuitBreak(why)
        if on_event:
            on_event(kind, step)

    def _att(rec):
        if run_id:
            try:
                _led.record_step(run_id, rec)
            except Exception as _e:
                _qnote(_e, "goal_mode/engine.py:321")

    def _reroute(failed_step, old_steps, new_steps):
        cur = load_state()
        lim = guard.limits()
        pol = _policy.limits()
        remaining = max(0, int(lim["max_tokens"]) - int(cur.get("tokens") or 0))
        est = _policy.estimate_plan(new_steps)
        ok1, why1 = _policy.can_reroute(remaining, est, pol["reroute_min_tokens"])
        ok2, why2 = _policy.scope_ok(old_steps, new_steps, failed_step)
        ok = bool(ok1 and ok2)
        why = why1 or why2
        rec = _policy.reroute_record(failed_step, old_steps, new_steps,
                                     remaining, est, ok, why)
        if run_id:
            try:
                _led.record_decision(run_id, rec)
            except Exception as _e:
                _qnote(_e, "goal_mode/engine.py:339")
        try:                       # 目标日志也留一份，人在 /goal status 里看得见
            from ..agents import autopilot as _ap
            g = _ap.load(gid)
            g.setdefault("log", []).append(
                "换路决策：%s%s｜旧目标：%s｜新目标：%s｜预算余量：%d token"
                % ("接受" if ok else "拒绝", ("（%s）" % why) if why else "",
                   rec["old_goal"], "；".join(rec["new_goal"]) or "（空）", remaining))
            _ap.save(g)
        except Exception as _e:
            _qnote(_e, "goal_mode/engine.py:349")
        return {"ok": ok, "reason": why}

    def _end(res):
        """写 run_end（幂等）。带上结算与"能否声称预算闸已验证"。"""
        if not run_id:
            return
        try:
            cur = load_state()
            _led.end_run(
                run_id,
                state=str((res or {}).get("state") or cur.get("state") or ""),
                reason=str((res or {}).get("reason") or cur.get("reason") or ""),
                totals={"tokens": int(cur.get("tokens") or 0),
                        "steps_executed": int(cur.get("steps_executed") or 0),
                        "consec_fails": int(cur.get("consec_fails") or 0),
                        "step_tokens": cur.get("step_tokens") or {},
                        "verified_budget_claim": _led.verified_budget_claim(run_id)})
        except Exception as _e:
            _qnote(_e, "goal_mode/engine.py:368")

    return _ev, _att, _reroute, _end


def mark_interrupted(reason: str = "用户中断（Ctrl+C）", goal_id: str = "") -> dict:
    """把当前目标落成 PAUSED，返回一个可直接渲染的结果体。

    [2026-10-09 新增] 中断原来只有 CLI 打一句「已中断」：goal_state 停在
    GOAL_IN_PROGRESS/GOAL_VERIFYING，用户既不知道跑到哪了、也不知道还能
    续跑（更不知道中断那一步会被永久跳过）。现在中断也要落终态 + 给出
    进度与续跑提示。

    [2026-10-09 补·只动自己的] goal_id 给了就只处理这个目标：状态里的
    goal_id 与它不一致时**不写盘**，避免"另一个进程/另一个目标的状态被我
    标成已暂停"（架构评审的 P0-3 那条）。不传 goal_id 时保持旧语义（当前槽）。

    取不到目标（没跑过任何 /goal）时返回一个空的 paused 体，不写盘。
    """
    st = load_state(goal_id) if goal_id else load_state()
    gid = st.get("goal_id", "")
    if goal_id and not gid:
        # 明确要求中断某个目标，但盘上没有它的记录 —— 如实说明，什么都不改
        return {"ok": False, "status": "paused", "state": GOAL_PAUSED,
                "reason": "%s（没有 %s 的运行态记录，未改动任何状态）"
                          % (reason, goal_id),
                "goal_id": goal_id, "done": 0, "total": 0}
    if not gid:
        return {"ok": False, "status": "paused", "state": GOAL_PAUSED,
                "reason": reason, "goal_id": "", "done": 0, "total": 0}
    if goal_id and str(gid) != str(goal_id):
        # 明确要求中断 A，而记录里是 B —— 宁可不写，也不误标
        return {"ok": False, "status": "paused", "state": GOAL_PAUSED,
                "reason": "%s（状态里的目标是 %s，不是 %s，未改动）"
                          % (reason, gid, goal_id),
                "goal_id": gid, "done": 0, "total": 0}
    _put_state(st, GOAL_PAUSED, reason)
    # 操作的若不是"当前槽"里那个目标，就只更新它自己的记录，别把当前槽改掉
    _cur_gid = str((load_state() or {}).get("goal_id") or "")
    # [2026-10-13 修·审计发现] 这里原来**不兜异常**：`save_state` 的主写（当前槽）
    # 是故意 fail-fast 的（写不进就抛），于是 `/goal stop` 或 Ctrl+C 在盘写不进去时
    # 会直接抛出去 —— **停止标记没落盘，而目标循环还在跑**：用户按了 stop，看到的是
    # 一句报错，然后它继续自己跑。这是"用户唯一的刹车失灵"，必须如实告知而不是抛。
    _state_persisted = True
    try:
        save_state(st, mirror=(goal_id == "" or _cur_gid == str(gid)))
    except Exception as _e_save:                                 # noqa: BLE001
        _state_persisted = False
        _qnote(_e_save, "goal_mode/engine.py:mark_interrupted:save")
        try:
            _push("停止标记**没能落盘**：%s" % str(_e_save)[:120])
        except Exception:                                        # noqa: BLE001
            pass
    # [2026-10-11 新增] 中断也要把这次 run 收口（run_end 缺了账本就核对不了）。
    try:
        _rid = str(st.get("run_id") or "")
        if _rid:
            from . import ledger as _led
            _led.end_run(_rid, state=GOAL_PAUSED, reason=reason,
                         totals={"tokens": int(st.get("tokens") or 0),
                                 "steps_executed": int(st.get("steps_executed") or 0),
                                 "verified_budget_claim": _led.verified_budget_claim(_rid)})
    except Exception as _e:
        _qnote(_e, "goal_mode/engine.py:418")
    done = total = 0
    try:
        from ..agents import autopilot as _ap
        g = _ap.load(gid) or {}
        steps = g.get("steps", [])
        total = len(steps)
        done = sum(1 for s in steps if s.get("status") == "done")
    except Exception as _e:
        _qnote(_e, "goal_mode/engine.py:427")
    return {"ok": False, "status": "paused", "state": GOAL_PAUSED,
            "goal_id": gid, "done": done, "total": total,
            # [2026-10-13] 落盘失败时**不能**只报"已暂停" —— 那会让用户以为
            # 刹车生效了。如实说明"内存里已暂停、盘上没写下去"，并给出补救动作。
            "reason": reason if _state_persisted else (
                "%s（⚠️ 但**这次暂停没能落盘**：盘上状态可能仍显示在跑。"
                "先确认数据目录可写/有空间，再执行一次 /goal stop 或 Ctrl+C；"
                "若目标循环仍在跑，它读不到这个标记，需要重启客户端来强停）" % reason)}


def run_goal(goal_text: str, runner=None, on_event=None, context: str = "",
             steps=None, planner=None, verify: bool = True, verifier=None,
             replanner=None, understanding=None, **kw) -> dict:
    """跑一个目标，直到完成或熔断。runner 可注入（测试用）。

    [2026-10-13 补·真机实测发现] understanding：目标理解阶段的产出
    （复述/现状/**验收标准**/不确定项/假设）。CLI 以前拿到它只打印、不进引擎，
    于是模型刚写下的验收标准在后续所有步骤里彻底消失（评测型任务全靠它）。
    现在落盘到目标记录 + 目标日志，`/goal status` 查得到。

    [2026-10-09 补] context：目标理解阶段可带上的背景（最近的对话要点等）。
    ap.plan(goal_text, context=...) 本来就支持，但 run_goal 一直没往下传 ——
    于是目标模式是"拿着半句话冷启动"，跟平常对话（有上下文）完全两个样。
    现在显式接收并透传。

    [2026-10-09 补] steps：用户在"目标理解"阶段已经确认过的步骤清单。
    给了就直接执行，不再问一遍模型重新拆解 —— 批准过的计划不该被丢掉重来。
    planner：可注入的规划者（测试用）。

    另外规划阶段也会发事件（plan_start / planned），调用方才能显示
    "正在理解目标…"，不用干等到第一步开始。
    """
    from ..agents import autopilot as ap

    # [2026-10-09 新增·成本闸] 启动前做一次预算硬检查：超过 daily_usd 直接不启动，
    # 没设上限则把提示带回给调用方（CLI 会打出来）。理由见 cost.budget_guard。
    try:
        from ..cost import budget_guard
        _bok, _bmsg = budget_guard("目标模式")
        if not _bok:
            return {"ok": False, "status": "error", "state": GOAL_FAILED,
                    "reason": _bmsg, "budget_blocked": True}
    except Exception:
        _bmsg = ""

    # [2026-10-09 新增·单写者] 跨进程互斥：CLI 的 /goal 与服务端的 /v1/mode/goal
    # 会同时改同一份 goal_state（全局单槽），并发就是熔断计数与进度互相覆盖。
    # 被占用时如实拒绝，不干等、不静默覆盖。
    try:
        from ..agents import engine_lock as _lock
        _ok_lock, _lock_info = _lock.acquire("目标模式")
        if not _ok_lock:
            return {"ok": False, "status": "error", "state": GOAL_PAUSED,
                    "reason": _lock.busy_message("目标模式", _lock_info),
                    "engine_busy": True}
        _token = _lock_info.get("token", "")
    except Exception:
        _lock, _token = None, ""

    # [2026-11-09 新增·可观测] 开跑前把「当前模型有无单价 / 美元闸是否真生效」
    # 推给用户：模型不在单价表内时金额恒 $0，日预算这道闸拦不住它，不能让人
    # 以为"设了预算就安全"。事件流与返回体各留一份，文案全部走 i18n。
    _notice = _budget_notice(on_event)
    try:
        _res = _run_goal_impl(goal_text, runner=runner, on_event=on_event,
                              context=context, steps=steps, planner=planner,
                              verify=verify, verifier=verifier,
                              replanner=replanner, understanding=understanding)
        if isinstance(_res, dict):
            if _bmsg and not _notice:
                _res.setdefault("notice", _bmsg)
            if _notice:
                _res.setdefault("budget_notice", _notice.get("text") or "")
                _res.setdefault("usd_gate_active",
                                bool(_notice.get("usd_gate_active")))
                _res.setdefault("daily_limit", _notice.get("daily_limit"))
        return _res
    finally:
        try:
            if _lock is not None and _token:
                _lock.release(_token)
        except Exception as _e:
            _qnote(_e, "goal_mode/engine.py:489")


def _run_goal_impl(goal_text, runner=None, on_event=None, context="",
                   steps=None, planner=None, verify=True, verifier=None,
                   replanner=None, understanding=None):
    """run_goal 的执行体（不含预算闸与单写者锁，由 run_goal 负责）。"""
    from ..agents import autopilot as ap
    if steps is not None and planner is None:
        # 复用已确认步骤：喂回 ap.plan 只是借它同一套归一化/落盘，
        # 不会再多打一次模型。
        _payload = json.dumps(list(steps), ensure_ascii=False)
        planner = lambda g, c="": _payload                   # noqa: E731
    if on_event and planner is None:
        try:
            on_event("plan_start", {"idx": 0, "title": str(goal_text)[:28]})
        except Exception as _e:
            _qnote(_e, "goal_mode/engine.py:506")
    goal = ap.plan(goal_text, context=context, planner=planner)
    gid = goal.get("id", "")
    # [2026-10-13 补·真机实测发现] 把"目标理解"的产出落进目标记录 + 日志。
    # 以前它只活在 CLI 那一屏：模型自己写的验收标准 / 不确定项在后续步骤里彻底
    # 消失，`/goal status` 也查不到 —— 真机 `/goal 测评` 就是这么丢的（4 条验收
    # 标准 + 5 个待确认项，引擎一个都不知道，末了也没人拿它核对）。
    if isinstance(understanding, dict) and understanding:
        try:
            goal["understanding"] = dict(understanding)
            _und_log = []
            for _lab, _key in (("目标复述", "goal"), ("现状", "status_quo")):
                if str(understanding.get(_key) or "").strip():
                    _und_log.append("%s：%s" % (_lab, str(understanding[_key])[:160]))
            for _lab, _key in (("验收标准", "acceptance"), ("不确定项", "unknowns"),
                               ("假设", "assumptions")):
                _v = understanding.get(_key)
                if isinstance(_v, list) and _v:
                    _und_log.append("%s（%d）：%s" % (
                        _lab, len(_v),
                        "；".join(str(x)[:60] for x in _v[:5])))
            if _und_log:
                goal.setdefault("log", []).extend(_und_log)
            ap.save(goal)
        except Exception as _e_und:                             # noqa: BLE001
            _qnote(_e_und, "goal_mode/engine.py:_run_goal_impl:understanding")
    # [2026-10-11 新增] 开账：每次 run 唯一 run_id + manifest + run_start（幂等）
    run_id = _start_run(gid, goal_text, goal.get("steps", []))
    st = new_state(goal_text, gid)
    st["run_id"] = run_id
    record(st, "plan", goal_text[:120])
    save_state(st)
    _push("目标模式：已拆解「%s」，%d 步" % (goal_text[:20], len(goal.get("steps", []))))
    if on_event:
        try:
            on_event("planned", {"idx": 0, "title": str(goal_text)[:28],
                                 "total": len(goal.get("steps", [])),
                                 "goal_id": gid, "run_id": run_id})
        except Exception as _e:
            _qnote(_e, "goal_mode/engine.py:522")

    _ev, _att, _reroute, _end = _make_run_handlers(gid, run_id, on_event)
    from . import policy as _policy
    _pol = _policy.limits()
    # [v2 M5] 远程步骤注入（GOAL_REMOTE_STEPS=0 时原样返回，行为不变）
    runner = _maybe_remote_runner(runner, gid)

    try:
        res = ap.run(gid, runner=runner, verify=verify, verifier=verifier,
                     replanner=replanner, auto_replan=True,
                     on_event=_ev,
                     step_token_budget=_pol["step_token_budget"],
                     retry_token_budget=_pol["retry_token_budget"],
                     on_attempt=_att, reroute=_reroute)
    except CircuitBreak as e:
        cur = load_state()
        _put_state(cur, GOAL_PAUSED, str(e))
        cur["run_id"] = run_id
        save_state(cur)
        _push("目标模式已暂停：%s" % e)
        res = {"ok": False, "status": "paused", "state": GOAL_PAUSED,
               "reason": str(e), "goal_id": gid, "run_id": run_id}
        _end(res)
        return res

    # 预算提示（"未设日上限"）由 run_goal 包装层统一挂上，这里不掺和。
    res = _settle(res, gid)
    res["run_id"] = run_id
    _end(res)
    return res


def _remote_runner(inner, gid: str = ""):
    """[2026-10-17 新增·v2 M5 §5.5.3] 步骤执行器外包一层「能委就委」。

    只在 GOAL_REMOTE_STEPS>0 时挂（=0 时调用方根本不构造它，行为逐字节同 M4）。
    规则简单可预期：
      · 步骤带显式 `device` -> 派该对端（不在名册 -> 如实提示并回退本机）；
      · 步骤带 `tags`（要的能力本机 caps_tags 不覆盖）-> 路由找对端，找到才派；
      · 其余（没标 / 预算用尽 / 对端不可达 / 对端只收下没跑完）-> 本机跑。
    远端失败**回退本机**（不设 strict——目标模式的主目标是把目标推进完，
    一次委派失败不该把整个目标炸了；回退会如实写进步骤结果前缀）。
    验证永远由目标引擎在本机做：本包装只替执行、不碰 verify。
    """
    from .. import config as _cfg
    try:
        _left = {"n": max(0, int(getattr(_cfg, "GOAL_REMOTE_STEPS", 0) or 0))}
    except (TypeError, ValueError):
        _left = {"n": 0}

    def _local_tags():
        raw = str(getattr(_cfg, "AGENTS_LANG_CAPS_TAGS", "") or "")
        return {t.strip().lower() for t in raw.replace("，", ",").split(",") if t.strip()}

    def _wrap(spec):
        try:
            if not isinstance(spec, dict) or _left["n"] <= 0:
                return inner(spec)
            sid = str(spec.get("id") or "")
            if not sid.startswith("s"):
                return inner(spec)
            dev = str(spec.get("device") or "").strip()
            tags = [str(t).strip().lower() for t in (spec.get("tags") or [])
                    if str(t).strip()]
            from ..agents_lang import registry as _R
            peer = None
            if dev:
                peer = _R.get(dev)
                if peer is None:
                    _push("步骤 %s 指定的设备 %s 不在名册，回退本机执行" % (sid, dev))
            elif tags:
                need = [t for t in tags if t not in _local_tags()]
                if not need:
                    return inner(spec)
                try:
                    from ..agents_lang import caps as _Caps
                    rt = _Caps.route(need_tags=need, timeout=None)
                except Exception as _e:                          # noqa: BLE001
                    _qnote(_e, "goal_mode/engine:_remote_runner:route")
                    rt = {}
                top = next((it for it in (rt.get("ranked") or [])
                            if it.get("score") is not None
                            and "标签命中" in "；".join(it.get("reasons") or [])), None)
                if top:
                    peer = _R.get(str(top.get("name") or ""))
                if peer is None:
                    _push("步骤 %s 缺能力 %s，路由没找到对端，按本机继续"
                          % (sid, ",".join(need)))
                    return inner(spec)
            else:
                return inner(spec)
            try:
                if peer is None or _R.is_self(peer):
                    return inner(spec)
            except Exception:                                    # noqa: BLE001
                if peer is None:
                    return inner(spec)
            try:
                from ..agents_lang import transport as _T
                r = _T.delegate(peer, str(spec.get("task") or ""), timeout=180)
            except Exception as _e:                              # noqa: BLE001
                r = {"ok": False, "error": "%s: %s" % (type(_e).__name__, _e)}
            reply = (r.get("reply") or {}) if isinstance(r, dict) else {}
            extra = reply.get("extra") or {}
            if not r.get("ok") or extra.get("accepted"):
                why = (r.get("error") if not r.get("ok")
                       else "对端只收下没跑完（异步回执）")
                _push("步骤 %s 委派 %s 不成功（%s），回退本机执行"
                      % (sid, str((peer or {}).get("name")), why))
                return inner(spec)
            _left["n"] -= 1
            name = str(peer.get("name") or "?")
            _push("步骤 %s 由远端 %s 执行完（本地接着核验）" % (sid, name))
            use = extra.get("usage") if isinstance(extra.get("usage"), dict) else {}
            head = "［远端 %s 执行、本地核验；远端用量：%s］" % (
                name, use.get("total", "unknown"))
            return sid + "-r", head + "\n" + str(reply.get("text") or "")
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "goal_mode/engine:_remote_runner")
            return inner(spec)

    return _wrap


def _maybe_remote_runner(runner, gid: str = ""):
    """按 GOAL_REMOTE_STEPS 决定要不要包 go remote runner；=0 原样返回。"""
    try:
        from .. import config as _cfg
        _grs = int(getattr(_cfg, "GOAL_REMOTE_STEPS", 0) or 0)
    except (TypeError, ValueError):
        _grs = 0
    if _grs <= 0:
        return runner
    _inner = runner
    if _inner is None:
        try:
            from ..agents import orchestrator as _orch
            _inner = _orch.run_one
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "goal_mode/engine:_maybe_remote_runner:default")
            return runner
    try:
        return _remote_runner(_inner, gid)
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "goal_mode/engine:_maybe_remote_runner")
        return runner


def resume_goal(goal_id: str = "", runner=None, on_event=None,
                verify: bool = True, verifier=None, replanner=None, **kw) -> dict:
    """断点续跑：load 目标 + state，接着 autopilot.run 跑没做完的步骤。

    [2026-10-09 修] on_event 原来被 `**kw` 吞掉：CLI 的 `/goal resume` 明明传了
    进度回调（slash_commands 传 on_event=_goal_progress()），却一路无声 —— 而
    续跑恰恰是最需要可见性的路径（用户中断后最怕"到底在跑还是死了"）。
    同时补上 run_goal 里已有的 guard.warn 上屏，两条路径对齐。
    """
    from ..agents import autopilot as ap
    # [2026-10-13 修·审计发现] 这里原来写的是 `load_state()`（**当前槽**），把传进来的
    # goal_id 只用来 load 目标文件 —— 于是续跑一个"不是当前槽"的目标时，
    # 改的是**另一个目标 A 的运行态**：A 被写成 IN_PROGRESS、B 的轮次/token/终态
    # 记到 A 的账上并镜像进当前槽，而 goal_states/B.json 全程不变
    # （`/goal status B` 永远显示旧状态）。
    # 同一个文件里 `selfdrive_resumable(goal_id)` / `mark_interrupted(goal_id)` /
    # `load_state(gid)` 都用了正确口径，属漏改。这里统一成"按 goal_id 取状态"。
    st = load_state(goal_id) if goal_id else load_state()
    if not st:
        # 独立记录不存在时退回当前槽（旧数据/只有一个目标的常见情形）
        st = load_state()
    gid = goal_id or st.get("goal_id", "")
    if not gid:
        return {"ok": False, "status": "error", "reason": "没有可续跑的目标"}
    goal = ap.load(gid)
    if not goal:
        return {"ok": False, "status": "error", "reason": "找不到目标 %s" % gid}
    _put_state(st, GOAL_IN_PROGRESS, "续跑")
    # [2026-10-13 修·审计发现] **续跑要重置本次 run 的计时起点**。
    # `guard._elapsed()` 算的是 `now - st["started_at"]`，而 started_at 只在
    # `new_state()` 时设置过一次 —— 于是某个目标只要累计跑够 `GOAL_MAX_SECONDS`
    # （默认 2 小时），resume 之后第一轮开头 `guard.check()` 立刻又判超时、
    # 又落 PAUSED。用户体感就是"resume 没用/点了没反应"，而且**永远**好不了。
    # 语义上也没错：续跑本来就是"新的一次运行"（下面 _start_run 也是这么记的，
    # resumed=True），本次运行的计时自然该从这一刻算。
    st["started_at"] = time.time()
    st["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
    note(st, "run_resumed", "续跑：本次运行计时重置")
    save_state(st)

    if on_event:
        try:
            on_event("planned", {"idx": 0, "title": "续跑：%s" % gid,
                                 "total": len(goal.get("steps", [])),
                                 "goal_id": gid})
        except Exception as _e:
            _qnote(_e, "goal_mode/engine.py:578")

    # [2026-10-11] 续跑是**一次新的 run**：新 run_id + 新 manifest（resumed=True），
    # 但预算/熔断计数沿用同一个 goal 状态（本来就是连续的）。
    run_id = _start_run(gid, goal.get("raw", ""), goal.get("steps", []), resumed=True)
    st["run_id"] = run_id
    save_state(st)
    _ev, _att, _reroute, _end = _make_run_handlers(gid, run_id, on_event)
    from . import policy as _policy
    _pol = _policy.limits()
    # [v2 M5] 续跑同样挂远程步骤层（GOAL_REMOTE_STEPS=0 时原样返回）
    runner = _maybe_remote_runner(runner, gid)

    try:
        res = ap.run(gid, runner=runner, verify=verify, verifier=verifier,
                     replanner=replanner, auto_replan=True, on_event=_ev,
                     step_token_budget=_pol["step_token_budget"],
                     retry_token_budget=_pol["retry_token_budget"],
                     on_attempt=_att, reroute=_reroute)
    except CircuitBreak as e:
        cur = load_state()
        _put_state(cur, GOAL_PAUSED, str(e))
        cur["run_id"] = run_id
        save_state(cur)
        res = {"ok": False, "status": "paused", "state": GOAL_PAUSED,
               "reason": str(e), "goal_id": gid, "run_id": run_id}
        _end(res)
        return res
    # [2026-10-09 修] 与 run_goal 收口到同一处：原来这里连 reason 都不设，
    # 「续跑未达成」在 UI 上又变成默认文案。
    res = _settle(res, gid, prefix="续跑：")
    res["run_id"] = run_id
    _end(res)
    return res


# ── [2026-10-13 新增·自续语义] /goal = 正常回合 + 每轮自我发送 ──────────────
# 用户定稿：goal 跟 agent 正常工作一样，只是**每一轮结束后自己发下一条提示词**
# 继续朝目标走，直到达成（模型调 `goal_done` 才算达成）。
#
# 与旧「拆步 + 每步子 agent」的关系是**合并**，不是并存：
#   · 执行单元 = 一个**正常回合**（同一会话上下文、同一套工具/权限/审批/记账）
#   · 提示词   = 固定模板（防漂移）+ 模型上一轮结尾自己写的「下一步：…」
#   · 达成判定 = tools 里的 `goal_done`（硬信号；正文里说"完成了"不算）
#   · 继续复用 = 状态机（state.py）/ 四道闸 + 单步闸（guard）/ run 账本（ledger）
#   · 调用方给 = run_turn(prompt) -> (reply, meta)：CLI 发给后端、服务端直接跑
# 旧的 run_goal（autopilot 逐步执行）保留为"确实需要拆步"时的第二形态。

DEFAULT_SELFDRIVE_MAX_ROUNDS = 20

# 环境变量名：临时试跑用（不改盘上配置）。优先级高于 config.toml 的
# `[agent] goal_selfdrive` —— 显式设了环境变量就是"这一次我要它开"。
SELFDRIVE_ENV = "XLLY_GOAL_SELFDRIVE"


def selfdrive_enabled() -> bool:
    """自续语义是否启用。env 覆盖 config；两边都取不到 -> False（老行为）。

    [2026-10-13 补·配置化] 原来只有 CLI 里一句 `os.environ.get(...) in ("1","true","yes")`：
    `config.toml` 根本改不动它，而引擎那条"轮数用尽"的提示又让用户去改一个
    **并不存在**的 `agent.goal_selfdrive_max_rounds`。现在开关与上限都在 config 里，
    env 仍可临时覆盖（那是"这一次"的口径，比配置文件更明确）。
    """
    try:
        _env = str(os.environ.get(SELFDRIVE_ENV, "") or "").strip().lower()
        if _env in ("1", "true", "yes", "on"):
            return True
        if _env in ("0", "false", "no", "off"):
            return False
    except Exception:                                           # noqa: BLE001
        pass
    try:
        from .. import config as _cfg
        return bool(getattr(_cfg, "GOAL_SELFDRIVE", False))
    except Exception:                                           # noqa: BLE001
        return False


def selfdrive_max_rounds() -> int:
    """自续轮数上限（config 可配，非法值退回默认 20）。"""
    try:
        from .. import config as _cfg
        n = int(getattr(_cfg, "GOAL_SELFDRIVE_MAX_ROUNDS",
                        DEFAULT_SELFDRIVE_MAX_ROUNDS) or 0)
    except Exception:                                           # noqa: BLE001
        n = 0
    return n if n > 0 else DEFAULT_SELFDRIVE_MAX_ROUNDS


def selfdrive_idle_rounds() -> int:
    """连续 N 轮零工具调用即停的 N（config 可配，默认 2，非法值退回 2）。

    [2026-11-09 新增·实跑审计 H10] 选 2 的理由见 config.py 同名常量注释：
    1 会误杀合法单轮规划，≥3 无非多烧轮次；2 是"止损早"与"不误杀"的折中。
    """
    try:
        from .. import config as _cfg
        n = int(getattr(_cfg, "GOAL_SELFDRIVE_IDLE_ROUNDS", 2) or 0)
    except Exception:                                           # noqa: BLE001
        n = 0
    return n if n > 0 else 2


SELFDRIVE_NEXT_PROMPT = """继续朝目标推进（第 {round} 轮，最多 {max_rounds} 轮）。

原始目标：{goal}
{plan}{progress}
你上一轮结尾写的「下一步」：{next_step}

要求：
- 直接接着做，不要复述目标、不要重新规划整个目标、不要重发一遍上面的目标原文。
- 这一轮只推进**这一件**能验证的事，并把结果落到盘上（文件 / 命令输出）：
  **这一轮结束时，盘上必须多出这一轮的产出物**（写清文件路径）。
- 还没达成就别调 `goal_done`，并在结尾用一行写「下一步：<下一件要做的事>」。
- 全部达成后**必须调用工具 goal_done**（summary + outputs=产出物路径，逗号分隔）。
  **只认盘上真实存在的文件**：声称的路径不在盘上，这次声明会被驳回、并让你补一轮
  —— 所以别写没落盘的路径。
- 这条路走不通就换更小的一条（拆小、先补前置），不要把失败藏起来。
"""

#: 计划进度块的表头（每轮都渲一次：计划是"已批准"的，不该在轮里丢失）
_SELFDRIVE_PLAN_HEAD = "本次目标已批准的执行计划（按序推进，一轮做一步）："

_NEXT_STEP_RE = re.compile(r"(?:下一步|接下来|NEXT|Next)\s*[:：]\s*(.+)")


def _selfdrive_of(st) -> dict:
    """取 selfdrive 段（兼容旧名；唯一口径在 state.selfdrive_of）。"""
    return selfdrive_of(st)


def selfdrive_plan_steps(st) -> list:
    """本次运行要按序推进的步骤清单（来自目标理解阶段的产出）。

    [2026-10-13 补·真机实测] 原来 understanding 只落盘给 `/goal status` 看，
    `run_selfdrive` 从头到尾没读过它 —— 于是"先理解目标、再把它拆成可执行步骤"
    那一段在自续模式下**完全白做**（真机实测：4 步计划 + 5 条验收标准，第 1 轮
    的 prompt 里只有目标原文四个字）。
    """
    st = st if isinstance(st, dict) else {}
    und = st.get("understanding")
    if not isinstance(und, dict):
        und = {}
    steps = und.get("steps")
    if not isinstance(steps, list) or not steps:
        # 兼容：understanding 只存了 understanding 段（老数据）
        steps = (und.get("understanding") or {}).get("steps") \
            if isinstance(und.get("understanding"), dict) else None
    return [s for s in (steps or []) if isinstance(s, dict)]


def selfdrive_acceptance(st) -> list:
    """验收标准（模型自己写的，或从各步骤里汇总）。"""
    st = st if isinstance(st, dict) else {}
    und = st.get("understanding")
    und = und if isinstance(und, dict) else {}
    acc = und.get("acceptance")
    if isinstance(acc, list) and acc:
        return [str(x) for x in acc if str(x).strip()]
    out = []
    for s in selfdrive_plan_steps(st):
        for c in (s.get("acceptance_criteria") or []):
            if str(c).strip():
                out.append(str(c))
    return out


def render_selfdrive_plan(st, round_no=None) -> str:
    """把"已批准的计划 + 验收标准"渲成提示词里的一块（**没有计划就返回空串**）。

    设计取舍：
      · 计划每轮都渲（一度想过隔轮渲省 token，但"计划在轮间漂移"正是原来那个
        缺陷的形态，宁可花这点 token）；
      · 步骤只给标题 + 一句任务摘要，**给完整 task 会把上下文吃掉**；
      · 已落盘产出物的清单由 `selfdrive_next_prompt` 单独渲（那里才知道"别重做"
        的语义），这里只管计划本身。
      · 用户定稿链路之后，正常路径**没有**预先的计划（第 1 轮就是他原话），所以
        这里多半返回空串；保留它是为了 resume / 老数据 / 将来模型自己报计划的路径。
    """
    steps = selfdrive_plan_steps(st)
    if not steps:
        return ""
    lines = ["", _SELFDRIVE_PLAN_HEAD]
    for i, s in enumerate(steps, 1):
        title = str(s.get("title") or ("步骤 %d" % i)).strip()[:60]
        task = " ".join(str(s.get("task") or "").split())[:120]
        dep = [d for d in (s.get("depends_on") or []) if isinstance(d, int)]
        tail = ("（依赖第 %s 步）" % ",".join(str(d + 1) for d in dep)) if dep else ""
        lines.append("  %d. %s%s%s" % (i, title, tail,
                                       ("　— " + task) if task else ""))
    acc = selfdrive_acceptance(st)
    if acc:
        lines.append("验收标准（全部满足才算达成）：")
        for i, a in enumerate(acc, 1):
            lines.append("  %d. %s" % (i, a[:160]))
    return "\n".join(lines)


def selfdrive_armed(st=None) -> bool:
    """是否还有 armed 的自续目标。

    不传参 = 读盘探针（老调用方/`goal_done` 工具那种用法，保持向后兼容）；
    传 st = 直接判这个状态（本轮收敛新增，避免各处自己 `st["selfdrive"]["armed"]`）。
    """
    try:
        return _sd_armed(load_state() if st is None else st)
    except Exception:                                           # noqa: BLE001
        return False


def selfdrive_resumable(goal_id: str = "") -> bool:
    """盘上有没有**可续跑的自续目标**（`/goal resume` 靠它决定走哪条路）。

    [2026-10-13 补·配置化] 以前 `/goal resume` 一律走 `resume_goal`（autopilot 拆步
    链）。自续目标一旦被中断/跑满轮数落 PAUSED，用那条路续跑会去 load 一个
    **没有 steps 的目标**，结果立刻又落回 PAUSED —— 看起来"resume 没用"。
    这里按盘上的事实判断：`kind == "selfdrive"` 或状态里有 selfdrive 段，
    且 `armed` 仍为真（达成后会被置 False，那种情况本就无目标可续）。
    """
    try:
        st = load_state(goal_id) if goal_id else load_state()
    except Exception:                                           # noqa: BLE001
        return False
    if not isinstance(st, dict) or not st:
        return False
    if not selfdrive_armed(st):
        return False
    # `armed` 为真即"自续目标还没达成、还能接着跑"：这是自续特有的键
    # （老拆步链的状态里没有 selfdrive 段），所以它本身就是判据，不必再读目标文件。
    return True


def extract_next_step(reply) -> str:
    """从模型回复里抠出它自己写的「下一步：…」（倒序找，取最后一条）。"""
    for ln in reversed(str(reply or "").splitlines()):
        m = _NEXT_STEP_RE.search(ln)
        if m:
            return m.group(1).strip()[:200]
    return ""


def selfdrive_done(st=None):
    """目标是否已达成（唯一判据：模型调过 `goal_done`）。返回 (bool, 依据)。"""
    sd = _selfdrive_of(st if isinstance(st, dict) else load_state())
    claim = str(sd.get("done_claimed") or "").strip()
    return (bool(claim), claim)


def arm_selfdrive(goal_text: str, understanding=None, max_rounds=None) -> dict:
    """开一个自续目标（新的 /goal 语义）。返回运行态 dict。"""
    from ..agents import autopilot as ap
    g = ap.new_goal(str(goal_text or ""))
    g["kind"] = "selfdrive"
    g.setdefault("log", []).append(
        "自续模式：正常回合 + 每轮自我发送（达成由 goal_done 判定）")
    if isinstance(understanding, dict) and understanding:
        g["understanding"] = dict(understanding)
    try:
        ap.save(g)
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "goal_mode/engine.py:arm_selfdrive:save")
    gid = str(g.get("id") or "")
    st = new_state(str(goal_text or ""), gid)
    # [2026-10-13 补·配置化] 上限优先取调用方显式传入的，其次 config，最后默认 20。
    # 存进状态里（而不是每轮现算）：目标跑到一半用户改了 config，这次运行不该
    # 中途变卦 —— 上限是这次运行的约定。
    _cap = int(max_rounds or 0) or selfdrive_max_rounds()
    st["selfdrive"] = {
        "armed": True,
        "round": 0,
        "max_rounds": int(_cap),
        "next_step": "",
        "done_claimed": "",
        "done_evidence": "",
        "done_round": 0,
        "rounds": [],
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        # [2026-10-13 补·真机实测] 计划进度与成果台账（引擎自己维护，不靠模型自述）：
        #   step_done  —— 哪几步已经真的落过盘（模型每轮自己报，本轮结束记一次）
        #   outputs_done / outputs_expected —— 盘上已确认存在的产出物 / 缺的产出物
        #   verify_gap  —— 上一次"宣称达成但盘上查不到"的具体缺口（下一轮开头提示它）
        "steps_done": [],
        "outputs_done": [],
        "outputs_expected": [],
        "verify_gap": "",
    }
    if isinstance(understanding, dict) and understanding:
        st["understanding"] = dict(understanding)
    # 计划里声明的产出物先记下来（完成时按它核对；模型实际报的会再并进来）
    try:
        _exp = []
        for _s in selfdrive_plan_steps(st):
            for _o in (_s.get("outputs") or []):
                _o = str(_o or "").strip()
                if _o and _o not in _exp:
                    _exp.append(_o)
        st["selfdrive"]["outputs_expected"] = _exp[-20:]
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "goal_mode/engine.py:arm_selfdrive:outputs")
    record(st, "selfdrive_arm", str(goal_text or "")[:120])
    save_state(st)
    return st


def selfdrive_next_prompt(goal_text, rnd, last_reply="", st=None, max_rounds=None) -> str:
    """拼某一轮的提示词。**第 1 轮 = 用户原话**；第 2 轮起 = 目标锚点 + 进度 + 下一步。

    [2026-10-13 修·用户定稿链路] 用户口径："用户输入 /goal '提示词' --- agent 正常思考
    ---- 理解目标 ---- 多轮自主执行 ---- agent 自主向目标进行"，"就是根据初始提示词
    不断运行"。所以：

      · 第 1 轮（`rnd == 1`）**原样返回用户的提示词** —— 目标理解、规划、开工全在
        这一个正常回合里发生（完整对话上下文 + 全套工具），不再另发一次"理解目标"
        调用；
      · 第 2 轮起只发**推进指令**：原始目标锚点（防漂移，越往后越短）+ 已确认落盘的
        产出物 + 上一轮自己写的「下一步」。**不再重发一遍目标全文** —— 会话历史里
        已有第 1 轮那句话，把"重发"误当"工作"正是这套循环要避免的空转形态。
    """
    _st = st if isinstance(st, dict) else load_state()
    sd = _selfdrive_of(_st)
    _goal = str(goal_text or "").strip() or str(_st.get("goal") or "").strip()
    _cap = int(max_rounds or sd.get("max_rounds") or 0) or selfdrive_max_rounds()
    if int(rnd) <= 1:
        return _goal
    nxt = str(sd.get("next_step") or "").strip() or extract_next_step(last_reply)
    if not nxt:
        nxt = "（上一轮没写，自己判断最该推进的一件小事）"
    done = [str(x) for x in (sd.get("outputs_done") or []) if str(x).strip()]
    plan = render_selfdrive_plan(_st)
    prog = ""
    if done:
        prog += ("已经真实落盘、确认完成的（这些步别重做）：\n"
                 + "".join("  · %s\n" % p[:160] for p in done[-12:]))
    rounds = sd.get("rounds") or []
    if rounds:
        _tail = "；".join(str(x.get("next_step") or "")[:60]
                          for x in rounds[-3:] if x.get("next_step"))
        if _tail:
            prog += "最近几轮在做：%s\n" % _tail
    # 上一轮宣告达成但**没通过盘上核查**时，把"缺什么"顶到这一轮开头（否则模型
    # 会照着上一轮的说法再来一次，永远卡在同一个声明上）。
    _gap = str(sd.get("verify_gap") or "").strip()
    if _gap:
        prog += "【上一轮的完成声明被驳回】%s\n" % _gap[:600]
    return SELFDRIVE_NEXT_PROMPT.format(
        round=int(rnd), max_rounds=_cap, goal=_fmt_safe(_goal[:400]),
        plan=_fmt_safe(plan + "\n") if plan else "",
        progress=_fmt_safe(prog), next_step=_fmt_safe(nxt))


#: 明显的寒暄 / 无实质指令（整串就是一个问候或应答，没有要办的事）。
_CHITCHAT_RE = re.compile(
    r"^\s*(你好|您好|hi|hello|hey|在吗|在不在|有人吗|早上好|中午好|下午好"
    r"|晚上好|早安|晚安|谢谢|多谢|感谢|哈+|嗯+|哦+|啊+|ok|okay|测试|test)"
    r"\s*[。！!？?~～.…，,]*\s*$", re.I)

#: 问候词 + 少量语气词/叠词尾缀的变体（「你好呀」「在吗呢」「谢谢啦」）。
#: 与整串匹配分开：只有"以问候词开头、剩下全是虚词"才判寒暄，
#: 名词性短目标（「演示进度」「交作业」「汇报工作」）不会被误杀。
_CHITCHAT_PREFIX_RE = re.compile(
    r"^\s*(你好|您好|hi|hello|hey|在吗|在不在|有人吗|早上好|中午好|下午好"
    r"|晚上好|早安|晚安|谢谢|多谢|感谢|哈+|嗯+|哦+|啊+|ok|okay|测试|test)"
    r"[的了呀哈啊哦嘛呢吧啦哦]{0,3}[。！!？?~～.…，,]*\s*$", re.I)


def looks_like_chitchat(text) -> bool:
    """这串话像不像寒暄而不是任务。

    [2026-10-22 用户反馈·真 bug] 「我就发个你好你为什么还要完成任务」——
    `/goal 你好` 会被当真目标拆解执行、还自续推进多轮，白烧钱。
    这里做一道语义闸：整串是问候/应答，或问候词带语气词尾缀，就判为非任务。

    [2026-10-25 修·误杀] 旧实现加过一道兜底：「极短（<=4 字符）且不含
    ASCII/路径字符时，没有动作词就算寒暄」。它把**名词性短目标**也吞了
    （「演示进度」「演示中断」「演示理解」这类不带动作词的合法目标，
    ci_external_sim 的 mode_runtime 13 项全红）。改为只认问候词前缀命中，
    动作词兜底删除：非问候串一律放行，宁可让极少数寒暄变体漏拦，
    也不能把用户显式 `/goal` 的短目标误杀。
    """
    s = (text or "").strip()
    if not s:
        return True
    if _CHITCHAT_RE.match(s):
        return True
    if _CHITCHAT_PREFIX_RE.match(s):
        return True
    return False


def run_selfdrive(goal_text, run_turn, understanding=None, on_event=None,
                  max_rounds=None, resume: bool = False):
    """自续执行的**对外入口**：预算闸 + 跨进程单写者锁，然后交给实现体。

    [2026-10-18 修·工程级缺口] 老引擎 `run_goal` 一开头就有两道护栏，而自续
    （`/goal` 在 `goal_selfdrive=true` 时的**主力路径**，CLI 与 Web 都走它）
    **两道都没有**：

      · **每日预算闸 `cost.budget_guard`**：自续每轮都花真钱，没有这道闸时
        `[budget] daily_usd` 对自续完全无效 —— 熔断只作用在老链上。
      · **跨进程单写者锁 `agents/engine_lock`**：`goal_state.json` 是全局单槽，
        CLI 的 `/goal` 和服务端的 `/v1/mode/goal` 分属两个进程；没有锁就能同时跑，
        熔断计数/进度/轮数互相覆盖（老链注释里写的正是这个风险）。

    这里用"包装器 + 实现体"的方式补上，主体逻辑一行没动：被拒时如实返回
    `budget_blocked` / `engine_busy`（不干等、不静默覆盖），正常/异常路径都释放锁。
    """
    # [2026-10-22] 寒暄不建目标：先过语义闸，别把「你好」拆成步骤跑。
    # [2026-10-25] 只拦**非空**文本：空串是程序化调用（测试桩 / 内部驱动），
    # 不经过用户输入，不该被寒暄闸挡掉（goal_evidence_sandbox T16c ② 因此误伤）。
    if goal_text and not resume and looks_like_chitchat(goal_text):
        return {"ok": False, "status": "not_a_task", "selfdrive": True,
                "reason": "「%s」看起来是寒暄或没有具体要办的事，"
                          "不当作目标拆解。如果确实要执行，"
                          "请把要做的事说具体一点。"
                          % str(goal_text)[:30]}
    _bmsg = ""
    try:
        from ..cost import budget_guard
        _bok, _bmsg = budget_guard("目标模式")
        if not _bok:
            # [2026-11-09 新增] 开跑前就被美元预算挡住也要留可检索记录。
            try:
                from ..autonomy_stop import record as _stop_record
                _stop_record("selfdrive", "daily_usd", _bmsg, readings={})
            except Exception as _e_rec0:                         # noqa: BLE001
                _qnote(_e_rec0, "goal_mode/engine.py:run_selfdrive:budget_record")
            # [2026-11-09 新增·教训闭环] 开跑前预算挡住也自动沉淀教训（无需人确认），
            # 下次同类目标开跑前可被 lessons.plan_guard 按 daily_usd 命中并拦住。
            try:
                from ..core import lessons as _lessons0
                _lessons0.record_goal_abort(
                    "daily_usd", _bmsg,
                    readings={"budget_blocked": True}, scope="session")
            except Exception as _e_ls0:                          # noqa: BLE001
                _qnote(_e_ls0, "goal_mode/engine.py:run_selfdrive:lesson")
            return {"ok": False, "status": "error", "state": GOAL_FAILED,
                    "reason": _bmsg, "budget_blocked": True, "selfdrive": True,
                    "stop_gate": "daily_usd"}
    except Exception as _e_bg:                                   # noqa: BLE001
        # 预算闸自身坏了不该拦住目标执行（与 run_goal 的既有口径一致）
        _qnote(_e_bg, "goal_mode/engine.py:run_selfdrive:budget")
        _bmsg = ""
    _lock, _token = None, ""
    try:
        from ..agents import engine_lock as _lock_mod
        _ok_lock, _lock_info = _lock_mod.acquire("目标模式（自续）")
        if not _ok_lock:
            return {"ok": False, "status": "error", "state": GOAL_PAUSED,
                    "reason": _lock_mod.busy_message("目标模式（自续）", _lock_info),
                    "engine_busy": True, "selfdrive": True}
        _lock = _lock_mod
        _token = str((_lock_info or {}).get("token") or "")
    except Exception as _e_lk:                                   # noqa: BLE001
        _qnote(_e_lk, "goal_mode/engine.py:run_selfdrive:lock")
        _lock, _token = None, ""
    # [2026-11-09 新增·可观测] 与 run_goal 同口径：开跑前告知模型的单价覆盖
    # 情况与美元闸是否真的生效（不改变任何默认值，只把事实说清楚）。
    _notice = _budget_notice(on_event)
    try:
        _res = _run_selfdrive_impl(goal_text, run_turn,
                                   understanding=understanding,
                                   on_event=on_event,
                                   max_rounds=max_rounds, resume=resume)
        if isinstance(_res, dict):
            if _bmsg and not _notice:
                _res.setdefault("notice", _bmsg)
            if _notice:
                _res.setdefault("budget_notice", _notice.get("text") or "")
                _res.setdefault("usd_gate_active",
                                bool(_notice.get("usd_gate_active")))
                _res.setdefault("daily_limit", _notice.get("daily_limit"))
        return _res
    finally:
        try:
            if _lock is not None and _token:
                _lock.release(_token)
        except Exception as _e_rel:                              # noqa: BLE001
            _qnote(_e_rel, "goal_mode/engine.py:run_selfdrive:unlock")


def _run_selfdrive_impl(goal_text, run_turn, understanding=None, on_event=None,
                        max_rounds=None, resume: bool = False):
    """自续执行：每轮跑一个**正常回合**，结束后自我发送下一条提示词。

    run_turn(prompt) -> (reply_text, meta)；meta 可带
    {"tokens": int, "usage_source": str}（拿不到就不动熔断计数 —— 不编数）。

    达成 = 模型调过 `goal_done`；轮数用尽 = PAUSED（可 `/goal resume` 继续）；
    异常/中断也落 PAUSED，进度不丢。返回体与 run_goal 同形。
    """
    st = load_state() if resume else {}
    # [2026-10-18 修·故障注入发现] **续跑不许凭空造目标**。
    # 原来 `resume=True` 而其盘上没有 armed 的自续状态时，会走到下面的
    # `arm_selfdrive(goal_text="")` —— 凭空 arm 一个**空目标**并白跑一轮，
    # 返回的 reason 还是"自续已跑满 N 轮"，看起来像"续跑过了但其实什么都没续"
    # （故障注入 t10 实测：run_turn 拿到的是空目标提示词）。
    # 生产路径靠 `selfdrive_resumable()` 在上层分流挡住了；但引擎自身也不该有
    # 这种失败形态：没有可续的就如实说没有，而不是造一个假目标烧一轮钱。
    if resume and not _selfdrive_of(st).get("armed"):
        _why = ("没有可续跑的自续目标：盘上的 selfdrive.armed 不是 true"
                "（可能已达成、已被 /goal stop 收尾、或数据根里没有自续状态）。"
                "新目标请直接发起 /goal；老拆步链的目标请走 resume_goal。")
        try:
            _gid_noop = str((st or {}).get("goal_id") or "")
            _st_noop = str((st or {}).get("state") or GOAL_PAUSED)
        except Exception:                                        # noqa: BLE001
            _gid_noop, _st_noop = "", GOAL_PAUSED
        return {"ok": False, "status": "paused", "state": _st_noop,
                "goal_id": _gid_noop, "run_id": "", "rounds": 0,
                "reason": _why, "resume_noop": True, "tokens": 0,
                "usage_source": "", "selfdrive": True}
    if not (resume and _selfdrive_of(st).get("armed")):
        st = arm_selfdrive(goal_text, understanding=understanding,
                           max_rounds=max_rounds)
    gid = str((st or {}).get("goal_id") or "")
    rid = _start_run(gid, str(goal_text or ""), [], resumed=bool(resume))
    st["run_id"] = rid
    if resume:
        _sd_prepare_resume(st, max_rounds)
    save_state(st)
    # [2026-10-18 补·取证能力对齐] 自续现在也写 **runlog 哈希链日志**（原来这个模块
    # 根本没人调用：两条链都不写）。它提供 ledger 没有的东西：**防篡改**的逐轮明细
    # （每行哈希链接上一行，manifest 里有整文件 sha256 + 链尾，可离线 verify）。
    # 任何异常都吞掉（RunLog 自身设计如此），绝不拖垮目标执行。
    _runlog = None
    try:
        from . import runlog as _rl_mod
        _runlog = _rl_mod.new_run(gid, goal_text, total_steps=0, run_id=rid)
    except Exception as _e_rl:                                  # noqa: BLE001
        _qnote(_e_rl, "goal_mode/engine.py:run_selfdrive:runlog")
    last_reply, rounds_done = "", 0
    while True:
        sd = _selfdrive_of(st)
        rnd = int(sd.get("round") or 0) + 1
        cap = int(sd.get("max_rounds") or 0) or selfdrive_max_rounds()
        if _sd_round_gates(st, rnd, cap, on_event):
            break
        prompt = selfdrive_next_prompt(goal_text, rnd, last_reply, st,
                                       max_rounds=cap)
        _sd_emit(on_event, "step_start", {"idx": rnd - 1, "round": rnd,
                                          "title": "第 %d 轮" % rnd,
                                          "task": prompt})
        _turn = _sd_call_turn(st, run_turn, prompt, rnd, on_event)
        if _turn is None:
            break
        if _sd_bad_turn_shape(st, rnd, _turn):
            break
        reply, meta = _turn
        last_reply = str(reply or "")
        if _sd_bad_stop(st, meta, rnd, on_event):
            break
        if _sd_empty_round(st, meta, last_reply, rnd):
            break
        # [2026-10-13] 本轮里工具（goal_done）可能已经改过**盘上**的状态：必须重新
        # 读一次再合并，否则驱动看不见"已达成"的声明，会白白多跑一轮（甚至跑到上限）。
        st = _sd_reload_after_round(st)
        # [2026-10-13 修·真 bug] 轮内被外部停掉（用户在终端敲 `/goal stop`，
        # 走的是 `mark_interrupted` → 盘上落 GOAL_PAUSED）时必须认账：原来循环只在
        # 轮末看 `goal_done` 声明，armed 仍是 True，于是"已经停了"的目标**又自动
        # 发了一轮**——用户按了 stop 却看到它继续跑。这里按盘上的事实二次确认。
        if not _selfdrive_of(st).get("armed") or \
                str(st.get("state") or "") in (GOAL_PAUSED, GOAL_FAILED, GOAL_COMPLETED):
            save_state(st)
            break
        _tok = _sd_note_round(st, rnd, meta)
        sd = _selfdrive_of(st)
        sd["round"] = rnd
        sd["next_step"] = extract_next_step(last_reply)
        sd.setdefault("rounds", []).append({
            "round": rnd, "next_step": sd["next_step"],
            "reply_head": last_reply[:200],
            "at": time.strftime("%H:%M:%S")})
        st["selfdrive"] = sd
        rounds_done = rnd
        note(st, "selfdrive_round", "第 %d 轮结束" % rnd)
        _sd_record_round(rid, rnd, meta, last_reply, _runlog, _tok)
        done, claim = selfdrive_done(st)
        if done:
            if _sd_handle_done(st, sd, rnd, claim, on_event) == "continue":
                continue
            break
        if _sd_round_tail(st, sd, rnd, last_reply, on_event):
            break
    _sd_finalize(st, rid, _runlog, rounds_done)
    # [2026-10-18 补·真模型实跑发现] 返回体原来不带用量，Web 端任务结果里就看不到
    # "这次目标花了多少 token / 用量是不是真值"（`/v1/mode/job` 直接透传这个 dict，
    # 而盘上的 st["tokens"] 其实记全了）。与 run_goal 对齐，把总量与来源带出去：
    #   usage_source 只报"最近一轮记账用的来源"，没记过就是空字符串（不编数）。
    _tok_all = int(st.get("tokens") or 0)
    _usr = str((st.get("step_tokens") or {}).get("usage_source") or "")
    return {"ok": st.get("state") == GOAL_COMPLETED,
            "status": "done" if st.get("state") == GOAL_COMPLETED else "paused",
            "state": st.get("state"), "goal_id": gid, "run_id": rid,
            "rounds": rounds_done, "reason": str(st.get("reason") or ""),
            "tokens": _tok_all, "usage_source": _usr,
            # [2026-11-09 新增] 因哪条上限停止（空串=不是上限停的），
            # 与 autonomy_stops.jsonl 里的 gate 字段同源，便于 Web/CLI 对账。
            "stop_gate": str(st.get("stop_gate") or ""),
            "tool_calls": int(st.get("tool_calls") or 0),
            "selfdrive": True}


def _sd_prepare_resume(st, max_rounds):
    """续跑准备：重置计时 → 状态回 IN_PROGRESS → 复位证据驳回计数 → 放宽轮数上限。"""
    # [2026-10-13 修·审计发现] 与 resume_goal 同款：**续跑重置本次 run 的计时**。
    # 不重置的话，累计跑够 GOAL_MAX_SECONDS 的目标 resume 后第一轮就又被判超时，
    # 用户看到的是"resume 完全没用"。
    st["started_at"] = time.time()
    st["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
    # [2026-11-09 新增·自主动作硬护栏] 人工 resume 视为一次新机会：
    # 复位「连续失败」与「上次停因」。**不**复位 tokens/tool_calls —— 那是
    # 单会话累计成本，resume 不能成为绕过上限的后门（与 claim_reject_streak
    # 的既有口径一致：只复位"连续次数"，不复位"累计花费"）。
    st["consec_fails"] = 0
    st["stop_gate"] = ""
    # [2026-10-18 修·真机 E2E 发现] **续跑必须先把状态改回 IN_PROGRESS**。
    # 续跑是从来 PAUSED 的状态接着跑，而轮末有一道"外部停止二次确认"：
    #     if 状态 ∈ (PAUSED/FAILED/COMPLETED): 收工
    # 状态如果一直停在 PAUSED，第 1 个续跑轮一结束就会被这道确认当成
    # "被外部停掉了"→ 立刻 break：**轮次记账不写、goal_done 的达成判定不执行**，
    # 目标永远回不到 COMPLETED。`resume_goal` 里本来就有这一步，自续这条漏了。
    try:
        _put_state(st, GOAL_IN_PROGRESS, "续跑")
    except Exception as _e_pi:                                   # noqa: BLE001
        _qnote(_e_pi, "goal_mode/engine.py:run_selfdrive:resume-inprogress")
    # [2026-10-18 修·上轮遗留] **续跑要清掉"证据驳回连续计数"**。
    # 那个计数是防止**无人值守**时把预算耗在同一个无法核实的声明上；而 resume 是
    # **人做出的决定**（通常还顺手补了证据）。如果计数跨 resume 保留，用户刚修好
    # 文件点 resume，模型再声称同一批路径时会立刻再次触发上限 —— 相当于"修好了
    # 也不给机会"。这里把它连同 evidence_asked/blocked 一起复位。
    _sd_rst = _selfdrive_of(st)
    try:
        _old_streak = int(_sd_rst.get("claim_reject_streak") or 0)
        _old_sig = str(_sd_rst.get("last_missing_sig") or "")
        if _old_streak or _old_sig:
            _sd_rst["claim_reject_streak"] = 0
            _sd_rst["last_missing_sig"] = ""
            st["selfdrive"] = _sd_rst
            note(st, "resume_reset_claim_streak",
                 "续跑：证据驳回连续计数从 %d 复位（人工介入=新机会）" % _old_streak)
        _sd_rst["evidence_asked"] = False
        _sd_rst["evidence_blocked"] = False
        # [2026-11-09 新增·实跑审计 H10] 人工 resume 同样复位"连续零工具轮次"：
        # 否则因空转停下的目标续跑后，第 1 个无工具轮就会立刻再次撞同一道闸，
        # 让 /goal resume 看起来"点了没用"（与上面 claim_reject_streak 同理）。
        _idle_old = int(_sd_rst.get("zero_tool_streak") or 0)
        if _idle_old:
            _sd_rst["zero_tool_streak"] = 0
            note(st, "resume_reset_idle_streak",
                 "续跑：连续零工具轮次从 %d 复位（人工介入=新机会）" % _idle_old)
        st["selfdrive"] = _sd_rst
    except Exception as _e_rst:                                  # noqa: BLE001
        _qnote(_e_rst, "goal_mode/engine.py:run_selfdrive:resume-reset-streak")
    note(st, "run_resumed", "自续续跑：本次运行计时重置")
    # [2026-10-15 修·实跑发现] **resume 必须真的能接着跑**。原来续跑只重置计时，
    # 轮数上限仍是老数，而 `round` 已经等于上限 —— 下一轮刚进循环就 `rnd > cap`，
    # 立刻又落回同一句「自续已跑满 N 轮」的 PAUSED：用户点 /goal resume 等于没点。
    # 现在续跑时按同一档上限**再给一段预算**，已跑轮数保留（进度/账本照旧可查）。
    _sd_r = _selfdrive_of(st)
    try:
        _rnd_r = int(_sd_r.get("round") or 0)
        _cap_r = int(_sd_r.get("max_rounds") or 0) or selfdrive_max_rounds()
        if _rnd_r >= _cap_r:
            _sd_r["max_rounds"] = _rnd_r + (int(max_rounds or 0)
                                            or selfdrive_max_rounds())
            st["selfdrive"] = _sd_r
            note(st, "selfdrive_budget_extended",
                 "续跑：轮数上限从 %d 放宽到 %d" % (_cap_r, _sd_r["max_rounds"]))
    except Exception as _e_ext:                                 # noqa: BLE001
        _qnote(_e_ext, "goal_mode/engine.py:run_selfdrive:extend")


def _sd_readings(st, rnd=0) -> dict:
    """停止时的「当时读数」：哪个会话、哪条限、读数是多少（可事后对账）。"""
    try:
        _el = max(0.0, time.time() - float(st.get("started_at") or time.time()))
    except Exception:                                            # noqa: BLE001
        _el = 0.0
    return {
        "round": int(rnd or 0),
        "tokens": int(st.get("tokens") or 0),
        "tool_calls": int(st.get("tool_calls") or 0),
        "consec_fails": int(st.get("consec_fails") or 0),
        "zero_tool_streak": int((_selfdrive_of(st) or {}).get("zero_tool_streak") or 0),
        "idle_rounds_limit": selfdrive_idle_rounds(),
        "steps_executed": int(st.get("steps_executed") or 0),
        "elapsed_s": round(_el, 1),
        "limits": dict(guard.limits()),
    }


def _sd_gate_name(st, reason: str) -> str:
    """把 guard.check 的文案反查成稳定的 gate 名（写进记录，不靠中文匹配）。"""
    try:
        _g = guard.tripped(st)[0]
    except Exception:                                            # noqa: BLE001
        _g = ""
    return _g or "gate"


def _sd_stop(st, on_event, rnd, why, gate="") -> bool:
    """上限停止：落 PAUSED + 写可检索停止记录 + 发 stop 事件；恒返回 True。"""
    _put_state(st, GOAL_PAUSED, why)
    st["stop_gate"] = str(gate or "")
    _rec_path = ""
    try:
        from ..autonomy_stop import record as _stop_record
        _rec_path = _stop_record(
            "selfdrive", st["stop_gate"], why, readings=_sd_readings(st, rnd),
            session=str(st.get("goal_id") or ""),
            goal_id=str(st.get("goal_id") or ""),
            run_id=str(st.get("run_id") or ""))
    except Exception as _e_rec:                                  # noqa: BLE001
        _qnote(_e_rec, "goal_mode/engine.py:selfdrive:stop_record")
    # [2026-11-09 新增·教训闭环，只加不重构] 上限停止即自动沉淀一条可检索教训，
    # 下次同类目标开跑前可按 gate（预算/连续失败/轮数用尽）命中并拦住。
    # 教训是旁路：写失败只记日志，不影响停止状态机本身。
    try:
        from ..core import lessons as _lessons
        _lessons.record_goal_abort(
            st.get("stop_gate") or str(gate or ""), why,
            turn_id=str(st.get("run_id") or st.get("goal_id") or ""),
            readings=_sd_readings(st, rnd), scope="session")
    except Exception as _e_ls:                                   # noqa: BLE001
        _qnote(_e_ls, "goal_mode/engine.py:selfdrive:lesson")
    st["stop_record"] = _rec_path
    note(st, "autonomy_stop", "%s: %s" % (st["stop_gate"], why))
    save_state(st)
    _sd_emit(on_event, "stop", {
        "gate": st["stop_gate"], "reason": why, "round": int(rnd or 0),
        "msg": _t("goal.stop.event", reason=why),
        "readings": _sd_readings(st, rnd)})
    return True


def _sd_round_gates(st, rnd, cap, on_event=None) -> bool:
    """轮前三道闸：轮数上限 → token/时间/连续失败/工具次数 → 每日美元预算。"""
    if rnd > cap:
        return _sd_stop(
            st, on_event, rnd,
            "自续已跑满 %d 轮仍未达成（可 /goal resume 接着跑，"
            "或把 config.toml 的 agent.goal_selfdrive_max_rounds 调大）" % cap,
            "max_rounds")
    _step_gate = guard.check_step(st)
    _gate = _step_gate or guard.check(st)
    if _gate:
        return _sd_stop(st, on_event, rnd, _gate,
                        "step_tokens" if _step_gate else _sd_gate_name(st, _gate))
    # [2026-10-18 修·工程级缺口] **每轮复查每日美元预算**。
    # `guard.check`（上面那句）只盖 token/时间/连续失败；`cost.budget_guard`
    # 原来只在**开跑前**判一次 —— 自续一跑就是几十轮、每轮都花真钱，
    # 中途越过 `[budget] daily_usd` 也不会停，无人值守时就是真实账单风险。
    # 这里落 PAUSED（不是 FAILED）：预算调高或次日重置后 `/goal resume` 能接着跑。
    try:
        from ..cost import budget_guard as _bg_round
        _bok_r, _bmsg_r = _bg_round("目标模式（自续第 %d 轮）" % rnd)
        if not _bok_r:
            return _sd_stop(st, on_event, rnd, _bmsg_r, "daily_usd")
    except Exception as _e_bg_r:                                 # noqa: BLE001
        # 预算检查自身坏了不该拦住执行（与开跑时同一口径）
        _qnote(_e_bg_r, "goal_mode/engine.py:run_selfdrive:budget-round")
    return False


def _sd_emit(on_event, kind, payload) -> None:
    """发事件；回调自身出错不影响执行。"""
    if not on_event:
        return
    try:
        on_event(kind, payload)
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "goal_mode/engine.py:run_selfdrive:event")


def _budget_notice(on_event=None) -> dict:
    """开跑前播报成本可观测信息；返回 `cost.autonomy_budget_notice` 的快照。

    [2026-11-09 新增] 只提示、不改默认值：模型不在单价表内时金额恒 $0，
    `daily_usd` 拦不住它 —— 这句话必须让用户看见，而不是留在文档里。
    """
    try:
        from ..cost import autonomy_budget_notice
        _info = autonomy_budget_notice()
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "goal_mode/engine.py:budget_notice")
        return {}
    if _info.get("text"):
        _sd_emit(on_event, "note", {"text": _info["text"]})
    return _info


def _sd_call_turn(st, run_turn, prompt, rnd, on_event=None):
    """跑一轮；异常按「连续失败上限」硬停，触顶落 PAUSED 并返回 None。

    [2026-11-09 新增·自主动作硬护栏] 原来异常一次就直接 PAUSED：虽然也不会
    继续烧钱，但「连续失败次数」这条上限在自续路径里**永远计数为 0**，等于
    死闸。现在异常会累计 `consec_fails`，未触顶则重试同一轮；触顶即由
    `_sd_stop` 落 PAUSED，并把 gate/读数写进停止记录与 stop 事件。
    成功一轮则把连续计数清零（成功即打断"连续"）。

    [2026-11-13 补·P0-5] **停止信号不走重试**：`KeyboardInterrupt` 与
    `CircuitBreak`（服务端 `/v1/mode/stop` 的停止请求）都立刻落 PAUSED 并返回
    None —— 它们是"人要求停"，不是"这一轮失败"。只有其它异常才计入
    `consec_fails` 并按上限重试。
    """
    _lim = int(guard.limits().get("max_consec_fails") or 1)
    while True:
        try:
            t = run_turn(prompt)
        except KeyboardInterrupt:
            _put_state(st, GOAL_PAUSED, "用户中断（自续第 %d 轮）" % rnd)
            save_state(st)
            return None
        except CircuitBreak as e:
            # [2026-11-13 修·真缺陷 P0-5] **停止信号不是可重试的失败**。
            # `CircuitBreak` 是本引擎自己的「熔断/停止」语义：`/v1/mode/stop` 走
            # `client.interrupt(tid)` 后由回调抛出（见 routes_mode /
            # goal_web_selfdrive_test T7），文档约定是「让引擎走既有收尾
            # （PAUSED，可续跑）」。原来它落进下面的 `except Exception`，被当成
            # 连续失败重试同一轮（`max_consec_fails` 默认 5）——用户按了停止，
            # 引擎却又跑最多 4 轮，且停因写成「连续失败」而不是「已停止」。
            # 与 KeyboardInterrupt 同口径：立刻 PAUSED，不重试、不累加
            # `consec_fails`（它不是失败，是人的决定）。reason 保留异常类型名，
            # 与 `t2_turn_circuit_break` / 长跑压测的既有断言同源。
            _put_state(st, GOAL_PAUSED,
                       "用户中断（CircuitBreak：%s）（自续第 %d 轮）"
                       % (e, rnd))
            save_state(st)
            return None
        except Exception as e:                                  # noqa: BLE001
            _n = int(st.get("consec_fails") or 0) + 1
            st["consec_fails"] = _n
            if _n >= _lim:
                _why = "%s（第 %d 轮异常：%s: %s）" % (
                    _t("goal.gate.consec_fails", limit=_lim, used=_n),
                    rnd, type(e).__name__, e)
                _sd_stop(st, on_event, rnd, _why, "consec_fails")
                return None
            note(st, "consec_fail",
                 "第 %d 轮异常，连续失败 %d/%d，继续重试" % (rnd, _n, _lim))
            save_state(st)
            _sd_emit(on_event, "note", {
                "round": int(rnd or 0), "gate": "consec_fails",
                "text": "第 %d 轮异常，连续失败 %d/%d，继续重试"
                        % (rnd, _n, _lim)})
            continue
        st["consec_fails"] = 0
        break
    if t is None:
        # [2026-11-03 修·真 bug] 回调**正常返回 None**（没抛异常）：原代码随后
        # `reply, meta = _turn` 解包崩溃，异常冲出引擎，而盘上状态停在
        # GOAL_IN_PROGRESS —— 看起来目标还在跑，其实没有任何线程在跑。
        _put_state(st, GOAL_PAUSED,
                   "自续第 %d 轮的 run_turn 返回 None（应为 (reply, meta)），"
                   "已暂停；修复回调后 /goal resume 可接着跑" % rnd)
        save_state(st)
        return None
    return t


def _sd_bad_turn_shape(st, rnd, turn) -> bool:
    """`run_turn` 返回值不是 (reply, meta) 二元组 → 落 PAUSED 并返回 True。

    同上：形状不对必须变成「如实暂停」，而不是让解包异常冲出引擎、把状态
    留在 IN_PROGRESS。这里不猜内容，只保证状态机与盘上事实一致。
    """
    if isinstance(turn, (tuple, list)) and len(turn) == 2:
        return False
    if turn is None:
        _what = "None"
    elif isinstance(turn, (tuple, list)):
        _what = "%s(len=%d)" % (type(turn).__name__, len(turn))
    else:
        _what = type(turn).__name__
    _put_state(st, GOAL_PAUSED,
               "自续第 %d 轮的 run_turn 返回体形状不对（%s，应为 (reply, meta)），"
               "已暂停；修复回调后 /goal resume 可接着跑" % (rnd, _what))
    save_state(st)
    return True


def _sd_bad_stop(st, meta, rnd, on_event=None) -> bool:
    """这一轮的终止状态不是正常结束 → 落 PAUSED 并返回 True。

    [2026-10-13 修·真机] 服务端终局的 end 事件带 status（ok / interrupted /
    error；agent 层还会给 max_steps / handed_over / awaiting_reconnect）。
    除了 ok，其余都意味着"这一轮不是正常结束"—— 尤其 `interrupted`：用户按了
    Ctrl+C，绝不能把它变成"自动再发下一轮"。与 DSH 的 `turn/end.reason` 同口径。
    """
    _stop = str((meta or {}).get("stop") or "").strip()
    # [2026-11-08 产品策略] 命中人工判据且没拿到批准：这是"等人决定"，
    # 不是普通失败。必须落 PAUSED 并把暂停原因/选项写清楚，不能继续下一轮。
    if _stop == "needs-decision":
        _dec = dict((meta or {}).get("decision") or {})
        try:
            from ..safety.human_judgment import describe_pause
            _why = describe_pause(_dec, rnd)
        except Exception:                                       # noqa: BLE001
            _why = "第 %d 轮需要你拍板后才会继续；可 /goal resume" % rnd
        _put_state(st, GOAL_PAUSED, _why)
        try:
            _sd = st.get("selfdrive")
            if isinstance(_sd, dict):
                _sd["pending_decision"] = _dec
        except Exception:                                       # noqa: BLE001
            pass
        save_state(st)
        return True
    _STOP_BAD = ("max-tokens", "max_tokens", "length", "interrupted", "aborted",
                 "error", "max-steps", "max_steps", "handed-over", "handed_over",
                 "awaiting-reconnect", "awaiting_reconnect",
                 # [2026-11-09 新增] 宿主单轮工具调用硬闸（agent/loop.py）
                 "max-tool-calls", "max_tool_calls")
    if not (_stop and _stop not in ("ok",) and _stop in _STOP_BAD):
        return False
    if _stop in ("max-tool-calls", "max_tool_calls"):
        # [2026-11-09 新增] 单轮工具次数上限：宿主已不再执行工具，这里补
        # 停止记录 + stop 事件，停因点名"单轮工具调用上限"，不混入通用报错。
        # 先把本轮已执行的工具数记进累计，停止读数才是"出事当时"的真值。
        try:
            _hit = int((meta or {}).get("tools") or 0)
        except Exception:                                        # noqa: BLE001
            _hit = 0
        if _hit > 0:
            st["tool_calls"] = int(st.get("tool_calls") or 0) + _hit
        return _sd_stop(
            st, on_event, rnd,
            "第 %d 轮撞到单轮工具调用上限，宿主已停止继续调用工具" % rnd,
            "turn_tool_calls")
    _why = {
        "max-tokens": "上下文长度上限被截断",
        "max_tokens": "上下文长度上限被截断",
        "length": "上下文长度上限被截断",
        "interrupted": "用户中断",
        "aborted": "被中断",
        "error": "回合报错",
        "max-steps": "这一轮撞到单轮步数上限",
        "max_steps": "这一轮撞到单轮步数上限",
        "handed-over": "回合已交棒（服务重启中）",
        "handed_over": "回合已交棒（服务重启中）",
        "awaiting-reconnect": "在等重连",
        "awaiting_reconnect": "在等重连",
    }.get(_stop, _stop)
    _put_state(st, GOAL_PAUSED,
               "第 %d 轮没有正常结束（%s），已停下不再自我发送；"
               "可 /goal resume 接着跑" % (rnd, _why))
    save_state(st)
    return True


def _sd_empty_round(st, meta, last_reply, rnd) -> bool:
    """空转判定：既没正文、也没调工具 → 落 PAUSED 并返回 True。

    注意：正文为空但**调过工具**的回合不算空转 —— 那种情况常见于"只落盘不解释"，
    所以要看 tools 计数。拿不到 content_chars 时用本轮正文实际长度兜底。
    """
    try:
        _chars = int((meta or {}).get("content_chars") or 0)
        _tools = int((meta or {}).get("tools") or 0)
    except Exception:                                           # noqa: BLE001
        _chars, _tools = -1, -1
    if "content_chars" not in (meta or {}):
        # [2026-10-15 修·实跑发现] 拿不到就按 0 处理 = 把"未知"当成"零产出"：
        # 宿主注入的 run_turn（只回正文与一个空 meta）明明给出了正文，循环却
        # 在第 1 轮就落 PAUSED —— 自续直接断在第一轮（T14 实测）。
        _chars = len(str(last_reply or "").strip())
    if _chars == 0 and _tools == 0:
        _put_state(st, GOAL_PAUSED,
                   "第 %d 轮没有任何产出（没正文、也没调用工具）；"
                   "已停下，可 /goal resume 接着跑" % rnd)
        save_state(st)
        return True
    return False


def _sd_reload_after_round(st):
    """轮内工具可能已改过盘上状态：重读一次再合并，否则看不见"已达成"。"""
    _fresh = load_state()
    if isinstance(_fresh, dict) and _fresh.get("goal_id"):
        return _fresh
    return st


def _sd_note_tokens(st, rnd, meta) -> int:
    """把本轮独立用量记账（先清零该步累计，避免高水位差少记/重复加）。"""
    try:
        _tok = int((meta or {}).get("tokens") or 0)
    except Exception:                                           # noqa: BLE001
        _tok = 0
    if _tok:
        # [2026-10-13 修·真 bug] `note_step_tokens` 是"高水位差"口径，而自续每轮
        # 报的是**本轮独立用量**（不像 autopilot 的步骤报累计值）。不重置的话
        # `_step_seen[str(idx)]` 里的旧值（可能 8000）会跟本轮的 3000 相减成 0
        # —— 少记；反过来若本轮报得更大，又会把上一轮用量重复加一遍。
        st.setdefault("_step_seen", {})[str(rnd - 1)] = 0
        st["step_tokens"] = {}
        note_step_tokens(st, {"idx": rnd - 1}, _tok,
                         str((meta or {}).get("usage_source") or ""), 1)
    return _tok


def _sd_note_round(st, rnd, meta) -> int:
    """轮末记账：token + 工具调用次数；成功轮把连续失败计数清零。

    [2026-11-09 新增·自主动作硬护栏] `tool_calls` 是**单会话累计**口径：
    每轮只加 meta["tools"]（宿主实测的本轮工具调用数），拿不到就按 0，
    绝不估算。轮末 `_sd_round_tail` 会立刻用 guard.check 复查该上限。
    """
    _tok = _sd_note_tokens(st, rnd, meta)
    _raw_tools = (meta or {}).get("tools", None)
    try:
        _tools = int(_raw_tools) if _raw_tools is not None else -1
    except Exception:                                           # noqa: BLE001
        _tools = -1
    if _tools > 0:
        st["tool_calls"] = int(st.get("tool_calls") or 0) + _tools
    # [2026-11-09 新增·实跑审计 H10] 连续零工具轮次计数。
    # 只认宿主**明确上报**的 tools 字段：缺失/不可解析视为"未知"（-1），
    # 既不清零也不累加 —— 拿不到读数就不该凭空判人空转。
    if _tools >= 0:
        _sd_cur = _selfdrive_of(st)
        _sd_cur["zero_tool_streak"] = (
            int(_sd_cur.get("zero_tool_streak") or 0) + 1 if _tools == 0 else 0)
        st["selfdrive"] = _sd_cur
    st["consec_fails"] = 0
    return _tok


def _sd_record_round(rid, rnd, meta, last_reply, runlog, tok) -> None:
    """每轮往 run 账本与 runlog 各记一条（用量只记本轮独立值，拿不到就不记）。"""
    # [2026-10-18 补·长跑压测发现] 原来只写 ledger 的 manifest，每轮用量一条没记 ——
    # `run_summary.tokens_recorded` 恒为 0、`verified_budget_claim` 永远无法验证。
    if rid and tok:
        try:
            from . import ledger as _led_r
            _led_r.record_step(rid, {
                "step_id": rnd, "attempt": 1, "phase": "round",
                "step_title": "第 %d 轮" % rnd,
                "total_tokens": tok,
                "usage_source": str((meta or {}).get("usage_source") or ""),
                "status": "done",
                "note": str(last_reply or "")[:200],
                "ended_at": time.time(),
            })
        except Exception as _e_led:                             # noqa: BLE001
            _qnote(_e_led, "goal_mode/engine.py:run_selfdrive:ledger-step")
    # runlog：逐轮明细（哈希链）。用量字段与上面 ledger 同源，不另算。
    if runlog is not None:
        try:
            runlog.step("step_done", {
                "idx": rnd, "title": "第 %d 轮" % rnd, "status": "done",
                "tokens": tok,
                "tokens_in": (meta or {}).get("prompt_tokens"),
                "tokens_out": (meta or {}).get("completion_tokens"),
                "elapsed_s": (meta or {}).get("elapsed_s"),
                "attempts": 1,
                # 总量是 provider 报的真实值，只是没有 in/out 拆分 -> 别标成估算
                "est": False,
            })
        except Exception as _e_rl2:                             # noqa: BLE001
            _qnote(_e_rl2, "goal_mode/engine.py:run_selfdrive:runlog-step")


def _sd_handle_done(st, sd, rnd, claim, on_event) -> str:
    """处理完成声明：证据核查 → 驳回继续 / 连续 3 次落 PAUSED / 达成收工。

    返回 "continue"（驳回后继续跑）或 "break"（已达成本次运行结束）。
    """
    # [2026-10-13 补·真机实测] **完成只认盘上证据**（这一版自续原来零验证：
    # 模型调一次 goal_done 就算达成，正文里说什么都算数）。核查不通过就
    # 驳回这次声明、把缺口写进下一轮开头，继续跑（不误判、也不放行空话）。
    _verified, _missing = _verify_selfdrive_claim(st)
    if _missing:
        # [2026-10-18 修·工程级缺口] **同一批缺口不许无限重试**。
        # 原来"声称了但盘上没有"没有任何次数上限：模型每轮都可以再声称一次
        # 同一批不存在的路径，引擎就一轮轮驳回 → 一直烧到 max_rounds（默认 20）
        # 才罢休 —— 每轮都是真金白银，而人早就该被叫醒了。
        # 现在按**缺口签名**计连续次数：同一个签名连续出现 3 次就落 PAUSED
        # 并说清"已停止重试、要人工确认"；缺口变了就重新计数（换方向不误杀）。
        _sig = "|".join(sorted(str(x) for x in _missing))
        if str(sd.get("last_missing_sig") or "") == _sig:
            _streak = int(sd.get("claim_reject_streak") or 0) + 1
        else:
            _streak = 1
        sd["last_missing_sig"] = _sig
        sd["claim_reject_streak"] = _streak
        _MAX_REJECT = 3
        sd["verify_gap"] = (
            "你声称达成的产出物里，这些在盘上**不存在**：%s。"
            "要么把它们真的落盘（并写清路径），要么别声称达成；"
            "确实做不到就把卡点说清楚。" % "、".join(str(x)[:120] for x in _missing))
        sd["done_claimed"] = ""
        sd["done_outputs"] = []
        # 每次驳回都重新给一次"请补证据"的机会（evidence_asked 复位），
        # 否则第二次声明会直接判 blocked、连提示都没有。
        sd["evidence_asked"] = False
        sd["evidence_blocked"] = False
        _unk = [p for p in (sd.get("outputs_expected") or []) if p not in _missing]
        sd["outputs_expected"] = _unk[-20:]
        st["selfdrive"] = sd
        note(st, "selfdrive_claim_rejected", sd["verify_gap"][:200])
        _sd_emit(on_event, "note", {
            "text": "完成声明被驳回（连续 %d 次）：%s"
                    % (_streak, sd["verify_gap"][:200])})
        if _streak >= _MAX_REJECT:
            _why = ("同一批声称的产出物连续 %d 次都不在盘上（%s）。"
                    "已停止重试，不把预算耗在同一个无法核实的声明上；"
                    "确认文件真的落盘后可用 /goal resume 继续。"
                    % (_streak, "、".join(str(x)[:100] for x in _missing)))
            # [2026-11-09 统一] 走同一条停止通道：PAUSED + 可检索记录 + stop 事件。
            _sd_stop(st, on_event, rnd, _why, "claim_reject_limit")
            return "break"
        save_state(st)
        return "continue"
    if _verified:
        sd["outputs_done"] = list(dict.fromkeys(
            list(sd.get("outputs_done") or []) + list(_verified)))
    sd["verify_gap"] = ""
    sd["armed"] = False          # 已达成：不再自续（resume 也无目标可跑）
    st["selfdrive"] = sd
    # [2026-10-13 修·审计发现] 这里原来直接落 COMPLETED —— 但自续跑到这一步时
    # 状态往往是 PAUSED（轮数用尽/被 stop 过再 resume），而转移表里
    # **PAUSED -> COMPLETED 是非法边**（只允许 PAUSED->IN_PROGRESS/FAILED）。
    # 于是 `_put_state` 每次都会走"坏转移"安全网：history 记 bad_transition、
    # 终端上屏"状态机告警"、然后 force 落盘 —— 把真实的转移错误降级成噪音。
    # 现在按状态机认可的路径走：需要时先回 IN_PROGRESS 再 COMPLETED。
    try:
        if str(st.get("state") or "") == GOAL_PAUSED:
            _put_state(st, GOAL_IN_PROGRESS, "续跑后达成")
    except Exception as _e_tr:                                  # noqa: BLE001
        _qnote(_e_tr, "goal_mode/engine.py:run_selfdrive:resume-then-done")
    _put_state(st, GOAL_COMPLETED,
               "目标达成（第 %d 轮调用了 goal_done）：%s" % (rnd, claim[:160]))
    save_state(st)
    return "break"


def _sd_round_tail(st, sd, rnd, last_reply, on_event) -> bool:
    """轮末收尾：先复查硬上限，再处理「无下一步」缺口语义，最后发 step_done。

    [2026-11-09 新增·自主动作硬护栏] 轮末必须**立刻**复查一次 guard：
    单会话工具次数、token、挂钟时间都可能在本轮越线，等到下一轮轮前才查
    会多跑一轮（真实花钱的一轮）。这里查中即停，且停因/读数进停止记录。
    """
    _post = guard.check(st)
    if _post:
        return _sd_stop(st, on_event, rnd, _post, _sd_gate_name(st, _post))
    # [2026-11-09 新增·实跑审计 H10] 连续 N 轮零工具调用即停。
    # 旧行为要等 max_rounds（默认 20）跑满，空转剧本白烧 20 轮；
    # 这里按宿主上报的 tools 计数，**恰好在第 N 轮**触发（N 可配，默认 2）。
    _idle = int(sd.get("zero_tool_streak") or 0)
    _idle_lim = selfdrive_idle_rounds()
    if _idle >= _idle_lim:
        return _sd_stop(
            st, on_event, rnd,
            _t("goal.gate.no_tool_rounds", rounds=_idle, limit=_idle_lim),
            "no_tool_rounds")
    if not sd["next_step"]:
        # 这一轮既没宣告达成、结尾也没写「下一步」—— 两种可能：模型答了别的
        # （多半没在推进）或这一轮被截断了。**只有**"上一次声明被驳回"时才是
        # 明确证据（说明它连自己在补什么都说不清了），此时停而不是空转。
        if str(sd.get("verify_gap") or "").strip():
            _put_state(st, GOAL_PAUSED,
                       "第 %d 轮既没写出下一步、又还挂着被驳回的完成声明；"
                       "已停下（避免每轮自续空转），可用 /goal resume 接着跑" % rnd)
            save_state(st)
            return True
    else:
        # 写出了下一步 = 它知道在往哪走：清掉上一轮的缺口提示，免得那句
        # "声明被驳回"一直挂在后面每一轮的 prompt 开头。
        sd["verify_gap"] = ""
        st["selfdrive"] = sd
    save_state(st)
    _sd_emit(on_event, "step_done", {"idx": rnd - 1, "round": rnd,
                                     "title": "第 %d 轮" % rnd,
                                     "result": last_reply[:4000],
                                     "next_step": sd["next_step"]})
    return False


def _sd_finalize(st, rid, runlog, rounds_done) -> None:
    """收口：ledger.end_run（合计/预算声明校验）+ runlog.run_end（哈希链 manifest）。"""
    try:
        from . import ledger as _led
        _led.end_run(rid, state=str(st.get("state") or ""),
                     reason=str(st.get("reason") or ""),
                     totals={"tokens": int(st.get("tokens") or 0),
                             "steps_executed": int(st.get("steps_executed") or 0),
                             "selfdrive_rounds": rounds_done,
                             "verified_budget_claim": _led.verified_budget_claim(rid)})
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "goal_mode/engine.py:run_selfdrive:end")
    # runlog 收口：写 run_end（含 per-run 合计）并落 manifest（整文件 sha256 + 链尾），
    # 之后就能用 `runlog.verify(path)` 离线校验这份日志没被改过。
    if runlog is not None:
        try:
            runlog.run_end(state=str(st.get("state") or ""),
                           reason=str(st.get("reason") or ""),
                           status=("done" if st.get("state") == GOAL_COMPLETED
                                   else "paused"))
        except Exception as _e_rle:                             # noqa: BLE001
            _qnote(_e_rle, "goal_mode/engine.py:run_selfdrive:runlog-end")
