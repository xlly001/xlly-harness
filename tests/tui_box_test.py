# -*- coding: utf-8 -*-
"""tests/tui_box_test.py — TUI 统一 box 布局引擎（R136.88 / T634–T638）。

覆盖 AC136.88.1–.8：
  1. 六类边界（总和不足 / 总和超额 / 零尺寸 / 嵌套三层 / min 撑破父容器 /
     flex 权重全为 0），每类都有确定输出且绝不出现负宽高；
  2. row / column 主轴、flex 权重、percent 比例、gap / padding / margin /
     border、clip / scroll / shrink 三种溢出策略；
  3. 与 3 个真实调用点逐项对照（侧栏分栏 / 底部栏 / 对话框），差异必须
     为 0；对话框整屏/浮层已统一为同一份 92% + 上限 160 + floor 公式
     （【废弃】原文：「对现有代码自身不一致的两套对话框宽度公式（94% vs 92%）
     点名」——2026-11-10 R136.100 统一后不再成立，原文保留在「口径考古」块）；
  4. 确定性：同一棵树重复布局结果逐字节一致。

运行：python tests/tui_box_test.py
"""
import atexit
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")
# 私有数据根：不让本套件落到共享目录（用完即删，不留孤儿目录）。
_DATA = tempfile.mkdtemp(prefix="xlly-box-test-")
os.environ["XLLY_DATA"] = _DATA
atexit.register(shutil.rmtree, _DATA, True)

from _testpath import ROOT as _R  # noqa: E402,F401
from xlly_harness.cli.tui_box import (  # noqa: E402
    AXIS_COLUMN, AXIS_ROW, KIND_FIXED, KIND_PERCENT, OVERFLOW_CLIP,
    OVERFLOW_SCROLL, OVERFLOW_SHRINK, ROUND_FLOOR, Box, BoxSpecError, Rect,
    column, layout, parse_size, row,
)
from xlly_harness.cli import tui_app as V  # noqa: E402
from xlly_harness.cli import tui_layout as TL  # noqa: E402
from xlly_harness.cli.tui_composer_view import (  # noqa: E402
    content_width, dialog_panel_width,
)
from xlly_harness.cli.tui_dlgview import _overlay_geometry  # noqa: E402
from xlly_harness.cli.tui_footer_view import footer_geometry  # noqa: E402
from xlly_harness.cli.tui_text import _dw  # noqa: E402

FAILS = []
CHECKS = [0]


def check(name, cond, detail=""):
    CHECKS[0] += 1
    print(("  [ok] " if cond else "  [!!] ") + name + (("  " + detail) if detail else ""))
    if not cond:
        FAILS.append(name + (("  " + detail) if detail else ""))


def _r(node):
    return (node.x, node.y, node.w, node.h)


def _non_negative(tree):
    bad = []
    for node in tree.walk():
        rects = (node.rect, node.content)
        for rect in rects:
            if rect.w < 0 or rect.h < 0:
                bad.append((node.box.name, rect))
    return not bad


class _SideState:
    """只为 `_use_side` 造一个最小状态：侧栏开启且有内容。"""
    sidebar = True
    sidebar_base_cols = 0
    sidebar_data = {"plan": ["one"]}


# ═══════════════════════════════════════════════════════
# 一、六类边界
# ═══════════════════════════════════════════════════════
def test_undershoot():
    tree = layout(row(Box(width=20, name="a"), Box(width=30, name="b"), gap=4), 100, 10)
    a, b = tree.find("a"), tree.find("b")
    check("总和不足：fixed 依次落位，剩余保留为空",
          _r(a) == (0, 0, 20, 10) and _r(b) == (24, 0, 30, 10) and tree.free_main == 46,
          "a=%s b=%s free=%d" % (_r(a), _r(b), tree.free_main))


def test_overshoot_clip():
    tree = layout(row(Box(width=40, name="a"), Box(width=40, name="b")), 50, 5)
    b = tree.find("b")
    check("总和超额 + clip：保留尺寸、标记裁剪区、不出负宽",
          _r(b) == (40, 0, 40, 5) and tree.overflow_main == 30
          and tree.scroll_w == 0 and b.clipped and b.visible.w == 10,
          "b=%s over=%d visible=%s" % (_r(b), tree.overflow_main, b.visible))


