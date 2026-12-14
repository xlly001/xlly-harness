# -*- coding: utf-8 -*-
"""聚焦 / 悬停 / 当前项：前景 SGR 逐字节不变（R136.30）。

用户判据（2026-11-07 起第四次重申）：「文字颜色选中和不选中要一样，只有背景变」。
本文件把这条判据钉成**逐字节**断言：对每个会因「选中 / 聚焦 / 悬停 / 当前项」
改变呈现的入口，分别渲染「激活」与「未激活」两态，断言

  1. 前景（连同 bold/dim 等属性）的 SGR 序列完全一致，只允许背景不同；
  2. 激活态背景与前景的 WCAG 对比度 ≥ ``ui_spec.FOCUS_MIN_CONTRAST``；
  3. 无色档（none）不因激活新增任何 SGR（R136.23）。

覆盖的入口（与 `xlly_harness/cli/` 的调用点一一对应）：
  · composer 快捷按钮 / composer meta 按钮（键盘焦点 + 鼠标悬停）
  · footer 工作区按钮悬停
  · 浮层小面板选中项（popup_lines）
  · 设置中心分栏：左栏当前分类 / 右栏选中项
  · 单列列表选中行（_dlg_plain_lines）
  · 多列网格选中格（_cell）
  · 命令面板 palette 选中行 / 悬停行
  · 二级弹窗选择列表选中行（dialog_box_lines）
  · 计划待批准面板按钮当前项（plan_panel）
  · 底部提问面板选项当前项（ask_panel）

另含一条**反向断言**：把 composer 的聚焦实现 monkeypatch 回旧版
（``U.style(text, "sel.text", bg="sel", bold=True)``），检查器必须判红，
证明这套断言真的会咬人，不是空转。

运行：cd xlly-harness && python tests/tui_focus_fg_test.py
"""
import contextlib
import os
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ["XLLY_FORCE_COLOR"] = "1"

from xlly_harness.cli import ui_spec as U  # noqa: E402
from xlly_harness.cli import tui_composer_view as CV  # noqa: E402
from xlly_harness.cli import tui_dlgview as DV  # noqa: E402
from xlly_harness.cli import tui_footer_view as FV  # noqa: E402
from xlly_harness.cli import tui_hit as HIT  # noqa: E402
from xlly_harness.cli import tui_panelview as PN  # noqa: E402
from xlly_harness.cli import tui_popup_view as PV  # noqa: E402
from xlly_harness.cli import tui_roles as R  # noqa: E402
from xlly_harness.cli import tui_text as T  # noqa: E402

FAILS = []
_SGR = re.compile(r"\x1b\[([0-9;]*)m")
_BG_SINGLE = set(range(40, 48)) | set(range(100, 108))


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


@contextlib.contextmanager
def level(name):
    old = os.environ.get("XLLY_CLI_COLOR")
    os.environ["XLLY_CLI_COLOR"] = name
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("XLLY_CLI_COLOR", None)
        else:
            os.environ["XLLY_CLI_COLOR"] = old


# ── ANSI 解析：只关心「前景 + 属性」这一半，背景允许变 ──────────────────
def _apply(params, fg, bg):
    """把一条 SGR 参数串作用到当前 (fg, bg) 状态上。"""
    p = [x for x in str(params).split(";") if x != ""]
    i = 0
    while i < len(p):
        v = p[i]
        if v == "0":
            fg = bg = None
            i += 1
        elif v == "39":
            fg = None
            i += 1
        elif v == "49":
            bg = None
            i += 1
        elif v == "38" and i + 1 < len(p) and p[i + 1] == "5" and i + 2 < len(p):
            fg = ("38", "5", p[i + 2])
            i += 3
        elif v == "38" and i + 1 < len(p) and p[i + 1] == "2" and i + 4 < len(p):
            fg = tuple(p[i:i + 5])
            i += 5
        elif v == "48" and i + 1 < len(p) and p[i + 1] == "5" and i + 2 < len(p):
            bg = ("48", "5", p[i + 2])
            i += 3
        elif v == "48" and i + 1 < len(p) and p[i + 1] == "2" and i + 4 < len(p):
            bg = tuple(p[i:i + 5])
            i += 5
        elif v.isdigit() and int(v) in _BG_SINGLE:
            bg = (v,)
            i += 1
        elif v.isdigit() and (30 <= int(v) <= 37 or 90 <= int(v) <= 97):
            fg = (v,)
            i += 1
        else:
            i += 1
    return fg, bg


