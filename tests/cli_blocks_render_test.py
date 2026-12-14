# -*- coding: utf-8 -*-
"""富文本块渲染（blocks_render）单测：styled_output / render 的块接新规范。

钉住：
  · 每行带正文轨道 `▌`，宽度不超过终端列数；
  · banner 不再出现 `████` 大帽；section 标题不为空；
  · table / kv / stat_group 用角色色、列对齐、窄屏降级；
  · callout 有语义字形，不出现「孤零零一个标点」行；
  · 未知/坏块兜底不崩；无色档零 ANSI。

运行：cd xlly-harness && python tests/cli_blocks_render_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from xlly_harness.cli import blocks_render as BR  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []
RAIL = U.GLYPHS["rail"][0]

SAMPLE = [
    {"type": "banner", "text": "整机体检报告",
     "subtitle": "MECHREVO WUJIE · 2026-10-19 16:09", "color": "info"},
    {"type": "stat_group", "items": [
        {"label": "CPU 负载", "value": "8", "unit": "%"},
        {"label": "内存占用", "value": "41.5", "unit": "%"},
        {"label": "进程数", "value": "291", "unit": " 个"},
    ]},
    {"type": "section", "title": "存储空间"},
    {"type": "kv", "items": [
        {"key": "C:", "value": "195.3GB / 剩 30.7GB / 84%"},
        {"key": "D:", "value": "753.6GB / 剩 138GB / 82%"},
    ]},
    {"type": "table", "headers": ["盘", "总容量", "剩余"],
     "rows": [["C:", "195.3 GB", "30.7 GB"], ["D:", "753.6 GB", "138 GB"]]},
    {"type": "callout", "kind": "warn", "title": "U 盘是 FAT32，硬伤",
     "text": "没有 Unix 权限位、单文件不能超 4GB。长期跑便携版建议换 exFAT 或 NTFS。"},
]


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def plain(rows):
    return [U.plain(r) for r in rows]


def fits(rows, cols):
    return all(U.dw(r) <= cols for r in rows)


def t1():
    print("T1 banner：不再有 ███ 大帽，标题/副标题/分隔线都在")
    rows = BR.render_block(SAMPLE[0], cols=96)
    p = "\n".join(plain(rows))
    print(p)
    check("没有 █", "█" not in p)
    check("每行带正文轨道", all(x.startswith(RAIL) for x in plain(rows)))
    check("标题存在", "整机体检报告" in p)
    check("副标题存在", "MECHREVO" in p)
    check("有分隔线", U.GLYPHS["horiz"][0] in p)
    check("标题用 heading1 色", U.fg("heading1") in "\n".join(rows))
    check("不超宽", fits(rows, 96))


def t2():
    print("T2 section / title：标题不为空（曾经取错字段渲染成空行）")
    for b, word in (({"type": "section", "title": "硬件配置"}, "硬件配置"),
                    ({"type": "title", "text": "总览"}, "总览")):
        rows = BR.render_block(b, cols=80)
        p = plain(rows)[0]
        check("%s 标题渲染" % b["type"], word in p and U.GLYPHS["heading"][0] in p,
              p)


def t3():
    print("T3 table：轨道 / 表头 / 框线 / 不超宽")
    rows = BR.render_block(SAMPLE[4], cols=80)
    p = "\n".join(plain(rows))
    check("表头在", "总容量" in p)
    check("框线在", "┌" in p and "└" in p)
    check("每行带轨道", all(x.startswith(RAIL) for x in plain(rows)))
    check("表头色", "38;2;143;213;242" in "\n".join(rows))
    check("框线色", U.fg("table.border") in "\n".join(rows))
    check("不超宽", fits(rows, 80))


def t4():
    print("T4 kv：键对齐、值完整")
    rows = BR.render_block(SAMPLE[3], cols=80)
    p = plain(rows)
    print("\n".join(p))
    check("两个键都在", any("C:" in x for x in p) and any("D:" in x for x in p))
    check("值完整", any("195.3GB" in x for x in p) and any("138GB" in x for x in p))
    check("键色", U.fg("hud.key") in "\n".join(rows))
    # [fix] CJK 键（主板）与 ASCII 键（BIOS）的值必须从同一显示列开始
    cjk = BR.render_block({"type": "kv", "items": [
        {"key": "BIOS", "value": "x"}, {"key": "主板", "value": "y"}]}, cols=80)
    cp = plain(cjk)
    check("CJK 键与 ASCII 键对齐",
          U.dw(cp[0].split("x")[0]) == U.dw(cp[1].split("y")[0]), repr(cp))
    check("不超宽", fits(rows, 80))


def t5():
    print("T5 stat_group：一组指标不超宽、值用强调色")
    rows = BR.render_block(SAMPLE[1], cols=60)
    p = "\n".join(plain(rows))
    print(p)
    check("指标都在", all(x in p for x in ("CPU", "内存", "进程")))
    check("值强调色", "38;2;244;249;255" in "\n".join(rows))
    check("中文单位前有空格（291 个）", "291 个" in p)
    check("不超宽", fits(rows, 60))

def t6():
    print("T6 callout：语义字形 + 不出现孤立标点行")
    rows = BR.render_block(SAMPLE[5], cols=96)
    p = plain(rows)
    print("\n".join(p))
    joined = "\n".join(p)
    check("有警告字形", U.GLYPHS["warn"][0] in joined)
    check("warn 色", U.fg("warn") in "\n".join(rows))
    check("正文完整", "Unix 权限位" in joined and "exFAT" in joined)
    lone = [x for x in p if x.strip().strip(RAIL).strip() in
            ("，", "。", "、", ",", ".")]
    check("没有只剩标点的行", not lone, repr(lone))
    check("不超宽", fits(rows, 96))


def t7():
    print("T7 未实现块 / 坏块：兜底不崩、仍有轨道")
    for b in ({"type": "columns", "cols": [["a", "b"]]},
              {"type": "no_such_block", "text": "内容"},
              {"type": "", "text": "内容"},
              "not-a-dict", None):
        try:
            rows = BR.render_block(b, cols=80)
        except Exception as e:
            check("块 %r 不抛异常" % (b,), False, "%s: %s" % (type(e).__name__, e))
            continue
        if b is None:
            check("None 块给出可见错误行而非崩溃",
                  len(rows) == 1 and "无效块" in U.plain(rows[0]))
        check("块 %r 有输出" % (b,), bool(rows))
        check("块 %r 有轨道" % (b,), all(x.startswith(RAIL) for x in plain(rows)))


def t8():
    print("T8 宽度：96 / 80 / 60 / 44 列都不超宽")
    for cols in (96, 80, 60, 44):
        rows = BR.render_blocks(SAMPLE, cols=cols)
        check("%d 列不超宽" % cols, fits(rows, cols),
              "max=%d" % max(U.dw(r) for r in rows))


def t9():
    print("T9 无色档：零 ANSI、结构字形仍在")
    old = os.environ.get("XLLY_CLI_COLOR")
    os.environ["XLLY_CLI_COLOR"] = "never"
    try:
        rows = BR.render_blocks(SAMPLE, cols=80)
        joined = "\n".join(rows)
        check("零 ESC", "\x1b" not in joined)
        check("仍有轨道", all(r.startswith(RAIL) for r in rows if r))
        check("内容仍在", "整机体检报告" in joined and "硬件配置" in U.plain(
            "\n".join(BR.render_block({"type": "section", "title": "硬件配置"}, 80))))
    finally:
        if old is None:
            os.environ.pop("XLLY_CLI_COLOR", None)
        else:
            os.environ["XLLY_CLI_COLOR"] = old


def t10():
    print("T10 富文本块内置的进度条 / 代码块也能渲染")
    prog = BR.render_block({"type": "progress", "label": "上下文", "value": 48,
                            "max": 100}, cols=80)
    check("进度条有填充与空白", "█" in U.plain("\n".join(prog))
          and "░" in U.plain("\n".join(prog)))
    code = BR.render_block({"type": "code", "lang": "python",
                            "text": "def f():\n    return 1"}, cols=80)
    p = U.plain("\n".join(code))
    check("代码块有徽标与行号", "python" in p and "┆" in p)
    check("不超宽", fits(code, 80))


def t11():
    print("T11 box/card：圆角框闭合、每行等宽（之前右角被截成 …）")
    for b in ({"type": "box", "title": "注意", "text": "这是一段盒子内容。"},
              {"type": "card", "items": ["第一项", "第二项"]}):
        for cols in (60, 80):
            rows = BR.render_block(b, cols=cols)
            p = plain(rows)
            check("%s@%d 顶部闭合" % (b["type"], cols),
                  p[0].startswith(RAIL) and p[0].endswith("╮"), p[0])
            check("%s@%d 底部闭合" % (b["type"], cols), p[-1].endswith("╯"))
            check("%s@%d 每行等宽" % (b["type"], cols),
                  len({U.dw(x) for x in p}) == 1,
                  repr([U.dw(x) for x in p]))
            check("%s@%d 不超宽" % (b["type"], cols), fits(rows, cols))

if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6, t7, t8, t9, t10, t11):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过：富文本块接入 v1.1 规范")