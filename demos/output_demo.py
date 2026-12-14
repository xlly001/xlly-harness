#!/usr/bin/env python3
"""XLLY 输出格式总演示：把项目里所有和 agent 输出相关的渲染代码调一遍。

覆盖链路:
  [1] cli/render.py        基础渲染引擎（render 工具的后端）
  [2] cli/rich.py          富文本块渲染（styled_output 的后端）
  [3] cli/rich_advanced.py 图形化块（donut/gauge/line_chart/heatmap/gantt...）
  [4] cli/logo.py          LOGO 逐行渐变
  [5] tools/dataviz.py     data_table 表格组件
  [6] cli/output_util.py   markdown 文本 -> 富文本块
  [7] cli/repl.py          思考框 / 彩虹条 / 上下文条 / 用户框（过程反馈）
  [8] tools/render_tool.py render 工具全类型
  [9] tools/styled.py      styled_output 块校验

用法:
  python output_demo.py            # 全部
  python output_demo.py 2 3        # 只看第 2、3 节
"""
import os
import sys

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")
os.environ.setdefault("TERM", "xterm-256color")

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

WANT = set(sys.argv[1:])
OK, BAD = [], []


def sec(n, title):
    print("\n\033[1;38;2;120;200;255m" + "=" * 64 + "\033[0m")
    print("\033[1;38;2;255;200;120m" + "  [%s] %s" % (n, title) + "\033[0m")
    print("\033[2;38;2;150;160;180m" + "-" * 64 + "\033[0m")


def run(tag, fn):
    try:
        fn()
        OK.append(tag)
    except Exception as e:
        BAD.append((tag, "%s: %s" % (type(e).__name__, e)))
        print("  \033[38;2;255;120;120m[!!] %s 失败: %s: %s\033[0m"
              % (tag, type(e).__name__, e))


def part1():
    sec(1, "cli/render.py 基础渲染引擎")
    from xlly_harness.cli import render as R
    run("h1/h2/h3", lambda: (R.h1("一级标题 h1"), R.h2("二级标题 h2"),
                             R.h3("三级标题 h3")))
    run("状态行", lambda: (R.success("所有检查通过"), R.warn("备份膨胀到 83M"),
                           R.error("端口被占用"), R.info("建议重启服务")))
    run("列表", lambda: (R.bullet(["第一项", "第二项", "第三项"]),
                         R.numbered(["第一步", "第二步"])))
    run("键值", lambda: R.kv({"版本": "0.25.1", "模型": "DeepSeek-V4.1-Flash",
                              "端口": "8765"}))
    run("表格", lambda: R.table(["模块", "行数", "说明"],
                                [["loop.py", "412", "主循环"],
                                 ["repl.py", "1930", "TUI"],
                                 ["render.py", "260", "渲染"]]))
    run("水平线", lambda: (R.hr(), R.blank(1)))
    run("面板", lambda: R.panel("下一步", ["运行 xlly 看新 UI",
                                           "测试 3 种场景",
                                           "有问题回滚"]))
    run("进度条", lambda: (R.progress(331000, 600000, label="上下文"),
                           R.progress(45, 100, label="磁盘")))
    run("柱状图", lambda: R.bar_chart({"tools": 163, "agent": 12,
                                       "storage": 8, "web": 5}))
    run("迷你曲线", lambda: R.sparkline([3, 5, 4, 8, 6, 9, 7, 11, 14, 12, 15]))
    run("目录树", lambda: R.tree({"xlly_harness/": {
        "agent/": {"loop.py": "", "prompt.py": ""},
        "cli/": {"repl.py": "", "render.py": ""},
        "tools/": {"registry.py": ""}}}))
    run("大字", lambda: R.big_text("XLLY"))
    run("步骤条", lambda: R.step_bar(2, 12, 5.6))
    run("彩色 LOGO", lambda: R.logo("  /\\_/\\\n ( o.o )\n  > ^ <"))


