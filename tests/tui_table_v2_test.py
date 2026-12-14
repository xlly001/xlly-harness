# -*- coding: utf-8 -*-
"""``cli/tui_table_v2`` 验收测试（R136.90 / T644–T648 / AC136.90.1–.8）。

断言口径
--------
1. 「目标宽度」一致性用 ``cli/widths.py`` 的 ``dw`` 核（AC136.90.1）；
2. 宽字符对齐另用**独立实现的字素簇切分** + ``widths.dw`` 复核，并打印
   「对齐前（裸 dw 定位）/ 对齐后（实际渲染分隔符位置）」两组列偏移实测
   （AC136.90.2）；
3. 横向溢出给出 total/visible/offset/max_offset，纵向给出
   总行/每页行/页数（AC136.90.3）；
4. 本文件是独立脚本：``python tests/tui_table_v2_test.py``，退出码即结论。

不复用被测模块的私有函数（``_layout`` / ``_grow`` 等），只走公开 API，
避免「自证」。
"""
import os
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_table_v2 as T
from xlly_harness.cli import widths as W

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  [ok] %s" % name)
    else:
        FAILS.append(name)
        print("  [!!] %s  %s" % (name, detail))


def dw(s):
    """AC136.90.1 的唯一量尺：widths.py。"""
    return W.dw(s)


def line_widths(lines):
    return [dw(x) for x in lines]


def assert_target(tag, rendered, target):
    """逐行字节比对：每一行宽度必须精确等于目标宽度。"""
    bad = [(i, w) for i, w in enumerate(line_widths(rendered.lines)) if w != target]
    check("%s：%d 行全部 == 目标宽 %d" % (tag, len(rendered.lines), target),
          not bad, "越界行(下标,宽)=%r" % (bad[:4],))
    check("%s：TableRender.target_width 一致" % tag,
          rendered.target_width == target,
          "target_width=%r" % (rendered.target_width,))


# ── 独立字素簇切分（只用于 AC136.90.2 的复核，不 import 被测实现） ──

_ZWJ = "\u200d"
_VS = ("\ufe0e", "\ufe0f")
_KEYCAP = "\u20e3"


def clusters_of(text):
    out, cur, prev_ri = [], "", False
    for ch in text:
        o = ord(ch)
        ri = 0x1F1E6 <= o <= 0x1F1FF
        if not cur:
            cur, prev_ri = ch, ri
            continue
        if ch == _ZWJ:
            cur += ch
            prev_ri = False
            continue
        join = (unicodedata.combining(ch) != 0 or ch in _VS
                or ch == _KEYCAP or 0x1F3FB <= o <= 0x1F3FF
                or 0xE0020 <= o <= 0xE007F
                or cur.endswith(_ZWJ) or (prev_ri and ri))
        if join:
            cur += ch
            prev_ri = False
        else:
            out.append(cur)
            cur, prev_ri = ch, ri
    if cur:
        out.append(cur)
    return out


def visual_width(text):
    total = 0
    for cl in clusters_of(text):
        base = [c for c in cl if c not in (_ZWJ,) + _VS]
        if not base:
            continue
        total += dw(base[0]) if _ZWJ in cl else dw("".join(base))
    return total


def sep_offsets(line):
    """实际渲染行里每个 ``│`` 的显示列位置（字素簇口径）。"""
    pos, out = 0, []
    for cl in clusters_of(line):
        if cl == "│":
            out.append(pos)
        base = [c for c in cl if c not in (_ZWJ,) + _VS]
        pos += dw(base[0]) if (_ZWJ in cl and base) else dw("".join(base))
    return out


def naive_offsets(cells):
    """对齐前：只用裸 ``dw`` 量单元格并据此推列边界（旧做法）。"""
    pos, out = 1, []
    for c in cells:
        pos += dw(c) + 3
        out.append(pos)
    return out


def cells_of(line):
    return line.split("│")[1:-1]


# ─────────────────────────────────────────────────────────────────
# 用例
# ─────────────────────────────────────────────────────────────────

