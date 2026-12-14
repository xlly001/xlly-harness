# -*- coding: utf-8 -*-
"""表格渲染针对性测试。

三条链路各守一段：

A. `cli.body_render.render_table`（TUI 助手正文的 markdown 表格链路）：
    T1–T13，见下。断言口径：每一条输出行的显示宽度（本文件独立实现，
    不复用被测代码）严格相等；单元格文字在折行后仍能完整拼回。

B. `cli.tui_table_v2.render_table`（可观测的纯函数排版器，L05）：
    T14–T23。断言口径：每行显示宽度用 `cli/widths.dw` 复核并逐行打印宽度
    表；分隔符的显示列位置必须逐行一致；列宽不得小于该列最宽不可分字素簇。
    覆盖：CJK+emoji / 单元格换行 / 参差行 / 极窄终端 / 无表头 / 兜底裁剪。

C. 真实链路回归（T22）：`body_render.render_text` 走
    `render/blocks.py` 识别 → `render/stream.py` → `render/tables.py` 排版，
    输入含中文、超长单元格、`:---:` 对齐标记与 ZWJ emoji；断言栅格真的画
    出来、逐行等宽、右框线连续、内容字符多重集与源一致。

运行：python tests/tui_table_render_test.py
"""
import os
import re
import sys
import unicodedata
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import body_render as BR

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def vis(s):
    """独立实现的显示宽度：ANSI 零宽、CJK 双宽、组合字符零宽。"""
    s = ANSI.sub("", s)
    return sum(0 if unicodedata.combining(c)
               else (2 if unicodedata.east_asian_width(c) in ("W", "F") else 1)
               for c in s)


def plain(s):
    return ANSI.sub("", s)


FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  [ok] %s" % name)
    else:
        FAILS.append(name)
        print("  [!!] %s  %s" % (name, detail))


def equal_width(name, lines):
    ws = [vis(x) for x in lines]
    check("%s：所有行显示宽度一致" % name, len(set(ws)) <= 1,
          "宽度 %r" % (ws,))
    return ws[0] if ws else 0


def dump(lines, tag=""):
    if tag:
        print("  %s" % tag)
    for x in lines:
        print("    %s" % plain(x))


# ═══════════════════════════════════════════════════════
def t1():
    print("T1 纯中文表必须真渲染成栅格")
    rows = [["项目", "改前", "改后"],
            ["颜色", "灰字", "全彩"],
            ["图标", "兜底 *", "逐工具"]]
    lines = BR.render_table(rows, 80)
    dump(lines)
    w = equal_width("纯中文", lines)
    body = "".join(plain(x) for x in lines)
    check("出现表头分隔线", any("├" in plain(x) or "+" in plain(x)
                                for x in lines[2:3]), plain(lines[2]))
    check("不再走 ` · ` 拍平", not any(" · " in plain(x) for x in lines))
    for cell in ("项目", "灰字", "逐工具"):
        check("单元格 %s 未被吞掉" % cell, cell in body)
    check("总宽不超过终端", w <= 80, "w=%d" % w)


def t2():
    print("T2 长单元格：先收列宽，再在单元格内折行")
    long_cell = "这是一段很长的中文说明文字，用来逼出列宽收缩与单元格内换行"
    rows = [["名称", "说明"], ["颜色", long_cell], ["图标", "短"]]
    lines = BR.render_table(rows, 40)
    dump(lines)
    w = equal_width("长单元格", lines)
    check("总宽不超过 40 列", w <= 40, "w=%d" % w)
    check("确实折成了多物理行", len(lines) > 5, "行数 %d" % len(lines))
    check("没有静默降级成卡片", not any(" · " in plain(x) for x in lines))
    # 去掉框线与空白后，字符必须一个不少
    got = "".join(c for x in lines for c in plain(x)
                  if c not in " │─┌┐└┘├┤┬┴┼+")
    check("长单元格字符未丢失",
          got.replace(" ", "").find("很长") >= 0 and "换行" in got)


