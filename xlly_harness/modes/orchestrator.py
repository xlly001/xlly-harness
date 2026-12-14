"""ModeOrchestrator：三模式统一调度器。

[2026-10-02 新增 · 三模式集成]

职责：
  · 解析前缀（复用 router.parse_modes）
  · 管理模式实例（plan / team / goal）
  · 合并叠加约束（优先级排序、工具权限取最严、提示拼接）
  · 编排生命周期（按优先级依次 enter）

与旧 router 的关系：router 负责"解析"，orchestrator 负责"调度 + 约束合并"。
未命中任何模式时 dispatch 返回 activated=False，核心循环直接放行，
保证默认对话行为 100% 不变。
"""
from __future__ import annotations

from .base import BaseMode, ModeContext, WRITE_TOOLS, SHELL_TOOLS
from .plan_mode import PlanMode
from ..quiet import note as _qnote


class DeclarativeMode(BaseMode):
    """声明式模式：把 mode_registry 的 ModeSpec 适配成 BaseMode。

    team / goal 先用它占位（行为 = 提示扩展 + 写权限约束），
    后续里程碑可替换为带完整逻辑的专用类。
    """

    def __init__(self, spec):
        super().__init__()
        self.name = spec.name
        self.prefix = spec.prefix
        self.priority = spec.priority
        self.desc = spec.desc
        self._pe = spec.prompt_extension or ""
        self._write = bool(spec.write_allowed)
        self._approval = bool(spec.needs_approval)

    def enter(self, ctx: ModeContext) -> None:
        return None

    def intercept_tool(self, action: str, ctx: ModeContext = None) -> bool:
        if not self._write and (action in WRITE_TOOLS or action in SHELL_TOOLS):
            return False
        return True

    def prompt_extension(self) -> str:
        return self._pe


class ModeOrchestrator:
    def __init__(self):
        self._modes = {}
        self.register(PlanMode())
        # team / goal 用声明式适配（保留既有行为）
        try:
            from . import mode_registry as _reg
            for name in ("team", "goal"):
                spec = _reg.get_mode(name)
                if spec:
                    self.register(DeclarativeMode(spec))
        except Exception as _e:
            _qnote(_e, "modes/orchestrator.py:61")

    # ── 注册 ─────────────────────────────────────────
    def register(self, mode) -> bool:
        if isinstance(mode, BaseMode) and mode.name:
            self._modes[mode.name] = mode
            return True
        return False

    def get(self, name) -> BaseMode:
        return self._modes.get(str(name or "").strip().lower())

    def all(self) -> list:
        return sorted(self._modes.values(), key=lambda m: m.priority)

    # ── 解析 ─────────────────────────────────────────
    def parse(self, line: str):
        from .router import parse_modes
        return parse_modes(line)

    def _sorted(self, names) -> list:
        seen, out = set(), []
        for n in names or []:
            m = self._modes.get(n)
            if m and m.name not in seen:
                seen.add(m.name)
                out.append(m)
        out.sort(key=lambda m: m.priority)      # 优先级升序：plan -> team -> goal
        return out

    # ── 约束合并 ─────────────────────────────────────
    def intercept(self, names, action: str, ctx: ModeContext = None) -> bool:
        """叠加模式下是否放行某工具：任一模式禁止即禁止。"""
        for m in self._sorted(names):
            if not m.intercept_tool(action, ctx):
                return False
        return True

    def resolve(self, names, ctx: ModeContext = None) -> dict:
        ms = self._sorted(names)
        return {
            "modes": [m.name for m in ms],
            "priority_order": [m.name for m in ms],
            "allow_write": (all(m.intercept_tool("write_file", ctx) for m in ms)
                            if ms else True),
            "needs_approval": any(m.name == "plan" for m in ms),
            "prompt_extension": "\n\n".join(
                m.prompt_extension() for m in ms if m.prompt_extension()),
        }

    # ── 调度 ─────────────────────────────────────────
    def dispatch(self, line: str, ctx: ModeContext = None) -> dict:
        names, rest = self.parse(line)
        if not names:
            return {"activated": False, "modes": [], "rest": line,
                    "allow_write": True, "prompt_extension": ""}
        try:
            from .router import _unquote      # 去掉 "..." 引号
            rest = _unquote(rest)
        except Exception as _e:
            _qnote(_e, "modes/orchestrator.py:121")
        ctx = ctx or ModeContext(goal=rest)
        ctx.goal = rest or ctx.goal
        for m in self._sorted(names):
            try:
                m.enter(ctx)
            except Exception as _e:
                _qnote(_e, "modes/orchestrator.py:128")
        out = self.resolve(names, ctx)
        out.update({"activated": True, "rest": rest})
        return out


# 进程级单例
ORCH = ModeOrchestrator()
