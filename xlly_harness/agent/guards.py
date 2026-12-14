# -*- coding: utf-8 -*-
"""[2026-10-27 第二十八刀] 思考闸门（reasoning guard）四道闸（A2）。

从 `agent/loop.py` 整段下沉，**逐字未改**。背景：agent 会在 reasoning 里把
同一个决策反复推演几十行，明知该执行却出不来；这里在**流式阶段**就掐断。

四道闸只做判断，不改生成逻辑、不改渲染：
  1. 长度：单轮思考累计字符上限（`_guard_limits` 读预设）；
  2. 循环：最新 30 字探针在缓冲里出现 ≥N 次；
  3. 步数：由 `_resolve_step_guard` 提供阈值（run_agent 自己判）；
  4. 退化：`text_signals.guard_check_degrade`（大量无信息短句）。

触发后发 warning/note 事件、记日志、抛 `ReasoningGuard` 掐断当前流。
`agent/loop.py` 反向导入并保留同名重导出（测试按 `L._DEGRADE_MSG` /
`L.ReasoningGuard` / `L._guard_feed` 取值）。
"""
from __future__ import annotations

from ..quiet import note as _qnote
from .text_signals import guard_check_degrade as _guard_check_degrade
from .turn_io import _emit


_REASONING_MAX_CHARS = 4000   # 闸 1：单轮思考累计字符上限
_DUP_SEG = 30                 # 闸 2：重复片段长度（字符）
_DUP_LIMIT = 3                # 闸 2：同一片段出现次数上限
_STEP_GUARD = 0               # [2026-10-04] 兜底默认改为 0（不限）：闸门不压能力上限
                             #      （0 = 不限制步数）


def _guard_limits():
    """闸 1/2 阈值：读预设的 reasoning_max_chars / dup_limit，0=不限。"""
    try:
        from .. import config as _c
        rmc = int(getattr(_c, "REASONING_MAX_CHARS", _REASONING_MAX_CHARS) or 0)
        dl = int(getattr(_c, "DUP_LIMIT", _DUP_LIMIT) or _DUP_LIMIT)
        return rmc, dl
    except Exception:
        return _REASONING_MAX_CHARS, _DUP_LIMIT


def _resolve_step_guard():
    """闸 3 阈值：读当前预设的 agent.step_guard；0 表示不限制。"""
    try:
        from .. import config
        return int(getattr(config, "STEP_GUARD", _STEP_GUARD) or 0)
    except Exception:
        return _STEP_GUARD


def _resolve_turn_budget():
    """[2026-10-25 省 token 架构] 单轮硬 token 预算；0 = 关（默认）。

    与 `_resolve_step_guard` 同一口径：只读 config，不在本文件留第二份默认值，
    免得调了配置不生效。非法/负数一律当 0（关），绝不变成"每轮立刻停"。
    """
    try:
        from .. import config
        return max(0, int(getattr(config, "TURN_TOKEN_BUDGET", 0) or 0))
    except Exception:
        return 0


# ── 单轮工具调用硬闸（[2026-11-09] 自主动作成本护栏的一段）──────────────
# 放在 guards.py 而不是 loop.py：loop.py 已到 1200 行棘轮线，且这里本就是
# "执行前先判"的闸门族。函数只在 `_run_tool_phase` 开头调用。
DEFAULT_MAX_TOOL_CALLS_PER_TURN = 300


def _turn_tool_calls(history) -> int:
    """数本轮（最后一条 user 消息之后）已计划的工具调用次数。

    只认 assistant 消息上的 ``tool_calls``；工具结果消息（role=tool）不重复计数。
    取不到结构就按 0 —— 宁可少算，也不因统计层异常误停正常任务。
    """
    n = 0
    for m in reversed(history or []):
        if not isinstance(m, dict):
            continue
        if m.get("role") == "user":
            break
        try:
            n += len(m.get("tool_calls") or [])
        except Exception:                                       # noqa: BLE001
            pass
    return n


def _tool_budget_stop(msg, hook, history, step) -> str:
    """单轮工具调用硬闸：超限即返回用户可见说明，**一个工具都不再执行**。

    [2026-11-09 新增·自主动作硬护栏] `max_steps` 只限模型往返次数，不限
    一批里塞多少个工具；一轮里并发几十个工具完全可能。这个闸在**执行之前**
    判，超限就直接收工（run_agent 收到返回串即结束本轮，不再发起模型调用），
    对应"单会话工具调用次数"在本轮内的那一段；跨轮的会话累计由 goal_mode
    的 `GOAL_MAX_TOOL_CALLS` 在轮末复查。

    调用序约定：run_agent 先 ``history.append(msg)`` 再进工具段，所以
    ``_turn_tool_calls(history)`` 已含本批计划数，减掉它才是"已执行"。
    """
    try:
        from .. import config as _c
        _cap = int(getattr(_c, "MAX_TOOL_CALLS_PER_TURN", 0) or 0)
    except Exception:                                           # noqa: BLE001
        _cap = 0
    if _cap <= 0:
        _cap = DEFAULT_MAX_TOOL_CALLS_PER_TURN
    _planned = len(msg.get("tool_calls") or [])
    _used = max(0, _turn_tool_calls(history) - _planned)
    if _used + _planned <= _cap:
        return ""
    try:
        from ..i18n import t as _t
        _why = _t("agent.gate.tool_calls", limit=_cap, used=_used)
    except Exception:                                           # noqa: BLE001
        _why = ("本轮工具调用达到上限 %d 次（已执行 %d 次）"
                % (_cap, _used))
    try:
        from ..config_loader import log_step_gate
        log_step_gate("max_tool_calls", _used + _planned, _cap)
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "agent/guards.py:tool_budget")
    _emit(hook, "end", {"status": "max-tool-calls"})
    return _why



