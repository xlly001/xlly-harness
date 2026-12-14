# -*- coding: utf-8 -*-
"""TUI 面板子包（2026-11-10 新建）。

`cli/tui_panels.py` 是挂在 TUI 实例上的方法簇（Mixin，依赖 `tui_app`）；
本包放**可独立渲染**的纯函数面板：输入一份状态快照，输出文本帧，不 import
`tui_loop` / `tui_app`，便于单测与 CLI/WebUI 复用。

现有模块：
  · ``cost_meter`` —— 实时花费仪表（今日花费 / 剩余额度 / 预计耗尽时间）。
"""
