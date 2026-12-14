"""Plan Mode（计划模式）。

[2026-10-02 新增 · 三模式集成]

约束：进入 PLAN_DRAFTING 后，拦截所有写/执行类工具，只允许读取、搜索、分析。
产出：《实施计划》（目标概述/现状分析/任务拆解/风险评估/执行步骤），
写入 plan_state.json，状态转 PLAN_AWAITING_APPROVAL，等 /approve。
批准 -> PLAN_APPROVED 并解除工具限制；拒绝 -> PLAN_REJECTED。
"""
from __future__ import annotations

from .base import (
    BaseMode, ModeContext, PLAN_BLOCKED, WRITE_TOOLS, SHELL_TOOLS,
    state_file, read_json, write_json,
)

# 状态机
PLAN_DRAFTING = "PLAN_DRAFTING"
PLAN_AWAITING_APPROVAL = "PLAN_AWAITING_APPROVAL"
PLAN_APPROVED = "PLAN_APPROVED"
PLAN_REJECTED = "PLAN_REJECTED"
ALL_PLAN_STATES = (PLAN_DRAFTING, PLAN_AWAITING_APPROVAL,
                   PLAN_APPROVED, PLAN_REJECTED)

_PLAN_FILE = "plan_state.json"


class PlanMode(BaseMode):
    name = "plan"
    prefix = "/plan"
    priority = 10
    desc = "计划模式：先读先规划，拦截写操作，产出计划等 /approve"

    def lifecycle(self) -> list:
        return list(ALL_PLAN_STATES)

    # ── 进入 ──────────────────────────────────────────
    def enter(self, ctx: ModeContext) -> None:
        st = read_json(state_file(_PLAN_FILE))
        st.update({
            "goal": ctx.goal,
            "state": PLAN_DRAFTING,
            "plan": st.get("plan") or "",
            "created": st.get("created") or "",
        })
        write_json(state_file(_PLAN_FILE), st)

    # ── 拦截：写/执行一律阻断 ─────────────────────────
    def intercept_tool(self, action: str, ctx: ModeContext = None) -> bool:
        st = read_json(state_file(_PLAN_FILE))
        # 已批准 -> 放行
        if st.get("state") == PLAN_APPROVED:
            return True
        return action not in PLAN_BLOCKED

    def blocked_reason(self, action: str) -> str:
        if action in SHELL_TOOLS:
            return "计划模式禁止执行命令，请先 /approve 或改为只读分析"
        if action in WRITE_TOOLS:
            return "计划模式禁止修改文件，请先 /approve"
        return "计划模式禁止该操作"

    # ── 提示扩展 ──────────────────────────────────────
    def prompt_extension(self) -> str:
        return ("【计划模式】\n"
                "你现在不能直接改文件、不能执行命令。只允许读取、搜索、分析。\n"
                "先摸清现状，再输出一份结构化实施计划：目标概述 / 现状分析 / "
                "任务拆解 / 风险评估 / 执行步骤。\n"
                "输出后停下，等用户 /approve 才能进入执行。")

    # ── 审批 ──────────────────────────────────────────
    def set_plan(self, plan_text: str) -> dict:
        st = read_json(state_file(_PLAN_FILE))
        st["plan"] = str(plan_text or "")
        st["state"] = PLAN_AWAITING_APPROVAL
        return write_json(state_file(_PLAN_FILE), st)

    def approve(self) -> dict:
        st = read_json(state_file(_PLAN_FILE))
        if st.get("state") != PLAN_AWAITING_APPROVAL:
            return {"ok": False, "reason": "当前没有待批准的计划", "state": st.get("state")}
        st["state"] = PLAN_APPROVED
        write_json(state_file(_PLAN_FILE), st)
        return {"ok": True, "state": PLAN_APPROVED, "plan": st.get("plan", "")}

    def reject(self) -> dict:
        st = read_json(state_file(_PLAN_FILE))
        st["state"] = PLAN_REJECTED
        st["plan"] = ""
        write_json(state_file(_PLAN_FILE), st)
        return {"ok": True, "state": PLAN_REJECTED}

    def status(self) -> dict:
        return read_json(state_file(_PLAN_FILE))

    def exit(self, ctx: ModeContext) -> None:
        # 退出不清状态，保留供展示/续跑
        return None
