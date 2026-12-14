"""单机自编排层：目标理解 -> 任务规划 -> 执行循环 -> 验收 -> 反思/重规划。

设计口径（与 `.trae/specs/agent-runtime-v2.md` §5.3 一致）：

  · **默认策略**：`XLLY_SELF_ORCHESTRATION=off|auto|force`（或
    `config.toml` 的 `[agent].self_orchestration`）显式覆盖。未显式配置时：
    便携 `<盘根>/data` 根（启动器）默认 `auto`；库/测试的临时数据根默认
    `off`，保证既有行为不变。简单问答仍走 react，复杂任务才自编排。
  · **入口接线**：内核在 `agent/loop.run_agent` 里统一分流，所有入口
    （CLI/TUI/Web/MCP/队列/远程任务）都经过它；`routes_chat` 只对模式前缀
    `/plan /team /goal` 与带图片的回合传 `orchestrate=False` 跳过。
  · **不是第二套 ReAct**：每个步骤都调用现有 `agent.loop.run_agent`；本模块只
    负责拆步骤、串依赖、验收、失败修复、汇总，不复制工具循环。
  · **复用旧组件**：`goal_mode.engine.understand()` 做目标理解，
    `arch/verifiers` 做确定性验收，`agent.loop.run_agent` 做执行，
    `goal_mode.state.atomic_write_json` 做运行记录落盘。
  · **不假装成功**：没有可执行验收标准时 verdict=unknown，步骤状态记为
    `unverified`（独立于 done/failed 的第三档），最终摘要必须写“未验证”；
    步骤失败/依赖阻塞/异常都如实写进结果，不冒充完成。
  · **可注入**：planner / loop_runner / verifier_runner 都可注入，离线测试
    不需要模型、不需要网络。
  · **并行度参数化（T3d）**：统一派发开启时 P = min(就绪步骤, 可用对端 + 1)；
    对端进线程、本地只走主线程；`queued` 如实记排队，绝不本地重跑去重复执行。
  · **已知边界**：这一版仍受进程级 STATE 影响；并发回合的彻底隔离要等
    Runtime v2 的 TurnContext 落地。默认 off 时不会触发这条路径。

对外：
    mode()                     当前模式 off/auto/force
    is_complex(task)           是否值得自编排（纯启发式）
    complex_reason(task)       判定原因（命中/未命中哪条线索，便于解释“为什么没拆”）
    should_take_over(task)     入口是否应交给自编排（含递归保护）
    run_self_orchestrated(...) 跑一次自编排，返回结构化结果
"""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import os
import re
import socket
import threading
import time
import uuid

from ..quiet import note as _qnote

MODE_ENV = "XLLY_SELF_ORCHESTRATION"
DEFAULT_MODE = "off"
VALID_MODES = ("off", "auto", "force")

#: 同一线程里自编排调用 run_agent 时，避免入口再次接管（递归保护）。
_RUN = threading.local()

#: auto 模式的复杂度线索。刻意保守：宁可漏判（走普通 react），
#: 也不要把一句闲聊套进“目标理解 + 拆步骤”的额外模型调用。
_COMPLEX_HINTS = (
    "先", "然后", "步骤", "计划", "方案", "实现", "修复", "测试", "验证",
    "重构", "迁移", "部署", "排查", "设计", "调研", "端到端", "文件",
    "代码", "项目", "架构", "验收", "产物",
)
#: 编号清单线索（[2026-11-07] 修：旧判据 `^\s*\d+[.)、]\s+` 要求“编号后必须有
#: 空格”，于是最典型的 `1.建目录\n2.写文件` 反而判不出来。现在拆成两类：
#:   · 行首编号项：1. / 1．/ 1) / 1） / 1、 / （1） / ①，编号后可以没有空格；
#:   · 行内编号项：（1）/ ①，必须出现在行首、空白或标点之后，且至少 2 项
#:     （`把（1）和（2）对比一下` 这种正文夹注不算清单）。
#: 仍然不是“见数字就拆”：
#:   · 数字必须带编号符号（. 、 ) ） 或圈号），裸数字不算；
#:   · `1.5` / `2026.11.07` 这类小数、日期不命中（点号后紧跟数字，
#:     且编号只认 1~3 位）；
#:   · 行内编号要成组出现（>=2 项），单个编号不构成清单。
_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
_NUM_LINE = re.compile(
    r"^[ \t]*(?:"
    r"\d{1,3}[.．](?!\d)\s*(?=\S)"                  # 1.建目录 / 1. 建目录（排除 1.5）
    r"|\d{1,3}[、)）](?!\d)\s*(?=\S)"               # 1、建目录 / 1)建目录（排除 1、2、3）
    r"|[（(]\d{1,3}[）)]\s*(?=\S)"                  # （1）建目录
    r"|[" + _CIRCLED + r"]\s*(?=\S)"                # ①建目录
    r")", re.M)
_NUM_INLINE = re.compile(
    r"(?:^|(?<=[ \t\u3000，,；;。：:、]))"
    r"(?:[（(]\d{1,3}[）)]|[" + _CIRCLED + r"])\s*(?=\S)", re.M)

#: 判定结论前缀（complex_reason 的返回值口径，is_complex 直接据此判真伪）。
_TAKE = "接管"
_SKIP = "不接管"


# ── 模式与入口判断 ─────────────────────────────────────────

def _portable_default_mode() -> str:
    """没有显式配置时的默认：便携 data 根 -> auto；库/测试 -> off。

    为什么这样分：
      · `启动-Windows.bat`（以及 Linux/macOS/Termux 启动器）最终都走
        `xlly.bat/xlly.sh` -> Python，并把 `XLLY_DATA` 指到 `<盘根>/data`。
        这时 agent 是“用户正在用的那个内核”，默认 auto 才符合“自编排是内核”。
      · 库调用与测试通常把 `XLLY_DATA` 指到临时沙箱；默认 off，保证
        `run_agent` 的既有行为逐字节不变，不让自编排偷偷触发模型调用。
    """
    try:
        from .. import config
        root = str(getattr(config, "ROOT_DIR", "") or "")
        if not root:
            return "off"
        # self_orchestration.py -> agent -> xlly_harness -> xlly-harness -> 盘根
        repo = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))))
        portable = os.path.join(repo, "data")
        if os.path.normcase(os.path.realpath(root)) == \
                os.path.normcase(os.path.realpath(portable)):
            return "auto"
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:portable-default")
    return "off"


def _cfg_mode():
    """读模式：环境变量 > config.toml 的 [agent].self_orchestration > 场景默认。"""
    raw = os.environ.get(MODE_ENV)
    if raw is None:
        raw = None
        try:
            from .. import config
            cfg = getattr(config, "CFG", None)
            sec = (cfg.get("agent") or {}) if isinstance(cfg, dict) else {}
            raw = sec.get("self_orchestration")
        except Exception as _e:                                   # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:mode-config")
    if raw is None:
        raw = _portable_default_mode()
    v = str(raw if raw is not None else DEFAULT_MODE).strip().lower()
    if v in ("1", "true", "on", "yes"):
        v = "force"
    if v in ("0", "false", "no", ""):
        v = "off"
    return v if v in VALID_MODES else DEFAULT_MODE


def mode() -> str:
    """当前自编排模式（off/auto/force）。"""
    return _cfg_mode()


def _clue_at(text: str, m) -> str:
    """取命中处到行尾的一小段，只用于解释“命中哪条线索”，不影响判定。"""
    return text[m.start():].splitlines()[0][:14].strip()


def complex_reason(task) -> str:
    """返回复杂度判定原因：`接管：…` / `不接管：…`（[2026-11-07] 新增）。

    为什么要有它：`is_complex` 原来只回 bool，事后翻日志只能看到“没接管”，
    说不出是长度不够、没编号、还是线索只命中 1 个 —— 拆解闸门调错时无法解释。
    现在把**命中哪条线索**一起返回，报告/日志直接引用即可。
    """
    t = str(task or "").strip()
    if not t:
        return "%s：空输入" % _SKIP
    if len(t) >= 120:
        return "%s：长文本 %d 字（>=120）" % (_TAKE, len(t))
    lines = list(_NUM_LINE.finditer(t))
    inline = list(_NUM_INLINE.finditer(t))
    if len(lines) >= 2:
        return "%s：编号清单（行首 %d 项，首项「%s」）" % (
            _TAKE, len(lines), _clue_at(t, lines[0]))
    if len(inline) >= 2:
        return "%s：编号清单（行内 %d 项，如「%s」「%s」）" % (
            _TAKE, len(inline), _clue_at(t, inline[0]), _clue_at(t, inline[1]))
    if lines:
        return "%s：编号清单（行首 1 项，首项「%s」）" % (
            _TAKE, _clue_at(t, lines[0]))
    hints = [h for h in _COMPLEX_HINTS if h in t]
    if len(hints) >= 2:
        return "%s：动作线索 %d 个（%s）" % (_TAKE, len(hints), "、".join(hints))
    return "%s：长度 %d<120、无编号清单、动作线索 %d 个%s" % (
        _SKIP, len(t), len(hints),
        ("（" + "、".join(hints) + "）") if hints else "")


def is_complex(task) -> bool:
    """auto 模式的复杂度判断（纯启发式，不调模型）。

    [口径] 这是“值不值得多花一次目标理解调用”的判断，不是任务难度评估：
      · 很长（>=120 字）或带编号清单 -> 复杂；
      · 命中 >=2 个动作线索（先/然后/实现/修复/测试/验收…）-> 复杂；
      · 其余（闲聊、单问单答）-> 不接管。

    [2026-11-07] 判定依据统一走 `complex_reason()`，两者不会各说一套；
    需要解释“为什么没拆”时调用 `complex_reason(task)`。
    """
    return complex_reason(task).startswith(_TAKE + "：")