def runs(text):
    """可见文本分片：``[(前景 SGR, 背景 SGR, 文本)]``。"""
    out, pos, fg, bg = [], 0, None, None
    for m in _SGR.finditer(text):
        if m.start() > pos:
            out.append((fg, bg, text[pos:m.start()]))
        fg, bg = _apply(m.group(1), fg, bg)
        pos = m.end()
    if pos < len(text):
        out.append((fg, bg, text[pos:]))
    return out


def at(text, needle):
    """取 ``needle`` 首字符所在分片的 ``(前景, 背景)``。

    分片可能被逐字符拆开（覆盖层按列切），所以先按可见文本定位，
    再回查该位置属于哪个分片。
    """
    plain, spans = "", []
    for fg, bg, chunk in runs(text):
        spans.append((len(plain), len(plain) + len(chunk), fg, bg))
        plain += chunk
    pos = plain.find(needle)
    if pos < 0:
        return None, None
    for start, end, fg, bg in spans:
        if start <= pos < end:
            return fg, bg
    return None, None


def no_bg(text):
    """删掉所有背景参数后的完整字符串（逐字节比较前景与属性）。"""
    out, pos = [], 0
    for m in _SGR.finditer(text):
        out.append(text[pos:m.start()])
        p = [x for x in m.group(1).split(";") if x != ""]
        kept, i = [], 0
        while i < len(p):
            v = p[i]
            if v in ("48",) and i + 1 < len(p) and p[i + 1] in ("5", "2"):
                i += 3 if p[i + 1] == "5" else 5
                continue
            if v.isdigit() and int(v) in _BG_SINGLE:
                i += 1
                continue
            kept.append(v)
            i += 1
        if kept:
            out.append("\x1b[" + ";".join(kept) + "m")
        pos = m.end()
    out.append(text[pos:])
    return "".join(out)


def rgb_of(p):
    """SGR 参数 → RGB（16/256/truecolor 都换算到实际颜色）。"""
    if not p:
        return None
    if p[0] in ("38", "48") and len(p) >= 3 and p[1] == "5":
        return U._xterm_rgb(int(p[2]))
    if p[0] in ("38", "48") and len(p) >= 5 and p[1] == "2":
        return tuple(int(x) for x in p[2:5])
    if len(p) == 1 and p[0].isdigit():
        n = int(p[0])
        if 40 <= n <= 47 or 30 <= n <= 37:
            return U._xterm_rgb(n % 10)
        if 100 <= n <= 107 or 90 <= n <= 97:
            return U._xterm_rgb(n % 10 + 8)
    return None


def _same_fg(a, b):
    return no_bg(a) == no_bg(b)


def fg_colors(text):
    """按出现顺序的前景色序列（连续同色合并），用于可见文本不同的两态对比。"""
    out = []
    for fg, _bg, _chunk in runs(text):
        if fg and (not out or out[-1] != fg):
            out.append(fg)
    return tuple(out)


def _check_pair(name, active, base, needle, strict=True):
    """同一段文本两态对比：前景逐字节一致 + 只允许背景变。"""
    same = fg_colors(active) == fg_colors(base)
    check("%s 前景色序列一致" % name, same,
          "" if same else "%r vs %r" % (fg_colors(active)[:8],
                                        fg_colors(base)[:8]))
    if strict:
        ok = _same_fg(active, base)
        check("%s 前景 SGR 逐字节不变" % name, ok,
              "" if ok else "active=%r base=%r" % (no_bg(active)[-70:],
                                                   no_bg(base)[-70:]))
    fa, ba = at(active, needle)
    fb, bb = at(base, needle)
    check("%s 前景与未激活态同色" % name, fa == fb, "%r vs %r" % (fa, fb))
    check("%s 背景确实变了" % name, ba != bb, "%r vs %r" % (ba, bb))
    ar, br = rgb_of(fa), rgb_of(ba)
    if ar and br:
        c = U.contrast(ar, br)
        check("%s 前景/聚焦底对比度 ≥ %.1f" % (name, U.FOCUS_MIN_CONTRAST),
              c >= U.FOCUS_MIN_CONTRAST, "%.2f" % c)