RICH_BLOCKS = [
    {"type": "title", "text": "一级标题 title"},
    {"type": "subtitle", "text": "二级标题 subtitle"},
    {"type": "text", "text": "普通正文 text 段落"},
    {"type": "colored", "text": "着色正文 colored（gold）", "color": "gold"},
    {"type": "note", "text": "说明 note 小字"},
    {"type": "quote", "text": "引用 quote"},
    {"type": "hr"},
    {"type": "success", "text": "success 成功"},
    {"type": "warn", "text": "warn 警告"},
    {"type": "error", "text": "error 错误"},
    {"type": "section", "title": "章节 section"},
    {"type": "list", "items": ["列表项 A", "列表项 B", "列表项 C"]},
    {"type": "numbered", "items": ["第一步", "第二步", "第三步"]},
    {"type": "kv", "pairs": {"电量": "100%", "温度": "36.5C",
                             "存储": "36G", "网络": "WiFi"}},
    {"type": "kv_grid", "pairs": {"版本": "0.25.1", "进程": "1",
                                  "端口": "8765", "模型": "flash"}, "cols": 2},
    {"type": "table", "headers": ["模块", "行数", "说明"],
     "rows": [["repl.py", "1930", "TUI"], ["rich.py", "1097", "块渲染"]],
     "aligns": ["left", "right", "left"]},
    {"type": "tree", "root": "xlly_harness/", "children": [
        {"name": "cli/", "children": [{"name": "repl.py"},
                                      {"name": "rich.py"}]},
        {"name": "tools/", "children": [{"name": "registry.py"}]}]},
    {"type": "card", "title": "卡片 card", "body": "卡片正文", "footer": "脚注"},
    {"type": "callout", "kind": "warn", "title": "提示 callout",
     "text": "这是一条提示"},
    {"type": "quote_box", "text": "引用框 quote_box"},
    {"type": "columns", "items": [{"title": "左边", "lines": ["a", "b"]},
                                  {"title": "右边", "lines": ["c", "d"]}]},
    {"type": "progress", "label": "上下文", "value": 331000, "max": 600000},
    {"type": "steps", "items": [{"title": "调研", "status": "done"},
                                {"title": "实现", "status": "running"},
                                {"title": "审查", "status": "pending"}]},
    {"type": "metric", "items": [{"label": "电量", "value": "100", "unit": "%",
                                  "color": "ok"},
                                 {"label": "温度", "value": "36.5", "unit": "C",
                                  "color": "warn"}]},
    {"type": "stat_group", "items": [{"label": "上下文", "value": "331k",
                                      "color": "info"},
                                     {"label": "工具", "value": "163",
                                      "color": "ok"}]},
    {"type": "sparkline", "label": "CPU", "data": [3, 5, 4, 8, 6, 9, 14, 12]},
    {"type": "bar_chart", "label": "模块行数", "items": [
        {"name": "tools", "value": 163}, {"name": "agent", "value": 12},
        {"name": "cli", "value": 40}]},
    {"type": "compare", "left": {"title": "方案 A", "items": ["快", "省电"]},
     "right": {"title": "方案 B", "items": ["稳", "费流量"]}},
    {"type": "diff", "add": ["新增 render_block 分支"], "del": ["旧日志裸打印"]},
    {"type": "badges", "items": [{"text": "ok", "color": "green"},
                                 {"text": "慢", "color": "yellow"},
                                 {"text": "挂", "color": "red"}]},
    {"type": "timeline", "items": [
        {"time": "09:20", "title": "开始渲染升级", "desc": "改用真彩渐变"},
        {"time": "09:45", "title": "自检通过", "desc": "无回归"}]},
    {"type": "log", "lines": [{"level": "info", "text": "服务已启动"},
                              {"level": "warn", "text": "余额偏低"},
                              {"level": "error", "text": "连接超时"}]},
    {"type": "next_steps", "items": ["看用量", "看配置", "重启生效"]},
    {"type": "refs", "items": [{"n": 1, "text": "项目 rich.py",
                                "path": "xlly_harness/cli/rich.py"}]},
    {"type": "uncertain", "text": "不确定 16.0.0 是否在所有终端都生效"},
    {"type": "code", "code": "def render_block(b):\n    return dispatch(b)",
     "lang": "python"},
]


def part2():
    sec(2, "cli/rich.py 富文本块渲染（styled_output 后端）")
    from xlly_harness.cli import rich
    for b in RICH_BLOCKS:
        run("rich:%s" % b["type"],
            (lambda bb: lambda: print(rich.render_rich([bb])))(b))


