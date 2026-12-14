# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：主体/侧栏布局几何与侧栏开关策略。

从 `tui_app.py` 整段下沉。这里是**列宽契约**的唯一出口：
`body_cols` / `_sidebar_width` / `_use_side` 同时被渲染、鼠标命中、键盘开关读取；
宽度全部按窗口比例算，不写死列数（用户要求「所有界面自适应」）。
"""
from __future__ import annotations

from .tui_box import Box, layout, row
from .tui_state import MIN_CONTENT


#: 正文与侧栏之间的分隔带（3 空格 + │ + 3 空格）
SIDEBAR_GAP = 7
#: 侧栏宽度占终端宽度的比例：宽度跟窗口走，不写死列数
SIDEBAR_RATIO = 0.28
#: 侧栏宽度占终端宽度的上限比例：超宽屏别让侧栏吃掉太多正文
SIDEBAR_RATIO_MAX = 0.34
#: 侧栏最小可用列宽：由 MIN_CONTENT 推导 —— 开完侧栏后正文仍须占 55% 宽。
#: [2026-10-22 用户要求「界面自适应、禁止写死」] 原来写死 100 列，
#: 那只对某种窗口合适；改为跟正文可读宽度挂钩。
SIDEBAR_MIN_COLS = int(MIN_CONTENT / 0.55)
#: 大屏自动展开的默认阈值（可被 ui.sidebar_auto_min_cols 覆盖）
#: [2026-10-22 回滚我的错误改动] 曾按比例算成 69，导致 70 列的小窗口
#: 也自动弹侧栏，用户实测反馈「小窗口侧栏打开了」。按代码原注释
#: 「TUI 主体是对话、侧栏是辅助，抬到 160 列以上才自动开」恢复 160。
SIDEBAR_AUTO_MIN_COLS = 160


def sidebar_allowed(st, cols, ignore_base=False):
    """当前终端列宽是否允许显示侧栏。

    基准（sidebar_base_cols）= 上次打开侧栏时的宽度，只用来决定「自动收起」：
    窗口比基准窄了，自动逻辑可以把侧栏收起来。
    **但它不能变成手动打开的门槛** —— 否则全屏/改窗口尺寸后，用户会发现
    侧栏凭空消失且怎么都点不开（2026-10-22 用户实际踩到）。

    ignore_base=True 时只看最小宽度：用户亲手点了把手，就该给他打开。
    """
    try:
        cols = int(cols)
    except (TypeError, ValueError):
        return False
    if cols < SIDEBAR_MIN_COLS:
        return False
    if ignore_base:
        return True
    # [2026-10-22 fix] 原来写成 cols <= base：把基准记成当前宽度后，
    # 连「记录基准的那个宽度」自己都不允许打开了，于是大屏也开不出侧栏。
    # 改成严格小于：回到原宽度能开，缩下去才收。
    base = int(getattr(st, "sidebar_base_cols", 0) or 0)
    if base > 0 and cols < base:
        return False
    return True


def sidebar_has_content(st):
    """侧栏是否有实质内容（计划 / 任务 / 队列）。Context 区块不算。

    [2026-10-22 用户要求] 「侧栏有内容时才显示」—— 空侧栏不占正文宽度。
    """
    d = getattr(st, "sidebar_data", None) or {}
    if d.get("plan"):
        return True
    return any(d.get(k) for k in ("tasks", "queue", "activity"))


def sidebar_open_reason(st, cols):
    """不允许打开侧栏时的提示文案（调用前应先过 sidebar_allowed）。"""
    base = int(getattr(st, "sidebar_base_cols", 0) or 0)
    try:
        c = int(cols)
    except (TypeError, ValueError):
        return "终端宽度未知，侧栏先不开"
    if base > 0 and c <= base:
        return "终端 %d 列，未超过侧栏基准 %d 列，不打开" % (c, base)
    return "终端太窄（%d 列），侧栏至少需要 %d 列" % (c, SIDEBAR_MIN_COLS)


def sidebar_mark_base(st, cols):
    """首次打开侧栏时把当前列宽记为基准（初始值），之后不再上抬。"""
    try:
        c = int(cols)
    except (TypeError, ValueError):
        return
    if not int(getattr(st, "sidebar_base_cols", 0) or 0):
        st.sidebar_base_cols = c


#: footer 右端侧栏开关按钮占的列数（含两侧空格）。
RAIL_BTN_W = 8


def rail_button_text(is_open):
    """侧栏开关按钮的文字（固定 8 列宽）。

    刻意不用「侧栏」二字：窄屏测试用 ``"侧栏" not in plain`` 断言
    「60 列时侧栏内容不出现」，按钮文字里带这两个字会误触发。
    用「面板」既准确又好懂。
    """
    return " \u9762\u677f\u203a " if is_open else " \u2039\u9762\u677f "


#: 侧栏宽度规格：交给 tui_box 解析；percent 相对父内容宽（= 终端列数）。
#: 从 SIDEBAR_RATIO 派生，避免比例改了规格字符串没跟上的双写漂移。
_SIDEBAR_WIDTH_SPEC = "percent:%.6g" % SIDEBAR_RATIO


def _sidebar_width(cols):
    """侧栏宽度：交给 tui_box（percent + min/max 夹取），不再手算。

    [2026-11-10 TUI 几何收口] 原手算式保留为 :func:`_sidebar_width_legacy`，
    本函数与它在 60/80/100/120/160/200 × 侧栏开/关 上逐档等价（差异 0），
    由 ``tests/tui_box_test.py`` 的对照 A 守护。语义映射：

    - 主轴 = 宽（row），``percent:0.28`` 相对父内容尺寸 = 终端列数；
    - ``min_width`` = ``max(8, cols // 8)``（``cols//8`` 与旧式一致）；
    - ``max_width`` = ``int(cols * 0.34)``（旧式向下取整，故传固定整数
      而不是 ``percent:0.34``；引擎对 percent 上限也套 rounding，直接用
      percent 会在 120 列这类 40.8 的点上被 round 成 41，与旧值 40 不等）；
    - min 优先于 max：引擎内部先 ``hi = max(lo, hi)``，再先判上限后判下限，
      与旧式 ``max(lo, min(hi, val))`` 等价。
    """
    try:
        cols = max(1, int(cols))
    except (TypeError, ValueError):
        return 1
    lo = max(8, cols // 8)
    hi = max(lo, int(cols * SIDEBAR_RATIO_MAX))
    tree = layout(
        row(Box(width=_SIDEBAR_WIDTH_SPEC, min_width=lo, max_width=hi,
                name="sidebar")),
        cols, 1)
    return tree.find("sidebar").w


def _sidebar_width_legacy(cols):
    """侧栏宽度旧实现（对照用，保持原样，不参与生产调用）。

    [2026-10-22 用户要求「所有界面自适应、禁止写死」] 原来宽屏固定 42 列、
    窄屏 max(22, cols//4)，121 列和 200 列拿到同样宽度，跟窗口完全脱钩。
    现在纯比例：默认 28%，上限 34%，下限取终端宽度的 1/8，
    保证极窄屏也不会算出 0 宽。
    """
    try:
        cols = max(1, int(cols))
    except (TypeError, ValueError):
        return 1
    lo = max(8, cols // 8)
    hi = max(lo, int(cols * SIDEBAR_RATIO_MAX))
    return max(lo, min(hi, int(round(cols * SIDEBAR_RATIO))))


def _use_side(st, cols):
    return (bool(getattr(st, "sidebar", False))
            and sidebar_allowed(st, cols)
            and sidebar_has_content(st))


def body_cols(st, cols):
    """正文列宽：有侧栏时让出侧栏 + 分隔带（宽度全部按窗口算）。"""
    if not _use_side(st, cols):
        return cols
    # [2026-11-10 渲染接线] 三段列宽改由 tui_box 的 flex 行布局求解，
    # 与旧式 `cols - side - gap` 逐档等价（由快照/几何单测对账）。
    from .tui_render_bind import split_columns
    return split_columns(cols, _sidebar_width(cols), SIDEBAR_GAP)