def t01_golden_bytes():
    print("T01 固定样例逐字节比对（确定性）")
    cols = [T.Column(align="left"), T.Column(align="left")]
    r = T.render_table(["a", "bb"], [["1", "2"]], width=20, columns=cols)
    expect = [
        "┌────────┬─────────┐",
        "│ a      │ bb      │",
        "├────────┼─────────┤",
        "│ 1      │ 2       │",
        "└────────┴─────────┘",
    ]
    check("T01：行内容与期望逐字节一致", list(r.lines) == expect,
          "\n实际=%r\n期望=%r" % (list(r.lines), expect))
    check("T01：列宽为 (6,7)，整表宽 20", r.widths == (6, 7) and r.table_width == 20,
          "%r/%r" % (r.widths, r.table_width))
    check("T01：重复渲染完全一致", list(T.render_table(
        ["a", "bb"], [["1", "2"]], width=20, columns=cols).lines) == expect)


def t02_ascii_border():
    print("T02 ascii 边框只含 + - | 与空格")
    r = T.render_table(["名称", "值"], [["a", "1"], ["b", "22"]], width=40, border="ascii")
    frames = [r.lines[0], r.lines[-1]]
    check("T02：上下框线只含 + - 与空格",
          all(set(x) <= set("+- ") for x in frames),
          "命中=%r" % ([sorted(set(x) - set("+- ")) for x in frames],))
    body = [x for x in r.lines if x.startswith("|")]
    check("T02：数据行的竖线数 == 列数+1",
          all(x.count("|") == 3 for x in body), "%r" % ([x.count("|") for x in body],))
    assert_target("T02", r, 40)


def t03_no_border():
    print("T03 border=none 不出现任何框线字形")
    r = T.render_table(["名称", "值"], [["甲", "1"], ["乙", "22"]], width=40, border="none")
    glyphs = set("│┌┐└┘├┤┬┴┼+-|")
    check("T03：无框线字形", not (set("".join(r.lines)) & glyphs),
          "命中=%r" % (sorted(set("".join(r.lines)) & glyphs),))
    check("T03：行数 == 表头 + 数据行", len(r.lines) == 3, "行数=%d" % len(r.lines))
    assert_target("T03", r, 40)


def _six_forms():
    long_cjk = "表格渲染必须按字符边界折行不能截断"
    return [
        ("空表", (), ()),
        ("单行", ("名称", "值"), (("a", "1"),)),
        ("单列", ("说明",), ((long_cjk,),)),
        ("全空单元格", ("", "", ""), (("", "", ""),)),
        ("多列折行", ("模块", "行数", "备注"),
         (("cli/widths.py", "203", long_cjk), ("cli/tui_table_v2.py", "700", "新模块"))),
        ("横向溢出", tuple("h%d" % i for i in range(8)),
         (tuple("v%d" % i for i in range(8)),)),
    ]


def t04_six_forms_three_widths():
    print("T04 六种形态 × 宽度 40/80/120 逐行宽度比对")
    for name, headers, rows in _six_forms():
        cols = [T.Column(min_width=6)] * 8 if name == "横向溢出" else None
        for target in (40, 80, 120):
            r = T.render_table(headers, rows, width=target, columns=cols)
            assert_target("T04/%s/%d" % (name, target), r, target)
            ncol = max([len(headers)] + [len(x) for x in rows] or [0])
            check("T04/%s/%d：列数点名 == %d" % (name, target, ncol),
                  len(r.widths) == ncol,
                  "widths=%r（多/少列即在此点名）" % (r.widths,))
            if r.border != "none" and ncol and not r.scroll.scrollable:
                check("T04/%s/%d：顶边分隔符数 == 列数-1" % (name, target),
                      r.lines[0].count("┬") == ncol - 1,
                      "┬=%d ncol=%d" % (r.lines[0].count("┬"), ncol))
            if ncol:
                fit = sum(r.widths) + (3 * ncol + 1)
                check("T04/%s/%d：整表宽账目闭合" % (name, target),
                      fit == r.table_width, "算得 %d 报 %d" % (fit, r.table_width))


def t05_word_wrap():
    print("T05 英文按词边界换行，不劈单词")
    r = T.render_table(["txt"], [["alpha beta gamma delta"]], width=20)
    body = [cells_of(x)[0].strip() for x in r.lines if x.startswith("│")][1:]
    words = [w for seg in body for w in seg.split()]
    check("T05：折行后单词完整", words == ["alpha", "beta", "gamma", "delta"],
          "实际=%r" % (words,))
    check("T05：至少折成两行", len(body) >= 2, "行=%r" % (body,))