def _running() -> bool:
    return bool(getattr(_RUN, "active", False))


def should_take_over(task) -> bool:
    """入口是否应交给自编排。递归调用时永远返回 False。"""
    if _running():
        return False
    m = mode()
    if m == "off":
        return False
    if m == "force":
        return bool(str(task or "").strip())
    return is_complex(task)


# ── 小工具 ─────────────────────────────────────────────────


def _as_list(v, cap: int = 12) -> list:
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    out = []
    for x in v:
        s = str(x or "").strip()
        if s and s not in out:
            out.append(s)
        if len(out) >= cap:
            break
    return out


#: 这些自编排事件同时发一条 note，让现有 CLI/TUI 立刻能看到进度；
#: 自定义事件留给后续 TurnDispatcher/WebUI 做结构化渲染。
_NOTE_EVENTS = {
    "self_orchestration_start", "self_orchestration_plan",
    "self_orchestration_step_start", "self_orchestration_step_done",
    "self_orchestration_step_blocked", "self_orchestration_verify",
    "self_orchestration_replan",
}


def _emit(hook, event: str, data: dict):
    """把事件交给前端；失败只记账，不阻断。"""
    if not hook:
        return
    payload = data if isinstance(data, dict) else {"text": str(data)}
    try:
        hook(event, payload)
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:emit")
    if event in _NOTE_EVENTS and payload.get("text"):
        try:
            hook("note", {"text": str(payload.get("text"))})
        except Exception as _e:                                   # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:emit-note")


def _recent_context(history, limit: int = 4) -> str:
    """把最近几条 user/assistant 文本压成“目标理解”的背景。"""
    rows = []
    for m in reversed(history or []):
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "")
        if role not in ("user", "assistant"):
            continue
        if m.get("tool_calls"):
            continue
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(str(x.get("text") or "") for x in c
                         if isinstance(x, dict))
        text = str(c or "").strip()
        if not text:
            continue
        rows.append("%s：%s" % ("用户" if role == "user" else "助手", text[:300]))
        if len(rows) >= max(1, int(limit or 1)):
            break
    return "\n".join(reversed(rows))


def _trace_enabled() -> bool:
    """编排级 trace/journal 开关：环境变量 XLLY_TRACE 或 [agent].trace。默认关。"""
    raw = os.environ.get("XLLY_TRACE")
    if raw is None:
        try:
            from .. import config
            cfg = getattr(config, "CFG", None)
            sec = (cfg.get("agent") or {}) if isinstance(cfg, dict) else {}
            raw = sec.get("trace")
        except Exception as _e:                                   # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:trace-config")
            raw = None
    if raw is None:
        return False
    return str(raw).strip().lower() in ("1", "true", "on", "yes", "auto")


def _dispatch_enabled() -> bool:
    """T3 统一派发开关：默认开；显式 0/false 走 off 分支（core.dispatch.call_loop）。

    这不是第二套架构——同一内核六环，只是“执行者”从直接调 loop
    换成 `core.dispatch`。旧路径保留作一键回滚，不是长期并存。
    """
    raw = os.environ.get("XLLY_UNIFIED_DISPATCH")
    if raw is None:
        try:
            from .. import config
            cfg = getattr(config, "CFG", None)
            sec = (cfg.get("agent") or {}) if isinstance(cfg, dict) else {}
            raw = sec.get("unified_dispatch")
        except Exception as _e:                                   # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:dispatch-config")
            raw = None
    if raw is None:
        return True
    return str(raw).strip().lower() in ("1", "true", "on", "yes", "auto")


def _parallelism(workers, dispatch_on: bool) -> int:
    """这一批的并行度上限：关闭统一派发时固定 1；开启时 = 可用对端 + 本地。"""
    if not dispatch_on:
        return 1
    try:
        from ..core import dispatch as _D
        return max(1, int(_D.parallelism(workers) or 1))
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:parallelism")
        return 1


def _record_dispatch(step: dict, idx: int, p: int = 1,
                     enabled: bool = False) -> None:
    """派发事件入账（T2 kind=dispatch）：谁做的、并行度多少、有没有排队。"""
    _journal("dispatch", {
        "idx": idx,
        "title": step.get("title") or "",
        "worker": step.get("worker") or "",
        "parallelism": max(1, int(p or 1)),
        "queued": bool(step.get("queued")),
        "lease_id": step.get("lease_id") or "",
        "idem_key": step.get("idem_key") or "",
    }, span="dispatch", enabled=enabled)


def _journal(kind: str, payload: dict = None, evidence: list = None,
             span: str = "", enabled: bool = False) -> int:
    """写一条编排事件；失败返回 -1，绝不影响主流程。"""
    if not enabled:
        return -1
    try:
        from ..protocol import journal as _J
        return _J.append(kind, payload, span=span, evidence=evidence)
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:journal")
        return -1


@contextlib.contextmanager
def _trace_span(name: str, enabled: bool = False):
    """给 plan/execute/verify 套一个 span；关闭时是纯 no-op。"""
    if not enabled:
        yield
        return
    try:
        from ..observe import trace as _T
        cm = _T.span(name)
    except Exception:                                            # noqa: BLE001
        yield
        return
    with cm:
        yield


def _usage_snapshot() -> dict:
    try:
        from ..state import usage_snapshot
        return usage_snapshot()
    except Exception:                                            # noqa: BLE001
        return {"prompt": 0, "completion": 0, "total": 0, "calls": 0}


def _usage_delta(before: dict, after: dict) -> dict:
    out = {}
    try:
        for k in ("prompt", "completion", "total", "calls"):
            out[k] = int(after.get(k) or 0) - int(before.get(k) or 0)
    except Exception:                                            # noqa: BLE001
        return {}
    return out if int(out.get("total") or 0) > 0 else {}


def _turn_budget() -> int:
    """[2026-10-25 省 token 架构] 本轮总预算（0=关）。

    每一步都是一次独立的 `run_agent`，各步自带预算会把总账乘上步数；
    自编排层必须按**本轮累计用量**统一收口，否则「省 token」在 P>1 时反过来
    更贵（架构菜单实测：倍数≈调用数）。
    """
    try:
        from .. import config as _C
        return max(0, int(getattr(_C, "TURN_TOKEN_BUDGET", 0) or 0))
    except Exception:                                            # noqa: BLE001
        return 0


def _used_tokens(before: dict) -> int:
    """本轮已用 token（拿不到记账时返回 0 —— 宁可不拦，也不能凭空拦）。"""
    try:
        d = _usage_delta(before, _usage_snapshot())
        return int(d.get("total") or 0)
    except Exception:                                            # noqa: BLE001
        return 0


# ── 规划 ───────────────────────────────────────────────────

def _normalize_steps(raw_steps, goal: str) -> list:
    """把 understand/plan 的输出归一成步骤表（复用 autopilot 的字段口径）。"""
    steps = []
    for i, s in enumerate(raw_steps or []):
        if not isinstance(s, dict):
            continue
        dep = s.get("depends_on") or []
        if not isinstance(dep, list):
            dep = []
        dep = [int(d) for d in dep
               if isinstance(d, (int, float)) and 0 <= int(d) < i]
        row = {
            "idx": len(steps),
            "title": str(s.get("title") or ("步骤%d" % (i + 1)))[:60],
            "task": str(s.get("task") or s.get("title") or "").strip(),
            "role": str(s.get("role") or "general"),
            "depends_on": dep,
            "acceptance_criteria": _as_list(
                s.get("acceptance_criteria") or s.get("acceptance"), 6),
            "outputs": _as_list(s.get("outputs") or s.get("output_files"), 12),
            "write_scopes": _as_list(s.get("write_scopes"), 12),
            # [R3.1] 步骤级能力需求：仅作派发筛选提示，不改名、不强制；
            # 留空/缺失 = 任意对端（含本地）都可承接。
            "required_caps": _as_list(s.get("required_caps"), 12),
            "status": "pending",
            "result": "",
            "error": "",
            "attempts": 0,
            "verdict": None,
            "evidence": [],
        }
        ver = s.get("verifiers")
        if isinstance(ver, list) and ver:
            row["verifiers"] = [v for v in ver if isinstance(v, dict)][:5]
        steps.append(row)
    if not steps:
        steps = [{
            "idx": 0, "title": (goal or "任务")[:40], "task": goal,
            "role": "general", "depends_on": [], "acceptance_criteria": [],
            "outputs": [], "write_scopes": [], "required_caps": [],
            "status": "pending",
            "result": "", "error": "", "attempts": 0, "verdict": None,
            "evidence": [],
        }]
    return steps


def _plan(goal: str, context: str, planner=None) -> dict:
    """目标理解 + 拆步骤。默认复用 goal_mode.engine.understand()。"""
    raw = None
    reason = ""
    try:
        if callable(planner):
            try:
                raw = planner(goal, context)
            except TypeError:
                raw = planner(goal)
        else:
            from ..goal_mode import engine as _GE
            raw = _GE.understand(goal, context=context)
    except Exception as e:                                       # noqa: BLE001
        reason = "%s: %s" % (type(e).__name__, e)
        raw = None

    if isinstance(raw, list):
        raw = {"steps": raw}
    if not isinstance(raw, dict):
        raw = {}
    if raw.get("ok") is False:
        reason = str(raw.get("reason") or reason or "目标理解失败")
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        reason = reason or "没有拆出步骤"
    return {
        "understanding": raw.get("understanding") if isinstance(
            raw.get("understanding"), dict) else {},
        "steps": _normalize_steps(raw_steps, goal),
        "fallback": not bool(raw_steps),
        "reason": reason,
    }


