"""批量任务脚本模式（0.28 新增）。

一个 `.task` 文件 = 一份「按顺序做完 N 件事」的清单：

    task: 把 docs/ 下的旧链接全部修好
    on_error: continue
    confirm: high
    retry: 1
    ---
    1. 扫描 docs/ 里所有死链，列成表
    2. 逐个替换成新域名
       替换前先备份一份到 docs/_bak/
    - 用 markdown-link-check 复验
    * 输出一份改动清单

解析见 `parser.py`，执行见 `runner.py`。两者都**不依赖模型**：
`runner.run_batch(..., run_step=...)` 可以注入假的执行函数，测试因此不需要
任何 API key、也不烧 token。
"""

from .parser import parse, render_plan
from .runner import run_batch

__all__ = ["parse", "render_plan", "run_batch"]
