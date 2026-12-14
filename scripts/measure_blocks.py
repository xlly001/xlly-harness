# -*- coding: utf-8 -*-
"""渲染宽度测量：多档终端宽度 + 溢出检测。

溢出（最宽行 > 终端宽）比偏窄严重得多——窄只是难看，溢出会换行、
把边框冲散。所以每档都同时报「达标数」和「溢出数」。

用法：
    python scripts/measure_blocks.py              # 默认测 80/120/160
    python scripts/measure_blocks.py 60 100 200   # 指定宽度
"""
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("NO_COLOR", "1")

from xlly_harness.cli import rich as R          # noqa: E402
from xlly_harness.cli import rich_advanced as RA  # noqa: E402
from xlly_harness.cli import statusbar as SB    # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def dw(s):
    s = ANSI.sub("", str(s))
    w = 0
    for ch in s:
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def patch(width):
    f = lambda: width  # noqa: E731
    SB._tw = f
    RA._tw = f
    R._term_width = f
    # widths 也要盖住（部分块直接调用它）
    from xlly_harness.cli import widths as WD
    WD.term_width = lambda *a, **k: width


BLOCKS = [
    ("table", {"type": "table", "title": "示例表格",
               "headers": ["模块", "工具数", "代码行", "实测项", "状态"],
               "rows": [["win_sys", 5, 325, 3, "通过"], ["win_ui", 7, 251, 1, "通过"]]}),
    ("kv_grid(cols=4)", {"type": "kv_grid", "cols": 4,
                         "pairs": {"模块": "22 个", "工具": "53 个", "代码": "3400 行", "实测": "42 项"}}),
    ("panel_grid(cols=3)", {"type": "panel_grid", "cols": 3, "panels": [
        {"title": "查询类", "lines": ["win_dev 工具链检测", "win_health 体检一屏汇总"]},
        {"title": "管理类", "lines": ["win_service 服务启停", "win_reg 注册表读写"]},
        {"title": "交互类", "lines": ["win_ui 窗口截图剪贴板", "win_ocr 图片文字识别"]}]}),
    ("compare", {"type": "compare",
                 "left": {"title": "Windows", "items": ["53 个工具", "22 个模块", "完整"]},
                 "right": {"title": "Linux", "items": ["0 个工具", "空白", "待补"]}}),
    ("stat_group", {"type": "stat_group", "items": [
        {"label": "电量", "value": "98", "unit": "%"}, {"label": "温度", "value": "41", "unit": "C"},
        {"label": "内存", "value": "70", "unit": "%"}, {"label": "磁盘", "value": "11.9", "unit": "%"},
        {"label": "进程", "value": "295", "unit": ""}, {"label": "端口", "value": "12", "unit": ""}]}),
    ("metric", {"type": "metric", "items": [
        {"label": "CPU", "value": "23", "unit": "%"}, {"label": "内存", "value": "70", "unit": "%"},
        {"label": "磁盘", "value": "12", "unit": "%"}, {"label": "网络", "value": "3", "unit": "MB"}]}),
    ("gauge", {"type": "gauge", "value": 72, "max": 100, "label": "CPU", "unit": "%"}),
    ("line_chart", {"type": "line_chart", "label": "趋势", "data": [1, 3, 2, 5, 4, 6, 5, 7]}),
    ("stacked_bar", {"type": "stacked_bar", "items": [
        {"name": "已用", "value": 70}, {"name": "空闲", "value": 30}]}),
    ("heatmap", {"type": "heatmap", "rows": [[1, 2, 3], [4, 5, 6]],
                 "rowlabels": ["r1", "r2"], "collabels": ["c1", "c2", "c3"]}),
    ("gantt", {"type": "gantt", "total": 10, "tasks": [
        {"name": "任务A", "start": 0, "end": 4}, {"name": "任务B", "start": 3, "end": 9}]}),
    ("bar_chart", {"type": "bar_chart", "label": "分布",
                   "items": [{"name": "a", "value": 5}, {"name": "b", "value": 3}]}),
    ("sparkline", {"type": "sparkline", "label": "sp", "data": [1, 4, 2, 6, 3, 7]}),
    ("box", {"type": "box", "title": "盒子", "style": "round", "lines": ["一行内容"]}),
    ("banner", {"type": "banner", "text": "横幅标题", "subtitle": "副标题"}),
    ("icon_list", {"type": "icon_list", "items": [
        {"text": "项一", "status": "ok"}, {"text": "项二", "status": "warn"},
        {"text": "项三", "status": "error"}, {"text": "项四", "status": "ok"},
        {"text": "项五", "status": "warn"}, {"text": "项六", "status": "ok"}]}),
    ("list", {"type": "list", "items": ["第一条内容", "第二条内容", "第三条内容",
                                        "第四条内容", "第五条内容", "第六条内容"]}),
    ("numbered", {"type": "numbered", "items": ["第一步操作", "第二步操作", "第三步操作",
                                                "第四步操作", "第五步操作", "第六步操作"]}),
    ("card", {"type": "card", "title": "卡片", "body": "正文", "footer": "尾注"}),
    ("section", {"type": "section", "title": "小节标题"}),
    ("progress", {"type": "progress", "label": "进度", "value": 40, "max": 100}),
    ("steps", {"type": "steps", "items": [{"title": "第一步", "status": "done"},
                                          {"title": "第二步", "status": "running"},
                                          {"title": "第三步", "status": "pending"},
                                          {"title": "第四步", "status": "pending"}]}),
    ("title", {"type": "title", "text": "标题文字"}),
    ("text", {"type": "text", "text": "一段正文示例，用来验证软断行宽度。"}),
]


def run_at(width):
    patch(width)
    rows = []
    for name, blk in BLOCKS:
        try:
            txt = R.render_block(blk)
            if isinstance(txt, list):
                txt = "\n".join(str(x) for x in txt)
            ws = [dw(l) for l in str(txt).splitlines() if l.strip()]
            top = max(ws) if ws else 0
            rows.append((name, top, top / float(width)))
        except Exception as e:
            rows.append((name, -1, -1.0))
    return rows


WIDTHS = [int(x) for x in sys.argv[1:]] or [80, 120, 160]
ALL = {}
for w in WIDTHS:
    ALL[w] = run_at(w)

print("%-22s %s" % ("块类型", "".join("%14s" % ("%d 列" % w) for w in WIDTHS)))
print("-" * (22 + 14 * len(WIDTHS)))
total_over = {w: 0 for w in WIDTHS}
total_ok = {w: 0 for w in WIDTHS}
for i, (name, _b) in enumerate(BLOCKS):
    cells = []
    for w in WIDTHS:
        n, top, ratio = ALL[w][i]
        if top < 0:
            cells.append("%14s" % "渲染失败")
        elif top > w:
            cells.append("%14s" % ("溢 %d" % top))
            total_over[w] += 1
        else:
            if ratio >= 0.75:
                total_ok[w] += 1
            cells.append("%14s" % ("%d/%.0f%%" % (top, ratio * 100)))
    print("%-22s %s" % (name, "".join(cells)))

print("-" * (22 + 14 * len(WIDTHS)))
for w in WIDTHS:
    print("%d 列：溢出 %d 项 / 达标 %d 项 / 共 %d 项"
          % (w, total_over[w], total_ok[w], len(BLOCKS)))
