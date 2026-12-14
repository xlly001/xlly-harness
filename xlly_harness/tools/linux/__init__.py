# -*- coding: utf-8 -*-
"""Linux 桌面工具子包。

[2026-10-03 新增 · P2] 对标 Windows 侧那 78 个工具，把 Linux 桌面的
「能看见、能操作」这一层补上。

为什么单独建子包而不是平铺：
    tools/ 根目录已经有一百多个模块了，平台专用的东西按平台归堆更好找 ——
    后面 macOS 也是同样处理（tools/macos/）。

加载方式：tools/__init__.py 的 _tool_module_names() 里专门加了一段扫描，
把这里的 *.py 按 xlly_harness.tools.linux.<模块> 的形式补进加载列表。
"""