def _route_hint(features: dict) -> str:
    """R4 · T5 路由接线：只给**建议**策略，绝不直接改执行路径（见 _plan/_prep_step）。

    缺 verifier 的策略会被 catalog.route 硬退回 react；这里只是把建议写进
    plan/step 的 `strategy_hint` 与 journal，供观测与后续人工/自动化决策参考。
    """
    try:
        from ..arch import catalog as _CAT
        return str(_CAT.route(features if isinstance(features, dict) else {}) or "react")
    except Exception:                                            # noqa: BLE001
        return "react"


def _topo_order(steps: list) -> list:
    """按 depends_on 做稳定拓扑排序；检测到环就退回原顺序（不假装有顺序）。"""
    n = len(steps)
    state = [0] * n
    out = []

    def visit(i):
        if state[i] == 1:
            raise ValueError("dependency-cycle")
        if state[i] == 2:
            return
        state[i] = 1
        for d in steps[i].get("depends_on") or []:
            if 0 <= int(d) < n:
                visit(int(d))
        state[i] = 2
        out.append(i)

    try:
        for i in range(n):
            visit(i)
        return out
    except Exception:                                            # noqa: BLE001
        return list(range(n))


def _scope_of(step: dict) -> set:
    """一步的写作用域：显式 write_scopes 优先，outputs 也算（设计 §4.2）。"""
    out = set()
    for key in ("write_scopes", "outputs"):
        for x in step.get(key) or []:
            s = str(x or "").strip().replace("\\", "/")
            if s and not s.startswith("-"):
                # normcase 在 Windows 会把 / 换成 \，所以要再换回来；
                # 统一 casefold 是为了 macOS 默认大小写不敏感卷，宁可多串行也不并发写。
                out.add(os.path.normcase(s).replace("\\", "/").casefold())
    return out


def _scope_conflict(a: set, b: set) -> bool:
    """同路径或目录/子路径互相包含都算冲突。"""
    for x in a:
        for y in b:
            if x == y:
                return True
            xd, yd = x.rstrip("/") + "/", y.rstrip("/") + "/"
            if xd.startswith(yd) or yd.startswith(xd):
                return True
    return False


def _batch_ready(ready: list, steps: list, cap: int) -> list:
    """按写作用域选就绪批：同一批不许两个步骤写同一路径/目录。"""
    limit = max(1, int(cap or 1))
    chosen, used = [], []
    for idx in ready or []:
        sc = _scope_of(steps[idx])
        if any(_scope_conflict(sc, u) for u in used):
            continue
        chosen.append(idx)
        used.append(sc)
        if len(chosen) >= limit:
            break
    return chosen


# ── 执行 ───────────────────────────────────────────────────


def _step_prompt(goal: str, step: dict, i: int, n: int, prior: list) -> str:
    """把一步变成自包含指令（远端/独立上下文也能照着干）。"""
    lines = [
        "【单机自编排 · 第 %d/%d 步】" % (i + 1, n),
        "总目标：%s" % goal,
        "本步任务：%s" % step.get("task", ""),
    ]
    ac = step.get("acceptance_criteria") or []
    if ac:
        lines.append("本步验收：%s" % "；".join(str(x) for x in ac))
    outs = step.get("outputs") or []
    if outs:
        lines.append("本步产出：%s" % "、".join(str(x) for x in outs))
    scopes = step.get("write_scopes") or []
    if scopes:
        lines.append("本步写作用域：%s（只改这里，别碰其他路径）"
                     % "、".join(str(x) for x in scopes))
    if prior:
        lines.append("前序结果（供参考，不要重复劳动）：")
        for x in prior[-3:]:
            lines.append("- %s" % str(x)[:500])
    lines.append(
        "要求：直接执行；结束时用紧凑中文交代做了什么、结果如何、遇到的问题和遗留。"
        "不要复述计划，也不要在没有证据时宣布完成。")
    return "\n".join(lines)


def _run_step(step, goal, i, n, prior, history, hook, interactive, model,
              loop_runner, max_steps, check_inbox, workers=None,
              dispatch_on=False, trace_id="") -> str:
    _emit(hook, "self_orchestration_step_start", {
        "text": "第 %d/%d 步：%s" % (i + 1, n, step.get("title") or ""),
        "idx": i, "title": step.get("title") or "",
    })
    prompt = _step_prompt(goal, step, i, n, prior)
    step.pop("evidence", None)          # 每次尝试从头收证据，不继承上一轮
    step.pop("queued", None)
    step.pop("queue_note", None)
    try:
        if dispatch_on:
            from ..core import dispatch as _D
            if not step.get("task_id"):
                step["task_id"] = "so-%s-%s" % (trace_id or "local", i)
            ctx = {
                "goal": goal, "history": history, "hook": hook,
                "interactive": interactive, "model": model,
                "max_steps": max_steps, "check_inbox": check_inbox,
                "loop_runner": loop_runner,
                "trace_id": trace_id or step.get("trace_id") or "",
                "task_id": step["task_id"],
            }
            res = _D.dispatch(
                {"idx": i, "title": step.get("title") or "",
                 "task": step.get("task") or "", "prompt": prompt,
                 "task_id": step["task_id"]},
                workers=workers, ctx=ctx)
            if res.get("ok"):
                out = str(res.get("result") or "")
            elif res.get("queued"):
                # 排队不是失败：如实记 queued，绝不本地重跑造成重复执行。
                out = ""
                step["queued"] = True
                step["queue_note"] = str(res.get("error") or "已排队，等对端回传")
            else:
                out = "[失败] 派发失败：%s" % (res.get("error") or "没有可用 worker")
            step["worker"] = str(res.get("worker") or "")
            step["lease_id"] = str(res.get("lease_id") or "")
            step["idem_key"] = str(res.get("idem_key") or "")
            if res.get("degraded"):
                # 远端失联、本地兜底：必须明说，不能把本机单跑说成分布式成功。
                step["degraded"] = True
                step["degraded_from"] = list(res.get("degraded_from") or [])
                step["degrade_notice"] = str(res.get("notice") or "")
                _emit(hook, "self_orchestration_note", {
                    "text": step["degrade_notice"], "idx": i,
                    "peers": step["degraded_from"],
                })
            if res.get("evidence"):
                # 对端证据也统一压成 cmd+out，不能只信它自己的字段名。
                step["evidence"] = [_evidence_item(x)
                                    for x in (res.get("evidence") or [])]
        else:
            # [2026-10-27 单一口径] 旧 `_call_loop` 与 `core.dispatch.call_loop`
            # 是同一套 kwargs 注入；这里直接复用后者，避免两份实现漂移，
            # 也为 G7 通过后最终删除回滚分支做准备（行为不变）。
            from ..core import dispatch as _D
            out = _D.call_loop(loop_runner, prompt, {
                "history": history, "hook": hook,
                "interactive": interactive, "model": model,
                "max_steps": max_steps, "check_inbox": check_inbox,
            })
    except KeyboardInterrupt:
        raise
    except Exception as e:                                       # noqa: BLE001
        out = "[失败] %s: %s" % (type(e).__name__, e)
    _emit(hook, "self_orchestration_step_done", {
        "text": "第 %d/%d 步完成：%s" % (i + 1, n, str(out)[:160]),
        "idx": i, "title": step.get("title") or "",
    })
    return out


# ── 验收 ───────────────────────────────────────────────────

def _verifiers_for_step(step: dict, goal: str, cwd: str) -> list:
    """一步的校验器：显式优先；否则 outputs 逐个 file_exists + 任务线索推断。"""
    out = []
    explicit = step.get("verifiers")
    if isinstance(explicit, list):
        out.extend([v for v in explicit if isinstance(v, dict)])
    for p in step.get("outputs") or []:
        s = str(p or "").strip()
        if s and not s.startswith("-") and len(s) <= 200:
            out.append({"kind": "file_exists", "path": s, "why": "步骤产出"})
    try:
        from ..arch import verifiers as _V
        text = str(step.get("task") or "") + "\n" + "\n".join(
            str(x) for x in (step.get("acceptance_criteria") or []))
        out.extend(_V.infer_verifiers(text, cwd or ""))
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:infer-verifiers")

    seen, dedup = set(), []
    for v in out:
        key = (str(v.get("kind") or ""), str(v.get("path") or ""),
               str(v.get("pattern") or ""), str(v.get("cmd") or ""))
        if key in seen:
            continue
        seen.add(key)
        dedup.append(v)
    return dedup[:5]


def _with_specs(results, specs) -> list:
    """把 verifier 的 cmd/path/pattern 补进结果，证据里才有“命令”可查。"""
    rs = list(results or [])
    ss = list(specs or [])
    out = []
    for i, r in enumerate(rs):
        if isinstance(r, dict) and i < len(ss) and isinstance(ss[i], dict):
            r = dict(r)
            for k in ("cmd", "path", "pattern"):
                if not r.get(k) and ss[i].get(k):
                    r[k] = ss[i].get(k)
        out.append(r)
    return out


def _evidence_item(r) -> dict:
    """把一条校验结果压成证据：**命令 + 输出摘要**（T4 契约）。"""
    if not isinstance(r, dict):
        return {"kind": "raw", "cmd": "raw", "out": str(r)[:300], "ok": False}
    it = dict(r)
    kind = str(it.get("kind") or "check")
    raw_cmd = it.get("cmd")
    if isinstance(raw_cmd, (list, tuple)):
        cmd = " ".join(str(x) for x in raw_cmd)
    else:
        cmd = str(raw_cmd or it.get("command") or "")
    if not cmd:
        bits = [kind]
        for k in ("path", "pattern", "url", "name", "target"):
            if it.get(k):
                bits.append("%s=%s" % (k, it.get(k)))
        cmd = " ".join(bits)
    out = it.get("out")
    if out is None:
        out = it.get("detail")
    if out is None:
        out = "ok" if it.get("ok") else "fail"
    it["cmd"] = cmd[:300]
    it["out"] = str(out)[:300]
    return it