_REASONING_MSG = "思考已过长，立即停止推演，直接执行或输出最终答案"

# 闸 4：退化检测。阈值与判定已移入 `agent/text_signals.py`（0.44.2 抽出）；
# 这里只保留给模型看的文案（现有测试按 `L._DEGRADE_MSG` 取同一个对象）。
_DEGRADE_MSG = ("思考已退化——你正在用大量无信息的单字行碎句空转，"
                "立刻停止推演，直接输出最终答案或调用工具")
# [2026-10-10 fix] 闸门文案按原因分派。
# 原来 _DEGRADE_MSG 定义了却全项目无人引用（只出现 1 次，就是定义本身），
# 退化时模型收到的是长度闸的「思考已过长」——指令和病因对不上。
# 原字符串带的 "[reasoning_guard]" 是日志 tag，不该混进给模型看的提示正文，故一并去掉。
_GUARD_MSG = {
    "长度": _REASONING_MSG,
    "循环": "思考在重复同一段内容，立刻停止复读，直接执行或输出最终答案",
    "退化": _DEGRADE_MSG,
}


def _guard_note_text(reason):
    """闸门中断后注入 history 的提示正文（按原因选文案）。

    单独抽成函数是为了可测：注入点在 run_agent 内部，
    测试想钉死「退化时不再收到长度闸文案」只能靠它。
    """
    return _GUARD_MSG.get(reason or "", _REASONING_MSG)


class ReasoningGuard(Exception):
    """思考闸门触发。不是错误，是主动掐断流。

    单独定一个类型，是为了让主循环能把它和 API 异常区分开：
    前者要继续走（注入提示后重来），后者才中止回合。
    """

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _guard_new_state():
    """一轮 run_agent 内的思考闸门状态。"""
    return {"chars": 0, "buf": "", "fired": set()}


def _guard_fire(state, reason, hook, step):
    """触发闸门：发事件、记日志、抛异常。

    fired 集合保证同一种闸一轮只触发一次——否则注入提示后模型又被掐一次，
    就变成死循环了。
    """
    if reason in state["fired"]:
        return
    state["fired"].add(reason)
    try:
        _emit(hook, "warning", {
            "text": f"思考闸门触发（{reason}）：已中断推演",
            "kind": reason, "chars": state["chars"], "step": step + 1,
        })
        # [2026-10-05 更正] 原注释写「前端没有 warning 的渲染分支，等前端加上
        # 后可撤」。前端分支**已经加上了**（cli/turn_render.py 的 warning
        # 分支，P0-2 收敛时补的）。但这条 note **仍然保留不撤**，因为两者
        # 载荷不同：
        #   warning 带 kind/chars/step，渲染成 "! 思考闸门触发（重复） 第 N 步"
        #   note    带「累计 N 字」与「已中断推演重来」的后续动作说明
        # 撤掉 note 会丢掉累计字数与动作说明，属于信息减少，不是去重。
        _emit(hook, "note", {
            "text": f"思考闸门：{reason}（累计 {state['chars']} 字），已中断推演重来",
        })
    except Exception as _e:
        _qnote(_e, "agent/loop.py:621")
    try:
        from .. import logger
        logger.info(f"思考闸门触发 {reason} chars={state['chars']} "
                    f"step={step + 1}", tag="reasoning_guard")
    except Exception as _e:
        _qnote(_e, "agent/loop.py:627")
    raise ReasoningGuard(reason)


def _guard_feed(state, text, hook, step):
    """把流式的思考分片喂进闸门。触发时抛 ReasoningGuard。"""
    if not text:
        return

    # [2026-10-10 fix] stopped 只该停「统计缓冲」这一件事，不该顺手停掉监管。
    # 原实现在这里直接 return，于是退化闸一响（stopped=True）chars 就冻住，
    # 后面的闸 1（长度）也永远不会再触发——实测：触发退化后再喂 1400 字
    # 碎碎念，三道闸全哑，本轮剩下的思考彻底无人看管。
    # 用户要的是「不再继续累积 reasoning」，不是「整轮放弃」。
    state["chars"] += len(text)

    _rmc, _dupl = _guard_limits()
    # 闸 1：长度。必须在 stopped 之前判：它是退化闸之后唯一的兜底。
    if _rmc and state["chars"] > _rmc:
        _guard_fire(state, "长度", hook, step)

    if state.get("stopped"):
        # 缓冲不再累积（分片仍由调用方照常 emit 给前端），闸 2/4 依赖缓冲，
        # 一并跳过；此时由闸 1 继续兜底。
        return

    state["buf"] += text

    # 闸 2：循环——用最新的一段当探针，数它在全文里出现了几次。
    # 之所以用「最后 N 字」而不是全量切片统计：模型绕圈时，最新生成的那段
    # 必然是重复内容；全量切片在长文本下是 O(n²)，每次 delta 都跑不起。
    buf = state["buf"]
    if len(buf) >= _DUP_SEG * _dupl:
        probe = buf[-_DUP_SEG:]
        if probe.strip() and buf.count(probe) >= _dupl:
            _guard_fire(state, "循环", hook, step)

    # 闸 4：退化（大量无信息短句）。放最后，让前面两道更明确的闸先有机会拦。
    if _guard_check_degrade(state):
        state["stopped"] = True
        _guard_fire(state, "退化", hook, step)