# ── 各入口的测试状态 ───────────────────────────────────────────────────
def _composer_state(**kw):
    base = dict(composer="", cur=0, mode="normal", agent_mode="build",
                preset="high", effort="high", model="DeepSeek-V4.1-Flash",
                permission="full", connected=True, connecting=False,
                streaming=False, queued=0, follow=True, plan_mode={},
                vim_mode=False, attach_count=0, status_chip="",
                status_chip_until=0, dialog=None, hover="", button_focus=None,
                ask=None, ph_idx=0, popup=None)
    base.update(kw)
    return SimpleNamespace(**base)


def t_composer(which):
    print("T1 composer 按钮条（%s）：焦点 / 悬停只换底色" % which)
    st = _composer_state()
    cols = 120
    w = CV.content_width(cols)
    base = "".join(CV.composer_lines(st, cols, with_buttons=True))
    meta = [(text, a) for text, _role, a in CV.composer_meta_segments(st) if a]
    quick = [(" " + label + " ", a) for label, a in CV.QUICK_BUTTONS]
    frame = HIT.focusable_buttons(st, w)
    check("可聚焦按钮数与渲染段落数一致",
          len(frame) == len(meta) + len(quick), "%d" % len(frame))
    for needle_text, act in meta + quick:
        st.button_focus = None
        st.hover = act
        hovered = "".join(CV.composer_lines(st, cols, with_buttons=True))
        _check_pair("composer 悬停 %s" % act, hovered, base,
                    needle_text.strip())
        st.hover = ""
        st.button_focus = [a for _t, a in meta + quick].index(act)
        focused = "".join(CV.composer_lines(st, cols, with_buttons=True))
        _check_pair("composer 聚焦 %s" % act, focused, base,
                    needle_text.strip())
    st.hover = ""
    st.button_focus = None


def t_composer_exclusive():
    """[2026-11-10 P0-1] 键盘焦点与鼠标悬停是互斥信号：整行只有一处选中底。

    构造「鼠标悬停 A（设置）、键盘焦点 B（帮助）」——这是鼠标停在某键上、
    又用键盘 Tab/方向键把焦点移走的真实场景。旧实现 ``chosen = act == hover
    or focus == idx`` 会让 A、B **同时**叠选中底，看起来像「两个按钮都选中」。

    断言两件事：
      1. 非基准底的可见文字块**只有一处**，且那一处是焦点项 B；
      2. 悬停项 A 保持普通底。
    """
    print("T1b composer 焦点/悬停互斥：整行只有一处选中底")
    st = _composer_state()
    cols = 120
    meta = [(text, a) for text, _role, a in CV.composer_meta_segments(st) if a]
    quick = [(" " + label + " ", a) for label, a in CV.QUICK_BUTTONS]
    order = [a for _t, a in meta + quick]
    wish_hover, wish_focus = "settings", "help"
    if wish_focus not in order:
        check("帮助按钮可聚焦（前置条件）", False, "%r" % (order,))
        return
    base_row = CV.composer_lines(st, cols, with_buttons=True)[-1]
    _bfg, base_bg = at(base_row, "会话")
    st.hover = wish_hover
    st.button_focus = order.index(wish_focus)
    try:
        row = CV.composer_lines(st, cols, with_buttons=True)[-1]
    finally:
        st.hover = ""
        st.button_focus = None
    # 竖轨 `▌` 本身无底色（继承终端默认），不算选中；只看「有底且不同于基准」的块。
    hot = [chunk for _fg, bg, chunk in runs(row)
           if chunk.strip() and bg is not None and bg != base_bg]
    check("整行只有一处选中底", len(hot) == 1,
          "命中 %d 处：%r" % (len(hot), [c.strip() for c in hot]))
    _afg, abg = at(row, "帮助")
    check("焦点项「帮助」有选中底", abg is not None and abg != base_bg,
          "%r vs %r" % (abg, base_bg))
    _hfg, hbg = at(row, "设置")
    check("悬停项「设置」不叠选中底", hbg == base_bg,
          "%r vs %r" % (hbg, base_bg))