def _evidence_of(results, failed=None) -> list:
    """证据列表去重；results/failed 都收，空输入返回空列表。"""
    out, seen = [], set()
    for r in list(results or []) + list(failed or []):
        it = _evidence_item(r)
        key = (it.get("cmd"), it.get("out"))
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out[:12]


def _verify_step(step: dict, goal: str, cwd: str, verifier_runner=None) -> dict:
    """返回 {verdict, results, evidence, passed, total, reason}。

    verdict=unknown 表示“没有可执行验收标准”，绝不当成 pass。
    evidence 固定为「命令 + 输出摘要」，空证据不会让步骤变成 pass。
    """
    vs = _verifiers_for_step(step, goal, cwd)
    if not vs:
        return {"verdict": "unknown", "results": [], "evidence": [],
                "passed": 0, "total": 0, "reason": "没有可执行的验收标准"}
    try:
        if callable(verifier_runner):
            res = verifier_runner(vs, cwd or "")
        else:
            from ..arch import verifiers as _V
            res = _V.run_verifiers(vs, cwd=cwd or "")
    except Exception as e:                                       # noqa: BLE001
        return {"verdict": "fail", "results": [],
                "evidence": [{"kind": "error", "cmd": "verifier",
                              "out": ("%s: %s" % (type(e).__name__, e))[:300],
                              "ok": False}],
                "passed": 0, "total": 0,
                "reason": "验收执行失败：%s: %s" % (type(e).__name__, e)}
    if isinstance(res, dict) and "verdict" in res:
        rs = _with_specs(res.get("results") or [], vs)
        fs = [r for r in rs if isinstance(r, dict) and not r.get("ok")] \
            or _with_specs(res.get("failed") or [], vs)
        return {
            "verdict": str(res.get("verdict") or "unknown"),
            "results": rs,
            "evidence": _evidence_of(rs, fs),
            "passed": int(res.get("passed") or 0),
            "total": int(res.get("total") or 0),
            "reason": str(res.get("reason") or ""),
            "failed": fs,
        }
    try:
        from ..arch import verifiers as _V
        rs = _with_specs(res if isinstance(res, (list, tuple)) else [], vs)
        summary = _V.summarize_verdict(rs)
    except Exception as e:                                       # noqa: BLE001
        return {"verdict": "fail", "results": [],
                "evidence": [{"kind": "error", "cmd": "verifier",
                              "out": ("%s: %s" % (type(e).__name__, e))[:300],
                              "ok": False}],
                "passed": 0, "total": 0,
                "reason": "验收结果不可解析：%s: %s" % (type(e).__name__, e)}
    fs = [r for r in rs if isinstance(r, dict) and not r.get("ok")]
    return {
        "verdict": summary.get("verdict") or "unknown",
        "results": rs,
        "evidence": _evidence_of(rs, fs),
        "passed": int(summary.get("passed") or 0),
        "total": int(summary.get("total") or 0),
        "reason": "",
        "failed": fs,
    }


def _attach_delivery(step: dict) -> None:
    """T4 收据：每步一份 Delivery；没有证据的“完成”不算 ok。"""
    try:
        from ..protocol import contract as _C
        _v = step.get("verdict") if isinstance(step.get("verdict"), dict) else {}
        _ok = (step.get("status") == "done" and _v.get("verdict") == "pass")
        _cav = [] if _ok else [
            str(_v.get("reason") or
                ("verdict=%s" % (_v.get("verdict") or "unknown")))]
        step["delivery"] = _C.make_delivery(
            step, str(step.get("result") or ""),
            list(step.get("evidence") or []), caveats=_cav)
        step["delivery_problems"] = list(
            _C.validate(step["delivery"]) or [])
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:delivery")


def _settle_step(step: dict, idx: int, goal: str, cwd: str,
                 verifier_runner=None, max_attempts: int = 0,
                 hook=None, journal_on: bool = False) -> bool:
    """执行后的验收 / 修复 / 收据；返回 True 表示还要再试一次。"""
    if step.get("queued"):
        note = str(step.get("queue_note") or "已排队，等对端回传")
        verdict = {"verdict": "unknown", "results": [], "evidence": [],
                   "passed": 0, "total": 0, "reason": note, "failed": []}
        step["verdict"] = verdict
        step["status"] = "queued"
        step["error"] = note
        _journal("note", {
            "idx": idx, "title": step.get("title") or "",
            "queued": True, "reason": note,
        }, span="verify", enabled=journal_on)
        _emit(hook, "self_orchestration_verify", {
            "text": "第 %d 步已排队：%s" % (idx + 1, note),
            "idx": idx, "verdict": "unknown", "queued": True,
        })
        _attach_delivery(step)
        return False

    out = str(step.get("result") or "")
    _exec_failed = str(out).lstrip().startswith((
        "[失败]", "[工具异常]", "[API 错误]",
        "[达到最大步数]", "[等待重连超时]"))
    _journal("artifact", {
        "idx": idx, "title": step.get("title") or "",
        "ok": not _exec_failed,
        "worker": step.get("worker") or "",
        "result": str(out)[:500],
    }, span="execute", enabled=journal_on)
    # 执行层已经明确失败时，不许再用“文件碰巧存在”判通过。
    with _trace_span("verify", journal_on):
        if _exec_failed:
            verdict = {
                "verdict": "fail", "results": [],
                "evidence": [{"kind": "execution", "cmd": "run_agent",
                              "out": str(out)[:300], "ok": False}],
                "passed": 0, "total": 0, "reason": "步骤执行失败",
                "failed": [{"kind": "execution",
                            "detail": str(out)[:200]}],
            }
        else:
            verdict = _verify_step(step, goal, cwd, verifier_runner)
    step["verdict"] = verdict
    # 对端 TaskResult 的 evidence 与本地 verifier 证据合并；
    # 不能因为本地校验覆盖掉跨设备证据。
    _pre_ev = list(step.get("evidence") or [])
    _new_ev = list(verdict.get("evidence") or verdict.get("results") or [])
    step["evidence"] = _pre_ev + [x for x in _new_ev if x not in _pre_ev]
    _verify_ev = list(verdict.get("evidence")
                      or verdict.get("results") or verdict.get("failed") or [])
    if verdict.get("verdict") == "unknown":
        _journal("note", {
            "idx": idx, "title": step.get("title") or "",
            "verdict": "unknown",
            "reason": verdict.get("reason") or "",
        }, span="verify", enabled=journal_on)
    else:
        _journal("verdict", {
            "idx": idx, "title": step.get("title") or "",
            "verdict": verdict.get("verdict") or "unknown",
            "passed": verdict.get("passed") or 0,
            "total": verdict.get("total") or 0,
            "reason": verdict.get("reason") or "",
        }, evidence=_verify_ev, span="verify", enabled=journal_on)
    _emit(hook, "self_orchestration_verify", {
        "text": "第 %d 步验收：%s" % (
            idx + 1, verdict.get("verdict") or "unknown"),
        "idx": idx, "verdict": verdict.get("verdict"),
    })
    attempts = int(step.get("attempts") or 0)
    if verdict.get("verdict") == "fail" and attempts < max_attempts:
        attempts += 1
        step["attempts"] = attempts
        step["task"] = _repair_task(step, verdict)
        _journal("replan", {
            "idx": idx, "attempt": attempts,
            "reason": verdict.get("reason") or "验收未通过",
        }, span="replan", enabled=journal_on)
        _emit(hook, "self_orchestration_replan", {
            "text": "第 %d 步验收未通过，进入修复回合（%d/%d）"
                    % (idx + 1, attempts, max_attempts),
            "idx": idx,
        })
        return True
    if verdict.get("verdict") == "fail":
        step["status"] = "failed"
        step["error"] = str(verdict.get("reason") or "验收未通过")
    elif verdict.get("verdict") == "pass":
        step["status"] = "done"
        step["error"] = ""
    else:
        # [2026-11-07] unknown 单独成一档：没验成 != 做成了。
        # 旧实现把 unknown 落进 done，下游按 status=="done" 统计完成率时
        # 会把“没有可执行验收标准”的步骤算成成功。
        step["status"] = "unverified"
        step["error"] = str(verdict.get("reason") or "没有可执行的验收标准")
    _attach_delivery(step)
    return False


def _repair_task(step: dict, verdict: dict) -> str:
    fails = []
    for r in (verdict.get("failed") or [])[:5]:
        if isinstance(r, dict):
            fails.append("- %s：%s" % (r.get("kind") or "校验",
                                       str(r.get("detail") or "")[:200]))
    detail = "\n".join(fails) or str(verdict.get("reason") or "验收未通过")
    return (
        str(step.get("task") or "")
        + "\n\n【修复回合】上一步验收未通过：\n" + detail
        + "\n请只修复这些失败项；不要重复已经完成的工作；"
          "修完后用证据说明通过情况。"
    )


#: 步骤状态 -> 失败类别（写进 lesson 的 summary/tags，不扩 schema）。
#: [2026-11-07 改·按用户口径] blocked **单独成类**：
#:   · “环境前置条件不满足”不是“拆法错了”（验收未通过/执行异常）；
#:   · 两者对下次的指导方向相反：一个说“换个拆法”，一个说“动手前先把 X 准备好”。
#: queued 刻意不在表里：它只是被前一个阻塞拖住、从未执行的步骤，
#: 拿它写教训等于怪罪没上场的步骤。
_SO_FAIL_KIND = {"unverified": "验收标准缺失", "blocked": "环境前置条件不满足"}
_PRECOND_KIND = "环境前置条件不满足"