def t06_cjk_wrap():
    print("T06 中文按字符边界换行，不丢字")
    text = "表格渲染必须按字符边界折行不能截断"
    r = T.render_table(["说明"], [[text]], width=30)
    body = [cells_of(x)[0].strip() for x in r.lines if x.startswith("│")][1:]
    check("T06：拼回后与原文一致", "".join(body) == text, "拼回=%r" % ("".join(body),))
    check("T06：每行不超列宽", all(dw(x) <= r.widths[0] for x in body),
          "%r > %d" % ([dw(x) for x in body], r.widths[0]))
    assert_target("T06", r, 30)


def t07_numeric_auto_right():
    print("T07 数字列自动右对齐")
    r = T.render_table(["key", "num"], [["x", "10"], ["y", "2"]], width=30)
    lines = [x for x in r.lines if x.startswith("│")]
    seg = cells_of(lines[1])[1]
    check("T07：数字单元格右对齐", seg == " " + "10".rjust(r.widths[1]) + " ",
          "段=%r 宽=%d" % (seg, r.widths[1]))


def t08_explicit_align():
    print("T08 显式 center / right 生效")
    cols = [T.Column(align="center"), T.Column(align="right")]
    r = T.render_table(["k", "v"], [["a", "1"]], width=40, columns=cols)
    lines = [x for x in r.lines if x.startswith("│")]
    seg0 = cells_of(lines[1])[0]
    seg1 = cells_of(lines[1])[1]
    check("T08：center 段两侧都有留白", seg0.startswith(" ") and seg0.endswith(" ")
          and seg0.strip() == "a", "段=%r" % (seg0,))
    check("T08：right 段右侧恰为空一格", seg1.startswith(" ") and seg1.endswith(" ")
          and seg1.rstrip().endswith("1"), "段=%r" % (seg1,))


def t09_max_width():
    print("T09 max_width 约束生效")
    cols = [T.Column(max_width=5), T.Column()]
    r = T.render_table(["a", "b"], [["abcdefghij", "x"]], width=60, columns=cols)
    check("T09：列宽被压到 5", r.widths[0] == 5, "widths=%r" % (r.widths,))
    body = [cells_of(x)[0] for x in r.lines if x.startswith("│")][1:]
    check("T09：单元格按 5 列折行", all(len(x.strip()) <= 5 for x in body),
          "段=%r" % (body,))


def t10_min_width():
    print("T10 min_width 约束生效")
    cols = [T.Column(min_width=10), T.Column()]
    r = T.render_table(["a", "b"], [["x", "y"]], width=40, columns=cols)
    check("T10：列宽不低于 10", r.widths[0] >= 10, "widths=%r" % (r.widths,))


def t11_weight():
    print("T11 剩余空间按权重分配")
    r = T.render_table(["a", "b"], [["x", "y"]], width=40,
                       columns=[T.Column(weight=3), T.Column(weight=1)])
    check("T11：3:1 权重列宽倾斜", r.widths == (24, 9), "widths=%r" % (r.widths,))
    check("T11：整表宽 == 40", r.table_width == 40, "%d" % r.table_width)


def t12_hscroll():
    print("T12 横向溢出给出可滚动范围")
    cols = [T.Column(min_width=6)] * 8
    r = T.render_table(tuple("h%d" % i for i in range(8)),
                       (tuple("v%d" % i for i in range(8)),),
                       width=40, columns=cols)
    check("T12：总宽 73 / 可视 40 / 最大偏移 33",
          (r.scroll.total_width, r.scroll.visible_width, r.scroll.max_offset) == (73, 40, 33),
          "%r" % (r.scroll,))
    check("T12：确实可滚动", r.scroll.scrollable, "max_offset=%d" % r.scroll.max_offset)
    assert_target("T12", r, 40)
    moved = T.render_table(tuple("h%d" % i for i in range(8)),
                           (tuple("v%d" % i for i in range(8)),),
                           width=40, columns=cols, scroll_offset=20)
    check("T12：偏移改变可视内容", list(moved.lines) != list(r.lines), "两屏一样")
    assert_target("T12/offset20", moved, 40)
    clamped = T.render_table(tuple("h%d" % i for i in range(8)),
                             (tuple("v%d" % i for i in range(8)),),
                             width=40, columns=cols, scroll_offset=999)
    check("T12：偏移越界被夹到最大", clamped.scroll.offset == 33,
          "offset=%d" % clamped.scroll.offset)