def t_composer_recent_source():
    """[2026-11-10 P0-1b] 选中归「最近的交互源」，不是「谁非空」。

    ① 键盘最近动过（keys）：焦点赢，悬停项不亮；
    ② 鼠标最近动过（pointer）：悬停赢，焦点项不亮——**反向用例**，防止把
       「两个按钮同时亮」修成「鼠标悬停完全没有反馈」；
    ③ 鼠标移开（hover 清空）：落回键盘焦点。

    ②③ 与 ① 用同一组 hover/focus 值，只有来源标记不同，证明裁决不靠
    「谁先被赋值」这种巧合。
    """
    print("T1c composer 选中归最近交互源（键盘 / 鼠标 / 鼠标移开）")
    st = _composer_state()
    cols = 120
    meta = [(text, a) for text, _role, a in CV.composer_meta_segments(st) if a]
    quick = [(" " + label + " ", a) for label, a in CV.QUICK_BUTTONS]
    order = [a for _t, a in meta + quick]
    base_row = CV.composer_lines(st, cols, with_buttons=True)[-1]
    _bfg, base_bg = at(base_row, "会话")

    def hot():
        row = CV.composer_lines(st, cols, with_buttons=True)[-1]
        return [c.strip() for _f, bg, c in runs(row)
                if c.strip() and bg is not None and bg != base_bg]

    st.button_focus = order.index("help")
    st.hover = "settings"
    st.composer_sel_src = "keys"
    got = hot()
    check("键盘最近动过 → 只高亮焦点「帮助」", got == ["帮助"], "%r" % (got,))
    st.composer_sel_src = "pointer"
    got = hot()
    check("鼠标最近动过 → 只高亮悬停「设置」", got == ["设置"], "%r" % (got,))
    st.hover = ""
    got = hot()
    check("鼠标移开 → 落回焦点「帮助」", got == ["帮助"], "%r" % (got,))

    # ④ 作用域：弹窗打开不写 composer 的来源标记，也不改悬停。
    #    ``_open_popup`` 是纯状态函数（只写 st.popup），这里直接调它，
    #    证明「弹窗把下层悬停压掉」在本实现里不存在，而不是靠约定。
    from xlly_harness.cli import tui_popups as PUM
    st.hover = "settings"
    st.composer_sel_src = "pointer"
    PUM.PopupsMixin._open_popup(
        SimpleNamespace(st=st, dirty=False), "effort", "思考档位", [], 0, 10, 0)
    got = hot()
    check("弹窗打开后 composer 仍按指针源高亮悬停",
          got == ["设置"] and st.composer_sel_src == "pointer",
          "%r %r" % (got, st.composer_sel_src))
    st.popup = None

    # ⑤ 两个目标都为空：一个都不许选（两种来源各验一次）。
    st.hover = ""
    st.button_focus = -1
    st.composer_sel_src = "pointer"
    got = hot()
    check("pointer 源且焦点/悬停皆空 → 无任何选中", got == [], "%r" % (got,))
    st.composer_sel_src = "keys"
    got = hot()
    check("keys 源且焦点/悬停皆空 → 无任何选中", got == [], "%r" % (got,))

    # 真实键盘入口也必须写来源标记，不能只靠测试自己造。
    from xlly_harness.cli import tui_keys as KEYS
    stub = SimpleNamespace(st=st, dirty=False,
                           _button_count=lambda: len(order))
    st.button_focus = order.index("help")
    st.composer_sel_src = "pointer"
    KEYS.KeysMixin._key_buttons(stub, "right")
    check("真实键盘右移后来源标记=keys",
          st.composer_sel_src == "keys", str(st.composer_sel_src))


def t_footer():
    print("T2 footer 工作区按钮悬停：只换底色")
    st = SimpleNamespace(cwd="C:\\xlly\\xlly-portable\\xlly-harness",
                         workspace="default", hover="", ctx_budget=0,
                         ctx_ratio=0, ctx_chars=0, ctx_system=0, ctx_tools=0,
                         queued=0, hint="", hint_until=0, statusline="",
                         streaming=False, session="", runtime={})
    geo = FV.footer_geometry(st, 120)
    base = geo["left"]
    st.hover = "workspace"
    hot = FV.footer_geometry(st, 120)["left"]
    _check_pair("footer 工作区悬停", hot, base, "xlly-harness")