def test_zero_size():
    tree = layout(Box(AXIS_ROW, children=[Box(name="a")]), 0, 0)
    a = tree.find("a")
    check("零尺寸：根与子节点都是 0，且不崩、不负",
          tree.rect == Rect(0, 0, 0, 0) and _r(a) == (0, 0, 0, 0) and _non_negative(tree),
          "root=%s a=%s" % (tree.rect, _r(a)))


def test_nested_three_levels():
    leaf = Box(width="percent:0.5", height=6, name="leaf")
    mid = Box(AXIS_COLUMN, width="flex:1", padding=1, border=True,
              name="mid", children=[leaf])
    tree = layout(row(mid), 40, 20)
    m, lf = tree.find("mid"), tree.find("leaf")
    check("嵌套三层：绝对坐标穿透 border+padding",
          _r(m) == (0, 0, 40, 20) and _r(lf) == (2, 2, 18, 6)
          and (lf.cx, lf.cy, lf.cw, lf.ch) == (2, 2, 18, 6),
          "mid=%s leaf=%s" % (_r(m), _r(lf)))


def test_min_breaks_parent():
    tree = layout(row(Box(width=10, min_width=50, name="a")), 20, 8)
    a = tree.find("a")
    check("min 撑破父容器：min 优先，父容器只裁剪可视区",
          _r(a) == (0, 0, 50, 8) and tree.overflow_main == 30
          and a.visible.w == 20 and _non_negative(tree),
          "a=%s over=%d visible=%s" % (_r(a), tree.overflow_main, a.visible))


def test_flex_all_zero_weights():
    tree = layout(row(Box(width="flex:0", name="a"), Box(width="flex:0", name="b")), 100, 5)
    a, b = tree.find("a"), tree.find("b")
    check("flex 权重全 0：不分配剩余，输出 0 宽且保留空位",
          _r(a)[2] == 0 and _r(b)[2] == 0 and tree.free_main == 100
          and tree.overflow_main == 0,
          "a=%s b=%s free=%d" % (_r(a), _r(b), tree.free_main))


# ═══════════════════════════════════════════════════════
# 二、主轴/比例/盒模型/溢出
# ═══════════════════════════════════════════════════════
def test_flex_weights():
    tree = layout(row(Box(width=20, name="f"), Box(width="flex:1", name="a"),
                      Box(width="flex:3", name="b")), 100, 5)
    check("flex 按权重分配剩余空间 80 → 20/60",
          [_r(tree.find(n)) for n in ("f", "a", "b")]
          == [(0, 0, 20, 5), (20, 0, 20, 5), (40, 0, 60, 5)],
          str([_r(tree.find(n)) for n in ("f", "a", "b")]))


def test_percent():
    tree = layout(row(Box(width="percent:0.25", name="a")), 200, 4)
    check("percent 相对父内容尺寸：200 × 25% = 50",
          tree.find("a").w == 50, "w=%d" % tree.find("a").w)


def test_rounding_modes():
    node = Box(width="percent:0.94", name="a")
    rnd = layout(row(node), 40, 4).find("a").w
    flo = layout(row(node), 40, 4, rounding=ROUND_FLOOR).find("a").w
    check("percent 取整方向显式化：40×94% round=38 / floor=37",
          (rnd, flo) == (38, 37), "round=%d floor=%d" % (rnd, flo))


def test_border_padding_content():
    tree = layout(Box(AXIS_ROW, width=20, height=10, padding=(1, 2), border=True), 20, 10)
    check("border+padding 推出内容区 (3,2,14,6)",
          (tree.cx, tree.cy, tree.cw, tree.ch) == (3, 2, 14, 6),
          str((tree.cx, tree.cy, tree.cw, tree.ch)))


def test_margin():
    tree = layout(row(Box(width=30, margin=(1, 2, 1, 3), name="a")), 100, 10)
    check("margin 占用父空间并内缩子矩形",
          _r(tree.find("a")) == (3, 1, 25, 8), str(_r(tree.find("a"))))


def test_gap_three_children():
    tree = layout(row(*[Box(width=10, name="c%d" % i) for i in range(3)], gap=5), 100, 4)
    xs = [tree.find("c%d" % i).x for i in range(3)]
    check("gap 只在子节点之间生效：x=0/15/30",
          xs == [0, 15, 30] and tree.free_main == 60, "xs=%s free=%d" % (xs, tree.free_main))