def t13_pagination():
    print("T13 纵向超长给出分页边界")
    rows = [["r%d" % i, "v"] for i in range(25)]
    r = T.render_table(["n", "v"], rows, width=40, page_size=10, page_index=2)
    check("T13：总行 25 / 每页 10 / 页数 3",
          (r.page.total_rows, r.page.rows_per_page, r.page.page_count) == (25, 10, 3),
          "%r" % (r.page,))
    check("T13：第 3 页边界 [20,25)", (r.page.first_row, r.page.last_row) == (20, 25),
          "%r" % (r.page,))
    joined = "\n".join(r.lines)
    check("T13：只渲染本页行", ("r24" in joined) and ("r19" not in joined), "越页渲染")
    assert_target("T13", r, 40)
    last = T.render_table(["n", "v"], rows, width=40, page_size=10, page_index=99)
    check("T13：页码越界夹到末页", last.page.page_index == 2, "%r" % (last.page,))


def t14_empty_table():
    print("T14 空表可渲染且走 i18n")
    r = T.render_table([], [], width=40)
    check("T14：只有一行占位", len(r.lines) == 1, "行数=%d" % len(r.lines))
    check("T14：占位文案非空且非裸 key",
          bool(r.lines[0].strip()) and "table.v2" not in r.lines[0],
          "行=%r" % (r.lines[0],))
    check("T14：分页/滚动字段全零",
          (r.page.total_rows, r.scroll.total_width, r.scroll.max_offset) == (0, 0, 0),
          "%r/%r" % (r.page, r.scroll))
    assert_target("T14", r, 40)


def t15_single_row():
    print("T15 单行表格行数结构")
    r = T.render_table(["a", "b"], [["1", "2"]], width=40)
    check("T15：unicode 单行 = 5 行（上/头/隔/行/下）", len(r.lines) == 5,
          "行数=%d" % len(r.lines))


def t16_single_column():
    print("T16 单列表格无列分隔符")
    r = T.render_table(["说明"], [["内容"]], width=40)
    check("T16：顶边无 ┬", "┬" not in r.lines[0], "顶=%r" % (r.lines[0],))
    check("T16：列宽 == 目标 - 边框 4 列",
          r.widths == (36,) and r.table_width == 40, "%r/%d" % (r.widths, r.table_width))


def t17_all_empty_cells():
    print("T17 全空单元格仍保留列结构")
    r = T.render_table(["", "", ""], [["", "", ""]], width=40)
    check("T17：三列都在", r.widths == (10, 10, 10), "%r" % (r.widths,))
    check("T17：框线完整",
          r.lines[0] == "┌────────────┬────────────┬────────────┐",
          "顶=%r" % (r.lines[0],))
    assert_target("T17", r, 40)


def t18_wide_char_alignment():
    print("T18 CJK/日文/emoji(ZWJ)/组合附加符 列边界对齐")
    headers = ["中文", "日本語", "emoji", "音符"]
    rows = [
        ["汉字内容", "カタカナ", "👩‍👩‍👧‍👦", "e\u0301x"],
        ["é", "テスト", "👍", "abc"],
        ["组合", "あ", "👨‍👩‍👧", "ñ"],
    ]
    r = T.render_table(headers, rows, width=60)
    body = [x for x in r.lines if x.startswith("│")]
    offsets = [sep_offsets(x) for x in body]
    check("T18：所有行分隔符位置一致", len({tuple(o) for o in offsets}) == 1,
          "各行=%r" % (offsets,))
    check("T18：每条渲染行视觉宽 == 60",
          all(visual_width(x) == 60 for x in r.lines),
          "%r" % ([visual_width(x) for x in r.lines],))
    # 对齐前：裸 dw 定位（旧做法），ZWJ 家庭 emoji 被算成 11 列 -> 偏移漂移
    before = [naive_offsets(rw) for rw in rows]
    check("T18：对齐前裸 dw 定位会漂移（证伪旧做法）",
          len({tuple(o) for o in before}) > 1, "裸 dw=%r" % (before,))
    print("     对齐前裸 dw 列偏移（每行）: %r" % (before,))
    print("     对齐后实测分隔符偏移      : %r" % (offsets[0],))
    print("     家庭 emoji 裸 dw=%d / 字素簇宽=%d"
          % (dw("👩‍👩‍👧‍👦"), visual_width("👩‍👩‍👧‍👦")))


