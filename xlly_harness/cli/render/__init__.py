# -*- coding: utf-8 -*-
"""正文渲染子包（cli.body_render 的职责拆分子模块）。

对外入口一律仍在 :mod:`xlly_harness.cli.body_render`：本包只沉淀实现，
不改变任何调用方路径。拆分为：

  · :mod:`.inline`    行内 Markdown -> 样式片段 / ANSI 片段
  · :mod:`.wrap`      按显示宽度折行（保留样式）
  · :mod:`.blocks`    块级正则、表格行判定、控制字符清理
  · :mod:`.tables`    管道表格排版 / 窄屏降级
  · :mod:`.stream`    纯文本逐行正文流 ``BodyStream``
  · :mod:`.md_stream` 可选库后端正文流 ``MarkdownBodyStream``
"""