def test_column_axis():
    tree = layout(column(Box(height=5, name="a"), Box(height="percent:0.5", name="b")), 30, 20)
    check("column 主轴=高：5 + 50% = 5/10",
          _r(tree.find("a")) == (0, 0, 30, 5)
          and _r(tree.find("b")) == (0, 5, 30, 10),
          str((_r(tree.find("a")), _r(tree.find("b")))))


def test_auto_fill_and_stretch():
    tree = layout(row(Box(width=20, name="f"), Box(name="auto")), 100, 30)
    auto = tree.find("auto")
    check("主轴 auto 在无 flex 时吃剩余；交叉轴 auto 拉伸",
          _r(auto) == (20, 0, 80, 30), str(_r(auto)))


def test_scroll():
    tree = layout(row(Box(width=80, name="a"), Box(width=80, name="b"),
                      overflow=OVERFLOW_SCROLL), 100, 5)
    check("scroll：保留内容尺寸并给出可滚动范围 60",
          tree.overflow_main == 60 and tree.scroll_w == 60
          and tree.scroll_h == 0 and _non_negative(tree),
          "over=%d scroll=(%d,%d)" % (tree.overflow_main, tree.scroll_w, tree.scroll_h))


def test_shrink():
    tree = layout(row(Box(width=60, name="a"), Box(width=60, name="b"),
                      overflow=OVERFLOW_SHRINK), 100, 5)
    check("shrink：60/60 压到 50/50，溢出归零",
          tree.find("a").w == 50 and tree.find("b").w == 50
          and tree.overflow_main == 0,
          "%d/%d over=%d" % (tree.find("a").w, tree.find("b").w, tree.overflow_main))


def test_shrink_respects_min():
    tree = layout(row(Box(width=90, min_width=80, name="a"),
                      Box(width=90, min_width=80, name="b"),
                      overflow=OVERFLOW_SHRINK), 100, 5)
    check("shrink 压到 min 即停：80/80，剩余溢出 60 如实上报",
          tree.find("a").w == 80 and tree.find("b").w == 80
          and tree.overflow_main == 60 and _non_negative(tree),
          "%d/%d over=%d" % (tree.find("a").w, tree.find("b").w, tree.overflow_main))


def test_fuzz_non_negative():
    bad = []
    for width in range(0, 41):
        for height in (0, 1, 7, 12):
            kids = [Box(width="percent:0.6", min_width=0, name="p"),
                    Box(width="flex:2", name="f"),
                    Box(width="auto", name="z"),
                    Box(width=5, margin=(0, 1), name="m")]
            tree = layout(row(*kids, gap=3, border=True, padding=(1, 1)), width, height)
            if not _non_negative(tree):
                bad.append((width, height))
    check("边界扫描 0..40 列：任何组合都不出负宽高", not bad, str(bad[:5]))


def test_determinism_and_tree_api():
    def build():
        return row(Box(width="percent:0.28", name="s"),
                   Box(width="flex:1", children=[Box(width=7, name="leaf")]),
                   gap=3)
    first = layout(build(), 90, 20).as_dict()
    second = layout(build(), 90, 20).as_dict()
    tree = layout(build(), 90, 20)
    names = [node.box.name for node in tree.walk()]
    check("确定性 + walk/find 可用",
          first == second and tree.find("leaf") is not None
          and names == ["", "s", "", "leaf"], str(names))


def test_bad_specs():
    raised = 0
    for call in (lambda: parse_size("bogus"), lambda: parse_size("percent:abc"),
                 lambda: Box(axis="diag"), lambda: Box(overflow="hide")):
        try:
            call()
        except BoxSpecError:
            raised += 1
    check("非法规格明确报错，不静默兜底成 auto", raised == 4, "raised=%d" % raised)


# ═══════════════════════════════════════════════════════
# 三、与真实调用点对照
# ═══════════════════════════════════════════════════════
def compare_sidebar(widths):
    """面板/侧栏：`_sidebar_width` + `body_cols` vs row + percent + flex。"""
    print("\n  [对照 A] 面板分栏（tui_layout._sidebar_width / body_cols）")
    print("   cols  现算侧栏  box 侧栏  现算正文  box 正文  x 差异")
    diffs = []
    for cols in widths:
        real_side = TL._sidebar_width(cols)
        real_body = TL.body_cols(_SideState(), cols)
        tree = layout(row(Box(width="percent:0.28", min_width=8,
                              max_width="percent:0.34", name="side"),
                          Box(width="flex:1", name="body"),
                          gap=TL.SIDEBAR_GAP), cols, 30)
        side, body = tree.find("side"), tree.find("body")
        diff = (side.w - real_side, body.w - real_body, body.x - (real_side + TL.SIDEBAR_GAP))
        diffs.append(diff)
        print("   %4d  %8d  %8d  %8d  %8d  %s"
              % (cols, real_side, side.w, real_body, body.w, diff))
        check("侧栏 %d 列逐项一致" % cols,
              diff == (0, 0, 0) and side.w == real_side and body.w == real_body,
              str(diff))
    return diffs