def t19_i18n_complete():
    print("T19 i18n：4 个 key × 10 语种齐全")
    check("T19：key 数量 == 4", len(T.I18N_KEYS) == 4, "%r" % (T.I18N_KEYS,))
    missing = []
    for key in T.I18N_KEYS:
        for lang in T.LANGUAGES:
            text = T.message(key, lang=lang, total=1, visible=1, offset=0,
                             max_offset=0, page=1, pages=1, rows=1, per_page=1,
                             folded=1, limit=1)
            if not text.strip() or text == key:
                missing.append("%s:%s" % (key, lang))
    check("T19：10 语种无缺项", not missing, "缺=%r" % (missing,))
    check("T19：语种集合与全局一致",
          tuple(T.LANGUAGES) == ("zh", "en", "ja", "ko", "es", "fr", "de",
                                 "ru", "pt", "zh-TW"), "%r" % (T.LANGUAGES,))
    # 语义单位对齐（R136.103 复核）：单位是可枚举维度，「10 语种齐全」只证明有
    # 译文、不证明译对了。本模块固定 行=row、欄/列=column；按 key 方向断言——
    # 行语义的 key 必须有行单位词且不得有列单位词，列语义的 key 反之。
    # zh-TW 曾把 row 译成「列」（Excel 慣例），与 scroll_hint 的「欄」并存出两套
    # 坐标语言，用户跨帧建立词汇表时会错位。
    unit = {"zh": ("行", "列"), "en": ("rows", "cols"), "ja": ("行", "桁"),
            "ko": ("행", "칸"), "es": ("filas", "col."), "fr": ("lignes", "col."),
            "de": ("Zeilen", "Sp."), "ru": ("строк", "стлб."),
            "pt": ("linhas", "col."), "zh-TW": ("行", "欄")}
    payload = {
        "table.v2.page_hint": dict(page=1, pages=2, rows=13, per_page=7),
        "table.v2.folded_hint": dict(folded=7, limit=9, total=99),
        "table.v2.scroll_hint": dict(total=200, visible=100, offset=37,
                                     max_offset=200),
    }
    numbers = {"table.v2.page_hint": ("13", "7"),
               "table.v2.folded_hint": ("7", "9", "99"),
               "table.v2.scroll_hint": ("200", "100", "37")}
    directions = (("table.v2.page_hint", "row"), ("table.v2.folded_hint", "row"),
                  ("table.v2.scroll_hint", "col"))
    bad_unit, bad_num = [], []
    for key, want in directions:
        for lang in T.LANGUAGES:
            row_word, col_word = unit[lang]
            text = T.message(key, lang=lang, **payload[key])
            ok = row_word in text if want == "row" else col_word in text
            bad = col_word in text if want == "row" else row_word in text
            if not ok or bad:
                bad_unit.append("%s/%s:%s" % (key, lang, text))
            if not all(n in text for n in numbers[key]):
                bad_num.append("%s/%s:%s" % (key, lang, text))
    check("T19：三类 key × 10 语种语义单位方向正确（行/列各守一边）",
          not bad_unit, "异常=%r" % (bad_unit,))
    check("T19：三类 key 的必现数字不被翻译吃掉", not bad_num,
          "异常=%r" % (bad_num,))
    zh = T.message("table.v2.empty", lang="zh")
    en = T.message("table.v2.empty", lang="en")
    check("T19：不同语种文案确实不同", zh != en, "%r vs %r" % (zh, en))


def t20_footer():
    print("T20 footer 提示行含滚动/分页数字")
    cols = [T.Column(min_width=6)] * 8
    r = T.render_table(tuple("h%d" % i for i in range(8)),
                       (tuple("v%d" % i for i in range(8)),),
                       width=40, columns=cols, page_size=1, footer=True)
    tail = r.lines[-2:]
    check("T20：追加了两条提示（滚动 + 分页）", len(tail) == 2, "%r" % (tail,))
    check("T20：滚动提示含 73/40", "73" in tail[0] and "40" in tail[0], "%r" % (tail[0],))
    check("T20：提示行同样等宽", all(dw(x) == 40 for x in tail),
          "%r" % ([dw(x) for x in tail],))