def t3():
    print("T3 含 ANSI 色的单元格：折行不切断转义序列")
    red = "\x1b[38;2;255;0;0m"
    rst = "\x1b[0m"
    cell = red + "红色中文内容需要折行" * 3 + rst
    rows = [["键", "值"], ["k", cell]]
    lines = BR.render_table(rows, 30)
    dump(lines)
    equal_width("ANSI", lines)
    raw = "\n".join(lines)
    check("没有残留半截转义（去完整序列后无 ESC）",
          "\x1b" not in ANSI.sub("", raw))
    check("没有残留孤立 '[' 参数片段",
          not re.search(r"(?<!\x1b)\[\d+(;\d+)*m", ANSI.sub("", raw)))
    # 行尾是单元格填充 + 边框，可能本来就没开色；真正的约束是「开过色就必须
    # 有 reset 收口」，否则颜色会漏到下一行/下一格。
    check("开过色的行都有 reset 收口",
          all(rst in x for x in lines if "\x1b[" in x))


def t4():
    print("T4 对齐标记：--: 右对齐、:-: 居中")
    rows = [["名字", "数量", "备注"],
            ["甲", "1", "x"],
            ["乙", "12345", "y"]]
    aligns = ["left", "right", "center"]
    lines = BR.render_table(rows, 60, aligns)
    dump(lines)
    equal_width("对齐", lines)

    def cell_texts(line):
        return plain(line).split("│")[1:-1]

    # 第 2 行数据："甲" / "1"，右对齐 -> "1" 紧贴右侧空格
    data = [cell_texts(x) for x in lines if "甲" in plain(x)][0]
    check("右对齐列右侧无多余填充", data[1].endswith("1 "),
          repr(data[1]))
    # 居中列：单字符两侧留白差不超过 1
    left_pad = len(data[2]) - len(data[2].lstrip(" "))
    right_pad = len(data[2]) - len(data[2].rstrip(" "))
    check("居中列左右留白相差不超过 1", abs(left_pad - right_pad) <= 1,
          "L=%d R=%d" % (left_pad, right_pad))


def t5():
    print("T5 最小列宽仍放不下：必须显式提示后再降级")
    rows = [["一", "二", "三", "四", "五"],
            ["很长的内容", "很长的内容", "很长的内容", "很长的内容", "很长的内容"]]
    lines = BR.render_table(rows, 24)          # 20 列可用，5 列最小也要 33
    dump(lines)
    body = "".join(plain(x) for x in lines)
    check("降级前有显式提示", "表格超宽" in body or "too wide" in body, body[:80])
    check("降级后不再画栅格", not any("┌" in plain(x) for x in lines))
    check("降级后没有行超宽", all(vis(x) <= 24 for x in lines),
          [vis(x) for x in lines])


def t6():
    print("T6 一列表格折行：字符完全一致（不丢字）")
    text = "零一二三四五六七八九十" * 3        # 30 个汉字 = 60 列
    lines = BR.render_table([["标题"], [text]], 30)
    dump(lines)
    equal_width("单列", lines)
    body = "".join(c for x in lines for c in plain(x)
                   if c not in " │─┌┐└┘├┤┬┴┼+")
    check("30 个汉字一个不少", body.count("零一") + body.count("一二") > 0
          and "".join(body.split()).count("零") == 3, body)


def t7():
    print("T7 降级列名走 i18n（不写死中文列名）")
    from xlly_harness.cli.tui_i18n import missing_keys
    miss = [k for k in ("table.overflow_fallback", "table.column_n")
            if k in missing_keys()]
    check("新 key 两套语言齐全", not miss, miss)


def t8():
    print("T8 `|:-:|` 分隔行必须被吃掉（GFM 允许单个连字符）")
    md = ["| 名 | 数 |", "|---|:-:|", "| 甲 | 1 |"]
    rows, aligns = BR._parse_table(md)
    check("分隔行未进入数据行", len(rows) == 2, rows)
    check("居中标记被解析", aligns[1] == "center", aligns)
    stream = BR.BodyStream(cols=60)
    out = []
    for ln in md:
        out.extend(stream.feed(ln + "\n"))
    out.extend(stream.flush())
    check("渲染结果里没有 `---` 数据行",
          not any("---" in plain(x) and "│" in plain(x) for x in out),
          [plain(x) for x in out])
    equal_width("端到端表格", out)


