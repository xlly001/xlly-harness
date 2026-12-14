# -*- coding: utf-8 -*-
"""TUI 工具卡：`data_table` 必须画成真表格（2026-11-08 修「正文表格渲染错误」）。

故障现场（用户截图）：TUI 正文里 `data_table` 调用被渲染成

    ◄← data_table · footer=浅色主题: … · 1 行
         columns  [{"key": "lv", "label": "色阶"}, …] (4 项)
         rows     [{"lv": "truecolor", …}, …] (3 项)
    │ [data_table] 已渲染表格 3 行 × 4 列：色阶 | 选中（改后） | 改前 | 说明

——入参被当成"参数明细"摊成 JSON，表格一个框线都没有。根因：TUI 工具卡只认
通用 `_tool_lines`，没有 data_table 的渲染分支（CLI 侧 `_tool_call_special`
有），而 data_table 的 columns/rows 就是**数据本身**，不是给人读的参数。

本测试钉住用户能看到的契约（不看实现）：
  T1 真表格：框线 + 表头 + 单元格齐全，且帧里不再出现原始参数 JSON；
  T2 结果占位串不再当卡片正文（表格画出来了，就不该再打 `[data_table] …`）；
  T3 展开/折叠两种全局态都画表格（展开态不许退回参数 dump）；
  T4 5 种宽度 × 帧行数守恒、每行不超宽；
  T5 title / footer / limit 说明都显示（不丢信息）；
  T6 失败的工具不画表格，显示失败 + 错误正文；
  T7 空/坏参数退回普通工具卡（不崩、不吞内容）；
  T8 与正文 Markdown 表格共用同一套 render_table（两边都真栅格）；
  T9 复用工具侧 normalize 语义：format/align/limit 生效（界面与工具一致）；
  T10 不静默截断：150 行数据必须 150 行都画出来。

运行：python tests/tui_data_table_render_test.py
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from xlly_harness.cli import tui_app as T          # noqa: E402
from xlly_harness.cli import tui_toolcard as TC    # noqa: E402
from xlly_harness.cli import ui_spec as U          # noqa: E402
from xlly_harness.cli.tui_state import Msg         # noqa: E402

FAILS = []

#: 用户截图里那次调用的真实入参（3 行 × 4 列，带 footer）。
ARGS = {
    "columns": [{"key": "lv", "label": "色阶"},
                {"key": "on", "label": "选中（改后）"},
                {"key": "old", "label": "改前"},
                {"key": "note", "label": "说明"}],
    "rows": [{"lv": "truecolor", "on": "48;2;143;74;12",
              "old": "48;2;77;77;77", "note": "深橙 #8F4A0C"},
             {"lv": "256", "on": "48;5;88", "old": "48;5;238",
              "note": "135,0,0"},
             {"lv": "16", "on": "48;5;88", "old": "48;5;238",
              "note": "128,0,0"}],
    "footer": "浅色主题: sel 由 #C2C2C2 改为 #F0B27A, 配深字 8.7:1",
}
PREVIEW = ("[data_table] 已渲染表格 3 行 × 4 列："
           "色阶 | 选中（改后） | 改前 | 说明")

#: 原始参数 dump 的特征串：修好之后一个都不该出现在帧里。
_JSON_MARKS = ('"key"', '"label"', '"lv"', '{"key"', "'key'")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _msg(**kw):
    base = dict(kind="tool", name="data_table", args=dict(ARGS),
                preview=PREVIEW, ok=True, elapsed=0.2)
    base.update(kw)
    return Msg(**base)


def _frame(*msgs, cols=110, rows=30, detail=None):
    st = T.build_mock("chat")
    st.show_tool_detail = bool(detail)
    st.msgs = list(msgs)
    return [U.plain(x) for x in T.render_frame(st, cols, rows)]


def _text(*msgs, **kw):
    return "\n".join(_frame(*msgs, **kw))


def _has_grid(plain):
    """真栅格：至少出现上边框与一条竖线。ASCII 档用 + / |。"""
    return ("┌" in plain and "│" in plain) or (
        "+" in plain and "|" in plain)


def _table_lines(plain):
    return [ln for ln in plain.split("\n")
            if "│" in ln or "┌" in ln or "├" in ln or "└" in ln
            or ("|" in ln and "+" in ln)]


def _cells(line):
    """`│ a │ b │` → [' a ', ' b ']（ASCII 档同理）。"""
    sep = "│" if "│" in line else "|"
    return line.split(sep)[1:-1]


# ══════════════════════════════════════════════════════════
def t1_real_grid():
    print("\n[T1] data_table 画成真表格，不再 dump 原始参数")
    plain = _text(_msg())
    check("出现表格边框", _has_grid(plain), plain[:120].replace("\n", " / "))
    for cell in ("色阶", "选中（改后）", "改前", "说明",
                 "truecolor", "深橙 #8F4A0C"):
        check("单元格 %s 可见" % cell, cell in plain)
    bad = [m for m in _JSON_MARKS if m in plain]
    check("帧里没有原始参数 JSON", not bad, bad)
    check("没有把参数名当明细行", not any(
        ln.strip().startswith(("columns ", "rows ", "footer ")) for ln in
        plain.split("\n")), [ln for ln in plain.split("\n")
                             if ln.strip().startswith("columns ")][:2])
    tbl = _table_lines(plain)
    check("表格行宽一致", len({U.dw(ln) for ln in tbl}) <= 1,
          sorted({U.dw(ln) for ln in tbl}))
    check("摘要给出行×列", "表格 3 行 × 4 列" in plain,
          [ln for ln in plain.split("\n") if "表格" in ln][:2])


def t2_placeholder_gone():
    print("\n[T2] 结果占位串不再当正文")
    plain = _text(_msg())
    check("没有 `[data_table] 已渲染表格 …` 占位行",
          "[data_table]" not in plain,
          [ln for ln in plain.split("\n") if "[data_table]" in ln][:2])


def t3_detail_toggle():
    print("\n[T3] 展开/折叠都画表格")
    for detail in (False, True):
        plain = _text(_msg(), detail=detail)
        check("detail=%s 有栅格" % detail, _has_grid(plain))
        check("detail=%s 无原始 JSON" % detail,
              not any(m in plain for m in _JSON_MARKS))


def t4_geometry():
    print("\n[T4] 5 种宽度：行数守恒 + 不超宽")
    for cols in (40, 60, 80, 100, 140):
        rows = 28
        st = T.build_mock("chat")
        st.msgs = [_msg()]
        frame = T.render_frame(st, cols, rows)
        check("%d 列：行数守恒" % cols, len(frame) == rows, len(frame))
        over = [U.dw(ln) for ln in frame if U.dw(ln) > cols]
        check("%d 列：不超宽" % cols, not over, over)
        # 窄屏允许降级成键值卡片，但必须是**显式提示**过的那种
        plain = "\n".join(U.plain(x) for x in frame)
        if cols >= 100:
            check("%d 列：仍是栅格" % cols, _has_grid(plain))


def t5_title_footer_note():
    print("\n[T5] title / footer / limit 说明都显示")
    args = dict(ARGS)
    args["title"] = "三档实测"
    args["limit"] = 1
    plain = _text(_msg(args=args))
    for want in ("三档实测", "#F0B27A", "显示前 1 行"):
        check("显示 %s" % want, want in plain,
              [ln for ln in plain.split("\n") if want[:2] in ln][:2])


def t6_failure():
    print("\n[T6] 失败的工具：不画表格，显示失败 + 错误正文")
    plain = _text(_msg(ok=False, preview="[data_table 异常] 列定义不是数组"))
    check("标了失败", "失败" in plain)
    check("错误正文可见", "列定义不是数组" in plain)
    check("没有画出表格", not _has_grid(plain),
          [ln for ln in plain.split("\n") if "│" in ln][:2])


def t7_fallback():
    print("\n[T7] 空/坏参数退回普通工具卡（不崩、不吞内容）")
    for tag, args in (("空参数", {}), ("rows 为空", {"columns": ["a"]}),
                      ("rows 非列表", {"columns": ["a"], "rows": 42})):
        try:
            plain = _text(_msg(args=args, preview="工具结果 ABC"))
            ok = "工具结果 ABC" in plain
        except Exception as e:                             # noqa: BLE001
            ok, plain = False, repr(e)
        check("%s：不崩且结果可见" % tag, ok, plain[:120])


def t8_same_renderer():
    print("\n[T8] 与正文 Markdown 表格同一套 render_table")
    md = Msg("assistant", "| 色阶 | 说明 |\n|---|---|\n| 16 | 暗橙 |")
    plain = _text(md, _msg())
    check("正文 markdown 表仍是栅格", _has_grid(plain))
    table_hits = [ln for ln in plain.split("\n") if "┌" in ln]
    check("帧里出现两处表格上边框（正文 + 工具卡）",
          len(table_hits) >= 2, table_hits[:3])
    widths = {U.dw(ln) for ln in _table_lines(plain)}
    check("两处表格各自行宽一致（≤2 种）", len(widths) <= 2, sorted(widths))


def t9_shared_normalize():
    print("\n[T9] 复用工具侧 normalize：format / align / limit 生效")
    args = {"columns": [{"key": "n", "label": "数量", "format": "int",
                         "align": "right"},
                        {"key": "k", "label": "名称"}],
            "rows": [{"n": 1234567, "k": "a"}, {"n": 8, "k": "b"}]}
    plain = _text(_msg(args=args))
    check("数值格式化（千分位）", "1,234,567" in plain, plain[:200])
    line8 = next((ln for ln in plain.split("\n") if "│ b " in ln), "")
    check("找到 8 / b 那一行", bool(line8), repr(line8))
    if line8:
        cell = _cells(line8)[0]
        # 右对齐：值贴右边，留白全在左侧（cell = " " + 左填充 + 值 + " "）
        check("数字列右对齐", cell.rstrip().endswith("8")
              and cell.index("8") >= len(cell) - 2, repr(cell))
        check("右对齐留白在左侧", cell.index("8") > 2, repr(cell))


def t10_no_silent_cut():
    print("\n[T10] 不静默截断：150 行数据全画出来")
    args = {"columns": [{"key": "i", "label": "序号"}],
            "rows": [[i] for i in range(1, 151)]}
    lines = TC._tool_lines(_msg(args=args), 100)
    body = "\n".join(U.plain(x) for x in lines)
    missing = [i for i in (1, 75, 150)
               if not re.search(r"│\s+%d\s+│" % i, body)]
    check("第 1/75/150 行都在", not missing, missing)
    check("行数足够（150 行数据 + 框线）", len(lines) >= 155, len(lines))


def t11_table_markdown():
    print("\n[T11] 会话导出复用同一套转换：Markdown 表格")
    md = TC.table_markdown(_msg())
    check("表头行", "| 色阶 | 选中（改后） | 改前 | 说明 |" in md, md[:120])
    check("分隔行", "|---|---|---|---|" in md, md[:200])
    check("数据行", "| truecolor | 48;2;143;74;12 | 48;2;77;77;77 | 深橙 #8F4A0C |"
          in md, md[:300])
    check("footer 保留", "配深字 8.7:1" in md)
    check("取不到表格时返回空串（调用方退回 preview）",
          TC.table_markdown(_msg(args={})) == "")
    pipe = TC.table_markdown(
        _msg(args={"columns": ["a|b"], "rows": [["x|y"]]}))
    check("单元格竖线被转义", "a\\|b" in pipe and "x\\|y" in pipe, pipe)


def t12_export_markdown():
    print("\n[T12] 会话导出：表格生成 Markdown，不再是占位串")
    import glob
    import shutil

    from _testpath import tmpdir
    from xlly_harness.cli.tui_session_ops import SessionOpsMixin

    class _App(SessionOpsMixin):
        def __init__(self, st):
            self.st = st
            self.dirty = False
            self.notes = []

        def _notice(self, txt):
            self.notes.append(txt)

    # 用仓库自带的测试临时根（`tests/_testpath.tmpdir`，.selftest/ 下）：
    # 本机 `tempfile.gettempdir()` 会落到工作目录（相对临时根），不能直接用。
    tmp = os.path.join(tmpdir("data-table-export"), "run")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        st = T.build_mock("chat")
        st.cwd = tmp
        st.msgs = [_msg()]
        app = _App(st)
        app._export_markdown()
        files = glob.glob(os.path.join(tmp, "exports", "*.md"))
        check("导出了文件", bool(files), app.notes[:1])
        text = open(files[0], encoding="utf-8").read() if files else ""
        check("含表格分隔行", "|---|---|---|---|" in text, text[:200])
        check("表头在导出里", "| 色阶 |" in text)
        check("数据行在导出里", "| truecolor |" in text)
        check("footer 在导出里", "#F0B27A" in text)
        check("没有占位串", "[data_table]" not in text)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t13_cli_tui_same_table():
    print("\n[T13] 同一 args：CLI 与 TUI 画同一张表（结构转换唯一）")
    from xlly_harness.cli import blocks_render as BL

    args = {"title": "三档实测",
            "columns": [{"key": "n", "label": "数量", "format": "int",
                         "align": "right"},
                        {"key": "k", "label": "名称"}],
            "rows": [{"n": 12000, "k": "a"}, {"n": 5, "k": "b"},
                     {"n": 7, "k": "c"}],
            "limit": 2, "footer": "深色主题 8.7:1"}
    blks = BL.data_table_blocks(args)
    check("CLI 块顺序：标题 → 表格 → 截断说明 → footer",
          blks is not None
          and [b.get("type") for b in blks] == ["title", "table", "text", "text"],
          [b.get("type") for b in blks] if blks else None)
    check("两边都吃 format/limit（不是原始值 12000 / 不是 3 行）",
          "12,000" in "".join(str(b) for b in blks)
          and len(blks[1]["rows"]) == 2, blks[1]["rows"] if blks else None)

    cli = [U.plain(x) for x in BL.render_blocks(blks, 100)]
    tui = [U.plain(x) for x in
           TC._table_lines(TC._table_block(_msg(args=args)), 101)]
    marks = ("│", "┌", "├", "└")
    # CLI 行 = 轨道 `▌` + 1 空格 + `render_table` 自带的 2 列缩进；
    # TUI 行 = 工具卡正文 3 列 + 同样的 2 列缩进。去掉各自前缀后应逐字相同。
    cli_tbl = [ln[2:] for ln in cli if any(m in ln for m in marks)]
    tui_tbl = [ln[3:] for ln in tui if any(m in ln for m in marks)]
    check("CLI / TUI 表格逐行逐字一致", cli_tbl == tui_tbl,
          (len(cli_tbl), len(tui_tbl),
           [a for a, b in zip(cli_tbl, tui_tbl) if a != b][:1]))
    body = "\n".join(cli_tbl + tui_tbl)
    check("被 limit 截掉的第 3 行不在（两侧一致）", "c" not in body.replace(
        "数量", "").replace("名称", ""), body)
    check("footer 在 CLI 块里", any("深色主题 8.7:1" in str(b) for b in blks))


# ══════════════════════════════════════════════════════════
if __name__ == "__main__":
    for fn in (t1_real_grid, t2_placeholder_gone, t3_detail_toggle,
               t4_geometry, t5_title_footer_note, t6_failure, t7_fallback,
               t8_same_renderer, t9_shared_normalize, t10_no_silent_cut,
               t11_table_markdown, t12_export_markdown, t13_cli_tui_same_table):
        fn()
        print()
    print("=" * 48)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