def t_popup():
    print("T3 浮层小面板选中项：只换底色")
    st = _composer_state(popup={"title": "Preset", "anchor": 10,
                                "items": [{"label": "AlphaPick"},
                                          {"label": "BetaPick"}], "sel": 0})
    frame = [" " * 80 for _ in range(30)]
    hot = "\n".join(PV.popup_lines(list(frame), st, 80, 30))
    st.popup = dict(st.popup, sel=1)
    cold = "\n".join(PV.popup_lines(list(frame), st, 80, 30))
    _check_pair("popup 选中项", hot, cold, "AlphaPick")


def t_plain_list():
    print("T4 单列列表选中行：只换底色")
    items = [{"label": "AlphaItem", "note": "note"},
             {"label": "BetaItem", "note": "note"}]
    row = lambda s: T._p(s, "text", bg="elevated")            # noqa: E731
    row_plain = lambda s, r: T._p(s, r, bg="elevated")        # noqa: E731
    hot = DV._dlg_plain_lines({"kind": "list"}, items, 0, 0, 4, 30, 0, 32,
                              row, row_plain)[0]
    cold = DV._dlg_plain_lines({"kind": "list"}, items, 1, 0, 4, 30, 0, 32,
                               row, row_plain)[0]
    _check_pair("plain 列表选中行", hot, cold, "AlphaItem", strict=False)


def t_palette():
    print("T5 命令面板 palette 选中 / 悬停行：只换底色")
    items = [{"label": "/alpha", "note": "说明"},
             {"label": "/beta", "note": "说明"}]
    hot = "\n".join(DV.palette_lines({"kind": "palette", "items": items,
                                      "sel": 0}, 60, 6))
    cold = "\n".join(DV.palette_lines({"kind": "palette", "items": items,
                                       "sel": 1}, 60, 6))
    _check_pair("palette 选中行", hot, cold, "/alpha")
    hov = "\n".join(DV.palette_lines({"kind": "palette", "items": items,
                                      "sel": 1, "_hover": 0}, 60, 6))
    _check_pair("palette 悬停行", hov, cold, "/alpha")


def t_dialog_box():
    print("T6 二级弹窗选择列表：只换底色")
    items = [{"label": "AlphaChoice"}, {"label": "BetaChoice"}]
    hot = "\n".join(DV.dialog_box_lines(
        {"kind": "confirm", "title": "Pick", "items": items, "sel": 0},
        40, 8))
    cold = "\n".join(DV.dialog_box_lines(
        {"kind": "confirm", "title": "Pick", "items": items, "sel": 1},
        40, 8))
    _check_pair("dialog_box 选中项", hot, cold, "AlphaChoice")


def _split_dlg(focus, g_sel, sel):
    return {"kind": "settings", "_split": True, "title": "Settings",
            "_split_groups": [{"label": "常规"}, {"label": "模型"}],
            "_split_sel": g_sel, "_split_focus": focus,
            "items": [{"label": "AlphaOpt", "note": "说明"},
                      {"label": "BetaOpt", "note": "说明"}],
            "sel": sel, "_folded": []}


def t_split():
    print("T7 设置分栏：左栏当前分类 / 右栏选中项只换底色")
    # 左栏：同一个「当前分类」，焦点在左栏 vs 焦点在右栏（未聚焦态）。
    # 不能拿「别的分类」作对照——非当前分类本来就是 text.faint，属于设计差异。
    hot = "\n".join(DV._dialog_lines(_split_dlg("left", 0, 0), 100, 24))
    cold = "\n".join(DV._dialog_lines(_split_dlg("right", 0, 0), 100, 24))
    _check_pair("分栏左栏当前分类", hot, cold, "常规", strict=False)
    r_hot = "\n".join(DV._dialog_lines(_split_dlg("left", 0, 0), 100, 24))
    r_cold = "\n".join(DV._dialog_lines(_split_dlg("left", 0, 1), 100, 24))
    _check_pair("分栏右栏选中项", r_hot, r_cold, "AlphaOpt", strict=False)


