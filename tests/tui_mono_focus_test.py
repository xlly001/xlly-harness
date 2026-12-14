# -*- coding: utf-8 -*-
"""tests/tui_mono_focus_test.py — 无色档聚焦标记（2026-11-08）。

缺陷
----
`ui_spec.style()` 在 ``lv == "none"`` 时直接 ``return str(text)``，把 ``bold``
等属性一并丢掉。于是无色档下「被聚焦/选中的按钮」与普通按钮渲染出的**字节
完全相同**，用户看不出焦点在哪（composer 快捷按钮、footer 工作区按钮实测
逐字节相等）。

判据
----
1. 无色档下，同一状态把焦点移开/移回，那一行的字节必须不同；
2. 差异必须含**纯文本标记**（``U.plain()`` 后仍看得见）——反显在 tee/CI
   里会被剥掉或变裸转义，不能当唯一载体；
3. 行宽不变（标记替换原首位空格），否则鼠标命中区会漂；
4. 有颜色档（truecolor/256/16）逐字节维持改动前：``sel.text`` + ``sel`` 底
   + bold，且不得出现标记；
5. ``tui_roles.mono_on`` / ``mono_off`` 死代码已删除。
6. 行内**自带标记**的条目（分栏左栏「当前分类」的 ``▸ ``）聚焦时用**替换**：
   把原标记换成另一个 1 列字形（i18n ``focus.marker.replace``），不叠加成
   ``▸▸``；没有自带标记的行仍走「首位空格换标记」。

补修（2026-11-08，同一文件）：上一轮把「composer 焦点项 vs 普通项」的断言
集中在焦点 1，因为 ``composer_lines`` 写的是 ``int(... or -1)``——``0`` 为假，
焦点 0 会被折成「无焦点」，首个可聚焦项（mode 段）永远亮不起来。本轮已修，
断言改回焦点 0，并单列 [1b] 钉住哨兵语义：``0`` 是合法焦点，``None``/``-1``/
非法值才是「无焦点」。

运行：``python tests/tui_mono_focus_test.py``
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401

os.environ["XLLY_DATA"] = _testpath.tmpdir("tui-mono-focus")
os.environ["XLLY_CLI_COLOR"] = "none"

from xlly_harness.cli import tui_composer_view as V  # noqa: E402
from xlly_harness.cli import tui_dlgview as D  # noqa: E402
from xlly_harness.cli import tui_footer_view as F  # noqa: E402
from xlly_harness.cli import tui_hit as H  # noqa: E402
from xlly_harness.cli import tui_i18n as I  # noqa: E402
from xlly_harness.cli import tui_roles as R  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402
from xlly_harness.cli.tui_app import State  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


FOCUS = getattr(R, "focus", None)
MARK = U.enc_fix(I.t("focus.marker"))
MARK_KEY_OK = I.t("focus.marker") != "focus.marker"


def _state():
    st = State()
    st.connected = True
    st.composer = "x"
    return st


def _composer(focus):
    st = _state()
    st.button_focus = focus
    return V.composer_lines(st, 100, with_buttons=True)


def _footer(hover):
    st = _state()
    st.cwd = os.path.join("work")
    st.hover = hover
    return F.footer_line(st, 100)


print("[*] 无色档聚焦标记")

check("i18n 已登记 focus.marker", MARK_KEY_OK, repr(I.t("focus.marker")))
check("标记宽度为 1（替换首位空格不改变行宽）", U.dw(MARK) == 1, repr(MARK))
check("公共函数 tui_roles.focus 存在", callable(FOCUS))

print("[1] composer 状态行：焦点 0（首个可聚焦项 = mode 段）vs 无焦点")
# [2026-11-08 补修·焦点 0 被折成 -1] 旧版这段**有意**用焦点 1（预设段）绕开
# 焦点 0：`composer_lines` 当年写 `int(... or -1)`，`0` 为假被折成「无焦点」，
# 于是 mode 段永远高亮不到。缺陷已修（`V._button_focus` 改用 None 表「无焦点」，
# 0 保持 0），本段改用焦点 0，并顺带钉住「0 与 1 落在不同段、且都只亮一段」。
_acts = [a for _k, a in H.focusable_buttons(_state(), V.content_width(100))]
check("首个可聚焦项是 mode 段（焦点 0 合法）",
      bool(_acts) and _acts[0] == "mode", _acts)
_base = _composer(-1)
_foc = _composer(0)
_changed = [i for i, (a, b) in enumerate(zip(_base, _foc)) if a != b]
check("焦点 0 与无焦点字节必须不同", bool(_changed), _changed)
check("差异行含纯文本标记",
      bool(_changed) and MARK in U.plain(_foc[_changed[0]]),
      repr(U.plain(_foc[_changed[0]] if _changed else "")))
check("焦点 0 只高亮一段（标记恰好 1 个）",
      U.plain("".join(_foc)).count(MARK) == 1,
      repr(U.plain("".join(_foc))))
check("焦点 1 落在另一段（顺序没乱）",
      U.plain("".join(_composer(1))) != U.plain("".join(_foc)),
      repr(U.plain("".join(_composer(1)))))
check("整行可见宽度不变",
      U.dw(_foc[-1]) == U.dw(_base[-1]),
      (U.dw(_base[-1]), U.dw(_foc[-1])))
check("无色档不发任何 SGR（守 R136.23 的 none 行）",
      "\x1b[" not in _foc[-1], repr(_foc[-1]))

print("[1b] 焦点哨兵：0 是合法焦点，None/-1/非法值 = 无焦点")
_bf = getattr(V, "_button_focus", None)


def _raw(raw):
    st = _state()
    st.button_focus = raw
    return _bf(st) if callable(_bf) else "MISSING"


check("0 -> 0（不再折成 -1）", _raw(0) == 0, _raw(0))
check("-1 -> None（无焦点）", _raw(-1) is None, _raw(-1))
check("缺省/非法 -> None", _raw(None) is None and _raw("x") is None,
      (_raw(None), _raw("x")))

print("[2] footer 工作区按钮：hover 项 vs 普通项")
_f0 = _footer("")
_f1 = _footer("workspace")
check("字节必须不同", _f0 != _f1)
check("差异含纯文本标记", MARK in U.plain(_f1), repr(U.plain(_f1)))
check("可见宽度不变", U.dw(_f0) == U.dw(_f1), (U.dw(_f0), U.dw(_f1)))
check("无色档不发任何 SGR", "\x1b[" not in _f1, repr(_f1))

print("[3] 对话框条目：选中行 vs 普通行")
_dlg = {"kind": "settings", "title": "T",
        "items": [{"label": "Same"}, {"label": "Same"}], "sel": 0}
_lines = D._dialog_lines(_dlg, 60, 14)
_same = [U.plain(x) for x in _lines if "Same" in U.plain(x)]
check("同文条目恰好两条", len(_same) == 2, _same)
if len(_same) == 2:
    check("选中行含标记", MARK in _same[0], repr(_same[0]))
    check("普通行不含标记", MARK not in _same[1], repr(_same[1]))

print("[3b] 分栏左栏：自带 ▸ 的「当前分类」行——聚焦用替换，不叠加")
# [2026-11-08 补修·▸▸ 双标记] 分栏左栏的当前分类行本身带 `▸ `，无色档聚焦时
# 又插一个 `▸`，读起来像渲染错位。修法是「替换」：把行内那个 `▸` 换成另一个
# 1 列字形（i18n `focus.marker.replace`），宽度不变、命中区不变；其它没有自带
# 标记的行仍走「首位空格换标记」。
_REPL_KEY = I.t("focus.marker.replace")
REPL = U.enc_fix(_REPL_KEY) if _REPL_KEY != "focus.marker.replace" else "MISSING"
check("i18n 已登记 focus.marker.replace", _REPL_KEY != "focus.marker.replace",
      repr(_REPL_KEY))
check("替换标记是 1 列且与普通标记不同字形",
      REPL != "MISSING" and REPL != MARK and U.dw(REPL) == 1,
      (repr(MARK), repr(REPL)))


def _split_row(focus, needle):
    d = {"kind": "settings", "title": "T", "_split": True,
         "_split_groups": [{"label": "Alpha"}, {"label": "Beta"}],
         "_split_sel": 0, "_split_focus": focus,
         "items": [{"label": "item0"}, {"label": "item1"}], "sel": 0}
    for x in D._dialog_lines(d, 80, 16):
        if needle in U.plain(x):
            return x
    return ""


_on = _split_row("left", "Alpha")
_off = _split_row("right", "Alpha")
_on_l = U.plain(_on).split("│")[0] if _on else ""
_off_l = U.plain(_off).split("│")[0] if _off else ""
check("聚焦行不再出现连续两个标记",
      bool(_on_l) and "▸▸" not in _on_l and _on_l.count("▸") == 0,
      repr(_on_l))
check("聚焦行含替换标记（恰好 1 个）",
      bool(_on_l) and _on_l.count(REPL) == 1, repr(_on_l))
check("未聚焦时保留原有 ▸ 标记（不被误换）",
      "▸" in _off_l and REPL not in _off_l, repr(_off_l))
check("聚焦前后左栏宽度不变",
      U.dw(_on_l) == U.dw(_off_l), (U.dw(_off_l), U.dw(_on_l)))
check("聚焦前后整行宽度不变", U.dw(_on) == U.dw(_off),
      (U.dw(_off), U.dw(_on)))
check("无色档零 SGR", "\x1b[" not in _on and "\x1b[" not in _off, repr(_on))

print("[4] 有颜色档：前景与未激活一致，只换背景（R136.30 取代旧 sel.text 契约）")
# [2026-11-08 R136.30 变更] 旧契约是「有颜色档逐字节 = sel.text + sel 底 +
# bold」—— 那正是用户第四次投诉的「选中就换字色」。新契约：前景沿用未激活
# 态（纯文本条目 = body/text + 原 bold），只有背景按前景亮度自适应。
for _lv in ("truecolor", "256", "16"):
    os.environ["XLLY_CLI_COLOR"] = _lv
    _got = FOCUS(" Build ") if callable(FOCUS) else None
    _fg = ";".join(U.color_params("text", _lv))
    _bg = ";".join(U.focus_bg_params([U.role_spec("text", _lv)], _lv))
    _old = ";".join(U.color_params("sel.text", _lv))
    check("%s 档前景保持未激活色" % _lv, bool(_got) and _fg in _got,
          repr(_got))
    check("%s 档带独立底色" % _lv, bool(_bg) and _bg in _got,
          (repr(_bg), repr(_got)))
    check("%s 档不再套 sel.text" % _lv, bool(_got) and _old not in _got,
          repr(_got))
    check("%s 档不出现标记" % _lv, bool(_got) and MARK not in _got)
os.environ["XLLY_CLI_COLOR"] = "none"

print("[5] 死代码清理")
check("mono_on 已删除", not hasattr(R, "mono_on"))
check("mono_off 已删除", not hasattr(R, "mono_off"))

if FAILS:
    print("\n[FAIL] %d 项未通过：" % len(FAILS))
    for _n in FAILS:
        print("  - " + _n)
    sys.exit(1)
print("\n[PASS] 无色档聚焦标记全部通过")