def t21_text_helper():
    print("T21 render_table_text 与 lines 一致")
    r = T.render_table(["a"], [["b"]], width=30)
    check("T21：text() == '\\n'.join(lines)", r.text() == "\n".join(r.lines))
    check("T21：便捷入口一致",
          T.render_table_text(["a"], [["b"]], width=30) == r.text())


def t22_ragged_rows():
    print("T22 参差行按最大列数补齐并点名")
    r = T.render_table(["a", "b", "c"], [["1"], ["1", "2", "3", "4"]], width=40)
    check("T22：列数取最大值 4", len(r.widths) == 4, "%r" % (r.widths,))
    check("T22：顶边 3 个 ┬", r.lines[0].count("┬") == 3, "顶=%r" % (r.lines[0],))
    assert_target("T22", r, 40)


def t23_invalid_args():
    print("T23 非法参数显式报错")
    for bad in ("double", "box"):
        try:
            T.render_table(["a"], [["1"]], border=bad)
            check("T23：border=%r 应报错" % bad, False, "未抛异常")
        except ValueError:
            check("T23：border=%r 报 ValueError" % bad, True)
    try:
        T.Column(align="middle")
        check("T23：非法 align 应报错", False, "未抛异常")
    except ValueError:
        check("T23：非法 align 报 ValueError", True)
    try:
        T.Column(min_width=5, max_width=2)
        check("T23：max<min 应报错", False, "未抛异常")
    except ValueError:
        check("T23：max<min 报 ValueError", True)


def t24_expand_off():
    print("T24 expand=False 保留自然宽度，但行宽仍补齐到目标")
    r = T.render_table(["a", "b"], [["1", "2"]], width=40, expand=False)
    check("T24：列宽等于内容宽", r.widths == (1, 1), "%r" % (r.widths,))
    assert_target("T24", r, 40)


def t25_row_cap_and_fold():
    print("T25 单帧数据行上限 + 折叠提示（i18n）")
    rows = [["r%d" % i, "v%d" % i] for i in range(300)]
    r = T.render_table(["n", "v"], rows, width=40)
    check("T25：默认只渲染前 200 行", r.shown_rows == 200, "%r" % (r.shown_rows,))
    check("T25：折叠 100 行", r.folded_rows == 100, "%r" % (r.folded_rows,))
    body = "\n".join(r.lines)
    check("T25：第 200 行在、第 201 行不在",
          "r199" in body and "r200" not in body,
          "r199=%r r200=%r" % ("r199" in body, "r200" in body))
    hint = "\n".join(r.lines[-3:])
    check("T25：提示含折叠数 / 上限 / 总数",
          "100" in hint and "200" in hint and "300" in hint, "%r" % (hint,))
    assert_target("T25", r, 40)
    r2 = T.render_table(["n", "v"], rows, width=40, max_rows=50)
    check("T25：max_rows=50 -> 折叠 250",
          r2.shown_rows == 50 and r2.folded_rows == 250,
          "%r/%r" % (r2.shown_rows, r2.folded_rows))
    r3 = T.render_table(["n", "v"], rows, width=40, max_rows=None)
    check("T25：max_rows=None 关闭上限",
          r3.shown_rows == 300 and r3.folded_rows == 0,
          "%r/%r" % (r3.shown_rows, r3.folded_rows))
    r4 = T.render_table(["n", "v"], rows, width=40, page_size=10)
    check("T25：分页在限内不触发折叠",
          r4.shown_rows == 10 and r4.folded_rows == 0,
          "%r/%r" % (r4.shown_rows, r4.folded_rows))