_ENDPOINT_RE = re.compile(
    r"((?:\d{1,3}\.){3}\d{1,3}|localhost)(?::(\d{2,5}))")
_PORT_RE = re.compile(r"(?:端口|port)\s*[:：]?\s*(\d{2,5})", re.I)
_WIN_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s，。；;、「」（）()]*")
_UNIX_PATH_RE = re.compile(r"(?<![\w.])/(?:[^\s，。；;、「」（）()]{2,})")


def _fail_kind(step: dict) -> str:
    """把一次步骤失败归到稳定类别，供下一轮拆解对照自己的拆法。"""
    st = str(step.get("status") or "")
    if st in _SO_FAIL_KIND:
        return _SO_FAIL_KIND[st]
    err = str(step.get("error") or "")
    if "验收执行失败" in err:
        return "验收执行异常"
    if "执行失败" in err or str(step.get("result") or "").lstrip().startswith("[失败]"):
        return "执行异常"
    return "验收未通过"


def _len_band(n: int) -> str:
    """字数量级：sig 只要量级，不要精确字数（精确字数会被改写/标点差异带偏）。"""
    if n < 20:
        return "<20"
    if n <= 60:
        return "20-60"
    return ">60"


def _norm_first_line(goal) -> str:
    """归一化首行：去掉数字、空白与标点（全角/半角都落到 \\W），只留文字。

    这样 `1. 修复登录 500` 与 `（1）修复登录５００` 会归一成同一串；
    标点差异、端口号差异不再产生新 sig。
    """
    t = str(goal or "").strip()
    first = (t.splitlines() or [""])[0]
    s = re.sub(r"[\d０-９]", "", first)
    s = re.sub(r"[\s\W_]+", "", s, flags=re.UNICODE)
    return s[:80]


def _goal_shape(goal) -> str:
    """目标形态摘要（人读）：字数 / 编号清单还是自然语言 / 首行。"""
    t = str(goal or "").strip()
    first = (t.splitlines() or [""])[0][:40]
    tag = "编号清单" if _NUM_LINE.search(t) else "自然语言"
    return "%d字/%s/首行「%s」" % (len(t), tag, first)


def _goal_key(goal, kind: str) -> str:
    """sig 的稳定键：形态 + 类别 + 归一化首行 + 字数量级（不含步骤标题）。"""
    t = str(goal or "").strip()
    form = "编号清单" if _NUM_LINE.search(t) else "自然语言"
    return "%s|%s|%s|%s" % (form, kind, _norm_first_line(t), _len_band(len(t)))


def _lesson_sig(goal, kind: str) -> str:
    return hashlib.sha1(
        ("failure|steps|" + _goal_key(goal, kind)).encode("utf-8")).hexdigest()[:12]


def _precondition_of(step: dict) -> str:
    """把 blocked 步骤的原因提炼成“执行前先确认什么”。

    真实记录里 blocked 的原因目前只有一种：`依赖步骤未完成`。它对应的前置条件
    不是“这个拆法错了”，而是“上游依赖先完成”。换环境后可能出现端口/路径类原因，
    这里优先抽出可探测的那部分。
    """
    err = str(step.get("error") or "").strip()
    if "依赖步骤未完成" in err:
        return "上游依赖步骤先完成"
    m = _ENDPOINT_RE.search(err)
    if m:
        return "对端可达（%s:%s）" % (m.group(1), m.group(2))
    if "连不上" in err or "不可达" in err:
        return "对端可达"
    m = _WIN_PATH_RE.search(err) or _UNIX_PATH_RE.search(err)
    if m:
        return "路径可用（%s）" % m.group(0)
    return err[:60] or "环境前置条件"


def _is_local_host(host: str) -> bool:
    h = str(host or "").strip().lower()
    if h in ("localhost", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def _probe_precondition(text: str):
    """对前置条件做一次低成本实际探测；返回 (状态, 说明)。

    只探测**本机/内网**端口和本机路径，避免因为一条历史教训去主动连外部地址。
    状态：ok / bad / skip（有目标但不该探）/ unknown（没有可探测目标）。
    """
    s = str(text or "")
    m = _ENDPOINT_RE.search(s)
    host = port = ""
    if m:
        host, port = m.group(1), m.group(2)
    else:
        m = _PORT_RE.search(s)
        if m:
            host, port = "127.0.0.1", m.group(1)
    if port:
        if not _is_local_host(host):
            return ("skip", "%s:%s 非本机/内网地址，不主动探测" % (host, port))
        try:
            with socket.create_connection((host, int(port)), timeout=0.3):
                pass
            return ("ok", "%s:%s 当前可达" % (host, port))
        except Exception as _e:                                   # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:probe-port")
            return ("bad", "%s:%s 当前不可达" % (host, port))
    for rx in (_WIN_PATH_RE, _UNIX_PATH_RE):
        m = rx.search(s)
        if m:
            p = m.group(0)
            ok = os.path.exists(p)
            return ("ok" if ok else "bad",
                    "路径 %s %s" % (p, "存在" if ok else "不存在"))
    return ("unknown", "没有可探测的端口/路径")


def _learn_from_steps(ctx, reason: str) -> dict:
    """步骤级失败 -> failure lesson（复用 growth.reflector，不新造存储）。

    [2026-11-07 新增，同日按用户口径改]
      · failed/unverified -> “拆法错了”族（验收未通过/执行异常/验收标准缺失）；
      · blocked            -> **单独一条**“环境前置条件不满足”教训，写明
                              “执行前先确认 X”，不与拆法族混在一起；
      · queued             -> 不写（从未执行，不能怪它）。
    两类都有时各写一条（最多两条）：它们的指导方向相反，合并会互相抵消。
    去重键见 `_goal_key`：形态 + 类别 + 归一化首行 + 字数量级，**不含步骤标题**，
    所以同一个坑换个措辞仍是同一条；不同目标不会被并成一条。
    """
    steps = list(ctx.get("steps") or [])
    hard = [s for s in steps
            if str(s.get("status")) in ("failed", "unverified")]
    hard.sort(key=lambda s: (0 if s.get("status") == "failed" else 1,
                             int(s.get("idx") or 0)))
    blocked = [s for s in steps if str(s.get("status")) == "blocked"]
    blocked.sort(key=lambda s: int(s.get("idx") or 0))
    targets = ([hard[0]] if hard else []) + ([blocked[0]] if blocked else [])
    if not targets:
        return {"learned": False, "reason": "no-step-failure"}

    goal = ctx.get("goal")
    titles = "；".join(
        str(s.get("title") or "#%d" % (int(s.get("idx") or 0) + 1))
        for s in steps[:6])
    shape = _goal_shape(goal)
    out = []
    for head in targets:
        kind = _fail_kind(head)
        idx = int(head.get("idx") or 0) + 1
        title = str(head.get("title") or "")[:40]
        err = str(head.get("error") or reason or "")[:80]
        if kind == _PRECOND_KIND:
            pre = _precondition_of(head)
            # 写成“执行前先确认”，而不是“曾在此失败”：这两句对规划的指令相反。
            summary = ("自编排前置条件教训｜目标形态：%s｜执行前先确认：%s"
                       "｜相关步骤：第 %d 步「%s」｜类别：%s｜原因：%s"
                       % (shape, pre, idx, title, kind, err))
            tags = [t for t in ("自编排", kind, "前置条件：" + pre[:40],
                               title[:20]) if t]
            weight = 1.5
        else:
            summary = ("自编排拆解教训｜目标形态：%s｜拆出 %d 步：%s"
                       "｜卡在第 %d 步「%s」｜类别：%s｜原因：%s"
                       % (shape, len(steps), titles[:160], idx, title, kind, err))
            tags = [t for t in ("自编排", kind, title[:20]) if t]
            weight = 1.6
        sig = _lesson_sig(goal, kind)
        try:
            from ..growth import reflector
            for old in reflector.list_lessons(kind="failure", limit=200) or []:
                if old.get("sig") == sig:
                    out.append({"learned": False, "reason": "duplicate",
                                "sig": sig, "kind": kind})
                    break
            else:
                lid = reflector.add_lesson("failure", summary, tags=tags,
                                           weight=weight, sig=sig)
                out.append({"learned": bool(lid), "id": lid, "sig": sig,
                            "kind": kind,
                            "reason": "" if lid else "add-error"})
        except Exception as e:                                   # noqa: BLE001
            _qnote(e, "agent/self/orchestration:learn-step")
            out.append({"learned": False, "reason": "error:%s" % e,
                        "sig": sig, "kind": kind})
    written = [x for x in out if x.get("learned")]
    return {"learned": bool(written),
            "lessons": out,
            "id": written[0].get("id") if written else None,
            "sig": (written[0].get("sig") if written
                    else (out[0].get("sig") if out else "")),
            "reason": "" if written else (
                "duplicate" if any(x.get("reason") == "duplicate" for x in out)
                else "no-step-failure")}



def _summary(goal: str, steps: list, rounds: int, reason: str) -> str:
    """代码拼收尾，不再多花一次模型调用。"""
    _done_all = [s for s in steps if s.get("status") == "done"]
    failed = [s for s in steps if s.get("status") == "failed"]
    blocked = [s for s in steps if s.get("status") == "blocked"]
    queued = [s for s in steps if s.get("status") == "queued"]
    pending = [s for s in steps if s.get("status") == "pending"]
    # [2026-10-25 省 token 架构] 预算用尽而跳过的步骤：必须算进"未完成"，
    # 否则收尾会写成"完成"——那是把没干的事说成干了。
    skipped = [s for s in steps if s.get("status") == "skipped"]
    # [2026-11-07] 三档验收：验过并过 / 验过没过 / 没法验。
    # unknown 既不在 done 里，也不在 failed 里；旧记录里 done+unknown 也按
    # 未验证统计，避免历史运行数据继续把“没验成”当“做成了”。
    unverified = [s for s in steps
                  if s.get("status") == "unverified"
                  or (s.get("status") == "done"
                      and (s.get("verdict") or {}).get("verdict") == "unknown")]
    done = [s for s in _done_all if s not in unverified]
    verified = [s for s in done
                if (s.get("verdict") or {}).get("verdict") == "pass"]
    _unfinished = (failed or blocked or queued or skipped or pending
                   or unverified)
    _head = "未完成" if _unfinished else "完成"
    if unverified:
        _head += "（含 %d 项未验证）" % len(unverified)
    lines = [
        "[单机自编排] %s" % _head,
        "目标：%s" % str(goal or "")[:200],
        "步骤：完成 %d/%d｜验证通过 %d｜验证未通过 %d｜未验证 %d"
        "｜失败 %d｜阻塞 %d｜排队 %d｜跳过 %d｜未开始 %d｜轮次 %d"
        % (len(done), len(steps), len(verified), len(failed), len(unverified),
           len(failed), len(blocked), len(queued), len(skipped), len(pending),
           rounds),
    ]
    for s in steps:
        v = (s.get("verdict") or {}).get("verdict") or "未跑"
        _line = (str(s.get("result") or "").strip().replace("\n", " ")[:120]
                 or ("无产出（已排队）" if s.get("status") == "queued" else "无产出"))
        lines.append("- %d. %s：%s（%s）"
                     % (int(s.get("idx", 0)) + 1, s.get("title") or "",
                        _line, v))
    if unverified:
        lines.append("未验证项（没有可执行验收标准）：%s" % "、".join(
            str(s.get("title") or "") for s in unverified))
    if queued:
        lines.append("排队项：%s" % "、".join(
            str(s.get("title") or "") for s in queued))
    if pending:
        lines.append("未开始项：%s" % "、".join(
            str(s.get("title") or "") for s in pending))
    if skipped:
        lines.append("跳过项（token 预算用尽）：%s" % "、".join(
            str(s.get("title") or "") for s in skipped))
    if failed or blocked:
        lines.append("未完成项：%s" % "、".join(
            str(s.get("title") or "") for s in (failed + blocked)))
    if reason:
        lines.append("说明：%s" % reason)
    return "\n".join(lines)


# ── 运行记录 ────────────────────────────────────────────────

def _persist(run_id: str, payload: dict) -> bool:
    try:
        from .. import config
        from ..goal_mode.state import atomic_write_json
        d = os.path.join(str(config.ROOT_DIR), "self_orchestration")
        os.makedirs(d, exist_ok=True)
        atomic_write_json(os.path.join(d, "%s.json" % run_id), payload, indent=1)
        return True
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "agent/self_orchestration:persist")
        return False


