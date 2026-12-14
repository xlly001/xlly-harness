#!/usr/bin/env python3
"""TUI 命中几何 · 外生比对测试。

[2026-10-26 专家团] 为什么要有这个文件
=====================================
原有 `tests/tui_app_test.py::t151` 只断言 `hm.at(中心点) is r` —— 命中图自己
和自己的自引用断言。只要 `composer_hit_map` 内部自洽，**画在哪里它都不管**，
所以"按钮看得见、点不中"的缺陷能长期存活：

    150 列实测：composer 状态行的「设置」绘制在第 119 列，
    而命中区给的是 127-132 —— 用户点自己看见的字，什么也不会发生。

根因是三份互相矛盾的坐标实现：
  · `tui_app.composer_hit_map` 用 ``m + COMPOSER_COL0``（= m+3）
  · `tui_mouse._click` 兜底分支用 ``m+2``
  · 首页分支用 ``pad+2``
而真实绘制是 ``m + 1 + 框内下标``（render_frame 前置 m 空格，
composer_lines 内是「竖轨 + 框内 1 空格 + 文字」的相对排版）。

本测试用**外生比对**：拿 `render_frame` 的真实帧，按**显示列**（CJK 双宽
走 `U.cw`，不是 Python 字符下标）切出命中区对应的片段，断言该片段里确实
是那个按钮的文字。这样任何"渲染改了、命中没跟"的漂移都会立刻变红。

覆盖：10 个 mock 状态 × 6 种尺寸 × 侧栏开/关两大几何分支。
"""

import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("XLLY_TUI_OFFLINE", "1")
# [2026-10-26] 用系统临时目录做隔离数据根：本测试只渲染不落盘，
# 但 import 链可能触发数据根初始化 —— 绝不能污染仓库真实 data/。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_hit_geo_")

from xlly_harness.cli import tui_app as V          # noqa: E402
from xlly_harness.cli import ui_spec as U          # noqa: E402

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

#: action -> 该按钮在帧里必然出现的文字（与 QUICK_BUTTONS 对齐）
#: [2026-10-31 用户「左边已经有模型按钮了」] 去掉 "model"：按钮行不再有「模型」，
#: 模型入口只在状态行左侧（meta 段）与面板里，不在 QUICK_BUTTONS 之列。
_QUICK_TEXT = {"settings": "设置", "commands": "命令",
               "sessions": "会话",
               "help": "帮助", "sidebar": "侧栏"}

#: 这些 mock 打开的是**整屏对话框或内联斜杠面板**，composer 不渲染，
#: 命中图必须为空（否则等于让用户点空白处触发按钮）。
#: 判定依据是 `_render_frame_inner`：非 palette/commands 且非 box 的 dialog
#: 会提前 return 走整屏，连 composer 都不画。
_NO_COMPOSER = {"files", "palette", "help", "sessions", "models"}

MOCKS = ("chat", "welcome", "streaming", "shell", "sidebar",
         "help", "sessions", "models", "files", "palette")
# [2026-10-31 多排按钮] 补 40/52 两档：<62 列时快捷按钮折到状态行上方，
# 命中区必须带**各自的屏幕行号**，否则折行后的按钮全叠在状态行上点不中。
SIZES = ((40, 20), (52, 20), (60, 20), (80, 24), (100, 30), (120, 34),
         (150, 40), (200, 50))


def slice_cols(row, x0, x1):
    """按**显示列**切出 [x0, x1]（1-based，含端点）的子串。

    [坑] 不能用 ``row[x0-1:x1]``：帧里含 CJK 双宽字符，Python 字符下标
    与终端显示列不是一回事（这正是第一版探针误报 MISS 的原因）。
    """
    out = []
    col = 1
    for ch in row:
        if col > x1:
            break
        if col >= x0:
            out.append(ch)
        col += U.cw(ch)
    return "".join(out)


def _plain(frame):
    return [_ANSI.sub("", ln) for ln in frame]


def main():
    ok = fail = 0
    checked = 0

    def check(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
        else:
            fail += 1
            print("  [FAIL] %s  %r" % (name, detail))

    for mock in MOCKS:
        for cols, rows in SIZES:
            st = V.build_mock(mock)
            frame = _plain(V.render_frame(st, cols, rows))
            geo = V.composer_geom(st, cols, rows)
            tag = "%s@%dx%d" % (mock, cols, rows)
            y = geo["y"]
            row = frame[y - 1] if 0 < y <= len(frame) else ""

            if mock in _NO_COMPOSER:
                check("%s 无 composer 时不给命中区" % tag,
                      not geo["quick"] and not geo["meta"],
                      (geo["quick"], geo["meta"]))
                continue

            check("%s 有快捷按钮命中区" % tag, bool(geo["quick"]), geo)
            for action, x0, x1, qy in geo["quick"]:
                checked += 1
                want = _QUICK_TEXT.get(action, "")
                qrow = frame[qy - 1] if 0 < qy <= len(frame) else ""
                seg = slice_cols(qrow, x0, x1)
                check("%s 命中区 %s 落在真实绘制上（行 %d）"
                      % (tag, action, qy),
                      want and want in seg, (x0, x1, qy, seg, qrow))

            # 命中区互不重叠（同屏行内；折行后不同行互不影响）
            for qy in set(_q[3] for _q in geo["quick"]):
                spans = sorted((x0, x1, a) for a, x0, x1, yy in geo["quick"]
                               if yy == qy)
                for (_a0, _a1, an), (b0, _b1, bn) in zip(spans, spans[1:]):
                    check("%s 行 %d 命中区不重叠 %s/%s" % (tag, qy, an, bn),
                          _a0 < b0, (an, _a0, _a1, bn, b0))

    # 命中图入口与几何出口必须同源
    st = V.build_mock("chat")
    geo = V.composer_geom(st, 100, 30)
    hm = V.composer_hit_map(st, 100, 30)
    for action, x0, x1, qy in geo["quick"]:
        r = hm.at(x0, qy)
        check("hit_map 与 composer_geom 同源 %s" % action,
              r is not None and r.action == action, (action, r))
    for action, x0, x1, yy in geo["meta"]:
        r = hm.at(x0, yy)
        check("meta 命中同源 %s" % action,
              r is not None and r.action == action, (action, r))

    print("\n命中区外生比对：%d 个按钮命中区已校验" % checked)
    print("通过 %d / 失败 %d" % (ok, fail))
    if fail:
        print("TUI 命中几何外生比对失败")
        return 1
    print("TUI 命中几何外生比对全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