def t26_wide_table_no_collapse():
    print("T26 30 列超宽：保留自然宽 + 横向滚动，不再塌缩成 1 列折行")
    head = ["c%02d" % i for i in range(30)]
    rows = [["r%dc%d" % (r, c) for c in range(30)] for r in range(2000)]
    r = T.render_table(head, rows, width=100)
    check("T26：列宽不再塌缩到 min_width=1",
          min(r.widths) >= 2, "min=%r widths=%r" % (min(r.widths), r.widths[:5]))
    check("T26：整表宽 > 目标宽、可横向滚动",
          r.table_width > 100 and r.scroll.scrollable,
          "table_w=%r max_offset=%r" % (r.table_width, r.scroll.max_offset))
    check("T26：默认上限只画 200 行", r.shown_rows == 200, "%r" % (r.shown_rows,))
    check("T26：每条逻辑行只占 1 条物理行",
          len(r.lines) <= 210, "lines=%d" % (len(r.lines),))
    check("T26：30 列列宽齐全，整表宽 = 列宽和 + 边框开销",
          len(r.widths) == 30
          and r.table_width == sum(r.widths) + 3 * 30 + 1,
          "ncol=%d table_w=%r" % (len(r.widths), r.table_width))
    assert_target("T26", r, 100)


def t27_fold_hint_mandatory():
    print("T27 折叠提示是硬约束：folded>0 必然多一行、带三个数字、无折叠不出现")
    rows = [["r%d" % i] for i in range(260)]
    r = T.render_table(["n"], rows, width=120)
    r2 = T.render_table(["n"], rows, width=120, max_rows=None)
    check("T27：折叠 60 行", r.folded_rows == 60, "%r" % (r.folded_rows,))
    check("T27：正好多出一条提示（不是 0 条也不是多条）",
          len(r2.lines) - len(r.lines) == 60 - 1,
          "capped=%d full=%d" % (len(r.lines), len(r2.lines)))
    hint = r.lines[-1]
    check("T27：提示在底边之下，含折叠数/上限/总数",
          r.lines[-2].startswith("└")
          and all(t in hint for t in ("60", "200", "260")),
          "%r / %r" % (r.lines[-2][:8], hint))
    check("T27：提示行同样等宽", dw(hint) == 120, "%r" % (dw(hint),))
    check("T27：无折叠时绝不出现提示（不误报截断）",
          r2.folded_rows == 0 and "260" not in r2.lines[-1],
          "%r" % (r2.lines[-1],))


def t28_clusters_delegate_widths():
    print("T28 clusters 委托 widths.cluster_end（差分比对）")
    cases = {
        "RI×1": "\U0001F1E8\U0001F1F3",
        "RI×2": "\U0001F1E8\U0001F1F3" * 2,
        "RI×3": "\U0001F1E8\U0001F1F3" * 3,
        "RI×4": "\U0001F1E8\U0001F1F3" * 4,
        "ZWJ 家庭": "\U0001F468\u200d\U0001F469\u200d\U0001F467",
        "ZWJ 职业": "\U0001F469\u200d\U0001F4BB",
        "VS16": "\u2764\ufe0f",
        "VS15": "\u2764\ufe0e",
        "肤色": "\U0001F44D\U0001F3FD",
        "键帽": "1\ufe0f\u20e3",
        "tag-flag": ("\U0001F3F4\U000E0067\U000E0062\U000E0073\U000E0063"
                     "\U000E0074\U000E007F"),
        "组合符": "e\u0301",
        "混排": "aa\U0001F1E8\U0001F1F3 中文\U0001F44D\U0001F3FD!",
    }
    bad = []
    for name, s in cases.items():
        want, i = [], 0
        while i < len(s):
            j = W.cluster_end(s, i)
            want.append(s[i:j])
            i = j
        got = T.clusters(s)
        if got != want or "".join(got) != s or any(not x for x in got):
            bad.append((name, got, want))
    check("T28：13 例与 widths.cluster_end 逐簇一致且拼回原文", not bad, bad[:2])
    check("T28：空串 -> 空列表", T.clusters("") == [], T.clusters(""))


if __name__ == "__main__":
    for fn in (t01_golden_bytes, t02_ascii_border, t03_no_border,
               t04_six_forms_three_widths, t05_word_wrap, t06_cjk_wrap,
               t07_numeric_auto_right, t08_explicit_align, t09_max_width,
               t10_min_width, t11_weight, t12_hscroll, t13_pagination,
               t14_empty_table, t15_single_row, t16_single_column,
               t17_all_empty_cells, t18_wide_char_alignment,
               t19_i18n_complete, t20_footer, t21_text_helper,
               t22_ragged_rows, t23_invalid_args, t24_expand_off,
               t25_row_cap_and_fold, t26_wide_table_no_collapse,
               t27_fold_hint_mandatory, t28_clusters_delegate_widths):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过（28 个用例）")