# ── 主入口 ─────────────────────────────────────────────────

def run_self_orchestrated(task, history=None, hook=None, interactive=False,
                          model=None, context="", cwd="", max_rounds=2,
                          max_attempts=1, planner=None, loop_runner=None,
                          verifier_runner=None, persist=True,
                          check_inbox=None, max_steps=None,
                          append_to_history=True, workers=None) -> dict:
    """跑一次单机自编排。返回结构化结果；不抛普通异常。

    调用约定：
      · `history` 传“当前用户消息之前”的历史；函数会追加 user + 最终 assistant；
      · 每个步骤用 `history` 的副本执行，步骤之间只通过摘要传递，互不污染；
      · `loop_runner` 默认 `agent.loop.run_agent`，可注入假件做离线测试。
    """
    goal = str(task or "").strip()
    if not goal:
        return {"ok": False, "handled": False, "output": "",
                "reason": "空任务", "steps": [], "evidence": [], "trace_id": ""}
    if _running():
        return {"ok": False, "handled": False, "output": "",
                "reason": "已在自编排中（递归保护）", "steps": [], "evidence": [],
                "trace_id": ""}

    _RUN.active = True
    before = _usage_snapshot()
    history = history if isinstance(history, list) else []
    ctx = {
        "goal": goal, "history": history, "hook": hook,
        "interactive": interactive, "model": model, "context": context,
        "cwd": cwd, "max_rounds": max_rounds, "max_attempts": max_attempts,
        "planner": planner, "loop_runner": loop_runner,
        "verifier_runner": verifier_runner, "persist": persist,
        "check_inbox": check_inbox, "max_steps": max_steps,
        "append_to_history": append_to_history, "workers": workers,
        "before": before,
        "run_id": "so-" + time.strftime("%Y%m%d-%H%M%S") + "-"
                  + uuid.uuid4().hex[:4],
        "rounds": 0, "budget_stopped": False, "steps": [], "plan": {},
        "trace_on": False, "trace_id": "", "trace_status": "error",
        "dispatch_on": _dispatch_enabled(), "p_max": 1,
    }
    try:
        _so_boot(ctx)
        _so_plan(ctx)
        _so_rounds(ctx)
        return _so_finish(ctx)
    except KeyboardInterrupt:
        raise
    except Exception as e:                                       # noqa: BLE001
        return _so_fail(ctx, e)
    finally:
        _so_finalize(ctx)

def _so_boot(ctx) -> None:
    """trace 起点 / journal goal / 默认 workers / STATE 历史 / 用户消息 / start 事件。"""
    ctx["trace_on"] = _trace_enabled()
    if ctx["trace_on"]:
        try:
            from ..observe import trace as _T
            ctx["trace_id"] = _T.start()
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:trace-start")
            ctx["trace_on"] = False
            ctx["trace_id"] = ""
    _journal("goal", {"task": ctx["goal"][:500]}, span="goal",
             enabled=ctx["trace_on"])
    if ctx["dispatch_on"] and ctx["workers"] is None:
        try:
            from ..core import dispatch as _D
            ctx["workers"] = _D.default_workers()
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:default-workers")
            ctx["workers"] = []
    # 子步骤的 run_agent 会把 STATE["_history"] 指向它自己的副本；
    # 回合开始时先指回主 history，结束时（finally）再指回来，
    # 避免回合外的 context_status 等工具看到最后一步的局部历史。
    try:
        from ..state import STATE as _ST
        _ST["_history"] = ctx["history"]
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:state-history")
    ctx["context"] = ctx["context"] or _recent_context(ctx["history"], limit=4)
    if ctx["append_to_history"]:
        ctx["history"].append({"role": "user", "content": ctx["goal"]})
    _emit(ctx["hook"], "self_orchestration_start", {
        "text": "单机自编排：先理解目标，再拆步骤执行", "task": ctx["goal"][:200],
        # [2026-11-07] 把拆解闸门的判定线索随事件落下来：事后能回答
        # “这次为什么接管”，force 模式下也能看出复杂度本来够不够。
        "clue": complex_reason(ctx["goal"]),
    })


def _with_failure_lessons(goal: str, context: str):
    """把上一轮同类失败教训挂到拆解上下文前面（[2026-11-07]）。

    为什么必须在这里补一次：`growth.learning_loop` 的回合级召回包在 run_agent
    外层，而拆解发生在任何 run_agent **之前** —— 不补这一步，步骤级教训永远
    影响不到“这次的拆法”。复用同一套打分/格式化（recall_failures），只取
    failure 类，零新增存储。

    [2026-11-07 改·按用户口径] blocked 类教训在召回时被格式化成“执行前先确认 X”。
    这里再对可探测的前置条件（本机/内网端口、本机路径）做一次低成本实测，
    把结果作为“探测：…”追加到规划上下文；**不自动插入 step**——探测步骤没有
    验收标准，插进去只会变成 unverified，反而把“没验成”当成了执行结果。
    探测结果交给规划器，让它自己决定要不要先补一个准备步骤。

    返回 (拼好的上下文, 真正注入的 lesson id 列表)；没有命中时原样返回。
    """
    try:
        from ..growth import learning_loop as _LL
        info = _LL.recall_failures(str(goal or ""), limit=2)
        text = str(info.get("text") or "")
        ids = list(info.get("lesson_ids") or [])
        if not text:
            return context, []
        _probes = []
        for pre in (info.get("preconditions") or [])[:3]:
            state, detail = _probe_precondition(str(pre or ""))
            if state == "unknown":
                continue
            _probes.append("- 前置条件探测：%s%s"
                           % (detail, "（当前不满足，执行前先处理）"
                              if state == "bad" else ""))
        if _probes:
            text = text + "\n" + "\n".join(_probes)
        _LL.record_use(ids)              # 带进规划上下文 = 命中一次
        return ((text + "\n\n" + context) if context else text), ids
    except Exception as e:                                       # noqa: BLE001
        _qnote(e, "agent/self_orchestration:recall-lessons")
        return context, []


