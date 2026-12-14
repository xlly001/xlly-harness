# `xlly_harness/cli/tui` —— TUI v2 内部包（迁移中）

本包是 TUI v2 的长期归属地；当前先从**终端适配层**开始迁移，
`cli/tui_app.py` / `cli/tui_loop.py` 仍保留为兼容壳。

## 目录

| 路径 | 作用 |
|---|---|
| `terminal/` | 终端适配接口、能力探测、输入事件、剪贴板等服务 |

## 迁移原则

1. 纯渲染 / 布局 / 状态 / 动作 / 对话框逐层迁入，旧文件保留 re-export；
2. 终端平台差异只允许出现在 `terminal/` 与 `xlly_harness/platforms/`；
3. 每阶段现有 `tests/tui_app_test.py`、`tests/tui_render_test.py`、audits、PTY 必须全绿。

详细接口见 [`terminal/README.md`](terminal/README.md)。
