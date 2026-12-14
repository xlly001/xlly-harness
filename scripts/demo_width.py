# -*- coding: utf-8 -*-
"""同一份代码在不同终端宽度下的渲染对比。

回答「Termux 上跑出来跟 Windows 一样吗」——代码一样，但宽度不同，
自适应逻辑会给出不同布局。这里把同一批内容在几档宽度下渲染出来对比。

用法：python scripts/demo_width.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["NO_COLOR"] = "1"

from xlly_harness.cli import rich as R            # noqa: E402
from xlly_harness.cli import rich_advanced as RA  # noqa: E402
from xlly_harness.cli import statusbar as SB      # noqa: E402
from xlly_harness.cli import widths as WD         # noqa: E402
from xlly_harness.cli import inputbox as IB       # noqa: E402

BLOCKS = [
    ("列表（6 条）", {"type": "list", "items": [
        "服务已启动", "磁盘还剩 23.2GB", "PATH 有 8 条失效", "内存占 70%",
        "抓到 3 个服务故障", "开机耗时 53.8 秒"]}),
    ("指标（6 个）", {"type": "stat_group", "items": [
        {"label": "电量", "value": "98", "unit": "%"}, {"label": "温度", "value": "41", "unit": "C"},
        {"label": "内存", "value": "70", "unit": "%"}, {"label": "磁盘", "value": "12", "unit": "%"},
        {"label": "进程", "value": "295"}, {"label": "端口", "value": "12"}]}),
    ("折线", {"type": "line_chart", "label": "CPU", "data": [1, 3, 2, 5, 4, 6, 5, 7]}),
]

for width in (40, 60, 120):
    WD.term_width = lambda *a, **k: width
    SB._tw = lambda: width
    RA._tw = lambda: width
    R._term_width = lambda: width
    print("#" * 56)
    print("# 终端宽 %d 列（%s）" % (width, "手机竖屏" if width <= 60 else "桌面宽屏"))
    print("#" * 56)
    for name, blk in BLOCKS:
        try:
            print("-- %s --" % name)
            print(R.render_block(blk))
        except Exception as e:
            print("  [渲染失败] %s: %s" % (type(e).__name__, e))
    print("-- agent 回复框 --")
    print(IB._reply_box("C 盘剩 23.2GB，占 11.9%。\n另 PATH 里有 8 条失效路径。", tag="XLLY"))
    print()
