"""agent 常识库：**基本不会变**的稳定事实（编码/路径/原子写/引号/git/便携 Python/跨平台）。

入口有三个，缺一不可（"有实现没入口"是本项目最常见的病）：
  · agent 侧：`common_knowledge` 工具（见 tools/knowledge_tools.py）
  · 人侧：CLI `/knowledge [关键词]`
  · 代码侧：`from xlly_harness.knowledge import common`（如审计脚本要查"读源码用 utf-8-sig"）

**刻意不做每轮提示词注入**：那会白白增加每轮 token（性能优先）。
"""
from . import common  # noqa: F401

__all__ = ["common"]