ADV_BLOCKS = [
    {"type": "donut", "value": 72, "max": 100, "label": "完成度"},
    {"type": "ring", "value": 3, "max": 12, "label": "步骤"},
    {"type": "gauge", "value": 38, "max": 100, "label": "CPU", "unit": "%"},
    {"type": "gauge", "value": 82, "max": 100, "label": "内存", "unit": "%"},
    {"type": "line_chart", "label": "上下文增长",
     "data": [12, 18, 25, 31, 29, 44, 52, 61, 58, 72], "height": 6,
     "fill": True},
    {"type": "heatmap", "label": "24h 负载",
     "rowlabels": ["周一", "周二", "周三"],
     "collabels": ["0", "6", "12", "18"],
     "rows": [[1, 4, 9, 3], [2, 6, 8, 4], [3, 8, 10, 6]]},
    {"type": "gantt", "total": 12, "tasks": [
        {"name": "调研", "start": 0, "end": 3},
        {"name": "实现", "start": 3, "end": 9},
        {"name": "审查", "start": 9, "end": 12}]},
    {"type": "stacked_bar", "items": [{"name": "tools", "value": 60},
                                      {"name": "cli", "value": 30},
                                      {"name": "agent", "value": 10}]},
    {"type": "panel_grid", "cols": 2, "panels": [
        {"title": "手机", "lines": ["电量 100%", "温度 36.5C"]},
        {"title": "服务", "lines": ["端口 8765", "进程 1 个"]}]},
    {"type": "icon_list", "items": [
        {"text": "自检", "status": "ok", "hint": "全绿"},
        {"text": "备份", "status": "warn", "hint": "83M"},
        {"text": "磁盘", "status": "ok"}]},
    {"type": "banner", "text": "XLLY", "subtitle": "真彩输出引擎 v16"},
    {"type": "box", "title": "小结", "lines": ["干了什么：接入图形块",
                                               "结果：9 类链路全通"],
     "style": "round"},
    {"type": "box", "title": "双线盒子", "lines": ["style=double"],
     "style": "double"},
]


def part3():
    sec(3, "cli/rich_advanced.py 图形化块")
    from xlly_harness.cli import rich  # noqa: F401
    from xlly_harness.cli import rich_advanced  # noqa: F401
    for b in ADV_BLOCKS:
        run("adv:%s" % b["type"],
            (lambda bb: lambda: print(rich.render_rich([bb])))(b))


def part4():
    sec(4, "cli/logo.py LOGO 逐行渐变")
    from xlly_harness.cli import logo
    run("list_logos", lambda: print("  可用 logo: "
                                    + ", ".join(logo.list_logos())))
    run("render", lambda: print(logo.render()))
    run("divider", lambda: print(logo.divider("=", 40)))


def part5():
    sec(5, "tools/dataviz.py data_table 表格组件")
    from xlly_harness.cli import rich
    from xlly_harness.tools import dataviz
    arg = {
        "title": "工具占用排行",
        "columns": [
            {"key": "name", "label": "工具"},
            {"key": "chars", "label": "字符", "format": "comma",
             "align": "right"},
            {"key": "tok", "label": "token", "format": "int",
             "align": "right"},
            {"key": "rate", "label": "占比", "format": "pct:1",
             "align": "right"},
        ],
        "rows": [
            {"name": "shell", "chars": 5120, "tok": 1300, "rate": 0.152},
            {"name": "styled_output", "chars": 4096, "tok": 1020,
             "rate": 0.121},
            {"name": "find_tools", "chars": 2048, "tok": 510, "rate": 0.061},
        ],
        "sort_by": "chars", "desc": True, "summary": True,
        "footer": "数据来源：tool_context_stats",
    }
    run("dataviz.render", lambda: print(dataviz.render(arg)))
    run("normalize -> rich",
        lambda: print(rich.render_rich([dataviz.normalize(arg)])))