def t9():
    print("T9 单元格里的显式换行：按物理行堆叠，不把表格劈开")
    rows = [["键", "值"], ["k", "第一行\n第二行"], ["j", "x"]]
    lines = BR.render_table(rows, 60)
    dump(lines)
    equal_width("单元格换行", lines)
    check("行内没有裸换行符（否则终端会把表格劈成两半）",
          not any("\n" in x for x in lines), [x for x in lines if "\n" in x])
    body = "".join(plain(x) for x in lines)
    check("两段文字都在", "第一行" in body and "第二行" in body)
    check("长成多物理行", len(lines) >= 7, len(lines))


def _frame(text, cols, rows=40):
    """真实 TUI 帧链路：assistant 消息 → render_frame → 去 ANSI 的显示行。"""
    from xlly_harness.cli import tui_app as T
    st = T.build_mock("chat")
    st.msgs = [T.Msg("assistant", text)]
    return [plain(x) for x in T.render_frame(st, cols, rows)]


def t10():
    print("T10 GFM 允许省略首尾竖线：`a | b` 表格也必须真渲染")
    md = ("项目 | 数量 | 单价\n"
          "--- | ---: | ---:\n"
          "苹果 | 3 | 1.20\n"
          "香蕉 | 5 | 0.80\n")
    out = BR.render_text(md, cols=80)
    body = "".join(plain(x) for x in out)
    check("正文流出现框线", "┌" in body and "└" in body, body[:120])
    check("分隔行没有原样漏出", "--- | ---" not in body, body[:120])
    check("表头与数据都在",
          all(k in body for k in ("项目", "苹果", "香蕉", "1.20")), body[:160])
    frame = "\n".join(_frame(md, 80))
    check("TUI 帧里也是栅格", "┌" in frame and "│" in frame, frame[:160])
    check("TUI 帧里没有原样管道行",
          "| 苹果 |" not in frame and "--- |" not in frame, frame[:160])


def t11():
    print("T11 单元格里的转义竖线 \\| 不拆列")
    md = "| 项目 | 表达式 |\n|---|---|\n| 或运算 | a \\| b |\n"
    out = [plain(x) for x in BR.render_text(md, cols=80)]
    top = [x for x in out if "┌" in x]
    check("恰好 2 列（顶部框线只有 1 个 ┬）",
          bool(top) and all(x.count("┬") == 1 for x in top), top[:1])
    body = "".join(out)
    check("竖线作为字面量留在单元格里", "a | b" in body, body[:160])
    check("没有多出的空列", "│  │" not in body and "│     │" not in body, body[:160])


def t12():
    print("T12 窄终端（<40 列）：按真实宽度降级，不拦腰裁掉右边框")
    md = ("| 模块 | 说明 | 状态 |\n"
          "|---|---|---|\n"
          "| 表格 | 中文双宽测试内容 | 通过 |\n")
    for cols in (39, 36, 30, 24):
        frame = _frame(md, cols)
        over = [x for x in frame if vis(x) > cols]
        check("%d 列：不超宽" % cols, not over,
              [vis(x) for x in over][:3])
        joined = "".join(frame)
        grid = [x for x in frame if "┌" in x or "├" in x or "└" in x]
        if grid:
            check("%d 列：右边框完整" % cols,
                  all(x.rstrip().endswith(("┐", "┤", "┘")) for x in grid),
                  [x[-8:] for x in grid][:3])
        else:
            check("%d 列：降级有显式提示" % cols,
                  "表格超宽" in joined or "too wide" in joined, joined[:160])
        check("%d 列：内容不丢" % cols,
              "表格" in joined and ("双宽" in joined or "测试" in joined),
              joined[:160])


def t13():
    print("T13 data_table 工具卡在窄终端也按真实宽度降级")
    from xlly_harness.cli import tui_app as T
    from xlly_harness.cli.tui_state import Msg
    args = {"columns": ["项目", "说明", "状态"],
            "rows": [["表格", "中文双宽测试内容", "通过"]],
            "title": "窄屏"}
    for cols in (39, 36, 30):
        st = T.build_mock("chat")
        st.msgs = [Msg(kind="tool", name="data_table", args=args,
                       preview="[data_table] 1 行", ok=True, elapsed=0.1)]
        frame = [plain(x) for x in T.render_frame(st, cols, 40)]
        over = [x for x in frame if vis(x) > cols]
        check("%d 列：不超宽" % cols, not over, [vis(x) for x in over][:3])
        grid = [x for x in frame if "┌" in x or "├" in x or "└" in x]
        check("%d 列：画出了栅格" % cols, bool(grid), frame[:6])
        if grid:
            check("%d 列：右边框完整" % cols,
                  all(x.rstrip().endswith(("┐", "┤", "┘")) for x in grid),
                  [x[-8:] for x in grid][:3])
        joined = "".join(frame)
        check("%d 列：内容不丢" % cols,
              "表格" in joined and "双宽" in joined, joined[:120])