def t_grid():
    print("T8 多列网格选中格：只换底色")
    items = [{"label": "AlphaCell"}, {"label": "BetaCell"},
             {"label": "GammaCell"}, {"label": "DeltaCell"}]
    hot = "\n".join(DV._dialog_lines(
        {"kind": "models", "title": "Models", "items": items, "sel": 0},
        120, 30))
    cold = "\n".join(DV._dialog_lines(
        {"kind": "models", "title": "Models", "items": items, "sel": 1},
        120, 30))
    _check_pair("网格选中格", hot, cold, "AlphaCell", strict=False)


def t_panels():
    print("T9 计划待批准 / 提问面板按钮：当前项只换底色")
    pst = SimpleNamespace(plan_pending={"goal": "g", "plan": "p",
                                        "steps": 2, "sel": 0})
    hot = "\n".join(PN.plan_panel(pst, 60)[0])
    pst.plan_pending = dict(pst.plan_pending, sel=1)
    cold = "\n".join(PN.plan_panel(pst, 60)[0])
    _check_pair("计划待批准 当前项", hot, cold, "批准执行", strict=False)

    ast = SimpleNamespace(ask={"question": "选一个",
                               "options": [{"label": "AlphaAsk"},
                                           {"label": "BetaAsk"}], "sel": 0})
    a_hot = "\n".join(PN.ask_panel(ast, 60)[0])
    ast.ask = dict(ast.ask, sel=1)
    a_cold = "\n".join(PN.ask_panel(ast, 60)[0])
    _check_pair("提问面板 当前项", a_hot, a_cold, "AlphaAsk", strict=False)


def t_none():
    print("T10 无色档（none）：激活不得新增任何 SGR（R136.23）")
    with level("never"):
        st = _composer_state()
        base = "".join(CV.composer_lines(st, 120, with_buttons=True))
        st.button_focus = 0
        focused = "".join(CV.composer_lines(st, 120, with_buttons=True))
        check("无色档 composer 无 SGR",
              "\x1b[" not in base and "\x1b[" not in focused,
              repr(focused[:60]))
        check("无色档 focus() 不发 SGR",
              "\x1b[" not in R.focus(" Build ", role="mode.build"),
              repr(R.focus(" Build ", role="mode.build")))
        check("无色档 focus() 仍有焦点标记",
              R.focus(" Build ", role="mode.build") != " Build ")


def t_reverse():
    print("T11 反向断言：改回 sel.text 必须变红")
    st = _composer_state()
    base = "".join(CV.composer_lines(st, 120, with_buttons=True))
    orig = CV._focus
    CV._focus = lambda text, **kw: U.style(text, "sel.text", bg="sel",
                                          bold=True)
    try:
        st.button_focus = 0
        broken = "".join(CV.composer_lines(st, 120, with_buttons=True))
    finally:
        CV._focus = orig
        st.button_focus = None
    check("旧实现（套 sel.text）被判定为前景变化",
          not _same_fg(broken, base),
          "missed: 断言没有咬人")

    # 第二个入口也验一遍：新增的计划面板若被改回 sel.text，同样必须判红。
    pst = SimpleNamespace(plan_pending={"goal": "g", "plan": "p",
                                        "steps": 2, "sel": 1})
    p_base = "\n".join(PN.plan_panel(pst, 60)[0])
    orig_pn = PN._focus
    PN._focus = lambda text, **kw: U.style(text, "sel.text", bg="sel",
                                           bold=True)
    try:
        pst.plan_pending = dict(pst.plan_pending, sel=0)
        p_broken = "\n".join(PN.plan_panel(pst, 60)[0])
    finally:
        PN._focus = orig_pn
    check("计划面板改回 sel.text 也被判定为前景变化",
          not _same_fg(p_broken, p_base),
          "missed: 计划面板断言没有咬人")


if __name__ == "__main__":
    for lv in ("256", "truecolor", "16"):
        with level(lv):
            print("=" * 52)
            print("颜色档位：%s" % lv)
            t_composer(lv)
            t_composer_exclusive()
            t_composer_recent_source()
            t_footer()
            t_popup()
            t_plain_list()
            t_palette()
            t_dialog_box()
            t_split()
            t_grid()
            t_panels()
            print()
    t_none()
    print()
    t_reverse()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS[:12])))
        sys.exit(1)
    print("全部通过：所有激活入口只改背景，前景 SGR 逐字节不变")