def part6():
    sec(6, "cli/output_util.py markdown 文本 -> 富文本块")
    from xlly_harness.cli import output_util as OU
    from xlly_harness.cli import rich
    md = ("# 报告标题\n\n这是正文，带 **加粗** 和 `代码`。\n\n"
          "## 小标题\n\n- 第一项\n- 第二项\n\n"
          "| 模块 | 行数 |\n| --- | --- |\n| repl.py | 1930 |\n"
          "| rich.py | 1097 |\n\n1. 第一步\n2. 第二步\n")

    def _go():
        blocks = OU._text_to_blocks(md)
        print("  解析出 %d 个块: %s"
              % (len(blocks), ", ".join(b.get("type", "?") for b in blocks)))
        print(rich.render_rich(blocks))
    run("_text_to_blocks", _go)


def part7():
    sec(7, "cli/repl.py 过程反馈（思考框/彩虹条/上下文条/用户框）")
    from xlly_harness.cli import repl
    run("思考框标题", lambda: print("  " + repl._think_title() + "\033[0m"))
    run("思考框边框逐行渐变",
        lambda: [print("  " + repl._think_edge(i) + "│ 边框行 %d" % i
                       + "\033[0m") for i in range(4)])
    run("思考正文色",
        lambda: print("  " + repl._think_body_color() + "│ 正文前景色"
                      + "\033[0m"))
    run("彩虹条",
        lambda: [print("  " + repl._rainbow_bar(r, 30) + "\033[0m  ratio=%.1f"
                       % r) for r in (0.0, 0.5, 1.0)])
    run("上下文条", lambda: print("  " + repl._ctx_bar(0.55, 24) + "\033[0m"))
    run("用户框", lambda: print(repl._user_box("主人你好喵", tag="你")))


def part8():
    sec(8, "tools/render_tool.py render 工具全类型")
    from xlly_harness.tools import render_tool
    cases = [
        ("h1", "服务报告"), ("h2", "资源占用"), ("ok", "一切正常"),
        ("warn", "温度偏高"), ("err", "端口被占用"), ("info", "重启生效"),
        ("kv", {"电量": "100%", "温度": "36.5C"}),
        ("table", {"headers": ["模块", "行数"], "rows": [["repl.py", "1930"]]}),
        ("bullet", ["甲", "乙"]), ("numbered", ["一", "二"]),
        ("progress", {"cur": 331000, "total": 600000, "label": "上下文"}),
        ("bar", {"tools": 163, "agent": 12}),
        ("spark", [3, 5, 8, 6, 9, 12]),
        ("tree", {"a/": {"b.py": ""}, "c/": {"d.py": ""}}),
        ("panel", {"title": "小结", "lines": ["通了", "无回归"]}),
        ("big", "XLLY"), ("step", {"n": 2, "total": 12, "elapsed": 5.6}),
    ]
    for t, d in cases:
        run("render:%s" % t, (lambda tt, dd: lambda: (
            print("  %s" % render_tool.render(tt, dd))))(t, d))


def part9():
    sec(9, "tools/styled.py styled_output 块校验")
    from xlly_harness.tools import styled
    run("合法块", lambda: print("  " + styled._styled_output(
        [{"type": "title", "text": "ok"}])))
    run("非法块拦截", lambda: print("  " + styled._styled_output(
        [{"type": "input_list_placeholder", "text": "x"}])))


PARTS = {"1": part1, "2": part2, "3": part3, "4": part4, "5": part5,
         "6": part6, "7": part7, "8": part8, "9": part9}


def main():
    keys = sorted(WANT) if WANT else sorted(PARTS)
    for k in keys:
        fn = PARTS.get(k)
        if not fn:
            continue
        try:
            fn()
        except Exception as e:
            BAD.append((k, "%s: %s" % (type(e).__name__, e)))
            print("  \033[38;2;255;120;120m[!!] 第 %s 节整体失败: %s\033[0m"
                  % (k, e))

    print("\n\033[1;38;2;120;200;255m" + "=" * 64 + "\033[0m")
    print("\033[1;38;2;140;255;180m  渲染通过 %d 项\033[0m" % len(OK))
    if BAD:
        print("\033[1;38;2;255;140;140m  失败 %d 项:\033[0m" % len(BAD))
        for tag, err in BAD:
            print("    - %s -> %s" % (tag, err))
    else:
        print("\033[1;38;2;140;255;180m  全部通过，无异常\033[0m")


if __name__ == "__main__":
    main()