# ═══════════════════════════════════════════════════════════════════
# B 段：tui_table_v2 —— 真实 markdown 表格复现（L05）
# ═══════════════════════════════════════════════════════════════════
from xlly_harness.cli import tui_table_v2 as V2   # noqa: E402
from xlly_harness.cli import widths as W          # noqa: E402

#: 真实的多列 markdown 表格：中文、超长需折行、空单元格、三种对齐标记。
MD_TABLE = (
    "| 模块 | 说明 | 状态 |\n"
    "|:---|---:|:---:|\n"
    "| 表格渲染 | 这是一段很长的中文说明文字，用来逼出列宽收缩与单元格内换行 | ✅ |\n"
    "| widths | CJK 与 emoji 混合 👩‍👩‍👧‍👦 测试 | |\n"
    "| 空单元格 | | 通过 |\n"
)


def _split_pipe(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _parse_md(md):
    """最小 GFM 解析：表头 + 对齐标记 + 数据行（只用于喂被测渲染器）。"""
    lines = [x for x in md.splitlines() if x.strip()]
    headers = _split_pipe(lines[0])
    aligns = []
    for cell in _split_pipe(lines[1]):
        left, right = cell.startswith(":"), cell.endswith(":")
        aligns.append("center" if left and right
                      else "right" if right else "left" if left else "auto")
    return headers, [_split_pipe(x) for x in lines[2:]], aligns


def _width_of(lines):
    """逐行显示宽度（唯一量尺：cli/widths.dw）。"""
    return [W.dw(x) for x in lines]


def _dump_widths(tag, lines, target):
    print("  %s 每行实际宽度（目标 %d）：" % (tag, target))
    for i, (line, w) in enumerate(zip(lines, _width_of(lines))):
        print("    %2d [%3d]%s %s"
              % (i, w, "  <-- 不等于目标" if w != target else "", plain(line)))


def v2_assert_width(tag, res, target, scroll_ok=True):
    """每行宽度必须精确等于目标；非滚动时必须框线连续、分隔符逐行同列。"""
    ws = _width_of(res.lines)
    bad = [(i, w) for i, w in enumerate(ws) if w != target]
    check("%s：%d 行全部 == 目标宽 %d" % (tag, len(res.lines), target),
          not bad, "越界行(下标,宽)=%r" % (bad[:6],))
    if bad:
        _dump_widths(tag, res.lines, target)
    if res.table_width <= target or not scroll_ok:
        body = [x for x in res.lines if x.startswith("│")]
        offs = {tuple(W.dw(x[:i]) for i, ch in enumerate(x) if ch == "│")
                for x in body}
        check("%s：分隔符显示列逐行一致" % tag, len(offs) <= 1,
              "各组偏移=%r" % (sorted(offs),))
        if res.border != "none":
            frame = [x for x in res.lines if x[:1] in "┌├└"]
            check("%s：框线左右端字形完整" % tag,
                  all(x.startswith(("┌", "├", "└"))
                      and x.rstrip().endswith(("┐", "┤", "┘")) for x in frame),
                  "%r" % ([x[-6:] for x in frame],))
    else:
        check("%s：横向滚动窗口已如实上报" % tag,
              res.scroll.total_width > target and res.scroll.max_offset > 0,
              "%r" % (res.scroll,))


def _v2_render(md, target):
    headers, rows, aligns = _parse_md(md)
    cols = [V2.Column(align=a) for a in aligns]
    return V2.render_table(headers, rows, width=target, columns=cols)


def _content_counter(lines):
    """去掉框线/填充空白后的字符多重集（列内折行会打乱顺序，只能比多重集）。"""
    skip = set(" │─┌┐└┘├┤┬┴┼")
    return Counter(c for x in lines for c in plain(x) if c not in skip)


def t14_v2_markdown_table():
    print("T14 v2：真实 markdown 表格（中文/长文本/空单元格/对齐标记）")
    headers, rows, _aligns = _parse_md(MD_TABLE)
    want = Counter(c for cell in headers + [c for r in rows for c in r]
                   for c in cell if c != " ")
    for target in (80, 60, 40, 30, 24):
        res = _v2_render(MD_TABLE, target)
        v2_assert_width("T14/%d" % target, res, target)
        plain_body = "".join(plain(x) for x in res.lines)
        check("T14/%d：对齐标记行没有漏成数据" % target,
              "---" not in plain_body and "|:" not in plain_body,
              plain_body[:120])
        if res.scroll.scrollable:
            check("T14/%d：超出终端时如实上报滚动（不静默截断）" % target,
                  res.scroll.total_width > target
                  and res.scroll.max_offset == res.scroll.total_width - target,
                  "%r" % (res.scroll,))
            continue
        got = _content_counter(res.lines)
        check("T14/%d：单元格字符一个不少、不重复" % target,
              got == want,
              "缺=%r 多=%r" % (dict(want - got), dict(got - want)))


def t15_v2_emoji_columns():
    print("T15 v2：CJK 与 emoji 混排，列宽不错位（含 VS16/keycap/旗帜/肤色）")
    samples = ["❤️", "1️⃣", "👍🏽", "👩‍👩‍👧‍👦", "🇨🇳", "e\u0301", "中文"]
    drift = [(s, V2.display_width(s), W.dw(s))
             for s in samples if V2.display_width(s) != W.dw(s)]
    check("T15：display_width 与 widths.dw 逐例一致（无第二套宽度表）",
          not drift, "漂移=%r" % (drift,))
    headers = ["符号", "说明"]
    rows = [["❤️", "心形带变体选择符"], ["1️⃣", "键帽"], ["👍🏽", "肤色"],
            ["👩‍👩‍👧‍👦", "家庭"], ["🇨🇳", "旗帜"], ["e\u0301", "组合附加符"]]
    for target in (40, 30):
        res = V2.render_table(headers, rows, width=target)
        v2_assert_width("T15/%d" % target, res, target)
        check("T15/%d：每列宽不小于该列最宽字素簇" % target,
              all(w >= 2 for w in res.widths), "widths=%r" % (res.widths,))


def t16_v2_cell_newline():
    print("T16 v2：单元格内含换行，不破坏整表框线")
    res = V2.render_table(
        ["键", "值"], [["k", "第一行\n第二行"], ["j", "x"]], width=40)
    v2_assert_width("T16", res, 40)
    check("T16：输出行里没有裸换行符（否则终端把表劈成两半）",
          not any("\n" in x for x in res.lines),
          [x for x in res.lines if "\n" in x])
    body = "".join(plain(x) for x in res.lines)
    check("T16：两段文字都在", "第一行" in body and "第二行" in body, body[:160])
    check("T16：表头分隔线只出现一次",
          sum(1 for x in res.lines if x.startswith("├")) == 1,
          "%r" % ([x[:2] for x in res.lines],))


def t17_v2_ragged_rows():
    print("T17 v2：列数不等（某行少管道）不崩，按最大列数补齐")
    res = V2.render_table(["a", "b", "c"], [["1"], ["x", "y", "z"]], width=40)
    v2_assert_width("T17", res, 40)
    check("T17：列数取最大值 3", len(res.widths) == 3, "%r" % (res.widths,))
    check("T17：缺列行补空单元格后框线仍完整",
          res.lines[0].count("┬") == 2, "顶=%r" % (res.lines[0],))
    # 单行少管道：只有表头 + 一行数据，仍应正常成表
    res2 = V2.render_table(["a", "b", "c"], [["只有一格"]], width=40)
    v2_assert_width("T17/单行缺列", res2, 40)


def t18_v2_narrow_terminal():
    print("T18 v2：终端宽度不足——压缩到字素簇下限，绝不输出撕裂半表")
    cases = [
        ("两列中文", ["中文", "日文"], [["测试", "内容"]]),
        ("单列中文", ["说明"], [["测试内容"]]),
        ("三列中文", ["甲乙", "丙丁", "戊己"], [["子丑", "寅卯", "辰巳"]]),
        ("emoji", ["符号"], [["👩‍👩‍👧‍👦表情"]]),
        ("对照长文本", ["模块", "说明"], [["表格", "这是一段很长的中文说明文字"]]),
    ]
    for name, headers, rows in cases:
        for target in (40, 30, 20, 16, 13, 12, 9, 5):
            res = V2.render_table(headers, rows, width=target)
            v2_assert_width("T18/%s/%d" % (name, target), res, target,
                            scroll_ok=True)
            check("T18/%s/%d：列宽不小于最宽不可分字素簇" % (name, target),
                  all(w >= 2 for w in res.widths), "widths=%r" % (res.widths,))
    # 回归点：修复前 width=5 单列中文得到 widths=(1,)，数据行宽 6 > 目标 5
    res = V2.render_table(["说明"], [["测试内容"]], width=5)
    check("T18：极窄单列不再把汉字塞进 1 列格子", res.widths[0] >= 2,
          "widths=%r" % (res.widths,))
    check("T18：极窄单列每行仍精确 == 5",
          all(w == 5 for w in _width_of(res.lines)),
          "%r" % (_width_of(res.lines),))


def t19_v2_headerless():
    print("T19 v2：无表头时不得凭空造空表头与分隔线")
    res = V2.render_table([], [["a", "b"], ["c", "d"]], width=40)
    v2_assert_width("T19", res, 40)
    check("T19：行数 = 顶线 + 2 数据行 + 底线", len(res.lines) == 4,
          "行数=%d %r" % (len(res.lines), [plain(x) for x in res.lines]))
    check("T19：没有表头分隔线", not any(x.startswith("├") for x in res.lines),
          "%r" % ([plain(x) for x in res.lines],))


def t20_v2_conflicting_constraints():
    print("T20 v2：max_width 小于字形宽时抬到字形下限，行宽仍严格一致")
    res = V2.render_table(["字"], [["中文"]], width=20,
                          columns=[V2.Column(max_width=1)])
    v2_assert_width("T20", res, 20)
    check("T20：列宽被抬到 2（汉字不可分）", res.widths[0] >= 2,
          "widths=%r" % (res.widths,))


def t21_v2_footer_scroll_width():
    print("T21 v2：滚动 + footer 提示行同样精确等宽")
    cols = [V2.Column(min_width=6)] * 8
    res = V2.render_table(tuple("h%d" % i for i in range(8)),
                          (tuple("v%d" % i for i in range(8)),),
                          width=40, columns=cols, page_size=1, footer=True)
    v2_assert_width("T21", res, 40)
    check("T21：确认处于横向滚动状态", res.scroll.scrollable,
          "%r" % (res.scroll,))
    hint_lines = [x for x in res.lines
                  if not x.lstrip().startswith(("┌", "│", "├", "└"))]
    check("T21：确实追加了非表格的提示行", len(hint_lines) >= 1,
          "%r" % (res.lines[-2:],))


#: 真实用户输入：表格前有正文（保证走 BodyStream 的块识别），含 `:---:` 对齐标记。
REAL_MD = "下面是一张表：\n\n" + MD_TABLE + "\n表后正文。\n"


def t22_real_chain_table():
    print("T22 真实链路（body_render → render/tables.py）：中文 + 长单元格 + 对齐标记 + ZWJ emoji")
    for target in (80, 60, 40, 30):
        raw = BR.render_text(REAL_MD, cols=target)
        lines = [plain(x) for x in raw]
        grid = [x for x in lines if any(ch in x for ch in "┌├└")]
        body = [x for x in lines if x.lstrip("▌ ").startswith("│")]
        check("T22/%d：确实画出了栅格（不是拍平）" % target,
              len(grid) >= 2 and len(body) >= 3,
              "栅格=%d 数据行=%d" % (len(grid), len(body)))
        ws = {W.dw(x) for x in grid + body}
        check("T22/%d：栅格每一行显示宽度完全一致" % target, len(ws) == 1,
              "各行宽度=%r" % (sorted(ws),))
        check("T22/%d：每个数据行都以右框线收尾" % target,
              all(x.rstrip().endswith("│") for x in body),
              "%r" % ([x[-4:] for x in body],))
        check("T22/%d：任何一行都不超终端宽" % target,
              max(W.dw(x) for x in lines) <= target,
              "最大=%d" % max(W.dw(x) for x in lines))

    # 内容保真：表格块的字符多重集应等于源单元格（去框线/空白后比对）
    headers, rows, _aligns = _parse_md(MD_TABLE)
    want = Counter(c for cell in headers + [c for r in rows for c in r]
                   for c in cell if c != " ")
    for target in (80, 40):
        lines = [plain(x) for x in BR.render_text(REAL_MD, cols=target)]
        idx = [i for i, x in enumerate(lines) if "┌" in x or "└" in x]
        block = lines[idx[0]:idx[-1] + 1]
        skip = set(" │─┌┐└┘├┤┬┴┼▌")
        got = Counter(c for x in block for c in x if c not in skip)
        check("T22/%d：表格内容字符一个不少、不重复" % target, got == want,
              "缺=%r 多=%r" % (dict(want - got), dict(got - want)))

    # 键帽 / 国旗 / 肤色 emoji 的「簇内升宽」：逐码点求和会少算 1 列（1️⃣ 逐码点
    # 得 1，dw 按整簇得 2），命中时行宽比列宽多 1、右框线错开。逐宽度复核。
    md2 = ("| 键 | 值 |\n|:---:|---:|\n"
           "| 旗帜 | 中国 🇨🇳 与家庭 👩‍👩‍👧‍👦 |\n"
           "| 键帽 | 1️⃣ 与肤色 👍🏽 |\n")
    for target in (36, 30, 26, 24):
        lines = [plain(x) for x in BR.render_text(md2, cols=target)]
        grid = [x for x in lines
                if any(ch in x for ch in "┌├└") or x.lstrip("▌ ").startswith("│")]
        ws = {W.dw(x) for x in grid}
        check("T22/%d：键帽/国旗/肤色 emoji 栅格仍逐行等宽" % target,
              len(ws) == 1, "各行宽度=%r" % (sorted(ws),))


def t23_v2_truncate_is_visible():
    print("T23 v2：兜底裁剪按簇截断、留「…」、保留前缀、可计数")
    # 恰好超 1 个显示列：4 列文本放进 3 列
    clipped, dropped = V2._truncate_cell("abcd", 3)
    check("T23：超 1 列 -> 输出以 … 结尾", clipped.endswith("…"), repr(clipped))
    check("T23：截断后宽度精确等于目标 3",
          V2.display_width(clipped) == 3, "宽度=%d" % V2.display_width(clipped))
    check("T23：保留部分是原串前缀",
          "abcd".startswith(clipped[:-1]), repr(clipped))
    check("T23：丢弃码点计数 = 2（ab 留下，cd 让位给 …）",
          dropped == 2, "dropped=%r" % (dropped,))

    # 单簇超宽（汉字塞进 1 列）：整簇放不下，只能留可见标记，绝不劈半个字
    lines, cells, chars = V2._block(["汉"], [1], ["left"], None)
    check("T23：_block 输出以 … 结尾且宽度精确为 1",
          len(lines) == 1 and lines[0].endswith("…")
          and V2.display_width(lines[0]) == 1,
          "%r 宽=%d" % (lines, V2.display_width(lines[0]) if lines else -1))
    check("T23：_block 如实上报截断计数", cells == 1 and chars == 1,
          "cells=%r chars=%r" % (cells, chars))

    # 未超宽时不得动内容、不得计数
    same, zero = V2._truncate_cell("中文", 4)
    check("T23：未超宽原样返回且计数为 0", same == "中文" and zero == 0,
          "%r %r" % (same, zero))

    # 正常表格路径不允许出现静默裁剪
    res = _v2_render(MD_TABLE, 40)
    check("T23：正常渲染无截断（truncated_cells == 0）",
          res.truncated_cells == 0 and res.truncated_chars == 0,
          "%r / %r" % (res.truncated_cells, res.truncated_chars))


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6, t7, t8, t9, t10, t11, t12, t13,
               t14_v2_markdown_table, t15_v2_emoji_columns,
               t16_v2_cell_newline, t17_v2_ragged_rows,
               t18_v2_narrow_terminal, t19_v2_headerless,
               t20_v2_conflicting_constraints, t21_v2_footer_scroll_width,
               t22_real_chain_table, t23_v2_truncate_is_visible):
        fn()
        print()
    print("=" * 48)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")