def _so_plan(ctx) -> None:
    """规划 + 路由建议 + trace_id 注入 + 执行器默认值 + 并行度归一。"""
    _ctx_used, _recalled = _with_failure_lessons(ctx["goal"], ctx["context"])
    with _trace_span("plan", ctx["trace_on"]):
        plan = _plan(ctx["goal"], _ctx_used, planner=ctx["planner"])
    steps = plan["steps"]
    # R4 · T5 路由接线：只写建议，不改执行路径（详见 _route_hint）。
    _plan_feats = {"peers": bool(ctx["workers"]), "candidates": len(steps)}
    plan["strategy_hint"] = _route_hint(_plan_feats)
    for _s in steps:
        _s["strategy_hint"] = _route_hint(_plan_feats)
    if ctx["trace_id"]:
        for _s in steps:
            _s["trace_id"] = ctx["trace_id"]
    _titles = "；".join(str(s.get("title") or "") for s in steps[:6])
    _journal("plan", {
        "steps": [s.get("title") for s in steps],
        "fallback": plan["fallback"],
        "reason": plan.get("reason") or "",
        "strategy_hint": plan.get("strategy_hint") or "",
        # [2026-11-07] 上次同类失败教训有没有真的带到拆解上下文里（可追溯）。
        "recall_lessons": _recalled,
    }, span="plan", enabled=ctx["trace_on"])
    _emit(ctx["hook"], "self_orchestration_plan", {
        "text": ("规划完成：%d 步%s%s" % (
            len(steps), "（理解失败，退化为单步）" if plan["fallback"] else "",
            ("：" + _titles) if _titles else ""))[:260],
        "steps": [s.get("title") for s in steps],
        "fallback": plan["fallback"],
    })

    if ctx["loop_runner"] is None:
        from .loop import run_agent as _loop_runner
        ctx["loop_runner"] = _loop_runner
    if not callable(ctx["verifier_runner"]):
        ctx["verifier_runner"] = None
    if not ctx["cwd"]:
        try:
            # [2026-10-25 回合隔离] 用本回合 cwd（未绑定时回落 STATE）。
            from .. import turn_context as _tctx
            ctx["cwd"] = str(_tctx.get("cwd") or "")
        except Exception:                                        # noqa: BLE001
            ctx["cwd"] = ""

    ctx["max_rounds"] = max(1, int(ctx["max_rounds"] or 1))
    ctx["max_attempts"] = max(0, int(ctx["max_attempts"] or 0))
    # T3d：P = min(就绪步骤数, 可用对端数 + 本地 1)。关闭统一派发时固定 1。
    ctx["p_max"] = _parallelism(ctx["workers"], ctx["dispatch_on"])
    ctx["steps"] = steps
    ctx["plan"] = plan


def _so_prior_results(steps) -> list:
    """前序结果：done 直出；unverified 带“未验证”前缀，下游能分辨可信度。"""
    out = []
    for s in steps:
        st = s.get("status")
        if st == "done":
            out.append(s.get("result"))
        elif st == "unverified":
            out.append("（未验证）%s" % (s.get("result") or ""))
    return out


def _so_prep_step(ctx, idx):
    """每次尝试都从零收证据/租约；只保留跨轮累计的 attempts。"""
    steps = ctx["steps"]
    step = steps[idx]
    prompt = _step_prompt(ctx["goal"], step, idx, len(steps),
                          _so_prior_results(steps))
    # 幂等键必须跨运行唯一：trace 关闭时用 run_id，不能退化成 "local"。
    step["task_id"] = "so-%s-%s" % (ctx["trace_id"] or ctx["run_id"], idx)
    step.pop("evidence", None)
    step.pop("queued", None)
    step.pop("queue_note", None)
    step.pop("worker", None)
    step.pop("lease_id", None)
    step.pop("idem_key", None)
    return step, prompt


def _so_dispatch_ctx(ctx) -> dict:
    return {
        "goal": ctx["goal"], "history": ctx["history"], "hook": ctx["hook"],
        "interactive": ctx["interactive"], "model": ctx["model"],
        "max_steps": ctx["max_steps"], "check_inbox": ctx["check_inbox"],
        "loop_runner": ctx["loop_runner"], "trace_id": ctx["trace_id"],
    }


def _so_run_one(ctx, idx) -> None:
    """P=1 路径：旧行为等价，唯一差别是多了 dispatch 事件。"""
    steps = ctx["steps"]
    step, _prompt = _so_prep_step(ctx, idx)
    attempts = int(step.get("attempts") or 0)
    # R3.1 caps 筛选：带 required_caps 的步骤只派给能力匹配的 peer；
    # 没有任何匹配时 sel 为空，_run_step 内部走本地兜底。
    rc = step.get("required_caps")
    if isinstance(rc, (list, tuple)) and rc:
        try:
            from ..core import dispatch as _D
            sel = _D.select_workers(ctx["workers"], rc)
        except Exception:                                        # noqa: BLE001
            sel = list(ctx["workers"] or [])
    else:
        sel = list(ctx["workers"] or [])
    while True:
        with _trace_span("execute", ctx["trace_on"]):
            out = _run_step(step, ctx["goal"], idx, len(steps),
                            _so_prior_results(steps), ctx["history"],
                            ctx["hook"], ctx["interactive"], ctx["model"],
                            ctx["loop_runner"], ctx["max_steps"],
                            ctx["check_inbox"], workers=sel,
                            dispatch_on=ctx["dispatch_on"],
                            trace_id=ctx["trace_id"])
        step["result"] = str(out)
        step["attempts"] = attempts
        if ctx["dispatch_on"]:
            _record_dispatch(step, idx, 1, ctx["trace_on"])
        if _settle_step(step, idx, ctx["goal"], ctx["cwd"],
                        ctx["verifier_runner"], ctx["max_attempts"],
                        hook=ctx["hook"], journal_on=ctx["trace_on"]):
            attempts = int(step.get("attempts") or 0)
            continue
        break


def _so_run_parallel(ctx, batch) -> None:
    """P>1：对端在各自线程跑，本地仍在主线程（STATE 是进程级）。"""
    steps = ctx["steps"]
    items = []
    for idx in batch:
        step, prompt = _so_prep_step(ctx, idx)
        items.append((idx, {
            "idx": idx, "title": step.get("title") or "",
            "task": step.get("task") or "", "prompt": prompt,
            "task_id": step.get("task_id") or "",
            "required_caps": step.get("required_caps"),
        }))
        _emit(ctx["hook"], "self_orchestration_step_start", {
            "text": "第 %d/%d 步：%s" % (
                idx + 1, len(steps), step.get("title") or ""),
            "idx": idx, "title": step.get("title") or "",
        })
    from ..core import dispatch as _D
    # R3.1 caps 筛选：带 required_caps 的步骤只派给能力匹配的 peer；
    # 没有任何匹配时 sel 为空，dispatch_many 会自动本地兜底。
    # 没有任何步骤带 required_caps 时，退化为单一整批（与旧版一致）。
    groups = {}
    for (idx, payload) in items:
        rc = payload.get("required_caps")
        if isinstance(rc, (list, tuple)) and rc:
            sel = _D.select_workers(ctx["workers"], rc)
        else:
            sel = list(ctx["workers"] or [])
        key = tuple(sorted(str(getattr(w, "name", "") or "") for w in sel))
        groups.setdefault(key, (sel, []))[1].append((idx, payload))
    for _key, (sel, grp) in groups.items():
        if not grp:
            continue
        try:
            with _trace_span("dispatch", ctx["trace_on"]):
                results = _D.dispatch_many(
                    [p for (_i, p) in grp], workers=sel,
                    ctx=_so_dispatch_ctx(ctx), prefer_remote=True)
        except Exception as _e:                                   # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:dispatch-many")
            results = [{"ok": False, "result": "",
                        "error": "%s: %s" % (type(_e).__name__, _e),
                        "evidence": []} for _ in grp]
        for (idx, _payload), res in zip(grp, results):
            step = steps[idx]
            res = res if isinstance(res, dict) else {}
            if res.get("ok"):
                step["result"] = str(res.get("result") or "")
            elif res.get("queued"):
                step["result"] = ""
                step["queued"] = True
                step["queue_note"] = str(res.get("error") or "已排队，等对端回传")
            else:
                step["result"] = "[失败] 派发失败：%s" % (
                    res.get("error") or "没有可用 worker")
            step["worker"] = str(res.get("worker") or "")
            step["lease_id"] = str(res.get("lease_id") or "")
            step["idem_key"] = str(res.get("idem_key") or "")
            step["evidence"] = [_evidence_item(x)
                                for x in (res.get("evidence") or [])]
            step["attempts"] = int(step.get("attempts") or 0)
            _record_dispatch(step, idx, len(batch), ctx["trace_on"])
            _emit(ctx["hook"], "self_orchestration_step_done", {
                "text": ("第 %d/%d 步排队：%s" if step.get("queued")
                         else "第 %d/%d 步完成：%s") % (
                    idx + 1, len(steps),
                    str(step.get("result") or "")[:160]),
                "idx": idx, "title": step.get("title") or "",
                "queued": bool(step.get("queued")),
            })
        for idx, _payload in grp:
            _settle_step(steps[idx], idx, ctx["goal"], ctx["cwd"],
                         ctx["verifier_runner"], ctx["max_attempts"],
                         hook=ctx["hook"], journal_on=ctx["trace_on"])


def _so_unblock_ready(steps) -> None:
    for s in steps:
        if s.get("status") != "blocked":
            continue
        deps = [int(d) for d in (s.get("depends_on") or [])
                if 0 <= int(d) < len(steps)]
        if all(steps[d].get("status") in ("done", "unverified", "pending")
               for d in deps):
            s["status"] = "pending"


