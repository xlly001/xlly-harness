# -*- coding: utf-8 -*-
"""[R143-S2 出账] 回合准备与收尾漏斗（从 `agent/loop.py` 下沉）。

2026-11-15 的 L2（回归待取结论）+ S2（回合事件发布桥）把 `loop.py` 从
1199 推到 1277 行，越过 1200 文件预算，文件基线被迫 10→11。本模块按
`code_budget_test.BASELINE_OVERLONG_FILES` 注释里**既定的出账路径**，把
以下四个函数整段下沉（与 2026-10-27 `agent/turn_io.py` 同一手法）：

  · `_prepare_turn`          —— 回合开头的一次性守卫与全局状态挂载；
  · `_append_pending_verify` —— `run_agent` 的唯一收尾漏斗；
  · `_te_emit`               —— 回合事件总线的 fail-soft 桥（工具段也用）；
  · `_reap_orphans_once`     —— 后台任务每进程一次的清点。

函数体逐字未改；只把两处跨模块依赖改为延迟导入（`kernel` 模块级安全，
`_set_turn_history` 在函数体内导入以避开与 loop 的循环）。`agent/loop.py`
反向导入并保留同名重导出，所以 `loop._prepare_turn` /
`loop._append_pending_verify` / `loop._te_emit`（含
`inspect.getsource(LOOP._prepare_turn)` 的测试）路径不变。
"""
from __future__ import annotations

from ..quiet import note as _qnote
from . import kernel

# [0.28] 后台任务清点只做一次（每进程）。放模块级而不是函数属性，
# 是为了让含义一眼可见：这是「启动后第一次跑回合时顺手回收」的开关。
_REAPED_JOBS = False


def _te_emit(fn, *args, **kwargs):
    """[S2 2026-11-15] 往监控大屏的事件总线投一条回合事件。

    `turn_events.emit` 自身是 fail-soft 的（发布异常只记账不抛），这里再包一层
    是因为**导入**也可能失败（裁剪包 / 并行开发）。大屏不在线时 emit 直接返回
    False，主循环零感知、零阻塞。
    """
    try:
        from .. import turn_events as _te
        getattr(_te, fn)(*args, **kwargs)
    except Exception as _e:                          # noqa: BLE001
        _qnote(_e, "agent/loop:turn_events")


def _reap_orphans_once():
    """[0.28] 启动后第一次跑回合时清点一次后台任务（每进程一次）。"""
    global _REAPED_JOBS
    if _REAPED_JOBS:
        return
    _REAPED_JOBS = True
    try:
        from ..storage import jobs as _j28
        _j28.reap_orphans()
    except Exception as _e28:                       # noqa: BLE001
        _qnote(_e28, "agent/loop:reap_orphans")


def _prepare_turn(history, user_input):
    """回合开头的一次性守卫与全局状态挂载；返回 STATE（失败时为空 dict）。

    抽成独立函数只为让 `run_agent` 的**主循环**可读（A3）。这里不做任何
    流程判断：重试计数清零、任务结论钉子按会话清理、临时解锁工具按配置
    锁回、线程本地历史挂载、STATE/history 暴露、入口日志。每一步的失败
    都按原实现吞掉，绝不阻断回合。
    """
    # [S2 2026-11-15] 回合开始事件：`_prepare_turn` 是每个回合的第一个动作，
    # 挂在这里比挂在 `run_agent` 更贴近语义，也不会撑大贴线函数。
    _te_emit("turn_start")
    _reap_orphans_once()

    # [2026-10-16 修·真缺陷] 换会话就清掉"任务关键结论"钉子（进程级全局）。
    # [2026-11-03] 换会话同时清零各种进程级运行时计数（LLM/工具/在途/重复/批次，
    # 全部是「当前会话口径」）；逻辑收在 agent/runtime_reset，loop 只留一个入口。
    try:
        from .compact import pins_session_guard as _pin_guard
        from ..state import STATE as _ST_pin
        if _pin_guard(_ST_pin.get("session")):
            from .runtime_reset import reset_runtime_counters
            reset_runtime_counters()
    except Exception as _e_pin:                        # noqa: BLE001
        from ..quiet import note as _qnote_pin
        _qnote_pin(_e_pin, "agent/loop:pin-session")
    try:
        kernel.retry.reset()
    except Exception as _e:
        _qnote(_e, "agent/loop.py:855")

    # [2026-10-05 修 · 让 [tools] lock_after_turn 真正生效]
    def _lock_transient_now():
        from ..tools.registry import lock_transient
        lock_transient()
    try:
        from .. import config as _cfg
        _tcfg = (_cfg.CFG.get("tools") or {}) if isinstance(
            getattr(_cfg, "CFG", None), dict) else {}
        if bool(_tcfg.get("lock_after_turn", True)):
            _lock_transient_now()
    except Exception:
        # 读配置失败时保持保守行为（锁回去），与改动前一致
        try:
            _lock_transient_now()
        except Exception as _e:
            _qnote(_e, "agent/loop.py:880")

    # [2026-10-11] 把本轮对话历史挂到线程本地，供子 Agent 工具取用。
    # 单处跨模块依赖：延迟导入 `_set_turn_history`，避开与 loop 的模块级循环。
    try:
        from .loop import _set_turn_history as _set_hist
        _set_hist(history)
    except Exception as _e:
        _qnote(_e, "agent/loop.py:893")

    # 载入全局状态（供日志与工具使用）
    try:
        from ..state import STATE
    except Exception:
        STATE = {}

    try:
        from .. import logger
        logger.info(f"用户输入：{str(user_input)[:100]}",
                    tag="agent", session=STATE.get("session"))
    except Exception as _e:
        _qnote(_e, "agent/loop:142")
    # 把当前 history 暴露给工具（context_status / context_clean 等要用）
    try:
        STATE["_history"] = history
    except Exception as _e:
        _qnote(_e, "agent/loop:147")
    # [2026-11-15 L2] 新回合先清上一轮遗留的「回归待取结论」记账：
    # 它是**一次性**提醒，清晚了会把上一轮的自改提示贴到本轮答复尾巴上。
    try:
        STATE.pop("pending_verify", None)
    except Exception as _e_pv:
        _qnote(_e_pv, "agent/loop:pending_verify-clear")
    # [2026-11-08 产品策略] 新回合先清暂停标记，避免上一轮"等待决定"污染本轮。
    try:
        from ..safety.human_judgment import clear_pending as _clear_dec
        _clear_dec()
    except Exception as _e_dec:
        _qnote(_e_dec, "agent/loop:decision-clear")
    return STATE


def _append_pending_verify(text):
    """把 `pending_verify` 里的回归 job 变成一句用户可见提示（并清空）。

    字段挂在进程级 `state.STATE` 上（与 `_history` 同一约定），**不写进
    history**：它是一次性提醒，不是对话内容。取完即清，避免下一轮复用。
    """
    # [S2 2026-11-15] 回合结束事件：`_append_pending_verify` 是 `run_agent`
    # 的唯一收尾漏斗，十来个 return 都会经过这里。
    _te_emit("turn_end")
    if not isinstance(text, str):
        return text
    try:
        from ..state import STATE
        jobs = STATE.pop("pending_verify", None) or []
    except Exception:                                        # noqa: BLE001
        return text
    ids = [str(j.get("job_id") or "") for j in jobs if isinstance(j, dict)]
    ids = [i for i in ids if i]
    if not ids:
        return text
    try:
        from ..i18n import t
        note = t("self_upgrade.pending_verify", job_id=", ".join(ids))
    except Exception:                                        # noqa: BLE001
        return text
    return (text + "\n\n" + note) if text else note