def compare_footer(widths):
    """底部栏：footer_geometry 的左右预算 vs row + gap2 + flex/min。"""
    print("\n  [对照 B] 底部栏（tui_footer_view.footer_geometry）")
    print("   cols  right_w  现算左预算  box 左宽  right.x 差异")
    diffs = []
    for cols in widths:
        st = V.build_mock("chat")
        st.ctx_chars = 235000
        st.ctx_budget = 492000
        geo = footer_geometry(st, cols)
        right_w = _dw(geo["right"])
        real_budget = max(8, cols - right_w - 2)
        tree = layout(row(Box(width="flex:1", min_width=8, name="left"),
                          Box(width=right_w, name="right"), gap=2), cols, 1)
        left, right = tree.find("left"), tree.find("right")
        right_x0 = max(1, cols - right_w + 1) if right_w else 0
        x_diff = (right.x - (right_x0 - 1)) if right_w else 0
        diff = (left.w - real_budget, x_diff)
        diffs.append(diff)
        print("   %4d  %7d  %10d  %7d  %s"
              % (cols, right_w, real_budget, left.w, diff))
        check("底部栏 %d 列预算一致" % cols, diff == (0, 0),
              "left=%d real=%d" % (left.w, real_budget))
        check("底部栏 %d 列右段起点一致" % cols, x_diff == 0,
              "box.x=%d real0x=%d" % (right.x, right_x0 - 1 if right_w else 0))
    return diffs


# ==== 口径考古：旧「94% vs 92%」对照（【废弃】2026-11-10 R136.100） ====
# 下面这段是 2026-11-10 改动前的 `compare_dialog()` 原文，按增量规则保留：
#   · 废弃原因：整屏 94% / 浮层 92% 两套公式已统一为
#     `tui_composer_view.dialog_width()`（92% + 上限 160 + floor + base-2），
#     见 `docs/design/ui/TUI-DIALOG-WIDTH.md`。
#   · 替代断言：紧随其后的新 `compare_dialog()`（统一口径逐档复现，差异必须 0）。
#   · 保留动机：「为什么是 92 不是 94」的答案必须能在文件里查到，而不是翻对话。
#   · 它**不可执行**：旧版断言把整屏硬编码为 0.94，而 `dialog_panel_width()`
#     现在是 92%，直接运行必然失败；故以字符串存档，防止误当门禁调用。
_LEGACY_COMPARE_DIALOG_94_VS_92 = r'''
def compare_dialog(widths):
    """对话框：`dialog_panel_width`(94%) 与 `_overlay_geometry`(92%) 两套。"""
    print("\n  [对照 C] 对话框（tui_composer_view.dialog_panel_width / tui_dlgview._overlay_geometry）")
    print("   cols  现算宽(94%)  box(94%)  现算宽(92%)  box(92%)  15.0 差异")
    diffs = []
    for cols in widths:
        real_panel = dialog_panel_width(cols)
        panel_tree = layout(row(Box(width="percent:0.94", min_width=24,
                                    max_width=max(0, cols - 2), name="panel")),
                            cols, 20, rounding=ROUND_FLOOR)
        panel = panel_tree.find("panel")
        real_overlay = _overlay_geometry({}, cols, 30)
        overlay_tree = layout(row(Box(width="percent:0.92", min_width=24,
                                      max_width=min(160, max(0, cols - 2)), name="ov")),
                              cols, 30, rounding=ROUND_FLOOR)
        overlay = overlay_tree.find("ov")
        diff = (panel.w - real_panel, overlay.w - real_overlay[2])
        diffs.append(diff)
        print("   %4d  %11d  %8d  %11d  %8d  %s"
              % (cols, real_panel, panel.w, real_overlay[2], overlay.w, diff))
        check("整屏对话框 %d 列宽度一致" % cols, diff[0] == 0,
              "box=%d real=%d" % (panel.w, real_panel))
        check("浮层对话框 %d 列宽度一致" % cols, diff[1] == 0,
              "box=%d real=%d" % (overlay.w, real_overlay[2]))
        check("浮层 %d 列居中余量 = free_main/2" % cols,
              overlay_tree.free_main == cols - real_overlay[2]
              and real_overlay[0] == overlay_tree.free_main // 2,
              "free=%d left=%d" % (overlay_tree.free_main, real_overlay[0]))
    return diffs
'''