def _so_recover_queued(ctx) -> int:
    """排队项回捞：对端完成就续跑；查不到/还在跑保持 queued。"""
    steps = ctx["steps"]
    if not (ctx["dispatch_on"] and ctx["workers"]):
        return 0
    from ..core import dispatch as _D
    by_name = {str(getattr(w, "name", "") or ""): w
               for w in ctx["workers"]
               if w is not None and hasattr(w, "poll")}
    n = 0
    for step in steps:
        if step.get("status") != "queued":
            continue
        w = by_name.get(str(step.get("worker") or ""))
        if w is None:
            continue
        try:
            res = w.poll(step, _so_dispatch_ctx(ctx))
        except KeyboardInterrupt:
            raise
        except Exception as _e:                                    # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:recover")
            continue
        if not isinstance(res, dict) or res.get("queued"):
            continue
        key = str(step.get("idem_key") or "")
        if key:
            _D.release(key, str(step.get("lease_id") or ""))
        step.pop("queued", None)
        step.pop("queue_note", None)
        step["result"] = str(res.get("result") or "")
        step["worker"] = str(res.get("worker") or step.get("worker") or "")
        step["trace_id"] = str(res.get("trace_id") or step.get("trace_id") or "")
        step["evidence"] = [_evidence_item(x) for x in (res.get("evidence") or [])]
        step["lease_id"] = ""
        step["error"] = ""
        # 回捞结果是“一次新的验收起点”：先回 pending，
        # _settle_step 再按 pass/fail 落 done/failed；
        # 若判 fail 且允许修复，step 会留在 pending 等下一轮重试。
        step["status"] = "pending"
        _journal("dispatch", {
            "idx": step.get("idx"),
            "title": step.get("title") or "",
            "worker": step.get("worker") or "",
            "parallelism": 1,
            "queued": False,
            "recovered": True,
            "idem_key": key,
        }, span="dispatch", enabled=ctx["trace_on"])
        _settle_step(step, int(step.get("idx") or 0), ctx["goal"], ctx["cwd"],
                     ctx["verifier_runner"], ctx["max_attempts"],
                     hook=ctx["hook"], journal_on=ctx["trace_on"])
        n += 1
    return n


def _so_rounds(ctx) -> None:
    """多轮执行：修复轮 → 就绪批 → 预算闸 → 并行/串行执行。"""
    steps = ctx["steps"]
    for rnd in range(ctx["max_rounds"]):
        if _so_recover_queued(ctx) > 0:
            _so_unblock_ready(steps)
        # [Phase 0] 全局修复轮：上一轮失败的步骤重新入队；依赖已恢复的
        # blocked 步骤也重新入队。真正的“重写计划”留给 goal_mode/autopilot
        # 的 replan（后续阶段），这里先用有界修复轮，绝不无限重试。
        if rnd > 0:
            for s in steps:
                v = s.get("verdict") if isinstance(s.get("verdict"), dict) else {}
                if s.get("status") == "failed" and v.get("verdict") == "fail":
                    s["status"] = "pending"
                    s["task"] = _repair_task(s, v)
            _so_unblock_ready(steps)
        pending = [s for s in steps if s.get("status") == "pending"]
        if not pending:
            break
        ctx["rounds"] += 1

        # 一轮内反复取“就绪批”：每批最多 P 个互不依赖的步骤。
        # P=1 时批大小 1，顺序与旧实现一致（含修复回合不插队）。
        while True:
            ready = _so_ready_list(ctx)
            if not ready:
                break
            # 同批不许写同一路径：写作用域冲突的步骤自动落到下一批。
            batch = _batch_ready(ready, steps, ctx["p_max"])
            # [2026-10-25 省 token 架构] 本轮总预算到点：不再开新步骤，
            # 剩余 pending 如实标 skipped（不谎报 done，也不悄悄丢）。
            if _so_budget_hit(ctx):
                break
            if ctx["dispatch_on"] and ctx["p_max"] > 1 and len(batch) > 1:
                _so_run_parallel(ctx, batch)
            else:
                for idx in batch:
                    _so_run_one(ctx, idx)


def _so_ready_list(ctx) -> list:
    """按拓扑序挑就绪步骤；依赖失败的标 blocked 并发事件。"""
    steps = ctx["steps"]
    ready = []
    for idx in _topo_order(steps):
        step = steps[idx]
        if step.get("status") != "pending":
            continue
        blocked_by = None
        waiting = False
        for d in step.get("depends_on") or []:
            if not (0 <= int(d) < len(steps)):
                continue
            _st = steps[int(d)].get("status")
            if _st in ("failed", "blocked", "queued"):
                blocked_by = int(d)
                break
            # unverified 依赖不阻塞后继（产出仍可参考），但也不会被当成
            # done 去满足“依赖已完成”的语义：汇总里单独记未验证。
            if _st not in ("done", "unverified"):
                waiting = True
        if blocked_by is not None:
            step["status"] = "blocked"
            step["error"] = "依赖步骤未完成"
            _emit(ctx["hook"], "self_orchestration_step_blocked", {
                "text": "第 %d 步被阻塞：依赖 %d 未完成"
                        % (idx + 1, blocked_by + 1),
                "idx": idx,
            })
            continue
        if waiting:
            continue        # 依赖还在跑/待跑，不能进这一批
        ready.append(idx)
    return ready


def _so_budget_hit(ctx) -> bool:
    """本轮总预算到点：剩余 pending 如实标 skipped 并返回 True。"""
    _bgt = _turn_budget()
    if not (_bgt and _used_tokens(ctx["before"]) >= _bgt):
        return False
    steps = ctx["steps"]
    _left = [s for s in steps if s.get("status") == "pending"]
    for s in _left:
        s["status"] = "skipped"
        s["error"] = "token 预算用尽"
    ctx["budget_stopped"] = True
    _used = _used_tokens(ctx["before"])
    _emit(ctx["hook"], "self_orchestration_budget_stop", {
        "text": "token 预算用尽：跳过 %d 个未开始步骤" % len(_left),
        "used": _used, "limit": _bgt,
        "skipped": [int(s.get("idx") or 0) for s in _left],
    })
    _journal("note", {"reason": "token_budget", "used": _used, "limit": _bgt,
                      "skipped": [int(s.get("idx") or 0) for s in _left]},
             span="budget", enabled=ctx["trace_on"])
    return True


def _so_finish(ctx) -> dict:
    """收尾：再回捞一次 → 汇总 → 落盘 → end 事件。"""
    steps = ctx["steps"]
    # 收尾再回捞一次：max_rounds=1 时也能把已完成的排队项收回来；
    # 依赖它的步骤来不及续跑，会如实留在 blocked/pending，不谎报 done。
    _so_recover_queued(ctx)
    ok = all(s.get("status") == "done" for s in steps)
    reason = ""
    if not ok:
        _st = [s.get("status") for s in steps]
        if ctx["budget_stopped"]:
            reason = "token 预算用尽"
        elif any(x in ("failed", "blocked", "queued", "pending") for x in _st):
            reason = "存在失败/阻塞/排队/未开始步骤"
        else:
            reason = "存在未能验证的步骤"
    output = _summary(ctx["goal"], steps, ctx["rounds"], reason)
    # [2026-11-07] 步骤级失败沉淀：失败/未验证 -> 一条 failure lesson（可被下一轮
    # 拆解召回）。放在汇总之后、落盘之前：即使写经验失败也不影响本轮结果。
    lesson = _learn_from_steps(ctx, reason)
    if ctx["append_to_history"]:
        ctx["history"].append({"role": "assistant", "content": output})
    after = _usage_snapshot()
    usage = _usage_delta(ctx["before"], after)
    _journal("note", {
        "summary": output[:1000], "ok": ok, "rounds": ctx["rounds"],
        "lesson": lesson,
    }, span="done", enabled=ctx["trace_on"])
    ctx["trace_status"] = "ok" if ok else "fail"
    res = {
        "ok": ok,
        "handled": True,
        "output": output,
        "reason": reason,
        "mode": mode(),
        "run_id": ctx["run_id"],
        "trace_id": ctx["trace_id"],
        "dispatch": bool(ctx["dispatch_on"]),
        "parallelism": int(ctx["p_max"] if ctx["dispatch_on"] else 1),
        "workers": [str(getattr(w, "name", "") or "")
                    for w in (ctx["workers"] or [])],
        "plan": ctx["plan"],
        "steps": steps,
        "deliveries": [s.get("delivery") for s in steps if s.get("delivery")],
        "delivery_problems": [p for s in steps
                              for p in (s.get("delivery_problems") or [])],
        "evidence": [e for s in steps for e in (s.get("evidence") or [])],
        "rounds": ctx["rounds"],
        "lesson": lesson,
        "usage": usage,
    }
    if ctx["persist"]:
        payload = dict(res)
        payload["task"] = ctx["goal"]
        payload["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
        payload["cwd"] = ctx["cwd"]
        _persist(ctx["run_id"], payload)
    _emit(ctx["hook"], "self_orchestration_end", {
        "text": output, "ok": ok, "rounds": ctx["rounds"],
        "run_id": ctx["run_id"], "trace_id": ctx["trace_id"],
    })
    return res


def _so_fail(ctx, e) -> dict:
    """异常收口：记录并返回结构化失败（KeyboardInterrupt 仍在 wrapper 上抛）。"""
    _qnote(e, "agent/self_orchestration:run")
    output = "[失败] 单机自编排异常：%s: %s" % (type(e).__name__, e)
    if ctx["append_to_history"]:
        ctx["history"].append({"role": "assistant", "content": output})
    _journal("note", {"error": output[:500]}, span="error",
             enabled=ctx["trace_on"])
    _emit(ctx["hook"], "self_orchestration_end", {
        "text": output, "ok": False, "rounds": ctx["rounds"],
        "trace_id": ctx["trace_id"],
    })
    return {"ok": False, "handled": True, "output": output,
            "reason": "%s: %s" % (type(e).__name__, e),
            "mode": mode(), "run_id": ctx["run_id"],
            "trace_id": ctx["trace_id"],
            "plan": {}, "steps": [], "evidence": [], "rounds": ctx["rounds"],
            "usage": _usage_delta(ctx["before"], _usage_snapshot())}


def _so_finalize(ctx) -> None:
    """finally：释放递归锁、收 trace、恢复主 history。"""
    _RUN.active = False
    if ctx["trace_id"]:
        try:
            from ..observe import trace as _T
            _T.end(ctx["trace_status"])
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "agent/self_orchestration:trace-end")
    try:
        from ..state import STATE as _ST2
        _ST2["_history"] = ctx["history"]
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:state-history-restore")
    try:
        from .loop import _set_turn_history as _set_hist
        _set_hist(ctx["history"])
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "agent/self_orchestration:turn-history-restore")
