"""计划/模式状态的**只读**接口 —— CLI 的 `/plan` 之后"我在哪个模式、走到哪"。

[2026-10-05] 背景：CLI 有 `/plan`（先规划、拦写操作、等 `/approve`）与 `/approve` `/reject`，
而 Web 走的 HTTP 链路（`server/routes_chat.py` 命中 `/plan` `/team` `/goal` 前缀时）
是"注入模式约束后**直接执行**"，**从不进入待批准状态**。

也就是说：**Web 与 CLI 在这件事上是行为差异，不是接口缺失**。所以这里**只读**：

  GET /v1/plan/pending -> 当前模式状态（不改变任何东西）

**故意不提供** `/plan/approve` 与 `/plan/reject`：
在 Web 上放一个"批准"按钮，要么做不出效果（HTTP 链路压根不置 awaiting_approval），
要么就得把 CLI 那套"拦截写操作直到批准"搬到 HTTP 侧 —— 那会**改变用户从 Web 用 /plan 的行为**。
未经明确要求，不做这个行为变更（契约文档第八节记录了这次判断）。
"""
from __future__ import annotations

from ..i18n import t as _ti18n


def set_readonly(on: bool) -> dict:
    """切换「计划（只读）模式」的工具闸门状态。

    [2026-10-22 用户要求「计划模式只能计划，不能进行工作」]
    闸门本身早就有（tools/registry._mode_gate + mode_registry.plan_allows，
    只读白名单 deny-by-default），但 TUI 按 Tab 切模式时只改界面标签，
    从没通知后端，所以界面显示「计划中」、工具照样能写文件。这里补上。
    """
    from ..modes import state as ms
    st = ms.load_mode_state()
    if on:
        st["modes"] = ["plan"]
        st["phase"] = "planning"
        st["awaiting_approval"] = True
    else:
        st["modes"] = []
        st["phase"] = "idle"
        st["awaiting_approval"] = False
    ms.save_mode_state(st)
    return {"ok": True, "readonly": bool(on),
            "modes": st.get("modes"), "phase": st.get("phase")}


def plan_pending():
    """当前模式状态。**只读**：只调 `load_mode_state()`，不写任何文件。

    口径（与 routes_jobs 一致：能查到就是 200，不用 404 表达"没有"）：
    没有待批准计划时返回 `pending: false`，仍然是 200。
    """
    from ..modes import state as ms
    st = ms.load_mode_state()
    awaiting = bool(st.get("awaiting_approval"))
    phase = st.get("phase", "idle")
    # [2026-10-22 fix·用户反馈「计划模式结束了为什么输入框上面还有计划执行中」]
    # 实测 data/current_mode_state.json 会残留 {"phase":"executing",
    # "modes":["plan"],"plan":"","history":[],"steps":0} —— 计划早跑完了，
    # 文件没被重置，于是 TUI 的 _poll_plan 看到 modes 非空 + phase=executing
    # 就一直在输入框上方画「计划执行中」。
    # 深层原因：reset_mode_state() 定义了却全仓无人调用（只在 modes/__init__
    # 被导出）。这里不写盘（本接口承诺只读），只把「确实没有东西在跑」的
    # 状态如实归一成 idle，TUI 与 Web 都会立刻恢复正确显示。
    #
    # [2026-10-22 二修·用户反馈「还有 goal 也是同样的 bug」]
    # 第一版把条件写成「plan 空 + history 空 + steps=0」，对 goal 无效：
    # goal 跑过至少一步（steps_executed=1），steps 不为 0，于是不归一，
    # phase 仍报 executing，面板照样挂着"计划执行中"。
    # 正确判据是「引擎有没有活跃 job」，而不是「跑没跑过步骤」。
    _active_jid = ""
    try:
        from .routes_mode import _active_job
        _active_jid, _ = _active_job()
    except Exception:                                        # noqa: BLE001
        _active_jid = ""
    if (not awaiting and not _active_jid
            and phase in ("planning", "executing", "paused")):
        phase = "idle"
    # [2026-10-26 修·用户实测「莫名其妙启动了一个计划还让我批准」]
    # `awaiting_approval` 一个字段被两种语义复用：
    #   a) 只是把模式切到「计划」（routes_plan.set_readonly）→ phase="planning"，
    #      没有计划正文。它只是写闸门的开关，不存在"待批准的计划"；
    #   b) /plan 真的产出了计划 → phase="awaiting_approval"，plan 有正文。
    # 旧口径只看 `awaiting_approval`，于是 (a) 也会回 pending=True，TUI 弹出
    # 一个**内容为空**的「计划待批准」面板；用户下一次按 Enter（本意是发消息）
    # 被面板截获成"批准"，顺手跑了 /approve，界面就出现
    # 「已批准…／仅计划模式，没有后续模式要跑」这一串莫名其妙的输出。
    # 现在 pending 收紧为「阶段确实在等批准 + 有计划正文」。
    # 写闸门不受影响：它看的是 awaiting_approval（tools/registry._mode_gate）。
    _plan_txt = str(st.get("plan") or "").strip()
    _pending = (awaiting and str(phase) == "awaiting_approval"
                and bool(_plan_txt))
    return {
        "pending": _pending,
        "phase": phase,
        "modes": st.get("modes", []),
        "goal": st.get("goal", ""),
        "plan": st.get("plan", ""),
        # 写闸门是否开着（与「有待批准计划」是两件事，前端不要混用）
        "gate_armed": awaiting,
        "steps": st.get("steps", 0),
        # 执行进度：模式状态里的最近历史（TUI 用来显示「跑到哪一步」）
        "history": (st.get("history") or [])[-8:],
        "updated": st.get("updated", ""),
        # 明确告诉前端"能不能在这里批准"——Web 不支持，免得界面给出错误暗示
        "can_approve_here": False,
        "note": _ti18n("plan.note.readonly"),
    }