# ==== 新断言：统一口径（92% + 上限 160 + floor） ====
def compare_dialog(widths):
    """对话框：整屏与浮层已统一为 `dialog_width`（92% + 上限 160 + floor）。

    [2026-11-10 R136.100] 旧版这里分别对照 94%（整屏）与 92%（浮层）两套公式；
    口径统一后两者只差 base（整屏=终端列数、浮层=正文列宽），公式本身同一份。
    """
    print("\n  [对照 C] 对话框（tui_composer_view.dialog_width 统一口径）")
    print("   cols  base(整屏)  现算宽  box   base(浮层)  现算宽  box  差异")
    diffs = []
    for cols in widths:
        real_panel = dialog_panel_width(cols)
        panel_tree = layout(row(Box(width="percent:0.92", min_width=24,
                                    max_width=min(160, max(0, cols - 2)),
                                    name="panel")),
                            cols, 20, rounding=ROUND_FLOOR)
        panel = panel_tree.find("panel")
        ov_base = content_width(cols)
        real_overlay = _overlay_geometry({}, ov_base, 30)
        overlay_tree = layout(row(Box(width="percent:0.92", min_width=24,
                                      max_width=min(160, max(0, ov_base - 2)),
                                      name="ov")),
                              ov_base, 30, rounding=ROUND_FLOOR)
        overlay = overlay_tree.find("ov")
        diff = (panel.w - real_panel, overlay.w - real_overlay[2])
        diffs.append(diff)
        print("   %4d  %10d  %6d  %3d  %10d  %6d  %3d  %s"
              % (cols, cols, real_panel, panel.w, ov_base,
                 real_overlay[2], overlay.w, diff))
        check("整屏对话框 %d 列宽度一致" % cols, diff[0] == 0,
              "box=%d real=%d" % (panel.w, real_panel))
        check("浮层对话框 %d 列宽度一致" % cols, diff[1] == 0,
              "box=%d real=%d" % (overlay.w, real_overlay[2]))
        check("浮层 %d 列居中余量 = free_main/2" % cols,
              overlay_tree.free_main == ov_base - real_overlay[2]
              and real_overlay[0] == overlay_tree.free_main // 2,
              "free=%d left=%d" % (overlay_tree.free_main, real_overlay[0]))
    return diffs


def main():
    print("== 六类边界 ==")
    test_undershoot()
    test_overshoot_clip()
    test_zero_size()
    test_nested_three_levels()
    test_min_breaks_parent()
    test_flex_all_zero_weights()
    print("\n== 主轴 / 比例 / 盒模型 / 溢出 ==")
    test_flex_weights()
    test_percent()
    test_rounding_modes()
    test_border_padding_content()
    test_margin()
    test_gap_three_children()
    test_column_axis()
    test_auto_fill_and_stretch()
    test_scroll()
    test_shrink()
    test_shrink_respects_min()
    test_fuzz_non_negative()
    test_determinism_and_tree_api()
    test_bad_specs()

    diffs_a = compare_sidebar((60, 80, 100, 120, 160, 200))
    diffs_b = compare_footer((80, 100, 160))
    diffs_c = compare_dialog((24, 40, 60, 100, 160, 200))

    print("\n== 汇总 ==")
    check("侧栏对照全部差异为 0", all(d == (0, 0, 0) for d in diffs_a), str(diffs_a))
    check("底部栏对照全部差异为 0", all(d == (0, 0) for d in diffs_b), str(diffs_b))
    check("对话框统一公式复现（差异为 0）",
          all(d == (0, 0) for d in diffs_c), str(diffs_c))
    print("\n  用例数 = %d，失败 = %d" % (CHECKS[0], len(FAILS)))
    if FAILS:
        for item in FAILS:
            print("  FAIL: " + item)
        return 1
    print("  全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
