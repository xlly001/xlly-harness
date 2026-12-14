#!/usr/bin/env python3
"""块渲染审计：把每种块在多种终端宽度下渲染一遍，找溢出 / 异常 / 空渲染。

为什么需要它：
  渲染层的 bug 不会报错，只会「难看」——比如并排块把右栏挤成一条竖线、
  长文本把整行顶出屏幕。这类问题只有把每种块真的渲染出来、量一遍每行的
  显示宽度（CJK 按 2 列算）才能发现。

用法：
    python3 tests/block_audit.py            # 全量审计
    python3 tests/block_audit.py compare    # 只测某几种块
退出码：0 全过；1 有问题。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import rich as R  # noqa: E402

WIDTHS = (40, 50, 60, 80, 100, 120, 160)
_ANSI = re.compile(r"\x1b\[[0-9;]*m")

LONG = "这是一句故意写得很长的中文说明文字，用来把窄终端撑爆，看看会不会溢出"
LONGP = "/data/data/com.termux/files/home/xlly-harness/xlly_harness/cli/rich_advanced.py"
LONGURL = "https://example.com/a/very/long/path/that/keeps/going/and/going/until/it/is/too/wide"

SAMPLES = {
    # ── 基础 ──
    "title": {"type": "title", "text": LONG},
    "subtitle": {"type": "subtitle", "text": LONG},
    "text": {"type": "text", "text": LONG},
    "note": {"type": "note", "text": LONG},
    "quote": {"type": "quote", "text": LONG},
    "hr": {"type": "hr"},
    "spacer": {"type": "spacer"},
    "success": {"type": "success", "text": LONG},
    "warn": {"type": "warn", "text": LONG},
    "error": {"type": "error", "text": LONG},
    "colored": {"type": "colored", "text": LONG, "color": "red"},
    "code": {"type": "code", "text": "def f():\n    return '" + LONGURL + "'",
             "code": "x = 1"},
    # ── 列表与键值 ──
    "list": {"type": "list", "items": [LONG, LONGP]},
    "numbered": {"type": "numbered", "items": [LONG, LONGP]},
    "kv": {"type": "kv", "pairs": {"很长的键名": LONG, "路径": LONGP}},
    "kv_grid": {"type": "kv_grid", "cols": 2,
                "pairs": {"a": LONG, "b": LONG, "c": LONGP, "d": LONGURL}},
    "table": {"type": "table",
              "headers": ["块", "原来的毛病", "现在"],
              "rows": [[LONG, LONGP, LONGURL], ["短", "短", "短"]]},
    "data_table": {"type": "data_table",
                   "columns": ["项目", "说明"],
                   "rows": [[LONG, LONGP]]},
    "tree": {"type": "tree", "root": "根目录/",
             "children": {"很长的子目录名字": {"再一层也很长的名字": ""}}},
    "section": {"type": "section", "title": LONG, "subtitle": LONG},
    "card": {"type": "card", "title": LONG, "body": LONG, "footer": LONGP},
    "callout": {"type": "callout", "kind": "warn", "title": LONG, "text": LONG},
    "columns": {"type": "columns", "cols": [[LONG, "短"], [LONGP, "也短"]]},
    "quote_box": {"type": "quote_box", "text": LONG, "source": LONGP},
    # ── 进度与数值 ──
    "progress": {"type": "progress", "label": LONG, "value": 67, "max": 100},
    "steps": {"type": "steps", "items": [
        {"title": LONG, "status": "done", "desc": LONGP},
        {"title": LONG, "status": "running"}]},
    "metric": {"type": "metric", "items": [
        {"label": LONG, "value": "89", "unit": "个", "delta": "+1"}]},
    "stat_group": {"type": "stat_group", "items": [
        {"label": LONG, "value": "36", "unit": "G"}]},
    "sparkline": {"type": "sparkline", "label": LONG,
                  "data": [1, 5, 3, 8, 2, 9, 4, 7, 6, 3]},
    "bar_chart": {"type": "bar_chart", "label": LONG, "items": [
        {"name": LONG, "value": 10}, {"name": LONGP, "value": 40}]},
    # ── 对比与状态 ──
    "compare": {"type": "compare",
                "left": {"title": LONG, "items": [LONG, LONGP]},
                "right": {"title": "短", "items": ["短", LONGP]}},
    "diff": {"type": "diff", "add": [LONGP], "del": [LONGP]},
    "badges": {"type": "badges", "items": [
        {"text": LONG, "color": "ok"}, {"text": LONGP, "color": "warn"}]},
    "timeline": {"type": "timeline", "items": [
        {"time": "12:24:58", "title": LONG, "desc": LONGP}]},
    "log": {"type": "log", "lines": [
        {"level": "info", "time": "12:24", "text": LONG}]},
    # ── 图形化 ──
    "donut": {"type": "donut", "value": 67, "max": 100, "label": LONG},
    "ring": {"type": "ring", "value": 67, "max": 100, "label": LONG},
    "gauge": {"type": "gauge", "value": 72, "max": 100, "label": LONG,
              "unit": "%", "zones": [60, 85]},
    "line_chart": {"type": "line_chart", "label": LONG, "height": 6,
                   "data": [1, 5, 3, 8, 2, 9, 4, 7]},
    "heatmap": {"type": "heatmap", "rows": [[1, 2, 3], [4, 5, 6]],
                "rowlabels": [LONG, LONGP], "collabels": [LONG, "b", "c"]},
    "gantt": {"type": "gantt", "total": 10, "tasks": [
        {"name": LONG, "start": 0, "end": 5}]},
    "stacked_bar": {"type": "stacked_bar", "items": [
        {"name": LONG, "value": 3}, {"name": LONGP, "value": 7}]},
    "panel_grid": {"type": "panel_grid", "cols": 2, "panels": [
        {"title": LONG, "lines": [LONG, LONGP]},
        {"title": "短", "lines": ["短"]}]},
    "icon_list": {"type": "icon_list", "items": [
        {"text": LONG, "status": "ok", "hint": LONGP}]},
    "banner": {"type": "banner", "text": LONG, "subtitle": LONGP},
    "box": {"type": "box", "title": LONG, "lines": [LONG, LONGP]},
    # ── 特殊 ──
    "next_steps": {"type": "next_steps", "items": [LONG, LONGP]},
    "refs": {"type": "refs", "items": [
        {"n": 1, "text": LONG, "url": LONGURL},
        {"n": 2, "text": LONGP, "path": LONGP}]},
    "uncertain": {"type": "uncertain", "text": LONG, "reason": LONGP},
}


def _plain(s):
    return _ANSI.sub("", s)


def _maxw(text):
    return max((R._dw(_plain(l)) for l in text.split("\n")), default=0)


def main(argv):
    want = set(argv[1:]) or None
    names = [n for n in SAMPLES if (want is None or n in want)]
    missing = (want or set()) - set(SAMPLES)
    for m in sorted(missing):
        print(f"  [!!] 没有样本：{m}")
    problems = []
    for w in WIDTHS:
        os.environ["COLUMNS"] = str(w)
        for name in names:
            blk = SAMPLES[name]
            try:
                out = R.render_block(blk)
            except Exception as e:
                problems.append((w, name, "异常", f"{type(e).__name__}: {e}"))
                continue
            plain = _plain(out)
            # 只把「未知类型 / 渲染为空 / 无效块」当成失败。
            # error 块本身就以 [!!] 开头，不能一律判失败（早期版本踩过这个坑）。
            if ("未知块类型" in plain or "渲染为空" in plain
                    or "无效块" in plain):
                problems.append((w, name, "渲染失败", plain.strip()[:70]))
                continue
            mx = _maxw(out)
            if mx > w:
                problems.append((w, name, "溢出", f"{mx} > {w}"))
    print(f"块类型 {len(names)} 种 x 宽度 {len(WIDTHS)} 档 "
          f"= {len(names) * len(WIDTHS)} 组\n")
    if not problems:
        print("全部通过：无溢出、无异常、无空渲染")
        return 0
    print(f"发现 {len(problems)} 处问题：")
    byblock = {}
    for w, name, kind, detail in problems:
        byblock.setdefault(name, []).append((w, kind, detail))
    for name, items in byblock.items():
        ws = sorted({w for w, _, _ in items})
        kinds = sorted({k for _, k, _ in items})
        print(f"  {name:<12} {'/'.join(kinds):<8} 宽度 {ws}  "
              f"例：{items[0][2]}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
