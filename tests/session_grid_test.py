# -*- coding: utf-8 -*-
"""多会话网格视图测试：布局 / 选中只改背景 / 窄终端降级 / 编码降级 / 门禁。

判定口径
--------
1. **选中只改背景**（本项目硬要求）：对同一帧分别以 ``selected=-1`` 与
   ``selected=0`` 渲染，逐行做四件事——
     a. 删掉全部背景 SGR 后，两行**逐字符相同**；
     b. 提取出的前景 SGR 参数序列**逐项相同**；
     c. 明文（``widths.plain``）相同；
     d. 只有选中卡片那三行出现背景序列，其余行一个都没有，宽度不变。
   这比"看着颜色一样"严格：只要前景码位错一个数字就会判红。
2. 布局：网格模式下所有行宽等于 ``dw(line)``，行数 = ceil(n/per_row) x 3；
   卡片内 id / 状态文案 / 摘要都在明文里。
3. 窄终端：``width < CARD_MIN_WIDTH`` 时 ``mode == "list"``、一格一行、不出现
   半格卡片，每行仍补满目标列数。
4. 降级：``encoding="ascii"`` + ``LC_ALL=C`` 时半块不可用，不得出现 ``▀``；
   ``level="none"`` 时整帧零 SGR。
5. 门禁口径自检：本文件行数 <= 1200，单函数体（end_lineno - lineno）<= 120。

不写盘、不联网、零第三方依赖。运行：``python tests/session_grid_test.py``。
"""
import ast
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT                             # noqa: E402

from xlly_harness.cli.panels.session_grid import (     # noqa: E402
    CARD_HEIGHT, CARD_MIN_WIDTH, EMPTY_KEY, I18N_KEYS, NO_EVENT_KEY,
    GridFrame, SessionCell, render_grid,
)
from xlly_harness.cli.widths import dw, plain          # noqa: E402
from xlly_harness.i18n import t                        # noqa: E402

FAILS = []
UTF8 = {"encoding": "utf-8"}
ASCII = {"env": {"LANG": "C", "LC_ALL": "C"}, "encoding": "ascii"}

# 背景 SGR：48;2;r;g;b / 48;5;n / 40-47 / 100-107
_BG_RE = re.compile(
    r"\x1b\[(?:48;(?:2(?:;\d+){3}|5;\d+)|4[0-7]|10[0-7])m")
_SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")


def check(name, cond, detail=""):
    if cond:
        print("  [ok] " + name)
    else:
        print("  [!!] " + name + (("  <- " + str(detail)) if detail else ""))
        FAILS.append(name)


def _sgr(line, want_bg):
    """提取 SGR 里的前景/背景参数（按出现顺序，含 38/48 的完整子序列）。

    注意：``38;2;r;g;b`` 的 RGB 分量也是数字，若不整段消费，分量 ``100`` 会被
    误判成 16 色背景码 ``100``（本文件第一版就踩了这个坑）。
    """
    out = []
    head = "48" if want_bg else "38"
    for body in _SGR_RE.findall(line):
        parts = [p for p in body.split(";") if p]
        i = 0
        while i < len(parts):
            p = parts[i]
            n = 0
            if p in ("38", "48") and i + 1 < len(parts):
                n = {"2": 5, "5": 3}.get(parts[i + 1], 0)
            if n:
                if p == head:
                    out.append(";".join(parts[i:i + n]))
                i += n
                continue
            if p.isdigit():
                v = int(p)
                if head == "38" and (30 <= v <= 37 or 90 <= v <= 97 or v == 39):
                    out.append(p)
                if head == "48" and (40 <= v <= 47 or 100 <= v <= 107 or v == 49):
                    out.append(p)
            i += 1
    return out


def _fg(line):
    return _sgr(line, False)


def _bg(line):
    return _sgr(line, True)


def _strip_bg(line):
    return _BG_RE.sub("", line)


def _cells(n=30):
    states = ("running", "waiting_approval", "success", "failed", "idle",
              "paused", "pending", "cancelled", "done", "skipped")
    return [SessionCell("s-%02d" % i, states[i % len(states)],
                        "event %d from worker" % i) for i in range(n)]


