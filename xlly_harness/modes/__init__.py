"""模块化多模式架构（Mode Registry / Router）。

[2026-10-02 新增] 把 Plan / Team / Goal 三种模式统一成可注册、可叠加的模块。

设计：
  · mode_registry.py  模式注册表（每个模式带 prompt 扩展/工具拦截/生命周期钩子）
  · router.py         命令解析与路由（解析 /plan /team /goal 前缀，叠加生效）
  · state.py          当前模式组合与阶段持久化（current_mode_state.json）

默认放行：没有模式前缀时，一切照旧，不影响正常对话。
"""
from __future__ import annotations

from .mode_registry import (  # noqa: F401
    ModeSpec,
    MODES,
    register_mode,
    get_mode,
    list_modes,
    apply_stack,
    allow_tool,
    prompt_extension,
)
from .router import parse_modes, route, describe_stack  # noqa: F401
from .state import load_mode_state, save_mode_state, reset_mode_state, MODE_STATE_FILE  # noqa: F401

__version__ = "0.1.0"