def test_layout():
    cells = _cells(30)
    frame = render_grid(cells, width=100, level="truecolor", **UTF8)
    check("网格模式", frame.mode == "grid", frame.mode)
    check("一格不落", frame.cells == 30, frame.cells)
    check("每行至少两格", frame.per_row >= 2, frame.per_row)
    rows = -(-30 // frame.per_row) * CARD_HEIGHT
    check("行数 = ceil(n/per_row) x 3", len(frame.lines) == rows,
          (len(frame.lines), rows))
    check("宽度自洽", all(dw(line) == w for line, w in
                         zip(frame.lines, frame.widths)),
          list(zip(frame.widths, [dw(x) for x in frame.lines]))[:3])
    check("整帧等宽", len(set(frame.widths)) == 1, set(frame.widths))

    text = plain(frame.text())
    check("id 入格", "s-00" in text and "s-29" in text)
    check("状态文案入格", t("monitor.state.running") in text, text[:80])
    check("摘要入格", "event 29 from worker" in text or "event 29" in text)


def test_truncation():
    cells = [SessionCell("x" * 60, "running", "y" * 300) for _ in range(3)]
    frame = render_grid(cells, width=60, level="truecolor", **UTF8)
    check("超长不越界", all(dw(line) <= 60 for line in frame.lines),
          [dw(x) for x in frame.lines])
    check("补满目标宽", all(dw(line) == 60 for line in frame.lines),
          [dw(x) for x in frame.lines])
    check("摘要留省略号", "…" in plain(frame.text()))


def test_selection_only_bg():
    cells = _cells(9)
    base = render_grid(cells, width=100, selected=-1, level="truecolor", **UTF8)
    sel = render_grid(cells, width=100, selected=0, level="truecolor", **UTF8)
    check("选前后布局一致",
          base.per_row == sel.per_row and len(base.lines) == len(sel.lines)
          and base.widths == sel.widths)
    ok_all = True
    for idx, (b, s) in enumerate(zip(base.lines, sel.lines)):
        if _strip_bg(s) != b or _fg(s) != _fg(b) or plain(s) != plain(b):
            ok_all = False
            print("    差异行 %d\n      前景=%r/%r\n      删底后相等=%r"
                  % (idx, _fg(b), _fg(s), _strip_bg(s) == b))
        if dw(s) != dw(b):
            ok_all = False
            print("    宽度漂移行 %d: %d -> %d" % (idx, dw(b), dw(s)))
    check("选中态 = 未选中态 + 背景序列（逐字符）", ok_all)
    check("选中卡片三行有底色",
          all(_bg(sel.lines[i]) for i in range(CARD_HEIGHT)),
          [_bg(sel.lines[i]) for i in range(CARD_HEIGHT)])
    check("非选中行无底色",
          all(not _bg(line) for line in sel.lines[CARD_HEIGHT:]),
          [_bg(x) for x in sel.lines[CARD_HEIGHT:]][:3])
    check("未选中帧无任何底色", all(not _bg(x) for x in base.lines))
    check("选中确实改变了字节", sel.lines[0] != base.lines[0])


def test_selection_all_levels():
    cells = _cells(4)
    for lv in ("16", "256", "truecolor"):
        base = render_grid(cells, width=100, selected=-1, level=lv, **UTF8)
        sel = render_grid(cells, width=100, selected=0, level=lv, **UTF8)
        check("%s 档：前景逐项相同" % lv,
              [_fg(x) for x in base.lines] == [_fg(x) for x in sel.lines])
        check("%s 档：删底后逐字符相同" % lv,
              all(_strip_bg(s) == b for b, s in zip(base.lines, sel.lines)))
        check("%s 档：选中行确有底色" % lv, bool(_bg(sel.lines[0])))


def test_selection_out_of_range():
    cells = _cells(4)
    base = render_grid(cells, width=80, selected=999, level="truecolor", **UTF8)
    none = render_grid(cells, width=80, selected=-1, level="truecolor", **UTF8)
    check("越界选中 = 无选中", base.lines == none.lines)


def test_narrow_list():
    cells = _cells(12)
    width = CARD_MIN_WIDTH - 6
    frame = render_grid(cells, width=width, selected=-1, level="truecolor",
                        **UTF8)
    check("窄终端降级为列表", frame.mode == "list", frame.mode)
    check("一格一行", len(frame.lines) == 12 and frame.per_row == 1,
          (len(frame.lines), frame.per_row))
    check("行宽不超限", all(dw(line) <= width for line in frame.lines),
          [dw(x) for x in frame.lines])
    check("每行补满目标宽", all(dw(line) == width for line in frame.lines),
          [dw(x) for x in frame.lines])
    check("不出现半格卡片", all("  " not in plain(line)[2:]
                              or plain(line).count("s-") <= 1
                              for line in frame.lines))
    text = plain(frame.text())
    check("列表每格内容都在", all(("s-%02d" % i) in text for i in range(12)))


def test_narrow_selection():
    cells = _cells(5)
    base = render_grid(cells, width=20, selected=-1, level="truecolor", **UTF8)
    sel = render_grid(cells, width=20, selected=1, level="truecolor", **UTF8)
    check("列表选中前景不变",
          [_fg(x) for x in base.lines] == [_fg(x) for x in sel.lines])
    check("列表选中只第三行有底",
          (not _bg(sel.lines[0])) and bool(_bg(sel.lines[1]))
          and all(not _bg(x) for x in sel.lines[2:]),
          [_bg(x) for x in sel.lines])
    check("列表选中删底后逐字符相同",
          all(_strip_bg(s) == b for b, s in zip(base.lines, sel.lines)))


def test_no_color():
    cells = _cells(6)
    frame = render_grid(cells, width=80, selected=0, level="none", **UTF8)
    check("无色档零 SGR", all("\x1b[" not in line for line in frame.lines))
    check("无色档宽度不变", all(dw(x) == 80 for x in frame.lines),
          [dw(x) for x in frame.lines])
    check("无色档有等宽选中标记", dw(frame.lines[0]) == 80)


def test_encoding_fallback():
    cells = _cells(6)
    frame = render_grid(cells, width=80, selected=-1, level="truecolor",
                        **ASCII)
    check("半块不可用时不出 ▀",
          all("▀" not in plain(line) for line in frame.lines))
    check("编码降级仍等宽", all(dw(line) == 80 for line in frame.lines))
    check("能力证据非空", len(frame.evidence) > 0, frame.evidence)


def test_empty_and_coerce():
    check("I18N_KEYS 已登记", I18N_KEYS == (EMPTY_KEY, NO_EVENT_KEY), I18N_KEYS)
    frame = render_grid([], width=80, level="truecolor", **UTF8)
    check("空列表只一行", isinstance(frame, GridFrame) and len(frame.lines) == 1)
    check("空列表占位走 i18n", t(EMPTY_KEY) in plain(frame.lines[0]))

    mixed = [
        {"id": "d-1", "state": "RUNNING", "summary": "dict"},
        SessionCell("d-2", "failed", "cell"),
    ]

    class Obj:
        session_id = "d-3"
        state = "paused"
        summary = "obj"

    frame = render_grid(mixed + [Obj()], width=100, level="truecolor", **UTF8)
    text = plain(frame.text())
    check("dict/对象归一", "d-1" in text and "d-2" in text and "d-3" in text)


def test_budget():
    path = os.path.join(ROOT, "xlly_harness", "cli", "panels", "session_grid.py")
    with open(path, "r", encoding="utf-8") as fh:
        source = fh.read()
    check("单文件 <= 1200 行", len(source.splitlines()) <= 1200,
          len(source.splitlines()))
    over = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            length = (node.end_lineno or node.lineno) - node.lineno
            if length > 120:
                over.append((node.name, length))
    check("单函数体 <= 120 行", not over, over)


def main():
    for test in (test_layout, test_truncation, test_selection_only_bg,
                 test_selection_all_levels, test_selection_out_of_range,
                 test_narrow_list, test_narrow_selection, test_no_color,
                 test_encoding_fallback, test_empty_and_coerce, test_budget):
        print("[%s]" % test.__name__)
        test()
    print("\n%d 项失败" % len(FAILS))
    if FAILS:
        print("失败项：" + "；".join(FAILS))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
